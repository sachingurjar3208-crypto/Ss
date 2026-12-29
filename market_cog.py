"""Transfer Market. Rules and database: market.py. Pictures: market_image.py.

Players
    rcmarket                      cards for sale; pick one to buy. Buttons: Sell, Search, My Orders, Prices
    rcmarket <player>             one card: price, orders, 7 day graph; buy, order, sell
    rcmarket sell <player>        sell one card
    rcmarket sell 1 20            sell cards 1 to 20 of rcsquad to the bot
Owner
    rcmarketswitch off | on       close / open buying in the market
    rcmarketswitch quick off|on   switch Quick Sell off / on
rcbuy <player>, rcsell <player> and rcms 1 20 are short ways into the same screens.
"""
from __future__ import annotations

import asyncio
import io
import re

import discord
from discord import ui
from discord.ext import commands, tasks

import card_cache
import card_db
import economy
import market
import market_image
import market_switch
import security
import squad_logic as sl
from bot_guard import OWNER_ID
from card_narratives import ROLES
from coinfmt import short_coins as _sc
from economy_cog import BUYSELL_COOLDOWN, economy_gate, find_buy_cards, has_pending
from security import OwnedView, esc
from squad_cog import _in_match, _need_debut, squad_entries

LOOP_MINUTES = 3
TIMEOUT = 180
PAGE = 25
SHELF = 10
_THUMB_W = 160
_thumbs: dict[str, object] = {}

_PRICE_RE = re.compile(r"^([\d.,]+)\s*(k|l|lac|lakh|lakhs|m|mil|b|cr|crore|crores)?$", re.I)
_MULT = {"": 1, "k": 1_000, "l": 100_000, "lac": 100_000, "lakh": 100_000, "lakhs": 100_000, "m": 1_000_000,
         "mil": 1_000_000, "b": 1_000_000_000, "cr": 10_000_000, "crore": 10_000_000, "crores": 10_000_000}


def parse_price(text: str) -> int | None:
    m = _PRICE_RE.match(str(text).strip())
    try:
        val = round(float(m.group(1).replace(",", "")) * _MULT[(m.group(2) or "").lower()]) if m else 0
    except ValueError:
        return None
    return val if 0 < val <= 10_000_000_000 else None


def _coins(n) -> str:
    return f"**{_sc(n)}** coins"


def _name(card) -> str:
    return f"**{esc(card['playername'])}** ({card['ovr']} OVR)"


def _thumb(path):
    """Small card picture for the lists (kept in memory, they are tiny)."""
    if path and path not in _thumbs:
        art = card_cache.load_rgba(path)
        if art is None:
            return None
        if len(_thumbs) > 200:
            _thumbs.clear()
        art.thumbnail((_THUMB_W, _THUMB_W * 2))
        _thumbs[path] = art
    return _thumbs.get(path)


def _shelf_bytes(uid: int, rows: list[dict], page: int, pages: int) -> bytes:
    rows = market.with_stats(rows)
    for r in rows:
        r["art"] = _thumb(r["card"]["image_path"])
    return market_image.shelf(rows, economy.get_balance(uid), page + 1, pages, page * SHELF + 1)


def _prices_bytes(uid: int, trending: bool) -> bytes:
    a, b = market.most_traded() if trending else market.movers()
    for r in a + b:
        r["art"] = _thumb(r["card"]["image_path"])
    coins = economy.get_balance(uid)
    if trending:
        return market_image.home(a, b, coins, ("MOST BOUGHT", "MOST SOLD"), "7 DAYS", "Trending this week")
    return market_image.home(a, b, coins)


def _card_bytes(v: dict) -> bytes:
    c = v["card"]
    return market_image.card_page(card_cache.load_rgba(c["image_path"]), c["playername"], c["ovr"],
                                  str(ROLES.get(card_db.effective_role(c), "Player")).upper(), v["price"], v["pct"], v["low"], v["high"],
                                  v["best_sell"], v["best_buy"], v["sellers"], v["buyers"], v["history"], v["sold"])


def _file(data: bytes) -> discord.File:
    return discord.File(io.BytesIO(data), "market.jpg")


class _Ask(ui.Modal):
    """One text field; the answer goes to `done(interaction, text)`."""

    def __init__(self, title: str, label: str, placeholder: str, done):
        super().__init__(title=title[:45], timeout=TIMEOUT)
        self.field = ui.TextInput(label=label[:45], placeholder=placeholder[:100], max_length=60)
        self.add_item(self.field)
        self.done = done

    async def on_submit(self, interaction: discord.Interaction):
        await self.done(interaction, str(self.field.value))


class MarketView(OwnedView):
    """One message for the whole market. `mode` says which screen it shows."""

    def __init__(self, cog: "MarketCog", uid: int):
        super().__init__(uid, timeout=TIMEOUT)
        self.cog, self.uid = cog, uid
        self.mode, self.cards, self.index, self.page, self.shelf_page = "home", [], 0, 0, 0
        self.v: dict | None = None                       # the card on screen
        self.picked: list = []                           # squad entries chosen for selling
        self.items: list[dict] = []                      # their quote
        self.busy = False

    # ── drawing ──────────────────────────────────────────────────────────────
    def _btn(self, label, fn, style=discord.ButtonStyle.secondary, row=0, off=False):
        b = ui.Button(label=label[:80], style=style, row=row, disabled=off)

        async def cb(interaction: discord.Interaction):
            if self.busy:                                # a second press while the first one works
                await interaction.response.defer()
                return
            self.busy = True
            try:
                await fn(interaction)
            finally:
                self.busy = False
        b.callback = cb
        self.add_item(b)

    async def build(self, note: str = "") -> tuple[str, discord.File | None]:
        """Text and picture of the current screen; also puts the right buttons on the view."""
        self.clear_items()
        return await getattr(self, f"_screen_{self.mode}")(note)

    async def show(self, interaction: discord.Interaction, mode: str | None = None, note: str = ""):
        if mode:
            self.mode = mode
        if not interaction.response.is_done():
            await interaction.response.defer()
        text, file = await self.build(note)
        await interaction.edit_original_response(content=text[:2000] or None, attachments=[file] if file else [], view=self)

    async def _screen_home(self, note):
        """The shop window: 10 cards, the menu under the picture has the same numbers."""
        rows = await asyncio.to_thread(market.shelf, self.uid)
        pages = max(1, -(-len(rows) // SHELF))
        self.shelf_page %= pages
        first = self.shelf_page * SHELF
        part = rows[first:first + SHELF]
        if part:
            sel = ui.Select(placeholder="Pick a card to buy", options=[discord.SelectOption(
                label=f"{first + i + 1}. {r['card']['playername']}"[:100], value=str(i),
                description=f"{r['card']['ovr']} OVR  |  {_sc(r['price'])} coins") for i, r in enumerate(part)])

            async def chosen(interaction: discord.Interaction):
                self.cards, self.index = [part[int(sel.values[0])]["card"]], 0
                await self.show(interaction, "card")
            sel.callback = chosen
            self.add_item(sel)
        self._btn("Sell My Cards", self.open_sell, discord.ButtonStyle.danger, row=1)
        self._btn("Search", self.ask_player, discord.ButtonStyle.primary, row=1)
        self._btn("My Orders", lambda i: self.show(i, "orders"), row=1)
        self._btn("Prices", lambda i: self.show(i, "prices"), row=1)
        if pages > 1:
            self._btn(f"Next Page  {self.shelf_page + 1}/{pages}", self.next_shelf, discord.ButtonStyle.success, row=1)
        return note, _file(await asyncio.to_thread(_shelf_bytes, self.uid, part, self.shelf_page, pages))

    async def next_shelf(self, interaction):
        self.shelf_page += 1
        await self.show(interaction)

    async def _screen_prices(self, note):
        trend = self.mode == "trending"
        self._btn("Rising and Falling" if trend else "Trending", lambda i: self.show(i, "prices" if trend else "trending"), discord.ButtonStyle.primary)
        self._btn("Back", lambda i: self.show(i, "home"))
        return note, _file(await asyncio.to_thread(_prices_bytes, self.uid, trend))

    _screen_trending = _screen_prices

    async def _screen_card(self, note):
        self.v = v = await asyncio.to_thread(market.view, self.cards[self.index]["playername_key"], self.uid)
        if v is None:
            self.mode = "home"
            return await self._screen_home("That card does not exist any more.")
        card, open_ = v["card"], market_switch.is_open()
        ok = not card_db.is_event_disabled(card)
        self._btn(f"Buy for {_sc(v['buy_now'])}" if v["buy_now"] else "Nobody is selling", lambda i: self.show(i, "buy"),
                  discord.ButtonStyle.success, off=not (v["buy_now"] and open_ and ok))
        self._btn("Offer My Price", self.ask_buy_price, discord.ButtonStyle.primary, off=not (open_ and ok))
        if v["owned"] and card_db.is_sellable(card):
            self._btn("Sell Mine", self.sell_this, discord.ButtonStyle.danger)
        if len(self.cards) > 1:
            self._btn("Previous", lambda i: self.turn(i, -1), row=1)
            self._btn(f"Next  {self.index + 1}/{len(self.cards)}", lambda i: self.turn(i, 1), row=1)
        self._btn("Back", lambda i: self.show(i, "home"), row=1)
        if not open_:
            note += "\nThe market is closed right now."
        return note.strip(), _file(await asyncio.to_thread(_card_bytes, v))

    async def _screen_buy(self, note):
        v = self.v
        self._btn("Yes, buy it", self.do_buy, discord.ButtonStyle.success)
        self._btn("Back", lambda i: self.show(i, "card"))
        bal = await asyncio.to_thread(economy.get_balance, self.uid)
        return (f"Buy {_name(v['card'])} for {_coins(v['buy_now'])}?\nYou have {_coins(bal)}.\n"
                "To earn on it later, put it on sale for other players."), None

    async def _screen_pick(self, note):
        """Choose cards to sell, the weakest first."""
        all_ = self.sellable
        pages = max(1, -(-len(all_) // PAGE))
        self.page %= pages
        part = all_[self.page * PAGE:(self.page + 1) * PAGE]
        opts = [discord.SelectOption(label=f"{c['playername']}  {c['ovr']} OVR"[:100], value=str(self.page * PAGE + i),
                                     description=f"Quick Sell {_sc(sl.sell_value(c))}" + ("  |  in your XI" if c["playername_key"] in self.in_xi else ""))
                for i, c in enumerate(part)]
        sel = ui.Select(placeholder=f"Choose cards ({self.page + 1}/{pages})", min_values=1, max_values=len(opts), options=opts)

        async def chosen(interaction: discord.Interaction):
            self.picked = [all_[int(x)] for x in sel.values]
            await self.show(interaction, "sell")
        sel.callback = chosen
        self.add_item(sel)
        if pages > 1:
            self._btn("Previous", lambda i: self.flip(i, -1), row=1)
            self._btn("Next", lambda i: self.flip(i, 1), row=1)
        self._btn("Back", lambda i: self.show(i, "home"), row=1)
        return f"{note}\n**Which card do you want to sell?**\nPick one card, or several to sell them to the bot at once.".strip(), None

    async def _screen_sell(self, note):
        self.items = await asyncio.to_thread(market.quote, [c["playername_key"] for c in self.picked])
        total = sum(i["value"] for i in self.items)
        quick = market_switch.quick_open()
        one = self.picked[0] if len(self.picked) == 1 else None
        if one:
            self.ask = market.price_of(one)
            self._btn(f"Put on Sale for {_sc(self.ask)}", self.list_now, discord.ButtonStyle.success)
            self._btn("Set My Price", self.ask_sell_price, discord.ButtonStyle.primary)
        self._btn(f"Quick Sell  +{_sc(total)}" if quick else "Quick Sell is off", self.do_quick, discord.ButtonStyle.danger, off=not quick)
        self._btn("Back", self.sell_back)
        lines = [f"{_name(c)}  {_sc(i['value'])}" for c, i in zip(self.picked, self.items)]
        more = len(lines) - 25
        text = "\n".join(lines[:25]) + (f"\nand {more} more" if more > 0 else "")
        if one:
            text = (f"**Sell {esc(one['playername'])}** ({one['ovr']} OVR)\n"
                    f"**Put on Sale:** other players can buy it. You get {_coins(self.ask - market.tax_of(self.ask))} when it sells.\n"
                    + (f"**Quick Sell:** the bot pays {_coins(total)} right now ({sl.SELL_CUT_PERCENT}% loss)." if quick else "Quick Sell is switched off."))
            v = await asyncio.to_thread(market.view, one["playername_key"], self.uid)
            if v["best_buy"]:
                text += f"\nHighest buyer right now: {_coins(v['best_buy'])}."
        else:
            text += (f"\n\nCards: {len(self.items)}\nTotal: {_coins(total)}  ({sl.SELL_CUT_PERCENT}% less than the market price)" if quick
                     else "\n\nQuick Sell is switched off. Choose one card and list it in the market.")
        gone = [c for c in self.picked if c["playername_key"] in self.in_xi]
        if gone:
            text += "\nA bench player takes the place in your XI."
        return f"{note}\n{text}".strip(), None

    async def _screen_orders(self, note):
        orders = await asyncio.to_thread(market.my_orders, self.uid)
        cards = await asyncio.to_thread(card_db.get_cards, [o["player_key"] for o in orders]) if orders else {}
        nm = lambda o: cards[o["player_key"]]["playername"] if o["player_key"] in cards else o["player_key"]
        if orders:
            sel = ui.Select(placeholder="Cancel an order", options=[discord.SelectOption(
                label=f"{'Buy' if o['side'] == 'buy' else 'Sell'} {nm(o)}"[:100], value=str(o["id"]), description=f"{_sc(o['price'])} coins") for o in orders[:25]])

            async def cancel(interaction: discord.Interaction):
                await interaction.response.defer()
                if self.cog.blocked(self.uid):
                    await self.show(interaction, note="Finish your match first.")
                    return
                r = await asyncio.to_thread(market.cancel, self.uid, int(sel.values[0]))
                await self.show(interaction, note=("Order cancelled. " + ("Your coins are back." if r["side"] == "buy" else "Your card is back.")) if r["ok"] else r["error"])
            sel.callback = cancel
            self.add_item(sel)
        self._btn("Back", lambda i: self.show(i, "home"), row=1)
        lines = [f"**{'BUY' if o['side'] == 'buy' else 'SELL'}**  {esc(nm(o))}  {_sc(o['price'])}  placed <t:{int(o['created'])}:R>" for o in orders]
        return f"{note}\n**My Orders**\n".lstrip() + ("\n".join(lines) or "You have no open orders."), None

    # ── actions ──────────────────────────────────────────────────────────────
    async def _stopped(self, interaction) -> bool:
        why = self.cog.blocked(self.uid)
        if why:
            await interaction.response.send_message(why, ephemeral=True)
        return bool(why)

    async def turn(self, interaction, step):
        self.index = (self.index + step) % len(self.cards)
        await self.show(interaction, "card")

    async def flip(self, interaction, step):
        self.page += step
        await self.show(interaction)

    async def ask_player(self, interaction):
        await interaction.response.send_modal(_Ask("Buy a player", "Player name", "Virat Kohli", self.found))

    async def found(self, interaction, text):
        cards = await asyncio.to_thread(find_buy_cards, security.clean_input(text))
        if not cards:
            await interaction.response.send_message(f"No player found matching `{sl.discord_safe(text)}`.", ephemeral=True)
            return
        self.cards, self.index = cards, 0
        await self.show(interaction, "card")

    async def ask_buy_price(self, interaction):
        v = self.v
        await interaction.response.send_modal(_Ask("Place a buy order", f"Your price ({_sc(v['low'])} to {_sc(v['high'])})", "Example: 2.5m, 80k, 1.2cr", self.do_buy_order))

    async def ask_sell_price(self, interaction):
        lo, hi = market.window(self.picked[0])
        await interaction.response.send_modal(_Ask("List your card", f"Your price ({_sc(lo)} to {_sc(hi)})", "Example: 2.5m, 80k, 1.2cr", self.do_list))

    async def do_buy(self, interaction):
        if await self._stopped(interaction):
            return
        await interaction.response.defer()
        r = await asyncio.to_thread(market.buy_now, self.uid, self.v["card"]["playername_key"], self.v["buy_now"])
        note = f"Bought {_name(self.v['card'])} for {_coins(r['price'])}." if r["ok"] else r["error"]
        await self.show(interaction, "card", note)
        await self.cog.tell(r.get("fills"))

    async def do_buy_order(self, interaction, text):
        if await self._stopped(interaction):
            return
        price, card = parse_price(text), self.v["card"]
        if price is None:
            await interaction.response.send_message("I can't read that price. Examples: `2500000`, `2.5m`, `80k`, `1.2cr`.", ephemeral=True)
            return
        await interaction.response.defer()
        r = await asyncio.to_thread(market.place_buy, self.uid, card["playername_key"], price)
        if not r["ok"]:
            note = r["error"]
        elif r["filled"]:
            note = f"Bought {_name(card)} for {_coins(r['price'])}."
        else:
            note = (f"Order placed: {_name(card)} for {_coins(price)}. The coins are held. The card comes to you as soon as the "
                    f"price is reached. You can cancel in My Orders at any time and get the coins back.")
        await self.show(interaction, "card", note)
        await self.cog.tell(r.get("fills"))

    def _load_sellable(self):
        self.entries = squad_entries(self.uid)
        self.in_xi = set(economy.get_xi(self.uid).values())
        self.sellable = [c for c in reversed(self.entries) if card_db.is_sellable(c) and not economy.is_myplayer_key(c["playername_key"])]

    async def open_sell(self, interaction):
        await asyncio.to_thread(self._load_sellable)
        self.page, self.from_card = 0, False
        if not self.sellable:
            await interaction.response.send_message("You have no cards to sell.", ephemeral=True)
            return
        await self.show(interaction, "pick")

    async def sell_this(self, interaction):
        await asyncio.to_thread(self._load_sellable)
        self.picked, self.from_card = [self.v["card"]], True
        await self.show(interaction, "sell")

    async def sell_back(self, interaction):
        await self.show(interaction, "card" if self.from_card else "pick" if self.sellable else "home")

    async def _after_sale(self, interaction, note):
        await asyncio.to_thread(self._load_sellable)
        self.picked = []
        await self.sell_back_with(interaction, note)

    async def sell_back_with(self, interaction, note):
        await self.show(interaction, "card" if self.from_card else "pick" if self.sellable else "home", note)

    async def do_quick(self, interaction):
        if await self._stopped(interaction):
            return
        await interaction.response.defer()
        sold: dict[str, int] = {}
        for i in self.items:
            sold[i["key"]] = sold.get(i["key"], 0) + 1
        have: dict[str, int] = {}
        for c in self.entries:
            have[c["playername_key"]] = have.get(c["playername_key"], 0) + 1
        bench = list(dict.fromkeys(c["playername_key"] for c in self.entries if sold.get(c["playername_key"], 0) < have[c["playername_key"]]))
        r = await asyncio.to_thread(market.quick_sell, self.uid, self.items, bench)
        if not r["ok"]:
            await self.show(interaction, "sell", r["error"])
            return
        n = len(self.items)
        what = _name(self.picked[0]) if n == 1 else f"{n} cards"
        await self._after_sale(interaction, f"Sold {what} for {_coins(r['total'])}. `rcundo` takes it back within 5 minutes.")

    async def do_list(self, interaction, text):
        price = parse_price(text)
        if price is None:
            await interaction.response.send_message("I can't read that price. Examples: `2500000`, `2.5m`, `80k`, `1.2cr`.", ephemeral=True)
            return
        await self.put_on_sale(interaction, price)

    async def list_now(self, interaction):
        await self.put_on_sale(interaction, self.ask)

    async def put_on_sale(self, interaction, price: int):
        if await self._stopped(interaction):
            return
        card = self.picked[0]
        await interaction.response.defer()
        bench = list(dict.fromkeys(c["playername_key"] for c in self.entries))
        r = await asyncio.to_thread(market.place_sell, self.uid, card["playername_key"], price, bench)
        if not r["ok"]:
            await self.show(interaction, "sell", r["error"])
            return
        if r["sold"]:
            note = f"Sold {_name(card)} for {_coins(r['price'])}. You got {_coins(r['net'])} after tax."
        else:
            note = (f"{_name(card)} is on sale for {_coins(price)}. You get {_coins(price - market.tax_of(price))} when it sells. "
                    f"It stays there until someone buys it or you take it back in My Orders.")
        await self._after_sale(interaction, note)
        await self.cog.tell(r["fills"])


class MarketCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        await asyncio.to_thread(market._load_factors)
        self.loop.start()

    async def cog_unload(self):
        self.loop.cancel()

    def blocked(self, uid: int) -> str | None:
        if _in_match(self.bot, uid):
            return "You can't use the market during a match."
        if has_pending(uid):
            return "You already have a command pending. Finish it first."
        return None

    @tasks.loop(minutes=LOOP_MINUTES)
    async def loop(self):
        try:
            fills = (await asyncio.to_thread(market.refresh_due))["fills"]
        except Exception as e:                           # try again in a few minutes
            print(f"[market] refresh failed: {type(e).__name__}: {e}")
            return
        await self.tell(fills)

    @loop.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    async def tell(self, fills):
        """Private message to a player whose order was filled. Closed DMs are fine."""
        for f in fills or []:
            card = await asyncio.to_thread(card_db.get_card, f["key"])
            who = _name(card) if card else f["key"]
            if f["side"] == "sell":
                text = f"{who} was sold for {_coins(f['price'])}. You got {_coins(f['net'])} after tax."
            else:
                text = f"Your order was filled: {who} for {_coins(f['price'])}."
                if f["where"] == "pending":
                    text += " Your squad is full, so the card waits in `rcpending`."
            try:
                user = self.bot.get_user(f["user"]) or await self.bot.fetch_user(f["user"])
                await user.send(text)
            except Exception:
                pass

    @commands.command(name="rcmarket")
    @economy_gate(BUYSELL_COOLDOWN)
    async def rcmarket(self, ctx: commands.Context, *, player: str = ""):
        """The transfer market: `rcmarket`, `rcmarket Virat Kohli` or `rcmarket sell 1 20`."""
        if not await _need_debut(ctx):
            return
        v = MarketView(self, ctx.author.id)
        text = security.clean_input(player)
        sell = re.fullmatch(r"sell\s+(.+)", text.strip(), re.I)
        many = re.fullmatch(r"(\d{1,4})(?:\s*(?:-|to|\s)\s*(\d{1,4}))?", sell.group(1).strip(), re.I) if sell else None
        if sell:
            await asyncio.to_thread(v._load_sellable)
        if many:
            a = int(many.group(1))
            b, n = int(many.group(2) or a), len(v.entries)
            if a < 1 or b < a or b > n:
                await ctx.send(f"Use the numbers of `rcsquad`, for example `rcmarket sell 1 20`. You have {n} cards.")
                return
            v.picked = [c for c in v.entries[a - 1:b] if card_db.is_sellable(c) and not economy.is_myplayer_key(c["playername_key"])]
            if not v.picked:
                await ctx.send("These cards can't be sold.")
                return
            v.mode, v.from_card = "sell", False
        elif sell:
            q = sell.group(1).strip().lower()
            hits = [c for c in v.sellable if q in c["playername_key"]]
            hits = [c for c in hits if c["playername_key"] == q] or hits
            if not hits:
                await ctx.send(f"You have no card to sell that matches `{sl.discord_safe(q)}`.")
                return
            v.from_card = False
            if len({c["playername_key"] for c in hits}) == 1:
                v.picked, v.mode = hits[:1], "sell"
            else:                                        # several cards of the same name: let him choose
                v.sellable, v.mode = hits, "pick"
        elif text.strip():
            v.cards = await asyncio.to_thread(find_buy_cards, text)
            if not v.cards:
                await ctx.send(f"No player found matching `{sl.discord_safe(text)}`.")
                return
            v.mode = "card"
        await self._open(ctx, v)

    async def _open(self, ctx, v: MarketView):
        content, file = await v.build()
        v.message = await ctx.send(content[:2000] or None, view=v, **({"file": file} if file else {}))

    @commands.command(name="rcbuy", aliases=["rcsell", "rcms"])
    @economy_gate(BUYSELL_COOLDOWN)
    async def shortcuts(self, ctx: commands.Context, *, rest: str = ""):
        """`rcbuy <player>`, `rcsell <player>` and `rcms 1 20` open the same screens as rcmarket."""
        if ctx.invoked_with.lower() == "rcbuy":
            await self.rcmarket.callback(self, ctx, player="" if rest.lower().startswith("sell ") else rest)
        elif rest.strip():
            await self.rcmarket.callback(self, ctx, player=f"sell {rest}")
        elif await _need_debut(ctx):
            v = MarketView(self, ctx.author.id)
            await asyncio.to_thread(v._load_sellable)
            v.mode, v.from_card = "pick" if v.sellable else "home", False
            await self._open(ctx, v)

    @commands.command(name="rcmarketswitch")
    async def rcmarketswitch(self, ctx: commands.Context, *, state: str = ""):
        """Owner: `rcmarketswitch off` closes buying, `rcmarketswitch quick off` switches Quick Sell off (on = back)."""
        if ctx.author.id != OWNER_ID:
            return
        words = state.lower().split()
        if words and words[-1] in ("on", "off"):
            fn = market_switch.set_quick if words[0] == "quick" else market_switch.set_open
            await asyncio.to_thread(fn, words[-1] == "on")
        await ctx.send(f"Buying: **{'open' if market_switch.is_open() else 'closed'}** (`rcmarketswitch on` / `off`)\n"
                       f"Quick Sell: **{'on' if market_switch.quick_open() else 'off'}** (`rcmarketswitch quick on` / `quick off`)")


async def setup(bot: commands.Bot):
    await bot.add_cog(MarketCog(bot))
