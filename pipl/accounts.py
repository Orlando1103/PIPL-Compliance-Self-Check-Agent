"""本机账户、浏览器访客身份与会话。"""
import hashlib
import hmac
import secrets
import sqlite3
import time
from contextlib import closing
from . import history

TTL = 30 * 86400


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def password_hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600000)


def session(token="", action="lookup", name="", password=""):
    with closing(sqlite3.connect(history.DB)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY,salt BLOB, verifier BLOB)")
        db.execute("CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,owner TEXT,expires INTEGER)")
        row = db.execute("SELECT owner FROM sessions WHERE token=? AND expires>?",(digest(token),time.time())).fetchone()
        if action=="lookup":
            return row[0] if row else None
        if action=="logout":
            db.execute("DELETE FROM sessions WHERE token=?",(digest(token),))
            return
        if action=="guest":
            owner="guest:"+secrets.token_hex(16)
        else:
            if not isinstance(name,str) or not isinstance(password,str) or not 1<=len(name.strip())<=64 or not 8<=len(password)<=256:
                raise ValueError("用户名需为 1–64 字，密码需为 8–256 字。")
            name=name.strip()
            if action=="register":
                salt=secrets.token_bytes(16)
                try:
                    db.execute("INSERT INTO users(name,salt,verifier) VALUES (?,?,?)",(name,salt,password_hash(password,salt)))
                except sqlite3.IntegrityError:
                    raise ValueError("用户名已被使用。") from None
            elif action=="login":
                user=db.execute("SELECT salt,verifier FROM users WHERE name=?",(name,)).fetchone()
                if not user or not hmac.compare_digest(user[1],password_hash(password,user[0])):
                    raise ValueError("用户名或密码错误。")
            else:
                raise ValueError("未知操作")
            owner="user:"+name
        token=secrets.token_urlsafe(32)
        db.execute("DELETE FROM sessions WHERE expires<=?",(time.time(),))
        db.execute("INSERT INTO sessions VALUES (?,?,?)",(digest(token),owner,int(time.time())+TTL))
        return token,owner
