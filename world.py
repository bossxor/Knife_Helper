"""Where things are: the fixed room atlas, the minimap view of it, routes, and remembered targets."""
import heapq
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

from sight import MAP, runs

PITCH, TALL = 186, 140       # a row of rooms every 186 map pixels; a room is 140 tall
HERE = 1008, 364             # the player's feet on the minimap, display pixels
FIELD = 9.4, 7.0             # field pixels per map pixel, across and down
SPEED = 1800                 # field pixels per second at full stick
BAND = 14                    # stay this far inside a room when lining up with a door
COLOR = {1: (61, 90, 59), 2: (106, 61, 34), 3: (59, 87, 112), 4: (61, 73, 116), 5: (90, 50, 79),
         6: (42, 75, 87), 7: (107, 82, 49), 8: (92, 92, 92)}      # 8 is the grey boss room 1-5


def opened(i):
    """The expanded map window, on a full-resolution capture."""
    button = i[178:226, -92:-47].astype(int)
    return (np.abs(button-[230, 93, 106]) < 12).all(2).sum() > 500 and i[201, -70, 1] < 80


def span(a, b):
    """Walking distance between two map points, in field pixels."""
    return math.hypot((b[0]-a[0])*FIELD[0], (b[1]-a[1])*FIELD[1])


def clean(p, gap):
    """Undo the red low-health vignette; the known grey between rooms (56) tells its strength."""
    if gap[0]-gap[1] <= 4:
        return p
    k = max(.35, min(1, (gap[1]+gap[2])/112))
    return np.stack([(p[..., 0]-(gap[0]-gap[1]))/k, p[..., 1]/k, p[..., 2]/k], -1)


def chapter(rgb):
    def fit(q, slack):
        d = {n: (np.abs(q-np.array(v))*(.4, 1, 1)).max() for n, v in COLOR.items()}
        best = min(d, key=d.get)
        return best if d[best] <= slack else None
    # A cleared room is painted about half as bright as its chapter colour. Doubling it doubles the video noise
    # too: the stream read 10 off where a screenshot read 8, and a locked grey area reads 14.
    return fit(rgb, 9) or fit(np.asarray(rgb)*2, 11)


def view(h):
    """(top edge of the current room, room pieces, doors, cleaned picture) in display pixels, or None."""
    m = h[MAP[0]:MAP[1], MAP[2]:MAP[3]].astype(np.int16)
    H, W = m.shape[:2]
    oy, ox = MAP[0], MAP[2]
    yellow = (m[..., 0] > 190) & (m[..., 1] > 130) & (m[..., 2] < 140) & (m[..., 0]-m[..., 2] > 80)
    rows = [(a+b)/2 for a, b in runs(yellow.sum(1) > 55) if b-a <= 5]
    rows = [p for p in rows for q in rows if 66 <= q-p <= 72]
    if not rows:
        return None
    top = rows[0]
    bands = [m[max(0, a):min(H, b)].reshape(-1, 3) for a, b in
             ((int(top)-15, int(top)-5), (int(top)+76, int(top)+87)) if min(H, b)-max(0, a) >= 4]
    if not bands:
        return None
    gap = np.median(np.concatenate(bands), 0)
    pieces, doors = [], []

    def white(p):
        q = clean(p, gap)
        return (q.min(-1) > 165) & (np.ptp(q, axis=-1) < 45)
    for k in range(-2, 3):
        y = round(top+93*k)
        a, b = max(0, y+5), min(H, y+65)
        if b-a >= 14:
            line, part = clean(np.median(m[a:b], 0), gap), []
            for u, v in runs(np.abs(line-56).max(1) > 7):
                if v-u < 5:
                    continue
                ch = chapter(np.median(line[u+1:v-1], 0))
                if part and u-part[-1][1] < 9 and (ch is None or part[-1][2] in (ch, None)):
                    part[-1][1], part[-1][2] = v, part[-1][2] or ch
                else:
                    part.append([u, v, ch])
            part = [p for p in part if p[2] and p[1]-p[0] >= 10]
            # The live stream can paint a short strip the wrong chapter and split one room.
            fixed = []
            i = 0
            while i < len(part):
                u, v, ch = part[i]
                if (fixed and i+1 < len(part) and v-u < 30
                        and fixed[-1][2] == part[i+1][2] and ch != fixed[-1][2]):
                    fixed[-1][1] = part[i+1][1]
                    i += 2
                    continue
                fixed.append([u, v, ch])
                i += 1
            part = fixed
            pieces += [(k, (ox+u)*2, (ox+v)*2, u <= 1, v >= W-1, ch) for u, v, ch in part]
            if 0 <= y+30 and y+40 <= H:
                for p, q in zip(part, part[1:]):
                    if 10 <= q[0]-p[1] <= 25 and white(m[y+30:y+40, p[1]+2:q[0]-2]).mean(1).max() > .9:
                        doors.append((k, "우", (ox+(p[1]+q[0])/2)*2))
        a, b = y+73, y+91
        if a >= 0 and b <= H:
            for u, v in runs(white(m[a:b]).mean(0) > .88):
                if 2 <= v-u <= 7:
                    doors.append((k, "아래", (ox+(u+v)/2)*2))

    def real(d):      # the weapon legend and the avatar draw white lines of their own
        y = (oy+top+93*d[0]+(35 if d[1] == "우" else 82))*2
        return not (d[2] < 830 and y < 300) and not (abs(d[2]-HERE[0]) < 48 and 270 < y < 410)
    return (oy+top)*2, pieces, [d for d in doors if real(d)], clean(m, gap)


class Atlas:
    def __init__(self, path=Path(__file__).with_name("atlas.json")):
        data = json.loads(path.read_text(encoding="utf8"))
        self.rooms = {n: (row, -1e4 if l is None else l, 1e4 if r is None else r)
                      for n, (row, l, r) in data["rooms"].items()}
        self.doors = [tuple(d[:3]) for d in data["doors"]]
        self.walls = data["walls"]          # nothing west of these is reachable (6-4: the user hunts that end)
        self.order = sorted(self.rooms)
        self.links = defaultdict(list)      # room -> (door, where to stand, where it leads, next room)
        for door in self.doors:
            row, side, x = door
            if side == "아래":
                a, b = self.at(row, x), self.at(row+1, x)
                p, q = (x, row*PITCH+TALL-BAND), (x, (row+1)*PITCH+BAND)
            else:
                a, b = self.at(row, x-30), self.at(row, x+30)
                y = row*PITCH+TALL//2
                p, q = (x-13-BAND, y), (x+13+BAND, y)
            if a and b:
                self.links[a].append((door, p, q, b))
                self.links[b].append((door, q, p, a))

    def at(self, row, x, pad=0):
        return next((n for n, (k, l, r) in self.rooms.items() if k == row and l-pad <= x <= r+pad), None)

    def room(self, x, y):
        """The room of a map point; the gap below a room still counts as that room.
        At its top wall the player stands a few pixels above the room's edge."""
        return self.at(math.floor((y+8)/PITCH), x, 14)

    def reachable(self, name, x):
        return x > self.walls.get(name, -1e5)

    def locate(self, seen, before=None):
        """(row shift, dx): display x + dx = map x. Votes of room edges and doors against the atlas."""
        _, pieces, doors, _ = seen

        def fits(name, ch):
            return name == "1-5" if ch == 8 else name != "1-5" and int(name[0]) == ch
        votes = defaultdict(list)
        for j, (k, a, b, cut_l, cut_r, ch) in enumerate(pieces):
            for n, (row, l, r) in self.rooms.items():
                if fits(n, ch):
                    if not cut_l and l > -1e4:
                        votes[row-k].append((l-a, j, "l"))
                    if not cut_r and r < 1e4:
                        votes[row-k].append((r-b, j, "r"))
        for k, side, x in doors:
            for row, other, u in self.doors:
                if other == side:
                    votes[row-k].append((u-x, (k, x), side))
        best = None
        for dr, v in votes.items():
            for dx in {a[0] for a in v}:
                hit = {(j, s): d for d, j, s in v if abs(d-dx) <= 5}
                miss = 0
                for j, (k, a, b, cut_l, cut_r, ch) in enumerate(pieces):
                    here = [(l, r) for row, l, r in self.rooms.values() if row == k+dr]
                    for side, cut, x in (("l", cut_l, a+dx), ("r", cut_r, b+dx)):
                        miss += not cut and (j, side) not in hit and any(l+8 < x < r-8 for l, r in here)
                    n = self.at(k+dr, (a+b)/2+dx)
                    miss += bool(n) and not fits(n, ch)
                score = len(hit)-1.5*miss
                jump = (abs(dx-before[1])+PITCH*abs(dr-before[0])) if before else 1e4
                score -= min(1.5, jump/300) if before else 0
                if best is None or score > best[0]:
                    best = score, dr, round(float(np.median(list(hit.values())))), len(hit), jump
        if best and best[0] >= 1-(1.5 if before else 0) and (best[3] >= 2 or best[4] < 260):
            return best[1], best[2]
        return None

    def routes(self, x, y, closed=(), start=None):
        """{room: (walking distance, doors on the way)}; a door is (door, near side, far side, next room)."""
        start = start or self.room(x, y)
        best, queue, tick = {}, [(0, 0, start, (x, y), ())], 0
        while queue:
            cost, _, name, at, way = heapq.heappop(queue)
            if name in best and best[name][0] <= cost-900:
                continue
            if name not in best:
                best[name] = cost, way
            if len(way) > 14:
                continue
            for link in self.links[name]:
                door, near, far, other = link
                if door in closed or other in best or not self.reachable(name, near[0]):
                    continue
                tick += 1
                heapq.heappush(queue, (cost+span(at, near)+span(near, far), tick, other, far, way+(link,)))
        return best


class Targets:
    """Every enemy marker seen so far, in map coordinates, alive or waiting to come back.

    Plain dicts so they can be stored: x, y (last seen), hx, hy (home), kind, seen, n (sightings),
    dead (time of death or None), wait (seconds until it returned before), rest (ignored until), lost."""

    def __init__(self, items=()):
        self.items = list(items)

    @staticmethod
    def shown(x, y, top, dr, dx):
        """Would a marker at this map point be plainly visible on the minimap now?"""
        sx, sy = x-dx, y+top-PITCH*dr
        return (636 < sx < 1380 and 192 < sy < 532 and not (sx < 844 and sy < 302) and not (sx > 1300 and sy < 280)
                and not (abs(sx-HERE[0]) < 46 and -104 < sy-HERE[1] < 24))

    def update(self, marks, top, dr, dx, now):
        """Match markers to memory. Returns targets that have just disappeared from plain view."""
        free = [t for t in self.items if t["dead"] is None or now-t["dead"] > 2]
        pairs = []
        for j, (kind, sx, sy) in enumerate(marks):
            x, y = sx+dx, sy-top+PITCH*dr
            for t in free:
                same = kind == t["kind"] or kind == "적?" or {kind, t["kind"]} <= {"무기", "중간보스", "보스", "느낌표"}
                d = 0 if kind == t["kind"] == "흑귀" else min(     # there is only one, and it wanders
                    math.dist((x, y), (t["x"], t["y"])) if t["dead"] is None else 99,
                    math.dist((x, y), (t["hx"], t["hy"])))
                if same and d < 22:
                    pairs.append((d+(6 if t["dead"] else 0), j, id(t), t, x, y))
        used, known = set(), set()
        for d, j, key, t, x, y in sorted(pairs, key=lambda p: p[0]):
            if j in used or key in known:
                continue
            used.add(j)
            known.add(key)
            if t["dead"] is not None:
                if marks[j][0] == "적?":
                    continue
                t["wait"] = round(min(t["wait"] or 1e9, now-t["dead"]))
                t["dead"] = None
            t.update(x=x, y=y, seen=now, lost=0, n=min(99, t["n"]+1))
        for j, (kind, sx, sy) in enumerate(marks):
            if j not in used and kind != "적?":
                x, y = sx+dx, sy-top+PITCH*dr
                self.items.append(dict(x=x, y=y, hx=x, hy=y, kind=kind, seen=now, n=1, dead=None, wait=None, rest=0, lost=0))
        gone = []
        for t in self.items:
            if t["dead"] is None and t["seen"] != now and self.shown(t["x"], t["y"], top, dr, dx):
                t["lost"] += 1
                if t["lost"] >= (40 if t["kind"] == "흑귀" else 4):     # its own blows hide the icon
                    t["dead"], t["lost"] = t["seen"], 0
                    gone.append(t)
        # A flicker that never became a steady marker is noise.
        self.items = [t for t in self.items if not (t["dead"] is not None and t["n"] < 4)]
        return [t for t in gone if t["n"] >= 4]
