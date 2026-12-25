"""실제 화면과 터치 흐름을 단계별로 검사한다. 모의 게임은 쓰지 않는다."""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

import hunt
import macro
import sight
import simulate
import world
from phone import Phone

SHOTS = Path("shots")
FIELD_SHOTS = ("now.png", "loop.png", "weapon_after.png")
BAG_SHOTS = ("bag_now.png", "shape_now.png")


def half(path):
    im = np.array(Image.open(path).convert("RGB"))
    if im.shape[0] > 1600:
        im = np.array(Image.fromarray(im).resize((im.shape[1]//2, im.shape[0]//2)))
    return im


def slots(h):
    """sight.worn과 같은 칸. 점수와 실패 이유를 같이 돌려준다."""
    out = []
    for x in (21, 118, 215):
        q = h[1453:1473, x+1:x+22].max(2)
        lo, hi = np.percentile(q, 6), np.percentile(q, 75)
        row = {"contrast": round(float(hi-lo), 1)}
        if hi-lo < 15:
            row["fail"] = "contrast"
            out.append(row)
            continue
        mask = q < (lo+hi)/2
        v, u = np.where(mask)
        row["ink"] = int(len(u))
        if len(u) < 40:
            row["fail"] = "ink"
            out.append(row)
            continue
        g = mask[v.min():v.max()+1, u.min():u.max()+1].astype("uint8")*255
        g = np.array(Image.fromarray(g).resize((16, 20))) > 120
        fits = [float((g & t).sum()/max(1, (g | t).sum())) for t in sight.BLADES]
        order = sorted(fits)
        row["iou"] = [round(f, 3) for f in fits]
        row["best"] = int(np.argmax(fits))
        row["gap"] = round(order[-1]-order[-2], 3)
        if order[-1] < .65 or order[-1]-order[-2] < .15:
            row["fail"] = "iou"
        out.append(row)
    return out


class Stick:
    def __init__(self):
        self.got = (0.0, 0.0)

    def stick(self, dx, dy):
        self.got = (float(dx), float(dy))

    def release(self):
        self.got = (0.0, 0.0)

    def tap(self, x, y):
        pass


def place(h):
    seen = world.view(h)
    if not seen:
        return None, None, None
    spot = world.Atlas().locate(seen)
    if not spot:
        return seen, None, None
    here = (world.HERE[0]+spot[1], world.HERE[1]-seen[0]+world.PITCH*spot[0])
    return seen, spot, (world.Atlas().room(*here), here)


def fight_on(h):
    phone = Stick()
    bot = hunt.Hunter(phone, simulate.Coach(), say=lambda *a: None)
    if not bot.sense(h, 10) or not bot.live:
        return bot, None, phone.got
    foe = min(bot.live, key=lambda f: f["d"])
    feet = bot.feet(foe["x"], foe["y"]-bot.atlas.rooms[bot.room][0]*world.PITCH)
    bot.fight(foe, None, 10)
    return bot, (foe, feet), phone.got


def show(name, h):
    bars = sight.bars(h)
    ranks = sight.ranks(h, *bars[0][:2]) if bars else None
    seen, spot, placed = place(h)
    print(name)
    print("  field", bool(sight.field(h)), "bag", sight.bag(h), "own", sight.own(h),
          "bars", bars, "ranks", ranks, "worn", sight.worn(h), "legend", sight.legend(h))
    print("  slots", slots(h))
    print("  view", None if not seen else (round(seen[0], 1), len(seen[1]), len(seen[2])),
          "locate", spot, "room", None if not placed else (placed[0], tuple(map(round, placed[1]))))
    return bars, placed


def offline():
    bad = 0
    fields = [SHOTS/n for n in FIELD_SHOTS if (SHOTS/n).exists()]
    bags = [SHOTS/n for n in BAG_SHOTS if (SHOTS/n).exists()]
    for name in ("harness_field.png", "harness_stream.png", "harness_after_bag2.png"):
        if (SHOTS/name).exists():
            fields.append(SHOTS/name)
    if (SHOTS/"harness_bag.png").exists():
        bags.append(SHOTS/"harness_bag.png")
    for path in sorted(SHOTS.glob("harness_bag_*.png")):
        show(path.name+" (닫은 직후)", half(path))
    if not fields or not bags:
        print("FAIL 필드나 가방 캡처가 없다")
        return 1
    for path in fields:
        h = half(path)
        bars, placed = show(path.name, h)
        if not sight.field(h) or sight.bag(h) or sight.worn(h) is None or not sight.own(h) or not bars or not placed or not placed[0]:
            print("  FAIL 필드 판독", path.name)
            bad += 1
            continue
        bot, fight, stick = fight_on(h)
        foe = None if not fight else fight[0]
        print("  feet", None if not fight else fight[1], "stick", tuple(round(v, 2) for v in stick),
              "foe_d", None if not foe else round(foe["d"]))
        if foe and foe["d"] > hunt.SWORD and stick == (0.0, 0.0):
            print("  FAIL 먼 적인데 스틱 0", path.name)
            bad += 1
    for path in bags:
        h = half(path)
        show(path.name, h)
        if sight.field(h) or not sight.bag(h):
            print("  FAIL 가방 판독", path.name, "bag", sight.bag(h), "close", h[626, 666].tolist())
            bad += 1
    print("FAIL" if bad else "PASS", "offline", "fails", bad)
    return 1 if bad else 0


def save_frame(frame, path):
    Image.fromarray(frame).save(path)


def live_bag():
    if not macro.focused():
        print("FAIL 게임 전경 아님")
        return 1
    phone = Phone(macro.ADB)
    try:
        frame = None
        end = time.time()+8
        while time.time() < end and frame is None:
            frame = phone.fresh(0, 1)
        if frame is None or not sight.field(frame):
            save_frame(frame if frame is not None else np.zeros((1560, 720, 3), np.uint8), SHOTS/"harness_bag_nofield.png")
            print("FAIL 필드 아님", SHOTS/"harness_bag_nofield.png")
            return 1
        before = sight.worn(frame)
        print("시작 worn", before, "slots", slots(frame))
        bot = hunt.Hunter(phone, simulate.Coach(), say=print)
        for step, kind in enumerate((0, 1, 2)):
            t0 = time.time()
            before_frame = phone.fresh(0, 1)
            before = None if before_frame is None else sight.worn(before_frame)
            try:
                ok = bot.equip(kind)
            except Exception as exc:
                shot = phone.fresh(0, 1)
                path = SHOTS/f"harness_bag_{step}_crash.png"
                if shot is not None:
                    save_frame(shot, path)
                print("FAIL equip 예외", type(exc).__name__, exc, path)
                phone.tap(1333, 1252)
                return 1
            after = phone.fresh(0, 1)
            path = SHOTS/f"harness_bag_{step}.png"
            if after is not None:
                save_frame(after, path)
            row = None if after is None else sight.bag(after)
            worn = None if after is None else sight.worn(after)
            field = None if after is None else bool(sight.field(after))
            print(f"단계 {kind} {time.time()-t0:.2f}s ok {ok} bag {row} worn {before}->{worn} field {field} 저장 {path}")
            if not ok or worn != kind or not field:
                print("FAIL 장착", kind, path)
                if after is not None and sight.bag(after):
                    phone.tap(1333, 1252)
                return 1
        print("PASS live-bag")
        return 0
    finally:
        phone.release()
        phone.close()


def live_fight(seconds):
    if not macro.focused():
        print("FAIL 게임 전경 아님")
        return 1
    phone = Phone(macro.ADB)
    bot = hunt.Hunter(phone, simulate.Coach(), say=print)
    log = SHOTS/"harness_fight.jsonl"
    start = time.time()
    last = 0
    prev_fill = None
    drops = 0
    kills0 = None
    try:
        with log.open("w", encoding="utf8") as out:
            while time.time()-start < seconds:
                frame = phone.fresh(last, 1)
                now = time.time()
                if frame is None:
                    continue
                last = phone.at
                bot.tick(frame, now)
                if kills0 is None:
                    kills0 = bot.kills
                foe = min(bot.live, key=lambda f: f["d"], default=None)
                fill = None if not foe else round(foe["fill"], 3)
                drop = prev_fill is not None and fill is not None and fill < prev_fill-0.02
                drops += bool(drop)
                stick = bot.pushed[-1][1:] if bot.pushed else (0, 0)
                row = dict(t=round(now-start, 2), here=None if not bot.here else [round(bot.here[0]), round(bot.here[1])],
                           room=bot.room, bar=None if not foe else [round(foe["px"][0]), round(foe["px"][1]), fill],
                           stick=[round(stick[0], 2), round(stick[1], 2)], drop=drop, kills=bot.kills, worn=bot.kind)
                print(row)
                out.write(json.dumps(row, ensure_ascii=False)+"\n")
                if fill is not None:
                    prev_fill = fill
        kills = bot.kills-(kills0 or 0)
        path = SHOTS/"harness_fight_end.png"
        frame = phone.fresh(0, 1)
        if frame is not None:
            save_frame(frame, path)
        ok = drops > 0 or kills > 0
        print(("PASS" if ok else "FAIL"), "live-fight", "drops", drops, "kills", kills, "저장", path, log)
        return 0 if ok else 1
    finally:
        phone.release()
        phone.close()


def replay(path):
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf8").splitlines() if line.strip()]
    if not rows:
        print("FAIL 빈 trace")
        return 1
    kinds = [r[9] for r in rows]
    none = sum(k is None for k in kinds)
    flips = 0
    last = None
    last_t = 0
    prev = None
    for r in rows:
        kind = r[9]
        if kind is None or kind == last:
            continue
        if prev is not None and kind == prev and r[0]-last_t <= 10:
            flips += 1
        prev, last, last_t = last, kind, r[0]
    dt = max(1e-6, rows[-1][0]-rows[0][0])
    kills = (rows[-1][6] or 0)-(rows[0][6] or 0)
    log = Path(path).with_name("training.log")
    fails = 0
    jams = []
    if log.exists():
        for line in log.read_text(encoding="utf8", errors="replace").splitlines():
            if "장비" in line and "실패" in line:
                fails += 1
            if "길 막힘" in line:
                jams.append(line)
    print("rows", len(rows), "초", round(dt, 1))
    print("무기 교체 실패", fails, "(training.log)")
    print("10초 안 왕복", flips)
    print("worn None", none, "비율", round(none/len(rows), 3))
    print("길 막힘", len(jams))
    for line in jams[-8:]:
        print(" ", line)
    print("처치", kills, "속도", round(kills/dt*60, 2), "/분")
    return 0


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--offline", action="store_true")
    p.add_argument("--live-bag", action="store_true")
    p.add_argument("--live-fight", nargs="?", const=20, type=float)
    p.add_argument("--replay")
    args = p.parse_args()
    if args.offline:
        raise SystemExit(offline())
    if args.live_bag:
        raise SystemExit(live_bag())
    if args.live_fight is not None:
        raise SystemExit(live_fight(args.live_fight))
    if args.replay:
        raise SystemExit(replay(args.replay))
    p.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main() or 0)
