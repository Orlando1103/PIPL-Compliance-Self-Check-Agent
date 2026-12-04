import json
import sqlite3
from contextlib import closing
from .config import ROOT

DB = ROOT / "consultations.sqlite3"


def records(action, *, owner, key=None, title=None, scene=None, result=None):
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS consultations (
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, scene TEXT NOT NULL,
            result TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP)""")
        if "owner" not in {c[1] for c in db.execute("PRAGMA table_info(consultations)")}:
            db.execute("ALTER TABLE consultations ADD COLUMN owner TEXT")
        if owner.startswith("guest:"):
            db.execute("UPDATE consultations SET owner=? WHERE owner IS NULL",(owner,))
        if action == "create":
            return db.execute("INSERT INTO consultations(title,scene,result,owner) VALUES (?,?,?,?)",
                (title, scene, json.dumps(result, ensure_ascii=False),owner)).lastrowid
        if action == "list":
            return [dict(r) for r in db.execute("SELECT id,title,created FROM consultations WHERE owner=? ORDER BY id DESC",(owner,))]
        if action == "get":
            r = db.execute("SELECT * FROM consultations WHERE id=? AND owner=?", (key,owner)).fetchone()
            if r:
                return {**dict(r), "result": json.loads(r["result"])}
        elif action == "rename":
            if not isinstance(title,str) or not 1 <= len(title.strip()) <= 80:
                raise ValueError("标题须为 1 至 80 字")
            if db.execute("UPDATE consultations SET title=? WHERE id=? AND owner=?", (title.strip(),key,owner)).rowcount:
                return True
        elif action == "delete":
            if db.execute("DELETE FROM consultations WHERE id=? AND owner=?", (key,owner)).rowcount:
                return True
        raise KeyError("记录不存在")
