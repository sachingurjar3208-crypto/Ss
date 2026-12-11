"""Message rewards (main server only), resets every month.

Every real message a member sends in the main server counts. When they reach a tier the rewards are
given automatically and DM'd. Everything resets on the 1st of every month (IST): counts start from 0
again and every tier can be earned again. Each tier pays only ONCE per month.

Counting rules (so nobody can farm it):
  * bots, commands (rcdaily, rcclaim ...), very short messages (< MIN_CHARS) and the same text twice in a row don't count
  * at most one message per MIN_GAP_SECONDS counts per person
  * banned users don't count
  * a player needs a team (rcdebut) to RECEIVE the items. Messages count before that, and the rewards are
    paid as soon as they debut.

Player command: rcmessages [@user]   (aliases: rcmsgs, rcmsg)

Tables (economy.db, created automatically):
    msg_counts   (user_id, month) -> count
    msg_rewards  (user_id, month, tier) rewards already paid
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone

import discord
from discord.ext import commands, tasks

import economy
import emojis
import ranked
import security
from bot_guard import ADMIN_GUILD_ID
from security import esc

# ── settings ─────────────────────────────────────────────────────────────────
IST = timezone(timedelta(hours=5, minutes=30))     # the month changes at 00:00 IST
MIN_CHARS = 5                                       # shorter messages ("ok", "hi") don't count
MIN_GAP_SECONDS = 8                                 # max 1 counted message per person per 8 seconds
COUNT_CHANNEL_IDS: set[int] = set()                 # empty = every channel. Put channel ids here to count only those
FLUSH_SECONDS = 20                                  # counts are saved to the database every 20 s (keeps the bot fast)
WAITING_CHECK_MINUTES = 10                          # pays players who reached a tier before they had a team

# messages -> rewards. "vouchers": n, "card": (min OVR, max OVR)
TIERS: list[tuple[int, dict]] = [
    (5,      {"vouchers": 1}),                                   # welcome reward + the DM explaining the system
    (500,    {"vouchers": 1}),
    (1_000,  {"vouchers": 3,  "card": (80, 82)}),
    (3_000,  {"vouchers": 5,  "card": (82, 85)}),
    (5_000,  {"vouchers": 8,  "card": (84, 85)}),
    (7_500,  {"vouchers": 10, "card": (85, 89)}),
    (10_000, {"vouchers": 15, "card": (89, 93)}),
]


def _reward_line(spec: dict) -> str:
    parts = []
    if spec.get("vouchers"):
        n = spec["vouchers"]
        parts.append(f"{emojis.VOUCHER} {n} Voucher{'s' if n > 1 else ''}")
    if spec.get("card"):
        lo, hi = spec["card"]
        parts.append(f"🎴 {lo}-{hi} OVR card")
    return "  +  ".join(parts)


# ── time ─────────────────────────────────────────────────────────────────────

def month_key() -> str:
    return datetime.now(IST).strftime("%Y-%m")


def next_reset_ts() -> int:
    now = datetime.now(IST)
    first = (now.replace(day=1, hour=0, minute=0, second=0, microsecond=0) + timedelta(days=32)).replace(day=1)
    return int(first.timestamp())


# ── database ─────────────────────────────────────────────────────────────────

def _db():
    conn = economy._conn()
    conn.execute("""CREATE TABLE IF NOT EXISTS msg_counts (
        user_id INTEGER, month TEXT, count INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (user_id, month))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS msg_rewards (
        user_id INTEGER, month TEXT, tier INTEGER, ts REAL, PRIMARY KEY (user_id, month, tier))""")
    return conn


def add_counts(batch: dict[int, int], month: str) -> None:
    conn = _db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        for uid, n in batch.items():
            conn.execute("INSERT INTO msg_counts (user_id, month, count) VALUES (?, ?, ?) "
                         "ON CONFLICT(user_id, month) DO UPDATE SET count = count + excluded.count", (uid, month, n))
        conn.execute("COMMIT")
    except BaseException:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


def get_progress(user_id: int, month: str) -> tuple[int, set[int]]:
    conn = _db()
    try:
        row = conn.execute("SELECT count FROM msg_counts WHERE user_id = ? AND month = ?", (user_id, month)).fetchone()
        paid = {r["tier"] for r in conn.execute("SELECT tier FROM msg_rewards WHERE user_id = ? AND month = ?",
                                                (user_id, month))}
    finally:
        conn.close()
    return (int(row["count"]) if row else 0), paid


def users_waiting(month: str) -> list[int]:
    """Players who reached at least one tier this month and may still have rewards to receive."""
    first = TIERS[0][0]
    conn = _db()
    try:
        rows = conn.execute("SELECT user_id, count FROM msg_counts WHERE month = ? AND count >= ?", (month, first)).fetchall()
        paid: dict[int, int] = {}
        for r in conn.execute("SELECT user_id, COUNT(*) n FROM msg_rewards WHERE month = ? GROUP BY user_id", (month,)):
            paid[r["user_id"]] = r["n"]
    finally:
        conn.close()
    out = []
    for r in rows:
        reached = sum(1 for t, _ in TIERS if r["count"] >= t)
        if reached > paid.get(r["user_id"], 0):
            out.append(r["user_id"])
    return out


def pay_due(user_id: int, month: str) -> list[dict]:
    """Gives every reached-but-unpaid tier in ONE transaction (items + 'paid' mark are saved together).
    Returns [{"tier", "lines", "pending"}]. Players without a team get nothing yet (retried later)."""
    out: list[dict] = []
    with economy._tx() as conn:
        if conn.execute("SELECT 1 FROM users WHERE user_id = ?", (user_id,)).fetchone() is None:
            return []
        row = conn.execute("SELECT count FROM msg_counts WHERE user_id = ? AND month = ?", (user_id, month)).fetchone()
        count = int(row["count"]) if row else 0
        paid = {r["tier"] for r in conn.execute("SELECT tier FROM msg_rewards WHERE user_id = ? AND month = ?",
                                                (user_id, month))}
        idx_cache: list = []
        for tier, spec in TIERS:
            if count < tier or tier in paid:
                continue
            cur = conn.execute("INSERT OR IGNORE INTO msg_rewards (user_id, month, tier, ts) VALUES (?, ?, ?, ?)",
                               (user_id, month, tier, time.time()))
            if not cur.rowcount:
                continue
            lines, pending = ranked._grant_bundle(conn, user_id, spec, f"Message reward ({tier} msgs)", idx_cache)
            out.append({"tier": tier, "lines": lines, "pending": pending})
    return out


# ── cog ──────────────────────────────────────────────────────────────────────

class MessageRewardsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.buffer: dict[int, int] = {}                  # counted messages not saved yet
        self.last: dict[int, tuple[float, str]] = {}      # user -> (time of last counted message, its text)
        self.buffer_month = month_key()

    async def cog_load(self):
        await asyncio.to_thread(lambda: _db().close())
        self.flush_loop.start()
        self.waiting_loop.start()

    async def cog_unload(self):
        self.flush_loop.cancel()
        self.waiting_loop.cancel()
        if self.buffer:                                   # don't lose the last few seconds on restart
            try:
                add_counts(self.buffer, self.buffer_month)
            except Exception as e:
                print(f"[msgrewards] final save failed: {type(e).__name__}: {e}")
            self.buffer = {}

    # ── counting ──
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.guild is None or message.guild.id != ADMIN_GUILD_ID:
            return
        if message.author.bot or message.webhook_id is not None:
            return
        if COUNT_CHANNEL_IDS and message.channel.id not in COUNT_CHANNEL_IDS:
            return
        text = (message.content or "").strip()
        if len(text) < MIN_CHARS:
            return
        uid = message.author.id
        now = time.time()
        prev = self.last.get(uid)
        if prev and (now - prev[0] < MIN_GAP_SECONDS or prev[1] == text.lower()):
            return
        if security.is_banned(uid):
            return
        ctx = await self.bot.get_context(message)
        if ctx.valid:                                     # a bot command (rcdaily, rcclaim ...) is not chatting
            return
        self.last[uid] = (now, text.lower())
        month = month_key()
        if month != self.buffer_month:                    # new month: save the old month's counts first
            await self._flush()
        self.buffer[uid] = self.buffer.get(uid, 0) + 1

    async def _flush(self):
        if not self.buffer:
            return
        batch, month = self.buffer, self.buffer_month
        self.buffer = {}
        self.buffer_month = month_key()
        try:
            await asyncio.to_thread(add_counts, batch, month)
        except Exception as e:
            print(f"[msgrewards] save failed, will retry: {type(e).__name__}: {e}")
            for uid, n in batch.items():                  # put them back, nothing is lost
                self.buffer[uid] = self.buffer.get(uid, 0) + n
            return
        if month != self.buffer_month:
            return                                        # old month's leftovers: rewards for that month are not paid after it ended
        for uid in batch:
            await self._pay(uid)

    @tasks.loop(seconds=FLUSH_SECONDS)
    async def flush_loop(self):
        try:
            await self._flush()
        except Exception as e:
            print(f"[msgrewards] flush failed: {type(e).__name__}: {e}")

    @tasks.loop(minutes=WAITING_CHECK_MINUTES)
    async def waiting_loop(self):
        """Pays players who reached a tier before they made a team."""
        try:
            for uid in await asyncio.to_thread(users_waiting, month_key()):
                await self._pay(uid)
        except Exception as e:
            print(f"[msgrewards] waiting check failed: {type(e).__name__}: {e}")

    @flush_loop.before_loop
    @waiting_loop.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    # ── paying + DM ──
    async def _pay(self, user_id: int) -> None:
        month = month_key()
        try:
            paid = await asyncio.to_thread(pay_due, user_id, month)
        except Exception as e:                            # e.g. undo lock: nothing was saved, retried next round
            print(f"[msgrewards] pay failed for {user_id}: {type(e).__name__}: {e}")
            return
        if not paid:
            return
        count, _ = await asyncio.to_thread(get_progress, user_id, month)
        try:
            user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
            for p in paid:
                await user.send(embed=self._dm_embed(p, count))
        except (discord.Forbidden, discord.HTTPException, discord.NotFound):
            pass

    def _dm_embed(self, p: dict, count: int) -> discord.Embed:
        tier = p["tier"]
        desc = [f"{emojis.GIFT} You reached **{tier:,}** messages this month!", "", "**You received:**", *p["lines"]]
        if p["pending"]:
            desc.append("\nYour squad is full or it's a duplicate: choose keep / sell / replace with `rcpending`.")
        nxt = next((t for t, _ in TIERS if t > tier), None)
        if tier == TIERS[0][0]:                            # first tier: explain the whole system
            desc += ["", "**How Message Rewards work**",
                     "Chat in the server and earn rewards at every tier. Rewards come to your DM automatically.", ""]
            desc += [f"{emojis.ARROW} **{t:,}** messages: {_reward_line(s)}" for t, s in TIERS[1:]]
            desc += ["", f"Everything resets every month. Next reset <t:{next_reset_ts()}:R>.",
                     "Commands, very short messages and spam don't count. Check your progress with `rcmessages`."]
        elif nxt:
            desc += ["", f"{emojis.ARROW} Next: **{nxt:,}** messages ({nxt - count:,} more)."]
        else:
            desc += ["", "You finished every tier this month! It all resets next month."]
        embed = discord.Embed(title=f"{tier:,} Messages Reward!", description="\n".join(desc), color=discord.Color.gold())
        embed.set_footer(text="Message rewards reset every month")
        return embed

    # ── command ──
    @commands.command(name="rcmessages", aliases=["rcmsgs", "rcmsg"])
    async def rcmessages(self, ctx: commands.Context, member: discord.Member | None = None):
        """Your message count, tier rewards and when it resets."""
        member = member or ctx.author
        await self._flush()                                # make the count up to date, pays anything due
        month = month_key()
        count, paid = await asyncio.to_thread(get_progress, member.id, month)
        count += self.buffer.get(member.id, 0)
        lines = [f"{emojis.ARROW} **Messages this month:** {count:,}", ""]
        if await asyncio.to_thread(economy.get_user, member.id) is None:
            lines.insert(0, f"{emojis.LOCK} Make your team with `rcdebut` to receive your message rewards.\n")
        for tier, spec in TIERS:
            mark = emojis.TICK if tier in paid else (emojis.GIFT if count >= tier else emojis.LOCK)
            lines.append(f"{mark} **{tier:,}:** {_reward_line(spec)}")
        nxt = next((t for t, _ in TIERS if t > count), None)
        if nxt:
            lines.append(f"\n{emojis.PREMIUM} Next reward in **{nxt - count:,}** more message{'s' if nxt - count > 1 else ''}.")
        lines.append(f"Resets <t:{next_reset_ts()}:R>.")
        embed = discord.Embed(title=f"{esc(member.display_name)}'s Message Rewards", description="\n".join(lines),
                              color=discord.Color.blurple())
        embed.set_footer(text="Resets every month. Commands, very short messages and spam don't count.")
        await ctx.send(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(MessageRewardsCog(bot))
