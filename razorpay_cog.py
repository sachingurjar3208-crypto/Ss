"""Razorpay: RCP is added AUTOMATICALLY as soon as a payment is captured.

How it works
  * The player pays on the Razorpay Payment Page (UPI: GPay / PhonePe / Paytm, cards ...)
    and types his Discord User ID in the page's "Discord User ID" field.
  * Razorpay calls our webhook (payment.captured). We check Razorpay's signature, read the
    Discord ID from the payment's notes, and give the RCP for that amount (RCP_PACKS).
  * Each payment is paid once (Razorpay may send the same event again).
  * The player gets a DM; the owner gets a DM for every payment (and for any problem:
    unknown amount, missing / wrong Discord ID, player has no team yet).

Setup (.env on the VPS, never in the repo):
    RAZORPAY_WEBHOOK_SECRET=xxxxxxxx   any long password; the SAME text goes in Razorpay's webhook settings
    RAZORPAY_WEBHOOK_PORT=80           optional (Razorpay only calls port 80 or 443)
Razorpay Dashboard > Settings > Webhooks > Add New Webhook:
    URL:     http://<VPS IP>/razorpay        Secret: the same RAZORPAY_WEBHOOK_SECRET
    Events:  payment.captured

Owner commands
    rzp                      last payments
    rzp give <payment_id> @user   give the RCP of a payment that could not be matched to a player
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
import time

import discord
from aiohttp import web
from discord.ext import commands

import economy

OWNER_ID = 1317288099075850243

# paid amount in paise -> RCP given
RCP_PACKS = {
    100_000: 11_400,     # ₹1000 -> 11,400 RCP      (shown to players by `rcprem`, premium_cog.py)
    50_000: 5_400,       # ₹500  ->  5,400 RCP
}

_ID_RE = re.compile(r"\b(\d{17,20})\b")


def _ensure(conn) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS razorpay_payments (
        payment_id TEXT PRIMARY KEY, user_id INTEGER, amount INTEGER, rcp INTEGER,
        status TEXT, note TEXT, created_ts REAL)""")


def find_discord_id(notes) -> int | None:
    """The Discord ID the player typed on the Payment Page (it arrives in the payment's notes)."""
    if not isinstance(notes, dict):
        return None
    items = sorted(notes.items(), key=lambda kv: 0 if "discord" in str(kv[0]).lower() else 1)
    for _k, v in items:
        m = _ID_RE.search(str(v).replace(" ", ""))
        if m:
            return int(m.group(1))
    return None


def record_and_pay(pid: str, uid: int | None, amount: int) -> tuple[str, int, int | None]:
    """One transaction: remember the payment and give the RCP.
    Returns (status, rcp, new_balance). status: paid | duplicate | no_pack | no_id | no_user."""
    rcp = RCP_PACKS.get(int(amount), 0)
    with economy._tx() as conn:
        _ensure(conn)
        if conn.execute("SELECT 1 FROM razorpay_payments WHERE payment_id = ?", (pid,)).fetchone():
            return "duplicate", rcp, None
        if not rcp:
            status = "no_pack"
        elif uid is None:
            status = "no_id"
        elif conn.execute("SELECT 1 FROM users WHERE user_id = ?", (uid,)).fetchone() is None:
            status = "no_user"
        else:
            status = "paid"
        bal = None
        if status == "paid":
            economy._ensure_rcp_tables(conn)
            bal = economy._rcp_change(conn, uid, rcp, f"Razorpay {pid}")
        conn.execute("INSERT INTO razorpay_payments (payment_id, user_id, amount, rcp, status, created_ts) "
                     "VALUES (?, ?, ?, ?, ?, ?)", (pid, uid, int(amount), rcp, status, time.time()))
        return status, rcp, bal


def give_later(pid: str, uid: int) -> tuple[str, int, int | None]:
    """Owner fix for a payment that wasn't paid (wrong / missing ID, no team yet)."""
    with economy._tx() as conn:
        _ensure(conn)
        row = conn.execute("SELECT * FROM razorpay_payments WHERE payment_id = ?", (pid,)).fetchone()
        if row is None:
            return "unknown", 0, None
        if row["status"] == "paid":
            return "already", row["rcp"], None
        if not row["rcp"]:
            return "no_pack", 0, None
        if conn.execute("SELECT 1 FROM users WHERE user_id = ?", (uid,)).fetchone() is None:
            return "no_user", row["rcp"], None
        economy._ensure_rcp_tables(conn)
        bal = economy._rcp_change(conn, uid, row["rcp"], f"Razorpay {pid} (owner)")
        conn.execute("UPDATE razorpay_payments SET status = 'paid', user_id = ?, note = 'given by owner' "
                     "WHERE payment_id = ?", (uid, pid))
        return "paid", row["rcp"], bal


def recent(n: int = 10) -> list:
    with economy._tx() as conn:
        _ensure(conn)
        return conn.execute("SELECT * FROM razorpay_payments ORDER BY created_ts DESC LIMIT ?", (n,)).fetchall()


class RazorpayCog(commands.Cog, name="Razorpay"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.secret = (os.getenv("RAZORPAY_WEBHOOK_SECRET") or "").strip()
        self.port = int(os.getenv("RAZORPAY_WEBHOOK_PORT", "80") or 80)
        self.runner: web.AppRunner | None = None

    async def cog_load(self):
        if not self.secret:
            print("[razorpay] RAZORPAY_WEBHOOK_SECRET not set: automatic RCP is off")
            return
        try:
            app = web.Application()
            app.router.add_post("/razorpay", self._webhook)
            app.router.add_get("/razorpay", lambda r: web.Response(text="ok"))
            self.runner = web.AppRunner(app)
            await self.runner.setup()
            await web.TCPSite(self.runner, "0.0.0.0", self.port).start()
            print(f"[razorpay] webhook listening on port {self.port} (/razorpay)")
        except Exception as e:
            print(f"[razorpay] webhook port {self.port} not available: {e}")

    async def cog_unload(self):
        if self.runner is not None:
            await self.runner.cleanup()

    # ── webhook ──
    async def _webhook(self, request: web.Request) -> web.Response:
        body = await request.read()
        sig = request.headers.get("X-Razorpay-Signature", "")
        good = hmac.new(self.secret.encode(), body, hashlib.sha256).hexdigest()
        if not sig or not hmac.compare_digest(good, sig):
            print("[razorpay] bad signature, ignored")
            return web.Response(status=400, text="bad signature")
        try:
            data = json.loads(body)
        except ValueError:
            return web.Response(status=400, text="bad json")
        if data.get("event") != "payment.captured":
            return web.Response(text="ignored")
        pay = (((data.get("payload") or {}).get("payment") or {}).get("entity") or {})
        pid = str(pay.get("id") or "")
        if not pid or pay.get("currency", "INR") != "INR":
            return web.Response(text="ignored")
        amount = int(pay.get("amount") or 0)
        uid = find_discord_id(pay.get("notes"))
        status, rcp, bal = await asyncio.to_thread(record_and_pay, pid, uid, amount)
        if status != "duplicate":
            asyncio.create_task(self._tell(pid, uid, amount, rcp, status, bal, pay))
        return web.Response(text="ok")

    async def _dm(self, uid: int, **kw) -> bool:
        try:
            user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            await user.send(**kw)
            return True
        except Exception:
            return False

    async def _tell(self, pid, uid, amount, rcp, status, bal, pay):
        rupees = amount / 100
        if status == "paid":
            e = discord.Embed(title="✅ Payment received",
                              description=f"Thank you! **{rcp:,} RCP** has been added to your account.\n"
                                          f"New RCP balance: **{bal:,}**\n\nSpend it with `rcstore`.",
                              color=discord.Color.green())
            e.set_footer(text=f"Payment ID: {pid}")
            dm_ok = await self._dm(uid, embed=e)
            note = f"✅ ₹{rupees:,.0f} from <@{uid}> (`{uid}`): **{rcp:,} RCP** given." + ("" if dm_ok else " (DM closed)")
        else:
            why = {"no_pack": f"amount ₹{rupees:,.2f} is not an RCP pack",
                   "no_id": "no Discord ID found on the payment",
                   "no_user": f"Discord ID `{uid}` has no Rush Cricket team (not debuted or wrong ID)"}.get(status, status)
            contact = " / ".join(x for x in (pay.get("email"), pay.get("contact")) if x)
            note = (f"⚠️ Razorpay payment `{pid}` (₹{rupees:,.2f}) NOT paid out: {why}.\n"
                    f"Buyer: {contact or 'no contact'} · notes: `{json.dumps(pay.get('notes'))[:300]}`\n"
                    f"Fix it with `rzp give {pid} @user`.")
        await self._dm(OWNER_ID, content=note)

    # ── owner commands ──
    @commands.group(name="rzp", invoke_without_command=True, hidden=True)
    async def rzp(self, ctx: commands.Context):
        if ctx.author.id != OWNER_ID:
            return
        rows = await asyncio.to_thread(recent, 10)
        if not rows:
            await ctx.send("No Razorpay payments yet." + ("" if self.secret else " (Webhook secret is not set.)"))
            return
        lines = [f"`{r['payment_id']}` ₹{r['amount'] / 100:,.0f} → "
                 f"{('<@%d>' % r['user_id']) if r['user_id'] else '?'} · {r['rcp']:,} RCP · **{r['status']}**"
                 for r in rows]
        await ctx.send("\n".join(lines), allowed_mentions=discord.AllowedMentions.none())

    @rzp.command(name="give")
    async def rzp_give(self, ctx: commands.Context, payment_id: str, member: discord.User):
        if ctx.author.id != OWNER_ID:
            return
        status, rcp, bal = await asyncio.to_thread(give_later, payment_id.strip(), member.id)
        msg = {"unknown": "No such payment.", "already": "That payment was already paid out.",
               "no_pack": "That amount is not an RCP pack.",
               "no_user": f"{member.mention} has no team yet (`rcdebut`)."}.get(status)
        if msg:
            await ctx.send(msg, allowed_mentions=discord.AllowedMentions.none())
            return
        await ctx.send(f"✅ {rcp:,} RCP given to {member.mention}. New balance: {bal:,}.",
                       allowed_mentions=discord.AllowedMentions.none())
        await self._dm(member.id, content=f"✅ Your payment `{payment_id}` is done: **{rcp:,} RCP** was added. Thank you!")


async def setup(bot: commands.Bot):
    await bot.add_cog(RazorpayCog(bot))
