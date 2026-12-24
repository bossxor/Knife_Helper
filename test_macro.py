"""macro.py without a phone: shop, event windows, safety. Replays local captures when they are present."""
import glob
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

import macro as m
import sight

DEMO = sorted(glob.glob(str(m.ROOT/"shots"/"demo"/"20261221-230723"/"*.jpg")))
PAID = range(2340, 2470)        # display rows of the ₩4,400 / ₩39,000 buttons in the 토벌 time-out window


def frame(test, name):
    path = m.ROOT/"shots"/(name+".png")
    if not path.exists():
        test.skipTest(str(path))
    with Image.open(path) as img:
        return np.array(img.convert("RGB"))


def demo(test, k):
    """Frame k of the recorded play, as a full-size capture."""
    if len(DEMO) <= k:
        test.skipTest("녹화 없음")
    with Image.open(DEMO[k]) as img:
        return np.array(img.convert("RGB").resize((1440, 3120), Image.BILINEAR))


class Safety(unittest.TestCase):
    def test_focus_survives_empty_grep(self):
        with patch.object(m, "sh", side_effect=m.subprocess.CalledProcessError(1, "adb")):
            self.assertFalse(m.focused())

    def test_no_input_outside_the_game(self):
        with patch.object(m, "focused", return_value=False), patch.object(m, "sh") as command:
            with self.assertRaises(RuntimeError):
                m.tap_px(700, 220)
            command.assert_not_called()

    def test_free_needs_green_button_text_and_badge(self):
        i = np.full((3120, 1440, 3), (240, 230, 215), np.uint8)
        i[2716:2821, 70:448] = (255, 190, 70)          # paid: orange
        self.assertEqual(m.free_buttons(i), [])
        i[2716:2821, 70:448] = (56, 175, 123)
        y = (2716+2821)//2-1
        bits = np.unpackbits(np.frombuffer(bytes.fromhex(m.masks.FREE), np.uint8)).reshape(16, 32)
        glyph = np.array(Image.fromarray(bits.astype("uint8")*255).resize((96, 52))) > 120
        i[y-26:y+26, 211:307][glyph] = (20, 20, 20)
        self.assertEqual(m.free_buttons(i), [])        # no red badge yet
        i[y-70:y-10, 422:470] = (242, 46, 73)
        self.assertEqual(m.free_buttons(i), [(259, y)])

    def test_league_window_is_closed(self):
        i = np.zeros((3120, 1440, 3), np.uint8)
        with (patch.object(m, "score", return_value=1), patch.object(m, "grab", return_value=i),
              patch.object(m, "event_open", return_value=False), patch.object(m, "field", return_value=True),
              patch.object(m, "tap_px") as tap, patch.object(m.time, "sleep")):
            self.assertFalse(m.check_event(i))
            self.assertEqual([c.args for c in tap.call_args_list], [(111, 1820), (1326, 426)])

    def test_launcher_does_not_skip_the_shop(self):
        self.assertNotIn("--skip-shop", (m.ROOT/"run_forever.py").read_text(encoding="utf8"))


class Shop(unittest.TestCase):
    def test_free_spots(self):
        for name, count in (("stat2", 3), ("stat_more", 2), ("stat_more2", 4),
                            ("claimed", 0), ("stat_now", 0), ("shop", 0), ("shop2", 0), ("shop3", 0)):
            self.assertEqual(len(m.free_spots(frame(self, name))), count, name)

    def test_changed_label_aborts(self):
        frames = [frame(self, n) for n in ("walk", "stat2", "stat2", "claimed")]
        with patch.object(m, "grab", side_effect=frames), patch.object(m, "tap_px") as tap, \
                patch.object(m, "swipe_px"), patch.object(m.time, "sleep"):
            self.assertFalse(m.claim_free())
            tap.assert_called_once_with(1345, 1790)

    def test_takes_every_free_reward_then_the_honmuk_tab(self):
        # Each claimed button turns orange before the next capture.
        frames, expected = [frame(self, "walk"), frame(self, "store1")], [(1345, 1790)]
        for name in ("stat2", "stat_more2"):
            page = frame(self, name)
            for x, y in m.free_spots(page):
                frames.extend([page, page])
                expected.append((x, y))
                page = page.copy()
                page[y-65:y+65, 55:460] = (255, 190, 87)
            frames.append(page)
        frames.append(page)
        with patch.object(m, "grab", side_effect=frames), patch.object(m, "tap_px") as tap, \
                patch.object(m, "swipe_px"), patch.object(m.time, "sleep"), patch.object(m, "claim_tab") as tab:
            self.assertTrue(m.claim_free())
        tab.assert_called_once_with("혼묵", 878)
        self.assertEqual([c.args for c in tap.call_args_list], expected+[(1360, 220)])
        self.assertEqual(len(expected), 8)

    def test_alert_badge_on_the_roof(self):
        self.assertTrue(sight.shop_alert(m.half(frame(self, "boot"))))
        for name in ("walk", "start1", "study4", "stat2"):
            self.assertFalse(sight.shop_alert(m.half(frame(self, name))), name)

    def test_no_alert_in_the_recording(self):
        if not DEMO:
            self.skipTest("녹화 없음")
        for path in DEMO[::7]:
            with Image.open(path) as img:
                self.assertFalse(sight.shop_alert(np.array(img.convert("RGB"))), path)


class EventEnd(unittest.TestCase):
    """Recording frames 540-553: 시간 종료 (with paid buttons), then 토벌 종료."""

    def close(self, i, again=None):
        with patch.object(m, "grab", return_value=i if again is None else again), \
                patch.object(m, "tap_px") as tap, patch.object(m.time, "sleep"):
            name = m.windows(i)
        taps = [c.args for c in tap.call_args_list]
        self.assertFalse([t for t in taps if t[1] in PAID], "유료 버튼 줄을 누름")
        return name, taps

    def test_chest_first(self):
        self.assertEqual(self.close(demo(self, 541)), ("토벌 보상 상자", [(1276, 1540)]))

    def test_then_the_red_end_button(self):
        self.assertEqual(self.close(demo(self, 546)), ("토벌 시간 종료", [(720, 2620)]))

    def test_then_continue(self):
        self.assertEqual(self.close(demo(self, 551)), ("토벌 종료", [(720, 2564)]))

    def test_nothing_without_a_second_look(self):
        self.assertEqual(self.close(demo(self, 546), again=demo(self, 300)), (None, []))

    def test_field_is_not_a_window(self):
        for k in (100, 300, 600):
            small = m.half(demo(self, k))
            self.assertFalse(sight.event_timeout(small) or sight.event_over(small) or sight.event_chest(small), k)


class CursorGuard(unittest.TestCase):
    """The Cursor hook asks before anything that reaches the phone or can lose work."""
    def asks(self, command):
        run = subprocess.run([sys.executable, ".cursor/hooks/guard.py", "shell"], cwd=m.ROOT, check=True,
                             input=json.dumps({"command": command}).encode(), capture_output=True)
        return json.loads(run.stdout)["permission"] == "ask"

    def test_asks_before_the_phone_history_or_installs(self):
        for c in ("adb devices", r'& "C:\sdk\platform-tools\adb.exe" shell input tap 1 1',
                  'cmd /c "adb exec-out screencap -p > a.png"', "python -u macro.py --minutes 10 --trace",
                  "python run_forever.py", r".\train.cmd", "git commit -m x", "git checkout -- .",
                  '''python -c "import macro; macro.sh('exec-out', 'screencap', '-p')"''',
                  "rm shots/skill.json", "pip install opencv-python"):
            self.assertTrue(self.asks(c), c)

    def test_lets_everyday_commands_run(self):
        for c in ("python macro.py --check", "python macro.py --stats", "python -m unittest test_hunt",
                  "git status", "git diff hunt.py", "grep -n adb macro.py", "Get-Content TODO.md"):
            self.assertFalse(self.asks(c), c)


class WeaponSight(unittest.TestCase):
    def test_worn_reads_the_bottom_badges(self):
        self.assertEqual(sight.worn(m.half(frame(self, "field_now"))), 0)
        self.assertEqual(sight.worn(m.half(frame(self, "after_run1"))), 0)

    def test_arrow_badges_of_every_colour_read_as_arrows(self):
        # The game puts the three best arrows on, so a gold one can sit in a slot: each colour has to read.
        bag, field = Image.fromarray(frame(self, "bag_now")), Image.fromarray(frame(self, "field_now"))
        for x, y in ((107, 1589), (367, 1589), (891, 1589), (107, 1850), (630, 1850)):     # arrows in the open bag
            for r in (28, 28.5, 29, 29.5):          # a worn badge is this much smaller; video is never pixel exact
                badge = bag.resize((47, 47), Image.LANCZOS, box=(x-r, y-r, x+r, y+r))
                shot = field.copy()
                for i in range(3):
                    shot.paste(badge, (42+194*i, 2903))
                packed = io.BytesIO()
                shot.save(packed, "JPEG", quality=50)
                for seen in (shot, Image.open(packed).convert("RGB")):
                    self.assertEqual(sight.worn(m.half(np.array(seen))), 1, (x, y, r))

    def test_ranks_beside_the_health_bar(self):
        h = m.half(frame(self, "field_now"))
        self.assertEqual(sight.legend(h), (2, 2))
        bars = sight.bars(h)
        self.assertTrue(bars)
        self.assertEqual(sight.ranks(h, bars[0][0], bars[0][1]), (-1, -2, 2))

    def test_field_without_a_bar_has_no_ranks(self):
        h = m.half(frame(self, "walk"))
        self.assertEqual(sight.ranks(h, 200, 400), (0, 0, 0))


if __name__ == "__main__":
    unittest.main()
