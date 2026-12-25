
"""
sms_service.py - سامانه پیامکی (فقط کتابخانه استاندارد پایتون)

امکانات:
  - ارسال پیامک معمولی و کد تایید (OTP) با تعویض‌پذیری سرویس‌دهنده
  - ConsoleProvider (آزمایشی، بدون ارسال واقعی) و KavenegarProvider (واقعی)
  - تایید شماره موبایل ایران، ذخیره‌ی لاگ ارسال‌ها در SQLite
  - OTP امن: ذخیره‌ی هش، انقضا، محدودیت تعداد تلاش و محدودیت ارسال مجدد

استفاده‌ی واقعی با کاوه‌نگار:
  export KAVENEGAR_API_KEY=...   (و در صورت نیاز KAVENEGAR_SENDER و KAVENEGAR_TEMPLATE)
  python sms_service.py send 09121234567 "سلام"
  python sms_service.py otp-send 09121234567
  python sms_service.py otp-verify 09121234567 123456
بدون کلید API، از ConsoleProvider استفاده می‌شود و پیامک فقط چاپ می‌شود.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import time
import urllib.parse
import urllib.request


def normalize_phone(p):
    """09121234567 / +989121234567 / 989121234567 / 9121234567 -> 09121234567"""
    p = re.sub(r"[\s\-()]", "", str(p))
    p = p.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    if p.startswith("+98"):
        p = "0" + p[3:]
    elif p.startswith("0098"):
        p = "0" + p[4:]
    elif p.startswith("98") and len(p) == 12:
        p = "0" + p[2:]
    elif len(p) == 10 and p.startswith("9"):
        p = "0" + p
    if not re.fullmatch(r"09\d{9}", p):
        raise ValueError("شماره موبایل نامعتبر است")
    return p


class Provider:
    name = "base"

    def send(self, phone, text):
        raise NotImplementedError

    def send_otp(self, phone, code):
        return self.send(phone, f"کد تایید شما: {code}")


class ConsoleProvider(Provider):
    name = "console"

    def __init__(self, echo=True):
        self.outbox = []
        self.echo = echo

    def send(self, phone, text):
        self.outbox.append((phone, text))
        if self.echo:
            print(f"[SMS -> {phone}] {text}")
        return {"ok": True, "id": f"local-{len(self.outbox)}"}


class KavenegarProvider(Provider):
    name = "kavenegar"
    BASE = "https://api.kavenegar.com/v1"

    def __init__(self, api_key, sender=None, template=None, timeout=10):
        self.key, self.sender, self.template, self.timeout = api_key, sender, template, timeout

    def _call(self, path, params):
        url = f"{self.BASE}/{urllib.parse.quote(self.key, safe='')}/{path}.json"
        data = urllib.parse.urlencode(params).encode()
        with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=self.timeout) as r:
            body = json.loads(r.read().decode())
        ret = body.get("return", {})
        if ret.get("status") != 200:
            raise RuntimeError(f"Kavenegar error {ret.get('status')}: {ret.get('message')}")
        entries = body.get("entries") or [{}]
        return {"ok": True, "id": entries[0].get("messageid")}

    def send(self, phone, text):
        p = {"receptor": phone, "message": text}
        if self.sender:
            p["sender"] = self.sender
        return self._call("sms/send", p)

    def send_otp(self, phone, code):
        if self.template:  # روش پیشنهادی: ارسال با قالب (verify/lookup)
            return self._call("verify/lookup", {"receptor": phone, "token": code, "template": self.template})
        return super().send_otp(phone, code)


class SMSService:
    def __init__(self, provider=None, db_path="sms.db", otp_ttl=120, otp_len=6,
                 max_attempts=5, resend_wait=60, pepper=None):
        self.provider = provider or ConsoleProvider()
        self.otp_ttl, self.otp_len = otp_ttl, otp_len
        self.max_attempts, self.resend_wait = max_attempts, resend_wait
        self.pepper = (pepper or os.environ.get("SMS_PEPPER", "change-me")).encode()
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS sms_log(id INTEGER PRIMARY KEY, ts REAL, phone TEXT, text TEXT,
                                           provider TEXT, status TEXT, info TEXT);
        CREATE TABLE IF NOT EXISTS otp(phone TEXT PRIMARY KEY, h TEXT, exp REAL, attempts INTEGER, sent REAL);
        """)

    def _log(self, phone, text, status, info=""):
        self.db.execute("INSERT INTO sms_log(ts,phone,text,provider,status,info) VALUES(?,?,?,?,?,?)",
                        (time.time(), phone, text, self.provider.name, status, str(info)))
        self.db.commit()

    def send(self, phone, text):
        phone = normalize_phone(phone)
        try:
            r = self.provider.send(phone, text)
            self._log(phone, text, "sent", r.get("id"))
            return r
        except Exception as e:
            self._log(phone, text, "failed", e)
            raise

    def _hash(self, phone, code):
        return hmac.new(self.pepper, f"{phone}:{code}".encode(), hashlib.sha256).hexdigest()

    def send_otp(self, phone):
        phone = normalize_phone(phone)
        row = self.db.execute("SELECT sent FROM otp WHERE phone=?", (phone,)).fetchone()
        if row and time.time() - row[0] < self.resend_wait:
            raise RuntimeError(f"لطفاً {int(self.resend_wait - (time.time() - row[0])) + 1} ثانیه صبر کنید")
        code = "".join(secrets.choice("0123456789") for _ in range(self.otp_len))
        now = time.time()
        try:
            self.provider.send_otp(phone, code)
            self._log(phone, "OTP", "sent")
        except Exception as e:
            self._log(phone, "OTP", "failed", e)
            raise
        self.db.execute("INSERT OR REPLACE INTO otp VALUES(?,?,?,?,?)",
                        (phone, self._hash(phone, code), now + self.otp_ttl, 0, now))
        self.db.commit()
        return True

    def verify_otp(self, phone, code):
        phone = normalize_phone(phone)
        row = self.db.execute("SELECT h,exp,attempts FROM otp WHERE phone=?", (phone,)).fetchone()
        if not row:
            return False
        h, exp, att = row
        if time.time() > exp or att >= self.max_attempts:
            self.db.execute("DELETE FROM otp WHERE phone=?", (phone,))
            self.db.commit()
            return False
        if hmac.compare_digest(h, self._hash(phone, str(code).strip())):
            self.db.execute("DELETE FROM otp WHERE phone=?", (phone,))
            self.db.commit()
            return True
        self.db.execute("UPDATE otp SET attempts=attempts+1 WHERE phone=?", (phone,))
        self.db.commit()
        return False


def default_service():
    key = os.environ.get("KAVENEGAR_API_KEY")
    prov = KavenegarProvider(key, os.environ.get("KAVENEGAR_SENDER"),
                             os.environ.get("KAVENEGAR_TEMPLATE")) if key else ConsoleProvider()
    return SMSService(prov)


if __name__ == "__main__":
    a = sys.argv[1:]
    s = default_service()
    try:
        if len(a) == 3 and a[0] == "send":
            print(s.send(a[1], a[2]))
        elif len(a) == 2 and a[0] == "otp-send":
            print(s.send_otp(a[1]))
        elif len(a) == 3 and a[0] == "otp-verify":
            print("OK" if s.verify_otp(a[1], a[2]) else "INVALID")
        else:
            print(__doc__)
    except Exception as e:
        print("Error:", e)
