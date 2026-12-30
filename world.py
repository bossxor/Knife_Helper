"""Where things are: the fixed room atlas, the minimap view of it, routes, and remembered targets."""
import heapq
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image

from sight import MAP, icons, runs

PITCH, TALL = 186, 140       # a row of rooms every 186 map pixels; a room is 140 tall
HERE = 1008, 364             # the player's feet on the minimap, display pixels
FIELD = 9.4, 7.0             # field pixels per map pixel, across and down
SPEED = 1800                 # field pixels per second at full stick
BAND = 14                    # stay this far inside a room when lining up with a door
BLINK = 60                   # a marker back sooner than this only blinked; the quickest real return took over 90 s
GREY = -1                    # the "chapter" of the grey boss room 1-5
COLOR = {1: (61, 90, 59), 2: (106, 61, 34), 3: (59, 87, 112), 4: (61, 73, 116), 5: (90, 50, 79),
         6: (42, 75, 87), 7: (107, 82, 49), 8: (71, 50, 95), GREY: (92, 92, 92)}


def opened(i):
    """The expanded map window, on a full-resolution capture."""
    button = i[178:226, -92:-47].astype(int)
    return (np.abs(button-[230, 93, 106]) < 12).all(2).sum() > 500 and i[201, -70, 1] < 80


WIDE = 170, 1440, 66, 1406   # the expanded map on a full capture: top, bottom, left, right
ZOOM = .797                  # its size against the minimap


def expanded(i, atlas):
    """The expanded map read against the atlas: (enemy markers in map coordinates, (left, top, right, bottom) shown)."""
    a, b, c, d = WIDE
    p = i[a:b, c:d].astype(np.int16)
    size = round((d-c)/ZOOM/2), round((b-a)/ZOOM/2)
    grey = (np.abs(p-56).max(2) <= 7).mean(1)
    step = PITCH*ZOOM
    rows = np.arange(b-a)
    top = max(range(round(step)), key=lambda t: (lambda gap: grey[gap].mean()-grey[~gap].mean())(
        (rows-t) % step > TALL*ZOOM+2))             # where the rooms of a row begin
    pieces = []
    for k in range(math.ceil((b-a-top)/step)):
        y = round(top+k*step)
        line = np.median(p[y+20:y+90], 0) if y+90 < b-a else None
        if line is None:
            break
        for u, v in runs(np.abs(line-56).max(1) > 7):
            ch = chapter(np.median(line[u+2:v-2], 0)) if v-u > 40 else None
            if ch and pieces and pieces[-1][0] == k and pieces[-1][5] == ch and u-pieces[-1][2]*ZOOM < 9:
                pieces[-1] = (*pieces[-1][:2], v/ZOOM, pieces[-1][3], v >= d-c-2, ch)      # an icon's rim split it
            elif ch:
                pieces.append((k, u/ZOOM, v/ZOOM, u <= 2, v >= d-c-2, ch))
    spot = atlas.locate((0, pieces, [], None))
    if not spot:
        return None
    dr, dx = spot
    dy = dr*PITCH-top/ZOOM
    small = np.array(Image.fromarray(i[a:b, c:d]).resize(size, Image.BOX))
    marks = [(kind, x+dx, y+dy) for kind, x, y in icons(small, True)
             if not (x*ZOOM < 190 and y*ZOOM < 90 or x*ZOOM > d-c-70 and y*ZOOM < 70)]      # weapon legend, close button
    return marks, (dx, dy, dx+(d-c)/ZOOM, dy+(b-a)/ZOOM)


def span(a, b):
    """Walking distance between two map points, in field pixels."""
    return math.hypot((b[0]-a[0])*FIELD[0], (b[1]-a[1])*FIELD[1])


def clean(p, gap):
    """Undo the red low-health vignette; the known grey between rooms (56) tells its strength."""
    if gap[0]-gap[1] <= 4:
        return p
    k = max(.35, min(1, (gap[1]+gap[2])/112))
    return np.stack([(p[..., 0]-(gap[0]-gap[1]))/k, p[..., 1]/k, p[..., 2]/k], -1)


def part(name):
    """The chapter of a room name, as text: "10" for "10-2"."""
    return name.split("-")[0]


def chapter(rgb, colors=COLOR):
    def fit(q, slack):
        d = {n: (np.abs(q-np.array(v))*(.4, 1, 1)).max() for n, v in colors.items()}
        best = min(d, key=d.get, default=None)
        return best if d and d[best] <= slack else None
    # A cleared room is painted about half as bright as its chapter colour. Doubling it doubles the video noise
    # too: the stream read 10 off where a screenshot read 8, and a locked grey area reads 14.
    return fit(rgb, 9) or fit(np.asarray(rgb)*2, 11)


def view(h):
    """(top edge of the current room, room pieces, doors, cleaned picture, pieces of no known chapter colour) in
    display pixels, or None. The last have their colour in place of a chapter."""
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
    pieces, doors, odd = [], [], []

    def white(p):
        q = clean(p, gap)
        return (q.min(-1) > 165) & (np.ptp(q, axis=-1) < 45)
    for k in range(-2, 3):
        y = round(top+93*k)
        a, b = max(0, y+5), min(H, y+65)
        if b-a >= 14:
            wide = 351 if b <= 60 else W         # beside the map button hardly anything is left of the top row
            line, part = clean(np.median(m[a:b, :wide], 0), gap), []
            strange = []
            for u, v in runs(np.abs(line-56).max(1) > 7):
                if v-u < 5:
                    continue
                rgb = np.median(line[u+1:v-1], 0)
                ch = chapter(rgb)
                if ch is None and v-u >= 10:
                    strange.append([u, v, tuple(map(float, rgb))])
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
            pieces += [(k, (ox+u)*2, (ox+v)*2, u <= 1, v >= wide-1, ch) for u, v, ch in part]
            strange = [s for s in strange if not any(p[0] < s[1] and s[0] < p[1] for p in part)]
            odd += [(k, (ox+u)*2, (ox+v)*2, u <= 1, v >= wide-1, rgb) for u, v, rgb in strange]
            part = sorted(part+strange, key=lambda p: p[0])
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
    return (oy+top)*2, pieces, [d for d in doors if real(d)], clean(m, gap), odd


class Atlas:
    def __init__(self, path=Path(__file__).with_name("atlas.json")):
        data = json.loads(path.read_text(encoding="utf8"))
        self.rooms = {n: (row, -1e4 if l is None else l, 1e4 if r is None else r)
                      for n, (row, l, r) in data["rooms"].items()}
        self.doors = [tuple(d[:3]) for d in data["doors"]]
        self.walls = data["walls"]          # nothing west of these is reachable (6-4: the user hunts that end)
        self.base = set(self.rooms)
        self.colors, self.fresh, self.lines, self.looked = {}, [], [], None     # see survey()
        self.link()

    def link(self):
        self.order = sorted(self.rooms, key=lambda n: tuple(map(int, n.split("-"))))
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

    def recall(self, saved):
        """Take up the rooms learned in earlier runs; survey() keeps `saved` up to date."""
        self.saved = saved
        self.colors = {int(n): tuple(c) for n, c in saved.setdefault("colors", {}).items()}
        for name, (row, l, r, left, right) in saved.setdefault("rooms", {}).items():
            if not any(q == row and a < r and l < b for q, a, b in self.rooms.values()):    # atlas.json has it by now
                self.rooms[name] = row, l, r
                self.fresh.append(dict(name=name, row=row, lo=l, hi=r, far=([l]*3, [r]*3), n=99, rgb=[], ch=int(part(name)),
                                       l=[l]*5 if left else [], r=[r]*5 if right else []))
        self.doors += [tuple(d) for d in saved.setdefault("doors", [])
                       if not any(d[:2] == list(e[:2]) and abs(d[2]-e[2]) <= 7 for e in self.doors)]
        self.link()
        for name in [n for n in self.rooms if n not in self.base and not self.links[n]]:
            del self.rooms[name], saved["rooms"][name]
        self.fresh = [f for f in self.fresh if f["name"] in self.rooms]
        self.link()

    def survey(self, seen, spot):
        """Learn rooms and doors that atlas.json lacks. Returns the names of rooms new since the last look.

        A look counts only from a new place: a true edge then stays put on the map, while whatever the game draws over
        the minimap moves along with us. A room needs a solid line leading to it: behind a padlock it is dashed."""
        top, pieces, doors, _, *odd = seen
        odd = odd[0] if odd else []
        dr, dx = spot
        if self.looked and abs(self.looked[1]-dx) < 8 and abs(self.looked[0]-(top-PITCH*dr)) < 8:
            return []
        self.looked = top-PITCH*dr, dx

        def steady(v):
            """The edge most looks agree on, or None."""
            m = float(np.median(v)) if len(v) >= 5 else None
            return m if m is not None and sum(abs(x-m) <= 4 for x in v) >= max(5, .6*len(v)) else None
        new, changed = [], False
        for k, a, b, cut_l, cut_r, c in [*pieces, *odd]:
            row, a, b = k+dr, a+dx, b+dx
            if c == GREY or any(q == row and l-10 < b and a < r+10 for n, (q, l, r) in self.rooms.items() if n in self.base):
                continue
            if isinstance(c, tuple):
                c = chapter(c, self.colors) or c
                if isinstance(c, tuple) and (max(c) < 55 or max(c) > 150 or max(c)-min(c) < 18):
                    continue
            f = next((f for f in self.fresh if f["row"] == row and f["lo"]-10 < b and a < f["hi"]+10), None)
            if f is None:
                f = dict(name=None, row=row, lo=a, hi=b, far=([], []), n=0, rgb=[], ch=None, l=[], r=[])
                self.fresh.append(f)
            f["n"] += 1
            # Seen that far by three looks: one blurred picture joins two rooms.
            f["far"] = sorted([*f["far"][0], a])[:3], sorted([*f["far"][1], b])[-3:]
            f["lo"], f["hi"] = min(f["lo"], f["far"][0][-1]), max(f["hi"], f["far"][1][0])
            if not cut_l:
                f["l"] = f["l"][-14:]+[a]
            if not cut_r:
                f["r"] = f["r"][-14:]+[b]
            if not isinstance(c, tuple):
                f["ch"] = c
            else:
                f["rgb"] = f["rgb"][-14:]+[c]
            left, right = steady(f["l"]), steady(f["r"])
            f["lo"], f["hi"] = l, r = f["lo"] if left is None else left, f["hi"] if right is None else right
            if f["name"] is None:
                way = any(len(d["x"]) >= 5 and (row == q and min(abs(d["x"][0]-l), abs(d["x"][0]-r)) <= 22 if side == "우"
                                                else q in (row-1, row) and l < d["x"][0] < r)
                          for d in self.lines for q, side in [d["at"]])
                if not way or f["n"] < 8 or r-l < 60 or left is None and right is None:
                    continue
                if f["ch"] is None:
                    rgb = np.median(f["rgb"], 0)
                    if (np.abs(np.array(f["rgb"])-rgb).max(1) <= 9).mean() < .7:
                        continue                # no colour of its own: noise
                    f["ch"] = max(int(part(n)) for n in self.rooms)+1
                    self.colors[f["ch"]] = self.saved["colors"][str(f["ch"])] = tuple(map(float, rgb))
                f["name"] = f"{f['ch']}-{1+max((int(n.split('-')[1]) for n in self.rooms if part(n) == str(f['ch'])), default=0)}"
                new.append(f["name"])
            room = f["row"], round(l), round(r)
            old = self.rooms.get(f["name"])
            if old is None or max(abs(x-y) for x, y in zip(old, room)) > 3:
                self.rooms[f["name"]] = room
                self.saved["rooms"][f["name"]] = [*room, left is not None, right is not None]
                changed = True
        for k, side, x in doors:
            row, x = k+dr, x+dx
            if any(q == row and s == side and abs(u-x) <= 7 for q, s, u in self.doors):
                continue
            line = next((d for d in self.lines if d["at"] == (row, side) and abs(d["x"][0]-x) <= 5), None)
            if line is None:
                line = dict(at=(row, side), x=[])
                self.lines.append(line)
            line["x"] = line["x"][-14:]+[x]
            if len(line["x"]) < 5:
                continue
            x = round(float(np.median(line["x"])))
            ends = (self.at(row, x), self.at(row+1, x)) if side == "아래" else (self.at(row, x-30), self.at(row, x+30))
            if all(ends) and set(ends)-self.base:
                self.doors.append((row, side, x))
                self.saved["doors"].append([row, side, x])
                changed = True
        if changed:
            self.link()
        return new

    def locate(self, seen, before=None):
        """(row shift, dx): display x + dx = map x. Votes of room edges and doors against the atlas."""
        _, pieces, doors, _, *odd = seen
        if self.colors and odd:
            pieces = pieces+[(*p[:5], ch) for p in odd[0] for ch in [chapter(p[5], self.colors)] if ch]

        def fits(name, ch):
            return name == "1-5" if ch == GREY else name != "1-5" and int(part(name)) == ch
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
                    if ch == GREY:
                        continue            # a padlock looks grey too, wherever a room is still locked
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
                if now-t["dead"] >= BLINK:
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
