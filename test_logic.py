"""Test match engine: no Discord here. One TestMatch object = one 5-day Test.

The whole state is plain data (to_dict / from_dict), so a match can be saved after every
ball and resumed after a restart or the next day. Ball results come from the bot's own
logic.calculate_outcome, with Test tempo added on top (fewer wickets and extras per ball,
pitch by day, new ball, bowler fatigue).

play_ball() / declare() / ... return a list of event dicts. The cog turns events into
messages and GIFs. Event types:
  ball, wicket, milestone, five_fer, over, new_ball, lunch, tea, stumps, innings_end,
  innings_start, follow_on_choice, injury, impact, sledge, reply, sendoff, umpire, result
"""
from __future__ import annotations

import random

import data
import test_data as T

PACE = ("Fast", "Medium Pacer")
PACE_DELIVERIES = ["Inswing", "Outswing", "Good", "Full", "Bouncer", "Yorker", "Slow"]
SHOTS = list(data.BATTING_BUTTONS)     # Drive Loft Flick Pull Cut Sweep Scoop Defend Leave


def deliveries_for(btype: str | None) -> list[str]:
    if btype in PACE:
        return list(PACE_DELIVERIES)
    return list(data.SPIN_BUTTONS_BY_TYPE.get(btype or "", data.OFF_SPIN_BUTTONS))


def _ord(n: int) -> str:
    return {1: "1st", 2: "2nd", 3: "3rd"}.get(n, f"{n}th")


class TestMatch:
    # ── setup / storage ──────────────────────────────────────────────────────
    def __init__(self, a_team: str, b_team: str, a_uid: int, b_uid: int, seed: int | None = None):
        self.team = {"A": a_team, "B": b_team}
        self.uid = {"A": int(a_uid), "B": int(b_uid)}
        self.xi = {s: [p["key"] for p in T.TEAMS[self.team[s]]["players"]] for s in "AB"}
        self.impact_left = {s: [p["key"] for p in T.TEAMS[self.team[s]]["impact"]] for s in "AB"}
        self.impact_uses = {"A": 0, "B": 0}
        self.injured = {"A": None, "B": None}
        self.injury_off = {"A": False, "B": False}
        rng = random.Random(seed)
        day_balls = T.OVERS_PER_DAY * 6
        # one injury per team at most, somewhere between day 2 and the end of day 4
        self.injury_at = {s: rng.randint(day_balls, 4 * day_balls) for s in "AB"}
        self.day, self.day_balls, self.total_balls = 1, 0, 0
        self.sessions_done = []         # 'lunch' / 'tea' already shown today
        self.innings: list[dict] = []
        self.first_side = None
        self.follow_on = False
        self.pending = None              # {"type": "follow_on" | "injury", "side": ...}
        self.striker = self.non_striker = self.bowler = self.last_bowler = None
        self.over_balls = 0
        self.over_runs = 0
        self.over_boundaries = 0
        self.bowler_last_over = {}       # key -> innings over index of his last over
        self.spell = {}                  # key -> overs in current spell
        self.new_ball_over = 0           # innings over when the current ball came in
        self.dot_run = 0                 # balls in a row without a run (innings)
        self.part_runs = self.part_balls = 0
        self.status = "toss"             # toss, live, stumps, done
        self.result = None
        self.next_sledge = rng.randint(*T.SLEDGE_GAP_OVERS)
        self.sledge_count = 0
        self.sledge_used: dict[str, list[int]] = {}
        self.sledge_day = {"A": 0, "B": 0}
        self.umpire_warned = {"A": False, "B": False}
        self.sledge_window = None        # {"by": side, "balls": n}
        self.log: list[str] = []         # last balls, for the live message

    def to_dict(self) -> dict:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, d: dict) -> "TestMatch":
        m = cls.__new__(cls)
        m.__dict__.update(d)
        return m

    # ── helpers ──────────────────────────────────────────────────────────────
    @staticmethod
    def other(side: str) -> str:
        return "B" if side == "A" else "A"

    def p(self, key: str | None) -> dict:
        return T.PLAYERS.get(key or "", {"key": key, "name": str(key), "bat": 60, "bowl": 40, "bowling_type": None})

    def name(self, key: str | None) -> str:
        return self.p(key)["name"]

    def tname(self, side: str) -> str:
        return T.TEAMS[self.team[side]]["name"]

    @property
    def inn(self) -> dict | None:
        return self.innings[-1] if self.innings else None

    def batting_side(self) -> str | None:
        return self.inn["bat"] if self.inn else None

    def bowling_side(self) -> str | None:
        return self.other(self.inn["bat"]) if self.inn else None

    def team_total(self, side: str) -> int:
        return sum(i["runs"] for i in self.innings if i["bat"] == side)

    def overs_str(self, balls: int) -> str:
        return f"{balls // 6}.{balls % 6}"

    def inn_over(self) -> int:
        return self.inn["balls"] // 6

    def target(self) -> int | None:
        if len(self.innings) != 4:
            return None
        bat = self.inn["bat"]
        return self.team_total(self.other(bat)) - sum(i["runs"] for i in self.innings[:-1] if i["bat"] == bat) + 1

    def balls_left_in_match(self) -> int:
        return (T.DAYS - self.day) * T.OVERS_PER_DAY * 6 + (T.OVERS_PER_DAY * 6 - self.day_balls)

    # ── toss / innings ───────────────────────────────────────────────────────
    def start(self, toss_side: str, choice: str) -> list[dict]:
        bat = toss_side if choice == "bat" else self.other(toss_side)
        self.first_side = bat
        self.status = "live"
        return self._open_innings(bat)

    def _open_innings(self, bat: str) -> list[dict]:
        self.innings.append({"bat": bat, "runs": 0, "wkts": 0, "balls": 0, "extras": 0,
                             "bat_stats": {}, "bowl_stats": {}, "fow": [], "used": [],
                             "declared": False, "follow_on": False, "milestones": {}, "fivefer": []})
        if self.follow_on and len(self.innings) == 3:
            self.inn["follow_on"] = True
        avail = self._next_batters(2)
        self.striker, self.non_striker = (avail + [None, None])[:2]
        for k in (self.striker, self.non_striker):
            if k:
                self._bat_in(k)
        self.bowler = self.last_bowler = None
        self.over_balls = self.over_runs = self.over_boundaries = 0
        self.bowler_last_over, self.spell = {}, {}
        self.new_ball_over = 0
        self.dot_run = self.part_runs = self.part_balls = 0
        n = len(self.innings)
        return self._session_check_after_open() + [{"type": "innings_start", "side": bat, "no": n, "team": self.team[bat],
                 "text": f"{self.tname(bat)} {_ord((n + 1) // 2)} innings"
                         + (" (follow-on)" if self.inn["follow_on"] else "")
                         + (f". Target **{self.target()}**" if n == 4 else ""),
                 "openers": [self.striker, self.non_striker]}]

    def _session_check_after_open(self) -> list[dict]:
        # an innings that ended mid-over still used up those balls of the day
        if not self.innings or len(self.innings) == 1:
            return []
        return self._session_check()

    def _bat_in(self, key: str) -> None:
        inn = self.inn
        inn["bat_stats"].setdefault(key, {"r": 0, "b": 0, "4": 0, "6": 0, "out": None})
        if key not in inn["used"]:
            inn["used"].append(key)

    def _next_batters(self, n: int) -> list[str]:
        side, inn = self.inn["bat"], self.inn
        out = []
        for k in self.xi[side]:
            if k in inn["used"] or k == self.injured[side] or k in (self.striker, self.non_striker):
                continue
            out.append(k)
            if len(out) == n:
                break
        return out

    # ── bowling ──────────────────────────────────────────────────────────────
    def needs_bowler(self) -> bool:
        return self.status == "live" and self.pending is None and self.bowler is None

    def available_bowlers(self) -> list[str]:
        side = self.bowling_side()
        return [k for k in self.xi[side]
                if self.p(k)["bowling_type"] and k != self.last_bowler and k != self.injured[side]]

    def set_bowler(self, key: str) -> bool:
        if key not in self.available_bowlers():
            return False
        self.bowler = key
        return True

    def auto_bowler(self, rng=random) -> str:
        opts = self.available_bowlers()
        # best rated fresh bowler, with a bit of rotation
        scored = sorted(opts, key=lambda k: self._bowl_rating(k) - 2 * max(0, self.spell.get(k, 0) - 4)
                        + rng.random() * 3, reverse=True)
        return scored[0]

    def _bowl_rating(self, key: str) -> float:
        p = self.p(key)
        r = float(p["bowl"])
        pace_b, spin_b = T.PITCH.get(self.day, (0, 0))
        if p["bowling_type"] in PACE:
            r += pace_b
            if self.inn_over() - self.new_ball_over < T.NEW_BALL_BOOST_OVERS and self.inn["balls"] >= 6 * T.NEW_BALL_OVERS:
                r += 4
            elif self.inn_over() < T.NEW_BALL_BOOST_OVERS:
                r += 2                                   # the first new ball of the innings
        else:
            r += spin_b
        r -= max(0, self.spell.get(key, 0) - 6)          # tired after a long spell
        return r

    # ── auto choices ─────────────────────────────────────────────────────────
    def auto_delivery(self, rng=random) -> str:
        opts = deliveries_for(self.p(self.bowler)["bowling_type"])
        if self.p(self.bowler)["bowling_type"] in PACE:
            weights = [16, 16, 30, 14, 10, 8, 6]
            return rng.choices(opts, weights=weights[:len(opts)])[0]
        return rng.choice(opts)

    def auto_shot(self, delivery: str, rng=random) -> str:
        w = {"Drive": 16, "Loft": 4, "Flick": 10, "Pull": 7, "Cut": 9, "Sweep": 3, "Scoop": 1, "Defend": 30, "Leave": 12}
        if delivery == "Bouncer":
            w.update(Pull=20, Leave=25, Drive=3)
        elif delivery == "Yorker":
            w.update(Defend=45, Drive=6, Leave=2)
        elif delivery == "Full":
            w.update(Drive=30)
        if self.p(self.bowler)["bowling_type"] not in PACE:
            w.update(Sweep=12, Leave=4)
        tgt = self.target()
        if tgt is not None:                              # chasing on the last day: go harder
            need = tgt - self.inn["runs"]
            left = max(1, self.balls_left_in_match())
            if need / left > 0.8:
                w.update(Loft=14, Drive=24, Defend=14, Leave=3)
        keys = list(w)
        return rng.choices(keys, weights=[w[k] for k in keys])[0]

    # ── one ball ─────────────────────────────────────────────────────────────
    def play_ball(self, delivery_button: str, shot_button: str, rng=random) -> list[dict]:
        if self.status != "live" or self.pending or not self.bowler:
            return []
        import logic
        ev: list[dict] = []
        inn, bat_side, bowl_side = self.inn, self.inn["bat"], self.bowling_side()
        striker, bowler = self.striker, self.bowler
        sp, bp = self.p(striker), self.p(bowler)
        if shot_button == "Leave":
            outcome = "0"
        else:
            outcome, _ = logic.calculate_outcome(
                data.DELIVERY_BUTTON_MAP.get(delivery_button, "Good Length"),
                data.SHOT_BUTTON_MAP.get(shot_button, "Defend"),
                self._bowl_rating(bowler), sp["bat"],
                bowler_attrs=[], batsman_attrs=[], innings=1, current_over=10,
                balls_since_wicket=inn["bat_stats"].get(striker, {}).get("b", 0),
                partnership_runs=self.part_runs, total_overs=1000, delivery_button=delivery_button)
            if outcome == "W" and rng.random() < T.WICKET_DAMP:
                outcome = "0"
            elif outcome in ("Wd", "NB", "NB+1") and rng.random() < T.EXTRA_DAMP:
                outcome = "0"
            elif outcome == "4" and rng.random() < T.BOUNDARY_DAMP:
                outcome = rng.choice(["1", "2", "2", "3"])
            elif outcome == "6" and rng.random() < T.BOUNDARY_DAMP:
                outcome = "4"

        bs = inn["bat_stats"][striker]
        bw = inn["bowl_stats"].setdefault(bowler, {"balls": 0, "runs": 0, "wkts": 0, "maidens": 0})
        over_txt = f"{inn['balls'] // 6}.{inn['balls'] % 6 + 1}"
        before = bs["r"]
        legal = outcome not in ("Wd", "NB", "NB+1")
        runs_bat = int(outcome) if outcome.isdigit() else (1 if outcome == "NB+1" else 0)
        extras = 1 if outcome in ("Wd", "NB", "NB+1") else 0

        inn["runs"] += runs_bat + extras
        inn["extras"] += extras
        bw["runs"] += runs_bat + extras
        self.over_runs += runs_bat + extras
        self.part_runs += runs_bat + extras
        if outcome != "Wd":
            bs["b"] += 1
        bs["r"] += runs_bat
        if runs_bat == 4:
            bs["4"] += 1
            self.over_boundaries += 1
        elif runs_bat == 6:
            bs["6"] += 1
            self.over_boundaries += 1
        if legal:
            inn["balls"] += 1
            bw["balls"] += 1
            self.over_balls += 1
            self.total_balls += 1
            self.day_balls += 1
            self.part_balls += 1
        self.dot_run = self.dot_run + 1 if (legal and runs_bat == 0 and outcome != "W") else 0

        ev.append({"type": "ball", "over": over_txt, "bowler": bowler, "batter": striker, "outcome": outcome,
                   "delivery": delivery_button, "shot": shot_button, "text": self._ball_text(outcome, bowler, striker, rng)})

        # sledge follow-ups (reply / send-off)
        win = self.sledge_window
        if win:
            if outcome == "W":
                ev.append(self._sledge_event("sendoff", bowl_side, rng))
                self.sledge_window = None
            elif runs_bat in (4, 6) and win["by"] == bowl_side:
                ev.append(self._sledge_event("reply", bat_side, rng))
                self.sledge_window = None
            elif legal:
                win["balls"] -= 1
                if win["balls"] <= 0:
                    self.sledge_window = None

        # milestones
        for m in (50, 100, 150, 200, 250, 300):
            if before < m <= bs["r"]:
                ev.append({"type": "milestone", "batter": striker, "value": m, "team": self.team[bat_side],
                           "text": f"**{sp['name']}** reaches **{m}** ({bs['b']} balls)"})

        if outcome == "W":
            ev += self._wicket(striker, bowler, rng)
        elif runs_bat in (1, 3) or outcome == "NB+1":
            self.striker, self.non_striker = self.non_striker, self.striker

        if self.status == "live" and self._chase_done():
            return ev + self._finish_chase_win()

        if self.status == "live" and self.over_balls == 6:
            ev += self._end_over(rng)

        if self.status == "live" and self.pending is None:
            ev += self._check_injury(rng)
        self.log = (self.log + [f"`{over_txt}` {ev[0]['text']}"])[-6:]
        return ev

    def _ball_text(self, outcome: str, bowler: str, batter: str, rng) -> str:
        b, s = self.name(bowler).split()[-1], self.name(batter).split()[-1]
        lines = {
            "0": ["no run, solid in defence", "beaten! past the outside edge", "left alone outside off",
                  "straight to the fielder", "played back to the bowler"],
            "1": ["pushed for a single", "worked off the pads for one", "dabbed to third man, one run"],
            "2": ["driven into the gap, they come back for two", "flicked fine, two runs"],
            "3": ["great running, three taken", "chased down just inside the rope, three"],
            "4": ["**FOUR!** driven through the covers", "**FOUR!** cut hard past point", "**FOUR!** flicked off the pads"],
            "6": ["**SIX!** launched over long-on", "**SIX!** pulled into the stands"],
            "W": ["**OUT!**"],
            "Wd": ["wide, one extra"], "NB": ["no-ball, one extra"], "NB+1": ["no-ball, and a run as well"],
        }
        return f"{b} to {s}, {rng.choice(lines.get(outcome, ['no run']))}"

    def _wicket(self, striker: str, bowler: str, rng) -> list[dict]:
        inn, side = self.inn, self.inn["bat"]
        bowl_side = self.other(side)
        kind = rng.choices(["c", "b", "lbw", "ck"], weights=[45, 20, 20, 15])[0]
        bname = self.name(bowler)
        if kind == "c":
            fielder = rng.choice([k for k in self.xi[bowl_side] if k != bowler and k != self.injured[bowl_side]])
            how = f"c {self.name(fielder)} b {bname}"
        elif kind == "ck":
            how = f"c {self.name(T.TEAMS[self.team[bowl_side]]['keeper'])} b {bname}"
        elif kind == "b":
            how = f"b {bname}"
        else:
            how = f"lbw b {bname}"
        bs = inn["bat_stats"][striker]
        bs["out"] = how
        inn["wkts"] += 1
        bw = inn["bowl_stats"][bowler]
        bw["wkts"] += 1
        inn["fow"].append(f"{inn['runs']}/{inn['wkts']} ({self.name(striker)}, {self.overs_str(inn['balls'])})")
        self.part_runs = self.part_balls = 0
        ev = [{"type": "wicket", "batter": striker, "bowler": bowler, "how": how,
               "text": f"**{self.name(striker)}** {how}  {bs['r']} ({bs['b']})"}]
        if bw["wkts"] == 5:
            ev.append({"type": "five_fer", "bowler": bowler, "team": self.team[bowl_side],
                       "text": f"Five wickets for **{bname}**!"})
        nxt = self._next_batters(1)
        if not nxt:
            self.striker = None
            return ev + self._close_innings("all out")
        self.striker = nxt[0]
        self._bat_in(self.striker)
        ev.append({"type": "new_batter", "batter": self.striker, "text": f"**{self.name(self.striker)}** walks in."})
        return ev

    def _end_over(self, rng) -> list[dict]:
        ev = []
        inn = self.inn
        bw = inn["bowl_stats"][self.bowler]
        if self.over_runs == 0:
            bw["maidens"] += 1
        idx = self.inn_over() - 1
        last = self.bowler_last_over.get(self.bowler)
        self.spell[self.bowler] = self.spell.get(self.bowler, 0) + 1 if last is not None and idx - last <= 2 else 1
        self.bowler_last_over[self.bowler] = idx
        ev.append({"type": "over", "text": f"End of over {self.inn_over()}: {self.tname(inn['bat'])} "
                                           f"{inn['runs']}/{inn['wkts']}", "runs": self.over_runs})
        boundaries = self.over_boundaries
        self.last_bowler, self.bowler = self.bowler, None
        self.striker, self.non_striker = self.non_striker, self.striker
        self.over_balls = self.over_runs = self.over_boundaries = 0

        if inn["balls"] and inn["balls"] % (6 * T.NEW_BALL_OVERS) == 0:
            self.new_ball_over = self.inn_over()
            ev.append({"type": "new_ball", "text": "The new ball is taken."})

        ev += self._sledge_check(boundaries, rng)
        return ev + self._session_check()

    def _session_check(self) -> list[dict]:
        """Lunch / Tea / Stumps, by balls bowled today (runs at the end of an over or an innings)."""
        if self.status != "live" or self.over_balls:
            return []
        if self.day_balls >= T.OVERS_PER_DAY * 6:
            return self._end_day()
        for name, at in (("lunch", T.LUNCH_AFTER), ("tea", T.TEA_AFTER)):
            if name not in self.sessions_done and self.day_balls >= at * 6:
                self.sessions_done.append(name)
                return [{"type": name, "text": f"**{name.title()}, Day {self.day}**. {self._score_line()}"}]
        return []

    def _end_day(self) -> list[dict]:
        if self.day >= T.DAYS:
            return self._set_result("draw", None, "Match drawn")
        ev = [{"type": "stumps", "day": self.day, "text": f"**Stumps, Day {self.day}**. {self._score_line()}"}]
        self.day += 1
        self.day_balls = 0
        self.sessions_done = []
        self.sledge_day = {"A": 0, "B": 0}
        self.umpire_warned = {"A": False, "B": False}
        self.status = "stumps"
        return ev

    def _score_line(self) -> str:
        inn = self.inn
        txt = f"{self.tname(inn['bat'])} {inn['runs']}/{inn['wkts']} ({self.overs_str(inn['balls'])} ov)"
        tgt = self.target()
        if tgt:
            txt += f", need {max(0, tgt - inn['runs'])} more"
        elif len(self.innings) >= 2:
            lead = self.team_total(inn["bat"]) - self.team_total(self.other(inn["bat"]))
            txt += f", lead by {lead}" if lead > 0 else (f", trail by {-lead}" if lead < 0 else ", scores level")
        return txt

    # ── innings end, follow-on, result ───────────────────────────────────────
    def declare(self) -> list[dict]:
        if self.status != "live" or len(self.innings) == 4 or self.pending:
            return []
        self.inn["declared"] = True
        ev = [{"type": "declared", "team": self.team[self.inn["bat"]],
               "text": f"**{self.tname(self.inn['bat'])} declare** at {self.inn['runs']}/{self.inn['wkts']}"}]
        return ev + self._close_innings("declared")

    def _close_innings(self, reason: str) -> list[dict]:
        n, inn = len(self.innings), self.inn
        bat, bowl = inn["bat"], self.other(inn["bat"])
        self.bowler = None
        self.over_balls = self.over_runs = self.over_boundaries = 0
        self.sledge_window = None
        ev = [{"type": "innings_end", "reason": reason, "text": f"{self.tname(bat)} "
              f"{inn['runs']}/{inn['wkts']}{' d' if inn['declared'] else ''} ({self.overs_str(inn['balls'])} ov)"}]
        if n == 1:
            return ev + self._open_innings(bowl)
        if n == 2:
            lead = self.team_total(self.first_side) - self.team_total(self.other(self.first_side))
            if lead >= T.FOLLOW_ON_LEAD:
                self.pending = {"type": "follow_on", "side": self.first_side}
                return ev + [{"type": "follow_on_choice", "side": self.first_side, "lead": lead,
                              "text": f"{self.tname(self.first_side)} lead by **{lead}**. Enforce the follow-on?"}]
            return ev + self._open_innings(self.first_side)
        if n == 3:
            x, y = bat, bowl
            diff = self.team_total(y) - self.team_total(x)
            if diff > 0:
                return ev + self._set_result("win", y, f"{self.tname(y)} won by an innings and {diff} runs")
            return ev + self._open_innings(y)
        # n == 4: the chasing side is all out
        diff = self.team_total(bowl) - self.team_total(bat)
        if diff == 0:
            return ev + self._set_result("tie", None, "Match tied")
        return ev + self._set_result("win", bowl, f"{self.tname(bowl)} won by {diff} runs")

    def decide_follow_on(self, enforce: bool) -> list[dict]:
        if not self.pending or self.pending["type"] != "follow_on":
            return []
        side = self.pending["side"]
        self.pending = None
        if enforce:
            self.follow_on = True
            return [{"type": "follow_on", "text": f"**Follow-on enforced!** {self.tname(self.other(side))} bat again."}] \
                + self._open_innings(self.other(side))
        return self._open_innings(side)

    def _chase_done(self) -> bool:
        tgt = self.target()
        return tgt is not None and self.inn["runs"] >= tgt

    def _finish_chase_win(self) -> list[dict]:
        bat = self.inn["bat"]
        left = 10 - self.inn["wkts"]
        return self._set_result("win", bat, f"{self.tname(bat)} won by {max(1, left)} wickets")

    def _set_result(self, kind: str, winner: str | None, text: str) -> list[dict]:
        self.status = "done"
        self.result = {"type": kind, "winner": winner, "text": text}
        return [{"type": "result", "kind": kind, "winner": winner, "text": text,
                 "team": self.team[winner] if winner else None}]

    def forfeit(self, loser: str, reason: str = "forfeit") -> list[dict]:
        winner = self.other(loser)
        self.status = "done"
        self.result = {"type": "forfeit", "winner": winner, "loser": loser, "day": self.day,
                       "text": f"{self.tname(winner)} won, {self.tname(loser)} forfeited"}
        return [{"type": "result", "kind": "forfeit", "winner": winner, "text": self.result["text"],
                 "team": self.team[winner]}]

    def abandon(self) -> list[dict]:
        self.status = "done"
        self.result = {"type": "abandoned", "winner": None, "text": "Match abandoned"}
        return [{"type": "result", "kind": "abandoned", "winner": None, "text": "Match abandoned", "team": None}]

    # ── injuries and impact players ──────────────────────────────────────────
    def _check_injury(self, rng) -> list[dict]:
        for side in "AB":
            if self.injury_off[side] or self.injured[side] or self.total_balls < self.injury_at[side]:
                continue
            busy = {self.striker, self.non_striker, self.bowler}
            pool = [k for k in self.xi[side] if k not in busy]
            if not pool:
                continue
            key = rng.choice(pool)
            self.injured[side] = key
            self.injury_off[side] = True
            ev = [{"type": "injury", "side": side, "player": key, "team": self.team[side],
                   "text": f"Injury! **{self.name(key)}** ({self.tname(side)}) is out of the match."}]
            if self.impact_left[side] and self.impact_uses[side] < T.IMPACT_USES:
                self.pending = {"type": "injury", "side": side}
            return ev
        return []

    def impact_options(self, side: str) -> list[str]:
        if self.impact_uses[side] >= T.IMPACT_USES:
            return []
        return list(self.impact_left[side])

    def impact_out_options(self, side: str) -> list[str]:
        busy = {self.striker, self.non_striker, self.bowler}
        return [k for k in self.xi[side] if k not in busy and k != self.injured[side]]

    def use_impact(self, side: str, out_key: str | None, in_key: str) -> list[dict]:
        """out_key None = replace the injured player (answer to an injury)."""
        if in_key not in self.impact_options(side):
            return []
        injury_swap = out_key is None
        if injury_swap:
            out_key = self.injured[side]
            if not out_key or out_key not in self.xi[side]:
                return []
        elif out_key not in self.impact_out_options(side):
            return []
        idx = self.xi[side].index(out_key)
        self.xi[side][idx] = in_key
        self.impact_left[side].remove(in_key)
        self.impact_uses[side] += 1
        if injury_swap:
            self.injured[side] = None
            if self.pending and self.pending.get("type") == "injury" and self.pending["side"] == side:
                self.pending = None
        else:
            self.injury_off[side] = True         # used early: this team gets no injury
        for inn in self.innings:                 # the newcomer takes over the batting slot as it was
            if out_key in inn["used"] and in_key not in inn["used"]:
                inn["used"].append(in_key)
        return [{"type": "impact", "side": side, "team": self.team[side], "in": in_key, "out": out_key,
                 "text": f"Impact Player: **{self.name(in_key)}** comes in for {self.name(out_key)}."}]

    def skip_injury_swap(self, side: str) -> None:
        if self.pending and self.pending.get("type") == "injury" and self.pending["side"] == side:
            self.pending = None

    # ── sledging ─────────────────────────────────────────────────────────────
    def _sledge_check(self, boundaries: int, rng) -> list[dict]:
        overs = self.total_balls // 6
        if self.status != "live" or overs < self.next_sledge:
            return []
        self.next_sledge = overs + rng.randint(*T.SLEDGE_GAP_OVERS)
        bat, bowl = self.inn["bat"], self.bowling_side()
        st = self.inn["bat_stats"].get(self.striker or "", {})
        if boundaries >= 2:
            kind, by = "sledge_batting", bat                       # batter is on top, he gives it back
        elif st.get("r", 0) >= 25 or self.part_runs >= 40:
            kind, by = rng.choice(["sledge_bowling", "sledge_keeping", "sledge_fielding"]), bowl
        elif self.dot_run >= 10:
            kind, by = "sledge_keeping", bowl
        elif rng.random() < 0.3:
            kind, by = "sledge_batting", bat
        else:
            kind, by = rng.choice(["sledge_bowling", "sledge_keeping", "sledge_fielding"]), bowl
        lines_key = "day5" if (self.day == 5 and by == bowl and rng.random() < 0.4) else kind
        ev = [self._sledge_event(kind, by, rng, lines_key)]
        self.sledge_window = {"by": by, "balls": T.SLEDGE_WINDOW_BALLS}
        self.sledge_day[by] += 1
        if self.sledge_day[by] >= T.UMPIRE_WARNING_AT and not self.umpire_warned[by]:
            self.umpire_warned[by] = True
            ev.append({"type": "umpire", "text": rng.choice(T.UMPIRE_WARNING_LINES)})
        return ev

    def _line(self, key: str, rng) -> str:
        pool = T.SLEDGES[key]
        used = self.sledge_used.setdefault(key, [])
        free = [i for i in range(len(pool)) if i not in used] or list(range(len(pool)))
        if len(free) == len(pool):
            used.clear()
        i = rng.choice(free)
        used.append(i)
        return pool[i]

    def _sledge_event(self, kind: str, by: str, rng, lines_key: str | None = None) -> dict:
        team = self.team[by]
        line = self._line(lines_key or kind, rng)
        if kind in ("reply", "sendoff"):
            gif = True
            label = None
        else:
            self.sledge_count += 1
            gif = self.sledge_count % T.SLEDGE_GIF_EVERY == 1     # 1st, 4th, 7th ...
            label = f"{T.TEAMS[team]['name']} {T.ROLE_LABEL.get(kind, 'fielder')}"
        who = {"sledge_bowling": f"{self.name(self.bowler or self.last_bowler)} is bowling",
               "sledge_keeping": f"{self.name(T.TEAMS[team]['keeper'])} behind the stumps",
               "sledge_fielding": "the slips are chatting",
               "sledge_batting": f"{self.name(self.striker)} has a word"}.get(kind)
        return {"type": "sledge" if kind.startswith("sledge") else kind, "kind": kind, "team": team, "label": label,
                "line": line, "context": who, "gif": f"{team}_{kind}" if gif else None}

    # ── scorecard ────────────────────────────────────────────────────────────
    def innings_summary(self) -> list[str]:
        out = []
        count = {"A": 0, "B": 0}
        for inn in self.innings:
            count[inn["bat"]] += 1
            out.append(f"{T.TEAMS[self.team[inn['bat']]]['short']} {_ord(count[inn['bat']])}: "
                       f"**{inn['runs']}/{inn['wkts']}{'d' if inn['declared'] else ''}** "
                       f"({self.overs_str(inn['balls'])} ov){' f/o' if inn['follow_on'] else ''}")
        return out

    def batting_card(self, inn: dict | None = None) -> list[str]:
        inn = inn or self.inn
        rows = []
        for k in inn["used"]:
            s = inn["bat_stats"].get(k)
            if not s:
                continue
            star = "*" if not s["out"] else ""
            mark = " 🏏" if k in (self.striker, self.non_striker) and inn is self.inn and not s["out"] else ""
            rows.append(f"{self.name(k)}{mark}: {s['r']}{star} ({s['b']}) {s['out'] or 'not out'}")
        return rows

    def bowling_card(self, inn: dict | None = None) -> list[str]:
        inn = inn or self.inn
        return [f"{self.name(k)}: {self.overs_str(s['balls'])}-{s['maidens']}-{s['runs']}-{s['wkts']}"
                for k, s in inn["bowl_stats"].items()]

    def player_match_stats(self) -> dict[str, dict]:
        """Per player totals for this Test (for the all-time Test stats)."""
        out: dict[str, dict] = {}
        for side in "AB":
            for k in set(self.xi[side]) | {k for inn in self.innings for k in inn["used"] if self.p(k).get("team") == self.team[side]}:
                out.setdefault(k, {"runs": 0, "balls": 0, "outs": 0, "inns": 0, "hs": 0, "100": 0, "50": 0,
                                   "4": 0, "6": 0, "wkts": 0, "conceded": 0, "bballs": 0, "5w": 0, "best": 0})
        for inn in self.innings:
            for k, s in inn["bat_stats"].items():
                o = out.setdefault(k, {"runs": 0, "balls": 0, "outs": 0, "inns": 0, "hs": 0, "100": 0, "50": 0,
                                       "4": 0, "6": 0, "wkts": 0, "conceded": 0, "bballs": 0, "5w": 0, "best": 0})
                o["runs"] += s["r"]
                o["balls"] += s["b"]
                o["inns"] += 1
                o["outs"] += 1 if s["out"] else 0
                o["hs"] = max(o["hs"], s["r"])
                o["4"] += s["4"]
                o["6"] += s["6"]
                if s["r"] >= 100:
                    o["100"] += 1
                elif s["r"] >= 50:
                    o["50"] += 1
            for k, s in inn["bowl_stats"].items():
                o = out.setdefault(k, {"runs": 0, "balls": 0, "outs": 0, "inns": 0, "hs": 0, "100": 0, "50": 0,
                                       "4": 0, "6": 0, "wkts": 0, "conceded": 0, "bballs": 0, "5w": 0, "best": 0})
                o["wkts"] += s["wkts"]
                o["conceded"] += s["runs"]
                o["bballs"] += s["balls"]
                o["best"] = max(o["best"], s["wkts"])
                if s["wkts"] >= 5:
                    o["5w"] += 1
        return out
