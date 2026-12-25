
"""
web_server.py - سرور وب بازی (HTTP + WebSocket روی یک پورت، فقط کتابخانه‌ی استاندارد)
اجرا:  python web_server.py [port]      پیش‌فرض 8080
سپس در مرورگر: http://<IP-ZeroTier-سرور>:8080
از همان منطق server.py (لابی، چت، حساب‌ها، پیامک، دوئل) استفاده می‌کند.
"""
import asyncio
import base64
import hashlib
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server as game

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
HERE = os.path.dirname(os.path.abspath(__file__))


class WSReader:
    def __init__(self, reader, writer):
        self.r, self.w = reader, writer

    async def _frame(self):
        h = await self.r.readexactly(2)
        op, ln = h[0] & 0x0F, h[1] & 0x7F
        if ln == 126:
            ln = struct.unpack(">H", await self.r.readexactly(2))[0]
        elif ln == 127:
            ln = struct.unpack(">Q", await self.r.readexactly(8))[0]
        if ln > 65536:
            raise ConnectionError("frame too large")
        mask = await self.r.readexactly(4) if h[1] & 0x80 else b"\0\0\0\0"
        data = bytearray(await self.r.readexactly(ln))
        for i in range(ln):
            data[i] ^= mask[i % 4]
        return op, bytes(data)

    async def readline(self):
        while True:
            try:
                op, data = await self._frame()
            except (asyncio.IncompleteReadError, ConnectionError):
                return b""
            if op == 8:
                return b""
            if op == 9:
                self.w.write(encode(data, 10))
            elif op in (1, 2):
                return data + b"\n"


def encode(data, op=1):
    n = len(data)
    if n < 126:
        head = bytes([0x80 | op, n])
    elif n < 65536:
        head = bytes([0x80 | op, 126]) + struct.pack(">H", n)
    else:
        head = bytes([0x80 | op, 127]) + struct.pack(">Q", n)
    return head + data


class WSWriter:
    def __init__(self, writer):
        self.w = writer

    def write(self, data):
        self.w.write(encode(data.rstrip(b"\n")))

    async def drain(self):
        await self.w.drain()

    def close(self):
        try:
            self.w.write(encode(b"", 8))
            self.w.close()
        except Exception:
            pass


async def http_handler(reader, writer, srv):
    try:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
    except Exception:
        writer.close()
        return
    lines = head.decode("latin1").split("\r\n")
    path = lines[0].split(" ")[1] if len(lines[0].split(" ")) > 1 else "/"
    hdr = {}
    for ln in lines[1:]:
        if ":" in ln:
            k, v = ln.split(":", 1)
            hdr[k.strip().lower()] = v.strip()
    if hdr.get("upgrade", "").lower() == "websocket" and "sec-websocket-key" in hdr:
        acc = base64.b64encode(hashlib.sha1((hdr["sec-websocket-key"] + GUID).encode()).digest()).decode()
        writer.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Accept: {acc}\r\n\r\n").encode())
        await writer.drain()
        await srv.handle(WSReader(reader, writer), WSWriter(writer))
        return
    if path.split("?")[0] in ("/", "/index.html"):
        with open(os.path.join(HERE, "index.html"), "rb") as f:
            body = f.read()
        status, ctype = "200 OK", "text/html; charset=utf-8"
    else:
        body, status, ctype = b"Not found", "404 Not Found", "text/plain"
    writer.write((f"HTTP/1.1 {status}\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n"
                  "Connection: close\r\n\r\n").encode() + body)
    try:
        await writer.drain()
    finally:
        writer.close()


async def main(port=8080, host="0.0.0.0", srv=None):
    srv = srv or game.Server()
    s = await asyncio.start_server(lambda r, w: http_handler(r, w, srv), host, port)
    print(f"Web game on http://{host}:{port}")
    async with s:
        await s.serve_forever()


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 8080))
