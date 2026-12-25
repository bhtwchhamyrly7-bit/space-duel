
"""
client.py - کلاینت آنلاین: لابی + چت + دوئل
اجرا:  python client.py [host] [port]      (پیش‌فرض 127.0.0.1 و 5555)
نیاز: pip install pygame
لابی: تایپ و Enter = چت | کلیک روی اسم بازیکن = درخواست دوئل | Y/N = قبول/رد
دوئل: A/D یا جهت‌ها حرکت | Space شلیک | Esc تسلیم
"""
import json
import queue
import socket
import sys
import threading

import pygame

W, H = 800, 600
HOST = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 5555
MAX_HP = 5


class Net:
    def __init__(self, host, port):
        self.sock = socket.create_connection((host, port), timeout=5)
        self.sock.settimeout(None)
        self.q = queue.Queue()
        self.alive = True
        threading.Thread(target=self._rx, daemon=True).start()

    def _rx(self):
        buf = b""
        try:
            while True:
                data = self.sock.recv(4096)
                if not data:
                    break
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    try:
                        self.q.put(json.loads(line))
                    except ValueError:
                        pass
        except OSError:
            pass
        self.alive = False
        self.q.put({"t": "disconnected"})

    def send(self, obj):
        try:
            self.sock.sendall((json.dumps(obj) + "\n").encode())
        except OSError:
            self.alive = False


def main():
    pygame.init()
    scr = pygame.display.set_mode((W, H))
    pygame.display.set_caption("Online Space Duel")
    clock = pygame.time.Clock()
    font = pygame.font.SysFont(None, 24)
    big = pygame.font.SysFont(None, 64)

    mode = "login"
    name = ""
    text = ""
    err = ""
    net = None
    fv = {"name": "", "password": "", "phone": ""}
    field = 0
    reg_mode = False
    code_text = ""
    masked = ""
    chat = []
    players = []
    incoming = []      # دعوت‌های دریافتی
    info = ""
    you, opp = 0, ""
    st = {"x": [W / 2, W / 2], "hp": [MAX_HP, MAX_HP], "b": []}
    result = ""
    last_in = None
    row_rects = []

    def add_chat(who, msg):
        chat.append(f"{who}: {msg}")
        del chat[:-200]

    run = True
    while run:
        clock.tick(60)
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                run = False
            elif ev.type == pygame.KEYDOWN:
                if mode == "login":
                    keys = ["name", "password", "phone"] if reg_mode else ["name", "password"]
                    field = min(field, len(keys) - 1)
                    k_ = keys[field]
                    if ev.key == pygame.K_TAB:
                        field = (field + 1) % len(keys)
                    elif ev.key == pygame.K_F1:
                        reg_mode = not reg_mode
                        field = 0
                        err = ""
                    elif ev.key == pygame.K_RETURN:
                        if all(fv[k2].strip() for k2 in keys):
                            try:
                                if net is None or not net.alive:
                                    net = Net(HOST, PORT)
                                name = fv["name"].strip()
                                if reg_mode:
                                    net.send({"t": "register", "name": name, "password": fv["password"],
                                              "phone": fv["phone"]})
                                else:
                                    net.send({"t": "login", "name": name, "password": fv["password"]})
                                err = "..."
                            except OSError as e:
                                err = f"Cannot connect: {e}"
                        else:
                            err = "Fill all fields"
                    elif ev.key == pygame.K_BACKSPACE:
                        fv[k_] = fv[k_][:-1]
                    elif ev.unicode and ev.unicode.isprintable() and len(fv[k_]) < 32:
                        fv[k_] += ev.unicode
                elif mode == "code":
                    if ev.key == pygame.K_RETURN and code_text:
                        net.send({"t": "verify", "code": code_text})
                        err = "..."
                    elif ev.key == pygame.K_F2:
                        net.send({"t": "resend"})
                        err = "Resending..."
                    elif ev.key == pygame.K_ESCAPE:
                        mode = "login"
                        err = ""
                    elif ev.key == pygame.K_BACKSPACE:
                        code_text = code_text[:-1]
                    elif ev.unicode.isdigit() and len(code_text) < 8:
                        code_text += ev.unicode
                elif mode == "lobby":
                    if incoming and text == "" and ev.key in (pygame.K_y, pygame.K_n):
                        frm = incoming.pop(0)
                        net.send({"t": "accept" if ev.key == pygame.K_y else "decline", "from": frm})
                    elif ev.key == pygame.K_RETURN:
                        if text.strip():
                            net.send({"t": "chat", "msg": text.strip()})
                        text = ""
                    elif ev.key == pygame.K_BACKSPACE:
                        text = text[:-1]
                    elif ev.unicode and ev.unicode.isprintable() and len(text) < 120:
                        text += ev.unicode
                elif mode == "duel":
                    if ev.key == pygame.K_ESCAPE:
                        net.send({"t": "leave"})
                elif mode == "result":
                    if ev.key in (pygame.K_RETURN, pygame.K_SPACE, pygame.K_ESCAPE):
                        mode = "lobby"
            elif ev.type == pygame.MOUSEBUTTONDOWN and mode == "lobby":
                for rect, pname in row_rects:
                    if rect.collidepoint(ev.pos) and pname != name:
                        net.send({"t": "challenge", "to": pname})

        if mode == "duel":
            k = pygame.key.get_pressed()
            cur = (bool(k[pygame.K_LEFT] or k[pygame.K_a]), bool(k[pygame.K_RIGHT] or k[pygame.K_d]),
                   bool(k[pygame.K_SPACE]))
            if cur != last_in:
                last_in = cur
                # بازیکن ۱ تصویر را برعکس می‌بیند، پس چپ/راست را عوض می‌کنیم
                l, r, f = cur
                if you == 1:
                    l, r = r, l
                net.send({"t": "input", "l": l, "r": r, "f": f})

        if net:
            while True:
                try:
                    m = net.q.get_nowait()
                except queue.Empty:
                    break
                t = m.get("t")
                if t == "welcome":
                    mode = "lobby"
                    name = m["name"]
                    err = ""
                    add_chat("System", "Connected. Click a player to challenge.")
                elif t == "error":
                    err = m.get("msg", "error")
                elif t == "need_code":
                    mode = "code"
                    code_text = ""
                    masked = m.get("phone", "")
                    err = ""
                elif t == "chat":
                    add_chat(m["from"], m["msg"])
                elif t == "lobby":
                    players = m["players"]
                elif t == "challenge":
                    incoming.append(m["from"])
                elif t == "info":
                    info = m["msg"]
                elif t == "duel_start":
                    you, opp = m["you"], m["opp"]
                    st = {"x": [W / 2, W / 2], "hp": [MAX_HP, MAX_HP], "b": []}
                    incoming.clear()
                    last_in = None
                    mode = "duel"
                elif t == "state":
                    st = m
                elif t == "duel_end":
                    won = m["winner"] == name
                    result = ("YOU WIN!" if won else "YOU LOSE") + (
                        "  (opponent left)" if m.get("reason") == "opponent_left" else "")
                    mode = "result"
                elif t == "disconnected":
                    err = "Disconnected from server"
                    mode = "login"
                    net = None

        scr.fill((8, 8, 25))
        if mode == "login":
            scr.blit(big.render("Online Space Duel", True, (255, 255, 255)), (170, 80))
            title = "REGISTER" if reg_mode else "LOGIN"
            scr.blit(font.render(f"{title}  -  Server {HOST}:{PORT}", True, (255, 220, 100)), (170, 170))
            keys = ["name", "password", "phone"] if reg_mode else ["name", "password"]
            labels = {"name": "Username", "password": "Password", "phone": "Phone (09xxxxxxxxx)"}
            for i, k_ in enumerate(keys):
                y = 215 + i * 75
                scr.blit(font.render(labels[k_], True, (200, 200, 200)), (170, y))
                pygame.draw.rect(scr, (70, 70, 130) if i == field else (40, 40, 80), (170, y + 24, 460, 36))
                v = "*" * len(fv[k_]) if k_ == "password" else fv[k_]
                scr.blit(font.render(v + ("_" if i == field else ""), True, (255, 255, 255)), (180, y + 33))
            scr.blit(font.render("Tab = next field | Enter = submit | F1 = switch Login/Register",
                                 True, (150, 150, 150)), (170, 460))
            scr.blit(font.render(err, True, (255, 90, 90)), (170, 490))
        elif mode == "code":
            scr.blit(big.render("Verify phone", True, (255, 255, 255)), (230, 130))
            scr.blit(font.render(f"A code was sent to {masked}. Type it + Enter", True, (200, 200, 200)), (200, 240))
            pygame.draw.rect(scr, (70, 70, 130), (270, 280, 260, 44))
            scr.blit(big.render(code_text + "_", True, (255, 255, 255)), (280, 282))
            scr.blit(font.render("F2 = resend | Esc = back", True, (150, 150, 150)), (290, 345))
            scr.blit(font.render(err, True, (255, 90, 90)), (200, 390))
        elif mode == "lobby":
            pygame.draw.rect(scr, (20, 20, 50), (10, 10, 540, 530))
            for i, line in enumerate(chat[-20:]):
                scr.blit(font.render(line[:70], True, (230, 230, 230)), (20, 20 + i * 25))
            pygame.draw.rect(scr, (40, 40, 80), (10, 550, 540, 38))
            scr.blit(font.render("> " + text + "_", True, (255, 255, 255)), (20, 560))
            pygame.draw.rect(scr, (20, 20, 50), (560, 10, 230, 530))
            scr.blit(font.render("Players (click = duel)", True, (255, 220, 100)), (570, 18))
            row_rects = []
            for i, p in enumerate(players):
                rect = pygame.Rect(565, 50 + i * 32, 220, 28)
                row_rects.append((rect, p["name"]))
                busy = p["status"] == "duel"
                pygame.draw.rect(scr, (60, 40, 40) if busy else (40, 70, 60), rect)
                label = p["name"] + (" (you)" if p["name"] == name else "") + (" [in duel]" if busy else "")
                scr.blit(font.render(label, True, (255, 255, 255)), (572, 55 + i * 32))
            scr.blit(font.render(info[:30], True, (120, 220, 255)), (565, 550))
            if incoming:
                pygame.draw.rect(scr, (90, 30, 30), (150, 230, 500, 90))
                scr.blit(font.render(f"{incoming[0]} challenges you!  Y = accept   N = decline", True,
                                     (255, 255, 255)), (170, 265))
        elif mode == "duel":
            flip = (you == 1)
            fx = (lambda x: W - x) if flip else (lambda x: x)
            fy = (lambda y: H - y) if flip else (lambda y: y)
            for i in (0, 1):
                y = H - 70 if i == 0 else 70
                x = st["x"][i]
                mine = (i == you)
                col = (80, 200, 255) if mine else (230, 80, 80)
                cx, cy = fx(x), fy(y)
                d = -1 if mine else 1
                pygame.draw.polygon(scr, col, [(cx, cy + d * 18), (cx - 22, cy - d * 14), (cx + 22, cy - d * 14)])
            for bx, by, owner in st["b"]:
                pygame.draw.rect(scr, (255, 255, 120) if owner == you else (255, 90, 200),
                                 (fx(bx) - 3, fy(by) - 8, 6, 16))
            scr.blit(font.render(f"{name}  HP {st['hp'][you]}/{MAX_HP}", True, (80, 200, 255)), (10, H - 30))
            scr.blit(font.render(f"{opp}  HP {st['hp'][1 - you]}/{MAX_HP}", True, (230, 80, 80)), (10, 10))
            scr.blit(font.render("Esc = forfeit", True, (150, 150, 150)), (W - 130, H - 30))
        elif mode == "result":
            surf = big.render(result, True, (255, 255, 255))
            scr.blit(surf, (W / 2 - surf.get_width() / 2, 240))
            scr.blit(font.render("Press Enter to return to lobby", True, (200, 200, 200)), (270, 330))
        pygame.display.flip()
    pygame.quit()


if __name__ == "__main__":
    main()
