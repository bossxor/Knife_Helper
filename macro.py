# 개인 학습용 화면 터치. 결제, 광고 클릭, 메모리 수정 없음.
import argparse
import atexit
import gzip
import io
import os
import subprocess
import time
from pathlib import Path

import numpy as np
from PIL import Image

import masks
import sight
import world
from hunt import MAP_EVERY, Hunter
from learning import Coach
from phone import Phone

BASE_W, BASE_H = 1440, 3120
PKG = "net.gameduo.jt"
ROOT = Path(__file__).resolve().parent


sdk = Path(os.environ.get("ANDROID_HOME", str(Path.home() / "AppData/Local/Android/Sdk")))
ADB = str(sdk / "platform-tools/adb.exe") if (sdk / "platform-tools/adb.exe").exists() else "adb"
STATE = ROOT / "shots"



def say(*args):
    print(*args, flush=True)


def sh(*args):
    return subprocess.run([ADB, *map(str, args)], capture_output=True, check=True, timeout=10).stdout


def focused():
    try:
        focus = sh("shell", "dumpsys window | grep -m 1 mCurrentFocus").decode(errors="ignore")
    except subprocess.CalledProcessError:
        return False  # grep exits 1 while the screen is off
    return PKG + "/" in focus and "UnityPlayer" in focus


def decode_frame(raw):
    data = gzip.decompress(raw)
    if len(data) != 16 + BASE_W*BASE_H*4:
        raise ValueError("화면 크기 불일치")
    width,height,fmt,_ = np.frombuffer(data,dtype="<u4",count=4)
    if (width,height,fmt) != (BASE_W,BASE_H,1):
        raise ValueError("화면 형식 불일치")
    return np.frombuffer(data,dtype=np.uint8,offset=16).reshape(BASE_H,BASE_W,4)[:,:,:3]


fast_capture = True


def grab():
    global fast_capture
    if fast_capture:
        try:
            return decode_frame(sh("exec-out","screencap | gzip -1"))
        except (OSError,EOFError,ValueError,subprocess.SubprocessError):
            fast_capture = False
            say("PNG 캡처로 전환")
    raw = sh("exec-out", "screencap", "-p")
    img = Image.open(io.BytesIO(raw))
    if img.size != (BASE_W, BASE_H):
        raise RuntimeError(f"지원 해상도 1440×3120, 현재 {img.size}")
    return np.array(img.convert("RGB"))


def check_stop():
    if os.environ.get("KNIFE_MANAGED") and (STATE/"stop.flag").exists():
        raise KeyboardInterrupt


def still_field(h):
    """The hunt screen is still up: a missed minimap read is not an unknown window."""
    return h is not None and (sight.field(h) or sight.own(h))


def touch(*args):
    check_stop()
    if not focused():
        raise RuntimeError("게임 전경 확인 실패")
    check_stop()
    sh("shell", "input", *args)


def tap_px(x, y):
    touch("tap", int(x), int(y))


def swipe_px(x, y, a, b, ms):
    touch("swipe", x, y, int(a), int(b), int(ms))


def near(p, color, tol=12):
    return np.all(np.abs(p.astype(np.int16) - color) <= tol, axis=-1)


def score(binary, template, w=32, h=12):
    small = np.array(Image.fromarray(binary.astype('uint8') * 255).resize((w, h))) > 120
    ref = np.unpackbits(np.frombuffer(bytes.fromhex(template), dtype=np.uint8)).reshape(h, w)
    return (small & ref).sum() / max(1, (small | ref).sum())


def label(i, x, y, w, h, ref, dark=False):
    p = i[y-h//2:y+h//2, x-w//2:x+w//2, 1]
    return score(p < 123 if dark else p > 190, ref) > .78


def field(i):
    return (near(i[219,1361], (254,190,90), 22) and
            near(i[2010,1347], (255,190,70), 22) and
            near(i[1793,1349], (56,150,131), 40))


def shop_open(i):
    return near(i[219,1361], (245,60,55)) and label(i,720,220,180,90,masks.SHOP)


def stats(i):
    tab = i[2960,101]           # selected: brown, or redder since 12-27; the other tabs are (64,59,57) and (85,58,56)
    return shop_open(i) and (near(tab, (101,74,64)) or near(tab, (118,72,62))) and label(i,235,2970,175,74,masks.STATS)


def result(i):
    return (label(i,720,645,480,90,masks.RESULT) and near(i[2570,505], (56,175,123))
            and label(i,720,2560,160,80,masks.NEXT,True))


def runs(bits):
    edges = np.flatnonzero(np.diff(np.r_[False, bits, False]))
    return zip(edges[::2].tolist(), edges[1::2].tolist())


def free_buttons(i):
    """Green "무료" buttons with their red badge on any shop tab; paid buttons are orange."""
    green = near(i[500:2870,70:448], (56,175,123), 7)
    spots = []
    for a,b in runs(green.sum(1) > 260):
        if not 90 <= b-a <= 120:
            continue
        y = (a+b)//2 + 499
        # The list stops a few pixels off after a swipe, so try the text around the button centre.
        text = max(score(i[y+d-26:y+d+26,211:307,1] < 130, masks.FREE,32,16) for d in range(-4,5))
        if text > .72 and near(i[y-70:y,422:470],(242,46,73),20).sum() > 140:
            spots.append((259,y))
    return spots


def free_spots(i):
    return free_buttons(i) if stats(i) else []


def keep(i):
    """The screen at which a claim gave up: three in a row on 12-27 left nothing to look at."""
    if STATE.exists():
        Image.fromarray(i).save(STATE/"shop_fail.png")


def shop_grab():
    """A capture for the shop. An event's "보상 획득" window can cover it: touch that away first."""
    i = grab()
    if sight.reward(half(i)):
        tap_px(720,220)         # it closes on any touch; the shop's title, so nothing is bought if it went by itself
        time.sleep(.8)
        i = grab()
    return i


def claim_tab(name, x):
    """Take the free item of another shop tab: scroll to its end, tap only a confirmed free button."""
    tap_px(x,2968)
    time.sleep(.8)
    before = None
    for _ in range(12):
        i = shop_grab()
        if not shop_open(i):
            return
        spots = free_buttons(i)
        if spots and free_buttons(shop_grab()) == spots:
            tap_px(*spots[0])
            time.sleep(1)
            i = shop_grab()
            taken = shop_open(i) and spots[0] not in free_buttons(grab())
            say(name,"무료 처리" if taken else "무료 처리 결과 불명")
            if not taken:
                return
            continue
        view = i[540:2840:10,30:1400:10]
        if before is not None and np.mean(before != view) < .01:
            return
        before = view
        swipe_px(695,2390,695,1320,700)
        time.sleep(1.2)


def claim_free():
    i = shop_grab()
    if not shop_open(i):
        if not field(i):
            return False
        tap_px(1345,1790)
        time.sleep(.8)
        i = shop_grab()
    if shop_open(i) and not stats(i):
        tap_px(230,2970)
        time.sleep(.6)
        i = shop_grab()
    count = 0
    if stats(i):
        # A reopened shop can remember the previous scroll position.
        swipe_px(695,880,695,2550,420)
        time.sleep(1.1)
        i = shop_grab()
    for _ in range(40):
        if not stats(i):
            say("능력치 화면 미확인, 수령 중단")
            keep(i)
            return False
        spots = free_spots(i)
        if spots:
            time.sleep(.25)
            again = shop_grab()
            confirmed = free_spots(again)
            if not confirmed:
                return False
            if abs(confirmed[0][1]-spots[0][1])>3:
                i = again
                continue
            tap_px(*confirmed[0])
            time.sleep(1)
            i = shop_grab()
            if not stats(i) or any(abs(y-spots[0][1])<28 for _,y in free_spots(i)):
                say("무료 처리 결과 불명, 중단")
                keep(i)
                return False
            count += 1
            continue
        before = i[540:2840:10,30:1400:10]
        swipe_px(695,2390,695,1320,950)
        time.sleep(1.65)
        i = shop_grab()
        if stats(i) and np.mean(before != i[540:2840:10,30:1400:10]) < .01:
            say("능력치 무료 처리",count)
            claim_tab("혼묵",878)
            tap_px(1360,220)
            time.sleep(.6)
            return True
    say("상점 확인 횟수 초과")
    return False


def event_open(i):
    return near(i[690,1321],(245,60,55)) and label(i,720,691,270,70,masks.EVENT)


def can_start(i):
    # Accept 시작 or 토벌 시작 only, with no cost or ad icons.
    button = i[2450:2560,180:1260]
    if not event_open(i):
        return False
    if label(i,648,2507,128,80,masks.SUBJUGATE,True) and label(i,793,2507,128,80,masks.START,True):
        return (near(button[:,:396],(56,175,123),8).mean()>.98
                and near(button[:,686:],(56,175,123),8).mean()>.98)
    return (label(i,720,2507,128,80,masks.START,True)
            and near(button[:,:455],(56,175,123),8).mean()>.98
            and near(button[:,625:],(56,175,123),8).mean()>.98)


def extra_close(i):
    if field(i) or not near(i[219,1361],(115,84,36),15):
        return False
    crop = near(i[625:689,1273:1337],(245,60,55),18)
    cells = crop.reshape(8,8,8,8).mean((1,3))>.65
    expected = np.array([[abs(x-y)<=1 or abs(7-x-y)<=1 for x in range(8)] for y in range(8)])
    return (1300<crop.sum()<2300 and crop[32,32] and
            np.count_nonzero(cells[1:7,1:7]^expected[1:7,1:7])<=2
            and not cells[[0,7],:].any() and not cells[:,[0,7]].any())


def check_event(i):
    y = next((y for y in (1735,1838) if score(i[y:y+135,24:200].max(2)<46,masks.DEMON)>=.66),None)
    if y is None:
        return
    tap_px(111,y+85)
    time.sleep(.65)
    panel = grab()
    if not event_open(panel):
        # The demon icon can open the 브론즈 리그 window instead; close it by its X.
        tap_px(1326,426)
        time.sleep(.7)
        if not field(grab()):
            raise RuntimeError("이벤트 창 미확인")
        say("리그 창 닫음")
        return False
    if can_start(panel) and can_start(grab()):
        say("이벤트 시작")
        tap_px(720,2507)
        time.sleep(.8)
        return not event_open(grab())
    else:
        say("이벤트 시작 버튼 없음")
        tap_px(1321,690)
    time.sleep(.7)


def read_map(bot, phone):
    """Open the big map, tell the hunter who is left, chapter after chapter, and close it again."""
    def look():
        i = grab()
        return world.expanded(i, bot.atlas) if world.opened(i) else None

    def same(p, q):
        return p and q and len(p[0]) == len(q[0]) and max(abs(a-b) for a, b in zip(p[1], q[1])) < 9
    phone.tap(1371, 201)
    time.sleep(.5)
    got = None
    for _ in range(6):               # it fades in: believe it once two looks agree
        last, got = got, look()
        if same(last, got):
            break
    else:
        got = None
    east = max(r for _, _, r in bot.atlas.rooms.values() if r < 1e4)-30
    west = min(l for _, l, _ in bot.atlas.rooms.values() if l > -1e4)+30
    left, step, seen = {}, 1, got is not None
    for turn in range(5):
        if not got:
            break
        marks, box = got
        bot.census(marks, box, time.time())
        left.update({(round(x/30), round(y/30)): bot.atlas.room(x, y) for _, x, y in marks})
        if step == 1 and box[2] >= east:
            step = -1
            if box[0] <= west or turn:           # the west end was in view, or was passed on the way here
                break
        if step == -1 and box[0] <= west or turn == 4:
            break
        # The first drag also moves up a little: row 4 lies below what the map shows at first.
        swipe_px(720+530*step, 900, 720-530*step, 770 if turn == 0 else 900, 300)
        time.sleep(.2)
        got = look()
    if seen:
        rooms = list(left.values())
        say("지도 확인, 남은 적", len(rooms), {n: rooms.count(n) for n in bot.atlas.order if n in rooms})
    else:
        say("지도 못 읽음")
    phone.tap(1371, 201)
    phone.wait(sight.field, 1.5)


def half(i):
    """A full capture at the size of the live picture, for the shared detectors."""
    return np.array(Image.fromarray(i).resize((720, 1560), Image.BILINEAR))


def close_reward(h, phone):
    """Touch the "보상 획득" window away as soon as the live picture shows it."""
    if not sight.reward(h):
        return False
    phone.tap(720, 2810)
    return True


def windows(i):
    """Close a known window that covers the field. Returns what was closed, or None.

    The 토벌 time-out window also shows paid buttons (₩4,400, ₩39,000): there only the chest and the red 종료하기
    are touched, and only when a second capture agrees."""
    small = half(i)
    for name, test, spot, sure in (
            ("보상 창", lambda f, s: sight.reward(s), (720, 2810), False),
            ("토벌 보상 상자", lambda f, s: sight.event_chest(s), (1276, 1540), True),
            ("토벌 시간 종료", lambda f, s: sight.event_timeout(s), (720, 2620), True),
            ("토벌 종료", lambda f, s: sight.event_over(s), (720, 2564), False),
            ("결과 창", lambda f, s: result(f), (720, 2560), False),
            ("팝업", lambda f, s: extra_close(f), (1305, 657), False),
            ("큰 지도", lambda f, s: world.opened(f), (1371, 201), False),
            ("가방", lambda f, s: sight.bag(s), (1333, 1252), False),
            ("상점", lambda f, s: shop_open(f), (1360, 220), False),
            ("토벌 창", lambda f, s: event_open(f), (1321, 690), False)):
        if test(i, small):
            if sure:
                time.sleep(.3)
                again = grab()
                if not test(again, half(again)):
                    return None
            tap_px(*spot)
            return name
    return None


def show_stats(coach):
    say("누적 관측", coach.stats)
    kinds = {}
    for t in coach.data.get("targets", []):
        kinds.setdefault(t["kind"], []).append(t["wait"])
    for kind, waits in kinds.items():
        known = [w for w in waits if w]
        say(kind, len(waits), "곳, 되살아나는 시간 확인", len(known), "곳",
            f"중간값 {np.median(known)/60:.1f}분" if known else "")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="테스트만 실행")
    parser.add_argument("--stats", action="store_true", help="쌓인 기록 보기")
    parser.add_argument("--minutes", type=float, default=0, help="이 시간만 실행")
    parser.add_argument("--skip-shop", action="store_true", help="상점 무료 받기 안 함")
    parser.add_argument("--skip-event", action="store_true")
    parser.add_argument("--trace", action="store_true", help="판단마다 한 줄씩 shots/trace.jsonl에 기록")
    args = parser.parse_args()
    if args.check:
        import unittest
        suite = unittest.defaultTestLoader.loadTestsFromNames(["test_macro", "test_hunt"])
        raise SystemExit(not unittest.TextTestRunner().run(suite).wasSuccessful())
    STATE.mkdir(exist_ok=True)
    coach = Coach(STATE/"skill.json")
    if args.stats:
        return show_stats(coach)
    managed = bool(os.environ.get("KNIFE_MANAGED"))
    if not managed and os.name == "nt":
        import msvcrt
        lock = (STATE/"run.lock").open("a+b")
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    if not focused():
        if managed:
            return
        sh("shell", "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", 1)
        time.sleep(6)
    phone = Phone(ADB)
    trace = (STATE/"trace.jsonl").open("a", encoding="utf8", buffering=1) if args.trace else None
    bot = Hunter(phone, coach, say, trace)

    def save():
        coach.data["targets"] = bot.targets.items
        coach.save()
    atexit.register(save)
    if not args.skip_shop and not managed:
        coach.data["shop_at"] = 0      # started by hand: look now; the launcher restarts often and keeps the schedule
    started = saved = told = playing = time.time()
    last = kills = ticks = alert = 0
    yielded = relocated = lost = False
    while not args.minutes or time.time()-started < args.minutes*60:
        check_stop()
        if managed and (STATE/"reload.flag").exists():
            say("학습 저장 후 코드 갱신")
            return
        h, now = phone.fresh(last, 2), time.time()
        last = phone.at
        if time.monotonic()-phone.user_at < 8:
            if not yielded:
                say("직접 조작, 손을 뗌")
                yielded = True
            phone.release()          # the owner is playing; never fight over the stick
            playing = now
            bot.sure = False         # they may have changed the weapon
            continue
        if yielded:
            say("다시 사냥")
            yielded = False
        if h is not None and now-playing < .8 and close_reward(h, phone):     # still there later: the slow way below
            say("닫음 보상 창")
            bot.rewarded()
            time.sleep(.3)
            last = time.monotonic()
            continue
        if h is not None and (sight.field(h) or sight.own(h) and now-bot.seen_at < 2) and bot.tick(h, now):
            playing, relocated = now, False
            calm = not bot.foes and bot.health > .5
            # The red "!" on the shop roof means something is free now; a few frames in a row, not more than every 5 min.
            alert = alert+1 if sight.shop_alert(h) else 0
            due = now >= coach.data.get("shop_at", 0) or alert >= 3 and now >= coach.data.get("alert_at", 0)
            if calm and not args.skip_shop and due:
                phone.release()
                time.sleep(.3)
                if alert >= 3:
                    say("상점 알림")
                coach.data["alert_at"] = now+300
                coach.data["shop_at"] = now+(3600 if claim_free() else 600)
                alert, last = 0, time.monotonic()
            elif calm and now >= bot.map_at-(MAP_EVERY-40 if bot.goal is None else 0):
                bot.map_at = now+MAP_EVERY
                read_map(bot, phone)
                last, playing = time.monotonic(), time.time()
            elif calm and not args.skip_event and now >= coach.data.get("event_at", 0):
                phone.release()
                time.sleep(.3)
                coach.data["event_at"] = now+600
                check_event(grab())
                last = time.monotonic()
        elif now-playing > .8:
            phone.release()
            if not focused():
                say("게임 전경 아님, 중지")
                return
            screen = grab()
            closed = windows(screen)
            if not closed and now-playing > 3 and not lost:
                lost = True          # twice 11 s went by like this without a word: keep the first such screen of a run
                say("위치 못 읽음, 화면 저장", bot.room)
                Image.fromarray(screen).save(STATE/"unplaced.png")
                if h is not None:           # 12-31 in 3-2: the capture was readable, the picture the bot had was not kept
                    Image.fromarray(h).save(STATE/"unplaced_live.png")
                    seen = world.view(h)
                    say("직전 위치", bot.spot, "지금 읽기", seen and (bot.atlas.locate(seen, bot.spot), bot.atlas.locate(seen)))
            if closed:
                say("닫음", closed)
                if closed == "보상 창":
                    bot.rewarded()
            elif now-playing > 4 and not relocated and still_field(half(grab())):
                say("위치 다시 잡음")      # walked elsewhere by the owner or a death, or placed wrongly: look afresh, once
                bot.forget()
                relocated, playing = True, now
            elif now-playing > 15:
                say("미확인 화면, 중지")     # the launcher starts a fresh run
                return
            time.sleep(.7)
            last = time.monotonic()
        if now-saved > 20:
            saved = now
            save()
        if now-told > 60:
            say(f"최근 1분 처치 {bot.kills-kills}, 전체 {bot.kills} ({bot.kills/(now-started)*60:.1f}/분), "
                f"초당 판단 {(bot.ticks-ticks)/(now-told):.0f}회, 사망 {bot.deaths}, 위치 {bot.room}")
            told, kills, ticks = now, bot.kills, bot.ticks
    say(f"끝, 처치 {bot.kills}, 사망 {bot.deaths}, 위치 {bot.room}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        say("중지")
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as exc:
        raise SystemExit(f"중지: {exc}")
