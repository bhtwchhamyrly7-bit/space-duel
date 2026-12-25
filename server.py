
"""
server.py - سرور لابی + دوئل آنلاین (فقط کتابخانه استاندارد پایتون)
اجرا:  python server.py [port]      پیش‌فرض پورت 5555
"""
import asyncio
import json
import sys
import os
import sqlite3
import secrets
import hashlib
import hmac

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sms_service

W, H = 800, 600
TICK = 1 / 60
MAX_HP = 5


def clamp(v, a, b):
    return max(a, min(b, v))


class Duel:
    def __init__(self, a, b):
        self.players = [a, b]
        self.x = [W / 2, W / 2]
        self.hp = [MAX_HP, MAX_HP]
        self.cd = [0.0, 0.0]
        self.inp = [(0, 0, 0), (0, 0, 0)]
        self.bullets = []  # [x, y, dir, owner]
        self.over = False
        self.winner = None

    def step(self, dt):
        for i in (0, 1):
            l, r, f = self.inp[i]
            self.x[i] = clamp(self.x[i] + (r - l) * 360 * dt, 25, W - 25)
            self.cd[i] = max(0.0, self.cd[i] - dt)
            if f and self.cd[i] <= 0:
                self.cd[i] = 0.35
                y = H - 70 if i == 0 else 70
                self.bullets.append([self.x[i], y, -1 if i == 0 else 1, i])
        alive = []
        for b in self.bullets:
            b[1] += b[2] * 560 * dt
            tgt = 1 - b[3]
            ty = 70 if tgt == 1 else H - 70
            if abs(b[0] - self.x[tgt]) < 24 and abs(b[1] - ty) < 18:
                self.hp[tgt] -= 1
                continue
            if -20 < b[1] < H + 20:
                alive.append(b)
        self.bullets = alive
        for i in (0, 1):
            if self.hp[i] <= 0 and not self.over:
                self.over = True
                self.winner = 1 - i

    def state(self):
        return {"t": "state", "x": [round(v, 1) for v in self.x], "hp": self.hp,
                "b": [[round(b[0], 1), round(b[1], 1), b[3]] for b in self.bullets]}


class Client:
    def __init__(self, writer):
        self.w = writer
        self.name = None
        self.duel = None
        self.idx = None
        self.reg = None  # ثبت‌نام در انتظار تایید کد
        self.fails = 0
        self.pending = set()  # نام کسانی که این بازیکن را دعوت کرده‌اند

    def send(self, obj):
        try:
            self.w.write((json.dumps(obj) + "\n").encode())
        except Exception:
            pass


def hash_pw(pw, salt):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000).hex()


class Server:
    def __init__(self, sms=None, db_path="accounts.db"):
        self.clients = {}  # name -> Client
        self.sms = sms or sms_service.default_service()
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, salt BLOB, h TEXT, phone TEXT UNIQUE)")
        self.db.commit()

    def enter_lobby(self, c, name):
        c.name = name
        c.reg = None
        self.clients[name] = c
        c.send({"t": "welcome", "name": name})
        self.broadcast({"t": "chat", "from": "سیستم", "msg": f"{name} وارد لابی شد"}, True)
        self.send_lobby()

    def bad_login(self, c, msg):
        c.fails += 1
        c.send({"t": "error", "msg": msg})
        if c.fails >= 8:
            c.w.close()

    async def do_register(self, c, name, pw, phone):
        try:
            await asyncio.get_running_loop().run_in_executor(None, self.sms.send_otp, phone)
            c.reg = {"name": name, "pw": pw, "phone": phone}
            c.send({"t": "need_code", "phone": phone[:4] + "***" + phone[-2:]})
        except Exception as e:
            c.send({"t": "error", "msg": f"ارسال پیامک ناموفق: {e}"})
        try:
            await c.w.drain()
        except Exception:
            pass

    def broadcast(self, obj, only_lobby=False):
        for c in self.clients.values():
            if not only_lobby or c.duel is None:
                c.send(obj)

    def send_lobby(self):
        players = [{"name": n, "status": "duel" if c.duel else "lobby"} for n, c in self.clients.items()]
        self.broadcast({"t": "lobby", "players": players})

    async def handle(self, reader, writer):
        c = Client(writer)
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                self.on_msg(c, m)
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            self.drop(c)
            try:
                writer.close()
            except Exception:
                pass

    def drop(self, c):
        if c.duel and not c.duel.over:
            c.duel.over = True
            c.duel.winner = 1 - c.idx
            self.finish(c.duel, reason="opponent_left")
        if c.name and self.clients.get(c.name) is c:
            del self.clients[c.name]
            self.broadcast({"t": "chat", "from": "سیستم", "msg": f"{c.name} خارج شد"}, True)
            self.send_lobby()

    def on_msg(self, c, m):
        t = m.get("t")
        if t == "register" and not c.name:
            name = str(m.get("name", "")).strip()
            pw = str(m.get("password", ""))
            try:
                phone = sms_service.normalize_phone(m.get("phone", ""))
            except ValueError as e:
                return c.send({"t": "error", "msg": str(e)})
            if not (2 <= len(name) <= 16) or not name.replace("_", "").isalnum():
                return c.send({"t": "error", "msg": "نام باید ۲ تا ۱۶ حرف/عدد باشد"})
            if len(pw) < 6:
                return c.send({"t": "error", "msg": "رمز عبور حداقل ۶ کاراکتر باشد"})
            if self.db.execute("SELECT 1 FROM users WHERE name=? OR phone=?", (name, phone)).fetchone():
                return c.send({"t": "error", "msg": "این نام یا شماره قبلاً ثبت شده است"})
            asyncio.ensure_future(self.do_register(c, name, pw, phone))
            return
        if t == "resend" and not c.name and c.reg:
            asyncio.ensure_future(self.do_register(c, c.reg["name"], c.reg["pw"], c.reg["phone"]))
            return
        if t == "verify" and not c.name and c.reg:
            r = c.reg
            if not self.sms.verify_otp(r["phone"], m.get("code", "")):
                return self.bad_login(c, "کد اشتباه یا منقضی شده است")
            salt = secrets.token_bytes(16)
            try:
                self.db.execute("INSERT INTO users VALUES(?,?,?,?)", (r["name"], salt, hash_pw(r["pw"], salt), r["phone"]))
                self.db.commit()
            except sqlite3.IntegrityError:
                return c.send({"t": "error", "msg": "این نام یا شماره قبلاً ثبت شده است"})
            self.enter_lobby(c, r["name"])
            return
        if t == "login" and not c.name:
            name = str(m.get("name", "")).strip()
            row = self.db.execute("SELECT salt,h FROM users WHERE name=?", (name,)).fetchone()
            ok = row and hmac.compare_digest(row[1], hash_pw(str(m.get("password", "")), row[0]))
            if not ok:
                return self.bad_login(c, "نام کاربری یا رمز اشتباه است")
            if name in self.clients:
                return c.send({"t": "error", "msg": "این کاربر هم‌اکنون آنلاین است"})
            self.enter_lobby(c, name)
            return
        if not c.name:
            return
        if t == "chat" and c.duel is None:
            msg = str(m.get("msg", ""))[:200].strip()
            if msg:
                self.broadcast({"t": "chat", "from": c.name, "msg": msg}, True)
        elif t == "challenge" and c.duel is None:
            o = self.clients.get(m.get("to"))
            if not o or o is c:
                c.send({"t": "info", "msg": "بازیکن پیدا نشد"})
            elif o.duel:
                c.send({"t": "info", "msg": f"{o.name} در حال دوئل است"})
            else:
                o.pending.add(c.name)
                o.send({"t": "challenge", "from": c.name})
                c.send({"t": "info", "msg": f"درخواست دوئل برای {o.name} ارسال شد"})
        elif t == "accept" and c.duel is None:
            o = self.clients.get(m.get("from"))
            if o and o.duel is None and o.name in c.pending:
                c.pending.clear()
                o.pending.clear()
                self.start_duel(o, c)
            else:
                c.send({"t": "info", "msg": "درخواست دیگر معتبر نیست"})
        elif t == "decline":
            c.pending.discard(m.get("from"))
            o = self.clients.get(m.get("from"))
            if o:
                o.send({"t": "info", "msg": f"{c.name} دوئل را رد کرد"})
        elif t == "input" and c.duel and not c.duel.over:
            c.duel.inp[c.idx] = (1 if m.get("l") else 0, 1 if m.get("r") else 0, 1 if m.get("f") else 0)
        elif t == "leave" and c.duel and not c.duel.over:
            c.duel.over = True
            c.duel.winner = 1 - c.idx
            self.finish(c.duel, reason="forfeit")

    def start_duel(self, a, b):
        d = Duel(a, b)
        a.duel, a.idx, b.duel, b.idx = d, 0, d, 1
        a.send({"t": "duel_start", "you": 0, "opp": b.name})
        b.send({"t": "duel_start", "you": 1, "opp": a.name})
        self.send_lobby()
        asyncio.ensure_future(self.run_duel(d))

    async def run_duel(self, d):
        while not d.over:
            d.step(TICK)
            st = d.state()
            for p in d.players:
                p.send(st)
            await asyncio.sleep(TICK)
        if d.players[0].duel is d or d.players[1].duel is d:
            self.finish(d)

    def finish(self, d, reason="ko"):
        if getattr(d, "finished", False):
            return
        d.finished = True
        w = d.players[d.winner].name
        for p in d.players:
            p.send({"t": "duel_end", "winner": w, "reason": reason})
            if p.duel is d:
                p.duel = None
                p.idx = None
        self.send_lobby()


async def main(port=5555, host="0.0.0.0"):
    s = Server()
    srv = await asyncio.start_server(s.handle, host, port)
    print(f"Server listening on {host}:{port}")
    async with srv:
        await srv.serve_forever()


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 5555))
