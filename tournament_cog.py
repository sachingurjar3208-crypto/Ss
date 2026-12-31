"""Auto tournament (main server).

Owner / admin runs ONE slash command in the channel where the tournament should live:

    /tournament create overs:10 deadline:3d players:16 group_matches:4

Everything else is automatic:
  * a "Join Tournament" button card is posted; registration closes when the players are full OR the deadline ends
  * random draw into groups, fixture posters (who plays whom, which day), DM to every player
  * every day at 10:00 AM and 7:00 PM IST (tournament_logic.SLOTS) each match of that matchday gets its own thread with a Ready button
      - first 30 minutes: Ready button, or any message in the tournament channel = here; both here -> match starts at once
      - after 30 minutes: whoever is not here, the BOT plays for him (autoplay); nobody here = the bot plays both sides.
        Every match is really played, so the points table and NRR are always complete.
      - in a match: `rcautoplay` is free for everyone (on / off any time); no answer for 2 minutes = the bot takes over
      - in the match every action has 2 minutes; no answer = that player loses
      - only one presses Ready         -> the other one LOSES (walkover win for the one who came)
      - nobody presses Ready           -> both lose (knockouts: the better group rank goes through)
  * group stage -> knockouts (QF/SF) -> Final + 3rd place match, points table updated after every match
  * prizes are paid automatically (vouchers + random card) and DM'd

Admin commands:  /tournament create | cancel | forfeit
Player command:  rctournament  (aliases rctable, rcfixtures)  -> points table + your next match

Tables (economy.db, created automatically): tourney, tourney_players, tourney_matches
"""
from __future__ import annotations

from coinfmt import short_coins as _sc
import asyncio
import io
import json
import time
from datetime import datetime, timedelta

import discord
from discord import app_commands, ui
from discord.ext import commands, tasks

import economy
import emojis
import ranked
import security
import squad_logic as sl
import tournament_image as TI
import tournament_logic as L
from bot_guard import ADMIN_GUILD_ID, is_staff
from security import esc

# ── settings ─────────────────────────────────────────────────────────────────
READY_MINUTES = 30            # players have 30 minutes after the thread opens; then the bot plays for whoever is missing
EARLY_CHECKIN_MINUTES = 0     # a message in the tournament channel counts from the thread opening for 30 minutes
REMIND_SECONDS = 3600         # reminder (channel + DM) 1 hour before the matches
TICK_SECONDS = 20
# TEST MODE (/tournament create ... test:True): same flow, short times, no prizes
TEST_FIRST_MINUTES = 10       # first match 10 min after the draw
TEST_ROUND_MINUTES = 20       # next group matchday 20 min later
TEST_NEXT_STAGE_MINUTES = 5   # knockout stage 5 min after the last one finished
TEST_READY_MINUTES = 5
TEST_EARLY_MINUTES = 5
XI_LOCK = False              # False = every match uses the player's CURRENT XI (he may change it any time)
BOT_PLAYS_ABSENT = True      # after 30 minutes the bot plays for a missing player (False = old rule: no-show loses)
RESTART_READY_MINUTES = 30    # if the bot restarted in the middle of a match: time to press Ready again
STRIKES_TO_DISQUALIFY = 2     # no-shows in the group stage before a player can no longer qualify

PRIZES: dict[int, dict] = {
    1: {"vouchers": 5, "card": (88, 90)},
    2: {"vouchers": 3, "card": (84, 88)},
    3: {"vouchers": 1, "card": (84, 87)},
}
PLACE_NAME = {1: "Champion", 2: "Runner-up", 3: "Third place"}
ACTIVE = ("groups", "knockout")
STAGE_LABEL = {"QF": "Quarter-Final", "SF": "Semi-Final", "F": "FINAL", "3P": "3rd Place Match"}

_COG: "TournamentCog | None" = None


# ── database ─────────────────────────────────────────────────────────────────

def _init_db() -> None:
    conn = economy._conn()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS tourney (
            id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, channel_id INTEGER, msg_id INTEGER,
            overs INTEGER, k INTEGER, max_players INTEGER, deadline_ts REAL, status TEXT,
            g_count INTEGER DEFAULT 0, n_used INTEGER DEFAULT 0,
            groups_json TEXT DEFAULT '{}', seeds_json TEXT DEFAULT '{}', result_json TEXT DEFAULT '{}',
            created_by INTEGER, created_ts REAL, prizes_paid INTEGER DEFAULT 0)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS tourney_players (
            tid INTEGER, user_id INTEGER, name TEXT, joined_ts REAL, grp TEXT,
            noshows INTEGER DEFAULT 0, disq INTEGER DEFAULT 0, waitlist INTEGER DEFAULT 0, xi_json TEXT,
            PRIMARY KEY (tid, user_id))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS tourney_matches (
            id INTEGER PRIMARY KEY AUTOINCREMENT, tid INTEGER, stage TEXT, grp TEXT, rnd INTEGER, bno INTEGER,
            p1 INTEGER, p2 INTEGER, slot_ts REAL, deadline_ts REAL, status TEXT,
            ready1 INTEGER DEFAULT 0, ready2 INTEGER DEFAULT 0, thread_id INTEGER, msg_id INTEGER,
            winner INTEGER, p1_runs INTEGER, p1_balls INTEGER, p2_runs INTEGER, p2_balls INTEGER,
            walkover INTEGER DEFAULT 0, double_loss INTEGER DEFAULT 0, note TEXT,
            reminded INTEGER DEFAULT 0, started_ts REAL)""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tm_tid ON tourney_matches (tid, status)")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(tourney)").fetchall()}
        if "test" not in cols:
            conn.execute("ALTER TABLE tourney ADD COLUMN test INTEGER DEFAULT 0")
            conn.commit()
        if "prizes_json" not in cols:
            conn.execute("ALTER TABLE tourney ADD COLUMN prizes_json TEXT")
            conn.commit()
    finally:
        conn.close()


def q_all(sql: str, args: tuple = ()) -> list:
    conn = economy._conn()
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def q_one(sql: str, args: tuple = ()):
    rows = q_all(sql, args)
    return rows[0] if rows else None


def run(sql: str, args: tuple = ()) -> int:
    with economy._tx() as c:
        return c.execute(sql, args).rowcount


def get_t(tid: int):
    return q_one("SELECT * FROM tourney WHERE id = ?", (tid,))


def get_m(mid: int):
    return q_one("SELECT * FROM tourney_matches WHERE id = ?", (mid,))


def players_of(tid: int) -> list:
    return q_all("SELECT * FROM tourney_players WHERE tid = ? ORDER BY joined_ts, user_id", (tid,))


def names_of(tid: int) -> dict[int, str]:
    return {p["user_id"]: p["name"] for p in players_of(tid)}


def active_tournament(guild_id: int | None = None):
    sql = "SELECT * FROM tourney WHERE status IN ('reg','drawing','groups','knockout','finishing')"
    args: tuple = ()
    if guild_id:
        sql += " AND guild_id = ?"
        args = (guild_id,)
    return q_one(sql + " ORDER BY id DESC LIMIT 1", args)


# ── small helpers ────────────────────────────────────────────────────────────

def _lbl(m) -> str:
    if m["stage"] == "G":
        return f"Matchday {m['rnd']}"
    base = STAGE_LABEL.get(m["stage"], m["stage"])
    return f"{base} {m['bno'] + 1}" if m["stage"] in ("QF", "SF") else base


def _is_test(t) -> bool:
    try:
        return bool(t["test"])
    except (KeyError, IndexError, TypeError):
        return False


def _ready_min(t) -> int:
    return TEST_READY_MINUTES if _is_test(t) else READY_MINUTES


def _early_min(t) -> int:
    return TEST_EARLY_MINUTES if _is_test(t) else EARLY_CHECKIN_MINUTES


def _clock(ts: float) -> str:
    return datetime.fromtimestamp(ts, L.IST).strftime("%I:%M %p").lstrip("0") + " IST"


def _day_text(ts: float) -> str:
    return datetime.fromtimestamp(ts, L.IST).strftime("%a %d %b")


def _balls_text(b: int) -> str:
    return f"{b // 6}.{b % 6}"


def _reward_line(spec: dict) -> str:
    parts = []
    if spec.get("coins"):
        parts.append(f"💰 {_sc(int(spec['coins']))} coins")
    if spec.get("vouchers"):
        n = spec["vouchers"]
        parts.append(f"{emojis.VOUCHER} {n} Voucher{'s' if n > 1 else ''}")
    for pack, qty in (spec.get("packs") or {}).items():
        label = sl.PACKS.get(pack, {}).get("label", pack)
        parts.append(f"📦 {qty}× {label}")
    if spec.get("card"):
        lo, hi = spec["card"]
        parts.append(f"🎴 {lo}-{hi} OVR card" if lo != hi else f"🎴 {lo} OVR card")
    return "  +  ".join(parts) or "nothing"


def _prizes(t) -> dict[int, dict]:
    """This tournament's prizes: the owner's own (/tournament prize) or the defaults."""
    out = {p: dict(v) for p, v in PRIZES.items()}
    try:
        raw = t["prizes_json"]
    except (KeyError, IndexError, TypeError):
        raw = None
    if raw:
        try:
            for k, v in json.loads(raw).items():
                if "card" in v and v["card"]:
                    v["card"] = tuple(v["card"])
                out[int(k)] = v
        except (ValueError, TypeError, AttributeError):
            pass
    return out


def _prize_text(t=None) -> str:
    pz = _prizes(t)
    return "\n".join(f"{m} **{PLACE_NAME[p]}:** {_reward_line(pz[p])}"
                     for p, m in ((1, "🥇"), (2, "🥈"), (3, "🥉")))


def _table_text(rows: list[dict], names: dict[int, str]) -> str:
    out = [f"{'#':<2} {'Player':<14} {'P':>2} {'W':>2} {'L':>2} {'Pts':>3} {'NRR':>7}"]
    for i, r in enumerate(rows, 1):
        nm = TI.clean_name(names.get(r["id"], "?"), 14)
        flag = "*" if r["disq"] else " "
        out.append(f"{i:<2} {nm:<14} {r['p']:>2} {r['w']:>2} {r['l']:>2} {r['pts']:>3} {r['nrr']:>+7.3f}{flag}")
    return "```\n" + "\n".join(out) + "\n```"


def _group_results(tid: int, ids: list[int]) -> list[dict]:
    idset = set(ids)
    out = []
    for m in q_all("SELECT * FROM tourney_matches WHERE tid = ? AND stage = 'G' AND status = 'done'", (tid,)):
        if m["p1"] in idset and m["p2"] in idset:
            out.append(dict(m))
    return out


def _group_table(tid: int, gname: str) -> list[dict]:
    t = get_t(tid)
    ids = json.loads(t["groups_json"] or "{}").get(gname, [])
    disq = {p["user_id"] for p in players_of(tid) if p["disq"]}
    return L.standings(ids, _group_results(tid, ids), disq)


TABLE_IMAGE = True   # rctournament as a picture (tournament_image.table_poster); False = the old embed
_STATUS_TEXT = {"groups": "Group stage", "knockout": "Knockouts", "finishing": "Knockouts", "done": "Finished",
                "drawing": "Drawing groups"}


def _table_png(t, tables, names, show, n_groups) -> bytes:
    take = L.qualify_count(n_groups, t["id"], len(tables[0][1]) if tables else 0)
    groups = [(g, [dict(r, name=names.get(r["id"], "?")) for r in rows]) for g, rows in tables]
    sub = f"{_STATUS_TEXT.get(t['status'], str(t['status']).title())}  |  {t['overs']} overs  |  {t['k']} group matches each"
    when_text = countdown = note = ""
    matches = []
    if show:
        ts = show[0]["slot_ts"]
        dt = datetime.fromtimestamp(ts, L.IST)
        today = datetime.now(L.IST).date()
        day = "Today" if dt.date() == today else "Tomorrow" if dt.date() == today + timedelta(days=1) else dt.strftime("%a %d %b")
        when_text = f"{day}, {dt.strftime('%I:%M %p').lstrip('0')} IST"
        countdown = TI._countdown(ts - time.time())
        matches = [(_lbl(m), names.get(m["p1"], "?"), names.get(m["p2"], "?"), m["status"]) for m in show]
    elif t["status"] == "done":
        note = "Tournament finished"
    else:
        note = "The next round is scheduled as soon as these matches finish."
    return TI.table_poster(f"Tournament #{t['id']}", sub, groups, take, when_text, countdown, matches, note)


async def _send_images(channel, files: list[tuple[str, bytes]], content: str | None = None) -> None:
    """Posts images 4 at a time."""
    for i in range(0, len(files), 4):
        chunk = [discord.File(io.BytesIO(data), filename=name) for name, data in files[i:i + 4]]
        await channel.send(content=content if i == 0 else None, files=chunk)


# ── registration card + views ────────────────────────────────────────────────

REG_IMAGE = True   # join card as a picture (tournament_image.reg_poster); False = the old text card


def _reward_items(spec: dict) -> list[dict]:
    """A prize as separate pieces (icon kind, big number, name) for the picture."""
    out = []
    if spec.get("coins"):
        out.append({"kind": "coins", "value": _sc(int(spec["coins"])), "label": "coins"})
    if spec.get("vouchers"):
        n = spec["vouchers"]
        out.append({"kind": "voucher", "value": str(n), "label": "vouchers" if n > 1 else "voucher"})
    for pack, qty in (spec.get("packs") or {}).items():
        out.append({"kind": "pack", "pack": pack, "value": f"{qty}x", "label": sl.PACKS.get(pack, {}).get("label", pack)})
    if spec.get("card"):
        lo, hi = spec["card"]
        out.append({"kind": "card", "value": f"{lo}-{hi}" if lo != hi else str(lo), "label": "OVR card"})
    return out


def _reg_poster_bytes(t, plist: list, note: str | None) -> bytes:
    test = _is_test(t)
    pz = _prizes(t)
    closes = datetime.fromtimestamp(t["deadline_ts"], L.IST).strftime("%a %d %b, %I:%M %p").replace(" 0", " ") + " IST"
    info = {"title": "Test Tournament" if test else f"Tournament {t['id']}", "test": test,
            "overs": t["overs"], "k": t["k"], "joined": len(plist), "max": t["max_players"],
            "closes": closes,
            "time": "First match 10 min after the draw" if test else "Every day 10 AM and 7 PM IST",
            "prizes": {} if test else {p: _reward_items(pz[p]) for p in (1, 2, 3)},
            "note": TI.clean_name(note or "", 40) if note else ""}
    return TI.reg_poster(info)


async def reg_payload(t, plist: list, note: str | None = None, edit: bool = False) -> dict:
    """Keyword args for send()/edit(): the embed, plus the picture when REG_IMAGE is on."""
    e = reg_embed(t, plist, note)
    if not REG_IMAGE:
        return {"embed": e}
    try:
        data = await asyncio.to_thread(_reg_poster_bytes, t, plist, note)
    except Exception as ex:
        print(f"[tournament] join picture failed: {type(ex).__name__}: {ex}")
        return {"embed": e}
    f = discord.File(io.BytesIO(data), filename="tournament.jpg")
    e = reg_embed(t, plist, note, image=True)
    e.set_image(url="attachment://tournament.jpg")
    return {"embed": e, "attachments": [f]} if edit else {"embed": e, "file": f}


def reg_embed(t, plist: list, closed_note: str | None = None, image: bool = False) -> discord.Embed:
    if image:   # the picture shows format, time and prizes: keep the text short
        e = discord.Embed(title="🧪 TEST Tournament" if _is_test(t) else "🏆 Rush Cricket Tournament",
                          description=closed_note or ("Press **Join Tournament** to enter. You need a team (`rcdebut`) and a valid XI.\n"
                                                      f"Closes <t:{int(t['deadline_ts'])}:R> (or when full)."),
                          color=discord.Color.gold())
        if plist:
            e.add_field(name=f"Joined ({len(plist)}/{t['max_players']})",
                        value="\n".join(f"{i}. {esc(p['name'])}" for i, p in enumerate(plist, 1))[:1000], inline=False)
        e.set_footer(text="Your own team and XI are used. You can change your XI any time: each match uses your XI at that moment.")
        return e
    e = discord.Embed(title="🏆 Rush Cricket Tournament",
                      description=closed_note or "Press **Join Tournament** to enter. You need a team (`rcdebut`) and a valid XI.",
                      color=discord.Color.gold())
    e.add_field(name="Format", value=(f"**{t['overs']} overs** per match\n"
                                      f"**{t['k']}** group matches for every player\n"
                                      f"Then knockouts, Final and 3rd place match"), inline=True)
    e.add_field(name="Players", value=f"**{len(plist)}/{t['max_players']}**", inline=True)
    if not closed_note:
        e.add_field(name="Registration closes", value=f"<t:{int(t['deadline_ts'])}:R> (or when full)", inline=True)
    if _is_test(t):
        e.title = "🧪 TEST Tournament (no prizes)"
    e.add_field(name="Match time", value=(("**Test mode:** first match about 10 minutes after the draw\n" if _is_test(t) else
                                           f"Every day **{L.SLOTS_TEXT}**\n") +
                                          "Say anything in this channel or press Ready: when both players are here the match starts.\n"
                                          f"Not here by the end = **the bot plays for you**."), inline=False)
    e.add_field(name="Prizes", value="None (test)" if _is_test(t) else _prize_text(t), inline=False)
    if plist:
        e.add_field(name="Joined", value="\n".join(f"{i}. {esc(p['name'])}" for i, p in enumerate(plist, 1))[:1000], inline=False)
    e.set_footer(text="Your own team and XI are used. You can change your XI any time: each match uses your XI at that moment.")
    return e


class JoinView(ui.View):
    def __init__(self, cog: "TournamentCog", tid: int):
        super().__init__(timeout=None)
        self.cog, self.tid = cog, tid
        join = ui.Button(label="Join Tournament", emoji="🏆", style=discord.ButtonStyle.success, custom_id=f"tourney_join:{tid}")
        leave = ui.Button(label="Leave", style=discord.ButtonStyle.secondary, custom_id=f"tourney_leave:{tid}")
        join.callback = self._join
        leave.callback = self._leave
        self.add_item(join)
        self.add_item(leave)

    async def _join(self, interaction: discord.Interaction):
        await self.cog.do_join(interaction, self.tid)

    async def _leave(self, interaction: discord.Interaction):
        await self.cog.do_leave(interaction, self.tid)


class ReadyView(ui.View):
    def __init__(self, cog: "TournamentCog", mid: int):
        super().__init__(timeout=None)
        self.cog, self.mid = cog, mid
        b = ui.Button(label="Ready", emoji="✅", style=discord.ButtonStyle.success, custom_id=f"tourney_ready:{mid}")
        b.callback = self._ready
        self.add_item(b)

    async def _ready(self, interaction: discord.Interaction):
        await self.cog.do_ready(interaction, self.mid)


# ── the cog ──────────────────────────────────────────────────────────────────

class TournamentCog(commands.Cog, name="Tournament"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._lock = asyncio.Lock()
        self._launching: set[int] = set()
        self._opening: set[int] = set()
        self._recovered = False

    async def cog_load(self):
        global _COG
        _COG = self
        await asyncio.to_thread(_init_db)
        for t in await asyncio.to_thread(q_all, "SELECT * FROM tourney WHERE status = 'reg'"):
            self.bot.add_view(JoinView(self, t["id"]), message_id=t["msg_id"])
        for m in await asyncio.to_thread(q_all, "SELECT * FROM tourney_matches WHERE status = 'ready' AND msg_id IS NOT NULL"):
            self.bot.add_view(ReadyView(self, m["id"]), message_id=m["msg_id"])
        self.tick.start()

    async def cog_unload(self):
        global _COG
        self.tick.cancel()
        if _COG is self:
            _COG = None

    # ── lookups ──
    async def _channel(self, t):
        ch = self.bot.get_channel(t["channel_id"])
        if ch is None:
            try:
                ch = await self.bot.fetch_channel(t["channel_id"])
            except discord.HTTPException:
                return None
        return ch

    async def _member(self, guild: discord.Guild, uid: int):
        m = guild.get_member(uid)
        if m is None:
            try:
                m = await guild.fetch_member(uid)
            except discord.HTTPException:
                return None
        return m

    async def _dm(self, uid: int, **kw):
        try:
            user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            await user.send(**kw)
        except (discord.Forbidden, discord.HTTPException):
            pass

    # ── /tournament (admin) ──
    group = app_commands.Group(name="tournament", description="Auto tournament (admin)",
                               guild_only=True, default_permissions=discord.Permissions())
    app_commands.guilds(ADMIN_GUILD_ID)(group)

    @group.command(name="create", description="Start an auto tournament in THIS channel")
    @app_commands.describe(
        overs="Overs per match (1-20)",
        deadline="How long players can join: 3d, 12h, 90m (registration also closes when full)",
        players="Maximum players (4-32; test mode: 2 is allowed = one Final match)",
        group_matches="How many group-stage matches EVERY player must play (e.g. 4 or 6)",
        test="Test run: matches start in minutes (not 10 AM / 7 PM), no prizes")
    @app_commands.check(lambda i: is_staff(i.user))
    async def t_create(self, interaction: discord.Interaction,
                       overs: app_commands.Range[int, 1, 20],
                       deadline: str,
                       players: app_commands.Range[int, 2, L.MAX_PLAYERS],
                       group_matches: app_commands.Range[int, 1, L.MAX_GROUP_MATCHES],
                       test: bool = False):
        if not isinstance(interaction.channel, discord.TextChannel):
            await interaction.response.send_message("Run this in a normal text channel (match threads are made inside it).", ephemeral=True)
            return
        if players < L.MIN_PLAYERS and not test:
            await interaction.response.send_message(f"A tournament needs at least {L.MIN_PLAYERS} players (only a test can have 2).", ephemeral=True)
            return
        secs = L.parse_deadline(deadline)
        if secs is None or secs < (60 if test else 300) or secs > 30 * 86400:
            await interaction.response.send_message("Deadline example: `3d`, `12h`, `90m` (between 5 minutes and 30 days).", ephemeral=True)
            return
        if group_matches > players - 1 and players >= L.MIN_PLAYERS:
            await interaction.response.send_message(
                f"{group_matches} group matches need at least {group_matches + 1} players (max players is {players}).", ephemeral=True)
            return
        busy = await asyncio.to_thread(active_tournament, interaction.guild_id)
        if busy is not None:
            await interaction.response.send_message(
                f"Tournament #{busy['id']} is still running ({busy['status']}). Finish it or use `/tournament cancel` first.", ephemeral=True)
            return
        perms = interaction.channel.permissions_for(interaction.guild.me)
        if not (perms.send_messages and perms.embed_links and perms.attach_files
                and perms.create_public_threads and perms.send_messages_in_threads):
            await interaction.response.send_message(
                "I need these permissions in this channel: Send Messages, Embed Links, Attach Files, "
                "Create Public Threads, Send Messages in Threads.", ephemeral=True)
            return
        now = time.time()
        deadline_ts = now + secs

        def make():
            with economy._tx() as c:
                cur = c.execute(
                    "INSERT INTO tourney (guild_id, channel_id, overs, k, max_players, deadline_ts, status, created_by, created_ts, test) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'reg', ?, ?, ?)",
                    (interaction.guild_id, interaction.channel_id, overs, group_matches, players, deadline_ts,
                     interaction.user.id, now, 1 if test else 0))
                return cur.lastrowid
        tid = await asyncio.to_thread(make)
        t = await asyncio.to_thread(get_t, tid)
        await interaction.response.send_message(f"{'TEST ' if test else ''}Tournament #{tid} created.", ephemeral=True)
        msg = await interaction.channel.send(**(await reg_payload(t, [])), view=JoinView(self, tid))
        await asyncio.to_thread(run, "UPDATE tourney SET msg_id = ? WHERE id = ?", (msg.id, tid))

    @group.command(name="prize", description="Set the prize for 1st, 2nd or 3rd place of the running tournament")
    @app_commands.describe(
        place="Which place gets this prize",
        coins="Coins (0 = none)",
        vouchers="Vouchers (0 = none)",
        card_min="Random card: lowest OVR (leave empty = no card)",
        card_max="Random card: highest OVR (empty = same as card_min)",
        pack="A pack to give (optional)",
        pack_qty="How many of that pack (default 1)")
    @app_commands.choices(
        place=[app_commands.Choice(name="🥇 1st (Champion)", value=1),
               app_commands.Choice(name="🥈 2nd (Runner-up)", value=2),
               app_commands.Choice(name="🥉 3rd place", value=3)],
        pack=[app_commands.Choice(name=v.get("label", k), value=k) for k, v in list(sl.PACKS.items())[:25]])
    @app_commands.check(lambda i: is_staff(i.user))
    async def t_prize(self, interaction: discord.Interaction, place: app_commands.Choice[int],
                      coins: app_commands.Range[int, 0, 100_000_000] = 0,
                      vouchers: app_commands.Range[int, 0, 1000] = 0,
                      card_min: app_commands.Range[int, 40, 99] | None = None,
                      card_max: app_commands.Range[int, 40, 99] | None = None,
                      pack: app_commands.Choice[str] | None = None,
                      pack_qty: app_commands.Range[int, 1, 100] = 1):
        t = await asyncio.to_thread(active_tournament, interaction.guild_id)
        if t is None or t["status"] not in ("reg",) + ACTIVE:
            await interaction.response.send_message("No tournament is running. Create one first, then set prizes.", ephemeral=True)
            return
        if _is_test(t):
            await interaction.response.send_message("This is a test tournament: it gives no prizes.", ephemeral=True)
            return
        if card_min is None and card_max is not None:
            card_min = card_max
        spec: dict = {}
        if coins:
            spec["coins"] = int(coins)
        if vouchers:
            spec["vouchers"] = int(vouchers)
        if pack is not None:
            spec["packs"] = {pack.value: int(pack_qty)}
        if card_min is not None:
            lo, hi = sorted((int(card_min), int(card_max if card_max is not None else card_min)))
            spec["card"] = [lo, hi]
        pz = _prizes(t)
        pz[place.value] = spec
        store = {str(p): ({**v, "card": list(v["card"])} if v.get("card") else v) for p, v in pz.items()}
        await asyncio.to_thread(run, "UPDATE tourney SET prizes_json = ? WHERE id = ?", (json.dumps(store), t["id"]))
        t = await asyncio.to_thread(get_t, t["id"])
        await interaction.response.send_message(
            f"✅ **{PLACE_NAME[place.value]}** prize set: {_reward_line(spec)}\n\n**All prizes now:**\n{_prize_text(t)}", ephemeral=True)
        if t["status"] == "reg" and t["msg_id"]:   # refresh the join card
            ch = await self._channel(t)
            try:
                if ch is not None:
                    old = await ch.fetch_message(t["msg_id"])
                    await old.edit(**(await reg_payload(t, await asyncio.to_thread(players_of, t["id"]), edit=True)))
            except discord.HTTPException:
                pass

    @group.command(name="cancel", description="Cancel the running tournament")
    @app_commands.check(lambda i: is_staff(i.user))
    async def t_cancel(self, interaction: discord.Interaction):
        t = await asyncio.to_thread(active_tournament, interaction.guild_id)
        if t is None:
            await interaction.response.send_message("No tournament is running.", ephemeral=True)
            return
        await asyncio.to_thread(run, "UPDATE tourney SET status = 'cancelled' WHERE id = ?", (t["id"],))
        await interaction.response.send_message(f"Tournament #{t['id']} cancelled.", ephemeral=True)
        ch = await self._channel(t)
        if ch is not None:
            try:
                if t["msg_id"]:
                    old = await ch.fetch_message(t["msg_id"])
                    await old.edit(**(await reg_payload(t, await asyncio.to_thread(players_of, t["id"]), "❌ This tournament was cancelled.", edit=True)), view=None)
            except discord.HTTPException:
                pass
            await ch.send(f"❌ Tournament #{t['id']} was cancelled by the owner.")

    @group.command(name="start", description="Close registration NOW and do the draw with the players who joined")
    @app_commands.check(lambda i: is_staff(i.user))
    async def t_start(self, interaction: discord.Interaction):
        t = await asyncio.to_thread(active_tournament, interaction.guild_id)
        if t is None or t["status"] != "reg":
            await interaction.response.send_message("No tournament is taking registrations right now.", ephemeral=True)
            return
        plist = await asyncio.to_thread(players_of, t["id"])
        need = 2 if _is_test(t) else L.MIN_PLAYERS
        if len(plist) < need:
            await interaction.response.send_message(f"Only {len(plist)} joined. At least {need} are needed.", ephemeral=True)
            return
        used, _g = L.plan_format(len(plist), t["k"]) if len(plist) >= L.MIN_PLAYERS else (len(plist), 0)
        first = L.next_slot_after(time.time())
        when = f"<t:{int(first)}:F>" if not _is_test(t) else "in about 10 minutes"
        extra = (f"\n{len(plist) - used} player(s) don't fit the format and go on the waiting list."
                 if used and used < len(plist) else "")
        await interaction.response.send_message(f"Starting with {len(plist)} players. First matches: {when}.{extra}", ephemeral=True)
        await asyncio.to_thread(run, "UPDATE tourney SET deadline_ts = ? WHERE id = ? AND status = 'reg'", (time.time(), t["id"]))
        await self.start_groups(t["id"])

    @group.command(name="forfeit", description="Give a player's current tournament match to his opponent")
    @app_commands.describe(user="The player who loses the match")
    @app_commands.check(lambda i: is_staff(i.user))
    async def t_forfeit(self, interaction: discord.Interaction, user: discord.Member):
        t = await asyncio.to_thread(active_tournament, interaction.guild_id)
        if t is None or t["status"] not in ACTIVE:
            await interaction.response.send_message("No tournament is running.", ephemeral=True)
            return
        m = await asyncio.to_thread(
            q_one, "SELECT * FROM tourney_matches WHERE tid = ? AND status IN ('ready','live','pending') AND (p1 = ? OR p2 = ?) "
                   "ORDER BY slot_ts, id LIMIT 1", (t["id"], user.id, user.id))
        if m is None:
            await interaction.response.send_message("That player has no match waiting.", ephemeral=True)
            return
        await interaction.response.send_message(f"{user.display_name} forfeits {_lbl(m)}.", ephemeral=True)
        if m["status"] == "live" and m["thread_id"]:
            self._kill_game(m["thread_id"])
        winner = m["p2"] if m["p1"] == user.id else m["p1"]
        await self.finish_walkover(m, winner, [user.id], f"{user.display_name} was given a forfeit by the owner")

    # ── joining ──
    async def do_join(self, interaction: discord.Interaction, tid: int):
        uid = interaction.user.id
        t = await asyncio.to_thread(get_t, tid)
        if t is None or t["status"] != "reg" or time.time() >= t["deadline_ts"]:
            await interaction.response.send_message("Registration is closed.", ephemeral=True)
            return
        if security.is_banned(uid):
            await interaction.response.send_message("You can't join.", ephemeral=True)
            return
        if not await asyncio.to_thread(economy.user_exists, uid):
            await interaction.response.send_message("Make your team first with `rcdebut`, then press Join again.", ephemeral=True)
            return
        problem = await asyncio.to_thread(sl.xi_problem_for_match, uid, t["overs"])
        if problem:
            await interaction.response.send_message(
                f"Your XI {problem}. Fix it (`rcxi`, `rcautoxi`) and press Join again.", ephemeral=True)
            return
        name = security.clean_input(interaction.user.display_name, 40) or f"Player {uid % 10000}"

        def add():
            with economy._tx() as c:
                row = c.execute("SELECT status, max_players FROM tourney WHERE id = ?", (tid,)).fetchone()
                if row is None or row["status"] != "reg":
                    return "closed"
                if c.execute("SELECT 1 FROM tourney_players WHERE tid = ? AND user_id = ?", (tid, uid)).fetchone():
                    return "dup"
                n = c.execute("SELECT COUNT(*) FROM tourney_players WHERE tid = ?", (tid,)).fetchone()[0]
                if n >= row["max_players"]:
                    return "full"
                c.execute("INSERT INTO tourney_players (tid, user_id, name, joined_ts) VALUES (?, ?, ?, ?)",
                          (tid, uid, name, time.time()))
                return n + 1
        res = await asyncio.to_thread(add)
        if res == "dup":
            await interaction.response.send_message("You already joined.", ephemeral=True)
            return
        if res in ("closed", "full"):
            await interaction.response.send_message("Registration is full or closed.", ephemeral=True)
            return
        await interaction.response.send_message(f"You are in! **{res}/{t['max_players']}** joined. Fixtures come after registration closes.", ephemeral=True)
        await self._refresh_card(t)
        if res >= t["max_players"]:
            asyncio.create_task(self.start_groups(tid))

    async def do_leave(self, interaction: discord.Interaction, tid: int):
        t = await asyncio.to_thread(get_t, tid)
        if t is None or t["status"] != "reg":
            await interaction.response.send_message("Registration is closed, you can't leave now.", ephemeral=True)
            return
        n = await asyncio.to_thread(run, "DELETE FROM tourney_players WHERE tid = ? AND user_id = ?", (tid, interaction.user.id))
        await interaction.response.send_message("You left the tournament." if n else "You had not joined.", ephemeral=True)
        if n:
            await self._refresh_card(t)

    async def _refresh_card(self, t):
        try:
            ch = await self._channel(t)
            if ch is None or not t["msg_id"]:
                return
            msg = await ch.fetch_message(t["msg_id"])
            await msg.edit(**(await reg_payload(t, await asyncio.to_thread(players_of, t["id"]), edit=True)))
        except discord.HTTPException:
            pass

    # ── draw ──
    async def start_groups(self, tid: int):
        async with self._lock:
            claimed = await asyncio.to_thread(
                run, "UPDATE tourney SET status = 'drawing' WHERE id = ? AND status = 'reg'", (tid,))
            if not claimed:
                return
            t = await asyncio.to_thread(get_t, tid)
            plist = await asyncio.to_thread(players_of, tid)
            ch = await self._channel(t)
            if ch is not None and _is_test(t) and 2 <= len(plist) < L.MIN_PLAYERS:
                await self._start_test_final(t, plist, ch)
                return
            plan = L.plan_format(len(plist), t["k"])
            if ch is None:
                await asyncio.to_thread(run, "UPDATE tourney SET status = 'cancelled' WHERE id = ?", (tid,))
                return
            if plan is None:
                await asyncio.to_thread(run, "UPDATE tourney SET status = 'cancelled' WHERE id = ?", (tid,))
                await self._close_card(t, plist, "❌ Cancelled: not enough players for this format "
                                                 f"({len(plist)} joined, {t['k']} group matches each need at least {t['k'] + 1} and 4 or more).")
                await ch.send(f"❌ Tournament #{tid} cancelled: only **{len(plist)}** player(s) joined, "
                              f"not enough for **{t['k']}** group matches each.")
                return
            used, g = plan
            chosen, waiting = plist[:used], plist[used:]
            groups = L.draw_groups([p["user_id"] for p in chosen], g)
            names = {p["user_id"]: p["name"] for p in plist}
            test = _is_test(t)
            first_ts = time.time() + TEST_FIRST_MINUTES * 60 if test else L.next_slot_after(time.time())
            matches = []
            slots = L.group_slots(first_ts, L.matchdays_for(used // g, t["k"]))
            for gname, ids in groups.items():
                for ri, rd in enumerate(L.group_rounds(ids, t["k"]), start=1):
                    slot = first_ts + (ri - 1) * TEST_ROUND_MINUTES * 60 if test else slots[ri - 1]
                    for bi, (a, b) in enumerate(rd):
                        matches.append((gname, ri, bi, a, b, slot))
            snaps = {}
            for p in chosen:
                try:
                    snaps[p["user_id"]] = json.dumps({str(k): v for k, v in (await asyncio.to_thread(economy.get_xi, p["user_id"])).items()})
                except Exception:
                    snaps[p["user_id"]] = "{}"

            def save():
                with economy._tx() as c:
                    for gname, ids in groups.items():
                        for uid in ids:
                            c.execute("UPDATE tourney_players SET grp = ?, xi_json = ? WHERE tid = ? AND user_id = ?",
                                      (gname, snaps.get(uid), tid, uid))
                    for p in waiting:
                        c.execute("UPDATE tourney_players SET waitlist = 1 WHERE tid = ? AND user_id = ?", (tid, p["user_id"]))
                    for gname, ri, bi, a, b, slot in matches:
                        c.execute("INSERT INTO tourney_matches (tid, stage, grp, rnd, bno, p1, p2, slot_ts, status) "
                                  "VALUES (?, 'G', ?, ?, ?, ?, ?, ?, 'pending')", (tid, gname, ri, bi, a, b, slot))
                    c.execute("UPDATE tourney SET status = 'groups', g_count = ?, n_used = ?, groups_json = ? WHERE id = ?",
                              (g, used, json.dumps({n: ids for n, ids in groups.items()}), tid))
            await asyncio.to_thread(save)

        await self._close_card(t, plist, "✅ Registration closed. Draw done! Fixtures are below.")
        await self._post_draw(t, groups, matches, names, waiting)

    async def _start_test_final(self, t, plist, ch):
        """Test with 2-3 players: no groups, the first two play one Final (the lock is held by start_groups)."""
        tid = t["id"]
        a, b = plist[0]["user_id"], plist[1]["user_id"]
        snaps = {}
        for uid in (a, b):
            try:
                snaps[uid] = json.dumps({str(k): v for k, v in (await asyncio.to_thread(economy.get_xi, uid)).items()})
            except Exception:
                snaps[uid] = "{}"
        slot = time.time() + TEST_FIRST_MINUTES * 60

        def save():
            with economy._tx() as c:
                for uid in (a, b):
                    c.execute("UPDATE tourney_players SET grp = 'Final', xi_json = ? WHERE tid = ? AND user_id = ?", (snaps[uid], tid, uid))
                for p in plist[2:]:
                    c.execute("UPDATE tourney_players SET waitlist = 1 WHERE tid = ? AND user_id = ?", (tid, p["user_id"]))
                c.execute("INSERT INTO tourney_matches (tid, stage, grp, rnd, bno, p1, p2, slot_ts, status) "
                          "VALUES (?, 'F', '', 1, 0, ?, ?, ?, 'pending')", (tid, a, b, slot))
                c.execute("UPDATE tourney SET status = 'knockout', g_count = 0, n_used = 2, seeds_json = ? WHERE id = ?",
                          (json.dumps({str(a): 1, str(b): 2}), tid))
        await asyncio.to_thread(save)
        await self._close_card(t, plist, "✅ Registration closed. Test: one Final match.")
        await ch.send(embed=discord.Embed(
            title="🧪 Test Final",
            description=(f"<@{a}> vs <@{b}>\nStarts <t:{int(slot)}:t> (<t:{int(slot)}:R>).\n"
                         f"From <t:{int(slot) - TEST_EARLY_MINUTES * 60}:t> send any message here: when both of you are here, the match starts.\n"
                         f"Or press **Ready** in the match thread by <t:{int(slot) + TEST_READY_MINUTES * 60}:t>. Not here = the bot plays for you. No prizes."),
            color=discord.Color.gold()), allowed_mentions=discord.AllowedMentions(users=True))

    async def _close_card(self, t, plist, note: str):
        try:
            ch = await self._channel(t)
            if ch is not None and t["msg_id"]:
                msg = await ch.fetch_message(t["msg_id"])
                await msg.edit(**(await reg_payload(t, plist, note, edit=True)), view=None)
        except discord.HTTPException:
            pass

    async def _post_draw(self, t, groups, matches, names, waiting):
        tid = t["id"]
        ch = await self._channel(t)
        if ch is None:
            return
        title = f"Tournament #{tid}"
        sub = f"{sum(len(v) for v in groups.values())} players  |  {t['overs']} overs  |  {t['k']} group matches each"
        files = [("groups.png", await asyncio.to_thread(
            TI.groups_poster, title, sub, {g: [names[i] for i in ids] for g, ids in groups.items()}))]
        days: dict[int, list] = {}
        for gname, ri, bi, a, b, slot in matches:
            days.setdefault(ri, []).append((gname, a, b, slot))
        sched = []
        for ri in sorted(days):
            slot = days[ri][0][3]
            files.append((f"matchday{ri}.png", await asyncio.to_thread(
                TI.matchday_poster, f"Matchday {ri}", f"{_day_text(slot)}  |  {_clock(slot)}",
                [(g, names[a], names[b]) for g, a, b, _ in days[ri]])))
            sched.append(f"**Matchday {ri}**: {_day_text(slot)}, **<t:{int(slot)}:t>**")
        e = discord.Embed(title="🏆 Draw complete!", color=discord.Color.gold(),
                          description=("**Group stage**\n" + "\n".join(sched) +
                                       f"\n\n{L.qualify_text(len(groups), tid, len(next(iter(groups.values()))))} "
                                       "Points: Win 2, Tie 1, Loss 0, then NRR.\n"
                                       f"**Time:** **{L.SLOTS_TEXT}**, two matchdays a day. Send any message in this channel or press **Ready** in your match thread: the match starts as soon as both of you are here.\n"
                                       "Not here after 30 minutes = **the bot plays for you** (`rcautoplay` to switch). Every match is played, so NRR stays fair.\n"
                                       "Your own team and XI are used. You can still change your XI: each match uses your XI at that moment."))
        e.add_field(name="Prizes", value="None (test tournament)" if _is_test(t) else _prize_text(t), inline=False)
        if waiting:
            e.add_field(name="Waiting list (format needs an even group size)",
                        value=", ".join(esc(p["name"]) for p in waiting)[:1000], inline=False)
        await ch.send(embed=e)
        await _send_images(ch, files)
        asyncio.create_task(self._dm_fixtures(tid, groups, matches, names))

    async def _dm_fixtures(self, tid: int, groups, matches, names):
        by_user: dict[int, list] = {}
        for gname, ri, bi, a, b, slot in matches:
            by_user.setdefault(a, []).append((ri, slot, names[b]))
            by_user.setdefault(b, []).append((ri, slot, names[a]))
        for gname, ids in groups.items():
            for uid in ids:
                lines = [f"Matchday {ri} ({_day_text(slot)}, <t:{int(slot)}:t>): vs **{esc(opp)}**" for ri, slot, opp in sorted(by_user.get(uid, []))]
                e = discord.Embed(title=f"🏆 Tournament #{tid}: you are in Group {gname}", color=discord.Color.gold(),
                                  description="\n".join(lines) + f"\n\nMatch times: **{L.SLOTS_TEXT}**. Send any message in the tournament channel or press **Ready** in your match thread (the match starts as soon as both of you are here). Not here after 30 minutes = the bot plays for you.")
                await self._dm(uid, embed=e)
                await asyncio.sleep(0.4)

    # ── the clock ──
    @tasks.loop(seconds=TICK_SECONDS)
    async def tick(self):
        now = time.time()
        for name, fn in (("recover", self._recover), ("deadlines", self._check_registration),
                         ("remind", self._send_reminders), ("open", self._open_matches),
                         ("checkin", self._check_checkins), ("lost", self._check_lost_games),
                         ("prizes", self._retry_prizes)):
            try:
                await fn(now)
            except Exception as e:
                print(f"[tournament] {name} failed: {type(e).__name__}: {e}")

    @tick.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    async def _check_registration(self, now: float):
        for t in await asyncio.to_thread(q_all, "SELECT id FROM tourney WHERE status = 'reg' AND deadline_ts <= ?", (now,)):
            await self.start_groups(t["id"])

    async def _recover(self, now: float):
        """After a bot restart: matches that were running have lost their game. Give them a new check-in."""
        if self._recovered:
            return
        self._recovered = True
        from views import active_games
        for m in await asyncio.to_thread(q_all, "SELECT m.* FROM tourney_matches m JOIN tourney t ON t.id = m.tid "
                                                "WHERE m.status = 'live' AND t.status IN ('groups','knockout')"):
            if m["thread_id"] not in active_games:
                await self._reset_to_ready(m, now, "The bot restarted, so this match starts again from the beginning.")

    async def _check_lost_games(self, now: float):
        from views import active_games
        for m in await asyncio.to_thread(q_all, "SELECT m.* FROM tourney_matches m JOIN tourney t ON t.id = m.tid "
                                                "WHERE m.status = 'live' AND t.status IN ('groups','knockout')"):
            if m["thread_id"] in active_games or m["id"] in self._launching:
                continue
            if now - (m["started_ts"] or now) > 90:
                await self._reset_to_ready(m, now, "This match stopped without a result, so it starts again from the beginning.")

    async def _reset_to_ready(self, m, now: float, why: str):
        deadline = now + RESTART_READY_MINUTES * 60
        await asyncio.to_thread(run, "UPDATE tourney_matches SET status = 'ready', ready1 = 0, ready2 = 0, deadline_ts = ?, started_ts = NULL "
                                     "WHERE id = ? AND status = 'live'", (deadline, m["id"]))
        thread = self.bot.get_channel(m["thread_id"]) if m["thread_id"] else None
        if thread is None and m["thread_id"]:
            try:
                thread = await self.bot.fetch_channel(m["thread_id"])
            except discord.HTTPException:
                thread = None
        if thread is None:
            return
        m = await asyncio.to_thread(get_m, m["id"])
        t = await asyncio.to_thread(get_t, m["tid"])
        view = ReadyView(self, m["id"])
        try:
            msg = await thread.send(content=f"<@{m['p1']}> <@{m['p2']}>",
                                    embed=await self._ready_embed(t, m, f"{why}\n"), view=view,
                                    allowed_mentions=discord.AllowedMentions(users=True))
            await asyncio.to_thread(run, "UPDATE tourney_matches SET msg_id = ? WHERE id = ?", (msg.id, m["id"]))
        except discord.HTTPException:
            pass

    async def _send_reminders(self, now: float):
        rows = await asyncio.to_thread(
            q_all, "SELECT m.* FROM tourney_matches m JOIN tourney t ON t.id = m.tid WHERE m.status = 'pending' "
                   "AND m.reminded = 0 AND m.slot_ts - ? <= ? AND t.status IN ('groups','knockout') ORDER BY m.slot_ts", (REMIND_SECONDS, now))
        batches: dict[tuple, list] = {}
        for m in rows:
            batches.setdefault((m["tid"], m["slot_ts"]), []).append(m)
        for (tid, slot), ms in batches.items():
            await asyncio.to_thread(run, "UPDATE tourney_matches SET reminded = 1 WHERE id IN (%s)" % ",".join("?" * len(ms)),
                                    tuple(m["id"] for m in ms))
            t = await asyncio.to_thread(get_t, tid)
            ch = await self._channel(t)
            names = await asyncio.to_thread(names_of, tid)
            lines = [f"<@{m['p1']}> vs <@{m['p2']}>" + (f"  ({m['grp']})" if m["grp"] else "") for m in ms]
            head = f"⏰ **{_lbl(ms[0])}** starts <t:{int(slot)}:R> ({_day_text(slot)}, <t:{int(slot)}:t>)"
            body = (head + "\n" + "\n".join(lines) +
                    f"\n\nFrom <t:{int(slot) - _early_min(t) * 60}:t> send any message here: when both players are here, the match starts. "
                    f"Your match thread opens at <t:{int(slot)}:t>. Be here by <t:{int(slot) + _ready_min(t) * 60}:t>, "
                    "or **the bot plays for you**.")
            if ch is not None:
                for i in range(0, len(body), 1900):
                    await ch.send(body[i:i + 1900], allowed_mentions=discord.AllowedMentions(users=True))
            for m in ms:
                for me, opp in ((m["p1"], m["p2"]), (m["p2"], m["p1"])):
                    await self._dm(me, content=f"⏰ **{_lbl(m)}** vs **{esc(names.get(opp, '?'))}** starts at <t:{int(slot)}:t> "
                                               f"From <t:{int(slot) - _early_min(t) * 60}:t> send any message in the tournament channel, "
                                               f"or press Ready in your match thread by <t:{int(slot) + _ready_min(t) * 60}:t>. "
                                               "Not here = the bot plays for you.")
                    await asyncio.sleep(0.3)

    # ── opening a match (thread + Ready) ──
    async def _open_matches(self, now: float):
        rows = await asyncio.to_thread(
            q_all, "SELECT m.* FROM tourney_matches m JOIN tourney t ON t.id = m.tid WHERE m.status = 'pending' "
                   "AND m.slot_ts <= ? AND t.status IN ('groups','knockout') ORDER BY m.slot_ts, m.id", (now,))
        for m in rows:
            await self._open_match(m, now)

    async def _open_match(self, m, now: float):
        if m["id"] in self._opening:
            return
        self._opening.add(m["id"])
        try:
            await self._open_match_inner(m, now)
        finally:
            self._opening.discard(m["id"])

    async def _open_match_inner(self, m, now: float):
        t = await asyncio.to_thread(get_t, m["tid"])
        pl = {p["user_id"]: p for p in await asyncio.to_thread(players_of, m["tid"])}
        if m["stage"] == "G":
            d1, d2 = bool(pl[m["p1"]]["disq"]), bool(pl[m["p2"]]["disq"])
            if d1 or d2:                                   # a player who can't qualify any more: no thread, no waiting
                absent = [u for u, d in ((m["p1"], d1), (m["p2"], d2)) if d]
                winner = None if len(absent) == 2 else (m["p2"] if d1 else m["p1"])
                await self.finish_walkover(m, winner, absent, "no-show earlier (disqualified from the group stage)", count_strike=False)
                return
        ch = await self._channel(t)
        if ch is None:
            return
        n1, n2 = pl[m["p1"]]["name"], pl[m["p2"]]["name"]
        try:
            thread = await ch.create_thread(name=f"{_lbl(m)}: {TI.clean_name(n1, 20)} vs {TI.clean_name(n2, 20)}"[:95],
                                            type=discord.ChannelType.public_thread, auto_archive_duration=1440)
        except discord.HTTPException as e:
            print(f"[tournament] thread for match {m['id']} failed: {type(e).__name__}: {e}")
            return
        deadline = max(m["slot_ts"], now) + _ready_min(t) * 60
        claimed = await asyncio.to_thread(
            run, "UPDATE tourney_matches SET status = 'ready', thread_id = ?, deadline_ts = ? WHERE id = ? AND status = 'pending'",
            (thread.id, deadline, m["id"]))
        if not claimed:
            return
        m = await asyncio.to_thread(get_m, m["id"])
        view = ReadyView(self, m["id"])
        msg = await thread.send(content=f"<@{m['p1']}> <@{m['p2']}>", embed=await self._ready_embed(t, m), view=view,
                                allowed_mentions=discord.AllowedMentions(users=True))
        await asyncio.to_thread(run, "UPDATE tourney_matches SET msg_id = ? WHERE id = ?", (msg.id, m["id"]))
        if m["ready1"] and m["ready2"]:   # both checked in early by message: start right away
            await self._start_if_both_ready(thread, m["id"], msg)

    async def _start_if_both_ready(self, thread, mid: int, msg=None):
        """Both players are ready (button or early message): start the match now.
        A player who is busy in another match is set back to not-ready and told so."""
        from squad_cog import _in_match
        m = await asyncio.to_thread(get_m, mid)
        t = await asyncio.to_thread(get_t, m["tid"]) if m else None
        if m is None or t is None or m["status"] != "ready" or not (m["ready1"] and m["ready2"]):
            return
        if mid in self._launching:
            return
        busy = [u for u in (m["p1"], m["p2"]) if _in_match(self.bot, u)]
        if busy:
            for u in busy:
                col = "ready1" if u == m["p1"] else "ready2"
                await asyncio.to_thread(run, f"UPDATE tourney_matches SET {col} = 0 WHERE id = ?", (mid,))
            m = await asyncio.to_thread(get_m, mid)
            try:
                await thread.send(" ".join(f"<@{u}>" for u in busy) + " is still in another match. Finish it, then press **Ready** here.",
                                  allowed_mentions=discord.AllowedMentions(users=True))
                if msg is not None:
                    await msg.edit(embed=await self._ready_embed(t, m))
            except discord.HTTPException:
                pass
            return
        self._launching.add(mid)
        try:
            started = await asyncio.to_thread(
                run, "UPDATE tourney_matches SET status = 'live', started_ts = ? WHERE id = ? AND status = 'ready'", (time.time(), mid))
            if not started:
                return
            try:
                if msg is not None:
                    await msg.edit(content=None, embed=discord.Embed(title="✅ Both players are here", description="The match starts now.",
                                                                     color=discord.Color.green()), view=None)
            except discord.HTTPException:
                pass
            await self._launch(thread, m, t)
        finally:
            self._launching.discard(mid)

    # ── check-in by message: any message in the tournament channel in the first 30 minutes ──
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or message.guild is None:
            return
        try:
            await self._early_checkin(message)
        except Exception as e:
            print(f"[tournament] early check-in failed: {type(e).__name__}: {e}")

    async def _early_checkin(self, message: discord.Message):
        uid, now = message.author.id, time.time()
        m = await asyncio.to_thread(
            q_one, "SELECT m.* FROM tourney_matches m JOIN tourney t ON t.id = m.tid "
                   "WHERE t.channel_id = ? AND t.status IN ('groups','knockout') AND (m.p1 = ? OR m.p2 = ?) AND ("
                   " (m.status = 'pending' AND m.slot_ts - (CASE WHEN t.test THEN ? ELSE ? END) <= ? AND m.slot_ts > ?)"
                   " OR (m.status = 'ready' AND m.deadline_ts > ?)) "
                   "ORDER BY m.slot_ts LIMIT 1",
            (message.channel.id, uid, uid, TEST_EARLY_MINUTES * 60, EARLY_CHECKIN_MINUTES * 60, now, now, now))
        if m is None:
            return
        col = "ready1" if uid == m["p1"] else "ready2"
        if m[col]:
            return
        t = await asyncio.to_thread(get_t, m["tid"])
        problem = await asyncio.to_thread(self._xi_problem_after_restore, m, uid, t["overs"])
        if problem:
            await message.reply(f"Your XI {problem}. Fix it, then send a message again.", mention_author=False)
            return
        from squad_cog import _in_match
        if m["status"] == "ready" and _in_match(self.bot, uid):
            await message.reply("Finish your other match first, then send a message again.", mention_author=False)
            return
        await asyncio.to_thread(run, f"UPDATE tourney_matches SET {col} = 1 WHERE id = ? AND status IN ('pending','ready')", (m["id"],))
        m = await asyncio.to_thread(get_m, m["id"])
        try:
            await message.add_reaction("✅")
        except discord.HTTPException:
            pass
        if m["status"] == "ready":        # thread already open: tick him on the Ready card, start if both are here
            thread = self.bot.get_channel(m["thread_id"]) if m["thread_id"] else None
            msg = None
            if thread is not None and m["msg_id"]:
                try:
                    msg = await thread.fetch_message(m["msg_id"])
                    await msg.edit(embed=await self._ready_embed(t, m))
                except discord.HTTPException:
                    msg = None
            if m["ready1"] and m["ready2"] and thread is not None:
                await self._start_if_both_ready(thread, m["id"], msg)
            elif thread is not None:
                opp = m["p2"] if uid == m["p1"] else m["p1"]
                try:
                    await message.reply(f"✅ You are checked in. The match starts as soon as <@{opp}> is here "
                                        f"(or at <t:{int(m['deadline_ts'])}:t>, with the bot playing for whoever is missing).",
                                        mention_author=False, allowed_mentions=discord.AllowedMentions.none())
                except discord.HTTPException:
                    pass
            return
        if m["ready1"] and m["ready2"]:
            await self._open_match(m, now)     # makes the thread and starts the match at once
        else:
            opp = m["p2"] if uid == m["p1"] else m["p1"]
            try:
                await message.reply(f"✅ You are checked in. The match starts as soon as <@{opp}> sends a message here "
                                    f"(or at <t:{int(m['slot_ts'])}:t> with the Ready button).",
                                    mention_author=False, allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                pass

    async def _ready_embed(self, t, m, extra: str = "") -> discord.Embed:
        names = await asyncio.to_thread(names_of, m["tid"])
        r1, r2 = bool(m["ready1"]), bool(m["ready2"])
        dl = int(m["deadline_ts"])
        e = discord.Embed(
            title=f"🏏 {_lbl(m)}: {esc(names.get(m['p1'], '?'))} vs {esc(names.get(m['p2'], '?'))}",
            color=discord.Color.gold(),
            description=(f"{extra}**{t['overs']} overs**, your own team.\n"
                         f"Press **Ready** (or send a message in the tournament channel) by <t:{dl}:t> (<t:{dl}:R>).\n"
                         f"Both here = the match starts at once. Not here by then = **the bot plays for you**.\n"
                         f"In the match `rcautoplay` lets the bot play for you (type it again to take over).\n\n"
                         f"{'✅' if r1 else '⏳'} <@{m['p1']}>\n{'✅' if r2 else '⏳'} <@{m['p2']}>"))
        return e

    # ── Ready button ──
    async def do_ready(self, interaction: discord.Interaction, mid: int):
        from squad_cog import _in_match
        m = await asyncio.to_thread(get_m, mid)
        if m is None or m["status"] != "ready":
            await interaction.response.send_message("This match is not waiting for Ready any more.", ephemeral=True)
            return
        uid = interaction.user.id
        if uid not in (m["p1"], m["p2"]):
            await interaction.response.send_message("This is not your match.", ephemeral=True)
            return
        t = await asyncio.to_thread(get_t, m["tid"])
        if t is None or t["status"] not in ACTIVE:
            await interaction.response.send_message("This tournament is not running.", ephemeral=True)
            return
        if time.time() > m["deadline_ts"]:
            await interaction.response.send_message("Check-in is closed. This match is being decided as a walkover.", ephemeral=True)
            return
        if _in_match(self.bot, uid):
            await interaction.response.send_message("You are still in another match. Finish it, then press Ready again.", ephemeral=True)
            return
        problem = await asyncio.to_thread(self._xi_problem_after_restore, m, uid, t["overs"])
        if problem:
            await interaction.response.send_message(f"Your XI {problem}. Fix it and press Ready again.", ephemeral=True)
            return
        col = "ready1" if uid == m["p1"] else "ready2"
        await asyncio.to_thread(run, f"UPDATE tourney_matches SET {col} = 1 WHERE id = ? AND status = 'ready'", (mid,))
        m = await asyncio.to_thread(get_m, mid)
        if m["ready1"] and m["ready2"]:
            await interaction.response.edit_message(embed=await self._ready_embed(t, m))
            await self._start_if_both_ready(interaction.channel, mid, interaction.message)
            return
        await interaction.response.edit_message(embed=await self._ready_embed(t, m))

    def _xi_problem_after_restore(self, m, uid: int, overs: int) -> str | None:
        """Tournament XI lock (only when XI_LOCK is on): if the player changed his XI after the draw,
        put the registered XI back. With the lock off, his current XI is used as it is."""
        if not XI_LOCK:
            return sl.xi_problem_for_match(uid, overs)
        pl = q_one("SELECT xi_json FROM tourney_players WHERE tid = ? AND user_id = ?", (m["tid"], uid))
        snap = json.loads(pl["xi_json"] or "{}") if pl else {}
        if snap:
            keys = [snap[k] for k in sorted(snap, key=int)]
            cur = economy.get_xi(uid)
            cur_keys = [cur[k] for k in sorted(cur)]
            if [str(a).strip().lower() for a in keys] != [str(b).strip().lower() for b in cur_keys]:
                economy.set_full_xi(uid, keys)              # best effort; if a card is gone the check below tells him
        return sl.xi_problem_for_match(uid, overs)

    async def _launch(self, thread, m, t, autoplay: set | None = None):
        from views import active_games, start_toss
        from game import GameState
        from data import random_match_conditions
        names = await asyncio.to_thread(names_of, m["tid"])
        guild = thread.guild
        mem1, mem2 = await self._member(guild, m["p1"]), await self._member(guild, m["p2"])
        if mem1 is None or mem2 is None:
            await thread.send("A player is not in the server any more. The owner can use `/tournament forfeit`.")
            return
        try:
            game = GameState(thread.id, mem1, mem2, t["overs"])
            for uid in (m["p1"], m["p2"]):
                game.teams[uid] = sl.build_match_team(uid)
                game.team_pks[uid] = []
                game.impact_subs_pool[uid] = sl.build_impact_subs_players(uid)
                game.impact_used[uid] = False
            game.tournament = {"tid": m["tid"], "match_id": m["id"]}
            if autoplay:
                from views import autoplay_ids
                autoplay_ids(game).update(autoplay)
            cond = random_match_conditions()
            game.conditions = cond
            game.pitch_type = cond["pitch_type"]
            active_games[thread.id] = game
            t1, t2 = game.teams[m["p1"]], game.teams[m["p2"]]
            e = discord.Embed(title=f"🏆 {_lbl(m)}", color=discord.Color.gold(),
                              description=(f"**{esc(names.get(m['p1'], mem1.display_name))}** ({esc(str(t1.get('name', '')))})\n"
                                           f"OVR **{t1.get('ovr', '?')}**  |  Chem **{t1.get('chem', '?')}**\n\n"
                                           f"**{esc(names.get(m['p2'], mem2.display_name))}** ({esc(str(t2.get('name', '')))})\n"
                                           f"OVR **{t2.get('ovr', '?')}**  |  Chem **{t2.get('chem', '?')}**\n\n"
                                           f"**{t['overs']} overs**  |  {cond.get('venue', '')}  |  {cond.get('weather_emoji', '')} {cond.get('weather', '')}"))
            if cond.get("gif_url"):
                e.set_image(url=cond["gif_url"])
            await thread.send(embed=e)
            await start_toss(thread, game)
        except Exception as ex:
            print(f"[tournament] launch failed: {type(ex).__name__}: {ex}")
            active_games.pop(thread.id, None)
            await self._reset_to_ready(m, time.time(), "Could not start the match (bot problem). Nobody loses for this.")

    # ── check-in deadline: no-shows ──
    async def _check_checkins(self, now: float):
        rows = await asyncio.to_thread(
            q_all, "SELECT m.* FROM tourney_matches m JOIN tourney t ON t.id = m.tid WHERE m.status = 'ready' "
                   "AND m.deadline_ts <= ? AND t.status IN ('groups','knockout')", (now,))
        for m in rows:
            if m["id"] in self._launching:
                continue
            r1, r2 = bool(m["ready1"]), bool(m["ready2"])
            thread = self.bot.get_channel(m["thread_id"]) if m["thread_id"] else None
            if thread is None and m["thread_id"]:
                try:
                    thread = await self.bot.fetch_channel(m["thread_id"])
                except discord.HTTPException:
                    thread = None
            if r1 and r2 and thread is not None:
                await self._start_if_both_ready(thread, m["id"])
                continue
            if thread is not None and BOT_PLAYS_ABSENT:
                await self._start_with_bot(thread, m, [u for u, r in ((m["p1"], r1), (m["p2"], r2)) if not r])
                continue
            if r1 and not r2:
                await self.finish_walkover(m, m["p1"], [m["p2"]], "did not press Ready in time")
            elif r2 and not r1:
                await self.finish_walkover(m, m["p2"], [m["p1"]], "did not press Ready in time")
            else:
                await self.finish_walkover(m, None, [m["p1"], m["p2"]], "nobody pressed Ready in time")

    async def _start_with_bot(self, thread, m, absent: list[int]):
        """30 minutes are over: start the match anyway; the bot plays (autoplay) for every player who is not here.
        A missing player whose XI can't play loses by walkover (the old rule), never the one who came."""
        from squad_cog import _in_match
        t = await asyncio.to_thread(get_t, m["tid"])
        mid = m["id"]
        if mid in self._launching:
            return
        bad = []
        for uid in (m["p1"], m["p2"]):
            problem = await asyncio.to_thread(self._xi_problem_after_restore, m, uid, t["overs"])
            if problem:
                bad.append(uid)
        if bad:
            if len(bad) == 2:
                await self.finish_walkover(m, None, bad, "no playable XI", count_strike=False)
            else:
                other = m["p2"] if bad[0] == m["p1"] else m["p1"]
                await self.finish_walkover(m, other, bad, "no playable XI", count_strike=False)
            return
        auto = set(absent) | {u for u in (m["p1"], m["p2"]) if _in_match(self.bot, u)}   # busy elsewhere = bot plays too
        self._launching.add(mid)
        try:
            started = await asyncio.to_thread(
                run, "UPDATE tourney_matches SET status = 'live', started_ts = ? WHERE id = ? AND status = 'ready'", (time.time(), mid))
            if not started:
                return
            m = await asyncio.to_thread(get_m, mid)
            who = " and ".join(f"<@{u}>" for u in (m["p1"], m["p2"]) if u in auto)
            note = ("Nobody came, so the **bot plays both sides**." if len(auto) == 2 else
                    f"{who} is not here, so the **bot plays for them**. Type `rcautoplay` here any time to take over.")
            try:
                if m["msg_id"]:
                    msg = await thread.fetch_message(m["msg_id"])
                    await msg.edit(content=None, embed=discord.Embed(title="⏰ Time is up", description=f"{note}\nThe match starts now.",
                                                                     color=discord.Color.orange()), view=None)
                else:
                    await thread.send(note)
            except discord.HTTPException:
                pass
            await self._launch(thread, m, t, autoplay=auto)
        finally:
            self._launching.discard(mid)

    # ── results ──
    async def finish_walkover(self, m, winner: int | None, absent: list[int], why: str, count_strike: bool = True):
        """winner None = both lose (group) / better group rank goes through (knockouts)."""
        m = await asyncio.to_thread(get_m, m["id"])
        if m is None or m["status"] == "done":
            return
        t = await asyncio.to_thread(get_t, m["tid"])
        names = await asyncio.to_thread(names_of, m["tid"])
        double = False
        note = why
        if winner is None:
            if m["stage"] == "G":
                double = True
            else:
                seeds = json.loads(t["seeds_json"] or "{}")
                winner = min((m["p1"], m["p2"]), key=lambda u: (seeds.get(str(u), 999), u))
                note = f"{why}. {esc(names.get(winner, '?'))} goes through on group rank"
        done = await asyncio.to_thread(
            run, "UPDATE tourney_matches SET status = 'done', winner = ?, walkover = 1, double_loss = ?, note = ? "
                 "WHERE id = ? AND status != 'done'", (winner, 1 if double else 0, note, m["id"]))
        if not done:
            return
        newly_disq = []
        if count_strike:
            for uid in absent:
                await asyncio.to_thread(run, "UPDATE tourney_players SET noshows = noshows + 1 WHERE tid = ? AND user_id = ?", (m["tid"], uid))
                if m["stage"] == "G":
                    row = await asyncio.to_thread(q_one, "SELECT noshows, disq FROM tourney_players WHERE tid = ? AND user_id = ?", (m["tid"], uid))
                    if row and row["noshows"] >= STRIKES_TO_DISQUALIFY and not row["disq"]:
                        await asyncio.to_thread(run, "UPDATE tourney_players SET disq = 1 WHERE tid = ? AND user_id = ?", (m["tid"], uid))
                        newly_disq.append(uid)
        ch = await self._channel(t)
        if ch is not None:
            if winner is not None:
                loser = m["p2"] if winner == m["p1"] else m["p1"]
                text = (f"**{esc(names.get(winner, '?'))}** wins by walkover. "
                        f"**{esc(names.get(loser, '?'))}**: {why}.")
                if m["stage"] != "G" and "goes through" in note:
                    text = f"Both players missed the match. {note}."
            else:
                text = (f"Nobody turned up: **{esc(names.get(m['p1'], '?'))}** and **{esc(names.get(m['p2'], '?'))}** both lose "
                        f"(no points).")
            for u in newly_disq:
                text += f"\n⚠️ **{esc(names.get(u, '?'))}** now has {STRIKES_TO_DISQUALIFY} no-shows and can't qualify from the group stage."
            e = discord.Embed(title=f"⚠️ Walkover: {_lbl(m)}", description=text, color=discord.Color.orange())
            await ch.send(embed=e)
            if m["stage"] == "G":
                await self._post_group_table(ch, t, m["grp"])
        thread = self.bot.get_channel(m["thread_id"]) if m["thread_id"] else None
        if thread is not None:
            try:
                await thread.send("This match is closed (walkover).")
                if m["msg_id"]:
                    msg = await thread.fetch_message(m["msg_id"])
                    await msg.edit(view=None)
            except discord.HTTPException:
                pass
        await self.progress(m["tid"])

    def _kill_game(self, thread_id: int):
        from views import active_games
        game = active_games.pop(thread_id, None)
        if game is not None:
            game._afk_sent = True
            game.__dict__["_match_finished"] = True
            game.__dict__["_record_saved"] = True

    async def on_match_end(self, channel, game):
        """Called by views.py when a tournament match is over."""
        info = game.__dict__.get("tournament") or {}
        m = await asyncio.to_thread(get_m, info.get("match_id", 0))
        if m is None or m["status"] == "done":
            return
        t = await asyncio.to_thread(get_t, m["tid"])
        names = await asyncio.to_thread(names_of, m["tid"])
        inn1, inn2 = game.bowling_user_id, game.batting_user_id        # same meaning as in _save_match_record
        full = game.overs * 6

        def eff(i):
            return full if game.wickets[i] >= 10 else game.legal_balls[i]
        side = {inn1: (game.runs[0], eff(0), game.wickets[0], game.legal_balls[0]),
                inn2: (game.runs[1], eff(1), game.wickets[1], game.legal_balls[1])}
        idx = game.winner_index()
        tied = idx is None
        winner = None if tied else (inn2 if idx == 1 else inn1)
        note = ""
        if tied and m["stage"] != "G":
            seeds = json.loads(t["seeds_json"] or "{}")
            winner = min((m["p1"], m["p2"]), key=lambda u: (seeds.get(str(u), 999), u))
            note = f"Match tied. {esc(names.get(winner, '?'))} goes through on group rank."
        p1, p2 = side.get(m["p1"], (0, 0, 0, 0)), side.get(m["p2"], (0, 0, 0, 0))
        done = await asyncio.to_thread(
            run, "UPDATE tourney_matches SET status = 'done', winner = ?, p1_runs = ?, p1_balls = ?, p2_runs = ?, p2_balls = ?, note = ? "
                 "WHERE id = ? AND status != 'done'", (winner, p1[0], p1[1], p2[0], p2[1], note, m["id"]))
        if not done:
            return
        ch = await self._channel(t)
        if ch is not None:
            def line(u):
                r, _, w, lb = side.get(u, (0, 0, 0, 0))
                return f"**{esc(names.get(u, '?'))}** {r}/{w} ({_balls_text(lb)})"
            wname = esc(names.get(winner, '?')) if winner is not None else ""
            if tied:
                head = "🤝 Match tied. 1 point each." if m["stage"] == "G" else "🤝 Match tied."
            elif game.runs[0] == game.runs[1]:
                _sw = game.tie_break()[1]
                head = (f"🏆 **{wname}** won {_sw}" if game.__dict__.get("super_over")
                        else f"🏆 **{wname}** won the tie-break (boundaries / wickets)")
            elif idx == 1:
                head = f"🏆 **{wname}** won by **{10 - game.wickets[1]}** wickets"
            else:
                head = f"🏆 **{wname}** won by **{game.runs[0] - game.runs[1]}** runs"
            e = discord.Embed(title=f"🏏 Result: {_lbl(m)}", color=discord.Color.green(),
                              description=f"{head}\n{line(m['p1'])}\n{line(m['p2'])}" + (f"\n{note}" if note else ""))
            await ch.send(embed=e)
            if m["stage"] == "G":
                await self._post_group_table(ch, t, m["grp"])
        await self.progress(m["tid"])

    async def on_afk(self, channel, game, leaver_id):
        info = game.__dict__.get("tournament") or {}
        m = await asyncio.to_thread(get_m, info.get("match_id", 0))
        if m is None or m["status"] == "done":
            return
        if leaver_id is None or leaver_id not in (m["p1"], m["p2"]):
            # Can't tell who left: nobody is punished. The match is played again (new Ready button);
            # whoever doesn't press Ready this time loses. The owner can still use /tournament forfeit.
            await self._reset_to_ready(m, time.time(), "The match stopped and I can't tell who left, so it is played again. "
                                                       "Owner: `/tournament forfeit` if you know who left.")
            return
        winner = m["p2"] if leaver_id == m["p1"] else m["p1"]
        await self.finish_walkover(m, winner, [leaver_id], "left the match midway")

    async def _post_group_table(self, ch, t, gname: str):
        names = await asyncio.to_thread(names_of, t["id"])
        rows = await asyncio.to_thread(_group_table, t["id"], gname)
        e = discord.Embed(title=f"📊 Group {gname}", description=_table_text(rows, names), color=discord.Color.blurple())
        e.set_footer(text="W 2 pts, Tie 1, Loss 0, then NRR. * = can't qualify (no-shows)")
        await ch.send(embed=e)

    # ── moving the tournament forward ──
    async def progress(self, tid: int):
        async with self._lock:
            t = await asyncio.to_thread(get_t, tid)
            if t is None or t["status"] not in ACTIVE:
                return
            ms = await asyncio.to_thread(q_all, "SELECT * FROM tourney_matches WHERE tid = ? ORDER BY id", (tid,))
            by_stage: dict[str, list] = {}
            for m in ms:
                by_stage.setdefault(m["stage"], []).append(m)

            def all_done(stage):
                return bool(by_stage.get(stage)) and all(m["status"] == "done" for m in by_stage[stage])

            if t["status"] == "groups":
                if all_done("G"):
                    await self._finish_groups(t, by_stage["G"])
                return
            if "QF" in by_stage and "SF" not in by_stage and all_done("QF"):
                qf = sorted(by_stage["QF"], key=lambda x: x["bno"])
                wins = [self._win(m) for m in qf]
                if len(qf) == 2:                              # three groups: the 2 best group winners were resting
                    seeds = json.loads(t["seeds_json"] or "{}")
                    byes = sorted((int(u) for u in seeds), key=lambda u: seeds[str(u)])[:2]
                    pairs = L.bye_semis(byes, wins, json.loads(t["groups_json"] or "{}"))
                else:
                    pairs = L.next_round_pairs(wins)
                await self._make_knockout(t, "SF", pairs, max(m["slot_ts"] for m in qf))
            elif "SF" in by_stage and "F" not in by_stage and all_done("SF"):
                sf = sorted(by_stage["SF"], key=lambda x: x["bno"])
                last = max(m["slot_ts"] for m in sf)
                await self._make_knockout(t, "3P", [(self._lose(sf[0]), self._lose(sf[1]))], last, announce=False)
                await self._make_knockout(t, "F", [(self._win(sf[0]), self._win(sf[1]))], last)
            elif "F" in by_stage and "3P" in by_stage and all_done("F") and all_done("3P"):
                await asyncio.to_thread(run, "UPDATE tourney SET status = 'finishing' WHERE id = ? AND status = 'knockout'", (tid,))
            elif "F" in by_stage and "3P" not in by_stage and "SF" not in by_stage and all_done("F"):   # 2-player test
                await asyncio.to_thread(run, "UPDATE tourney SET status = 'finishing' WHERE id = ? AND status = 'knockout'", (tid,))
        t = await asyncio.to_thread(get_t, tid)
        if t is not None and t["status"] == "finishing":
            await self._pay_and_announce(tid)

    @staticmethod
    def _win(m) -> int:
        return m["winner"]

    @staticmethod
    def _lose(m) -> int:
        return m["p2"] if m["winner"] == m["p1"] else m["p1"]

    async def _finish_groups(self, t, group_matches: list):
        tid = t["id"]
        names = await asyncio.to_thread(names_of, tid)
        groups = json.loads(t["groups_json"] or "{}")
        disq = {p["user_id"] for p in await asyncio.to_thread(players_of, tid) if p["disq"]}
        size = len(next(iter(groups.values())))
        take = L.qualify_count(len(groups), tid, size)
        quals: dict[str, list[int]] = {}
        seeds_rows = []
        tables = []
        for gname, ids in groups.items():
            rows = L.standings(ids, _group_results(tid, ids), disq)
            q = L.qualifiers(rows, take)
            quals[gname] = q
            for pos, rid in enumerate(q):
                r = next(x for x in rows if x["id"] == rid)
                seeds_rows.append((pos, -r["pts"], -r["nrr"], rid))
            tables.append((gname, rows))
        seeds_rows.sort()
        order = [rid for _, _, _, rid in seeds_rows]
        three = L.three_group_quarters(tables) if len(groups) == 3 else None
        if three:
            order = three[1]
        seeds = {str(rid): i + 1 for i, rid in enumerate(order)}
        await asyncio.to_thread(run, "UPDATE tourney SET seeds_json = ? WHERE id = ?", (json.dumps(seeds), tid))
        ch = await self._channel(t)
        if ch is not None:
            embeds = [discord.Embed(title="🏁 Group stage finished", color=discord.Color.gold(),
                                    description="Final group tables. " + L.qualify_text(len(groups), tid, size))]
            for gname, rows in tables:
                embeds.append(discord.Embed(title=f"Group {gname}", description=_table_text(rows, names), color=discord.Color.blurple()))
            for i in range(0, len(embeds), 4):
                await ch.send(embeds=embeds[i:i + 4])
        pairs = three[0] if three else L.knockout_pairs(len(groups), quals)
        stage = L.knockout_stage_name(len(groups), len(pairs))
        await self._make_knockout(t, stage, pairs, max(m["slot_ts"] for m in group_matches))

    async def _make_knockout(self, t, stage: str, pairs: list[tuple[int, int]], prev_slot: float, announce: bool = True):
        tid = t["id"]
        slot = (time.time() + TEST_NEXT_STAGE_MINUTES * 60 if _is_test(t)
                else L.next_day_slot(prev_slot, time.time()))

        def save():
            with economy._tx() as c:
                for i, (a, b) in enumerate(pairs):
                    c.execute("INSERT INTO tourney_matches (tid, stage, grp, rnd, bno, p1, p2, slot_ts, status) "
                              "VALUES (?, ?, '', 1, ?, ?, ?, ?, 'pending')", (tid, stage, i, a, b, slot))
                c.execute("UPDATE tourney SET status = 'knockout' WHERE id = ? AND status IN ('groups','knockout')", (tid,))
        await asyncio.to_thread(save)
        if not announce:
            return
        names = await asyncio.to_thread(names_of, tid)
        ch = await self._channel(t)
        if ch is None:
            return
        if stage == "F":
            title = "Final and 3rd place match"
            ms = await asyncio.to_thread(q_all, "SELECT * FROM tourney_matches WHERE tid = ? AND stage IN ('F','3P') ORDER BY stage", (tid,))
            card = [("", names[m["p1"]], names[m["p2"]]) for m in sorted(ms, key=lambda x: 0 if x["stage"] == "F" else 1)]
            label = "FINAL (and 3rd place match)"
        else:
            title = {"QF": "Quarter-Finals", "SF": "Semi-Finals"}[stage]
            card = [("", names[a], names[b]) for a, b in pairs]
            label = title
        rest = ""
        if stage == "QF" and len(pairs) == 2:
            seeds = json.loads((await asyncio.to_thread(get_t, tid))["seeds_json"] or "{}")
            byes = sorted((int(u) for u in seeds), key=lambda u: seeds[str(u)])[:2]
            rest = "\n\nStraight to the Semi-Finals: " + " and ".join(f"**{esc(names.get(u, '?'))}**" for u in byes) + "."
        img = await asyncio.to_thread(TI.matchday_poster, title, f"{_day_text(slot)}  |  {_clock(slot)}", card)
        e = discord.Embed(title=f"🔥 {label}", color=discord.Color.red(),
                          description=f"{_day_text(slot)}, **<t:{int(slot)}:t>**. Same rule: message the channel before the match or press Ready in time, or you lose.{rest}")
        await _send_images(ch, [("knockout.png", img)])
        await ch.send(embed=e)

    # ── prizes ──
    async def _retry_prizes(self, now: float):
        for t in await asyncio.to_thread(q_all, "SELECT id FROM tourney WHERE status = 'finishing'"):
            await self._pay_and_announce(t["id"])

    async def _pay_and_announce(self, tid: int):
        def pay():
            with economy._tx() as c:
                row = c.execute("SELECT prizes_paid, status FROM tourney WHERE id = ?", (tid,)).fetchone()
                if row is None or row["prizes_paid"] or row["status"] != "finishing":
                    return None
                f = c.execute("SELECT * FROM tourney_matches WHERE tid = ? AND stage = 'F'", (tid,)).fetchone()
                tp = c.execute("SELECT * FROM tourney_matches WHERE tid = ? AND stage = '3P'", (tid,)).fetchone()
                champ = f["winner"]
                runner = f["p2"] if f["winner"] == f["p1"] else f["p1"]
                third = tp["winner"] if tp is not None else None
                idx_cache: list = []
                out = {}
                trow = c.execute("SELECT * FROM tourney WHERE id = ?", (tid,)).fetchone()
                is_test = bool(trow and trow["test"])
                pz = _prizes(trow)
                for place, uid in ((1, champ), (2, runner), (3, third)):
                    if uid is None:
                        continue
                    if is_test:
                        out[place] = {"uid": uid, "lines": ["(test tournament, no prize)"], "pending": False}
                        continue
                    lines, pending = ranked._grant_bundle(c, uid, pz[place], f"Tournament #{tid} ({PLACE_NAME[place]})", idx_cache)
                    out[place] = {"uid": uid, "lines": lines, "pending": pending}
                c.execute("UPDATE tourney SET prizes_paid = 1, status = 'done', result_json = ? WHERE id = ?",
                          (json.dumps({str(p): v["uid"] for p, v in out.items()}), tid))
                return out
        try:
            out = await asyncio.to_thread(pay)
        except Exception as e:
            print(f"[tournament] prize payment failed (will retry): {type(e).__name__}: {e}")
            return
        if not out:
            return
        t = await asyncio.to_thread(get_t, tid)
        names = await asyncio.to_thread(names_of, tid)
        ch = await self._channel(t)
        if ch is not None:
            img = await asyncio.to_thread(TI.podium_poster, f"Tournament #{tid}", [(p, names.get(out[p]["uid"], "?")) for p in (1, 2, 3) if p in out])
            desc = []
            for p, medal in ((1, "🥇"), (2, "🥈"), (3, "🥉")):
                if p not in out:
                    continue
                desc.append(f"{medal} **{PLACE_NAME[p]}: {esc(names.get(out[p]['uid'], '?'))}**\n" + "\n".join(out[p]["lines"]))
            e = discord.Embed(title=f"🏆 Tournament #{tid} is over!", description="\n\n".join(desc) + "\n\nPrizes were added automatically.",
                              color=discord.Color.gold())
            await _send_images(ch, [("podium.png", img)])
            await ch.send(embed=e)
        for p in (1, 2, 3):
            if p not in out:
                continue
            body = [f"🏆 You finished **{PLACE_NAME[p]}** in Tournament #{tid}!", "", "**You received:**", *out[p]["lines"]]
            if out[p]["pending"]:
                body.append("\nYour squad is full or it's a duplicate: choose keep / sell / replace with `rcpending`.")
            await self._dm(out[p]["uid"], embed=discord.Embed(title="Tournament prize", description="\n".join(body), color=discord.Color.gold()))

    # ── player command ──
    @commands.command(name="rctournament", aliases=["rctable", "rcfixtures"])
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def rctournament(self, ctx: commands.Context):
        """Points table and your next match in the running tournament."""
        t = await asyncio.to_thread(active_tournament, ctx.guild.id if ctx.guild else None)
        if t is None:
            t = await asyncio.to_thread(q_one, "SELECT * FROM tourney WHERE status = 'done' ORDER BY id DESC LIMIT 1")
        if t is None:
            await ctx.send("There is no tournament right now.")
            return
        plist = await asyncio.to_thread(players_of, t["id"])
        if t["status"] == "reg":
            await ctx.send(**(await reg_payload(t, plist)))
            return
        names = {p["user_id"]: p["name"] for p in plist}
        groups = json.loads(t["groups_json"] or "{}")
        tables = []
        for gname in groups:
            tables.append((gname, await asyncio.to_thread(_group_table, t["id"], gname)))
        # next matches: everything live / ready now, else the next match day
        todo = await asyncio.to_thread(
            q_all, "SELECT * FROM tourney_matches WHERE tid = ? AND status != 'done' ORDER BY slot_ts, id", (t["id"],))
        show = []
        if todo:
            first_slot = todo[0]["slot_ts"]
            show = [m for m in todo if m["status"] in ("live", "ready") or m["slot_ts"] == first_slot][:12]
        mine = await asyncio.to_thread(
            q_all, "SELECT * FROM tourney_matches WHERE tid = ? AND status != 'done' AND (p1 = ? OR p2 = ?) ORDER BY slot_ts, id",
            (t["id"], ctx.author.id, ctx.author.id))
        my_line = ""
        if mine:
            m = mine[0]
            opp = m["p2"] if m["p1"] == ctx.author.id else m["p1"]
            my_line = f"**Your next match:** {_lbl(m)} vs **{esc(names.get(opp, '?'))}**  <t:{int(m['slot_ts'])}:F> (<t:{int(m['slot_ts'])}:R>)"

        if TABLE_IMAGE:
            try:
                png = await asyncio.to_thread(_table_png, t, tables, names, show, len(groups))
                text = []
                if show:
                    w = int(show[0]["slot_ts"])
                    text.append(f"📅 Next matches: <t:{w}:F> (<t:{w}:R>)")
                if my_line:
                    text.append(my_line)
                await ctx.send(content="\n".join(text) or None,
                               file=discord.File(io.BytesIO(png), filename=f"tournament_{t['id']}.png"))
                return
            except Exception:
                import logging
                logging.getLogger(__name__).exception("tournament table image failed, sending the embed")

        e = discord.Embed(title=f"🏆 Tournament #{t['id']}", color=discord.Color.gold(),
                          description=f"Status: **{t['status']}**  |  {t['overs']} overs  |  {t['k']} group matches each")
        for gname, rows in tables:
            e.add_field(name=f"Group {gname}", value=_table_text(rows, names)[:1000], inline=False)
        if show:
            state = {"live": "🔴 Live", "ready": "🟢 Check-in open", "pending": ""}
            lines = []
            for m in show:
                tag = state.get(m["status"], "")
                lines.append(f"{_lbl(m)}: **{esc(names.get(m['p1'], '?'))}** vs **{esc(names.get(m['p2'], '?'))}**"
                             + (f"  ·  {tag}" if tag else ""))
            when = int(show[0]["slot_ts"])
            e.add_field(name="📅 Next matches",
                        value=(f"<t:{when}:F> (<t:{when}:R>)\n" + "\n".join(lines))[:1024], inline=False)
        elif t["status"] != "done":
            e.add_field(name="📅 Next matches", value="The next round is scheduled as soon as these matches finish.", inline=False)
        if my_line:
            e.add_field(name="Your next match", value=my_line.split(":** ", 1)[1], inline=False)
        await ctx.send(embed=e)


# ── called from views.py ─────────────────────────────────────────────────────

async def after_match(channel, game) -> None:
    if _COG is not None:
        await _COG.on_match_end(channel, game)


async def after_afk(channel, game, leaver_id) -> None:
    if _COG is not None:
        await _COG.on_afk(channel, game, leaver_id)


async def setup(bot: commands.Bot):
    await bot.add_cog(TournamentCog(bot))
