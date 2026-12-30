"""The hunter in a pretend game, and its pure bookkeeping."""
import json
import math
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

    def test_weapon_icon_does_not_outrank_the_goal_room(self):
        # 10:04 phone run: goal 3-1, room 3-3, swapped for a 무기 icon, then entered 3-1.
        pitch = world.PITCH
        g = simulate.Game([("적", 1100, 2*pitch+60), ("무기", 1400, 3*pitch+8)],
                          at=(1880, pitch+70))
        held = []

        def watch(game):
            if game.bot.goal == "3-1" and game.bot.room == "3-3":
                held.append(game.kind)

        with patch.object(hunt.sight, "ranks", lambda h, x, y: (-2, -2, 2)):
            g.run(8, watch=watch)
        self.assertIn("3-1", g.visits)
        self.assertTrue(held)
        self.assertEqual(len(set(held)), 1)

    def test_later_room_goes_back_to_an_earlier_live_room(self):
        # Start in 3-3 with a weapon here and a live enemy still in 3-1: finish 3-1 before chapter 4.
        pitch = world.PITCH
        g = simulate.Game([("적", 1100, 2*pitch+60), ("무기", 1400, 3*pitch+8)],
                          at=(1400, 3*pitch+70))
        with patch.object(hunt.sight, "ranks", lambda h, x, y: (-2, -2, 2)):
            g.run(16)
        self.assertIn("3-1", g.visits)
        self.assertLess(g.visits.index("3-1"), next(i for i, room in enumerate(g.visits) if room.startswith("4")))
        self.assertIsNotNone(g.enemies[0]["dead"])

    def test_goes_to_stage_7_when_earlier_rooms_are_clear(self):
        # User: stage 7 must be visited. next_goal used to skip every 7-x room.
        row, l, r = ATLAS.rooms["6-4"]
        g = simulate.Game([], at=((l+r)/2, row*world.PITCH+70))
        g.run(0.3)
        x = 2500
        y = ATLAS.rooms["7-1"][0]*world.PITCH+70
        g.bot.targets.items.append(dict(x=x, y=y, hx=x, hy=y, kind="적", seen=g.t, n=9,
                                        dead=None, wait=None, rest=0, lost=0))
        for name in ATLAS.order:
            if name.startswith("7"):
                continue
            for px in g.bot.pieces(name):
                g.bot.glance[f"{name}/{px:.0f}"] = round(g.t)
        self.assertEqual(g.bot.room, "6-4")
        g.bot.entered.update(n for n in ATLAS.order if n.startswith("6"))
        self.assertEqual(g.bot.next_goal(g.t), "7-1")

    def test_visits_1_5_before_returning_to_an_earlier_live_room(self):
        # 11:55 phone: after 1-4 the goal went to 1-1 and the grey boss room 1-5 was never entered.
        pitch = world.PITCH
        row, l, r = ATLAS.rooms["1-4"]
        g = simulate.Game([("적", 500, 60), ("보스", 1380, ATLAS.rooms["1-5"][0]*pitch+70)],
                          at=((l+r)/2, row*pitch+70), life=1.0)
        with patch.object(hunt.sight, "ranks", lambda h, x, y: (-1, -1, 2)):
            g.run(0.5)
            now = g.t
            g.bot.targets.items.append(dict(x=500, y=60, hx=500, hy=60, kind="적", seen=now, n=9,
                                            dead=None, wait=None, rest=0, lost=0))
            for px in g.bot.pieces("1-5"):
                g.bot.glance[f"1-5/{px:.0f}"] = round(now)
            g.bot.entered.update(["1-1", "1-2", "1-3", "1-4"])
            self.assertEqual(g.bot.next_goal(now), "1-5")
            g.run(20)
        self.assertIn("1-5", g.visits)
        self.assertIsNotNone(g.enemies[1]["dead"])

    def test_does_not_leave_the_room_while_an_enemy_is_alive(self):
        # 10:59 phone: 3-1 still had live enemies when the goal jumped back to 2-3.
        # Earlier-room markers are already remembered, as in skill.json.
        pitch = world.PITCH
        g = simulate.Game([("적", 1700, pitch+70), ("적", 1100, 2*pitch+60)],
                          at=(1100, 2*pitch+70), life=2.5)
        for x, y in ((1700, pitch+70), (1100, 2*pitch+60)):
            g.bot.targets.items.append(dict(x=x, y=y, hx=x, hy=y, kind="적", seen=g.t, n=9,
                                            dead=None, wait=None, rest=0, lost=0))
        left = []

        def watch(game):
            if game.enemies[1]["dead"] is None and game.bot.room and game.bot.room != "3-1":
                left.append(game.t)

        g.run(4.0, watch=watch)
        self.assertFalse(left)
        self.assertIsNotNone(g.enemies[1]["dead"])

    def test_blink_does_not_abandon_a_living_enemy(self):
        # Phone skill.json learned death levels near 0.99, so a blink in reach looked like a kill.
        pitch = world.PITCH
        g = simulate.Game([("적", 1700, pitch+70), ("적", 1100, 2*pitch+60)],
                          at=(1100, 2*pitch+70), life=4)
        g.bot.last["3"] = [.99]*9
        for x, y in ((1700, pitch+70), (1100, 2*pitch+60)):
            g.bot.targets.items.append(dict(x=x, y=y, hx=x, hy=y, kind="적", seen=g.t, n=9,
                                            dead=None, wait=None, rest=0, lost=0))
        g.run(0.8)
        self.assertEqual(g.bot.room, "3-1")
        self.assertTrue(g.bot.live)
        for foe in g.enemies[1]["foes"]:
            foe["gone"] = g.t+1.0
        left = []

        def watch(game):
            if game.enemies[1]["dead"] is None and game.bot.room and game.bot.room != "3-1":
                left.append(game.t)

        g.run(0.6, watch=watch)
        self.assertFalse(left)
        self.assertEqual(g.bot.room, "3-1")
        self.assertEqual(g.bot.goal, "3-1")
        self.assertIsNone(g.enemies[1]["dead"])


    def test_does_not_give_up_while_a_living_bar_is_still_up(self):
        # 23:25 phone 6-4: bars stayed at 0.97-1.0, then the bot stood still and left with no kill.
        g = left_end_of_6_4([("적", -28, -293)], at=(-20, -351), life=8)
        freeze = {"on": True}
        step = g.step

        def held(dt):
            step(dt)
            if freeze["on"]:
                for enemy in g.enemies:
                    if enemy["dead"] is None:
                        for foe in enemy["foes"]:
                            foe["hp"] = g.life

        g.step = held
        g.run(7)
        self.assertEqual(g.bot.room, "6-4")
        self.assertIsNone(g.enemies[0]["dead"])
        freeze["on"] = False
        g.run(12)
        self.assertIsNotNone(g.enemies[0]["dead"])

class ChapterEight(unittest.TestCase):
    def test_every_room_is_on_the_map_and_can_be_reached(self):
        routes = ATLAS.routes(736, 60)
        self.assertEqual([n for n in ATLAS.order if world.part(n) == "8"], ["8-1", "8-2", "8-3", "8-4"])
        self.assertEqual([n for n in ATLAS.order if n not in routes], [])


class TooStrong(unittest.TestCase):
    """12-31 00:50: the 느낌표 of 7-1 is a wolf with 3.3M health. It took all of ours in five seconds, twice in a row."""

    def fight(self, kind, health):
        """Beside one enemy that does not die, with our own health as a function of the seconds passed."""
        g = simulate.Game([(kind, 2500, world.PITCH+70)], at=(2400, world.PITCH+70), life=1000)
        note, start = g.bot.note, g.t
        g.bot.note = lambda spot, top, marks, own, bars, now: note(spot, top, marks, (*own[:2], health(now-start)), bars, now)
        return g

    def beast(self, g):
        return next(t for t in g.bot.targets.items if abs(t["x"]-2500) < 20)

    def test_a_death_is_blamed_on_the_beast_even_if_its_bar_is_gone(self):
        g = self.fight("느낌표", lambda s: 1)
        g.run(2)
        g.bot.foes = g.bot.live = []            # the picture darkens while we die
        g.bot.died(g.t+1.5)
        self.assertGreater(self.beast(g)["rest"], g.t+600)

    def test_leaves_a_beast_that_drains_us_fast_before_it_is_too_late(self):
        g = self.fight("느낌표", lambda s: max(.45, 1-max(0, s-2)*.2))
        g.run(5)
        self.assertGreater(g.bot.flee_until, g.t)
        self.assertGreater(self.beast(g)["rest"], g.t+600)

    def test_an_ordinary_enemy_is_still_fought_at_half_health(self):
        g = self.fight("적", lambda s: max(.45, 1-max(0, s-2)*.2))
        g.run(5)
        self.assertLess(g.bot.flee_until, g.t)

    def test_a_beaten_beast_and_its_neighbours_are_left_alone(self):
        g = self.fight("느낌표", lambda s: 1)
        g.run(2)
        bot, t = g.bot, self.beast(g)
        bot.give_up(t, g.t)
        self.assertTrue(all(bot.beyond(f, g.t) for f in bot.foes if f["target"] is t))
        near, far = [dict(x=x, y=t["y"], hx=x, hy=t["y"], kind="적", seen=g.t, n=9, dead=None, wait=None, rest=0, lost=0)
                     for x in (t["x"]+40, t["x"]+200)]
        bot.targets.items += [near, far]
        why = [s.why for s in bot.stops_in("7-1", g.t)]
        self.assertFalse(any(w is near for w in why))
        self.assertTrue(any(w is far for w in why))


class OnTheWay(unittest.TestCase):
    def test_a_fight_on_the_way_does_not_forget_the_far_chapter(self):
        # 12-31 00:38: 6 was done and the bot left for 7-1, met an enemy in 1-2 and started over from 1-1: 7 and 8 stayed full.
        g = simulate.Game([], at=(600, -world.PITCH+70))
        g.run(.3)
        bot, now = g.bot, g.t
        bot.entered.update(ATLAS.order)
        for name in ATLAS.order:
            for x in bot.pieces(name):
                bot.glance[f"{name}/{x:.0f}"] = round(now)

        def enemy(x, y):
            t = dict(x=x, y=y, hx=x, hy=y, kind="적", seen=now, n=9, dead=None, wait=None, rest=0, lost=0)
            bot.targets.items.append(t)
            return t
        enemy(2500, world.PITCH+70)                 # 7-1
        enemy(500, 70)                              # 1-1
        here = enemy(700, -world.PITCH+70)          # 1-2, where we are
        here["dead"] = now
        bot.goal = "6-4"
        bot.goal = bot.next_goal(now)
        bot.goal = "7-1"
        bot.bound = "7-1"
        here["dead"] = None
        bot.goal = bot.next_goal(now)
        self.assertEqual(bot.goal, "1-2")
        here["dead"] = now
        self.assertEqual(bot.next_goal(now), "7-1")
        bot.fell = [(now, "7-1")]*2                 # it killed us twice: not now
        self.assertEqual(bot.next_goal(now), "1-1")

    def test_the_tour_sets_the_far_goal(self):
        g = simulate.Game([], at=(0, -2*world.PITCH+70))
        g.run(.3)
        bot, now = g.bot, g.t
        bot.entered.update(ATLAS.order)
        for name in ATLAS.order:
            for x in bot.pieces(name):
                bot.glance[f"{name}/{x:.0f}"] = round(now)
        bot.targets.items.append(dict(x=2500, y=world.PITCH+70, hx=2500, hy=world.PITCH+70, kind="적", seen=now, n=9,
                                      dead=None, wait=None, rest=0, lost=0))
        bot.goal = "6-4"
        self.assertEqual(bot.next_goal(now), "7-1")
        self.assertEqual(bot.bound, "7-1")


class Census(unittest.TestCase):
    """What the expanded map shows replaces what we only believed."""
    def setUp(self):
        self.g = simulate.Game([], at=(1000, 2*world.PITCH+70))
        self.g.run(.3)
        self.bot, self.now = self.g.bot, self.g.t

    def target(self, x, dead=None, **more):
        t = dict(x=x, y=60, hx=x, hy=60, kind="적", seen=self.now-500, n=9, dead=dead, wait=9000, rest=0, lost=0, **more)
        self.bot.targets.items.append(t)
        return t

    def test_enemies_on_the_map_become_targets(self):
        # 12-31: the owner opened the map and most rooms were full, while the bot still took them for dead.
        back, gone = self.target(400, dead=self.now-500), self.target(700)
        far = self.target(3000)
        self.bot.census([("적", 404, 62), ("적", 900, 100), ("적?", 1000, 100)], (0, -500, 1600, 600), self.now)
        self.assertIsNone(back["dead"])
        self.assertEqual(back["wait"], 500)
        self.assertEqual(gone["dead"], self.now)
        self.assertIsNone(far["dead"])               # outside the part shown
        self.assertEqual(sorted(s[0] for s in self.bot.stops_in("1-1", self.now)), [404, 900])
        self.assertEqual(self.bot.kills, 0)

    def test_rooms_shown_empty_are_not_visited_to_look(self):
        self.assertTrue(self.bot.stops_in("1-2", self.now))
        self.bot.census([], (0, -500, 1600, 600), self.now)
        self.assertEqual(self.bot.stops_in("1-2", self.now), [])
        self.assertTrue(self.bot.stops_in("7-3", self.now))

    def test_an_enemy_too_strong_for_us_stays_left_for_later(self):
        t = self.target(400, misses=2)
        t["rest"] = self.now+1800
        self.bot.census([("적", 400, 60)], (0, -500, 1600, 600), self.now)
        self.assertEqual(self.bot.stops_in("1-1", self.now), [])


class StuckFinger(unittest.TestCase):
    def test_a_shifted_joystick_is_let_go_and_taken_again(self):
        # 12-30 23:49: in 3-2 the joystick's middle sat 280 px too far left. Every push left ran into the right wall for
        # two minutes, two good doors were closed, and only lifting the finger put it right.
        g = simulate.Game([("적", x, 2*world.PITCH+70) for x in (1550, 1650)], at=(1890, 2*world.PITCH+70))
        g.skewed = True
        g.run(15)
        self.assertEqual(g.kills, 2)
        self.assertEqual(g.bot.closed, {})

    def test_does_not_push_a_wall_towards_a_room_without_a_way(self):
        g = simulate.Game([], at=(1800, 2*world.PITCH+70))
        g.run(.3)
        g.bot.targets.items = [dict(x=500, y=60, hx=500, hy=60, kind="적", seen=g.t, n=9, dead=g.t, wait=None, rest=0, lost=0)]
        g.bot.closed.update({str(d): g.t+1800 for d in ATLAS.doors})
        g.bot.idle(g.t)
        self.assertEqual(g.bot.pushed[-1][1:], (0, 0))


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
              patch.object(bot.atlas, "survey", lambda seen, spot: []),        # these pictures hold no room pieces
              patch.object(bot.atlas, "locate", lambda seen, before: seen[1])):
            self.assertTrue(bot.sense((192, (0, -248)), 1))
            self.assertTrue(bot.sense((370, (1, -248)), 1.03))
            self.assertFalse(bot.sense((370, (1, 100)), 1.06))
            bot.forget()                    # lost for good (the owner walked away): the old spot must not veto
            self.assertTrue(bot.sense((370, (1, 100)), 1.09))

    def test_the_goal_holds_while_walking_to_it(self):
        # 12-26 00:16: the goal swapped 1-1/3-2 every second, following whichever room the feet were in.
        row, l, r = ATLAS.rooms["3-1"]
        g = simulate.Game([], at=((l+r)/2, row*world.PITCH+70))
        g.run(.3)
        g.bot.targets.items.append(dict(x=500, y=60, hx=500, hy=60, kind="적", seen=g.t, n=9,
                                        dead=None, wait=None, rest=0, lost=0))
        for name in ATLAS.order:
            for x in g.bot.pieces(name):
                g.bot.glance[f"{name}/{x:.0f}"] = round(g.t)
        g.bot.entered.update(n for n in ATLAS.order if n != "3-2")
        g.bot.goal = "1-1"
        self.assertEqual(g.bot.room, "3-1")
        self.assertEqual(g.bot.next_goal(g.t), "1-1")

    def test_a_chosen_goal_is_not_dropped_for_each_room_on_the_way(self):
        # 12-26 00:47: walking over, 3-1 and 4-2 swapped every second for eleven seconds.
        row, l, r = ATLAS.rooms["3-3"]
        g = simulate.Game([], at=((l+r)/2, row*world.PITCH+70))
        g.run(.3)
        for x in g.bot.pieces("3-3"):
            g.bot.glance[f"3-3/{x:.0f}"] = g.t
        x, y = 1100, 2*world.PITCH+60       # a marker in 3-1 that was not there when 4-2 was chosen
        g.bot.targets.items.append(dict(x=x, y=y, hx=x, hy=y, kind="적", seen=g.t, n=9, dead=None,
                                        wait=None, rest=0, lost=0))
        g.bot.goal = "4-2"
        self.assertEqual(g.bot.next_goal(g.t), "4-2")

    def test_a_blink_does_not_swap_the_goal_to_an_earlier_room(self):
        # 12-27 18:16: the goal swapped 3-1/3-2 every 0.3s. A marker missed for a few frames
        # is marked dead, the chosen room looks empty, and the earlier live room takes over.
        row, l, r = ATLAS.rooms["3-3"]
        g = simulate.Game([], at=((l+r)/2, row*world.PITCH+70))
        g.run(.3)
        for name in ATLAS.order:
            for x in g.bot.pieces(name):
                g.bot.glance[f"{name}/{x:.0f}"] = round(g.t)
        pitch = world.PITCH
        early = dict(x=1100, y=2*pitch+60, hx=1100, hy=2*pitch+60, kind="적", seen=g.t, n=9,
                     dead=None, wait=None, rest=0, lost=0)
        late = dict(x=1700, y=2*pitch+60, hx=1700, hy=2*pitch+60, kind="적", seen=g.t, n=9,
                    dead=None, wait=None, rest=0, lost=0)
        g.bot.targets.items.extend([early, late])
        g.bot.entered.update(["3-1", "3-2", "3-3"])
        g.bot.goal = "3-2"
        self.assertEqual(g.bot.room, "3-3")
        self.assertEqual(g.bot.next_goal(g.t), "3-2")
        late["dead"] = g.t
        self.assertEqual(g.bot.next_goal(g.t), "3-2")

    def test_a_blinking_marker_does_not_teach_a_respawn_time(self):
        # 12-30: markers in 3-1 that blinked for 2 to 14 s were learned as respawning that fast, so 3-1 always had
        # something due: 13% of the time went there, with 423 goal swaps back and forth in 171 minutes.
        t = dict(x=1000, y=60, hx=1000, hy=60, kind="적", seen=100, n=9, dead=100, wait=None, rest=0, lost=0)
        seen = [("적", 1000, 260)]
        targets = world.Targets([t])
        targets.update(seen, 200, 0, 0, 104)
        self.assertIsNone(t["dead"])
        self.assertIsNone(t["wait"])
        t.update(dead=200)
        targets.update(seen, 200, 0, 0, 340)
        self.assertEqual(t["wait"], 140)

    def test_learned_blinks_are_dropped_on_start(self):
        coach = simulate.Coach()
        coach.data["targets"] = [dict(x=1000, y=2*world.PITCH+60, hx=1000, hy=2*world.PITCH+60, kind="적", seen=1, n=9,
                                      dead=1, wait=w, rest=0, lost=0) for w in (2, 140)]
        bot = hunt.Hunter(None, coach, say=lambda *a: None)
        self.assertEqual([t["wait"] for t in bot.targets.items], [None, 140])

    def test_a_room_that_killed_us_twice_is_left_for_a_while(self):
        # 12-28 to 12-30: 17 deaths in 7-2, up to four in two minutes, each time walking straight back.
        g = simulate.Game(even("7-2"), at=(3200, world.PITCH+70))
        g.run(.3)
        g.bot.health = .1
        g.bot.died(g.t)
        self.assertTrue(g.bot.stops_in("7-2", g.t))
        g.bot.room = "7-2"
        g.bot.died(g.t+60)
        self.assertEqual(g.bot.stops_in("7-2", g.t+61), [])
        self.assertTrue(g.bot.stops_in("7-2", g.t+60+601))

    def test_a_respawn_far_behind_does_not_cut_the_tour_short(self):
        # 12-26 00:16: 4-3 was done and the bot went back to 1-1, so 5 to 7 were never reached.
        row, l, r = ATLAS.rooms["4-3"]
        g = simulate.Game([], at=((l+r)/2, row*world.PITCH+70))
        g.run(.3)
        g.bot.targets.items.append(dict(x=500, y=60, hx=500, hy=60, kind="적", seen=g.t, n=9,
                                        dead=None, wait=None, rest=0, lost=0))
        for name in ATLAS.order[:ATLAS.order.index("5-1")]:
            for x in g.bot.pieces(name):
                g.bot.glance[f"{name}/{x:.0f}"] = round(g.t)
        g.bot.goal = "4-3"
        self.assertEqual(g.bot.next_goal(g.t), "5-1")


class NewChapter(unittest.TestCase):
    """Chapters that atlas.json lacks are put on the map while they come into view."""
    TEAL, PINK = (40.0, 95.0, 90.0), (110.0, 60.0, 95.0)
    ROOMS = [(1, 3604, 4100, TEAL), (1, 4126, 4500, PINK)]      # to the right of 7-2, which ends at 3578

    def walk(self, atlas, rooms, shift=0, solid=True, a=3300, b=4300):
        """Pass along the row, seeing 372 map pixels to either side."""
        new = []
        for x in range(a, b, 20):
            l, r, dx = x-372, x+372, x-world.HERE[0]
            pieces = [(0, max(l, 2866)-dx, min(r, 3578)-dx, l > 2866, r < 3578, 7)] if l < 3578 else []
            odd = [(0, max(l, p)-dx, min(r, q)-dx, l > p, r < q, rgb) for _, p, q, rgb in rooms if l < q-20 and p+20 < r]
            odd = [(k, u+shift*dx, v+shift*dx, cl, cr, rgb) for k, u, v, cl, cr, rgb in odd]
            doors = [(0, "우", u-dx) for u in (3591, 4113) if solid and l < u < r]
            new += atlas.survey((300, pieces, doors, None, odd), (1, dx))
        return new

    def fresh(self, saved=None):
        atlas = world.Atlas()
        atlas.recall({} if saved is None else saved)
        return atlas

    def test_learns_rooms_doors_and_the_way_there(self):
        saved = {}
        atlas = self.fresh(saved)
        self.assertEqual(self.walk(atlas, self.ROOMS), ["9-1", "10-1"])
        self.assertEqual(atlas.rooms["9-1"], (1, 3604, 4100))
        self.assertEqual(atlas.rooms["10-1"], (1, 4126, 4500))
        self.assertIn("10-1", atlas.routes(736, 60))
        self.assertEqual(atlas.order[-3:], ["8-4", "9-1", "10-1"])
        again = self.fresh(json.loads(json.dumps(saved)))       # the next run
        self.assertEqual((again.rooms, again.colors), (atlas.rooms, atlas.colors))
        self.assertIn("10-1", again.routes(736, 60))
        self.assertEqual(self.walk(again, self.ROOMS), [])

    def test_learned_colour_places_us_in_the_new_room(self):
        atlas = self.fresh()
        self.walk(atlas, self.ROOMS)
        seen = (300, [], [], None, [(0, 700, 1196, False, False, self.TEAL)])
        self.assertEqual(atlas.locate(seen), (1, 2904))

    def test_locked_grey_areas_and_things_that_move_along_are_not_rooms(self):
        for rooms, shift in (([(1, 3604, 4100, (41.0, 39.0, 39.0))], 0), (self.ROOMS, 1)):
            atlas = self.fresh()
            self.assertEqual(self.walk(atlas, rooms, shift), [])
            self.assertEqual(set(atlas.rooms), atlas.base)

    def test_a_dashed_line_is_no_way(self):
        atlas = self.fresh()
        self.walk(atlas, self.ROOMS, solid=False)
        self.assertNotIn("9-1", atlas.routes(736, 60))
        # 12-30: the padlock left of 1-4 read as a room of chapter 7, and then 4-3 could not be placed.
        self.assertEqual(set(atlas.rooms), atlas.base)
        saved = dict(rooms={"7-4": [1, 52, 169, True, False]})
        self.assertEqual(set(self.fresh(saved).rooms), atlas.base)
        self.assertEqual(saved["rooms"], {})

    def test_chapter_ten_comes_after_nine(self):
        atlas = self.fresh(dict(rooms={"10-1": [1, 4126, 4500, True, True], "9-1": [1, 3604, 4100, True, True]},
                                doors=[[1, "우", 3591], [1, "우", 4113]]))
        self.assertEqual(atlas.order[-3:], ["8-4", "9-1", "10-1"])
        self.assertEqual(world.part("10-1"), "10")
        self.assertIsNone(hunt.weak("10-1"))

    def test_hunts_in_a_learned_room_with_the_weapon_shown_there(self):
        saved = {}
        self.walk(self.fresh(saved), self.ROOMS)
        saved["weak"] = {"9-1": [0, 0, 9]}
        real = simulate.Coach
        with patch.object(simulate, "Coach", side_effect=lambda: (lambda c: (c.data.update(map=saved), c)[1])(real())):
            g = simulate.Game([("적", x, world.PITCH+70) for x in (3700, 3850, 4000)], at=(3500, world.PITCH+70))
        g.atlas = g.bot.atlas
        self.assertEqual(g.bot.weak("9-1"), 2)
        g.run(60)
        self.assertEqual(g.kills, 3)


class BlackBoss(unittest.TestCase):
    def test_goes_to_the_black_boss_and_stays(self):
        # 12-27: the event boss right of 1-3 heals when left, so stand by it until it dies, then hunt the rest.
        g = simulate.Game([("흑귀", 1380, 256), *even("1-3")], at=(900, 256), life=1000)
        g.run(12)
        self.assertEqual(g.bot.room, "1-5")
        self.assertLess(math.dist((g.x, g.y), (1380, 256)), 60)

    def test_leans_on_its_body_without_stepping_aside(self):
        # 12-27 17:24: it is a stone tower nobody can stand on. Pushing against it counted as stuck, 22 times in 5
        # minutes, and every step aside took the swords out of its reach.
        g = simulate.Game([("흑귀", 1380, 256)], at=(1250, 256), life=1000)
        walkable = g.open
        g.open = lambda x, y: walkable(x, y) and math.dist((x, y), (1380, 256)) > 32
        far = []
        g.run(20, watch=lambda game: far.append(math.dist((game.x, game.y), (1380, 256))))
        self.assertLess(max(far[100:]), 45)
        self.assertNotIn("막힘", g.bot.coach.stats)

    def test_fights_it_from_its_side_not_from_below(self):
        # 12-27 17:56: pushed at its middle from (1359, 285), in front of its base, the swords hit nothing for minutes.
        # Every spot that did damage was beside it.
        for x in (1359, 1401):
            g = simulate.Game([("흑귀", 1380, 261)], at=(x, 290), life=1000)
            walkable = g.open
            g.open = lambda x, y: walkable(x, y) and math.dist((x, y), (1380, 261)) > 30
            g.run(6)
            self.assertLess(abs(g.y-250), 14)
            self.assertLess(abs(g.x-1380), 45)

    def test_three_minutes_without_a_kill_and_the_others_come_first(self):
        # 12-27, the user: it heals fully whenever the green bar under its health fills up. Not dead in 3 minutes: go on.
        g = simulate.Game([("흑귀", 1380, 256), *even("1-3")], at=(1300, 256), life=1000)
        walkable = g.open
        g.open = lambda x, y: walkable(x, y) and math.dist((x, y), (1380, 256)) > 32
        with patch.object(hunt.sight, "ranks", lambda h, x, y: (2, -1, -1)):
            g.run(150)
            self.assertEqual(g.bot.room, "1-5")
            g.bot.rewarded()                    # one life of it is done: the next one gets its own three minutes
            g.run(150)
            self.assertEqual(g.bot.room, "1-5")
            g.run(60)
            self.assertEqual(g.bot.room, "1-3")
            g.visits.clear()
            g.run(60)
        self.assertNotIn("1-5", g.visits)

    def test_dying_to_it_leaves_it_for_later(self):
        # 12-27 02:13: a stronger life of the boss killed us twice in 30 s.
        g = simulate.Game([("흑귀", 1380, 256)], at=(1300, 256), life=1000)
        g.run(2)
        self.assertTrue(g.bot.boss(g.t))
        g.bot.died(g.t)
        self.assertIsNone(g.bot.boss(g.t))

    def test_a_death_noticed_late_leaves_it_too(self):
        # 12-27 02:27: the user played while we died; the icon was 15 s old, so it got no rest and killed us again 17 s on.
        g = simulate.Game([("흑귀", 1380, 256)], at=(1300, 256), life=1000)
        g.run(2)
        g.bot.foes = []                         # nothing on screen while we did not look
        g.bot.died(g.t+15)
        boss = next(t for t in g.bot.targets.items if t["kind"] == "흑귀")
        self.assertGreater(boss["rest"], g.t+500)

    def test_its_room_is_left_alone_while_it_rests(self):
        # 12-27 02:45:49: 7 minutes after it killed us we went into 1-5 for the others and it took us down to 6%.
        g = simulate.Game([("흑귀", 1380, 256), *even("1-5", 2)], at=(1300, 256), life=1000)
        g.run(2)
        g.bot.foes = []
        g.bot.died(g.t)
        g.bot.entered.discard("1-5")            # as after a restart
        g.bot.goal, g.x, g.y, g.past = "1-5", 900, 256, []
        g.step(.05)
        g.visits.clear()
        with patch.object(hunt.sight, "ranks", lambda h, x, y: (-1, -1, 2)):
            g.run(15)
        self.assertNotIn("1-5", g.visits)
        self.assertNotEqual(g.bot.goal, "1-5")

    def test_sticks_to_the_black_boss_instead_of_running_away(self):
        # 12-28: the user: do not wander off the boss, stay on it and keep hitting.
        g = simulate.Game([("흑귀", 1380, 256)], at=(1300, 256), life=1000)
        note, health = g.bot.note, [1.0]
        g.bot.note = lambda spot, top, marks, own, bars, now: note(spot, top, marks, (*own[:2], health[0]), bars, now)
        walkable = g.open
        g.open = lambda x, y: walkable(x, y) and math.dist((x, y), (1380, 256)) > 32
        g.run(2)
        health[0] = .2
        far = []
        g.run(4, watch=lambda game: far.append(math.dist((game.x, game.y), (1380, 256))))
        self.assertLess(max(far), 55)
        self.assertEqual(g.bot.room, "1-5")

    def test_waits_at_the_well_until_health_is_full(self):
        # 12-28: the user: after dying, fill health at the well before leaving.
        g = simulate.Game(even("1-1"), at=(733, 60))
        note, health = g.bot.note, [.4]
        g.bot.note = lambda spot, top, marks, own, bars, now: note(spot, top, marks, (*own[:2], health[0]), bars, now)
        g.run(.4)
        g.bot.died(g.t)
        start = (g.x, g.y)
        g.run(2)
        self.assertLess(math.dist((g.x, g.y), start), 25)
        self.assertLess(math.dist((g.x, g.y), (733, 60)), 40)
        health[0] = 1.0
        g.run(3)
        self.assertGreater(math.dist((g.x, g.y), (733, 60)), 40)

    def test_a_full_bar_read_a_little_short_does_not_hold_us_at_the_well(self):
        # 12-31 00:30: full health read .98, and the bot stood beside the well for two minutes with 130 enemies left.
        g = simulate.Game(even("1-1"), at=(705, 25))
        g.run(.3)
        g.bot.health, g.bot.here, g.bot.goal = .98, (705, 25), None
        g.bot.act(None, g.t)
        self.assertNotEqual(g.bot.goal, None)

    def test_after_a_death_it_never_leaves_the_well_before_health_is_full(self):
        # 12-31, the user: after dying, always fill up at the well before leaving, however long it takes.
        g = simulate.Game(even("1-1"), at=(736, 18))
        note, health = g.bot.note, [.5]
        g.bot.note = lambda spot, top, marks, own, bars, now: note(spot, top, marks, (*own[:2], health[0]), bars, now)
        g.run(.4)
        g.bot.died(g.t)
        g.run(40)
        self.assertLess(math.dist((g.x, g.y), (736, 25)), 12)
        g.x, g.y = 860, 60                  # moved off it, by hand or by a hit: go back
        g.run(6)
        self.assertLess(math.dist((g.x, g.y), (736, 25)), 45)
        health[0] = 1.0
        g.run(4)
        self.assertGreater(math.dist((g.x, g.y), (736, 25)), 40)

    def test_beside_the_well_it_walks_into_it(self):
        g = simulate.Game([], at=(705, 25))
        g.run(.3)
        g.bot.health, g.bot.here, g.bot.well_mid = .5, (705, 25), False
        g.bot.act(None, g.t)
        self.assertGreater(g.bot.pushed[-1][1], .9)

    def test_does_not_wait_for_ever_at_a_well_that_does_not_heal(self):
        g = simulate.Game(even("1-1"), at=(736, 25))
        g.run(.3)
        g.bot.goal = None
        for k in range(50):
            g.bot.health, g.bot.here = .5, (736, 25)
            g.bot.act(None, g.t+k*.5)
        self.assertNotEqual(g.bot.goal, None)

    def test_walks_to_the_well_center_before_waiting(self):
        # 12-29: respawn is the north rim. start2/demo stand near (736, 18);
        # south rim y~32, so the middle is near (736, 25). (744, 24) is east of that stand.
        g = simulate.Game(even("1-1"), at=(736, 18))
        note, health = g.bot.note, [.4]
        g.bot.note = lambda spot, top, marks, own, bars, now: note(spot, top, marks, (*own[:2], health[0]), bars, now)
        g.bot.died(g.t)
        g.x, g.y = 736, 18
        g.run(2.5)
        self.assertGreater(g.y, 21)
        self.assertLess(g.y, 32)
        self.assertLess(math.dist((g.x, g.y), (736, 25)), 6)
        g.run(1)
        self.assertLess(math.dist((g.x, g.y), (736, 25)), 8)
        health[0] = 1.0
        g.run(3)
        self.assertGreater(math.dist((g.x, g.y), (736, 25)), 40)

    def test_keeps_hitting_the_boss_when_the_map_cannot_be_placed(self):
        # 12-28 22:18 and 22:46: locate failed in 1-5, the stick was released, then the goal left the boss.
        g = simulate.Game([("흑귀", 1380, 256)], at=(1300, 256), life=1000)
        g.run(2)
        self.assertEqual(g.bot.room, "1-5")
        with patch.object(g.bot, "sense", lambda h, now: False):
            g.bot.tick(None, g.t+1)
        self.assertNotEqual(g.bot.pushed[-1][1:], (0, 0))

    def test_relocate_does_not_leave_the_boss_for_another_room(self):
        # 12-28 22:46: after 위치 다시 잡음 the goal jumped to 3-1, then back to 1-5.
        g = simulate.Game([("흑귀", 1380, 256), ("적", 1100, 2*world.PITCH+60)], at=(1300, 256), life=1000)
        g.run(2)
        self.assertEqual(g.bot.room, "1-5")
        g.bot.forget()
        g.bot.here = (1380, 256)
        g.bot.room = "1-5"
        g.bot.foes, g.bot.live = [], []
        for t in g.bot.targets.items:
            if t["kind"] == "흑귀":
                t["seen"], t["dead"] = g.t-12, g.t-12
        for x in g.bot.pieces("1-5"):
            g.bot.glance[f"1-5/{x:.0f}"] = g.t
        self.assertEqual(g.bot.next_goal(g.t), "1-5")



def left_end_of_6_4(*args, **kwargs):
    """A game at the bamboo the bot struggled with; it leaves that spot to the user now, so put it back on the map."""
    g = simulate.Game(*args, **kwargs)
    g.atlas.walls.pop("6-4")        # the simulated floor
    g.bot.atlas.walls.pop("6-4")    # and what the bot knows
    return g


class LeftToTheUser(unittest.TestCase):
    def test_the_left_end_of_6_4_is_left_alone(self):
        # 12-27: the user hunts the column at the left end of 6-4 themself; the bot kept getting stuck there.
        g = simulate.Game([("적", -27, -300)], at=(150, -300), life=1000)
        g.run(2)
        self.assertGreater(g.x, 60)


class Health(unittest.TestCase):
    def test_retreats_at_a_third_of_health(self):
        # 12-26: three deaths in three minutes in chapter 7 with the retreat at 20%; the user asked for 35%.
        g = simulate.Game([], at=(733, 60))
        g.run(.3)
        g.bot.health, g.bot.health_at = .3, g.t
        self.assertTrue(g.bot.hide([{"d": 30}], g.t))

    def test_one_bad_reading_is_not_a_reason_to_flee(self):
        g = simulate.Game(even("1-3"), at=(900, 256))
        g.run(1)
        spot, top, marks, bars = g.picture()
        g.bot.note(spot, top, marks, (293, 657, .05), bars, g.t+.03)
        self.assertGreater(g.bot.health, .9)

    def test_no_bag_while_running_away(self):
        # 12-26 7-3: hurt next to a 느낌표, we ran, and 2 s later opened the bag to swap back: the stick is let go
        # for a second with the boss right there. Three of the last retreats did that.
        g = simulate.Game([("파란갓", 2900, 440)], at=(2900, 460), life=6.0)
        note, swap, health, mid_flight = g.bot.note, g.swap, [1.0], []
        g.bot.note = lambda spot, top, marks, own, bars, now: note(spot, top, marks, (*own[:2], health[0]), bars, now)
        g.swap = lambda kind: mid_flight.append(g.bot.flee_until > g.t) or swap(kind)
        with patch.object(hunt.sight, "ranks", lambda h, x, y: (-2, 2, -2)):
            g.run(5)
            self.assertEqual(g.kind, 1)
            health[0] = .2
            g.run(6)                                        # out of its bar's sight: the held weapon expires
        self.assertGreater(g.bot.flee_until, g.t)
        self.assertEqual(mid_flight, [False])               # the swap to the special one, none while running

    def test_no_bag_when_the_health_bar_blinks_during_retreat(self):
        # 12-27 18:18 7-2: retreated at 0.22, then 4 s later swapped back and died.
        # hide() gives up when the own bar is unread for 1.5 s, and arm() opens the bag.
        g = simulate.Game([("파란갓", 2900, 440)], at=(2900, 460), life=6.0)
        note, swap, health, hide_own, mid_flight = g.bot.note, g.swap, [1.0], [False], []

        def wrapped(spot, top, marks, own, bars, now):
            if hide_own[0]:
                own = None
            elif own:
                own = (*own[:2], health[0])
            return note(spot, top, marks, own, bars, now)

        g.bot.note = wrapped
        g.swap = lambda kind: mid_flight.append(g.bot.flee_until > g.t) or swap(kind)
        with patch.object(hunt.sight, "ranks", lambda h, x, y: (-2, 2, -2)):
            g.run(5)
            self.assertEqual(g.kind, 1)
            health[0] = .2
            g.run(1)
            self.assertGreater(g.bot.flee_until, g.t)
            hide_own[0] = True
            g.run(3)
        self.assertGreater(g.bot.flee_until, g.t)
        self.assertEqual(mid_flight, [False])

    def test_recovered_health_allows_the_next_retreat(self):
        g = simulate.Game([], at=(733, 60))
        g.run(.3)
        g.bot.health, g.bot.health_at = .3, g.t
        self.assertTrue(g.bot.hide([{"d": 30}], g.t))
        g.bot.health, g.bot.health_at = .8, g.t+2           # healed: back to the fight
        self.assertFalse(g.bot.hide([{"d": 30}], g.t+2))
        g.bot.health, g.bot.health_at = .3, g.t+5           # hurt again inside the 40 s
        self.assertTrue(g.bot.hide([{"d": 30}], g.t+5))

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


class OneHit(unittest.TestCase):
    def test_walks_on_soon_after_a_kill_at_full_health(self):
        # 12-27 phone: packs die in one hit at 0.99, and each of 65 kills cost 1.46 s of standing: 92 s of 295.
        g = simulate.Game([("적", 1000, 2*world.PITCH+60), ("적", 1300, 2*world.PITCH+60)],
                          at=(900, 2*world.PITCH+64), life=.1)
        g.kind = hunt.WEAK[3]
        g.bot.last["3"] = [.99]*9
        moved = []
        g.run(8, watch=lambda game: moved.append(game.t) if game.kills and game.x > 1040 else None)
        self.assertLess(moved[0]-g.enemies[0]["dead"], 1.5)


class BagPhone:
    """Bag hides the bottom weapon badges, as the live stream did."""

    def __init__(self, kind):
        self.kind, self.open, self.taps = kind, False, []
        self.frame = object()

    def tap(self, x, y):
        self.taps.append((int(x), int(y)))
        if (x, y) == (1347, 2016):
            self.open = True
        elif self.open and y > 2000:
            self.kind = 3-round((1345-x)/120)
        elif (x, y) == (1333, 1252):
            self.open = False

    def wait(self, test, timeout):
        return test(self.frame)

    def fresh(self, after=0.0, timeout=2.0):
        return self.frame

    def shown(self):
        phone = self
        return patch.multiple(hunt.sight,
                              bag=lambda h: (1345, 2824) if phone.open else None,
                              worn=lambda h: None if phone.open else phone.kind,
                              field=lambda h: not phone.open)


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

    def test_an_enemy_that_takes_no_damage_is_left_alone(self):
        # 12-26 00:37: 6-4 bamboo with 223M HP against 45K a hit; the bot stood there five minutes.
        g = left_end_of_6_4([("적", -28, -293)], at=(-20, -351), life=8)
        step = g.step

        def held(dt):
            step(dt)
            for enemy in g.enemies:
                for foe in enemy["foes"]:
                    foe["hp"] = g.life

        g.step = held
        g.run(25)
        self.assertGreater(g.bot.targets.items[0]["rest"], g.t+60)       # first time: a couple of minutes
        g.run(175)                                                       # back once, still not a scratch
        self.assertGreater(g.bot.targets.items[0]["rest"], g.t+600)

    def test_a_bar_we_cannot_scratch_does_not_hold_the_room(self):
        # 12-26 00:49: the rested 6-4 bamboo pulled the goal back from 7-1 every time its bars came into view.
        g = left_end_of_6_4([("적", -28, -293)], at=(-20, -351), life=8)
        g.run(1)
        t = g.bot.targets.items[0]
        self.assertTrue(any(f["target"] is t for f in g.bot.foes))
        t.update(misses=1, rest=g.t+600)
        for x in g.bot.pieces("6-4"):
            g.bot.glance[f"6-4/{x:.0f}"] = g.t
        self.assertNotEqual(g.bot.next_goal(g.t), "6-4")

    def blocked_above_a_bamboo(self):
        """Something in the way: the character stays put, 41 pixels from an enemy, whatever the stick does."""
        g = left_end_of_6_4([("적", -28, -293)], at=(-20, -334), life=8)
        step = g.step

        def held(dt):
            step(dt)
            g.x, g.y = -20, -334

        g.step = held
        return g

    def test_a_blocked_walk_is_given_up(self):
        # 12-26 01:10: pushing into the 6-4 bamboo, braking mixed empty pushes in and the stuck check never fired.
        g = self.blocked_above_a_bamboo()
        g.run(20)
        self.assertGreater(g.bot.targets.items[0]["rest"], g.t)

    def test_a_rested_bar_out_of_reach_does_not_hold_the_room(self):
        g = self.blocked_above_a_bamboo()
        g.run(1)
        t = g.bot.targets.items[0]
        self.assertTrue(any(f["target"] is t for f in g.bot.foes))
        t["rest"] = g.t+180
        for x in g.bot.pieces("6-4"):
            g.bot.glance[f"6-4/{x:.0f}"] = g.t
        self.assertNotEqual(g.bot.next_goal(g.t), "6-4")

    def test_a_mixed_loadout_is_swapped_to_the_room_weapon(self):
        self.g.kind = -1                    # sight.worn: the three slots hold different kinds
        self.g.run(4)
        self.assertEqual(self.g.kind, hunt.WEAK[4])

    def test_a_swap_that_keeps_failing_is_rested(self):
        # 12-25 01:17: 256 bag openings in ten minutes and no kills.
        bot = hunt.Hunter(BagPhone(kind=0), simulate.Coach(), say=lambda *a: None)
        bot.room = bot.goal = "2-1"
        tries = []
        with patch.object(hunt.sight, "worn", lambda h: 0), patch.object(bot, "equip", lambda k: bool(tries.append(k))):
            for tick in range(600):         # one minute
                bot.arm(None, None, 100+tick/10)
        self.assertLessEqual(len(tries), 5)
        self.assertGreaterEqual(len(tries), 3)

    def test_an_unreadable_weapon_is_reported_once(self):
        said = []
        bot = hunt.Hunter(BagPhone(kind=0), simulate.Coach(), say=lambda *a: said.append(a))
        bot.room = bot.goal = "2-1"
        with patch.object(hunt.sight, "worn", lambda h: None):
            for t in range(40):
                bot.arm(None, None, 100+t)
        self.assertEqual(said, [("무기 못 읽음", "2-1")])

    def test_equip_ok_when_bag_hides_worn(self):
        # Live stream: bottom badges are unreadable while the bag is open.
        phone = BagPhone(kind=0)
        bot = hunt.Hunter(phone, simulate.Coach(), say=lambda *a: None)
        with phone.shown():
            self.assertTrue(bot.equip(1))
        self.assertEqual(phone.kind, 1)
        self.assertFalse(phone.open)
        self.assertIn((1333, 1252), phone.taps)

    def test_already_right_weapon_does_not_open_bag(self):
        phone = BagPhone(kind=1)
        bot = hunt.Hunter(phone, simulate.Coach(), say=lambda *a: None)
        bot.room = bot.goal = "2-1"
        with phone.shown():
            self.assertFalse(bot.arm(phone.frame, None, 10))
        self.assertEqual(phone.taps, [])

    def test_special_enemy_gets_its_own_weapon_then_back(self):
        g = simulate.Game([("파란갓", 560, 420), *even("4-1")], at=(500, 440), life=1.2)
        used = []
        with patch.object(hunt.sight, "ranks", lambda h, x, y: (-2, 2, -2)):
            g.run(12, watch=lambda g: used.append(g.kind) if not used or used[-1] != g.kind else None)
        self.assertIn(1, used)
        self.assertEqual(used[-1], hunt.WEAK[4])

    def test_blink_does_not_leave_a_living_boss(self):
        # A boss bar that blinks is still alive. Do not walk out of the room.
        pitch = world.PITCH
        g = simulate.Game([("보스", 1380, ATLAS.rooms["1-5"][0]*pitch+70)],
                          at=(1380, ATLAS.rooms["1-5"][0]*pitch+80), life=4)
        with patch.object(hunt.sight, "ranks", lambda h, x, y: (-1, -1, 2)):
            g.run(0.8)
            self.assertEqual(g.bot.room, "1-5")
            self.assertTrue(g.bot.live)
            for foe in g.enemies[0]["foes"]:
                foe["gone"] = g.t+1.0
            left = []
            g.run(0.6, watch=lambda game: left.append(game.t) if game.enemies[0]["dead"] is None and game.bot.room != "1-5" else None)
        self.assertFalse(left)
        self.assertEqual(g.bot.room, "1-5")
        self.assertIsNone(g.enemies[0]["dead"])

    def test_special_weapon_stays_through_a_short_blink(self):
        # A missing special bar must not snap back to the zone weapon within 2s.
        g = simulate.Game([("파란갓", 560, 420)], at=(560, 440), life=6.0)
        with patch.object(hunt.sight, "ranks", lambda h, x, y: (-2, 2, -2)):
            g.run(5)
            self.assertEqual(g.kind, 1)
            self.assertGreaterEqual(g.t, g.bot.swap_at)
            for foe in g.enemies[0]["foes"]:
                foe["gone"] = g.t+2
            g.run(1.5)
        self.assertEqual(g.kind, 1)

    def test_a_black_boss_mark_outside_1_5_is_ignored(self):
        # 12-29 23:15: a false 흑귀 in 3-3 pulled the goal 3-1↔3-3 and left the real boss in 1-5.
        row, l, r = ATLAS.rooms["3-3"]
        g = simulate.Game([("흑귀", (l+r)/2, row*world.PITCH+70), *even("3-1")],
                          at=(ATLAS.rooms["3-1"][1]+80, 2*world.PITCH+80), life=4)
        g.run(6)
        self.assertIsNone(g.bot.boss(g.t))
        self.assertNotEqual(g.bot.goal, "3-3")
        self.assertNotIn("3-3", g.visits)

    def test_the_black_boss_uses_the_weapon_its_bar_asks_for(self):
        # 12-29: 1-5 always equipped weapon 1. The boss fight never read the bar, so a later life kept the wrong sword.
        g = simulate.Game([("흑귀", 1380, 256)], at=(1300, 256), life=1000)
        g.kind = 0
        walkable = g.open
        g.open = lambda x, y: walkable(x, y) and math.dist((x, y), (1380, 256)) > 32
        with patch.object(hunt.sight, "ranks", lambda h, x, y: (-2, -2, 2)):
            g.run(8)
        self.assertEqual(g.kind, 2)

    def test_boss_weapon_swap_survives_a_bar_without_a_marker(self):
        # 12-29 23:29: 1-5에서 보스 바로 ranks를 읽다 무기를 바꿨는데, 바에 붙은 표적이 없어 죽었다.
        from collections import Counter
        g = simulate.Game([("흑귀", 1380, 256)], at=(1300, 256), life=1000)
        g.run(1)
        g.bot.kind, g.bot.goal, g.bot.room, g.bot.swap_at = 0, "1-5", "1-5", 0
        special = dict(at=g.t, px=(120, 400), marks=Counter({(-2, -2, 2): 3}), target=None, d=20)
        with patch.object(hunt.sight, "worn", lambda h: 0), \
             patch.object(hunt.sight, "ranks", lambda h, x, y: (-2, -2, 2)):
            g.bot.equip = lambda kind: True
            self.assertTrue(g.bot.arm(None, special, g.t+3))


if __name__ == "__main__":
    unittest.main()
