"""Card Duel: bet one card on a match.

`rcduel @user <your card>`
  1. The other player picks one of THEIR cards with the SAME OVR (menu), or declines.
  2. You confirm. The match starts right away in this channel (DUEL_OVERS overs).
  3. Winner keeps his card AND gets the loser's card. Tie (after the boundary count) = nobody loses.
     Going AFK / `rccancel` by a player = that player loses his card.
     Bot restart or a moderator cancel = no result, both keep their cards.

While the match runs both squads are locked (rcsell / rcms / rctrade refuse during a match),
and the transfer at the end re-checks everything inside one database transaction.
"""
from __future__ import annotations

import asyncio
import time

import discord
from discord import ui
from discord.ext import commands

import card_db
import economy
import security
import squad_logic as sl
from security import OwnedView, esc

DUEL_OVERS = 2
PICK_SECONDS = 90
CONFIRM_SECONDS = 60
DAILY_LIMIT = 0            # duels a player may START per day (0 = no limit)

_pending: set[int] = set()  # users with a duel offer waiting (one at a time)
_started: dict[int, list[float]] = {}


def _line(c: dict) -> str:
    return f"**{esc(str(c['playername']))}**  ·  {int(c['ovr'])} OVR"


def _today_count(uid: int) -> int:
    now = time.time()
    lst = [t for t in _started.get(uid, []) if now - t < 86400]
    _started[uid] = lst
    return len(lst)


def _replacement(uid: int, key: str) -> str | None:
    """Best bench card that takes the XI slot if the lost card was in the XI."""
    xi = set(economy.get_xi(uid).values())
    if key not in xi:
        return None
    bench = [c for c in sl.owned_cards(uid) if c["playername_key"] not in xi and c["playername_key"] != key]
    return max(bench, key=lambda c: c["ovr"])["playername_key"] if bench else None


def _stakeable(c: dict) -> bool:
    k = c["playername_key"]
    return not economy.is_myplayer_key(k)


class _Base(OwnedView):
    def __init__(self, ids, timeout, a: discord.Member, b: discord.Member):
        super().__init__(ids, timeout=timeout)
        self.a, self.b = a, b
        self.done = False
        self.message: discord.Message | None = None

    def _finish(self):
        self.done = True
        _pending.discard(self.a.id)
        _pending.discard(self.b.id)
        self.stop()

    async def on_timeout(self) -> None:
        if not self.done:
            self._finish()
            try:
                if self.message:
                    await self.message.edit(content="⌛ Duel offer expired.", embed=None, view=None)
            except discord.HTTPException:
                pass


class DuelPickView(_Base):
    """Step 1: the challenged player picks his same-OVR card (or declines)."""

    def __init__(self, a, b, mine: dict, options: list[dict]):
        super().__init__({a.id, b.id}, PICK_SECONDS, a, b)
        self.mine = mine
        sel = ui.Select(placeholder=f"Pick your {int(mine['ovr'])} OVR card to bet",
                        options=[discord.SelectOption(label=str(c["playername"])[:100], value=c["playername_key"][:100],
                                                      description=f"{int(c['ovr'])} OVR")
                                 for c in options[:25]])
        sel.callback = self._picked
        self.add_item(sel)
        self._sel = sel

    async def _picked(self, interaction: discord.Interaction):
        if interaction.user.id != self.b.id:
            await interaction.response.send_message(f"Only {esc(self.b.display_name)} picks here.", ephemeral=True)
            return
        if self.done:
            await interaction.response.defer()
            return
        key = self._sel.values[0]
        theirs = card_db.get_card(key)
        if theirs is None or int(theirs["ovr"]) != int(self.mine["ovr"]):
            await interaction.response.send_message("That card is not available.", ephemeral=True)
            return
        self.done = True
        self.stop()
        view = DuelConfirmView(self.a, self.b, self.mine, theirs)
        e = discord.Embed(
            title="⚔️ Card Duel",
            description=(f"**{esc(self.a.display_name)}** bets:\n{_line(self.mine)}\n\n"
                         f"**{esc(self.b.display_name)}** bets:\n{_line(theirs)}\n\n"
                         f"**{DUEL_OVERS} overs.** The winner takes BOTH cards. Tie = nobody loses.\n"
                         f"Leaving the match or `rccancel` = you lose your card."),
            color=discord.Color.red())
        e.set_footer(text=f"{self.a.display_name}: press Start Duel within {CONFIRM_SECONDS} seconds")
        await interaction.response.edit_message(content=self.a.mention, embed=e, view=view)
        view.message = interaction.message

    @ui.button(label="Decline", style=discord.ButtonStyle.danger)
    async def decline(self, interaction: discord.Interaction, button: ui.Button):
        if self.done:
            await interaction.response.defer()
            return
        self._finish()
        word = "declined" if interaction.user.id == self.b.id else "cancelled"
        await interaction.response.edit_message(content=f"❌ Duel {word}.", embed=None, view=None)


class DuelConfirmView(_Base):
    """Step 2: the challenger confirms; the match starts."""

    def __init__(self, a, b, mine: dict, theirs: dict):
        super().__init__({a.id, b.id}, CONFIRM_SECONDS, a, b)
        self.mine, self.theirs = mine, theirs

    @ui.button(label="Start Duel", style=discord.ButtonStyle.success, emoji="⚔️")
    async def start(self, interaction: discord.Interaction, button: ui.Button):
        if interaction.user.id != self.a.id:
            await interaction.response.send_message(f"Only {esc(self.a.display_name)} can start the duel.", ephemeral=True)
            return
        if self.done:
            await interaction.response.defer()
            return
        self._finish()
        err = _check_ready(interaction.client, interaction.channel, self.a, self.b, self.mine, self.theirs)
        if err:
            await interaction.response.edit_message(content=f"❌ Duel cancelled: {err}", embed=None, view=None)
            return
        await interaction.response.edit_message(view=None)
        await _launch(interaction.channel, self.a, self.b, self.mine, self.theirs)

    @ui.button(label="Cancel", style=discord.ButtonStyle.danger)
    async def cancel(self, interaction: discord.Interaction, button: ui.Button):
        if self.done:
            await interaction.response.defer()
            return
        self._finish()
        await interaction.response.edit_message(content="❌ Duel cancelled.", embed=None, view=None)


def _check_ready(bot, channel, a, b, mine, theirs) -> str | None:
    from views import active_games
    from squad_cog import _in_match
    if economy.AUCTION_LOCK:
        return "the Live Auction is running."
    if channel is None or channel.id in active_games:
        return "a match is already running in this channel."
    for who in (a, b):
        if _in_match(bot, who.id):
            return f"{esc(who.display_name)} is already in a match."
    if not economy.owns(a.id, mine["playername_key"]) or not economy.owns(b.id, theirs["playername_key"]):
        return "one of the cards is no longer owned."
    c1, c2 = card_db.get_card(mine["playername_key"]), card_db.get_card(theirs["playername_key"])
    if c1 is None or c2 is None or int(c1["ovr"]) != int(c2["ovr"]):
        return "the two cards no longer have the same OVR."
    for who in (a, b):
        problem = sl.xi_problem_for_match(who.id, DUEL_OVERS)
        if problem:
            return f"{esc(who.display_name)} {problem}."
    return None


async def _launch(channel, a, b, mine, theirs):
    from views import active_games, start_toss
    from game import GameState
    from data import random_match_conditions
    try:
        game = GameState(channel.id, a, b, DUEL_OVERS)
        for uid in (a.id, b.id):
            game.teams[uid] = sl.build_match_team(uid)
            game.team_pks[uid] = []
            game.impact_subs_pool[uid] = sl.build_impact_subs_players(uid)
            game.impact_used[uid] = False
        game.duel = {"stakes": {a.id: mine["playername_key"], b.id: theirs["playername_key"]},
                     "names": {a.id: a.display_name, b.id: b.display_name}, "settled": False}
        cond = random_match_conditions()
        game.conditions = cond
        game.pitch_type = cond["pitch_type"]
        active_games[channel.id] = game
        _started.setdefault(a.id, []).append(time.time())
        e = discord.Embed(title="⚔️ Card Duel started", color=discord.Color.red(),
                          description=(f"**{esc(a.display_name)}**: {_line(mine)}\n"
                                       f"**{esc(b.display_name)}**: {_line(theirs)}\n\n"
                                       f"**{DUEL_OVERS} overs**  |  {cond.get('venue', '')}  |  "
                                       f"{cond.get('weather_emoji', '')} {cond.get('weather', '')}\n"
                                       f"Winner takes both cards."))
        if cond.get("gif_url"):
            e.set_image(url=cond["gif_url"])
        await channel.send(embed=e)
        await start_toss(channel, game)
    except Exception as ex:
        print(f"[duel] launch failed: {type(ex).__name__}: {ex}")
        active_games.pop(channel.id, None)
        try:
            await channel.send("❌ The duel could not start (bot problem). Nobody loses a card.")
        except discord.HTTPException:
            pass


async def _settle(channel, game, winner: int | None, loser: int | None, why: str = "") -> None:
    d = game.__dict__.get("duel")
    if not d or d.get("settled"):
        return
    d["settled"] = True
    names, stakes = d["names"], d["stakes"]
    if winner is None or loser is None:
        try:
            await channel.send(f"⚔️ **Duel tied.** {why}Both players keep their cards.".replace("  ", " "))
        except discord.HTTPException:
            pass
        return
    key = stakes[loser]
    rep = await asyncio.to_thread(_replacement, loser, key)
    try:
        res = await asyncio.to_thread(economy.duel_transfer, loser, key, winner, rep)
    except Exception as ex:
        print(f"[duel] transfer failed: {type(ex).__name__}: {ex}")
        res = "the transfer failed (bot problem)."
    card = card_db.get_card(key) or {"playername": key, "ovr": "?"}
    if res in ("added", "pending"):
        extra = "\n-# It is waiting in `rcpending` (duplicate or full squad)." if res == "pending" else ""
        text = (f"⚔️ **{esc(names.get(winner, '?'))} wins the duel!** {why}\n"
                f"They keep their card and take **{esc(str(card['playername']))}** ({card['ovr']} OVR) "
                f"from {esc(names.get(loser, '?'))}.{extra}")
    else:
        text = f"⚔️ **{esc(names.get(winner, '?'))} wins the duel**, but the card could not be moved: {res}"
        print(f"[duel] winner={winner} loser={loser} key={key}: {res}")
    try:
        await channel.send(text)
    except discord.HTTPException:
        pass


async def after_match(channel, game) -> None:
    """views.py: a duel match finished normally."""
    if not game.__dict__.get("duel"):
        return
    try:
        inn1, inn2 = game.bowling_user_id, game.batting_user_id
        idx = game.winner_index()
        if idx is None:
            await _settle(channel, game, None, None)
            return
        w = inn2 if idx == 1 else inn1
        await _settle(channel, game, w, inn1 if w == inn2 else inn2)
    except Exception as ex:
        print(f"[duel] result failed: {type(ex).__name__}: {ex}")


async def after_forfeit(channel, game, leaver_id) -> None:
    """views.py (AFK) / rccancel by a player: the leaver loses his card. Unknown leaver = no result."""
    if not game.__dict__.get("duel"):
        return
    try:
        ids = list(game.duel["stakes"])
        if leaver_id not in ids:
            await _settle(channel, game, None, None, "The match ended without a result. ")
            return
        other = ids[0] if ids[1] == leaver_id else ids[1]
        await _settle(channel, game, other, leaver_id, "(the other player left the match)")
    except Exception as ex:
        print(f"[duel] forfeit failed: {type(ex).__name__}: {ex}")


class DuelCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="rcduel")
    @commands.cooldown(1, 10, commands.BucketType.user)
    @security.match_channel_check()
    async def rcduel(self, ctx: commands.Context, member: discord.Member, *, card: str = ""):
        """Bet a card on a match: `rcduel @user Virat Kohli`. They bet a card with the same OVR; the winner takes both."""
        from squad_cog import _need_debut, _in_match
        from views import active_games
        if not await _need_debut(ctx):
            return
        a, b = ctx.author, member
        card = security.clean_input(card, 80).strip()
        if not card:
            await ctx.send("Usage: `rcduel @user Your Player` (for example `rcduel @Rahul Virat Kohli`).")
            return
        if b.bot or b.id == a.id:
            await ctx.send("❌ Pick another real player.")
            return
        if security.is_banned(b.id):
            await ctx.send("❌ You can't duel that user.")
            return
        if not economy.user_exists(b.id):
            await ctx.send(f"❌ {esc(b.display_name)} hasn't debuted yet.")
            return
        if economy.AUCTION_LOCK:
            await ctx.send(f"❌ {economy.AUCTION_LOCK_MSG}")
            return
        if a.id in _pending or b.id in _pending:
            await ctx.send("❌ One of you already has a duel offer waiting. Finish that first.")
            return
        if ctx.channel.id in active_games:
            await ctx.send("❌ A match is already running in this channel.")
            return
        if _in_match(self.bot, a.id) or _in_match(self.bot, b.id):
            await ctx.send("❌ One of you is in a match right now.")
            return
        if DAILY_LIMIT and _today_count(a.id) >= DAILY_LIMIT:
            await ctx.send(f"❌ You can start {DAILY_LIMIT} duels a day. Try again tomorrow.")
            return
        mine, err = sl.resolve_owned(a.id, card)
        if mine is None:
            await ctx.send(f"❌ {err}")
            return
        if not _stakeable(mine):
            await ctx.send("❌ Your My Player card can't be bet.")
            return
        for who in (a, b):
            problem = sl.xi_problem_for_match(who.id, DUEL_OVERS)
            if problem:
                await ctx.send(f"❌ {'You' if who is a else esc(who.display_name)} {problem}.")
                return
        ovr = int(mine["ovr"])
        cards = await asyncio.to_thread(sl.owned_cards, b.id)
        seen, options = set(), []
        for c in sorted(cards, key=lambda c: str(c["playername"]).lower()):
            k = c["playername_key"]
            if int(c["ovr"]) != ovr or k in seen or not _stakeable(c):
                continue
            seen.add(k)
            options.append(c)
        if not options:
            await ctx.send(f"❌ {esc(b.display_name)} has no **{ovr} OVR** card to bet.")
            return
        _pending.update({a.id, b.id})
        try:
            view = DuelPickView(a, b, mine, options)
            more = f"\n-# Showing 25 of {len(options)} cards." if len(options) > 25 else ""
            e = discord.Embed(
                title="⚔️ Card Duel challenge",
                description=(f"**{esc(a.display_name)}** bets:\n{_line(mine)}\n\n"
                             f"**{esc(b.display_name)}**, pick one of your **{ovr} OVR** cards to bet, or decline.\n"
                             f"{DUEL_OVERS}-over match. **The winner takes both cards.**{more}"),
                color=discord.Color.red())
            e.set_footer(text=f"Pick within {PICK_SECONDS} seconds")
            view.message = await ctx.send(content=b.mention, embed=e, view=view)
        except Exception:
            _pending.discard(a.id)
            _pending.discard(b.id)
            raise


async def setup(bot: commands.Bot):
    await bot.add_cog(DuelCog(bot))
