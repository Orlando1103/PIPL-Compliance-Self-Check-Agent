import json
import unittest
from pipl.server import LIB,overview
from pipl.analysis import EXTRACT,analyze

SCENE = """2021年1月15日，某科技公司通过线下合作体验店收集罗某两个手机号码。
罗某在账号登录页面填写“职业”“学习目的”和中英文名，不填写则无法继续登录。
罗某诉称：网站未告知收集政策，未经允许发送营销短信。罗某要求查阅、复制个人信息。
某科技公司辩称：推荐内容是网站基本功能，罗某主动填写信息即同意收集。"""


class Recovery(unittest.TestCase):
    def test_disputed_case_repairs_only_one(self):
        seen=[]
        def call(prompt,payload):
            if prompt==EXTRACT:
                return {"activities":[{"action":"收集","quote":"S1"},{"action":"创建账号","quote":"改写的句子"}]}
            if prompt.startswith(EXTRACT):
                self.assertEqual(payload["invalid_activity"]["action"],"创建账号")
                self.assertIn("quote",payload["validation_error"])
                return {"activities":[{"action":"创建账号","quote":"S2"}]}
            a=payload["activity"]
            seen.append(a["quote"])
            doc=payload["candidates"][0]["id"]
            check=dict(status="信息不足",reason="需核实时间",issue="时间适用性",question="行为是否持续？",ids=[doc],facts=[a["quote"]])
            return dict(checks=[check],perspectives=[dict(role=r,risk="待核实",basis="来自案情",evidence=a["quote"],action="核对日期",ids=[doc]) for r in ("公司","罗某")])
        result=analyze(LIB,SCENE,call)
        self.assertEqual(len(seen),2)
        self.assertEqual(result[1]["ci"]["action_detail"],"创建账号")
        self.assertTrue(all(q in SCENE for q in seen))
        self.assertFalse(any(row.get("pending") for row in result))

    def test_outage_and_invalid_json(self):
        for error in [ValueError("模型服务连接失败"),json.JSONDecodeError("bad","",0)]:
            def fail(*args):raise error
            result=analyze(LIB,SCENE,fail)
            self.assertEqual(result[0]["source"],SCENE)
            self.assertTrue(result[0]["provisions"])
            self.assertIn("尚无可验证",overview(result))

    def test_unverified_advice_preserves_valid_check(self):
        def call(prompt,payload):
            if prompt==EXTRACT:return {"activities":[{"action":"收集","quote":"S1"}]}
            return {"checks":[dict(issue="范围",status="信息不足",reason="范围待核",facts=[],ids=[payload["candidates"][0]["id"]],question="何种目的？")]}
        result=analyze(LIB,SCENE,call)
        self.assertTrue(result[0]["checks"])
        self.assertTrue(result[1]["pending"])
        self.assertIn("部分",overview(result))
