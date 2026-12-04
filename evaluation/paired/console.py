"""Interactive controls and reporting for the paired experiment only."""
import json
from threading import Lock
from pipl.config import dump
from pipl.prompts import EXTRACT
from pipl.client import model_call

ARMS={"system":"系统组","raw":"原文组"}


def pick_count(total):
    while True:
        try:
            value=input(f"运行前几条测试？输入 1–{total}，回车运行全部：").strip()
        except EOFError:
            raise SystemExit("非交互运行请指定 --count N") from None
        if not value:
            return total
        if value.isascii() and value.isdecimal() and len(value)<=3 and 1<=int(value)<=total:
            return int(value)
        print(f"请输入 1 到 {total} 的整数。")


def logged_call(out,case_id,arm,selector,client=model_call):
    lock=Lock()
    serial=0
    def send(prompt,payload):
        nonlocal serial
        stage=("答案对齐" if prompt==selector else "全文判断" if arm=="raw"
               else "CI 提取" if prompt.startswith(EXTRACT) else "合规判断")
        user=dump(payload)
        with lock:
            serial+=1
            entry=dict(case=case_id,arm=arm,call=serial,stage=stage,
                       messages=[dict(role="system",content=prompt),dict(role="user",content=user)])
            with (out/"prompts.jsonl").open("a",encoding="utf-8") as f:
                f.write(json.dumps(entry,ensure_ascii=False)+"\n")
            print(f"\n[{case_id} · {ARMS[arm]} · {stage} · 调用 {serial}]\nSYSTEM\n{prompt}\nUSER\n{user}",flush=True)
        return client(prompt,payload)
    return send


def report(cases,rows,law,scores):
    lines=["逐题对照（参考答案为实验预标注）"]
    for case,system,raw in zip(cases,rows["system"],rows["raw"]):
        cid,_,_,question,gold,targets=case
        lines.extend(["",f"{cid}　{question}",f"参考判断：{gold}"])
        for article in targets:
            lines.append(law[article].strip())
        for arm,r in (("raw",raw),("system",system)):
            label=ARMS[arm]
            if r.get("error") or r["prediction"] is None:
                lines.append(f"{label}：{r.get('error','未对齐到目标问题')}（完整输出见 {cid}-{arm}.json）")
                continue
            c=r["selected_check"]
            citations="、".join(str(v.get("article","?")) for v in c["citations"]) or "无"
            lines.append(f"{label}：{r['prediction']} ｜ 引用条号 {citations} ｜ 无效引文 {r['invalid_citations']} 条")
            lines.append(f"  {c['issue']}：{c['reason']}")
    lines.extend(["","总体对照（系统组减原文组）","指标 | 原文组 | 系统组 | 差值"])
    diffs={}
    for key,label,unit in [("accuracy","准确率","pp"),("macro_f1","宏 F1","score"),
                            ("grounded_accuracy","有依据的准确率","pp"),("article_recall","目标条号召回率","pp"),
                            ("errors","异常题数","count"),("unmapped","未对齐题数","count"),
                            ("median_total_seconds","中位耗时","s")]:
        a,b=scores["raw"][key],scores["system"][key]
        diff=b-a
        diffs[key]=diff
        if unit=="pp": cells=f"{a:.1%} | {b:.1%} | {100*diff:+.1f} 个百分点"
        elif unit=="score": cells=f"{a:.3f} | {b:.3f} | {diff:+.3f}"
        elif unit=="count": cells=f"{a} | {b} | {diff:+d} 题"
        else: cells=f"{a:.2f} s | {b:.2f} s | {diff:+.2f} s"
        lines.append(f"{label} | {cells}")
    lines.append(f"每组 {len(cases)} 题；宏 F1 固定按四类平均，未出现且未预测的类别记 0。")
    return "\n".join(lines),diffs
