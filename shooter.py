
"""
Space Shooter - بازی شوتر فضایی
نصب:  pip install pygame
اجرا:  python shooter.py
کنترل: جهت‌ها / A D حرکت | Space شلیک | P توقف | R شروع مجدد | Esc خروج
"""
import math
import random

W, H = 800, 600


class Entity:
    def __init__(self, x, y, w, h, vx=0.0, vy=0.0):
        self.x, self.y, self.w, self.h = x, y, w, h
        self.vx, self.vy = vx, vy
        self.alive = True

    def rect(self):
        return (self.x - self.w / 2, self.y - self.h / 2, self.w, self.h)

    def hits(self, o):
        ax, ay, aw, ah = self.rect()
        bx, by, bw, bh = o.rect()
        return ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah


class Game:
    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.reset()

    def reset(self):
        self.player = Entity(W / 2, H - 50, 40, 30)
        self.bullets, self.enemies, self.ebullets, self.powerups = [], [], [], []
        self.particles = []
        self.stars = [[self.rng.uniform(0, W), self.rng.uniform(0, H), self.rng.uniform(40, 160)]
                      for _ in range(80)]
        self.score = 0
        self.lives = 3
        self.level = 1
        self.cooldown = 0.0
        self.spawn_t = 0.0
        self.invuln = 0.0
        self.rapid = 0.0
        self.game_over = False

    def shoot(self):
        if self.cooldown > 0 or self.game_over:
            return
        self.cooldown = 0.12 if self.rapid > 0 else 0.3
        self.bullets.append(Entity(self.player.x, self.player.y - 20, 6, 16, 0, -600))
        if self.rapid > 0:
            self.bullets.append(Entity(self.player.x - 14, self.player.y - 10, 6, 16, -60, -580))
            self.bullets.append(Entity(self.player.x + 14, self.player.y - 10, 6, 16, 60, -580))

    def boom(self, x, y, n=12):
        for _ in range(n):
            a = self.rng.uniform(0, math.tau)
            s = self.rng.uniform(40, 220)
            self.particles.append([x, y, math.cos(a) * s, math.sin(a) * s, self.rng.uniform(0.3, 0.8)])

    def update(self, dt, left=False, right=False, up=False, down=False, fire=False):
        if self.game_over:
            return
        p = self.player
        sp = 380
        p.vx = (right - left) * sp
        p.vy = (down - up) * sp
        p.x = min(max(p.x + p.vx * dt, p.w / 2), W - p.w / 2)
        p.y = min(max(p.y + p.vy * dt, H / 2), H - p.h / 2)
        self.cooldown = max(0, self.cooldown - dt)
        self.invuln = max(0, self.invuln - dt)
        self.rapid = max(0, self.rapid - dt)
        if fire:
            self.shoot()

        self.level = 1 + self.score // 500
        self.spawn_t -= dt
        if self.spawn_t <= 0:
            self.spawn_t = max(0.25, 1.0 - 0.08 * self.level)
            kind = "shooter" if self.rng.random() < min(0.1 + 0.05 * self.level, 0.5) else "normal"
            e = Entity(self.rng.uniform(30, W - 30), -20, 36, 28,
                       self.rng.uniform(-60, 60), self.rng.uniform(80, 140) + 12 * self.level)
            e.kind, e.hp, e.fire_t = kind, (2 if kind == "shooter" else 1), self.rng.uniform(0.5, 1.5)
            self.enemies.append(e)

        for lst in (self.bullets, self.ebullets, self.enemies, self.powerups):
            for o in lst:
                o.x += o.vx * dt
                o.y += o.vy * dt

        for e in self.enemies:
            if e.x < 20 or e.x > W - 20:
                e.vx = -e.vx
            if e.kind == "shooter":
                e.fire_t -= dt
                if e.fire_t <= 0:
                    e.fire_t = max(0.8, 2.0 - 0.1 * self.level)
                    dx, dy = p.x - e.x, p.y - e.y
                    d = math.hypot(dx, dy) or 1
                    self.ebullets.append(Entity(e.x, e.y + 14, 8, 8, dx / d * 250, dy / d * 250))

        for b in self.bullets:
            for e in self.enemies:
                if b.alive and e.alive and b.hits(e):
                    b.alive = False
                    e.hp -= 1
                    if e.hp <= 0:
                        e.alive = False
                        self.score += 50 if e.kind == "shooter" else 20
                        self.boom(e.x, e.y)
                        if self.rng.random() < 0.1:
                            self.powerups.append(Entity(e.x, e.y, 18, 18, 0, 100))

        if self.invuln <= 0:
            for o in self.enemies + self.ebullets:
                if o.alive and o.hits(p):
                    o.alive = False
                    self.hurt()
                    break
        for pu in self.powerups:
            if pu.hits(p):
                pu.alive = False
                self.rapid = 8.0
                self.score += 10

        for s in self.stars:
            s[1] += s[2] * dt
            if s[1] > H:
                s[0], s[1] = self.rng.uniform(0, W), 0
        for q in self.particles:
            q[0] += q[2] * dt
            q[1] += q[3] * dt
            q[4] -= dt
        self.particles = [q for q in self.particles if q[4] > 0]

        inb = lambda o: -50 < o.x < W + 50 and -50 < o.y < H + 50
        for e in self.enemies:
            if e.y > H + 30 and e.alive:
                e.alive = False
                self.score = max(0, self.score - 10)
        self.bullets = [o for o in self.bullets if o.alive and inb(o)]
        self.ebullets = [o for o in self.ebullets if o.alive and inb(o)]
        self.enemies = [o for o in self.enemies if o.alive]
        self.powerups = [o for o in self.powerups if o.alive and o.y < H + 30]

    def hurt(self):
        self.lives -= 1
        self.boom(self.player.x, self.player.y, 25)
        self.invuln = 2.0
        if self.lives <= 0:
            self.game_over = True


def main():
    import pygame
    pygame.init()
    scr = pygame.display.set_mode((W, H))
    pygame.display.set_caption("Space Shooter")
    clock = pygame.time.Clock()
    font = pygame.font.SysFont(None, 28)
    big = pygame.font.SysFont(None, 72)
    g = Game()
    paused = False
    run = True
    while run:
        dt = min(clock.tick(60) / 1000, 0.05)
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                run = False
            elif ev.type == pygame.KEYDOWN:
                if ev.key == pygame.K_ESCAPE:
                    run = False
                elif ev.key == pygame.K_p:
                    paused = not paused
                elif ev.key == pygame.K_r:
                    g.reset()
        k = pygame.key.get_pressed()
        if not paused:
            g.update(dt,
                     k[pygame.K_LEFT] or k[pygame.K_a], k[pygame.K_RIGHT] or k[pygame.K_d],
                     k[pygame.K_UP] or k[pygame.K_w], k[pygame.K_DOWN] or k[pygame.K_s],
                     k[pygame.K_SPACE])
        scr.fill((8, 8, 25))
        for x, y, s in g.stars:
            c = int(s)
            pygame.draw.circle(scr, (c + 60,) * 3, (int(x), int(y)), 1)
        for e in g.enemies:
            col = (230, 120, 40) if e.kind == "shooter" else (220, 50, 50)
            pygame.draw.polygon(scr, col, [(e.x - 18, e.y - 14), (e.x + 18, e.y - 14), (e.x, e.y + 14)])
        for pu in g.powerups:
            pygame.draw.circle(scr, (60, 220, 90), (int(pu.x), int(pu.y)), 9)
        for b in g.bullets:
            pygame.draw.rect(scr, (255, 255, 120), b.rect())
        for b in g.ebullets:
            pygame.draw.circle(scr, (255, 90, 200), (int(b.x), int(b.y)), 4)
        for q in g.particles:
            pygame.draw.circle(scr, (255, 200, 80), (int(q[0]), int(q[1])), 2)
        p = g.player
        if not g.game_over and (g.invuln <= 0 or int(g.invuln * 10) % 2 == 0):
            pygame.draw.polygon(scr, (80, 200, 255), [(p.x, p.y - 18), (p.x - 20, p.y + 14), (p.x + 20, p.y + 14)])
        scr.blit(font.render(f"Score {g.score}   Lives {g.lives}   Level {g.level}", True, (255, 255, 255)), (10, 10))
        if g.rapid > 0:
            scr.blit(font.render(f"Rapid fire {g.rapid:.1f}s", True, (60, 220, 90)), (10, 36))
        if paused:
            scr.blit(big.render("PAUSED", True, (255, 255, 255)), (W / 2 - 110, H / 2 - 36))
        if g.game_over:
            scr.blit(big.render("GAME OVER", True, (255, 80, 80)), (W / 2 - 160, H / 2 - 50))
            scr.blit(font.render("Press R to restart", True, (255, 255, 255)), (W / 2 - 80, H / 2 + 20))
        pygame.display.flip()
    pygame.quit()


if __name__ == "__main__":
    main()
