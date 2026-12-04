"""Persist measurements per identity. Prices are RMB per million tokens."""
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from time import perf_counter, time
import base64
import logging
from logging.handlers import RotatingFileHandler
import sqlite3
import struct
from threading import local
import uuid
from . import history

logger = logging.getLogger("pipl.runtime")


def configure_logging():
    if logger.handlers:
        return
    directory = history.DB.parent / "logs"
    directory.mkdir(exist_ok=True)
    handler = RotatingFileHandler(directory / "runtime.log", maxBytes=2_000_000,
                                 backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(threadName)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


PRICES = {"deepseek-flash":(.04,2,8), "deepseek-v4-pro":(.30,9,27)}
ALIASES = {"deepseek-v4-flash":"deepseek-flash","deepseek-v4-flash-vision-exp":"deepseek-flash"}


@contextmanager
def connection():
    with closing(sqlite3.connect(history.DB)) as db, db:
        db.row_factory=sqlite3.Row
        db.execute("CREATE TABLE IF NOT EXISTS preferences(owner TEXT PRIMARY KEY,model TEXT)")
        db.execute("""CREATE TABLE IF NOT EXISTS traces(id TEXT PRIMARY KEY,owner TEXT,model TEXT,
                    record_id INTEGER,state TEXT,total REAL DEFAULT 0,active TEXT,since REAL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS measurements(run TEXT,stage TEXT,seconds REAL,
                   input_tokens INTEGER,output_tokens INTEGER,input_cost REAL,output_cost REAL,missing INTEGER)""")
        db.execute("""CREATE TABLE IF NOT EXISTS judgment_log(run TEXT,activity INTEGER,
                   action TEXT,state TEXT,detail TEXT,stamp REAL)""")
        db.execute("CREATE INDEX IF NOT EXISTS judgment_run ON judgment_log(run,activity)")
        yield db


def preferred(owner,default):
    with connection() as db:
        r=db.execute("SELECT model FROM preferences WHERE owner=?",(owner,)).fetchone()
    return r[0] if r else ALIASES.get(default,default)


def choose(owner,model):
    if model not in PRICES:
        raise ValueError("请选择支持的模型")
    with connection() as db:
        db.execute("INSERT OR REPLACE INTO preferences VALUES (?,?)",(owner,model))


def avatar(owner, value=None):
    if not owner.startswith("user:"):
        if value is None:return ""
        raise ValueError("请先登录")
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if "avatar" not in {r[1] for r in db.execute("PRAGMA table_info(users)")}:
            db.execute("ALTER TABLE users ADD COLUMN avatar TEXT DEFAULT ''")
        if value is not None:
            raw=base64.b64decode(value,validate=True)
            if len(raw)>65000 or len(raw)<32 or raw[:16]!=b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR' or struct.unpack(">II",raw[16:24])!=(96,96):
                raise ValueError("头像需为 96×96 PNG")
            db.execute("UPDATE users SET avatar=? WHERE name=?",(value,owner[5:]))
        return db.execute("SELECT avatar FROM users WHERE name=?",(owner[5:],)).fetchone()[0]


class Trace:
    def __init__(self,owner,model,run_id=None):
        self.id=uuid.UUID(run_id).hex if run_id else uuid.uuid4().hex
        self.worker=local()
        self.model=model
        self.start=perf_counter()
        with connection() as db:
            db.execute("INSERT INTO traces(id,owner,model,state) VALUES (?,?,?,?)",(self.id,owner,model,"进行中"))

    def plan(self,rows):
        logger.info("run=%s model=%s tasks=%d",self.id,self.model,len(rows))
        with connection() as db:
            db.execute("UPDATE traces SET active=NULL,since=NULL WHERE id=?",(self.id,))
            db.executemany("INSERT INTO judgment_log VALUES (?,?,?,?,?,?)",
                [(self.id,i,a["action"],"排队","",time()) for i,a in enumerate(rows,1)])

    def log(self,state,detail=""):
        level=logging.WARNING if state in ("校验重试","部分完成","失败待核验") else logging.INFO
        logger.log(level,"run=%s activity=A%d state=%s detail=%s",self.id,self.worker.index,state,detail)
        with connection() as db:
            db.execute("INSERT INTO judgment_log VALUES (?,?,?,?,?,?)",
                (self.id,self.worker.index,self.worker.action,state,detail,time()))

    def begin(self,stage):
        if getattr(self.worker,"index",None):
            return
        with connection() as db:
            db.execute("UPDATE traces SET active=?,since=? WHERE id=?",(stage,time(),self.id))

    def event(self,stage,seconds,usage=None,remote=False):
        logger.info("run=%s stage=%s elapsed=%.3fs",self.id,stage,seconds)
        usage=usage or {}
        incoming=usage.get("prompt_tokens",0)
        outgoing=usage.get("completion_tokens",0)
        hit=min(incoming,usage.get("prompt_cache_hit_tokens",0))
        if remote and getattr(self.worker,"index",None):
            self.log("响应结束",f"{stage} · {seconds:.2f} 秒 · 输入 {incoming} / 输出 {outgoing} tokens" if usage else f"{stage} · {seconds:.2f} 秒 · 未收到用量")
        now=datetime.now(timezone(timedelta(hours=8)))
        peak=now.weekday()<5 and (9<=now.hour<12 or 14<=now.hour<18)
        rate=PRICES.get(self.model)
        factor=(1 if peak else .5)/1_000_000
        inp=(hit*rate[0]+(incoming-hit)*rate[1])*factor if rate else 0
        out=outgoing*rate[2]*factor if rate else 0
        missing=int(remote and (not rate or "prompt_tokens" not in usage or "completion_tokens" not in usage))
        with connection() as db:
            db.execute("INSERT INTO measurements VALUES (?,?,?,?,?,?,?,?)",(self.id,stage,seconds,incoming,outgoing,inp,out,missing))

    def finish(self,key,state=None):
        logger.info("run=%s record=%s outcome=%s wall=%.3fs",self.id,key,state or ("完成" if key else "失败"),perf_counter()-self.start)
        with connection() as db:
            db.execute("UPDATE traces SET active=NULL,since=NULL,state=?,record_id=?,total=? WHERE id=?",(state or ("完成" if key else "失败"),key,perf_counter()-self.start,self.id))


def stats(owner,record=None,run=None):
    with connection() as db:
        totals=dict(db.execute("""SELECT coalesce(sum(input_tokens),0) AS i,coalesce(sum(output_tokens),0) AS o,
          coalesce(sum(input_cost),0) AS ci,coalesce(sum(output_cost),0) AS co,coalesce(sum(missing),0) AS missing
          FROM measurements JOIN traces ON traces.id=run WHERE owner=?""",(owner,)).fetchone())
        sql="SELECT * FROM traces WHERE owner=?"
        params=[owner]
        if record is not None:
            sql+=" AND record_id=?"
            params.append(record)
        if run:
            sql+=" AND id=?"
            params.append(run)
        trace=db.execute(sql+" ORDER BY rowid DESC LIMIT 1",params).fetchone()
        stages=[] if not trace else [dict(r) for r in db.execute("SELECT stage,sum(seconds) AS seconds,count(*) AS calls FROM measurements WHERE run=? GROUP BY stage ORDER BY min(rowid)",(trace["id"],))]
        tasks={}
        retries=0
        if trace:
            for e in db.execute("SELECT activity,action,state FROM judgment_log WHERE run=? ORDER BY rowid",(trace["id"],)):
                if e["state"]=="校验重试":
                    retries+=1
                if e["state"]!="响应结束":
                    tasks[e["activity"]]=dict(e)
        return dict(totals=totals,tasks=list(tasks.values()),retries=retries,trace=dict(trace) if trace else None,stages=stages)
