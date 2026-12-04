import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from pipl import history
from pipl.server import LIB
from pipl.analysis import EXTRACT, analyze
from pipl.telemetry import Trace, stats


class ParallelProgress(unittest.TestCase):
    def test_workers_retry_and_final_dependency(self):
        sentences=["甲收集信息。","乙发送信息。","丙修改信息。","丁删除信息。"]
        barrier=threading.Barrier(3,timeout=5)

        def respond(prompt,payload,trace):
            if prompt==EXTRACT:
                return {"activities":[{"quote":q,"action":"使用"} for q in sentences]}
            q=payload["activity"]["quote"]
            retry="上次输出未通过验证" in prompt
            if q in sentences[:3] and not retry:
                barrier.wait()
            if q==sentences[0] and not retry:
                return {"checks":[]}
            if q==sentences[1]:
                raise ValueError("模型服务连接失败")
            node=payload["candidates"][0]["id"]
            check=dict(status="信息不足",issue="用途",reason="待核实",ids=[node],facts=[q],question="用途是什么？")
            if q==sentences[-1]:
                self.assertEqual(len(payload["prior_checks"]),2)
            return {"checks":[check],"perspectives":[dict(role=r,basis=q,evidence=q,risk="待核实",action="核对原文",ids=[node]) for r in ("公司","用户")]}

        with tempfile.TemporaryDirectory() as tmp, patch.object(history,"DB",Path(tmp)/"test.sqlite3"),patch("pipl.analysis.model_call",respond):
            trace=Trace("guest:1","deepseek-flash")
            rows=analyze(LIB,"".join(sentences),trace=trace)
            trace.finish(1,"部分完成")
            snapshot=stats("guest:1",run=trace.id)
            tasks=snapshot["tasks"]
            self.assertEqual([r["id"] for r in rows if not r.get("pending")],["A1","A3","A4"])
            self.assertEqual(len(tasks),4)
            self.assertEqual(snapshot["retries"],1)
            self.assertEqual([e["activity"] for e in tasks if e["state"]=="失败待核验"],[2])
            self.assertEqual(stats("guest:2",run=trace.id)["tasks"],[])
