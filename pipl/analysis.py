from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
import re
import json
from .prompts import EXTRACT, JUDGE
from .client import model_call
from .ci import ACTIONS, SLOTS, FIELDS, STATUSES

def require(condition):
    if not condition:
        raise ValueError("模型输出未通过结构、原句或引用校验")


def quoted(q,source):
    return isinstance(q,str) and bool(q.strip()) and q in source


def checked_call(call,prompt,payload,validate,on_retry=None):
    for attempt in range(2):
        try:
            result = call(prompt,payload)
            return validate(result)
        except (KeyError,TypeError,AttributeError,IndexError,json.JSONDecodeError) as exc:
            reason="模型 JSON 格式或字段异常："+type(exc).__name__
        except ValueError as e:
            if str(e) != "模型输出未通过结构、原句或引用校验":
                raise
            reason=str(e)
        if attempt==0 and on_retry:
            on_retry(reason)
        prompt += "\n上次输出未通过验证，请严格检查必需字段、原文连续摘录和允许的ID。"
    raise ValueError("模型两次输出均未通过校验，请缩短场景或更换模型。")


def normalize_activity(item,scene,lib):
    """Canonicalize harmless variations; never substitute invented evidence."""
    if not isinstance(item,dict):
        raise ValueError("活动应为对象")
    def evidence(value,path):
        if not isinstance(value,str) or not value.strip():
            raise ValueError(path+" 缺少原文证据")
        q=value.strip()
        if q in scene:
            return q
        # 仅允许空白差异，返回原文片段而非模型改写。
        tokens=re.findall(r"\S",q)
        if tokens and len(tokens)<=len(scene):
            flat="".join(tokens)
            offsets=[i for i,c in enumerate(scene) if not c.isspace()]
            pos="".join(scene[i] for i in offsets).find(flat)
            if pos>=0:
                return scene[offsets[pos]:offsets[pos+len(flat)-1]+1]
        raise ValueError(path+" 不是场景中的连续原句")
    a=dict(quote=evidence(item.get("quote"),"quote"))
    action=item.get("action")
    if not isinstance(action,str) or not action.strip():
        raise ValueError("action 缺少行为")
    a["action"]=action if action in ACTIONS else "其他"
    if a["action"]=="其他":
        a["action_detail"]=action
    labels={label:key for key,label in lib.roles.items()}
    for k in SLOTS:
        v=item.get(k)
        if v is None:v={}
        if not isinstance(v,dict):raise ValueError(k+" 应为角色对象")
        entity=v.get("entity")
        if entity is not None and not isinstance(entity,str):raise ValueError(k+".entity 格式错误")
        ids=v.get("roles") or []
        if isinstance(ids,str):ids=[ids]
        if not isinstance(ids,list) or not all(isinstance(i,str) for i in ids):raise ValueError(k+".roles 格式错误")
        roles=[labels.get(i,i) for i in ids]
        if any(i not in lib.roles for i in roles):raise ValueError(k+".roles 含未知角色")
        state=v.get("state")
        if roles and state not in ("候选","确定"):state="候选"
        if not roles and state!="不适用":state="未知"
        q=evidence(v.get("quote"),k+".quote") if roles or entity or v.get("quote") else None
        a[k]=dict(entity=entity,roles=roles,state=state,quote=q)
    for k in FIELDS:
        v=item.get(k)
        if v is None:v={}
        if not isinstance(v,dict):raise ValueError(k+" 应为事实对象")
        value=v.get("value")
        if value is not None and not isinstance(value,str):raise ValueError(k+".value 格式错误")
        q=evidence(v.get("quote"),k+".quote") if value or v.get("quote") else None
        a[k]=dict(value=value,quote=q)
    for k in ("sender_is_subject","receiver_is_subject"):
        a[k]=item.get(k) if type(item.get(k)) is bool else None
    return a


def analyze(lib,scene,call=model_call,trace=None):
    if trace is not None:
        call=lambda prompt,payload: model_call(prompt,payload,trace)
    rows=[]
    reports=[]
    pending=[]
    excerpts={f"S{i}":m.group().strip() for i,m in enumerate(re.finditer(r"[^。！？；\n]+[。！？；]?",scene),1) if m.group().strip()}
    args=dict(scenario=scene,roles=lib.vocab,actions=ACTIONS,evidence_sentences=excerpts)
    def read_activity(item):
        # Model can reference a numbered original sentence instead of copying legal prose.
        if isinstance(item,dict):
            item=dict(item)
            for k in ("quote",*SLOTS,*FIELDS):
                v=item.get(k)
                if k=="quote" and isinstance(v,str):
                    item[k]=excerpts.get(v,v)
                elif isinstance(v,dict) and isinstance(v.get("quote"),str):
                    item[k]={**v,"quote":excerpts.get(v["quote"],v["quote"])}
        return normalize_activity(item,scene,lib)
    def unresolved(source,reason,activity=None):
        provisions=[lib.provision(i) for i in lib.search(source,limit=3)]
        pending.append(dict(id=f"待核验{len(pending)+1}",pending=reason,source=source,
                            ci=activity,checks=[],provisions=provisions))
    try:
        def envelope(obj):
            require(isinstance(obj["activities"],list))
            return obj["activities"]
        raw=checked_call(call,EXTRACT,args,envelope)
    except ValueError as exc:
        unresolved(scene,"CI 提取未完成："+str(exc))
        return pending
    if not raw:
        unresolved(scene,"未识别到可核验活动。可补充参与方、信息类型或具体行为。")
    repairs_left=4
    for number,item in enumerate(raw,1):
        try:
            activity=read_activity(item)
        except ValueError as err:
            issue=f"活动 {number}：{err}"
            if repairs_left==0:
                q=item.get("quote") if isinstance(item,dict) else None
                unresolved(q if quoted(q,scene) else scene,issue+"；其余待核验内容保留。")
                continue
            repairs_left-=1
            focused=dict(args,invalid_activity=item,validation_error=issue)
            try:
                repair=call(EXTRACT+"\n上次输出未通过验证。只修复 invalid_activity 中报告的字段，返回仅含这一活动的 activities 数组。",focused)
                require(isinstance(repair["activities"],list) and len(repair["activities"])==1)
                activity=read_activity(repair["activities"][0])
            except (TypeError,KeyError,IndexError,AttributeError,ValueError) as exc:
                q=item.get("quote") if isinstance(item,dict) else None
                unresolved(q if quoted(q,scene) else scene,issue+"；修复未通过："+str(exc))
                continue
        if activity not in rows:
            rows.append(activity)
    if trace:
        trace.plan(rows)
    def judge(pair):
        index,a=pair
        def log(state,detail=""):
            if trace:
                trace.log(state,detail)
        if trace:
            trace.worker.index=index
            trace.worker.action=a["action"]
        if trace:
            trace.begin("法条检索与补全")
        start=perf_counter()
        docs = lib.evidence(a)
        if trace:
            trace.event("法条检索与补全",perf_counter()-start)
        log("判断中","候选规范单元 "+str(len(docs))+" 个")
        lookup = {d["id"]:d for d in docs}
        def checks(obj):
            items = obj["checks"]
            require(isinstance(items,list) and items)
            for item in items:
                require(item["status"] in STATUSES and all(isinstance(item[k],str) and item[k].strip() for k in ("issue","reason")))
                require(isinstance(item["ids"],list) and item["ids"] and all(i in lookup for i in item["ids"]))
                require(isinstance(item["facts"],list) and all(quoted(q,scene) for q in item["facts"]))
                require(item["status"]=="信息不足" or bool(item["facts"]))
                require(item["question"] is None or isinstance(item["question"],str))
                require(item["status"]!="信息不足" or bool(item["question"]))
            return items
        prompt=JUDGE
        payload=dict(scenario=scene,activity=a,candidates=docs)
        final=index==len(rows)
        if final:
            prompt += """
同时给出本次咨询的 perspectives 数组，包含两个不同的可能咨询方视角。结合整段场景、
第一人称措辞、参与关系和此前核验结果选取最可能的两个，明确是推测。不要固定选公司与消费者。
每项结构为 {"role":"具体咨询方","basis":"说明选择依据","evidence":"场景连续原句",
"risk":"该方的具体风险或待核实条件","action":"该方可采取的具体措施","ids":["相关核验项已引用的节点ID"]}。
对承担义务者给出违规预警与整改动作；对受影响者说明权益风险、留证和适当维权步骤。
区分已发现问题与条件性风险，不虚构处罚、救济期限或已发生损害。每字段一至两句。"""
            payload["prior_checks"]=[c for r in reports for c in r["checks"]]
        def validate(obj):
            items=checks(obj)
            if not final:
                return items,[]
            views=obj["perspectives"]
            require(isinstance(views,list) and len(views)==2)
            allowed={i for c in items+payload["prior_checks"] for i in c["ids"]}
            for view in views:
                require(all(isinstance(view[k],str) and view[k].strip() for k in ("role","basis","risk","action")))
                require(quoted(view["evidence"],scene) and isinstance(view["ids"],list) and view["ids"] and all(i in allowed for i in view["ids"]))
            require(views[0]["role"].strip()!=views[1]["role"].strip())
            return items,views
        retained=[]
        def retain_checks(obj):
            items=obj["checks"]
            require(isinstance(items,list) and items)
            invalid=False
            for item in items:
                try:
                    checks({"checks":[item]})
                except (TypeError,KeyError,ValueError):
                    invalid=True
                else:
                    if item not in retained:
                        retained.append(item)
            require(not invalid)
            return validate(obj)
        warning=None
        try:
            items,views=checked_call(call,prompt,payload,retain_checks,lambda why:log("校验重试",why))
        except ValueError as exc:
            if not retained:
                log("失败待核验",str(exc))
                return None,(a["quote"],f"A{index} 未形成可验证的法律判断："+str(exc),a)
            items,views=retained,[]
            warning=(a["quote"],f"A{index} 部分核验项或角色建议未通过验证："+str(exc),a)
        cited = dict.fromkeys(i for item in items for i in item["ids"])
        report=dict(id=f"A{index}",ci=a,checks=items,provisions=[lookup[i] for i in cited])
        if final:
            report["perspectives"]=views
        log("部分完成" if warning else "完成",f"已验证 {len(items)} 项")
        return report,warning

    def collect(outcome):
        report,warning=outcome
        if report:
            reports.append(report)
        if warning:
            unresolved(*warning)

    jobs=list(enumerate(rows,1))
    if jobs:
        # The final judgment also generates advice grounded in preceding validated checks.
        if jobs[:-1]:
            with ThreadPoolExecutor(max_workers=min(3,len(jobs)-1)) as pool:
                for outcome in pool.map(judge,jobs[:-1]):
                    collect(outcome)
        collect(judge(jobs[-1]))
    return reports+pending
