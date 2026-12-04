"""以 python app.py 启动本地应用。"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from http.cookies import SimpleCookie
from .accounts import session, TTL
from .history import records
from . import telemetry
import argparse
import json
import webbrowser
from .analysis import analyze
from .retrieval import Library
from .config import ROOT, dump, load_settings, DEEPSEEK_URL

LIB = Library()


def overview(rows):
    if any(row.get("pending") for row in rows):
        return "部分内容仍待核验。下列统计只覆盖引文与字段通过校验的事项。" if any(row["checks"] for row in rows) else "尚无可验证的法律结论。下列候选法条供人工核对。"
    checks = [c for row in rows for c in row["checks"]]
    parts = []
    for status, prefix in [("未满足","已发现未满足的义务"),("信息不足","仍需核实"),("满足","已有事实支持")]:
        issues = list(dict.fromkeys(c["issue"] for c in checks if c["status"]==status))
        if issues:
            parts.append(prefix+"包括"+"、".join(issues[:2])+("等" if len(issues)>2 else "")+"。")
    return "".join(parts) or ("本次候选事项均不适用于所述活动。" if checks else "尚未识别到可核验活动。")


class Handler(BaseHTTPRequestHandler):
    def token(self,name):
        cookies=SimpleCookie(self.headers.get("Cookie",""))
        return cookies[name].value if name in cookies else ""

    def set_token(self,name,value):
        self.cookie_header=f"{name}={value}; Path=/; HttpOnly; SameSite=Strict; Max-Age={TTL if value else 0}"

    def owner(self):
        for name in ("account","guest"):
            value=session(self.token(name))
            if value:
                return value
        token,value=session(action="guest")
        self.set_token("guest",token)
        return value

    def log_message(self,*args):
        pass  # 真实场景不写入访问日志

    def send(self,status,body,mime="application/json"):
        raw = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type",mime+"; charset=utf-8")
        self.send_header("Content-Length",str(len(raw)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","DENY")
        if hasattr(self,"cookie_header"):
            self.send_header("Set-Cookie",self.cookie_header)
        self.end_headers()
        self.wfile.write(raw)

    def local(self):
        return self.headers.get("Host") in {f"127.0.0.1:{self.server.server_port}",f"localhost:{self.server.server_port}"}

    def do_GET(self):
        if not self.local():
            return self.send(403,"{}")
        assets={"/assets/app.css":("app.css","text/css"),"/assets/app.js":("app.js","text/javascript")}
        if self.path in assets:
            name,mime=assets[self.path]
            return self.send(200,(ROOT/"web"/name).read_text(encoding="utf-8"),mime)
        if self.path == "/":
            return self.send(200,(ROOT/"web"/"index.html").read_text(encoding="utf-8-sig"),"text/html")
        if self.path == "/api/records":
            return self.send(200,dump(records("list",owner=self.owner())))
        if self.path.startswith("/api/records/"):
            try:
                row=records("get",owner=self.owner(),key=int(self.path.rsplit("/",1)[1]))
                return self.send(200,dump({**row,"overview":overview(row["result"])}))
            except (ValueError, KeyError):
                return self.send(404,dump(dict(error="记录不存在")))
        if self.path.split("?")[0] == "/api/stats":
            from urllib.parse import parse_qs
            record=parse_qs(urlsplit(self.path).query).get("record",[None])[0]
            return self.send(200,dump(telemetry.stats(self.owner(),record,parse_qs(urlsplit(self.path).query).get("run",[None])[0])))
        if self.path == "/api/config":
            try:
                key, model = load_settings()
                error = None
            except ValueError as exc:
                key, model, error = "", "", str(exc)
            owner=self.owner()
            return self.send(200,dump(dict(models=list(telemetry.PRICES),avatar=telemetry.avatar(owner),username=owner[5:] if owner.startswith("user:") else None,ready=bool(key),model=telemetry.preferred(owner,model),error=error,
                provider=urlsplit(DEEPSEEK_URL).hostname,roles=LIB.roles)))
        self.send(404,"{}")

    def do_POST(self):
        if not self.local() or self.headers.get("Origin") not in (None,"http://"+self.headers["Host"]):
            return self.send(403,"{}")
        if self.headers.get_content_type()!="application/json":
            return self.send(415,"{}")
        if self.path not in ("/api/search","/api/analyze","/api/avatar","/api/model","/api/login","/api/register","/api/logout","/api/rename","/api/delete"):
            return self.send(404,"{}")
        try:
            length = int(self.headers.get("Content-Length",0))
            if not 0 < length <= 120000:
                raise ValueError("请求长度超限")
            body = json.loads(self.rfile.read(length))
            if self.path == "/api/avatar":
                telemetry.avatar(self.owner(),body["image"])
                return self.send(200,"{}")
            if self.path == "/api/model":
                telemetry.choose(self.owner(),body["model"])
                return self.send(200,"{}")
            if self.path in ("/api/login","/api/register","/api/logout"):
                action=self.path[5:]
                if action=="logout":
                    session(self.token("account"),"logout")
                    self.set_token("account","")
                else:
                    token,_=session(action=action,name=body.get("name"),password=body.get("password"))
                    self.set_token("account",token)
                return self.send(200,"{}")
            if self.path in ("/api/rename","/api/delete"):
                if not isinstance(body,dict) or type(body.get("id")) is not int:
                    raise ValueError("无效的记录编号")
                records(self.path.split("/")[-1],owner=self.owner(),key=body["id"],title=body.get("title"))
                return self.send(200,"{}")
            scene = body.get("scenario") if isinstance(body,dict) else None
            if not isinstance(scene,str) or not 1 <= len(scene.strip()) <= 6000:
                raise ValueError("请输入 1 至 6000 字的场景")
            if self.path.endswith("/search"):
                result = [LIB.provision(i) for i in LIB.search(scene)]
            else:
                owner=self.owner()
                trace=telemetry.Trace(owner,telemetry.preferred(owner,load_settings()[1]),body.get("run_id"))
                key=None
                try:
                    result=analyze(LIB,scene,trace=trace)
                    title=scene.strip().split("。")[0][:32] or "场景咨询"
                    key=records("create",owner=owner,title=title,scene=scene,result=result)
                finally:
                    trace.finish(key,("部分完成" if any(r["checks"] for r in result) else "待核验") if key and any(r.get("pending") for r in result) else None)
                return self.send(200,dump(dict(result=result,id=key,title=title,overview=overview(result))))
            self.send(200,dump(dict(result=result)))
        except KeyError:
            self.send(404,dump(dict(error="记录不存在")))
        except ValueError as e:
            self.send(400,dump(dict(error=str(e))))
        except Exception:
            telemetry.logger.exception("Unexpected error handling %s",self.path.split("?")[0])
            self.send(500,dump(dict(error="服务处理失败，请查看配置并重试。")))


def main():
    telemetry.configure_logging()
    parser = argparse.ArgumentParser()
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--no-browser",action="store_true")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1",args.port),Handler) as server:
        url=f"http://127.0.0.1:{server.server_port}"
        print("隐私合规自查智能体  "+url,flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        server.serve_forever()
