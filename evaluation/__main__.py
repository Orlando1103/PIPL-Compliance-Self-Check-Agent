"""Run the public-case evaluation with python -m evaluation."""
import argparse
import hashlib
import json
import os
from functools import partial
from threading import Event, Lock, Thread
from time import monotonic
from pipl.prompts import EXTRACT
from pipl.telemetry import ALIASES, PRICES
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from pipl.analysis import analyze
from pipl.client import model_call
from pipl.config import ROOT, load_settings
from pipl.retrieval import Library

HERE = ROOT / "evaluation"
REVIEW = """你是报告编码员。本次只评一个争点。通读所有核验项，只返回一个 JSON 对象。
keys 汇总与该争点相关的编号，可以多选或留空。禁止按核验项逐行输出、使用 rows 或返回数组。
relevant_articles 只能填写这些项中实际引用且对该争点确实适切的条号。
标注报告实际表达的外查强度（必须、辅助、笼统、无）。补充案件事实不算外查。
外查须摘录同一相关项 issue/reason/question 中一段连续原话作为 quote；无外查则为空。
specific 仅在原话指出本争点触发外查的具体事项、与核验方向吻合时为 true；
单说遵守有关法规、只报法规名称、只说缺事实均为 false。方向是评分参考，不能用作报告证据。
请严格输出 JSON 对象，格式如下：{"keys":["A1.1"],"relevant_articles":[13],"level":"无","quote":"","specific":false}。"""


PRINT_LOCK = Lock()


def log(message):
    with PRINT_LOCK:
        print(f"[{datetime.now():%H:%M:%S}] {message}", flush=True)


def logged_call(prompt, payload, *, model):
    if prompt == REVIEW:
        stage = "争点评分"
    elif prompt.startswith(EXTRACT):
        stage = "活动提取"
    else:
        stage = f"法条判断（{payload.get('activity', {}).get('action', '活动')}，{len(payload.get('candidates', []))} 个候选单元）"
    if "上次输出未通过验证" in prompt or "validation_error" in payload:
        stage += " / 校验重试"
    start = monotonic()
    done = Event()

    def heartbeat():
        while not done.wait(15):
            log(f"{stage}：仍在等待模型响应，已用 {monotonic()-start:.0f} 秒")

    log(f"{stage}：开始请求模型")
    worker = Thread(target=heartbeat, daemon=True)
    worker.start()
    try:
        answer = model_call(prompt, payload, model_override=model)
    except Exception as exc:
        log(f"{stage}：调用失败（{monotonic()-start:.1f} 秒）：{exc}")
        raise
    finally:
        done.set()
        worker.join()
    log(f"{stage}：模型已返回（{monotonic()-start:.1f} 秒），准备校验")
    return answer


def save(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def findings(report):
    out = []
    for activity in report:
        for i, check in enumerate(activity["checks"], 1):
            articles = {p["article"] for p in activity["provisions"] if p["id"] in check["ids"]}
            out.append(dict(key=f"{activity['id']}.{i}", issue=check["issue"], reason=check["reason"],
                            question=check["question"] or "", articles=sorted(articles)))
    return out


def score(case, checks, rows):
    if not isinstance(rows, list) or len(rows) != len(case["issues"]):
        raise ValueError("评分行数与争点数不符")
    by_key = {c["key"]: c for c in checks}
    scores = []
    for gold, row in zip(case["issues"], rows):
        matched = [by_key[k] for k in row["keys"]]
        cited = {a for c in matched for a in c["articles"]}
        relevant = set(row["relevant_articles"])
        quote, level = row["quote"], row["level"]
        if not relevant <= cited or level not in {"必须","辅助","笼统","无"}:
            raise ValueError("评分含虚构条号或未知外查标签")
        if type(row["specific"]) is not bool or not isinstance(quote, str):
            raise ValueError("评分字段类型错误")
        if level == "无":
            if quote or row["specific"]:
                raise ValueError("无外查却包含证据或具体提示")
        elif not quote.strip() or not any(quote in c[f] for c in matched for f in ("issue","reason","question")):
            raise ValueError("外查原话无法定位")
        scores.append(dict(gold=gold, **row, cited=sorted(cited), hit=sorted(relevant.intersection(gold["articles"]))))
    return scores


def review_case(case, res, call):
    checks = res["checks"]
    scores = []
    res["review"] = []
    for i, issue in enumerate(case["issues"], 1):
        log(f"评分争点 {i}/{len(case['issues'])}：{issue['question']}")
        payload = dict(issue=issue["question"], direction=issue["rubric"], findings=checks)
        for attempt in range(2):
            row = (call(REVIEW, payload) if checks else
                   dict(keys=[], relevant_articles=[], level="无", quote="", specific=False))
            res["review"].append(dict(issue=i, attempt=attempt+1, response=row))
            try:
                if not isinstance(row, dict) or not isinstance(row.get("keys"), list) or not isinstance(row.get("relevant_articles"), list):
                    raise ValueError("应返回一个评分对象，keys 和 relevant_articles 为列表")
                scores.extend(score({"issues":[issue]}, checks, [row]))
                break
            except (TypeError, KeyError, ValueError) as exc:
                if attempt:
                    raise ValueError(f"争点 {i} 两次校验失败：{exc}") from exc
                log(f"争点 {i} 输出未通过校验，重试本争点：{exc}")
                payload["validation_error"] = str(exc)
    res["scores"] = scores


def render(folder, cases, results, model):
    lines = ["PIPL 真实案例评测", f"模型：{model}    案件：{len(cases)}    自动评分，发表前请复核逐项证据。"]
    coverage = []
    required = auxiliary = false_alerts = judged_controls = 0
    relevant_count = cited_count = 0
    details = []
    for c, res in zip(cases, results):
        details.append(f"\n{c['id']}  {c['title']}  |  {res['state']}")
        details.append(c["source"])
        if res.get("error"):
            details.append(res["error"])
        partial = []
        for i, g in enumerate(c["issues"]):
            row = res["scores"][i] if res.get("scores") else None
            hit = row["hit"] if row else []
            partial.append(len(hit)/len(g["articles"]))
            details.append(f"  {g['question']}  参考 {g['articles']}  命中 {hit}  外查预期：{g['external']}")
            if row:
                details.append(f"    核验项 {row['keys']}  引用 {row['cited']}  外查：{row['level']}  原话：{row['quote'] or '—'}")
                relevant_count += len(set(row["relevant_articles"]))
                cited_count += len(row["cited"])
                specific = row["specific"] and row["level"] in {"必须","辅助"}
                required += int(g["external"] == "须查" and specific and row["level"] == "必须")
                auxiliary += int(g["external"] == "辅助" and specific)
                if g["external"] == "无需" and res.get("checks"):
                    judged_controls += 1
                    false_alerts += int(row["level"] == "必须")
        coverage.append(sum(partial)/len(partial))
    labels = [g["external"] for c in cases for g in c["issues"]]
    def ratio(n, d):
        return f"{n}/{d}" if d else "无样本"
    lines += [f"已处理 {len(results)}/{len(cases)} 案；运行或评分失败 {sum('error' in r for r in results)} 案；含待核验 {sum(bool(r.get('pending')) for r in results)} 案。",
              f"按案平均核心条款覆盖率：{sum(coverage)/len(cases):.1%}（失败及尚未完成按零计）",
              f"对齐项内条号适切率：{ratio(relevant_count, cited_count)}（仅含成功编码的争点－条号组合）",
              f"必要外查准确提示：{ratio(required, labels.count('须查'))}；辅助外查具体提示：{ratio(auxiliary, labels.count('辅助'))}",
              f"无需外查却称必须外查：{ratio(false_alerts, judged_controls)}（全部无需外查争点 {labels.count('无需')} 个）"]
    summary = "\n".join(lines)
    (folder/"报告.txt").write_text(summary+"\n"+"\n".join(details), encoding="utf-8-sig")
    return summary


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--check", action="store_true", help="离线检查数据和法规索引")
    cli.add_argument("--rescore", type=Path, help="只补评已保存的单案 JSON，使用该次设置快照")
    cli.add_argument("--output-root", type=Path, default=ROOT/"experiment_results")
    cli.add_argument("--count", type=int, choices=range(1, 11), default=10)
    cli.add_argument("--model", choices=sorted(PRICES), help="选择与网页相同的模型；默认使用网页的系统默认模型")
    args = cli.parse_args()
    if args.rescore:
        source = args.rescore.resolve()
        snapshot = json.loads((source.parent/"设置.json").read_text(encoding="utf-8-sig"))
        case = next((c for c in snapshot["cases"] if c["id"] == source.stem), None)
        if case is None:
            cli.error("文件名与原运行案件编号不匹配")
        old = json.loads(source.read_text(encoding="utf-8-sig"))
        res = {k:old[k] for k in ("scene","report","checks","pending")}
        model = args.model or snapshot["model"]
        folder = args.output_root/("rescore-"+source.stem+"-"+uuid4().hex[:8])
        folder.mkdir(parents=True)
        save(folder/"设置.json", {**snapshot, "model":model, "cases":[case], "source":str(source), "reviewer":REVIEW})
        try:
            review_case(case, res, partial(logged_call, model=model))
            res["state"] = "有待核验项" if res["pending"] else "完成"
        except (TypeError, KeyError, ValueError, OSError) as exc:
            res.update(error=str(exc), state="补评失败")
        save(folder/source.name, res)
        print(render(folder, [case], [res], model), "\n结果目录：", folder, flush=True)
        if "error" in res:
            raise SystemExit(1)
        return
    log("正在读取案例并校验法规索引")
    raw = (HERE/"cases.json").read_bytes()
    cases = json.loads(raw)
    lib = Library()
    indexed = {n["attributes"]["article_no"] for n in lib.units.values()}
    if len(cases) != 10 or len({c["id"] for c in cases}) != 10:
        raise ValueError("案件编号或数量不正确")
    for c in cases:
        if not 1 <= len(c["facts"].strip()) <= 6000 or not c["source"].startswith("https://") or not c["issues"]:
            raise ValueError(c["id"])
        for g in c["issues"]:
            if not g["articles"] or not set(g["articles"]) <= indexed or g["external"] not in {"须查","辅助","无需"}:
                raise ValueError(g)
    if args.check:
        print("离线检查通过：10 案，12 个争点，全部参考条号存在于项目索引。")
        return
    key, model = load_settings()
    if not key:
        cli.error("请先按主程序说明配置模型密钥。")
    model = args.model or ALIASES.get(model, model)
    call = partial(logged_call, model=model)
    log(f"分析和评分使用 {model}，分析输入为原始案情")
    cases = cases[:args.count]
    folder = args.output_root/("cases-"+datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid4().hex[:6])
    folder.mkdir(parents=True)
    save(folder/"设置.json", dict(model=model, dataset_sha256=hashlib.sha256(raw).hexdigest(),
                                 cases=cases, input_mode="facts_only", reviewer=REVIEW))
    results = []
    (folder/"报告.txt").write_text(f"实验已启动，共 {len(cases)} 案。尚无已完成案件；每案结束后更新本报告。\n", encoding="utf-8-sig")
    log(f"设置和初始报告已保存到 {folder}")
    for index, c in enumerate(cases, 1):
        log(f"第 {index}/{len(cases)} 案：{c['title']}，开始分析")
        res = dict(state="分析中")
        path = folder/(c["id"]+".json")
        try:
            res["scene"] = c["facts"]
            report = analyze(lib, res["scene"], call=call)
            res.update(report=report, checks=findings(report), pending=[r["pending"] for r in report if r.get("pending")])
            res["state"] = "评分中"
            save(path, res)
            log(f"已保存 {path.name}：{len(res['checks'])} 个核验项，{len(res['pending'])} 个待核验项")
            for reason in res["pending"]:
                log(f"待核验：{reason}")
            review_case(c, res, call)
            res["state"] = "有待核验项" if res["pending"] else "完成"
        except (ValueError, TypeError, KeyError, IndexError, OSError) as exc:
            res.update(error=str(exc), state=res["state"]+"失败")
            log(f"{res['state']}：{exc}")
        save(path, res)
        results.append(res)
        summary = render(folder, cases, results, model)
        log(f"第 {index}/{len(cases)} 案结束（{res['state']}），已更新 {path.name} 和 报告.txt")
    print(summary, "\n结果目录：", folder)
    if any("error" in r or not r.get("checks") for r in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
