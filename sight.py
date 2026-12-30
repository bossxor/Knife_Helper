"""What the half-resolution (720x1560) phone picture shows: health bars, weapon marks, minimap icons."""
import numpy as np
from PIL import Image

import masks

BAR = 134                    # inner width of every health bar
MAP = 86, 276, 308, 699      # minimap: top, bottom, left, right
EMPTY = np.array([42, 39, 49])
BLADES = [np.unpackbits(np.frombuffer(bytes.fromhex(t), np.uint8)).reshape(20, 16).astype(bool)
          for t in (masks.BLADE0, masks.BLADE1, masks.BLADE2)]



def runs(bits):
    e = np.flatnonzero(np.diff(np.r_[False, bits, False]))
    return list(zip(e[::2].tolist(), e[1::2].tolist()))


def field(h):
    """The normal play screen: map button, bag and shop are where they belong."""
    def is_(y, x, rgb, tol):
        return np.abs(h[y, x].astype(int)-rgb).max() <= tol
    return is_(109, 680, (254, 190, 90), 30) and is_(1005, 673, (255, 190, 70), 30) and is_(896, 674, (56, 150, 131), 45)


def shop_alert(h):
    """The red "!" badge on the shop roof: something is free there. Measured on shots/boot.png at display (1404, 1742)."""
    for dy in (-2, 0, 2):
        for dx in (-2, 0, 2):
            y, x = 871+dy, 702+dx
            q = h[y-13:y+13, x-13:x+14].astype(np.int16)
            if q.shape[:2] != (26, 27):
                return False
            R, G, B = q[..., 0], q[..., 1], q[..., 2]
            red = (R > 190) & (G < 100) & (B < 110)
            core, rim = red[3:-3, 3:-3], red.copy()
            rim[3:-3, 3:-3] = False
            mark = q[5:21, 11:16].min(2) > 200        # the white stroke and dot in the middle
            if (core.sum() > 190 and rim.mean() < .25 and 45 <= mark.sum() <= 80
                    and not red[5:21, 12:15].any()):
                return True
    return False


def _share(q, rgb, tol=14):
    return float((np.abs(q.astype(np.int16)-rgb).max(-1) <= tol).mean())


def event_timeout(h):
    """The "시간 종료" window at the end of a 토벌 event: red 종료하기 under two orange paid buttons (₩4,400, ₩39,000).
    Measured on the recording, frames 540-547. Only the red button and the chest are ever touched here."""
    return (_share(h[1282:1292, 210:510], (233, 79, 87)) > .9 and _share(h[1330:1340, 210:510], (233, 79, 87)) > .9
            and _share(h[1282:1340, 210:250], (233, 79, 87)) > .9 and _share(h[1282:1340, 470:510], (233, 79, 87)) > .9
            and _share(h[1190:1212, 160:200], (255, 190, 88)) > .8 and _share(h[1190:1212, 530:560], (255, 190, 88)) > .8)


def event_chest(h):
    """The reward chest of that window carries a red "!" while something is left to take."""
    q = h[715:748, 660:690].astype(np.int16)
    red = (q[..., 0] > 200) & (q[..., 1] < 100) & (q[..., 2] < 110)
    return event_timeout(h) and 120 <= red.sum() <= 300


def event_over(h):
    """The "토벌 종료" summary after it: one green 계속 button, a white title box, no paid buttons."""
    return (_share(h[1252:1266, 210:510], (56, 174, 122), 16) > .9 and _share(h[1300:1312, 210:330], (56, 174, 122), 16) > .9
            and _share(h[1190:1212, 160:200], (214, 200, 187)) > .8 and _share(h[390:420, 400:660], (247, 239, 226), 16) > .9)


def reward(h):
    """The "보상 획득" window, closed by a touch."""
    white = h[592:638, 278:442].min(2) > 200
    small = np.array(Image.fromarray(white.astype("uint8")*255).resize((32, 12))) > 120
    ref = np.unpackbits(np.frombuffer(bytes.fromhex(masks.REWARD), np.uint8)).reshape(12, 32)
    return (small & ref).sum()/max(1, (small | ref).sum()) > .7


def bag(h):
    """Open bag: where its star button is (display pixels), or None."""
    if np.abs(h[626, 666].astype(int)-(245, 60, 55)).max() > 30:
        return None
    for x, y in ((1345, 2824), (1327, 1409)):
        p = h[y//2, x//2].astype(int)
        # Old UI: pulsing gold (250,178,70). Updated UI: cream (243,220,195) on brown button (138,97,82).
        if np.abs(p-(250, 178, 70)).max() <= 30:
            return x, y
        bg = h[y//2-20, x//2].astype(int)
        if np.abs(p-(243, 220, 195)).max() <= 25 and np.abs(bg-(138, 97, 82)).max() <= 25:
            return x, y
    return None


def worn(h):
    """Weapon kind 0-2 from the three badges on the bottom row, -1 when they differ, None when unclear."""
    slots = []
    for x in (21, 118, 215):
        q = h[1453:1473, x+1:x+22].max(2)
        lo, hi = np.percentile(q, 6), np.percentile(q, 75)
        if hi-lo < 15:
            return None
        mask = q < (lo+hi)/2
        v, u = np.where(mask)
        if len(u) < 40:
            return None
        g = mask[v.min():v.max()+1, u.min():u.max()+1].astype("uint8")*255
        g = np.array(Image.fromarray(g).resize((16, 20))) > 120
        fits = [(g & t).sum()/max(1, (g | t).sum()) for t in BLADES]
        top = sorted(fits)
        if top[-1] < .65 or top[-1]-top[-2] < .15:
            return None
        slots.append(int(np.argmax(fits)))
    # A card's colour is its grade, not "in hand". A type button in the bag fills all three slots.
    return slots[0] if len(set(slots)) == 1 else -1


def _edges(fill, dark, tall, need):
    """Left ends of bars: fill colour with the dark frame beside it, straight over `tall` rows."""
    e = np.zeros(fill.shape, bool)
    e[:, 4:-3] = fill[:, 4:-3] & fill[:, 6:-1] & (dark[:, :-7] | dark[:, 1:-6])
    e[:, 1:] |= e[:, :-1]                    # tolerate one pixel of edge wobble
    c = np.cumsum(np.vstack([np.zeros((1, e.shape[1]), np.int16), e]), 0, dtype=np.int16)
    w = c[tall:]-c[:-tall]
    ys, xs = np.where(w >= need)
    return [(int(ys[j]), int(xs[j])) for j in np.argsort(-w[ys, xs], kind="stable")]


def _level(p, fill, x, top):
    """Filled share. The number printed on the bar can hide the end of the fill: take the middle of what it hides."""
    end = min(x+BAR, fill.shape[1])
    rows = slice(top+1, top+18)
    full = np.flatnonzero(fill[rows, x:end].sum(0) >= 2)
    if not len(full):
        return 0
    last = int(full[-1])+1
    if x+last >= fill.shape[1]-1:
        return 1.0           # runs off the screen: how much is missing cannot be seen
    empty = np.flatnonzero((np.abs(p[rows, x+last:end]-EMPTY).max(2) < 9).sum(0) >= 8)
    return round(min(1, (last+(int(empty[0])/2 if len(empty) else 0))/BAR), 2)


def _framed(p, fill, tall=15, need=12, plain=.82):
    """Health bars of one fill colour: (left x, top y, filled share), each with its dark frame all around.
    `plain` is the least share of columns showing nothing but the bar itself."""
    dark = (p < 72).all(2)
    out = []
    for y, x in _edges(fill, dark, tall, need):
        if any(abs(x-a) < 14 and abs(y-b) < 14 for a, b, _ in out):
            continue
        k = np.flatnonzero(fill[max(0, y-6):y+12, x+1:x+4].mean(1) > .6)
        if not len(k):
            continue
        top, end = max(0, y-6)+int(k[0]), min(x+BAR, fill.shape[1])
        if end-x < 30 or top < 5 or top+25 >= fill.shape[0]:
            continue
        up, low = dark[top-3:top, x:end].any(0).mean(), dark[top+20:top+25, x:end].any(0).mean()
        if max(up, low) < .8 or min(up, low) < .45:
            continue
        if end == x+BAR and end+7 < fill.shape[1] and dark[top+3:top+15, end-1:end+7].any(1).mean() < .6:
            continue
        # Every column is fill, cream damage trail, white digits or the bar's own empty colour.
        q = p[top+1:top+4, x:end]
        known = fill[top+1:top+4, x:end] | (np.abs(q-EMPTY).max(2) < 13) | (q.min(2) > 165)
        if (known.mean(0) > .3).mean() < plain:
            continue
        out.append((x, top, _level(p, fill, x, top)))
    return out


def bars(h, y0=284, y1=1235):
    """Enemy health bars: (left x, top y, filled share)."""
    p = h[y0:y1].astype(np.int16)
    R, G, B = p[..., 0], p[..., 1], p[..., 2]
    red = (R > 165) & (G < 128) & (B < 130) & (R-G > 72) & (R-B > 65)
    return [(x, y+y0, f) for x, y, f in _framed(p, red)]


def own(h):
    """The player's bar: (left x, top y, filled share), or None. Usually within a few steps of the middle."""
    p = h[470:860].astype(np.int16)
    R, G, B = p[..., 0], p[..., 1], p[..., 2]
    green = (G > 150) & (R < 140) & (B < 135) & (G-R > 62) & (G-B > 62) | (
        (G > 205) & (R > 125) & (R < 185) & (B > 95) & (B < 165))
    found = [(x, y+470, f) for x, y, f in _framed(p, green, 14, 11, .5)]      # its digits blur into the green
    return min(found, key=lambda b: abs(b[0]-294)+abs(b[1]-660), default=None)


def hue(q):
    """Masks for pure green, spring green, orange and red marks; loose enough to keep the darker hilt."""
    q = q.astype(np.int16)
    R, G, B = q[..., 0], q[..., 1], q[..., 2]
    return ((G > 120) & (G-R > 62) & (G-B > 75) & (B < 105), (G > 130) & (G-R > 62) & (B > 85) & (G-B > 28),
            (R > 150) & (R-B > 85) & (G > 62) & (R-G > 50) & (G-B > 18), (R > 120) & (R-G > 85) & (R-B > 75) & (G < 62))


def blade(mask, lo=17, hi=33):
    """Weapon kind 0-2 of a blade silhouette, or None."""
    v, u = np.where(mask)
    if len(u) < 90 or not (lo <= np.ptp(u)+1 <= hi and lo <= np.ptp(v)+1 <= hi):
        return None
    g = mask[v.min():v.max()+1, u.min():u.max()+1].astype("uint8")*255
    g = np.array(Image.fromarray(g).resize((16, 20))) > 120
    fit = [(g & t).sum()/max(1, (g | t).sum()) for t in BLADES]
    return int(np.argmax(fit)) if max(fit) > .6 else None


def ranks(h, x, top):
    """How well weapons 0, 1, 2 hit this enemy: 2 best, 1 good, -1 poor, -2 worst, 0 unmarked."""
    got = []
    for slot in range(3):
        a = round(x+BAR+7.5+slot*37.5)
        q = h[max(0, top-7):top+29, a:a+36]
        if q.shape[0] < 30 or q.shape[1] < 30:
            break
        parts = hue(q)
        n = [int(m.sum()) for m in parts]
        j = int(np.argmax(n))
        if not 115 <= n[j] <= 620:
            break
        got.append(((2, 1, -1, -2)[j], parts[j]))
    out = [0, 0, 0]
    if len(got) == 1:        # a lone mark shows which weapon it means by its own shape
        kind = blade(got[0][1], 15, 36)
        if kind is not None:
            out[kind] = got[0][0]
    else:
        for k, (value, _) in enumerate(got):
            out[k] = value
    return tuple(out)


def legend(h):
    """(enemy weapon, weakness) printed on the minimap corner; None where unreadable."""
    return tuple(blade(hue(h[98:134, cx-16:cx+16])[j], 13, 30) for cx, j in ((336, 3), (386, 0)))


def _blobs(mask):
    """Connected blobs: (x0, y0, x1, y1, area, mean x, mean y)."""
    lab, par, before, last = [], [], [], -2

    def root(a):
        while par[a] != a:
            a = par[a]
        return a
    for y in np.flatnonzero(mask.any(1)).tolist():
        if y != last+1:
            before = []
        line = []
        for a, b in runs(mask[y]):
            n, i = b-a, None
            for u, v, j in before:
                if u < b and a < v:
                    j = root(j)
                    if i is None:
                        i = j
                    elif i != j:
                        p, q = lab[i], lab[j]
                        lab[i] = [min(p[0], q[0]), min(p[1], q[1]), max(p[2], q[2]), max(p[3], q[3]),
                                  p[4]+q[4], p[5]+q[5], p[6]+q[6]]
                        par[j] = i
            if i is None:
                i = len(par)
                par.append(i)
                lab.append([a, y, b, y+1, 0, 0, 0])
            p = lab[i]
            lab[i] = [min(p[0], a), p[1], max(p[2], b), y+1, p[4]+n, p[5]+(a+b-1)*n/2, p[6]+y*n]
            line.append((a, b, i))
        before, last = line, y
    return [(*l[:5], l[5]/l[4], l[6]/l[4]) for i, l in enumerate(lab) if par[i] == i]


def _peaks(mask, need, r=12):
    """Densest windows of a colour, so an outline that splits an icon does not matter: (x, y, w, h)."""
    out = []
    H, W = mask.shape
    mask = mask.copy()
    while mask.sum() >= need and len(out) < 8:
        c = np.zeros((H+2*r+1, W+2*r+1), np.int32)
        c[r+1:r+1+H, r+1:r+1+W] = mask
        c = np.pad(c.cumsum(0).cumsum(1), ((0, r), (0, r)), mode="edge")
        s = c[2*r+1:, 2*r+1:]-c[:-2*r-1, 2*r+1:]-c[2*r+1:, :-2*r-1]+c[:-2*r-1, :-2*r-1]
        y, x = divmod(int(s[:H, :W].argmax()), s[:H, :W].shape[1])
        if s[y, x] < need:
            break
        y0, x0 = max(0, y-r), max(0, x-r)
        part = mask[y0:y+r+1, x0:x+r+1]
        v, u = np.where(part)
        out.append((x0+(u.min()+u.max())/2, y0+(v.min()+v.max())/2, int(np.ptp(u))+1, int(np.ptp(v))+1))
        part[:] = False
    return out


def icons(m, wide=False):
    """Live targets on the minimap crop (vignette already removed): (kind, x, y) in display pixels.
    `wide`: the crop is the expanded map at minimap scale; positions are then twice the crop's own pixels.

    An icon that is cooling down sits on a black disc, darker than these colours, and is not reported."""
    p = m.astype(np.int16)
    R, G, B = p[..., 0], p[..., 1], p[..., 2]
    out = []

    def put(kind, x, y):
        sx, sy = (round(x*2), round(y*2)) if wide else (round((MAP[2]+x)*2), round((MAP[0]+y)*2))
        if wide:
            pass
        elif sx < 826 and sy < 284 or sx > 1318 and sy < 262:      # weapon legend, map button
            return
        elif kind in ("적", "적?") and abs(sx-1008) < 24 and 272 < sy < 306:      # the avatar's own red hat
            return
        if all(abs(sx-a) > 14 or abs(sy-b) > 14 for _, a, b in out):
            out.append((kind, sx, sy))
    for a, b, c, d, n, cx, cy in _blobs((R > 165) & (G < 62) & (B < 100) & (R-B > 90)):
        w, h = c-a, d-b
        if w >= 26 and h <= 26 and w > 1.45*h:
            put("빨간갓", cx, cy)
        elif 24 <= w <= 40 and 22 <= h <= 40:
            put("보스", (a+c)/2, (b+d)/2)
        elif 7 <= w <= 15 and 7 <= h <= 15 and n > .55*w*h and abs(w-h) <= 4:
            put("적", (a+c-1)/2, (b+d-1)/2)
        elif 15 < w <= 30 and 7 <= h <= 15 and n > .55*w*h:      # two touching dots
            put("적", a+6, (b+d)/2)
            put("적", c-6, (b+d)/2)
        elif 7 <= w <= 15 and 15 < h <= 30 and n > .55*w*h:
            put("적", (a+c)/2, b+6)
            put("적", (a+c)/2, d-6)
        elif 5 <= w <= 15 and 4 <= h <= 15 and n >= 18 and n > .5*w*h:
            put("적?", cx, cy)       # partly hidden behind the avatar or another icon
    # The Christmas present in 3-1: its green ribbon cuts the red box into four "enemies".
    ribbon = (abs(R-30) < 25) & (abs(G-168) < 22) & (abs(B-111) < 22)
    if ribbon.any():
        def boxed(x, y):
            x, y = (x//2, y//2) if wide else (x//2-MAP[2], y//2-MAP[0])
            return ribbon[max(0, y-10):y+11, max(0, x-10):x+11].sum() >= 25
        out = [q for q in out if q[0] not in ("적", "적?") or not boxed(*q[1:])]
    for a, b, c, d, n, cx, cy in _blobs((B > 195) & (G > 85) & (G < 175) & (R < 75)):
        w, h = c-a, d-b
        if w >= 26 and h <= 26 and w > 1.45*h:
            put("파란갓", cx, cy)
    top = p.max(2)
    # The event's black boss in 1-5: a dark demon face with red eyes. A cooling icon's green ring rules it out.
    # 12-29: the face blob was only 155 dark pixels, under the old 250, and 중간보스 claimed the same spot first.
    red, ring = (R > 110) & (R-G > 60) & (R-B > 45), (G > 160) & (G-R > 80)
    for a, b, c, d, n, *_ in _blobs(top < 66):
        if 26 <= c-a <= 40 and 22 <= d-b <= 34 and n >= 140 and red[b:d, a:c].sum() >= 40 and not ring[b:d, a:c].any():
            # A purple midboss can match the size and red count. The black boss face is dark in the middle.
            # 12-29 23:09: the player avatar on a black disc also matched; its red is the hat, only on top.
            mid = (b+d)//2
            if top[int((b+d)/2), int((a+c)/2)] < 66 and red[mid:d, a:c].sum() >= 8:
                put("흑귀", (a+c)/2, (b+d)/2)
    for kind, mask, need in (
            ("무기", (abs(R-66) < 26) & (abs(G-198) < 17) & (abs(B-122) < 22), 110),
            ("무기", (R > 228) & (abs(G-203) < 17) & (abs(B-75) < 30), 110),
            ("무기", (R < 85) & (abs(G-157) < 20) & (B > 222), 110),
            ("무기", (abs(R-150) < 13) & (abs(G-151) < 13) & (abs(B-151) < 14), 130),
            ("중간보스", (B > 205) & (R > 140) & (R < 205) & (G < 95), 100)):
        for x, y, w, h in _peaks(mask, need):
            j, i = int(y), int(x)
            dark = (top[max(0, j-9):j+10, max(0, i-9):i+10] < 62).sum()
            if not (15 <= w <= 25 and 15 <= h <= 26) or kind == "무기" and dark < 30:
                continue
            face = np.s_[max(0, j-4):j+9, max(0, i-9):i+10]
            eyes = ((R > 205) & (G > 130) & (G < 215) & (B < 125))[face].sum()
            put("무기" if kind == "중간보스" and eyes < 4 else kind, x, y)
    for x, y, w, h in _peaks((abs(R-253) < 16) & (abs(G-192) < 17) & (abs(B-76) < 30), 45, 8):
        if 5 <= w <= 15 and 13 <= h <= 26:
            put("느낌표", x, y+8)
    return out
