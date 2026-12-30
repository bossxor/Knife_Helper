"""Decisions on the live picture: which enemy, which room, which weapon, and where to push the stick."""
import json
import math
from collections import Counter, deque
from statistics import median

import sight
import world
from world import BAND, FIELD, HERE, PITCH, SPEED, TALL, part, span

WEAK = {2: 1, 3: 2, 4: 0, 5: 1, 6: 2, 7: 0}      # chapter -> weapon its enemies are weak to
ROOM_WEAK = {"1-5": 0}      # rooms that differ from their chapter: the grey boss room 1-5 falls to weapon 1 (code 0)


def weak(room):
    """The weapon a room's enemies are weak to, or None where it is not known."""
    return ROOM_WEAK.get(room, WEAK.get(int(part(room)))) if room else None
SWORD = 21           # map pixels the swords surely reach, the same in every direction; hits were seen up to 24
STAND = 14           # stand this far from an enemy, on the side of the next one
FRONT, WALL = 12, 148     # where to stand in a room against bamboos at its upper wall, and pushed against the lower one
LAG = .16            # seconds between a stick command and its effect on the picture
MAP_EVERY = 240      # seconds between two looks at the expanded map
LOOK = 300           # seconds a glance at a piece of a room stays valid
PIECE = 100          # map pixels per piece of a room


def tour(start, stops, end=None):
    """Short open path through all stops: nearest neighbour, then 2-opt."""
    left, path, at = list(stops), [], start
    while left:
        at = min(left, key=lambda p: span(at, p))
        left.remove(at)
        path.append(at)
    if len(path) < 3:
        return path
    better = True
    while better:
        better = False
        whole = [start, *path, end]
        for i in range(len(path)-1):
            for j in range(i+1, len(path)):
                a, b, c, d = whole[i], path[i], path[j], whole[j+2]
                gain = span(a, b)-span(a, c)+(span(c, d)-span(b, d) if d else 0)
                if gain > 1:
                    path[i:j+1] = path[i:j+1][::-1]
                    whole, better = [start, *path, end], True
    return path


class Stop(tuple):
    """A map point (x, y) worth walking to; `why` is the target or enemy bar behind it, if any."""
    why = None

    @property
    def key(self):
        return id(self.why) if self.why else tuple(self)


def stop(x, y, why=None):
    s = Stop((x, y))
    s.why = why
    return s


class Hunter:
    def __init__(self, phone, coach, say=print, trace=None):
        self.phone, self.coach, self.say, self.trace = phone, coach, say, trace
        self.atlas = world.Atlas()
        self.atlas.recall(coach.data.setdefault("map", {}))
        self.targets = world.Targets(coach.data.setdefault("targets", []))
        # 12-29: a false 흑귀 from the player avatar was saved off 1-5 and kept pulling the hunt.
        self.targets.items = [t for t in self.targets.items
                              if t["kind"] != "흑귀" or self.atlas.room(t["x"], t["y"]) == "1-5"]
        for t in self.targets.items:
            if t["wait"] and t["wait"] < world.BLINK:       # learned from a blink before 12-30
                t["wait"] = None
        self.bound = None                       # the room the tour was heading for when something on the way held us
        self.map_at = 0                         # when to open the expanded map next
        self.menace = None, 0                   # the special enemy we last stood beside, and when
        self.fell = []                          # (when, room) of our deaths in this run
        self.glance = coach.data.setdefault("glance", {})      # "room/piece" -> when it was last on the minimap
        self.closed = coach.data.setdefault("closed", {})      # door -> do not try again before
        self.spot = self.here = self.room = self.goal = self.bar = None
        self.plan = self.next = None            # keys of the stop we are at or heading for, and of the one after it
        self.last = coach.data.setdefault("last", {})          # chapter -> health levels at which packs were last seen
        self.foes, self.pushed, self.steps = [], deque(maxlen=60), deque(maxlen=60)
        self.live, self.done = [], set()        # enemies taken to be alive; ids of markers whose pack has just died
        self.leap, self.leaps = None, 0
        self.missing = {}                       # door -> looks in a row at which its line was not solid
        self.bare = {}                          # id of a marker on screen -> since when it shows no health bar
        self.health, self.health_at, self.seen_at = 1.0, 0, 0
        self.well_mid, self.well_wait = False, 0
        self.refill = self.full_at = 0          # since when a death keeps us at the well; when health was last short
        self.well_best = self.well_at = 0       # best health since we came to the well, and when it last rose
        self.levels = deque(maxlen=15)
        self.pulse = deque(maxlen=90)           # (when, health) of the last seconds
        self.kind, self.sure = None, False      # weapon in hand; not sure until the first swap of our own
        self.entered = set()                   # rooms walked into this run; a chapter is not left with one unseen
        self.boss_at = None                    # since when we have been at the black boss without killing it
        self.held = None                       # special target, its weapon, last seen
        self.fails, self.blind = 0, None       # swaps failed in a row; since when the badges have been unreadable
        self.ticks = self.kills = self.deaths = self.jam = 0
        self.swap_at = self.flee_until = self.brave_until = self.jam_at = self.room_at = 0
        self.side = None
        self.chase, self.near_at = (None, 0), 0     # which stop, since when; last moment still away from it
        self.recent = deque()

    # ---- what is around -------------------------------------------------------------------------------------------

    def sense(self, h, now):
        """Read one picture. False when the minimap cannot be placed."""
        seen = world.view(h)
        spot = seen and self.atlas.locate(seen, self.spot)
        if spot and self.here and math.dist((HERE[0]+spot[1], HERE[1]-seen[0]+PITCH*spot[0]), self.here) > 150:
            # Nobody walks that far in a frame: two rooms look alike, or we died and are back at the well.
            self.leaps = self.leaps+1 if spot == self.leap else 1
            self.leap = spot
            if self.leaps < 8:
                return False
        self.leaps = 0
        if spot:
            self.note(spot, seen[0], sight.icons(seen[3]), sight.own(h), sight.bars(h), now)
            if self.ticks % 10 == 0:
                self.gates(seen[0], seen[2])
            self.explore(seen, spot, h)
        return bool(spot)

    def explore(self, seen, spot, h):
        """Put rooms the atlas lacks on the map as they come into view, and learn there what their enemies are weak to."""
        for name in self.atlas.survey(seen, spot):
            self.say("새 방 배움", name, self.atlas.rooms[name])
        if self.room and part(self.room) != "1" and weak(self.room) is None and self.ticks % 10 == 0:
            kind = sight.legend(h)[1]
            if kind is not None:
                reads = self.atlas.saved.setdefault("weak", {}).setdefault(self.room, [0, 0, 0])
                reads[kind] += 1

    def weak(self, room):
        reads = self.atlas.saved.get("weak", {}).get(room) if room else None
        return reads.index(max(reads)) if reads and sum(reads) >= 5 else weak(room)

    def note(self, spot, top, marks, own, bars, now):
        """Update position, remembered targets, followed enemies and health."""
        self.ticks += 1
        self.spot = dr, dx = spot
        here = HERE[0]+dx, HERE[1]-top+PITCH*dr
        if self.here and math.dist(here, self.here) > 150 and abs(here[0]-733) < 45 and here[1] < 60:
            self.died(now)
        self.here, self.seen_at = here, now
        name = self.atlas.room(*here)
        if name:
            self.entered.add(name)
        if name and name != self.room:
            self.room, self.room_at, self.plan, self.foes, self.live = name, now, None, [], []     # behind the door: past
        marks = [m for m in marks if m[0] != "흑귀"
                 or self.atlas.room(m[1]+dx, m[2]-top+PITCH*dr) == "1-5"]
        for t in self.targets.update(marks, top, dr, dx, now):
            if span(here, (t["x"], t["y"])) < 1000:
                self.kills += 1
                self.recent.append(now)
                self.coach.count("처치 "+t["kind"])
                if "level" in t and self.room:
                    self.last[part(self.room)] = self.last.get(part(self.room), [])[-8:]+[t["level"]]
        if self.ticks % 5 == 0:
            self.look(top, dr, dx, now)
        if own:
            # Swords flying over the bar hide its fill for a moment, so only a lasting low level counts.
            self.levels.append((now, own[2]))
            self.pulse.append((now, own[2]))
            self.bar, self.health, self.health_at = own, max(v for t, v in self.levels if now-t < .4), now
        self.follow(bars, now)

    def gates(self, top, drawn):
        """An open way is a solid white line on the minimap; behind a padlock it is dashed. Go by what is drawn now."""
        dr, dx = self.spot
        drawn = {(k+dr, side, x+dx) for k, side, x in drawn}
        for door in self.atlas.doors:
            row, side, x = door
            y = row*PITCH+(TALL/2 if side == "우" else (TALL+PITCH)/2)
            if not (210 < y+top-PITCH*dr < 510 and world.Targets.shown(x, y, top, dr, dx)):
                continue
            solid = any(a == row and b == side and abs(c-x) <= 7 for a, b, c in drawn)
            self.missing[door] = 0 if solid else self.missing.get(door, 0)+1
            if self.missing[door] == 8:
                self.say("잠긴 길, 돌아감", door)

    def look(self, top, dr, dx, now):
        shown = world.Targets.shown
        for name, (row, l, r) in self.atlas.rooms.items():
            if abs(row-dr) <= 2:
                for x in self.pieces(name):
                    if shown(x, row*PITCH+40, top, dr, dx) or shown(x, row*PITCH+110, top, dr, dx):
                        self.glance[f"{name}/{x:.0f}"] = round(now)
        for t in list(self.targets.items):
            if t["dead"] is not None and now > self.back(t) and shown(t["hx"], t["hy"], top, dr, dx):
                # Due but plainly absent: a longer wait, a wanderer's old place, or no lives left today.
                t["miss"] = t.get("miss", 0)+1
                t["wait"] = round((now-t["dead"])*1.4+40)
                if t["miss"] > 3:
                    self.targets.items.remove(t)

    def census(self, marks, box, now):
        """Take the expanded map at its word: who is alive, who is not, and which rooms need no look."""
        left, top, right, bottom = box

        def inside(x, y):
            return left+20 < x < right-20 and top+20 < y < bottom-20
        free = [m for m in marks if m[0] != "흑귀" and self.atlas.room(m[1], m[2])]
        group = {"무기", "중간보스", "보스", "느낌표"}
        for t in self.targets.items:
            if t["kind"] == "흑귀" or not inside(t["hx"], t["hy"]) or not inside(t["x"], t["y"]):
                continue
            m = min((m for m in free if m[0] in (t["kind"], "적?") or {m[0], t["kind"]} <= group),
                    key=lambda m: math.dist(m[1:], (t["x"], t["y"])), default=None)
            if m and math.dist(m[1:], (t["x"], t["y"])) < 26:
                free.remove(m)
                if t["dead"] is not None and now-t["dead"] >= world.BLINK:
                    t["wait"] = round(min(t["wait"] or 1e9, now-t["dead"]))      # back by now, maybe long since
                if not t.get("misses") and not t.get("fails"):
                    t["rest"] = 0
                t.update(x=m[1], y=m[2], dead=None, seen=now, lost=0, miss=0, n=max(9, t["n"]))
            elif t["dead"] is None:
                t["dead"], t["lost"] = now, 0
            elif now > self.back(t):
                t["wait"] = round((now-t["dead"])*1.4+40)
        for kind, x, y in free:
            if kind != "적?":
                self.targets.items.append(dict(x=x, y=y, hx=x, hy=y, kind=kind, seen=now, n=9, dead=None, wait=None,
                                               rest=0, lost=0))
        for name, (row, _, _) in self.atlas.rooms.items():
            for x in self.pieces(name):
                if inside(x, row*PITCH+TALL/2):
                    self.glance[f"{name}/{x:.0f}"] = round(now)

    def follow(self, bars, now):
        """Track enemy bars in map coordinates, measured from the player's own bar."""
        if not self.room or now-self.health_at > .3:
            self.foes, self.live = [], []
            return
        ox, oy = self.bar[:2]
        top = self.atlas.rooms[self.room][0]*PITCH
        for x, y, fill in bars:
            ex, ey = self.here[0]+(x-ox)*2/FIELD[0], self.here[1]+(y-oy)*2/FIELD[1]
            if self.atlas.room(ex, top+50) != self.room or not self.atlas.reachable(self.room, ex):
                continue          # across a wall
            ways = self.feet(ex, ey-top)
            if not any(ways):
                continue          # in the next row
            f = min((f for f in self.foes if f["at"] != now), key=lambda f: abs(f["x"]-ex)+abs(f["y"]-ey), default=None)
            if f is None or abs(f["x"]-ex) > 18 or abs(f["y"]-ey) > 26:
                f = dict(born=now, since=now, hurt=0, turn=0, low=fill, skip=0, levels=deque(maxlen=5), marks=Counter())
                self.foes.append(f)
            f["levels"].append(fill)
            fill = median(f["levels"])
            if fill < f["low"]-.015:
                f["hurt"], f["low"] = now, fill
            elif fill > f["low"]+.1:         # healed, or another enemy in its place
                f["low"] = fill
            way = ways[f["turn"] % len(ways)]
            if not way:
                f["skip"] = now+1
            foot, stand, t = way or (9e3, 9e3, None)
            f.update(x=ex, y=ey, fill=fill, at=now, px=(x, y), target=t, foot=top+foot, stand=top+stand, ways=len(ways))
            f["d"] = math.dist(self.here, (ex, f["foot"]))
            if f["d"] > SWORD*1.15:
                f["since"] = now
            if t:
                t["level"] = fill
        # Bars of living enemies blink. One that vanished in reach, at a level at which enemies die here, is dead at once.
        deadly = self.dying(part(self.room))
        # Most die in one hit from full health. Of 590 bars that vanished in reach, 2% were back after .8 s: do not wait on.
        self.foes = [f for f in self.foes if now-f["at"] < (
            .8 if f["d"] < SWORD*1.4 and (not f["target"] or f["target"]["kind"] == "적") else 1.3)]
        for f in self.foes:
            f["d"] = min(f["d"], math.dist(self.here, (f["x"], f["foot"])))      # we may have moved on since
        self.live = [f for f in self.foes if now-f["at"] < (.1 if f["d"] < SWORD*1.4 and f["fill"] <= deadly else .35)]
        # The marker lingers a moment on the minimap.
        beast = next((f["target"] for f in self.live if f["target"] and f["target"]["kind"] not in ("적", "흑귀")
                      and f["d"] < SWORD*1.5), None)
        if beast:
            self.menace = beast, now
        self.done = ({id(f["target"]) for f in self.foes if f["d"] < SWORD*1.4 and f["fill"] <= deadly}
                     - {id(f["target"]) for f in self.live})
        self.doubt(now)

    def feet(self, x, low):
        """Where the owner of a bar may stand, likeliest first: (y of its feet, y to fight it from, its marker), from the
        top of this room, or None for the room next to it.

        A bar hangs over a human-size enemy as ours hangs over us, so `low`, its height against ours, is where the enemy
        stands. A bamboo's bar hangs 48-74 map pixels higher; bamboos stand at a wall, beside a marker near that wall."""
        top = self.atlas.rooms[self.room][0]*PITCH
        near = [(t["y"]-top, t) for t in self.targets.items if t["dead"] is None and abs(t["x"]-x) < 17]

        def dot(a, b):
            return next((t for m, t in near if a < m < b and t["kind"] == "적"), None)
        out = []
        if -14 < low < 150:
            y = min(max(low, -3), 143)
            gap, t = min([(abs(m-y), t) for m, t in near if -8 < m < 150], key=lambda n: n[0], default=(99, None))
            out.append((gap, (y, y, t)) if gap < 36 else (40, (y, y, None)))
        if -82 < low < -34 and dot(-8, 35):
            out.append((20, (0, FRONT, dot(-8, 35))))
        if 60 < low < 101 and dot(105, 150):
            out.append((20, (141, WALL, dot(105, 150))))
        if low > 100 and dot(178, 221) or low < -34 and dot(-81, -36):
            out.append((37, None))         # a bamboo of the room below, or a small enemy of the one above
        return [way for _, way in sorted(out, key=lambda n: n[0])]

    def doubt(self, now):
        """A marker whose enemies must be in view without a bar is stale: do not walk there now."""
        met = {id(f["target"]) for f in self.foes}
        bare = {}
        top = self.atlas.rooms[self.room][0]*PITCH
        low = self.here[1]-top
        for t in self.targets.items:
            dx, m = t["x"]-self.here[0], t["y"]-top
            if t["kind"] == "흑귀" or t["dead"] is not None or t["rest"] > now or abs(dx) > 46 or not -8 < m < 150 or id(t) in met:
                continue
            # The bar of a bamboo at the upper wall is above the picture from farther down; from behind one it is see-through.
            if low < 26 if m < 35 else low > 138 or abs(dx) > 30 if m > 105 else low < m+70:
                bare[id(t)] = self.bare.get(id(t), now)
                if now-bare[id(t)] > .7:
                    t["rest"] = now+6
                    self.coach.count("빈 표시")
        self.bare = bare

    def died(self, now):
        self.deaths += 1
        self.coach.count("사망")
        foe = min(self.foes, key=lambda f: f["d"], default=None)
        t = foe and foe["target"]
        if not t or t["kind"] == "적":           # the picture darkens and bars are gone: who was beside us just before?
            t = self.menace[0] if now-self.menace[1] < 6 else t
        if t and t["kind"] not in ("적", "흑귀") and t["rest"] <= now:
            self.give_up(t, now)
        # The last reading before the jump: near full means the position was misread, not that we died.
        self.well_mid, self.well_wait = False, 0
        self.refill = self.full_at = now
        self.say("사망, 우물에서 다시 출발", self.room, t["kind"] if t else "", f"체력 {self.health:.2f}")
        self.fell = [(t, n) for t, n in self.fell if now-t < 600]+[(now, self.room)]
        self.foes, self.live, self.plan, self.boss_at = [], [], None, None
        for boss in self.targets.items:         # however long ago its icon was seen: we may have died while not looking
            if boss["kind"] == "흑귀" and self.room == self.atlas.room(boss["x"], boss["y"]):
                boss["rest"] = now+600          # it won this time: hunt the others, try again later

    def rewarded(self):
        """A reward window came up: beside the black boss that is one of its lives (the event counter rose with it)."""
        if self.boss_at is not None:
            self.boss_at = None
            self.say("검은 보스 처치", self.room)

    def forget(self):
        """The position is lost for good: take the next reading as it is, without the leap rule."""
        self.here = self.spot = None

    def give_up(self, t, now):
        """Leave a target that beat us alone for longer every time."""
        t["fails"] = t.get("fails", 0)+1
        t["rest"] = now+min(6*3600, 900*2**t["fails"])

    def beyond(self, f, now):
        """An enemy we could not scratch, left for later: its bar must not hold us."""
        t = f["target"]
        return bool(t and (t.get("misses") or t.get("fails")) and t["rest"] > now)

    # ---- where to go ----------------------------------------------------------------------------------------------

    def pieces(self, name):
        row, l, r = self.atlas.rooms[name]
        l, r = max(l, self.atlas.walls.get(name, -1e5)+15, r-900), min(r, l+900) if l > -1e4 else r
        n = max(1, round((r-l)/PIECE))
        return [l+(k+.5)*(r-l)/n for k in range(n)]

    def back(self, t):
        """When a dead target is expected again."""
        home = self.atlas.room(t["hx"], t["hy"]) or "7-1"
        return t["dead"]+(t["wait"] or (120+120*int(part(home)) if t["kind"] == "적" else 600))

    def dying(self, chapter):
        """Health at which packs here have died. A blink near full health is not a kill."""
        ends = sorted(v for v in self.last.get(chapter, []) if v <= .6)
        return ends[len(ends)*3//4] if len(ends) > 2 else .2

    def barred(self, name, now):
        """Left for later, whatever else we come for: the room killed us twice in ten minutes, or its black boss
        killed or outlasted us."""
        if sum(n == name and now-t < 600 for t, n in self.fell) >= 2:
            return True
        return name == "1-5" and any(t["kind"] == "흑귀" and t["rest"] > now
                                    and self.atlas.room(t["x"], t["y"]) == "1-5"
                                    for t in self.targets.items)

    def stops_in(self, name, now):
        """Everything worth visiting in a room: live targets, due returns, parts not seen for a while."""
        if self.barred(name, now):
            return []
        out = []
        beasts = [(t["x"], t["y"]) for t in self.targets.items if t.get("fails") and t["rest"] > now and t["dead"] is None]
        for t in self.targets.items:
            if t["kind"] == "적" and any(math.dist((t["x"], t["y"]), b) < 60 for b in beasts):
                continue            # beside something that kills us
            if t["rest"] > now or id(t) in self.done or t["n"] < 3 and t["dead"] is None:
                continue
            x, y = (t["x"], t["y"]) if t["dead"] is None else (t["hx"], t["hy"])
            if (t["dead"] is None or now > self.back(t)) and self.atlas.room(x, y) == name and self.atlas.reachable(name, x):
                row = self.atlas.rooms[name][0]*PITCH
                low = min(max(y-row, 4), 138)
                if t["kind"] == "적":         # its marker is drawn nearer to the middle than the pack stands
                    low = FRONT if low < 35 else WALL if low > 105 else low
                out.append(stop(x, row+low, t))
        if not out:
            y = self.atlas.rooms[name][0]*PITCH+TALL/2
            out = [stop(x, y) for x in self.pieces(name) if now-self.glance.get(f"{name}/{x:.0f}", 0) > LOOK]
        return out

    def boss(self, now):
        """The black boss while its icon was seen lately: one that vanished under our feet must not hold us."""
        return next((t for t in self.targets.items
                     if t["kind"] == "흑귀" and t["dead"] is None and t["n"] >= 4 and now-t["seen"] < 10
                     and t["rest"] <= now and self.atlas.room(t["x"], t["y"]) == "1-5"), None)

    def next_goal(self, now):
        """The next room in number order that has something to do."""
        order, routes = self.atlas.order, self.atlas.routes(*self.here, self.shut(now), self.room)
        boss = self.boss(now)
        if boss and self.atlas.room(boss["x"], boss["y"]) in routes:
            return self.atlas.room(boss["x"], boss["y"])
        # Locate can fail in 1-5; after 위치 다시 잡음 the icon is stale and the goal left for 3-1.
        if self.boss_at and now-self.boss_at < 180:
            held = next((t for t in self.targets.items
                         if t["kind"] == "흑귀" and t["rest"] <= now
                         and self.atlas.room(t["x"], t["y"]) == "1-5"), None)
            if held:
                name = self.atlas.room(held["x"], held["y"]) or "1-5"
                if name in routes or self.room == name:
                    return name
        # Clear this room first. A leftover in an earlier room must not pull us out mid-fight.
        # A 무기 icon on the way still does not outrank the numbered goal.
        # A target left for later holds us only while the swords reach it anyway.
        if self.room and not self.barred(self.room, now) and (
                any(f["skip"] < now and f["fill"] > self.dying(part(self.room))
                    and (not f["target"] or f["target"]["kind"] != "무기" and (f["target"]["rest"] <= now
                         or f["d"] < SWORD*1.15 and not self.beyond(f, now))) for f in self.foes)
                or self.room in routes and self.stops_in(self.room, now)):
            return self.room
        # Keep walking to the chosen room while it has a known enemy, and stick to another chapter once we set off:
        # the choices below follow whichever room the feet are in, and a marker that blinks swapped the goal
        # every second on the way.
        if self.goal and self.goal != self.room and self.goal in routes:
            stops = self.stops_in(self.goal, now)
            if any(s.why for s in stops) or stops and self.room and part(self.goal) != part(self.room):
                return self.goal
            # A marker missed for a few frames is marked dead, so the room looks empty and the goal
            # jumped 3-1/3-2 every 0.3s on 12-27 18:16. Keep walking there while it was just seen.
            if not self.barred(self.goal, now) and any(
                    t["dead"] is not None and t["n"] >= 3 and t["rest"] <= now and now-t["seen"] < 2
                    and self.atlas.room(t["hx"], t["hy"]) == self.goal
                    and self.atlas.reachable(self.goal, t["hx"]) for t in self.targets.items):
                return self.goal
        # Fights on the way made us forget where the tour was going: 7 and 8 were never reached from 6.
        if self.bound and self.room and part(self.bound) == part(self.room):
            self.bound = None                   # there: the rules below know the order inside a chapter
        if self.bound:
            if self.bound in routes and self.stops_in(self.bound, now):
                return self.bound
            self.bound = None
        # After this room, take the next unseen room of the same chapter. Do not jump back past it.
        if self.room:
            k = order.index(self.room)
            unseen = next((n for n in order[k+1:]
                           if part(n) == part(self.room) and n not in self.entered and n in routes
                           and not self.barred(n, now)), None)
            if unseen:
                return unseen
        # Before leaving the chapter, a known enemy left behind in it comes first. Earlier chapters wait for the
        # tour to come round again: their respawns pulled the bot back to 1-1 and 5 to 7 were never reached.
        live = next((n for n in order if self.room and part(n) == part(self.room)
                     and n in routes and any(s.why for s in self.stops_in(n, now))), None)
        if live:
            return live
        k = order.index(self.goal or self.room)
        self.bound = next((n for n in order[k:]+order[:k]
                           if n in routes and self.stops_in(n, now)), None)
        return self.bound

    def shut(self, now):
        return {d for d in self.atlas.doors if self.closed.get(str(d), 0) > now or self.missing.get(d, 0) >= 8}

    def travel(self, name, now):
        way = self.atlas.routes(*self.here, self.shut(now), self.room).get(name)
        if not way or not way[1]:
            return False
        door, near, far, _ = way[1][0]
        lined = abs(self.here[0]-door[2]) <= 7 if door[1] == "아래" else abs(self.here[1]-near[1]) <= 12
        self.walk(far if lined else near, now, door)
        return True

    def walk(self, point, now, why):
        """Steer to a point inside this room, leaving a doorway first."""
        row, l, r = self.atlas.rooms[self.room]
        x, y = self.here
        if not isinstance(why, tuple) or abs(x-why[2]) > 40:       # not the door we are heading through
            if y-row*PITCH > TALL+3 and abs(point[0]-x) > 10:
                point = x, row*PITCH+TALL-BAND
            elif x < l-3:
                point = l+BAND, y
            elif x > r+3:
                point = r-BAND, y
        self.unjam(now, why, point)
        self.steer(*point, now, 0 if isinstance(why, tuple) else 50)

    # ---- moving ---------------------------------------------------------------------------------------------------

    def ahead(self, now):
        """Where the character really is once the next command lands: add the pushes not visible yet."""
        x, y = self.here
        marks = [p for p in self.pushed if p[0] > now-LAG]
        before = next((p for p in reversed(self.pushed) if p[0] <= now-LAG), None)
        line = ([(now-LAG, *before[1:])] if before else [])+marks+[(now, 0, 0)]
        for (t, vx, vy), (u, _, _) in zip(line, line[1:]):
            x, y = x+vx*(u-t)*SPEED/FIELD[0], y+vy*(u-t)*SPEED/FIELD[1]
        return x, y

    def push(self, dx, dy, now):
        """Hold the stick in a field direction; (0,0) lets go."""
        d = math.hypot(dx, dy)
        if d:
            self.phone.stick(dx, dy)
        else:
            self.phone.release()
        self.pushed.append((now, dx/d if d else 0, dy/d if d else 0))

    def steer(self, x, y, now, near=50):
        if self.side and now < self.side[0]:
            return self.push(self.side[1], self.side[2], now)
        ax, ay = self.ahead(now)
        dx, dy = (x-ax)*FIELD[0], (y-ay)*FIELD[1]
        if math.hypot(dx, dy) <= near:
            dx = dy = 0
        self.push(dx, dy, now)

    def unjam(self, now, why, aim):
        """Pushing without moving: step aside, and give up on the aim when that keeps failing."""
        self.steps.append((now, *self.here))
        old = next((s for s in self.steps if now-s[0] < .9), None)
        pushing = [p for p in self.pushed if now-p[0] < .9]
        held = [p for p in pushing if p[1] or p[2]]
        # Braking for a point we only think we are reaching lets go every other time: held often enough counts.
        if (now-self.jam_at < 1 or not old or now-old[0] < .6 or not held or len(held) < .4*len(pushing)
                or span(self.here, old[1:]) > 60 or any(f["d"] < SWORD and now-f["hurt"] < 2 for f in self.live)):
            return
        self.jam = self.jam+1 if now-self.jam_at < 6 else 1
        self.jam_at = now
        self.phone.lift()          # the game may have the middle of the joystick somewhere else
        vx, vy = held[-1][1:]
        turn = 1 if self.jam % 2 else -1
        self.side = now+.18+.08*self.jam, -vy*turn, vx*turn
        self.coach.count("막힘")
        if self.jam >= 6:
            self.jam = 0
            if isinstance(why, dict):
                why["rest"] = now+180
            elif isinstance(why, tuple):
                self.closed[str(why)] = now+1800
            # Where it was heading too: the position alone never showed what was in the way.
            self.say("길 막힘, 다른 곳으로", self.room, tuple(map(round, self.here)), "→",
                     why if isinstance(why, tuple) else tuple(map(round, aim)))
            self.plan = None

    # ---- one decision ---------------------------------------------------------------------------------------------

    def tick(self, h, now):
        """Look once, act once. False when the position is unknown."""
        if not self.sense(h, now):
            # Keep hitting the black boss while the map cannot be placed.
            held = next((t for t in self.targets.items
                         if t["kind"] == "흑귀" and t["rest"] <= now
                         and self.atlas.room(t["x"], t["y"]) == "1-5"), None)
            if self.boss_at and self.here and held and now-self.boss_at < 180:
                self.walk((held["x"], held["y"]), now, None)
            elif now-self.seen_at > .4:
                self.push(0, 0, now)
            return False
        self.act(h, now)
        if self.trace:
            foes = [[round(f["x"]), round(f["foot"]), round(f["fill"], 2), round(f["d"]), f["target"]["kind"] if f["target"] else ""]
                    for f in self.live]
            print(json.dumps([round(now, 3), *map(round, self.here), self.room, self.goal, self.health, self.kills, foes,
                              [round(v, 2) for v in self.pushed[-1][1:]] if self.pushed else 0, self.kind]), file=self.trace)
        return True

    def act(self, h, now):
        if not self.room:
            return self.push(0, 0, now)
        # After dying the well fills health: stand in the middle, leave only when it is full.
        # 12-29: respawn is the north rim. start2/demo stand near (736, 18); south rim y~32.
        # One stick step can cross the middle, so hold once the feet have reached it.
        # 12-31: a full bar can read .98. And a well that has not healed us in 15 s will not: go on for a minute.
        # After a death there is no leaving before it is full. Five minutes means something is broken: do not lose the night.
        if self.health < .97:
            self.full_at = now
        if self.refill and (now-self.full_at > .5 or now-self.refill > 300):
            self.say("우물에서 회복 끝", f"체력 {self.health:.2f}", f"{now-self.refill:.0f}초")
            self.refill = 0
        near = self.here and abs(self.here[0]-733) < 45 and self.here[1] < 80
        if self.refill and not near:
            self.well_mid = False
            if self.room == "1-1":
                return self.walk((736, 25), now, None)
            if self.travel("1-1", now):
                return
        thirsty = near and (self.health < .97 or self.refill)
        if not thirsty or self.health > self.well_best+.02:
            self.well_best, self.well_at = self.health if thirsty else 0, now
        if thirsty and not self.refill and 15 < now-self.well_at < 75:
            thirsty = False
        if thirsty:
            if self.well_mid or self.here[1] >= 23 and abs(self.here[0]-736) <= 8 or math.dist(self.here, (736, 25)) <= 4:
                self.well_mid = True
                return self.push(0, 0, now)
            # Picture lag is longer than the walk: pulse, then wait to see the new spot.
            if now >= self.well_wait:
                self.well_wait = now+LAG
                return self.push((736-self.here[0])*FIELD[0], (25-self.here[1])*FIELD[1], now)
            return self.push(0, 0, now)
        self.well_mid = False
        foes = [f for f in self.live if f["skip"] < now and not self.beyond(f, now)]
        # Specials in another room must not pull us off the numbered goal.
        boss = self.boss(now)
        if boss and self.atlas.room(boss["x"], boss["y"]) == self.room:      # go and stand on it until it dies
            self.goal, self.plan = self.room, None
            self.boss_at = self.boss_at or now
            if now-self.boss_at > 180:          # it heals fully each time its green bar fills: too strong for now
                boss["rest"], self.boss_at = now+600, None
                self.say("검은 보스 3분 안에 못 잡음, 나중에", self.room)
            elif not self.arm(h, min(self.live, key=lambda f: f["d"], default=None), now):
                # Stay on it and keep hitting. Running off at low health let it heal, and the user asked to stick.
                # Its body is solid and only its sides are in reach of the swords: get level with it, then lean on it.
                x, y = boss["x"], boss["y"]-8
                side = 1 if self.here[0] > x else -1
                if math.dist(self.here, (x, y)) < 50:
                    if abs(self.here[1]-y) > 14:
                        self.steer(x+36*side, y, now, 0)
                    else:
                        self.push(-side, 0, now)        # not steer: it would count the pushes the body stops as steps made
                else:
                    self.walk((boss["x"], boss["y"]), now, None)
            return
        special = None if self.goal != self.room else min(
            (f for f in foes if f["target"] and f["target"]["kind"] != "적" and f["d"] < SWORD*1.3),
            key=lambda f: f["d"], default=None)
        foe = special or min(foes, key=lambda f: f["d"], default=None)
        # Running away comes first: opening the bag lets go of the stick.
        if self.hide(foes, now) or self.arm(h, special, now):
            return
        if self.ticks % 10 == 0 or not self.goal or self.goal == self.room and not self.stops_in(self.room, now):
            goal = self.next_goal(now)
            if goal != self.goal:
                self.goal, self.plan = goal, None
                self.say("다음 구역", goal)
        if self.goal is None:
            return self.idle(now)
        if foe and not (foe["d"] < SWORD*1.15 and self.goal == self.room):
            foe = None
        aim = self.choose(foes, foe, now) if self.goal == self.room else None
        if foe:
            return self.fight(foe, aim, now)
        if aim:
            if self.reached(aim, now):
                return self.push(0, 0, now)
            return self.walk(aim, now, aim.why)
        if self.goal != self.room and not self.travel(self.goal, now):
            self.say("갈 수 없는 구역", self.goal)
            for x in self.pieces(self.goal):
                self.glance[f"{self.goal}/{x:.0f}"] = round(now)
            for t in self.targets.items:
                if self.atlas.room(t["x"], t["y"]) == self.goal:
                    t["rest"] = max(t["rest"], now+600)
            self.goal = None

    def choose(self, foes, foe, now):
        """The stop to head for, or the one after `foe` while that is being killed.
        Both stay the same until they are done: a flickering bar must not turn us round."""
        foes = [f for f in foes if f is not foe]
        met = {id(f["target"]): f for f in sorted(foes, key=lambda f: -f["d"])}      # the nearest enemy seen of each pack
        stops = [stop(met[id(s.why)]["x"], met[id(s.why)]["stand"], s.why) if id(s.why) in met else s
                 for s in self.stops_in(self.room, now) if id(s.why) in met or not foe or s.why is not foe["target"]]
        loose = [stop(f["x"], f["stand"], f) for f in foes if not f["target"] and now-f["born"] > .3]
        if loose or any(s.why for s in stops):
            stops = [s for s in stops if s.why]+loose
        if not stops:
            return None
        known = {s.key: s for s in stops}
        if self.next not in known:
            self.next = tour(self.here, stops, self.way_out(now))[0].key
        if foe:
            self.plan = id(foe["target"] or foe)      # come back to it should it slip out of reach
            return known[self.next]
        if self.plan not in known:
            self.plan = self.next
        return known[self.plan]

    def way_out(self, now):
        """The door to the next room with something to do: the round through this room should end there."""
        order, routes = self.atlas.order, self.atlas.routes(*self.here, self.shut(now), self.room)
        k = order.index(self.room)
        after = next((n for n in order[k+1:]+order[:k] if n in routes and self.stops_in(n, now)), None)
        return routes[after][1][0][1] if after else None

    def reached(self, s, now):
        """Standing on a stop without any enemy bar: nothing is there."""
        if self.chase[0] != s.key:
            self.chase = s.key, now
        late = now-self.chase[1] > 12
        if span(self.here, s) > 70 and not late:
            self.near_at = now
            return False
        if s.why is None:
            self.glance[f"{self.room}/{s[0]:.0f}"] = round(now)
            return False
        deadly = self.dying(part(self.room or " "))
        gone = next((f for f in self.foes if f.get("target") is s.why), None)
        # A living bar that blinked is still here. Do not mark the stop empty.
        if gone and gone["fill"] > deadly:
            self.near_at = max(self.near_at, gone["at"])
            return True
        # A bar that vanished while already dying is a kill, not a blink. Do not stand the full half second.
        wait = .15 if gone and gone["fill"] <= deadly and now-gone["at"] > .1 else .5
        if not late and now-self.near_at < wait:
            return True
        s.why["rest" if "rest" in s.why else "skip"] = now+(90 if late else 45)
        self.coach.count("빈 표시")
        self.chase, self.plan = (None, 0), None
        return False

    def fight(self, foe, aim, now):
        """Stay in reach of a living enemy, on the side of the next one as long as the swords still hit from there."""
        idle = now-max([foe["since"]]+[f["hurt"] for f in self.foes if f["d"] < 2*SWORD])     # swords pick the nearest
        t = foe["target"]
        if idle > 1.5 and foe["ways"] > 1 and foe["turn"] < 3:       # taken for a bamboo, or a bamboo taken for a small one
            foe["turn"] += 1
            foe["since"] = now
        if t and foe["hurt"]:
            t.pop("misses", None)
        # A bar still in full view gets longer: it may only have blinked, or be slow to drop.
        alive = foe["fill"] > self.dying(part(self.room or " ")) and now-foe["at"] < .4
        if idle > (10 if alive else 5):
            foe["skip"] = now+20
            if t and t["rest"] <= now:
                t["misses"] = t.get("misses", 0)+1
                if t["misses"] < 2:
                    t["rest"] = now+120
                else:
                    # Twice left without a scratch: far too strong for now (6-4: 223M HP against 45K a hit).
                    self.say("피해가 안 들어가 나중에", self.room)
                    self.give_up(t, now)            # half an hour, then twice that each time
            self.coach.count("피해 없음")
            return self.push(0, 0, now)
        if t and t["kind"] != "적" and now-foe["born"] > 60:
            self.give_up(t, now)
            foe["skip"] = now+60
        foe["lean"] = foe.get("lean", True) and idle < .7
        x, y = foe["x"], foe["stand"]
        if foe["lean"]:
            dx, dy = (a-b for a, b in zip(aim or self.ahead(now), (x, y)))
            dy *= y == foe["foot"]           # a bamboo is fought from one height only: from behind it is see-through
            k = min(1, STAND/max(1, math.hypot(dx, dy)))
            x, y = x+dx*k, y+dy*k
        self.steer(x, y, now)

    def hide(self, foes, now):
        """Nearly dead: walk away from enemies until most health is back."""
        if now-self.health_at > 1.5:
            # A blinked own bar must not end a retreat: 12-27 18:18 opened the bag and died in 7-2.
            return self.flee_until >= now
        beast, seen = self.menace
        if beast and now-seen < .5 and beast["rest"] <= now and beast.get("level", 1) > .2:
            # Health taken per second lately. 12-31 7-1: from .56 to .03 in five seconds, so .35 was too late.
            before = max((v for t, v in self.pulse if 1 < now-t < 2.5), default=self.health)
            if self.health < .6 and self.health-(before-self.health) < .3:
                self.give_up(beast, now)
                self.flee_until, self.brave_until = now+18, now+40
                self.coach.count("후퇴")
                self.say("너무 강함, 나중에", self.room, beast["kind"], self.health)
        if self.flee_until < now:
            if self.health > .35 or now < self.brave_until or not any(f["d"] < 75 for f in foes):
                return False
            self.flee_until, self.brave_until = now+18, now+40
            self.coach.count("후퇴")
            self.say("체력 낮음, 물러남", self.room, self.health)
        if self.health > .65:
            self.flee_until = self.brave_until = 0          # healed: the next low reading may run again
            return False
        live = [(t["x"], t["y"]) for t in self.targets.items if t["dead"] is None and now-t["seen"] < 60]
        spots = [p for link in self.atlas.links[self.room] for p in link[1:3]]
        spots += [(x, self.atlas.rooms[self.room][0]*PITCH+TALL/2) for x in self.pieces(self.room)]
        safe = max(spots, key=lambda p: min([span(p, q) for q in live] or [1500], default=0)-.5*span(self.here, p))
        if span(self.here, safe) < 80:
            self.push(0, 0, now)
        else:
            self.walk(safe, now, None)
        return True

    def idle(self, now):
        """Nothing alive anywhere: wait where the next enemy returns."""
        dead = [t for t in self.targets.items if t["dead"] is not None]
        t = min(dead, key=self.back, default=None)
        if t is None:
            return self.push(0, 0, now)
        name = self.atlas.room(t["hx"], t["hy"])
        if name != self.room:
            if not name or not self.travel(name, now):
                self.push(0, 0, now)
            return
        self.steer(t["hx"], t["hy"], now, near=120)

    # ---- weapon ---------------------------------------------------------------------------------------------------

    def arm(self, h, special, now):
        """One weapon per chapter; only a special enemy nearby justifies another swap."""
        self.kind = sight.worn(h)
        if special and special["at"] == now and h is not None:
            special["marks"][sight.ranks(h, *special["px"])] += 1
        if self.kind is not None:
            self.blind = None
        elif self.blind is None:
            self.blind = now
        elif now-self.blind > 10:
            self.say("무기 못 읽음", self.room)
            self.blind = math.inf                # once, until it can be read again
        if now < self.swap_at or self.kind is None:
            return False
        want = self.weak(self.room) if self.goal == self.room else None
        if special:
            marks, seen = (special["marks"].most_common(1) or [((0,), 0)])[0]
            if seen < 3:
                return False
            if max(marks) > 0:
                want = marks.index(max(marks))
                if special.get("target"):
                    self.held = special["target"], want, now
        elif self.held and self.goal == self.room:
            target, held, seen = self.held
            if target.get("dead") is None and now-seen < 2:
                want = held
            else:
                self.held = None
        if want is None:
            return False
        if want == self.kind:
            self.sure = True
            return False
        ok = self.equip(want)
        self.sure = self.sure or ok
        self.fails = 0 if ok else self.fails+1
        # A wrong weapon does a tenth of the damage: retry soon. But 256 failures in a row happened, so then rest.
        self.swap_at = now+(2.5 if ok else 1.5 if self.fails < 3 else 30)
        self.coach.count("장비 교체" if ok else "장비 교체 실패")
        self.say("장비", want+1, "확인" if ok else "실패", self.room,
                 special["target"]["kind"] if special and special.get("target") else "")
        return True

    def equip(self, kind):
        """Open the bag, tap the type, close. Every step waits for the live picture, not for a fixed time."""
        p = self.phone
        p.tap(1347, 2016)
        row = p.wait(sight.bag, 1.5)
        if not row:
            return False
        x, y = row
        p.tap(x-(3-kind)*(120 if y > 2000 else 116), y)
        # A settle only: under the open bag the badges mostly cannot be read, so the check comes after closing.
        p.wait(lambda h: sight.worn(h) == kind, .25)
        p.tap(1333, 1252)
        return bool(p.wait(lambda f: sight.field(f) and sight.worn(f) == kind, 2.0))
