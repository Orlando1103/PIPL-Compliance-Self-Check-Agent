"""运行 python -m unittest -v 验证本地链路；测试模型仅用于协议回归。"""
import json
import threading
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
from pipl.server import Handler, LIB
from pipl.analysis import EXTRACT, analyze

PREFIX = "商城向自行决定营销目的和方式的乙公司提供会员手机号。"
U2 = "pipl_2021.art23.p1.u2"


def fixture(scene):
    def role(entity,role_id):
        return dict(entity=entity,roles=[role_id],state="确定",quote=entity)
    def fact(value):
        return dict(value=value,quote=value)
    return dict(quote=PREFIX,action="向其他处理者提供",sender_role=role("商城","handler"),
        receiver_role=role("乙公司","other_handler"),subject_role=role("会员","subject"),
        transmitted_attribute=fact("手机号"),purpose=fact("营销"),legal_basis=fact(None),
        consent_form=fact("未单独同意" if "未单独同意" in scene else None),
        sender_is_subject=False,receiver_is_subject=False)


class Pipeline(unittest.TestCase):
    def test_consent_pair(self):
        for suffix,status in [("会员未单独同意。","未满足"),("是否取得单独同意未说明。","信息不足")]:
            scene = PREFIX+suffix

            def stand_in(prompt,payload):
                if prompt == EXTRACT:
                    return {"activities":[fixture(scene)]}
                docs = {d["id"]:d for d in payload["candidates"]}
                self.assertIn(U2,docs)
                self.assertIn("pipl_2021.art23.p1.u1",docs)
                self.assertIn("pipl_2021.art13.p1.item2.u1",docs)
                return {"perspectives":[dict(role=r,basis="参与提供",evidence=PREFIX,risk="同意可能不足",action="核实授权记录",ids=[U2]) for r in ("商城","会员")],"checks":[dict(status=status,issue="单独同意",reason="对照测试结论",
                    facts=[suffix],ids=[U2],question="是否取得单独同意？" if status=="信息不足" else None)]}
            row = analyze(LIB,scene,stand_in)[0]
            self.assertEqual(row["checks"][0]["status"],status)
            self.assertEqual(row["provisions"][0]["quote"],"并取得个人的单独同意。")

    def test_bad_citation(self):
        def invalid(prompt,payload):
            if prompt == EXTRACT:
                return {"activities":[fixture(PREFIX)]}
            return {"checks":[dict(status="满足",issue="测试",reason="测试",ids=["invented"],facts=[PREFIX],question=None)]}
        row=analyze(LIB,PREFIX,invalid)[0]
        self.assertTrue(row["pending"])
        self.assertFalse(row["checks"])

    def test_bad_quote(self):
        a = fixture(PREFIX)
        a["subject_role"]["quote"]="伪造的原句"
        row=analyze(LIB,PREFIX,lambda *args:{"activities":[a]})[0]
        self.assertIn("subject_role.quote",row["pending"])
        self.assertNotIn("伪造的原句",row["source"])

    def test_http(self):
        with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
            thread = threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                with urlopen(base) as r:
                    self.assertIn("业务场景",r.read().decode())
                for path,mime in [("/assets/app.js","text/javascript"),("/assets/app.css","text/css")]:
                    with urlopen(base+path) as asset:
                        self.assertEqual(asset.headers.get_content_type(),mime)
                        self.assertTrue(asset.read())
                data=json.dumps({"scenario":"单独同意"}).encode()
                req=Request(base+"/api/search",data=data,headers={"Content-Type":"application/json"})
                with urlopen(req) as r:
                    self.assertTrue(json.load(r)["result"])
                req.add_header("Origin","https://unrelated.example")
                with self.assertRaises(HTTPError) as e:
                    urlopen(req)
                self.assertEqual(e.exception.code,403)
            finally:
                server.shutdown()
                thread.join()
