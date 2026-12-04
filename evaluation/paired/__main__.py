"""Run: python -m evaluation.paired"""
import argparse
import csv
import hashlib
import json
import re
import statistics
import time
from pathlib import Path
from datetime import datetime
from uuid import uuid4
from pipl.analysis import analyze
from pipl.client import model_call
from pipl.config import DATA, ROOT, load_settings
from pipl.ci import STATUSES
from pipl.retrieval import Library
from .console import logged_call, pick_count, report
from .cases import CASES, SOURCES

RAW = """你是个保法自查审阅人。自行从所给法律全文检索依据，用用户场景回答核验问题。
逐项区分满足、未满足、信息不足、不适用。只用给定原文。
返回JSON：{"checks":[{"issue":"核验事项","reason":"理由","status":"四种状态之一","citations":[{"article":条号整数,"quote":"该条连续原文"}]}]}。"""
READ = """你负责将已有报告对齐到一道核验问题。只能选最直接回答该问题的一项。
不得自行判断法律，不得补全报告。没有直接回答、结论冲突或无法区分时选null。
只输出JSON {"index":从0开始的整数或null}。"""

def articles():
    text=(DATA/"law.txt").read_text(encoding="utf-8-sig").split("草案说明",1)[0]
    chunks=re.split(r"(?m)^(?=第[一二三四五六七八九十百]+条[　\s])",text)[1:]
    if len(chunks)!=74:
        raise ValueError("正式法条解析数量异常")
    return {i:re.split(r"(?m)^第[一二三四五六七八九十]+[章节]",chunk)[0].replace(" [7]","").strip() for i,chunk in enumerate(chunks,1)}

def evaluate(arm,case,law,lib,call=model_call):
    _,_,facts,question,gold,targets=case
    scene="以下业务发生于2024年。"+facts+"\n本次核验问题："+question
    start=time.perf_counter()
    row={"gold":gold,"targets":targets,"prediction":None,"citations":[]}
    try:
        if arm=="system":
            raw=analyze(lib,scene,call=call)
            checks=[{**c,"citations":[{"article":p["article"],"quote":p["quote"]} for p in r["provisions"] if p["id"] in c["ids"]]} for r in raw for c in r["checks"]]
            row["pending"]=sum(bool(r.get("pending")) for r in raw)
        else:
            raw=call(RAW,{"scene":scene,"statute":"\n".join(law.values())})
            checks=raw["checks"]
        row["report"]=raw
        if not isinstance(checks,list):raise ValueError("checks 格式错误")
        row["answer_seconds"]=round(time.perf_counter()-start,2)
        # Same blind selector for both arms; no gold labels, article IDs or arm identity.
        index=call(READ,{"question":question,"checks":[{k:c[k] for k in ("issue","reason","status")} for c in checks]})["index"] if checks else None
        row["selected"]=index
        if index is not None:
            if type(index)!=int or not 0<=index<len(checks):raise ValueError("无效的核验项编号")
            c=checks[index]
            if c["status"] not in STATUSES:raise ValueError("状态无效")
            row["prediction"]=c["status"]
            row["selected_check"]=c
            cites=c["citations"]
            row["citations"]=[v["article"] for v in cites if type(v["article"]) is int and v["article"] in law and isinstance(v["quote"],str) and v["quote"].strip() and v["quote"] in law[v["article"]]]
            row["invalid_citations"]=len(cites)-len(row["citations"])
    except (OSError,ValueError,TypeError,KeyError,IndexError) as exc:
        row["error"]=str(exc)
    row["seconds"]=round(time.perf_counter()-start,2)
    return row

def metrics(rows):
    n=len(rows)
    ok=lambda r:not r.get("error") and r["prediction"]==r["gold"]
    def f1(label):
        tp=sum(ok(r) and r["gold"]==label for r in rows)
        return 2*tp/(sum(r["gold"]==label for r in rows)+sum(r["prediction"]==label for r in rows) or 1)
    return dict(n=n,accuracy=sum(map(ok,rows))/n,macro_f1=sum(map(f1,STATUSES))/len(STATUSES),
        grounded_accuracy=sum(ok(r) and bool(set(r["citations"])&set(r["targets"])) and not r.get("invalid_citations") for r in rows)/n,
        article_recall=sum(len(set(r["citations"])&set(r["targets"]))/len(r["targets"]) for r in rows)/n,
        errors=sum("error" in r for r in rows),unmapped=sum(r["prediction"] is None and "error" not in r for r in rows),
        median_total_seconds=statistics.median(r["seconds"] for r in rows))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--check",action="store_true",help="离线验证语料及预标注")
    parser.add_argument("--count",type=int,choices=range(1,len(CASES)+1),help="按固定题序运行前 N 题")
    args=parser.parse_args()
    law=articles()
    lib=Library()
    assert len(CASES)==len({c[0] for c in CASES})==10
    assert all(c[1] in SOURCES and c[4] in STATUSES and set(c[5])<=law.keys() for c in CASES)
    if args.check:
        print("10 cases / 74 articles / index OK");return
    cases=CASES[:args.count or pick_count(len(CASES))]
    key,model=load_settings()
    if not key:raise SystemExit("请先在 config.json 填入 DeepSeek API 密钥。")
    out=ROOT/"experiment_results"/(datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid4().hex[:6])
    out.mkdir(parents=True)
    rows={"system":[],"raw":[]}
    for pos,case in enumerate(cases):
        for arm in (("system","raw") if pos%2==0 else ("raw","system")):
            print(f"\n第 {pos+1}/{len(cases)} 题　{case[3]}",flush=True)
            r=evaluate(arm,case,law,lib,logged_call(out,case[0],arm,READ))
            rows[arm].append(r)
            (out/f"{case[0]}-{arm}.json").write_text(json.dumps(r,ensure_ascii=False,indent=2),"utf-8")
    summary={"model":model,"cases_sha256":hashlib.sha256(Path(__file__).with_name("cases.py").read_bytes()).hexdigest(),
             "scores":{a:metrics(v) for a,v in rows.items()}}
    with (out/"comparison.csv").open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.writer(f)
        writer.writerow(["编号","场景","问题","预标注","目标条号","系统判断","原文组判断","系统有效条号","原文组有效条号","原型来源"])
        for c,a,b in zip(cases,rows["system"],rows["raw"]):
            writer.writerow([c[0],c[2],c[3],c[4],c[5],a["prediction"],b["prediction"],a["citations"],b["citations"],SOURCES[c[1]]])
    human,delta=report(cases,rows,law,summary["scores"])
    summary.update(case_ids=[c[0] for c in cases],system_minus_raw=delta)
    (out/"report.txt").write_text(human,"utf-8-sig")
    text=json.dumps(summary,ensure_ascii=False,indent=2)
    (out/"summary.json").write_text(text,"utf-8")
    print("\n"+human+"\n\n完整输出目录："+str(out))

if __name__=="__main__":main()
