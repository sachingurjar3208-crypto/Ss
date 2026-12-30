"""Player Market (order book). See market.py for the rules.

Players
    rcmk <player>                 Market view: Sale Quantity, Purchase Quantity, price range, best prices
    rcmkbuy <price> <player>      Place a BUY order  (coins are held until it fills or you cancel)
                                  e.g.  rcmkbuy 2.8cr Sachin Tendulkar     (k, l, m, cr work)
    rcmksell <price> <player>     Place a SELL order (the card goes into escrow; 10% tax when it sells)
    rcorders                      Your open orders and bought cards waiting to be claimed
    rcmkclaim [order no.]         Claim the cards your buy orders got
    rcmkcancel <order no.>        Cancel an open order (coins / card come back)
"""
from __future__ import annotations

from coinfmt import short_coins as _sc
import asyncio
import re
import time

import discord
from discord.ext import commands, tasks

import economy
import market
import squad_logic as sl
import security
from economy_cog import economy_gate, BUYSELL_COOLDOWN, send_next_pending
from security import esc
from squad_cog import _in_match, _need_debut

GOLD = discord.Color.from_rgb(240, 198, 104)
EXPIRE_CHECK_MINUTES = 5
REFRESH_CHECK_MINUTES = 15

_PRICE_RE = re.compile(r"^([\d.,]+)\s*(k|l|lac|lakh|lakhs|m|mil|cr|crore|crores)?$", re.I)
_MULT = {"": 1, "k": 1_000, "l": 100_000, "lac": 100_000, "lakh": 100_000, "lakhs": 100_000,
         "m": 1_000_000, "mil": 1_000_000, "cr": 10_000_000, "crore": 10_000_000, "crores": 10_000_000}


def parse_price(text: str) -> int | None:
    m = _PRICE_RE.match(str(text).strip().replace(" ", ""))
    if not m:
        return None
    try:
        val = float(m.group(1).replace(",", "")) * _MULT[(m.group(2) or "").lower()]
    except (ValueError, KeyError):
        return None
    val = int(round(val))
    return val if 0 < val <= 10_000_000_000 else None


def _coins(n: int) -> str:
    return economy.fmt_coins(n)


def _name(key: str) -> str:
    try:
        import card_db
        c = card_db.get_card(key)
        return esc(c["playername"]) if c else esc(key)
    except Exception:
        return esc(key)


def _ago(ts: float) -> str:
    s = max(0, int(ts - time.time()))
    h, m = divmod(s // 60, 60)
    return f"{h}h {m}m" if h else f"{m}m"


class MarketCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        self.expire_loop.start()
        self.refresh_loop.start()

    async def cog_unload(self):
        self.expire_loop.cancel()
        self.refresh_loop.cancel()

    # ── background ───────────────────────────────────────────────────────────
    @tasks.loop(minutes=EXPIRE_CHECK_MINUTES)
    async def expire_loop(self):
        try:
            n = await asyncio.to_thread(market.expire_due)
            if n:
                print(f"[market] {n} order(s) expired")
        except Exception as e:
            print(f"[market] expire failed: {type(e).__name__}: {e}")

    @tasks.loop(minutes=REFRESH_CHECK_MINUTES)
    async def refresh_loop(self):
        try:
            n = await asyncio.to_thread(market.refresh_bands)
            if n:
                print(f"[market] refresh moved the price band of {n} card(s)")
        except Exception as e:
            print(f"[market] refresh failed: {type(e).__name__}: {e}")

    @expire_loop.before_loop
    @refresh_loop.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    async def _tell(self, user_id: int, text: str):
        """Best effort DM to the other player. Never raises."""
        try:
            user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
            await user.send(text)
        except Exception:
            pass

    # ── rcmk: market view ────────────────────────────────────────────────────
    @commands.command(name="rcmk")
    @economy_gate(BUYSELL_COOLDOWN)
    async def rcmk(self, ctx: commands.Context, *, player: str):
        """Market view of one player: Sale Quantity, Purchase Quantity, price range and best prices."""
        card, err = await asyncio.to_thread(sl.resolve_any, security.clean_input(player))
        if card is None:
            await ctx.send(str(err))
            return
        info = await asyncio.to_thread(market.book, card["playername_key"])
        b = info["band"]
        e = discord.Embed(title=f"{esc(card['playername'])} ({card['ovr']} OVR) · Market", color=GOLD)
        e.add_field(name="SALE QUANTITY", value=f"**{info['sell_qty']:,}**\ncards waiting to sell", inline=True)
        e.add_field(name="PURCHASE QUANTITY", value=f"**{info['buy_qty']:,}**\ncards requested", inline=True)
        e.add_field(name="Price range", value=f"Min {_coins(b['min'])}\nMax {_coins(b['max'])}", inline=False)
        e.add_field(name="Cheapest sell orders",
                    value="\n".join(f"{_coins(p)} × {n}" for p, n in info["sells"]) or "none", inline=True)
        e.add_field(name="Highest buy orders",
                    value="\n".join(f"{_coins(p)} × {n}" for p, n in info["buys"]) or "none", inline=True)
        if info["last_price"]:
            e.set_footer(text=f"Last sold for {_sc(info['last_price'])} coins · {market.TAX_PERCENT}% selling tax")
        else:
            e.set_footer(text=f"{market.TAX_PERCENT}% selling tax")
        await ctx.send(embed=e)

    # ── rcmkbuy / rcmksell ───────────────────────────────────────────────────
    async def _order(self, ctx: commands.Context, side: str, price_text: str, player: str):
        if not await _need_debut(ctx):
            return
        price = parse_price(price_text)
        if price is None:
            await ctx.send(f"Usage: `rcmk{side} <price> <player>`, for example `rcmk{side} 2.8cr Sachin Tendulkar`.")
            return
        uid = ctx.author.id
        if side == "sell":
            if _in_match(self.bot, uid):
                await ctx.send("You can't list players during a match.")
                return
            card, err = await asyncio.to_thread(sl.resolve_owned, uid, security.clean_input(player))
        else:
            card, err = await asyncio.to_thread(sl.resolve_any, security.clean_input(player))
        if card is None:
            await ctx.send(str(err))
            return
        key = card["playername_key"]
        res = await asyncio.to_thread(market.place_order, uid, key, side, price)
        if not res["ok"]:
            await ctx.send(f"❌ {res['error']}")
            return
        name = esc(card["playername"])
        oid = res["order_id"]
        if not res["matched"]:
            if side == "buy":
                await ctx.send(f"📥 **Buy order #{oid}** placed: {name} for {_coins(price)}. "
                               f"The coins are held until a seller matches (or you cancel). "
                               f"Open orders expire after {market.ORDER_HOURS}h. `rcorders` shows it.")
            else:
                await ctx.send(f"📤 **Sell order #{oid}** placed: {name} for {_coins(price)} "
                               f"({_coins(price - market.tax_of(price))} after {market.TAX_PERCENT}% tax). "
                               f"The card is held until a buyer matches (or you cancel). "
                               f"Open orders expire after {market.ORDER_HOURS}h.")
            return
        deal = res["price"]
        if side == "buy":
            extra = f" You paid less than your bid, {_coins(res['refund'])} came back." if res["refund"] else ""
            await ctx.send(f"✅ **Matched!** Your buy order #{oid} for {name} filled at {_coins(deal)}.{extra} "
                           f"Use `rcmkclaim` to get the card.")
            await self._tell(res["counter"], f"✅ Your sell order #{res['counter_order']} for {name} sold at "
                                             f"{_sc(deal)} coins. You got {_sc(res['net'])} coins after the "
                                             f"{market.TAX_PERCENT}% tax.")
        else:
            await ctx.send(f"✅ **Sold!** Your sell order #{oid} for {name} matched at {_coins(deal)}. "
                           f"You got {_coins(res['net'])} after the {market.TAX_PERCENT}% tax ({_sc(res['fee'])} coins).")
            await self._tell(res["counter"], f"✅ Your buy order #{res['counter_order']} for {name} filled at "
                                             f"{_sc(deal)} coins. Use `rcmkclaim` to get the card.")

    @commands.command(name="rcmkbuy")
    @economy_gate(BUYSELL_COOLDOWN)
    async def rcmkbuy(self, ctx: commands.Context, price: str, *, player: str):
        """Place a BUY order: rcmkbuy 2.8cr Sachin Tendulkar"""
        await self._order(ctx, "buy", price, player)

    @commands.command(name="rcmksell")
    @economy_gate(BUYSELL_COOLDOWN)
    async def rcmksell(self, ctx: commands.Context, price: str, *, player: str):
        """Place a SELL order: rcmksell 2.8cr Sachin Tendulkar"""
        await self._order(ctx, "sell", price, player)

    # ── rcorders / claim / cancel ────────────────────────────────────────────
    @commands.command(name="rcorders", aliases=["rcmyorders"])
    @economy_gate(BUYSELL_COOLDOWN)
    async def rcorders(self, ctx: commands.Context):
        """Your market orders."""
        if not await _need_debut(ctx):
            return
        data = await asyncio.to_thread(market.my_orders, ctx.author.id)
        lines = []
        for o in data["live"]:
            tag = "BUY " if o["side"] == "buy" else "SELL"
            if o["status"] == "filled":
                state = f"✅ filled at {_sc(o['fill_price'])}, **claim it with `rcmkclaim {o['id']}`**"
            else:
                state = f"waiting, {_ago(o['expires'])} left"
            lines.append(f"`#{o['id']}` **{tag}** {_name(o['player_key'])} · {_sc(o['price'])} · {state}")
        past = []
        for o in data["past"]:
            tag = "BUY " if o["side"] == "buy" else "SELL"
            what = {"done": "done", "cancelled": "cancelled", "expired": "expired"}.get(o["status"], o["status"])
            price = o["fill_price"] or o["price"]
            past.append(f"`#{o['id']}` {tag} {_name(o['player_key'])} · {_sc(price)} · {what}")
        if not lines and not past:
            await ctx.send("You have no market orders. Use `rcmkbuy <price> <player>` or `rcmksell <price> <player>`.")
            return
        e = discord.Embed(title="My Orders", color=GOLD)
        e.description = "\n".join(lines) if lines else "No open orders."
        if past:
            e.add_field(name="Recent", value="\n".join(past), inline=False)
        await ctx.send(embed=e)

    @commands.command(name="rcmkclaim")
    @economy_gate(BUYSELL_COOLDOWN)
    async def rcmkclaim(self, ctx: commands.Context, order: int | None = None):
        """Claim the cards your filled buy orders got."""
        if not await _need_debut(ctx):
            return
        res = await asyncio.to_thread(market.claim, ctx.author.id, order)
        got = res["claimed"]
        if not got:
            await ctx.send("Nothing to claim.")
            return
        out = []
        waiting = False
        for g in got:
            if g["result"] == "pending":
                waiting = True
                out.append(f"{_name(g['player_key'])}: waiting in `rcpending` (duplicate or squad full)")
            else:
                out.append(f"{_name(g['player_key'])}: added to your squad")
        await ctx.send("📦 **Claimed**\n" + "\n".join(out))
        if waiting:
            try:
                await send_next_pending(ctx, ctx.author.id)
            except Exception:
                pass

    @commands.command(name="rcmkcancel")
    @economy_gate(BUYSELL_COOLDOWN)
    async def rcmkcancel(self, ctx: commands.Context, order: int):
        """Cancel an open order: coins / card come back."""
        if not await _need_debut(ctx):
            return
        res = await asyncio.to_thread(market.cancel_order, ctx.author.id, order)
        if not res["ok"]:
            await ctx.send(f"❌ {res['error']}")
            return
        if res["side"] == "buy":
            await ctx.send(f"Order #{order} cancelled. {_coins(res['price'])} came back.")
        else:
            await ctx.send(f"Order #{order} cancelled. {_name(res['player_key'])} is back in your squad "
                           f"(or in `rcpending` if it was a duplicate or your squad is full).")


async def setup(bot: commands.Bot):
    await bot.add_cog(MarketCog(bot))
