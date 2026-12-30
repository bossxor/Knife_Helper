"""macro.py without a phone: shop, event windows, safety. Replays local captures when they are present."""
import glob
import importlib.util
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

import macro as m
import sight
import world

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

    def test_event_icon_is_found_at_its_lower_place(self):
        # 12-30: the icon hung 100 px lower than on 12-21, so the event window was never opened.
        i = frame(self, "event_low")
        with (patch.object(m, "grab", return_value=i), patch.object(m, "event_open", return_value=True),
              patch.object(m, "can_start", return_value=False), patch.object(m, "tap_px") as tap,
              patch.object(m.time, "sleep")):
            m.check_event(i)
            self.assertEqual([c.args for c in tap.call_args_list], [(111, 1923), (1321, 690)])

    def test_the_map_button_does_not_hide_where_we_are(self):
        # 12-31: at the left end of 4-3 the "+" button covered what is seen of 1-4, which then read as chapter 7.
        # Once lost there, the position was never found again.
        path = m.ROOT/"shots"/"lost_4_3.png"
        if not path.exists():
            self.skipTest(str(path))
        with Image.open(path) as img:
            seen = world.view(np.array(img.convert("RGB")))
        dr, dx = world.Atlas().locate(seen)
        self.assertEqual(dr, 2)
        self.assertAlmostEqual(dx, -1102, delta=4)

    def test_chapter_eight_is_read_from_the_expanded_map(self):
        atlas = world.Atlas()
        marks, _ = world.expanded(frame(self, "map_mid"), atlas)
        rooms = [atlas.room(x, y) for _, x, y in marks]
        self.assertGreaterEqual(rooms.count("8-3"), 7)
        self.assertGreaterEqual(rooms.count("8-1"), 9)
        self.assertNotIn(None, rooms)

    def test_a_map_still_opening_is_not_believed(self):
        # 12-31 00:14: read while it was still fading in, the map showed 2 enemies of about 50. The bot took the others
        # for dead and left chapters 5 to 8 full.
        full, part = [("적", x, 60) for x in (400, 500, 600)], [("적", 400, 60)]
        box = -300, -700, 3600, 900
        reads = [None, (part, box), (full, box), (full, box)]
        told = []
        bot = SimpleNamespace(atlas=world.Atlas(), census=lambda marks, box, now: told.append(len(marks)))
        phone = SimpleNamespace(tap=lambda *a: None, wait=lambda *a: None)
        with (patch.object(m, "grab"), patch.object(m.world, "opened", return_value=True), patch.object(m.time, "sleep"),
              patch.object(m.world, "expanded", side_effect=reads), patch.object(m, "swipe_px") as swipe):
            m.read_map(bot, phone)
        self.assertEqual(told, [3])
        swipe.assert_not_called()

    def test_far_chapters_are_dragged_into_view(self):
        boxes = [(-133, -775, 1548, 818)]*2+[(1050, -620, 2731, 973), (2246, -465, 3927, 1128)]
        told = []
        bot = SimpleNamespace(atlas=world.Atlas(), census=lambda marks, box, now: told.append(box))
        phone = SimpleNamespace(tap=lambda *a: None, wait=lambda *a: None)
        with (patch.object(m, "grab"), patch.object(m.world, "opened", return_value=True), patch.object(m.time, "sleep"),
              patch.object(m.world, "expanded", side_effect=[([], b) for b in boxes]), patch.object(m, "swipe_px") as swipe):
            m.read_map(bot, phone)
        self.assertEqual(told, boxes[1:])
        self.assertEqual(swipe.call_count, 2)

    def test_the_expanded_map_shows_who_is_left(self):
        i = frame(self, "map_open_1231")
        atlas = world.Atlas()
        marks, box = world.expanded(i, atlas)
        near = [round(v) for v in box]
        self.assertTrue(all(abs(a-b) < 12 for a, b in zip(near, (-51, -946, 1630, 647))), near)
        rooms = [atlas.room(x, y) for _, x, y in marks]
        self.assertEqual({n: rooms.count(n) for n in ("1-1", "1-2", "1-3", "1-4", "6-4")},
                         {"1-1": 6, "1-2": 3, "1-3": 4, "1-4": 3, "6-4": 13})
        # The Christmas present in 3-1 read as four enemies, its red cut in four by the ribbon: the bot went back to it
        # for ever. Two real enemies are left there.
        self.assertEqual(sorted(round(x, -1) for k, x, y in marks if atlas.room(x, y) == "3-1"), [1020, 1310])

    def test_our_own_red_hat_is_no_enemy(self):
        # 12-30: the avatar's Santa hat read as a red dot in 14 of 53 pictures; the bot kept going back to "it" in 3-1.
        def dot(x, y):
            m = np.full((sight.MAP[1]-sight.MAP[0], sight.MAP[3]-sight.MAP[2], 3), 56, np.int16)
            cy, cx = y//2-sight.MAP[0], x//2-sight.MAP[2]
            m[cy-5:cy+6, cx-5:cx+6] = (230, 30, 50)
            return [k for k, *_ in sight.icons(m)]
        for dx in (-14, 0, 14):
            self.assertEqual(dot(1008+dx, 364-78), [])
        self.assertEqual(dot(1008+60, 364-78), ["적"])
        self.assertEqual(dot(1008, 364+60), ["적"])

    def test_a_cleared_room_reads_on_the_video_stream_too(self):
        # 12-26 00:20: the only clue besides a door was a cleared room; the stream's colour fell just outside,
        # so the bot never found its position again. A locked grey area must stay unread.
        import world
        self.assertEqual(world.chapter(np.array([53.0, 26.0, 12.0])), 2)
        self.assertIsNone(world.chapter(np.array([41.0, 39.0, 39.0])))

    def test_launcher_does_not_skip_the_shop(self):
        self.assertNotIn("--skip-shop", (m.ROOT/"run_forever.py").read_text(encoding="utf8"))


class BlackBoss(unittest.TestCase):
    def test_its_icon_is_read(self):
        import world
        seen = world.view(frame(self, "boss_1227"))
        self.assertEqual([k for k, _, _ in sight.icons(seen[3])].count("흑귀"), 1)

    def test_todays_boss_icon_is_not_taken_for_a_midboss(self):
        # 12-29 22:35: the 1-5 boss icon was read as 중간보스, so the bot did not stick to it and stood still.
        import world
        seen = world.view(frame(self, "boss_1227"))
        kinds = [k for k, _, _ in sight.icons(seen[3])]
        self.assertEqual(kinds.count("흑귀"), 1)
        self.assertEqual(kinds.count("중간보스"), 0)
        # A purple midboss must not be read as the black boss.
        for name in ("field", "now6"):
            seen = world.view(m.half(frame(self, name)))
            kinds = [k for k, _, _ in sight.icons(seen[3])]
            self.assertEqual(kinds.count("흑귀"), 0, name)
            self.assertEqual(kinds.count("중간보스"), 1, name)

    def test_the_player_avatar_is_not_the_black_boss(self):
        # 12-29 23:09: boss_1229 is 7-1 and boss_1229b is 2-3. The dark blob is the player on a black disc,
        # red only on the hat. Reading it as 흑귀 moved the boss off 1-5, so the real one was left alone.
        import world
        for name, room_icon in (("boss_1229", "보스"), ("boss_1229b", "빨간갓")):
            seen = world.view(m.half(frame(self, name)))
            kinds = [k for k, _, _ in sight.icons(seen[3])]
            self.assertEqual(kinds.count("흑귀"), 0, name)
            self.assertIn(room_icon, kinds, name)


class Shop(unittest.TestCase):
    def test_free_spots(self):
        for name, count in (("stat2", 3), ("stat_more", 2), ("stat_more2", 4),
                            ("claimed", 0), ("stat_now", 0), ("shop", 0), ("shop2", 0), ("shop3", 0)):
            self.assertEqual(len(m.free_spots(frame(self, name))), count, name)

    def test_the_ability_tab_in_its_redder_colour(self):
        # 12-27: the selected tab was drawn (118,72,62) instead of (101,74,64), and every claim that day gave up.
        page = frame(self, "shop_red")
        self.assertTrue(m.stats(page))
        self.assertEqual(m.free_spots(page), [])        # nothing but ₩ buttons on it
        for name in ("shop2", "shop3", "box_paid", "hon_free"):
            self.assertFalse(m.stats(frame(self, name)), name)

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

    def test_a_reward_window_over_the_shop_is_closed_first(self):
        # 12-27: an event's "보상 획득" popped over the shop, and the claim gave up for 10 minutes.
        frames = [frame(self, n) for n in ("walk", "reward", "stat_now", "stat_now", "stat_now")]
        with patch.object(m, "grab", side_effect=frames), patch.object(m, "tap_px") as tap, \
                patch.object(m, "swipe_px"), patch.object(m.time, "sleep"), patch.object(m, "claim_tab"):
            self.assertTrue(m.claim_free())
        # The popup closes on any touch: the shop's title, so that nothing is bought if it went by itself.
        self.assertEqual([c.args for c in tap.call_args_list], [(1345, 1790), (720, 220), (1360, 220)])

    def test_a_reward_window_in_the_field_is_closed_from_the_live_picture(self):
        # 12-27: beside the black boss it popped up every 6 s, and each took 2.2 s to notice, capture and close.
        taps = []
        phone = type("P", (), {"tap": lambda self, x, y: taps.append((x, y))})()
        self.assertTrue(m.close_reward(m.half(frame(self, "reward")), phone))
        self.assertEqual(taps, [(720, 2810)])
        for name in ("walk", "store1", "start1", "stat2"):
            self.assertFalse(m.close_reward(m.half(frame(self, name)), phone), name)
        self.assertEqual(len(taps), 1)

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

    def test_dark_cleared_room_still_locates(self):
        # Live map after a room is cleared: fill is about half the chapter colour, so locate failed.
        import world
        h = m.half(frame(self, "dark_map"))
        seen = world.view(h)
        self.assertTrue(seen and seen[1], seen[1] if seen else None)
        self.assertIsNotNone(world.Atlas().locate(seen))

    def test_a_field_screen_is_not_an_unknown_stop(self):
        # 23:40 phone: hunt ticks failed, then the bot quit with 미확인 화면 even though the field was up.
        self.assertTrue(m.still_field(m.half(frame(self, "field_now"))))
        self.assertTrue(m.still_field(m.half(frame(self, "now"))))
        self.assertFalse(m.still_field(np.zeros((1560, 720, 3), np.uint8)))


class CursorGuard(unittest.TestCase):
    """The Cursor hook asks before anything that reaches the phone or can lose work."""
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("guard", m.ROOT/".cursor/hooks/guard.py")
        cls.guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.guard)

    def hook(self, event, data):
        """Run it the way Cursor does and return its decision."""
        run = subprocess.run([sys.executable, ".cursor/hooks/guard.py", event], cwd=m.ROOT, check=True,
                             input=json.dumps(data).encode(), capture_output=True)
        return json.loads(run.stdout)["permission"]

    def test_phone_needs_approval_until_the_user_switches_it_on(self):
        for c in ("adb devices", r'& "C:\sdk\platform-tools\adb.exe" shell input tap 1 1',
                  'cmd /c "adb exec-out screencap -p > a.png"', "python -u macro.py --minutes 10 --trace",
                  "python run_forever.py", r".\train.cmd",
                  '''python -c "import macro; macro.sh('exec-out', 'screencap', '-p')"'''):
            self.assertTrue(self.guard.why(c), c)
            self.assertIsNone(self.guard.why(c, phone_ok=True), c)

    def test_history_installs_and_the_switch_itself_always_ask(self):
        for c in ("git commit -m x", "git checkout -- .", "rm shots/skill.json", "pip install opencv-python",
                  r"New-Item shots\phone_ok"):
            self.assertTrue(self.guard.why(c, phone_ok=True), c)

    def test_lets_everyday_commands_run(self):
        for c in ("python macro.py --check", "python macro.py --stats", "python -m unittest test_hunt",
                  "git status", "git diff hunt.py", "grep -n adb macro.py", "Get-Content TODO.md",
                  r"New-Item shots\reload.flag", r".\stop.cmd"):
            self.assertIsNone(self.guard.why(c), c)

    def test_answers_cursor_and_keeps_the_switch_from_the_agent(self):
        self.assertEqual(self.hook("shell", {"command": "git commit -m x"}), "ask")
        switch = str(m.ROOT/"shots"/"phone_ok")
        self.assertEqual(self.hook("write", {"tool_name": "Write", "tool_input": {"path": switch}}), "deny")
        note = {"path": str(m.ROOT/"AGENTS.md"), "contents": "shots/phone_ok 는 사용자가 만든다"}
        self.assertEqual(self.hook("write", {"tool_name": "Write", "tool_input": note}), "allow")


class WeaponSight(unittest.TestCase):
    def test_worn_reads_the_bottom_badges(self):
        self.assertEqual(sight.worn(m.half(frame(self, "field_now"))), 0)
        self.assertEqual(sight.worn(m.half(frame(self, "after_run1"))), 0)

    def test_worn_tells_a_mixed_loadout_from_an_unreadable_one(self):
        # 11:58 phone: arrow, crescent, arrow. A card's colour is its grade, so no slot speaks for the others:
        # -1 makes the hunter put the room's weapon on, which fills all three.
        self.assertEqual(sight.worn(m.half(frame(self, "mixed_worn"))), -1)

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
