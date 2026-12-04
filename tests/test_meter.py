import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import base64,struct,zlib
from pipl import history,telemetry
from pipl.accounts import session

class MeterTest(unittest.TestCase):
    def test_usage_ownership_and_avatar(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(history,'DB',Path(tmp)/'test.db'):
            _,owner=session(action="register",name="会员",password="password123")
            telemetry.choose(owner,"deepseek-v4-pro")
            self.assertEqual(telemetry.preferred(owner,"deepseek-flash"),"deepseek-v4-pro")
            run=telemetry.Trace(owner,"deepseek-v4-pro")
            run.begin("CI 提取")
            run.event("CI 提取",1,dict(prompt_tokens=100,prompt_cache_hit_tokens=20,completion_tokens=10),True)
            run.event("合规判断",2,None,True)
            run.finish(7)
            stats=telemetry.stats(owner,7)
            self.assertEqual(stats["totals"]["i"],100)
            self.assertEqual(stats["totals"]["o"],10)
            self.assertEqual(stats["totals"]["missing"],1)
            self.assertGreater(stats["totals"]["ci"],0)
            self.assertEqual(len(stats["stages"]),2)
            self.assertIsNone(telemetry.stats("guest:other",7)["trace"])
            def chunk(tag,data):
                return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data))
            pic=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack(">IIBBBBB",96,96,8,0,0,0,0))+chunk(b'IDAT',zlib.compress(bytes(97*96)))+chunk(b'IEND',b'')
            avatar=base64.b64encode(pic).decode()
            self.assertEqual(telemetry.avatar(owner,avatar),avatar)
            _,other=session(action="register",name="第二位",password="password123")
            self.assertFalse(telemetry.avatar(other))
