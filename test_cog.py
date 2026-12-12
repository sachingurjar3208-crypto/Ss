"""Test match mode (India vs Australia, fixed teams, 5 days x 40 overs).

Start:   rcmp test @user [india|australia]      (or: rctest @user [team])
Play:    one live message per ball. The bowling player picks a delivery, the batting player
         a shot, at the same time (hidden from each other). Auto Over plays the rest of the
         over for that side. Declare, Impact Player and Scorecard on the same message.
Breaks:  Lunch / Tea banners. At Stumps both press "Ready for Day N" (now, or later with
         `rctest resume`). Nobody presses for 10 min mid-play -> the match pauses.
Rules:   a ready call left unanswered for 24 h -> the absent player forfeits.
         Nobody comes back for 72 h -> abandoned, no rewards.
Other:   rctest score · rctest forfeit · rctest stats [player] · rctest teams
GIFs:    test_gifs/<name>.gif (see test_data.TEAM_GIFS / COMMON_GIFS). Missing file = text.
"""
from __future__ import annotations

import asyncio
import json
import random
import time
from pathlib import Path
from typing import Optional

import discord
from discord.ext import commands, tasks

import economy
import test_data as T
import test_logic as L

GIF_DIR = Path(__file__).resolve().parent / "test_gifs"
COLOR = 0xB22222                         # red ball


def _esc(t: str) -> str:
    return discord.utils.escape_markdown(t or "")


def _gif(name: str | None) -> discord.File | None:
    if not name:
        return None
    for ext in (".gif", ".mp4", ".webp", ".png"):
        f = GIF_DIR / f"{name}{ext}"
        if f.is_file():
            return discord.File(str(f), filename=f"{name}{ext}")
    return None


# ── storage ──────────────────────────────────────────────────────────────────
def _init_db() -> None:
    with economy._tx() as c:
        c.execute("CREATE TABLE IF NOT EXISTS test_matches ("
                  "id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, channel_id INTEGER, "
                  "a_uid INTEGER, b_uid INTEGER, state TEXT, status TEXT, updated REAL, "
                  "paused_at REAL, ready_call REAL, ready_by TEXT, created REAL)")
        c.execute("CREATE TABLE IF NOT EXISTS test_rewards (user_id INTEGER, opp_id INTEGER, ts REAL)")
        c.execute("CREATE TABLE IF NOT EXISTS test_records (user_id INTEGER PRIMARY KEY, played INTEGER DEFAULT 0, "
                  "won INTEGER DEFAULT 0, drawn INTEGER DEFAULT 0, lost INTEGER DEFAULT 0)")
        c.execute("CREATE TABLE IF NOT EXISTS test_stats (player_key TEXT PRIMARY KEY, matches INTEGER DEFAULT 0, "
                  "inns INTEGER DEFAULT 0, runs INTEGER DEFAULT 0, balls INTEGER DEFAULT 0, outs INTEGER DEFAULT 0, "
                  "hs INTEGER DEFAULT 0, hundreds INTEGER DEFAULT 0, fifties INTEGER DEFAULT 0, fours INTEGER DEFAULT 0, "
                  "sixes INTEGER DEFAULT 0, wkts INTEGER DEFAULT 0, conceded INTEGER DEFAULT 0, bballs INTEGER DEFAULT 0, "
                  "fivefers INTEGER DEFAULT 0, best INTEGER DEFAULT 0)")
        # a restart cuts off whatever was being played: those matches wait for `rctest resume`
        c.execute("UPDATE test_matches SET status = 'paused', paused_at = ? WHERE status IN ('live', 'toss', 'stumps')",
                  (time.time(),))


def _save(mid: int, m: L.TestMatch, status: str, channel_id: int | None = None) -> None:
    with economy._tx() as c:
        c.execute("UPDATE test_matches SET state = ?, status = ?, updated = ?" +
                  (", channel_id = ?" if channel_id else "") + " WHERE id = ? AND status != 'done'",
                  (json.dumps(m.to_dict()), status, time.time(), *([channel_id] if channel_id else []), mid))


def _row(mid: int):
    c = economy._conn()
    try:
        return c.execute("SELECT id, guild_id, channel_id, a_uid, b_uid, state, status, paused_at, ready_call, ready_by "
                         "FROM test_matches WHERE id = ?", (mid,)).fetchone()
    finally:
        c.close()


def _open_match_of(uid: int):
    c = economy._conn()
    try:
        return c.execute("SELECT id, guild_id, channel_id, a_uid, b_uid, state, status, paused_at, ready_call, ready_by "
                         "FROM test_matches WHERE status != 'done' AND (a_uid = ? OR b_uid = ?) "
                         "ORDER BY id DESC LIMIT 1", (uid, uid)).fetchone()
    finally:
        c.close()


def _matches_played(uid: int) -> int:
    try:
        import match_records
        return int(match_records.get_totals(uid)[0])
    except Exception:
        return 0


def _reward_allowed(c, uid: int, opp: int) -> bool:
    since = time.time() - T.REWARD_WEEK_SECONDS
    if c.execute("SELECT 1 FROM test_rewards WHERE user_id = ? AND ts > ?", (uid, since)).fetchone():
        return False
    return not c.execute("SELECT 1 FROM test_rewards WHERE user_id = ? AND opp_id = ? AND ts > ?",
                         (uid, opp, since)).fetchone()


def _settle(m: L.TestMatch) -> list[str]:
    """Rewards, records and all-time stats once a Test is over. Returns lines to post."""
    import ranked
    r = m.result or {}
    kind, win = r.get("type"), r.get("winner")
    if kind == "abandoned":
        return ["Abandoned Tests give no rewards."]
    plan: dict[str, dict | None] = {"A": None, "B": None}
    if kind == "win" and win:
        plan[win] = T.REWARD_WIN
    elif kind in ("draw", "tie"):
        plan = {"A": T.REWARD_DRAW, "B": T.REWARD_DRAW}
    elif kind == "forfeit" and win:
        day = int(r.get("day", 1))
        plan[win] = None if day <= 1 else (T.REWARD_FORFEIT_HALF if day <= 3 else T.REWARD_WIN)
    lines = []
    idx: list = []
    with economy._tx() as c:
        for side in "AB":
            uid, opp = m.uid[side], m.uid[m.other(side)]
            res = "won" if win == side else ("lost" if win else "drawn")
            c.execute("INSERT INTO test_records (user_id) VALUES (?) ON CONFLICT(user_id) DO NOTHING", (uid,))
            c.execute(f"UPDATE test_records SET played = played + 1, {res} = {res} + 1 WHERE user_id = ?", (uid,))
            spec = plan[side]
            if not spec:
                if kind == "forfeit" and win == side:
                    lines.append(f"<@{uid}>: the opponent left on Day 1, so there is no reward.")
                continue
            if not _reward_allowed(c, uid, opp):
                lines.append(f"<@{uid}>: weekly Test reward already claimed (1 per week, 1 per opponent per week).")
                continue
            got, _ = ranked._grant_bundle(c, uid, spec, "Test match", idx)
            c.execute("INSERT INTO test_rewards (user_id, opp_id, ts) VALUES (?, ?, ?)", (uid, opp, time.time()))
            lines.append(f"<@{uid}> gets: " + ", ".join(got))
        if not (kind == "forfeit" and int(r.get("day", 1)) <= 1):
            for key, s in m.player_match_stats().items():
                c.execute("INSERT INTO test_stats (player_key) VALUES (?) ON CONFLICT(player_key) DO NOTHING", (key,))
                c.execute("UPDATE test_stats SET matches = matches + 1, inns = inns + ?, runs = runs + ?, balls = balls + ?, "
                          "outs = outs + ?, hs = MAX(hs, ?), hundreds = hundreds + ?, fifties = fifties + ?, "
                          "fours = fours + ?, sixes = sixes + ?, wkts = wkts + ?, conceded = conceded + ?, "
                          "bballs = bballs + ?, fivefers = fivefers + ?, best = MAX(best, ?) WHERE player_key = ?",
                          (s["inns"], s["runs"], s["balls"], s["outs"], s["hs"], s["100"], s["50"], s["4"], s["6"],
                           s["wkts"], s["conceded"], s["bballs"], s["5w"], s["best"], key))
    return lines


# ── views ────────────────────────────────────────────────────────────────────
class _OwnerView(discord.ui.View):
    def __init__(self, owners: set[int], timeout: float):
        super().__init__(timeout=timeout)
        self.owners = owners

    async def interaction_check(self, it: discord.Interaction) -> bool:
        if it.user.id not in self.owners:
            await it.response.send_message("❌ This isn't your match.", ephemeral=True)
            return False
        return True


class ChoiceView(_OwnerView):
    """A few buttons for one player; .value is the label pressed (None on timeout)."""
    def __init__(self, owner: int, labels: list[str], timeout: float = 120):
        super().__init__({owner}, timeout)
        self.value = None
        for lab in labels:
            b = discord.ui.Button(label=lab[:80], style=discord.ButtonStyle.primary)
            b.callback = self._make(lab)
            self.add_item(b)

    def _make(self, lab):
        async def cb(it: discord.Interaction):
            self.value = lab
            self.stop()
            await it.response.edit_message(view=None)
        return cb


class InviteView(discord.ui.View):
    def __init__(self, opponent_id: int):
        super().__init__(timeout=90)
        self.opponent_id = opponent_id
        self.accepted = None

    async def interaction_check(self, it: discord.Interaction) -> bool:
        if it.user.id != self.opponent_id:
            await it.response.send_message("❌ Only the challenged player can answer.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Accept Test", style=discord.ButtonStyle.success)
    async def accept(self, it: discord.Interaction, _):
        self.accepted = True
        self.stop()
        await it.response.edit_message(view=None)

    @discord.ui.button(label="Decline", style=discord.ButtonStyle.danger)
    async def decline(self, it: discord.Interaction, _):
        self.accepted = False
        self.stop()
        await it.response.edit_message(view=None)


class ReadyView(_OwnerView):
    def __init__(self, runner: "Runner", day: int, already: set[int] | None = None):
        super().__init__({runner.m.uid["A"], runner.m.uid["B"]}, T.PAUSE_AFTER_SECONDS)
        self.runner = runner
        self.ready: set[int] = set(already or ())
        self.done = asyncio.Event()
        self.button = discord.ui.Button(label=f"Ready for Day {day}", style=discord.ButtonStyle.success)
        self.button.callback = self._press
        self.add_item(self.button)

    async def _press(self, it: discord.Interaction):
        self.ready.add(it.user.id)
        _set_ready(self.runner.mid, self.ready)
        if self.ready >= self.owners:
            self.stop()
            self.done.set()
            await it.response.edit_message(content="Both players are ready. Play!", view=None)
        else:
            await it.response.send_message("✅ You're ready. Waiting for the other player.", ephemeral=True)

    async def on_timeout(self):
        self.done.set()


def _set_ready(mid: int, ready: set[int]) -> None:
    with economy._tx() as c:
        c.execute("UPDATE test_matches SET ready_by = ?, ready_call = COALESCE(ready_call, ?) WHERE id = ?",
                  (",".join(str(u) for u in ready), time.time(), mid))


class BallView(_OwnerView):
    """Delivery buttons (bowling player), shot buttons (batting player) and the control row."""
    def __init__(self, runner: "Runner"):
        m = runner.m
        super().__init__({m.uid["A"], m.uid["B"]}, T.PAUSE_AFTER_SECONDS)
        self.runner = runner
        self.bat_uid, self.bowl_uid = m.uid[m.batting_side()], m.uid[m.bowling_side()]
        for i, d in enumerate(L.deliveries_for(m.p(m.bowler)["bowling_type"])):
            self._btn(d, discord.ButtonStyle.danger, 0 if i < 4 else 1, self._deliv(d))
        for i, s in enumerate(L.SHOTS):
            self._btn(s, discord.ButtonStyle.primary, 2 if i < 5 else 3, self._shot(s))
        self._btn("Auto Over (bowl)", discord.ButtonStyle.secondary, 4, self._auto("bowl"))
        self._btn("Auto Over (bat)", discord.ButtonStyle.secondary, 4, self._auto("bat"))
        if len(m.innings) < 4:
            self._btn("Declare", discord.ButtonStyle.secondary, 4, self._declare)
        self._btn("Impact", discord.ButtonStyle.secondary, 4, self._impact)
        self._btn("Scorecard", discord.ButtonStyle.secondary, 4, self._card)

    def _btn(self, label, style, row, cb):
        b = discord.ui.Button(label=label, style=style, row=row)
        b.callback = cb
        self.add_item(b)

    def _deliv(self, d):
        async def cb(it: discord.Interaction):
            if it.user.id != self.bowl_uid:
                return await it.response.send_message("❌ You're batting. Pick a shot.", ephemeral=True)
            self.runner.pick["bowl"] = d
            await it.response.send_message(f"🔒 Delivery locked: **{d}**", ephemeral=True)
            await self.runner.maybe_resolve()
        return cb

    def _shot(self, s):
        async def cb(it: discord.Interaction):
            if it.user.id != self.bat_uid:
                return await it.response.send_message("❌ You're bowling. Pick a delivery.", ephemeral=True)
            self.runner.pick["bat"] = s
            await it.response.send_message(f"🔒 Shot locked: **{s}**", ephemeral=True)
            await self.runner.maybe_resolve()
        return cb

    def _auto(self, role):
        async def cb(it: discord.Interaction):
            if it.user.id != (self.bowl_uid if role == "bowl" else self.bat_uid):
                return await it.response.send_message("❌ That button is for the other player.", ephemeral=True)
            self.runner.auto[role] = True
            await it.response.send_message("⏩ Auto for the rest of this over.", ephemeral=True)
            await self.runner.maybe_resolve()
        return cb

    async def _declare(self, it: discord.Interaction):
        if it.user.id != self.bat_uid:
            return await it.response.send_message("❌ Only the batting side can declare.", ephemeral=True)
        v = ChoiceView(it.user.id, ["Yes, declare"], 30)
        await it.response.send_message("Declare the innings now?", view=v, ephemeral=True)
        await v.wait()
        if v.value:
            await self.runner.do(lambda: self.runner.m.declare())

    async def _impact(self, it: discord.Interaction):
        m = self.runner.m
        side = "A" if it.user.id == m.uid["A"] else "B"
        ins = m.impact_options(side)
        if not ins:
            return await it.response.send_message("❌ No Impact Player left.", ephemeral=True)
        outs = m.impact_out_options(side)
        v = ImpactView(it.user.id, m, side, outs, ins)
        await it.response.send_message("Pick who goes out and who comes in. After this your team "
                                       "can't get an injury.", view=v, ephemeral=True)
        await v.wait()
        if v.out_key and v.in_key:
            await self.runner.do(lambda: m.use_impact(side, v.out_key, v.in_key))

    async def _card(self, it: discord.Interaction):
        await it.response.send_message(embed=self.runner.scorecard_embed(), ephemeral=True)

    async def on_timeout(self):
        await self.runner.pause_for_absence()


class ImpactView(_OwnerView):
    def __init__(self, owner, m: L.TestMatch, side, outs, ins):
        super().__init__({owner}, 60)
        self.out_key = self.in_key = None
        o = discord.ui.Select(placeholder="Player going out", options=[
            discord.SelectOption(label=m.name(k), value=k) for k in outs[:25]])
        i = discord.ui.Select(placeholder="Impact Player coming in", options=[
            discord.SelectOption(label=m.name(k), value=k, description=f"Bat {m.p(k)['bat']} · Bowl {m.p(k)['bowl']}")
            for k in ins])
        o.callback = self._o
        i.callback = self._i
        self.add_item(o)
        self.add_item(i)
        self.o, self.i = o, i

    async def _o(self, it):
        self.out_key = self.o.values[0]
        await self._maybe(it)

    async def _i(self, it):
        self.in_key = self.i.values[0]
        await self._maybe(it)

    async def _maybe(self, it):
        if self.out_key and self.in_key:
            self.stop()
            await it.response.edit_message(content="✅ Impact Player used.", view=None)
        else:
            await it.response.defer()


class BowlerView(_OwnerView):
    def __init__(self, owner, m: L.TestMatch):
        super().__init__({owner}, 90)
        self.value = None
        opts = []
        for k in m.available_bowlers()[:25]:
            s = m.inn["bowl_stats"].get(k, {"balls": 0, "runs": 0, "wkts": 0, "maidens": 0})
            opts.append(discord.SelectOption(label=m.name(k), value=k,
                        description=f"{m.p(k)['bowling_type']} · Bowl {m.p(k)['bowl']} · "
                                    f"{m.overs_str(s['balls'])}-{s['maidens']}-{s['runs']}-{s['wkts']}"))
        sel = discord.ui.Select(placeholder="Pick the bowler for this over", options=opts)
        sel.callback = self._pick
        self.add_item(sel)
        self.sel = sel
        b = discord.ui.Button(label="Auto pick", style=discord.ButtonStyle.secondary)
        b.callback = self._auto
        self.add_item(b)

    async def _pick(self, it):
        self.value = self.sel.values[0]
        self.stop()
        await it.response.edit_message(view=None)

    async def _auto(self, it):
        self.value = "__auto__"
        self.stop()
        await it.response.edit_message(view=None)


# ── one running match ────────────────────────────────────────────────────────
class Runner:
    def __init__(self, cog: "TestCog", mid: int, m: L.TestMatch, channel):
        self.cog, self.mid, self.m, self.channel = cog, mid, m, channel
        self.msg: discord.Message | None = None
        self.view: BallView | None = None
        self.pick = {"bat": None, "bowl": None}
        self.auto = {"bat": False, "bowl": False}
        self.lock = asyncio.Lock()
        self.stopped = False
        self.task: asyncio.Task | None = None

    # main loop: everything that is not "waiting for two picks"
    async def run(self):
        try:
            while not self.stopped:
                m = self.m
                if m.status == "done":
                    await self.finish()
                    return
                if m.status == "stumps":
                    _save(self.mid, m, "stumps")
                    if not await self.ready_gate(m.day):
                        return
                    m.status = "live"
                    await self.day_start()
                    continue
                if m.pending:
                    await self.handle_pending()
                    continue
                if m.needs_bowler():
                    await self.choose_bowler()
                    continue
                # a ball
                self.pick = {"bat": None, "bowl": None}
                if self.auto["bowl"] and self.auto["bat"]:
                    await asyncio.sleep(T.AUTO_BALL_DELAY)
                    await self.resolve()
                    await self.update_live(view=None)
                    continue
                await self.show_ball_view()
                return                    # BallView callbacks take it from here
        except Exception as e:
            print(f"[test] runner {self.mid} crashed: {type(e).__name__}: {e}")
            _save(self.mid, self.m, "paused")
            try:
                await self.channel.send("⚠️ Something went wrong. The match is saved: use `rctest resume`.")
            except Exception:
                pass
            self.cog.runners.pop(self.mid, None)

    def kick(self):
        self.task = asyncio.create_task(self.run())

    async def show_ball_view(self):
        if self.view:
            self.view.stop()
        self.view = BallView(self)
        if self.auto["bowl"]:
            self.pick["bowl"] = self.m.auto_delivery()
        await self.update_live(view=self.view)

    async def maybe_resolve(self):
        """Called after every pick / auto press: plays the ball once both sides are set."""
        m = self.m
        if self.auto["bowl"] and not self.pick["bowl"]:
            self.pick["bowl"] = m.auto_delivery()
        if self.auto["bat"] and not self.pick["bat"] and self.pick["bowl"]:
            self.pick["bat"] = m.auto_shot(self.pick["bowl"])
        if self.pick["bat"] and self.pick["bowl"]:
            if await self.resolve():
                self.kick()

    async def resolve(self) -> bool:
        """Play one ball from the current picks. True if a ball was played."""
        async with self.lock:
            m = self.m
            if self.stopped or m.status != "live" or m.pending or not m.bowler:
                return False
            if not (self.pick["bowl"] or self.auto["bowl"]) or not (self.pick["bat"] or self.auto["bat"]):
                return False
            d = self.pick["bowl"] or m.auto_delivery()
            s = self.pick["bat"] or m.auto_shot(d)
            self.pick = {"bat": None, "bowl": None}
            over_before, inn_before = m.inn["balls"] // 6, len(m.innings)
            ev = m.play_ball(d, s)
            if m.status != "live" or len(m.innings) != inn_before or m.inn["balls"] // 6 != over_before:
                self.auto = {"bat": False, "bowl": False}          # Auto Over ends with the over
            if self.view:
                self.view.stop()
                self.view = None
            _save(self.mid, m, m.status)
            await self.post_events(ev)
            return True

    async def do(self, fn):
        """Run a state change (declare, impact) from a button and carry on."""
        async with self.lock:
            ev = fn()
            _save(self.mid, self.m, self.m.status)
            await self.post_events(ev)
        if self.view:
            self.view.stop()
            self.view = None
        self.auto = {"bat": False, "bowl": False}
        self.kick()

    # ── pieces of the loop ──
    async def choose_bowler(self):
        m = self.m
        side = m.bowling_side()
        uid = m.uid[side]
        if self.auto["bowl"]:
            m.set_bowler(m.auto_bowler())
        else:
            v = BowlerView(uid, m)
            await self.update_live(view=None)
            msg = await self.channel.send(f"<@{uid}>, pick your bowler.", view=v)
            await v.wait()
            key = v.value if v.value and v.value != "__auto__" else m.auto_bowler()
            m.set_bowler(key)
            try:
                await msg.delete()
            except discord.HTTPException:
                pass
        if m.inn["balls"] < 12 and m.inn["bowl_stats"].get(m.bowler, {}).get("balls", 0) == 0:
            await self.send(f"**{_esc(m.name(m.bowler))}** to open the bowling for {m.tname(side)}.",
                            f"{m.team[side]}_bowling_intro")
        _save(self.mid, m, "live")

    async def handle_pending(self):
        m = self.m
        p = m.pending
        uid = m.uid[p["side"]]
        if p["type"] == "follow_on":
            v = ChoiceView(uid, ["Enforce follow-on", "Bat again"])
            await self.channel.send(f"<@{uid}>, your lead is big. Enforce the follow-on?", view=v)
            await v.wait()
            ev = m.decide_follow_on(v.value != "Bat again")
        else:
            ins = m.impact_options(p["side"])
            labels = [m.name(k) for k in ins] + ["Play with 10"]
            v = ChoiceView(uid, labels)
            await self.channel.send(f"<@{uid}>, bring in an Impact Player for **{_esc(m.name(m.injured[p['side']]))}**?",
                                    view=v)
            await v.wait()
            choice = v.value or labels[0]
            if choice == "Play with 10":
                m.skip_injury_swap(p["side"])
                ev = [{"type": "info", "text": f"{m.tname(p['side'])} carry on with 10 players."}]
            else:
                ev = m.use_impact(p["side"], None, ins[labels.index(choice)])
        _save(self.mid, m, m.status)
        await self.post_events(ev)

    async def ready_gate(self, day: int) -> bool:
        await self.update_live(view=None)
        row = _row(self.mid)
        already = {int(x) for x in (row[9] or "").split(",") if x} if row else set()
        v = ReadyView(self, day, already)
        await self.channel.send(f"<@{self.m.uid['A']}> <@{self.m.uid['B']}> Day {day} is next. "
                                f"Press when you're ready, now or later with `rctest resume`.", view=v)
        await v.done.wait()
        if v.ready >= v.owners:
            with economy._tx() as c:
                c.execute("UPDATE test_matches SET ready_by = NULL, ready_call = NULL, paused_at = NULL WHERE id = ?",
                          (self.mid,))
            return True
        _save(self.mid, self.m, "paused")
        with economy._tx() as c:
            c.execute("UPDATE test_matches SET paused_at = ? WHERE id = ?", (time.time(), self.mid))
        await self.channel.send("⏸️ Match paused. Come back with `rctest resume`. If one player calls it and the "
                                "other doesn't answer within 24 hours, the absent player forfeits.")
        self.cog.runners.pop(self.mid, None)
        return False

    async def day_start(self):
        m = self.m
        await self.send(f"**DAY {m.day}** {'(final day)' if m.day == T.DAYS else ''}\n{T.PITCH_TEXT.get(m.day, '')}",
                        "day_start")

    async def pause_for_absence(self):
        if self.stopped or self.m.status != "live":
            return
        self.stopped = True
        m = self.m
        waiting = []
        if not self.pick["bowl"] and not self.auto["bowl"]:
            waiting.append(m.uid[m.bowling_side()])
        if not self.pick["bat"] and not self.auto["bat"]:
            waiting.append(m.uid[m.batting_side()])
        _save(self.mid, m, "paused")
        with economy._tx() as c:
            c.execute("UPDATE test_matches SET paused_at = ? WHERE id = ?", (time.time(), self.mid))
        who = " ".join(f"<@{u}>" for u in waiting) or "Nobody"
        await self.update_live(view=None)
        await self.channel.send(f"⏸️ No answer for 10 minutes from {who}. The match is paused and saved.\n"
                                f"Continue with `rctest resume`. A resume call left unanswered for 24 hours "
                                f"means the absent player forfeits.")
        self.cog.runners.pop(self.mid, None)

    async def finish(self):
        self.stopped = True
        _save(self.mid, self.m, "done")
        lines = await asyncio.to_thread(_settle, self.m)
        await self.update_live(view=None)
        emb = self.scorecard_embed(final=True)
        await self.channel.send(embed=emb)
        if lines:
            await self.channel.send("\n".join(lines), allowed_mentions=discord.AllowedMentions(users=True))
        self.cog.runners.pop(self.mid, None)

    # ── output ──
    async def send(self, text: str, gif: str | None = None):
        f = _gif(gif)
        try:
            if f:
                await self.channel.send(text, file=f, allowed_mentions=discord.AllowedMentions.none())
            else:
                await self.channel.send(text, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            print(f"[test] send failed: {e}")

    async def post_events(self, events: list[dict]):
        m = self.m
        for e in events:
            t = e["type"]
            if t in ("ball", "over", "new_batter"):
                continue                  # shown in the live message
            if t == "wicket":
                await self.send(f"🔴 WICKET! {e['text']}")
            elif t in ("milestone", "five_fer"):
                await self.send(f"⭐ {e['text']}")
            elif t == "sledge":
                head = f"🗣️ *{_esc(e['context'] or '')}*\n" if e.get("context") else ""
                await self.send(f"{head}**{e['label']}:** \"{e['line']}\"", e.get("gif"))
            elif t in ("reply", "sendoff"):
                await self.send(f"🔥 {e['line']}", e.get("gif"))
            elif t == "umpire":
                await self.send(f"🧑‍⚖️ {e['text']}")
            elif t in ("lunch", "tea"):
                await self.send(f"☕ {e['text']}", "lunch_tea")
            elif t == "stumps":
                await self.send(f"🌇 {e['text']}", "stumps")
            elif t == "declared":
                await self.send(f"📣 {e['text']}", "declared")
            elif t == "innings_start":
                ops = " and ".join(f"**{_esc(m.name(k))}**" for k in e.get("openers", []) if k)
                await self.send(f"🏏 {e['text']}\n{ops} walk out to bat.", f"{e['team']}_batting_intro")
            elif t == "innings_end":
                await self.send(f"📋 Innings over: {e['text']}")
            elif t == "injury":
                await self.send(f"🚑 {e['text']}", f"{e['team']}_injury")
            elif t == "impact":
                await self.send(f"🔁 {e['text']}", f"{e['team']}_impact")
            elif t == "new_ball":
                await self.send(f"🔴 {e['text']}")
            elif t in ("follow_on", "info"):
                await self.send(e["text"])
            elif t == "result":
                gif = "drawn" if e["kind"] in ("draw", "tie") else ("victory" if e["kind"] in ("win", "forfeit") else None)
                await self.send(f"🏆 **{e['text']}**", gif)

    def live_embed(self) -> discord.Embed:
        m = self.m
        sess = "Session 1" if m.day_balls < T.LUNCH_AFTER * 6 else ("Session 2" if m.day_balls < T.TEA_AFTER * 6 else "Session 3")
        emb = discord.Embed(title=f"{T.TEAMS[m.team['A']]['name']} vs {T.TEAMS[m.team['B']]['name']} · Day {m.day} · {sess}",
                            color=COLOR)
        if m.innings:
            emb.description = "\n".join(m.innings_summary()) + f"\n\n**{m._score_line()}**"
            inn = m.inn
            crease = []
            for k in (m.striker, m.non_striker):
                if k and k in inn["bat_stats"]:
                    s = inn["bat_stats"][k]
                    crease.append(f"{'▶ ' if k == m.striker else ''}{m.name(k)} {s['r']} ({s['b']})")
            if crease:
                emb.add_field(name="At the crease", value="\n".join(crease), inline=True)
            if m.bowler:
                s = inn["bowl_stats"].get(m.bowler, {"balls": 0, "maidens": 0, "runs": 0, "wkts": 0})
                emb.add_field(name="Bowling", value=f"{m.name(m.bowler)} ({m.p(m.bowler)['bowling_type']})\n"
                              f"{m.overs_str(s['balls'])}-{s['maidens']}-{s['runs']}-{s['wkts']}", inline=True)
            if m.log:
                emb.add_field(name="Last balls", value="\n".join(m.log[-5:]), inline=False)
        if m.status == "live" and m.bowler and not m.pending:
            bat_u, bowl_u = m.uid[m.batting_side()], m.uid[m.bowling_side()]
            st = lambda role: "✅" if (self.pick[role] or self.auto[role]) else "⏳"
            emb.add_field(name="Waiting", value=f"{st('bowl')} <@{bowl_u}> delivery   {st('bat')} <@{bat_u}> shot",
                          inline=False)
        emb.set_footer(text=f"Overs left today: {T.OVERS_PER_DAY - m.day_balls // 6} · rctest score for the full card")
        return emb

    async def update_live(self, view=None):
        emb = self.live_embed()
        try:
            if self.msg:
                await self.msg.edit(embed=emb, view=view)
                return
        except discord.HTTPException:
            self.msg = None
        try:
            self.msg = await self.channel.send(embed=emb, view=view)
        except discord.HTTPException as e:
            print(f"[test] live message failed: {e}")

    def scorecard_embed(self, final: bool = False) -> discord.Embed:
        m = self.m
        emb = discord.Embed(title=("Final scorecard" if final else "Scorecard") +
                            f": {T.TEAMS[m.team['A']]['name']} vs {T.TEAMS[m.team['B']]['name']}", color=COLOR)
        emb.description = "\n".join(m.innings_summary()) or "Not started"
        if m.result:
            emb.description += f"\n\n🏆 **{m.result['text']}**"
        count = {"A": 0, "B": 0}
        for inn in m.innings[-2:] if not final else m.innings:
            count[inn["bat"]] += 1
            bat = "\n".join(m.batting_card(inn))[:1000] or "-"
            bowl = "\n".join(m.bowling_card(inn))[:1000] or "-"
            emb.add_field(name=f"{m.tname(inn['bat'])} batting", value=bat, inline=False)
            emb.add_field(name="Bowling", value=bowl, inline=False)
            if len(emb.fields) >= 8:
                break
        return emb


# ── the cog ──────────────────────────────────────────────────────────────────
class TestCog(commands.Cog, name="TestMatch"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.runners: dict[int, Runner] = {}
        _init_db()
        self.tick.start()

    def cog_unload(self):
        self.tick.cancel()

    # start ──────────────────────────────────────────────────────────────────
    async def challenge(self, ctx: commands.Context, opponent: discord.Member | None, team_word: str | None):
        me = ctx.author
        if opponent is None:
            return await ctx.send("❌ Use `rcmp test @user india` (or australia).")
        if opponent.bot or opponent.id == me.id:
            return await ctx.send("❌ Pick another player.")
        for u in (me, opponent):
            if not economy.user_exists(u.id):
                return await ctx.send(f"❌ **{_esc(u.display_name)}** hasn't debuted yet.")
            if _open_match_of(u.id):
                return await ctx.send(f"❌ **{_esc(u.display_name)}** already has a Test match going. "
                                      f"Finish it, or use `rctest resume`.")
            n = await asyncio.to_thread(_matches_played, u.id)
            if n < T.MIN_MATCHES_TO_PLAY:
                return await ctx.send(f"❌ Test matches unlock after **{T.MIN_MATCHES_TO_PLAY}** normal matches. "
                                      f"**{_esc(u.display_name)}** has played {n}.")
        mine = T.TEAM_ALIASES.get((team_word or "india").lower(), "india")
        theirs = "australia" if mine == "india" else "india"
        emb = discord.Embed(title="Test match challenge", color=COLOR, description=(
            f"**{_esc(me.display_name)}** ({T.TEAMS[mine]['name']}) challenges **{_esc(opponent.display_name)}** "
            f"({T.TEAMS[theirs]['name']}) to a **5-day Test**.\n\n"
            f"40 overs a day · Lunch, Tea and Stumps · declare, follow-on, Impact Players\n"
            f"Win: **5 Legendary Packs + 15 vouchers** · Draw: **2 Legendary Packs + 3 vouchers** each"))
        v = InviteView(opponent.id)
        await ctx.send(content=opponent.mention, embed=emb, view=v)
        await v.wait()
        if not v.accepted:
            return await ctx.send("Test challenge declined." if v.accepted is False else "Test challenge timed out.")
        if _open_match_of(me.id) or _open_match_of(opponent.id):
            return await ctx.send("❌ One of you started another Test meanwhile.")

        channel = ctx.channel
        try:
            if isinstance(ctx.channel, discord.TextChannel):
                channel = await ctx.channel.create_thread(
                    name=f"Test: {T.TEAMS[mine]['short']} vs {T.TEAMS[theirs]['short']}",
                    type=discord.ChannelType.public_thread, auto_archive_duration=1440)
                await ctx.send(f"🏏 The Test is on in {channel.mention}")
        except discord.HTTPException:
            channel = ctx.channel
        m = L.TestMatch(mine, theirs, me.id, opponent.id)
        with economy._tx() as c:
            cur = c.execute("INSERT INTO test_matches (guild_id, channel_id, a_uid, b_uid, state, status, updated, created) "
                            "VALUES (?, ?, ?, ?, ?, 'toss', ?, ?)",
                            (ctx.guild.id if ctx.guild else 0, channel.id, me.id, opponent.id,
                             json.dumps(m.to_dict()), time.time(), time.time()))
            mid = cur.lastrowid
        await channel.send(f"<@{me.id}> <@{opponent.id}>\n" + self.teams_text(m))
        toss = random.choice("AB")
        v = ChoiceView(m.uid[toss], ["Bat first", "Bowl first"], 120)
        await channel.send(f"🪙 <@{m.uid[toss]}> ({m.tname(toss)}) won the toss. Bat or bowl?", view=v)
        await v.wait()
        choice = "bowl" if v.value == "Bowl first" else "bat"
        r = Runner(self, mid, m, channel)
        self.runners[mid] = r
        ev = m.start(toss, choice)
        _save(mid, m, "live")
        await r.send(f"**DAY 1**\n{T.PITCH_TEXT[1]}", "day_start")
        await r.post_events(ev)
        r.kick()

    def teams_text(self, m: L.TestMatch) -> str:
        out = []
        for s in "AB":
            t = T.TEAMS[m.team[s]]
            xi = ", ".join(p["name"] + (" (c)" if p["key"] == t["captain"] else "") +
                           (" (wk)" if p["key"] == t["keeper"] else "") for p in t["players"])
            imp = ", ".join(p["name"] for p in t["impact"])
            out.append(f"**{t['name']}** (<@{m.uid[s]}>): {xi}\n-# Impact: {imp}")
        return "\n".join(out)

    # commands ────────────────────────────────────────────────────────────────
    @commands.group(name="rctest", invoke_without_command=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def rctest(self, ctx: commands.Context, opponent: Optional[discord.Member] = None, team: Optional[str] = None):
        """Start a Test: rctest @user [india|australia]. Also: resume, score, forfeit, stats, teams."""
        if opponent:
            return await self.challenge(ctx, opponent, team)
        await ctx.send("**Test match**\n`rcmp test @user india` start · `rctest resume` · `rctest score` · "
                       "`rctest forfeit` · `rctest stats [player]` · `rctest teams`")

    @rctest.command(name="resume")
    async def resume(self, ctx: commands.Context):
        row = _open_match_of(ctx.author.id)
        if not row:
            return await ctx.send("❌ You have no Test match going.")
        mid, status = row[0], row[6]
        if mid in self.runners:
            return await ctx.send("The match is already running.")
        if status not in ("paused", "stumps"):
            return await ctx.send("❌ This match can't be resumed right now.")
        m = L.TestMatch.from_dict(json.loads(row[5]))
        channel = ctx.channel
        try:
            ch = self.bot.get_channel(row[2]) or await self.bot.fetch_channel(row[2])
            if isinstance(ch, discord.Thread) and ch.archived:
                await ch.edit(archived=False)
            channel = ch
        except Exception:
            pass
        if channel.id != ctx.channel.id:
            await ctx.send(f"Resuming in {channel.mention}")
        with economy._tx() as c:
            c.execute("UPDATE test_matches SET ready_call = COALESCE(ready_call, ?), channel_id = ? WHERE id = ?",
                      (time.time(), channel.id, mid))
        r = Runner(self, mid, m, channel)
        self.runners[mid] = r
        _set_ready(mid, {ctx.author.id} | {int(x) for x in (row[9] or "").split(",") if x})
        if m.status == "live":
            m.status = "stumps_resume"
        r.task = asyncio.create_task(self._resume_flow(r))

    async def _resume_flow(self, r: Runner):
        day = r.m.day
        resumed_from_live = r.m.status == "stumps_resume"
        r.m.status = "stumps"
        if not await r.ready_gate(day):
            return
        r.m.status = "live"
        if not r.m.innings:                       # the bot restarted during the toss
            ev = r.m.start(random.choice("AB"), "bat")
            _save(r.mid, r.m, "live")
            await r.send(f"**DAY 1**\n{T.PITCH_TEXT[1]}", "day_start")
            await r.post_events(ev)
        elif not resumed_from_live:
            await r.day_start()
        else:
            await r.send("▶️ Play resumes.")
        await r.run()

    @rctest.command(name="score")
    async def score(self, ctx: commands.Context):
        row = _open_match_of(ctx.author.id)
        if not row:
            return await ctx.send("❌ You have no Test match going.")
        r = self.runners.get(row[0]) or Runner(self, row[0], L.TestMatch.from_dict(json.loads(row[5])), ctx.channel)
        await ctx.send(embed=r.scorecard_embed())

    @rctest.command(name="forfeit")
    async def forfeit(self, ctx: commands.Context):
        row = _open_match_of(ctx.author.id)
        if not row:
            return await ctx.send("❌ You have no Test match going.")
        v = ChoiceView(ctx.author.id, ["Yes, forfeit"], 30)
        await ctx.send("Forfeit the Test? The other player wins.", view=v)
        await v.wait()
        if not v.value:
            return
        mid = row[0]
        r = self.runners.pop(mid, None)
        if r:
            r.stopped = True
            if r.view:
                r.view.stop()
        m = r.m if r else L.TestMatch.from_dict(json.loads(row[5]))
        side = "A" if ctx.author.id == m.uid["A"] else "B"
        ev = m.forfeit(side)
        r = Runner(self, mid, m, ctx.channel)
        await r.post_events(ev)
        await r.finish()

    @rctest.command(name="teams")
    async def teams(self, ctx: commands.Context):
        emb = discord.Embed(title="Test teams", color=COLOR)
        for t in T.TEAMS.values():
            rows = [f"{p['name']}{' (c)' if p['key'] == t['captain'] else ''}{' (wk)' if p['key'] == t['keeper'] else ''}"
                    f" · {p['ovr']} (Bat {p['bat']} / Bowl {p['bowl']})" for p in t["players"]]
            rows += [f"*Impact:* {p['name']} · {p['ovr']} (Bat {p['bat']} / Bowl {p['bowl']})" for p in t["impact"]]
            emb.add_field(name=t["name"], value="\n".join(rows), inline=False)
        await ctx.send(embed=emb)

    @rctest.command(name="stats")
    async def stats(self, ctx: commands.Context, *, player: Optional[str] = None):
        c = economy._conn()
        try:
            if player:
                q = player.lower().strip()
                key = next((k for k, p in T.PLAYERS.items() if q in p["name"].lower() or q == k), None)
                if not key:
                    return await ctx.send("❌ No Test player with that name. See `rctest teams`.")
                r = c.execute("SELECT matches, inns, runs, balls, outs, hs, hundreds, fifties, fours, sixes, wkts, conceded, "
                              "bballs, fivefers, best FROM test_stats WHERE player_key = ?", (key,)).fetchone()
                if not r:
                    return await ctx.send(f"**{T.PLAYERS[key]['name']}** hasn't played a Test yet.")
                mt, inns, runs, balls, outs, hs, h, f, fo, si, w, con, bb, fw, best = r
                avg = f"{runs / outs:.1f}" if outs else "-"
                bavg = f"{con / w:.1f}" if w else "-"
                emb = discord.Embed(title=f"{T.PLAYERS[key]['name']} · Test stats", color=COLOR, description=(
                    f"**Batting**: {mt} matches · {runs} runs · avg {avg} · HS {hs} · 100s {h} · 50s {f} · "
                    f"4s {fo} · 6s {si}\n**Bowling**: {w} wickets · avg {bavg} · best {best} in an innings · 5W {fw} · "
                    f"{bb // 6} overs"))
                return await ctx.send(embed=emb)
            bats = c.execute("SELECT player_key, runs, outs FROM test_stats ORDER BY runs DESC LIMIT 5").fetchall()
            bowls = c.execute("SELECT player_key, wkts, conceded FROM test_stats ORDER BY wkts DESC LIMIT 5").fetchall()
            rec = c.execute("SELECT played, won, drawn, lost FROM test_records WHERE user_id = ?", (ctx.author.id,)).fetchone()
        finally:
            c.close()
        emb = discord.Embed(title="Test stats (all time)", color=COLOR)
        emb.add_field(name="Most runs", value="\n".join(
            f"{T.PLAYERS.get(k, {'name': k})['name']}: {r} (avg {r / o:.1f})" if o else f"{T.PLAYERS.get(k, {'name': k})['name']}: {r}"
            for k, r, o in bats if r) or "-", inline=True)
        emb.add_field(name="Most wickets", value="\n".join(
            f"{T.PLAYERS.get(k, {'name': k})['name']}: {w} (avg {cn / w:.1f})" for k, w, cn in bowls if w) or "-", inline=True)
        if rec:
            emb.add_field(name="Your record", value=f"Played {rec[0]} · Won {rec[1]} · Drawn {rec[2]} · Lost {rec[3]}",
                          inline=False)
        await ctx.send(embed=emb)

    # background: forfeits and abandons ───────────────────────────────────────
    @tasks.loop(minutes=10)
    async def tick(self):
        now = time.time()
        c = economy._conn()
        try:
            rows = c.execute("SELECT id, channel_id, state, paused_at, ready_call, ready_by, a_uid, b_uid FROM test_matches "
                             "WHERE status IN ('paused', 'stumps')").fetchall()
        finally:
            c.close()
        for mid, ch_id, state, paused_at, ready_call, ready_by, a, b in rows:
            if mid in self.runners:
                continue
            m = L.TestMatch.from_dict(json.loads(state))
            ready = {int(x) for x in (ready_by or "").split(",") if x}
            ev = None
            if ready_call and now - ready_call > T.FORFEIT_AFTER_SECONDS and len(ready) == 1:
                absent = "A" if m.uid["A"] not in ready else "B"
                ev = m.forfeit(absent)
            elif not ready_call and paused_at and now - paused_at > T.ABANDON_AFTER_SECONDS:
                ev = m.abandon()
            if not ev:
                continue
            ch = self.bot.get_channel(ch_id)
            if ch is None:
                try:
                    ch = await self.bot.fetch_channel(ch_id)
                except Exception:
                    ch = None
            r = Runner(self, mid, m, ch)
            if ch is not None:
                await r.post_events(ev)
                await r.finish()
            else:
                _save(mid, m, "done")
                await asyncio.to_thread(_settle, m)

    @tick.before_loop
    async def _before(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(TestCog(bot))
