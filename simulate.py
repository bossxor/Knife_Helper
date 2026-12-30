"""A pretend game for testing the hunter without a phone: rooms, doors, enemies, input delay."""
import math
import random

import numpy as np

import hunt
import sight
import world
from world import FIELD, HERE, PITCH, SPEED, TALL

SWORD = 24                   # map pixels the swords really reach, the same in every direction


class Coach:
    def __init__(self):
        self.data, self.stats = {}, {}

    def count(self, event):
        self.stats[event] = self.stats.get(event, 0)+1


class Game:
    """Stands in for the phone as well: it receives the stick, taps and frame waits.

    An enemy is (kind, x, y of its marker[, members]). Members are (dx, dy, tall): feet beside the marker, and how
    much higher than a human's its health bar hangs. Without members one human-size enemy stands on the marker."""

    def __init__(self, enemies, at=(733, 60), life=.9, back=600, seen_lag=.10, push_lag=.06, door=9, blink=0):
        self.atlas = world.Atlas()
        self.x, self.y = at
        self.enemies = [dict(x=x, y=y, kind=k, dead=None, foes=[dict(x=x+a, y=y+b, tall=c, hp=life)
                                                                for a, b, c in (more[0] if more else [(0, 0, 0)])])
                        for k, x, y, *more in enemies]
        self.life, self.back, self.door = life, back, door
        self.t, self.stick_, self.queue, self.past = 1e4, (0, 0), [], []
        self.seen_lag, self.push_lag = seen_lag, push_lag
        self.skewed = False          # the game took the joystick's middle too far left: left pushes go right
        self.kills, self.visits, self.kind, self.hit_at = 0, [], 0, 0
        self.blink, self.dice = blink, random.Random(1)      # chance per tick that a living enemy's bar goes missing a while
        self.bot = hunt.Hunter(self, Coach(), say=lambda *a: None)

    # the phone's side
    def stick(self, dx, dy):
        d = math.hypot(dx, dy)
        side = -1 if self.skewed else 1
        self.queue.append((self.t+self.push_lag, (side*dx/d, dy/d)))

    def release(self):
        self.queue.append((self.t+self.push_lag, (0, 0)))

    def lift(self):
        self.skewed = False
        self.release()

    def open(self, x, y):
        """Is this map point walkable?"""
        row = math.floor(y/PITCH)
        name = self.atlas.at(row, x)
        if name and y-row*PITCH <= TALL+3 and self.atlas.reachable(name, x) or self.atlas.at(row+1, x) and y > (row+1)*PITCH-4:
            return True
        for r, side, u in self.atlas.doors:
            if side == "아래" and r == row and abs(x-u) <= self.door and y-row*PITCH > TALL:
                return True
            if side == "우" and r == row and abs(x-u) <= 18 and abs(y-row*PITCH-TALL/2) <= 16:
                return True
        return False

    def step(self, dt):
        self.t += dt
        while self.queue and self.queue[0][0] <= self.t:
            self.stick_ = self.queue.pop(0)[1]
        nx, ny = self.x+self.stick_[0]*SPEED*dt/FIELD[0], self.y+self.stick_[1]*SPEED*dt/FIELD[1]
        if self.open(nx, ny):
            self.x, self.y = nx, ny
        elif self.open(nx, self.y):
            self.x = nx
        elif self.open(self.x, ny):
            self.y = ny
        for e in self.enemies:
            if e["dead"] is not None and self.t-e["dead"] > self.back:
                e["dead"] = None
                for f in e["foes"]:
                    f["hp"] = self.life
        near = [(math.dist((self.x, self.y), (f["x"], f["y"])), i, f, e) for i, e in enumerate(self.enemies)
                if abs(e["x"]-self.x) < 60 and self.atlas.room(e["x"], e["y"]) == self.atlas.room(self.x, self.y)
                for f in e["foes"] if f["hp"] > 0]
        d, _, f, e = min(near, key=lambda n: n[:2], default=(1e9, 0, 0, 0))
        if d < SWORD and self.t >= self.hit_at:       # single hits, as unevenly as in the game; `life` seconds on average
            f["hp"] -= self.dice.choice((.1, .2, .2, .3))
            self.hit_at = self.t+self.dice.choice((.05, .15, .2, .4))
            if f["hp"] <= 0:
                f["died"] = self.t
            if all(f["hp"] <= 0 for f in e["foes"]):
                e["dead"] = self.t
                self.kills += 1
        self.past.append((self.t, self.x, self.y))

    def picture(self):
        """What the minimap and the field would show, a little late."""
        t, x, y = next((p for p in reversed(self.past) if p[0] <= self.t-self.seen_lag), self.past[0])
        dr, dx = math.floor((y+8)/PITCH), round(x)-HERE[0]
        top = HERE[1]+dr*PITCH-round(y)
        marks, bars = [], []
        for e in self.enemies:
            if e["dead"] is not None and e["dead"] <= t or abs(e["x"]-x) > 420:
                continue
            sx, sy = e["x"]-dx, e["y"]+top-PITCH*dr
            if 620 < sx < 1394 and 180 < sy < 546 and not (abs(sx-HERE[0]) < 30 and -84 < sy-HERE[1] < 6):
                marks.append((e["kind"], round(sx), round(sy)))
            for f in e["foes"]:
                u, v = 293+(f["x"]-x)*FIELD[0]/2, 657+(f["y"]-f["tall"]-y)*FIELD[1]/2
                clear = f["tall"] and abs(f["x"]-x) < 15 and 0 < f["y"]-y < 75      # we stand behind it: see-through
                if self.dice.random() < self.blink:
                    f["gone"] = self.t+self.dice.choice((.1, .1, .2, .3))
                clear = clear or f.get("gone", 0) > self.t
                if (f["hp"] > 0 or f["died"] > t) and 0 <= u < 690 and 289 < v < 1200 and not clear:
                    bars.append((round(u), round(v), max(.02, round(f["hp"]/self.life, 2))))
        return (dr, dx), top, marks, bars

    def run(self, seconds, tick=.05, watch=None):
        sight.worn = lambda h: self.kind
        for _ in range(3):
            self.step(tick)
        self.bot.equip = self.swap
        end = self.t+seconds
        while self.t < end:
            for _ in range(5):
                self.step(tick/5)
            spot, top, marks, bars = self.picture()
            self.bot.note(spot, top, marks, (293, 657, 1.0), bars, self.t)
            self.bot.act(np.zeros((1560, 720, 3), np.uint8), self.t)
            room = self.bot.room
            if not self.visits or self.visits[-1] != room:
                self.visits.append(room)
            if watch:
                watch(self)
        return self

    def swap(self, kind):
        self.release()
        for _ in range(6):
            self.step(.1)
        self.kind = kind
        return True
