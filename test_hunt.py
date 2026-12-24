"""The hunter in a pretend game, and its pure bookkeeping."""
import unittest
from unittest.mock import patch

import hunt
import simulate
import world

ATLAS = world.Atlas()


def even(name, n=4):
    """n plain enemies spread over a room."""
    row, l, r = ATLAS.rooms[name]
    l = max(l, ATLAS.walls.get(name, -1e5)+20, r-900)
    return [("적", l+(r-l)*(i+.5)/n, row*world.PITCH+(30, 110, 60, 120)[i % 4]) for i in range(n)]


class Moving(unittest.TestCase):
    def test_does_not_turn_back_at_a_door(self):
        # Living enemies of the room behind stay in view for a moment after the door.
        g = simulate.Game([("적", 798, 300), ("적", 787, 287), ("적", 400, 250)], at=(860, 256))
        g.bot.goal = "1-4"
        g.run(3)
        self.assertEqual(g.visits, ["1-3", "1-4"])

    def test_top_edge_belongs_to_the_room_below(self):
        self.assertEqual(ATLAS.room(744, 183), "1-3")
        self.assertEqual(ATLAS.room(744, 170), "1-1")

    def test_leaves_the_top_edge(self):
        g = simulate.Game([("적", 1000, 300)], at=(760, 183))
        g.bot.goal = "1-3"
        self.assertEqual(g.run(4).kills, 1)

    def test_rooms_follow_their_numbers(self):
        rooms = ATLAS.order[:8]
        goals = []

        def watch(g):
            if g.bot.goal and (not goals or goals[-1] != g.bot.goal):
                goals.append(g.bot.goal)
        g = simulate.Game([e for n in rooms for e in even(n)], at=(500, 60))
        g.run(85, watch=watch)
        self.assertEqual(goals[:8], rooms)
        self.assertGreater(g.kills, 30)

    def test_hats_do_not_break_the_order(self):
        g = simulate.Game(even("1-1")+even("1-2")+[("빨간갓", 500, 260)], at=(500, 60))
        g.run(1)
        self.assertEqual(g.bot.goal, "1-1")


class Packs(unittest.TestCase):
    """One red dot is a whole pack, drawn nearer to the middle of the room than its enemies stand."""

    def test_bamboos_at_the_lower_wall(self):
        g = simulate.Game([("적", 1000, 186+119, [(-8, 22, 66), (9, 20, 66)])], at=(900, 256))
        self.assertEqual(g.run(5).kills, 1)

    def test_bamboos_at_the_upper_wall(self):
        g = simulate.Game([("적", 1000, 186+16, [(-8, -19, 74), (9, -11, 62)])], at=(900, 256))
        self.assertEqual(g.run(5).kills, 1)

    def test_bamboos_are_not_forgotten_on_the_way(self):
        # Their bars are out of view from the middle of the room; that does not make the marker stale.
        g = simulate.Game([("적", 900+60*i, 186+(16, 119)[i % 2], [(-8, (-16, 22)[i % 2], 70), (9, (-14, 21)[i % 2], 70)])
                           for i in range(5)], at=(850, 256), life=.6)
        g.run(14)
        self.assertEqual(g.kills, 5, g.bot.coach.stats)

    def test_finishes_a_pack_before_the_next(self):
        g = simulate.Game([("적", 1000, 186+60, [(-12, -28, 0), (10, 0, 0), (6, 30, 0)]), ("적", 1090, 186+60)], at=(900, 256))
        left = []

        def watch(g):
            if g.enemies[1]["foes"][0]["hp"] < g.life and not left:
                left.append(sum(f["hp"] > 0 for f in g.enemies[0]["foes"]))
        self.assertEqual(g.run(9, watch=watch).kills, 2)
        self.assertEqual(left, [0])

    def test_small_enemy_that_looks_like_a_bamboo(self):
        # It walked up from its marker at the lower wall, so its bar hangs just where a bamboo's would.
        g = simulate.Game([("적", 1000, 186+119, [(0, -29, 0)])], at=(900, 206))
        self.assertEqual(g.run(6).kills, 1)

    def test_enemy_of_the_room_above_is_left_alone(self):
        g = simulate.Game([("적", 900, 119, [(0, 21, 0)]), ("적", 1000, 300)], at=(900, 191))
        g.bot.goal = "1-3"
        g.run(.5)
        self.assertEqual([round(f["x"]) for f in g.bot.foes if f["y"] < 186], [])

    def test_bamboo_of_the_room_below_is_left_alone(self):
        # Its feet are behind the wall, but its bar hangs over the floor of our room.
        g = simulate.Game([("적", 1000, 372+16, [(0, -10, 70)]), ("적", 1150, 300)], at=(900, 300))
        g.bot.goal = "1-3"
        self.assertEqual(g.run(3).kills, 1)


class Gates(unittest.TestCase):
    def setUp(self):
        self.bot = simulate.Game(even("1-3"), at=(860, 256)).run(1).bot
        self.door = (1, "우", 736)
        dr, dx = self.bot.spot
        self.others = [(row-dr, side, x-dx) for row, side, x in ATLAS.doors if (row, side, x) != self.door]
        self.all = self.others+[(1-dr, "우", 736-dx)]

    def looks(self, drawn, n=8):
        for _ in range(n):
            self.bot.gates(364-70, drawn)

    def test_dashed_way_is_not_taken(self):
        self.looks(self.others)
        self.assertIn(self.door, self.bot.shut(0))
        self.assertNotEqual(self.bot.atlas.routes(860, 256, self.bot.shut(0))["1-4"][1][0][0], self.door)

    def test_solid_way_stays_open_and_reopens(self):
        self.looks(self.all)
        self.assertNotIn(self.door, self.bot.shut(0))
        self.looks(self.others)
        self.looks(self.all, 1)
        self.assertNotIn(self.door, self.bot.shut(0))


class Place(unittest.TestCase):
    def test_equally_wide_rooms_are_told_apart(self):
        # 4-1 and 4-3 are both 525 wide; from the west end of 4-3 only its own two edges are in view.
        seen = 294, [(0, 826, 1351, False, False, 4)], [], None
        self.assertEqual(ATLAS.locate(seen, (2, -1083)), (2, -1090))

    def test_only_a_real_leap_is_doubted(self):
        # Through a door to the next row the current room changes, but we have hardly moved.
        bot = simulate.Game([], at=(760, 172)).run(.1).bot
        with (patch.multiple(hunt.sight, icons=lambda m: [], own=lambda h: None, bars=lambda h: []),
              patch.object(hunt.world, "view", lambda h: (h[0], h[1], [], None)),
              patch.object(bot.atlas, "locate", lambda seen, before: seen[1])):
            self.assertTrue(bot.sense((192, (0, -248)), 1))
            self.assertTrue(bot.sense((370, (1, -248)), 1.03))
            self.assertFalse(bot.sense((370, (1, 100)), 1.06))


class Health(unittest.TestCase):
    def test_one_bad_reading_is_not_a_reason_to_flee(self):
        g = simulate.Game(even("1-3"), at=(900, 256))
        g.run(1)
        spot, top, marks, bars = g.picture()
        g.bot.note(spot, top, marks, (293, 657, .05), bars, g.t+.03)
        self.assertGreater(g.bot.health, .9)

    def test_lasting_low_health_is(self):
        g = simulate.Game(even("1-3"), at=(900, 256))
        g.run(1)
        spot, top, marks, bars = g.picture()
        for k in range(20):
            g.bot.note(spot, top, marks, (293, 657, .05), bars, g.t+.03*k)
        self.assertLess(g.bot.health, .1)


class EmptyMark(unittest.TestCase):
    def test_a_dying_bar_does_not_stand_half_a_second(self):
        g = simulate.Game(even("2-1", 1), at=(1200, 40))
        g.run(.2)
        bot, t = g.bot, g.bot.targets.items[0]
        bot.room = "2-1"
        bot.last["2"] = [.1, .1, .1]
        bot.foes = [dict(target=t, fill=.1, at=g.t-.2)]
        mark = hunt.stop(t["x"], t["y"], t)
        bot.here = (mark[0], mark[1])
        bot.chase, bot.near_at = (mark.key, g.t-1), g.t-.2
        self.assertFalse(bot.reached(mark, g.t))

    def test_a_full_bar_that_blinked_still_waits(self):
        g = simulate.Game(even("2-1", 1), at=(1200, 40))
        g.run(.2)
        bot, t = g.bot, g.bot.targets.items[0]
        bot.room = "2-1"
        bot.foes = [dict(target=t, fill=1.0, at=g.t-.2)]
        mark = hunt.stop(t["x"], t["y"], t)
        bot.here = (mark[0], mark[1])
        bot.chase, bot.near_at = (mark.key, g.t-1), g.t-.2
        self.assertTrue(bot.reached(mark, g.t))


class Weapon(unittest.TestCase):
    def setUp(self):
        self.g = simulate.Game(even("4-1"), at=(500, 440))

    def test_zone_weapon(self):
        self.g.kind = 1
        self.g.run(4)
        self.assertEqual(self.g.kind, hunt.WEAK[4])

    def test_boss_room_1_5_weapon(self):
        self.assertEqual(hunt.weak("1-5"), 0)
        self.assertIsNone(hunt.weak("1-3"))
        self.assertEqual(hunt.weak("5-2"), hunt.WEAK[5])
        g = simulate.Game(even("1-5", 2), at=(1300, 256))
        g.bot.goal = "1-5"
        g.kind = 2
        g.run(4)
        self.assertEqual(g.kind, 0)

    def test_failed_swap_is_repeated_soon(self):
        swaps = []

        def fail(kind):
            swaps.append(self.g.t)
            return False
        self.g.kind = 1
        with patch.object(self.g, "swap", fail):
            self.g.run(5)
        self.assertGreater(len(swaps), 2)

    def test_special_enemy_gets_its_own_weapon_then_back(self):
        g = simulate.Game([("파란갓", 560, 420), *even("4-1")], at=(500, 440), life=1.2)
        used = []
        with patch.object(hunt.sight, "ranks", lambda h, x, y: (-2, 2, -2)):
            g.run(12, watch=lambda g: used.append(g.kind) if not used or used[-1] != g.kind else None)
        self.assertIn(1, used)
        self.assertEqual(used[-1], hunt.WEAK[4])


if __name__ == "__main__":
    unittest.main()
