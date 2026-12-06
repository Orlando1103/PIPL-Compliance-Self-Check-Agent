import json
import re
import urllib.request
import urllib.error
from time import perf_counter
from .config import load_settings, DEEPSEEK_URL, dump
from .prompts import EXTRACT

def model_call(prompt,payload,trace=None,*,model_override=None):
    key, model = load_settings()
    if trace:
        model=trace.model
    elif model_override is not None:
        model=model_override
    if not key:
        raise ValueError("未配置模型密钥，可先使用本地法条检索。")
    base = DEEPSEEK_URL
    body = dict(model=model,response_format={"type":"json_object"},
                messages=[dict(role="system",content=prompt),dict(role="user",content=dump(payload))])
    if prompt.startswith(EXTRACT):
        body["thinking"]={"type":"disabled"}
    req = urllib.request.Request(base+"/chat/completions",data=dump(body).encode(),
              headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"})
    stage="CI 提取" if prompt.startswith(EXTRACT) else "合规判断"
    if "上次输出未通过验证" in prompt:
        stage+="（校验重试）"
    if trace:
        trace.begin(stage)
    start=perf_counter()
    usage=None
    try:
        with urllib.request.urlopen(req,timeout=90) as response:
            answer=json.load(response)
            usage=answer.get("usage")
            msg = answer["choices"][0]["message"]["content"]
    except urllib.error.HTTPError as e:
        raise ValueError(f"模型服务返回 HTTP {e.code}，请检查密钥、模型名及 JSON 输出支持。") from None
    except (OSError, KeyError, IndexError, TypeError) as e:
        raise ValueError("模型服务连接失败或响应格式不兼容。") from e
    finally:
        if trace:
            trace.event(stage,perf_counter()-start,usage,remote=True)
    if not isinstance(msg,str):
        raise TypeError("模型正文不是 JSON 文本")
    msg=msg.strip()
    fenced=re.fullmatch(r"```(?:json)?\s*(.*?)\s*```",msg,re.S|re.I)
    return json.loads(fenced.group(1) if fenced else msg)


