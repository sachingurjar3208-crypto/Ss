"""TOTY Star Pass invite race (runs NEXT TO the normal invite event, which is not touched).

The first TOTY_WINNERS (2) members who reach TOTY_TARGET (25) counted invites win the TOTY Star Pass.
  * Invites are read from the same `invite_joins` table as invites_cog (same rules: 30+ day old accounts,
    no rejoins, no bots). The normal invite milestones keep paying exactly as before.
  * Only invites counted AFTER the race started are used (COUNT_FROM_START). Set it to False to use all invites.
  * Order = who got their 25th counted invite first. Only 2 winner rows can ever exist (primary key on slot).
  * Winner gets the premium role of the TOTY pass + the pass premium bonus credits, and a professional DM.
  * If the TOTY pass is not running yet or the role can't be given, the win is saved and retried every minute.

Setup (VPS): make the pass with /starpassmaker (pass_name "TOTY", a premium_role) -> pass_key becomes "toty".
Commands: rctotyrace (everyone: standings)   /  rctotyrace_reset is NOT provided on purpose (edit DB by hand).
Tables (economy.db): toty_race_meta (k, v), toty_race_winner (slot PK, user_id UNIQUE, won_ts, granted, season_id)
"""
from __future__ import annotations

import asyncio
import time

import discord
from discord.ext import commands, tasks

import economy
import starpass
from bot_guard import ADMIN_GUILD_ID
from security import esc

TOTY_TARGET = 25
TOTY_WINNERS = 2
TOTY_PASS_KEY = "team-of-the-year"   # pass_key of the TOTY Star Pass (season id 7)
COUNT_FROM_START = True         # True = only invites counted after the race began
CHECK_SECONDS = 60


def _db():
    conn = economy._conn()
    conn.execute("CREATE TABLE IF NOT EXISTS toty_race_meta (k TEXT PRIMARY KEY, v REAL)")
    conn.execute("CREATE TABLE IF NOT EXISTS toty_race_winner (slot INTEGER PRIMARY KEY, user_id INTEGER UNIQUE, "
                 "won_ts REAL, granted INTEGER NOT NULL DEFAULT 0, season_id INTEGER, dm_sent INTEGER NOT NULL DEFAULT 0)")
    conn.execute("INSERT OR IGNORE INTO toty_race_meta (k, v) VALUES ('start_ts', ?)", (time.time(),))
    return conn


def _start_ts(conn) -> float:
    return float(conn.execute("SELECT v FROM toty_race_meta WHERE k = 'start_ts'").fetchone()["v"])


def standings(limit: int = 10) -> list[tuple[int, int, float | None]]:
    """[(user_id, counted_invites, ts_of_target_invite or None)] best first."""
    conn = _db()
    try:
        since = _start_ts(conn) if COUNT_FROM_START else 0.0
        rows = conn.execute("SELECT inviter_id, counted_ts FROM invite_joins WHERE status = 'counted' "
                            "AND inviter_id IS NOT NULL AND counted_ts >= ? ORDER BY inviter_id, counted_ts",
                            (since,)).fetchall()
    finally:
        conn.close()
    by: dict[int, list[float]] = {}
    for r in rows:
        by.setdefault(int(r["inviter_id"]), []).append(float(r["counted_ts"] or 0))
    out = [(u, len(t), t[TOTY_TARGET - 1] if len(t) >= TOTY_TARGET else None) for u, t in by.items()]
    out.sort(key=lambda x: (x[2] is None, x[2] or 0, -x[1]))
    return out[:limit]


def claim_winners() -> list[int]:
    """Gives free winner slots to members who reached the target, earliest first. Returns NEW winners."""
    conn = _db()
    new = []
    try:
        conn.execute("BEGIN IMMEDIATE")
        taken = {int(r["user_id"]) for r in conn.execute("SELECT user_id FROM toty_race_winner")}
        free = [s for s in range(1, TOTY_WINNERS + 1)
                if conn.execute("SELECT 1 FROM toty_race_winner WHERE slot = ?", (s,)).fetchone() is None]
        conn.commit()
    finally:
        conn.close()
    if not free:
        return []
    for uid, n, ts in standings(TOTY_WINNERS + 20):
        if not free:
            break
        if ts is None or uid in taken:
            continue
        conn = _db()
        try:
            cur = conn.execute("INSERT OR IGNORE INTO toty_race_winner (slot, user_id, won_ts) VALUES (?, ?, ?)",
                               (free[0], uid, ts))
            if cur.rowcount:
                new.append(uid)
                free.pop(0)
                taken.add(uid)
        finally:
            conn.close()
    return new


def pending_winners() -> list[int]:
    conn = _db()
    try:
        return [int(r["user_id"]) for r in conn.execute(
            "SELECT user_id FROM toty_race_winner WHERE granted = 0 OR dm_sent = 0 ORDER BY slot")]
    finally:
        conn.close()


def winner_state(uid: int):
    conn = _db()
    try:
        return conn.execute("SELECT * FROM toty_race_winner WHERE user_id = ?", (uid,)).fetchone()
    finally:
        conn.close()


def winner_slots() -> dict[int, int]:
    conn = _db()
    try:
        return {int(r["user_id"]): int(r["slot"]) for r in conn.execute("SELECT user_id, slot FROM toty_race_winner")}
    finally:
        conn.close()


def mark(uid: int, **cols) -> None:
    conn = _db()
    try:
        sets = ", ".join(f"{k} = ?" for k in cols)
        conn.execute(f"UPDATE toty_race_winner SET {sets} WHERE user_id = ?", (*cols.values(), uid))
    finally:
        conn.close()


def record_pass_for_expiry(uid: int, season: dict, role_id: int) -> None:
    """Same record the RCP store writes, so the existing expiry loop takes the role back when the pass ends."""
    with economy._tx() as conn:
        economy._ensure_pass_buys(conn)
        conn.execute("INSERT OR IGNORE INTO rcp_pass_buy (user_id, season_id, role_id, cost, ends_at, ts) "
                     "VALUES (?, ?, ?, 0, ?, ?)", (uid, season["id"], role_id, season["end_ts"], time.time()))


class TotyInviteRace(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        await asyncio.to_thread(lambda: _db().close())
        self.loop.start()

    async def cog_unload(self):
        self.loop.cancel()

    @tasks.loop(seconds=CHECK_SECONDS)
    async def loop(self):
        try:
            await asyncio.to_thread(claim_winners)
            for uid in await asyncio.to_thread(pending_winners):
                await self._deliver(uid)
        except Exception as e:
            print(f"[toty-race] check failed: {type(e).__name__}: {e}")

    @loop.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    async def _deliver(self, uid: int):
        st = await asyncio.to_thread(winner_state, uid)
        if st is None:
            return
        season = await asyncio.to_thread(starpass.get_active_season, TOTY_PASS_KEY)
        if not st["granted"]:
            guild = self.bot.get_guild(ADMIN_GUILD_ID)
            if season is None or guild is None:
                print(f"[toty-race] winner {uid} waiting: TOTY pass '{TOTY_PASS_KEY}' is not running")
                return
            role = guild.get_role(int(season["premium_role"]))
            member = guild.get_member(uid)
            if role is None or member is None:
                print(f"[toty-race] winner {uid} waiting: role or member not found")
                return
            try:
                if role not in member.roles:
                    await member.add_roles(role, reason="TOTY invite race winner")
            except discord.HTTPException as e:
                print(f"[toty-race] role give failed for {uid}: {e}")
                return
            await asyncio.to_thread(record_pass_for_expiry, uid, season, role.id)
            await asyncio.to_thread(starpass.grant_premium_bonus, uid, TOTY_PASS_KEY)
            await asyncio.to_thread(mark, uid, granted=1, season_id=season["id"])
            print(f"[toty-race] {uid} won the TOTY Star Pass (slot {st['slot']})")
        if not st["dm_sent"] or not st["granted"]:
            if await self._dm(uid, season):
                await asyncio.to_thread(mark, uid, dm_sent=1)

    async def _dm(self, uid: int, season: dict | None) -> bool:
        ends = f"\nYour pass is active until <t:{int(season['end_ts'])}:F>." if season else ""
        embed = discord.Embed(
            title="Congratulations! TOTY Star Pass Unlocked",
            description=("Thank you for your outstanding support in growing **Rush Cricket**.\n\n"
                         f"You were among the **first {TOTY_WINNERS} members** to reach **{TOTY_TARGET} invites** "
                         "in the TOTY Star Pass Invite Event, and your reward has been delivered.\n\n"
                         "**Reward:** TOTY (Team of the Season) Star Pass, Premium Edition\n"
                         f"The Premium role and your bonus credits have been added to your account.{ends}\n\n"
                         "Open it any time with `rcstarpass team-of-the-year`. If anything looks wrong, please open a ticket."),
            color=0xF4C452)
        try:
            user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            await user.send(embed=embed)
            return True
        except (discord.Forbidden, discord.HTTPException, discord.NotFound):
            return False

    @commands.command(name="rctotyrace", aliases=["totyrace"])
    async def rctotyrace(self, ctx: commands.Context):
        """TOTY Star Pass invite race standings."""
        rows = await asyncio.to_thread(standings, 5)
        won = await asyncio.to_thread(winner_slots)
        lines = [f"First **{TOTY_WINNERS}** members to reach **{TOTY_TARGET}** invites win the **TOTY Star Pass**.",
                 f"Winners so far: **{len(won)}/{TOTY_WINNERS}**", ""]
        for i, (uid, n, _) in enumerate(rows, 1):
            m = ctx.guild.get_member(uid) if ctx.guild else None
            tag = " 🏆" if uid in won else ""
            lines.append(f"`{i}.` {esc(m.display_name) if m else uid} — **{min(n, TOTY_TARGET)}/{TOTY_TARGET}**{tag}")
        if not rows:
            lines.append("No invites counted yet. Be the first!")
        await ctx.send(embed=discord.Embed(title="TOTY Star Pass Invite Race", description="\n".join(lines),
                                           color=0xF4C452))


async def setup(bot: commands.Bot):
    await bot.add_cog(TotyInviteRace(bot))
