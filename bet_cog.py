"""rcbet: card bet between two players, winner takes all (rules: bet.py, picture: bet_image.py).

  rcbet @user                 invite somebody (they have to accept)
  rcbet add <card>, <card>    put cards in (or the "Add cards" button: a menu with ticks)
  rcbet remove <card>         take one out
  rcbet cancel                stop the bet
  rcbet history               last bets and win rate
  rcbet                       how it works / link to the open bet

Flow: both choose -> both LOCK -> both CONFIRM -> fair 50-50 draw -> every card goes to the winner.
While a bet is open both players can only look at things: every other text or slash command is refused
(_bet_check, blocks_slash). The cards are checked again in the same transaction that moves them.
"""
from __future__ import annotations

import asyncio
import io
import time
from typing import Optional

import discord
from discord import ui
from discord.ext import commands

import bet
import bet_image
import card_db
import emojis
import sales
import security
from bot_guard import MaintenancePrefixBlocked, is_staff
from security import esc
from squad_cog import _in_match

INVITE_SECONDS = 60
OPEN_SECONDS = 600                       # an open bet closes after 10 minutes, so nobody stays blocked
CONFIRM_DELAY = 3                        # seconds both can look at the final bet before Confirm works
GOLD = discord.Color.from_rgb(246, 200, 108)
RED = discord.Color.from_rgb(200, 70, 76)
# text commands that only show something: allowed while a bet is open
LOOK_ONLY = {"rchelp", "rcsquad", "rcxi", "rcovr", "rcview", "rcprofile", "rcbal", "rcrank", "rcranktop", "rchall",
             "rcachievements", "rcleaderboard", "rcplaystyle", "rcprice", "rcprices", "rccd", "rcspawns",
             "rcmessages", "rcinvites", "rcgtc", "rcclutch", "rcautolimit", "rcbetallow", "admin", "rcbet"}

SOURCES = "wild spawns, claims, votes, ranked, redeem codes and giveaways"
WHICH = f"Only **free cards** can be used: {SOURCES}." if sales.OPEN else "Any card you own can be used."
NONE_LEFT = "You have no card that can be used. " + (WHICH if sales.OPEN else "The last copy of a card in your XI stays safe.")

_active: dict[int, "Bet"] = {}           # user id -> the open bet (both players point to the same one)


def blocks_slash(interaction: discord.Interaction) -> bool:
    """Used by bot_guard.GuardedTree: no slash commands for a player with an open bet."""
    return interaction.user.id in _active and not is_staff(interaction.user)


async def _bet_check(ctx: commands.Context) -> bool:
    if ctx.author.id not in _active or ctx.command is None or ctx.command.qualified_name.split(" ")[0] in LOOK_ONLY:
        return True
    await ctx.send("You have an open bet. Finish it or use `rcbet cancel` first.", delete_after=12)
    raise MaintenancePrefixBlocked("open bet")          # already answered: stay quiet


class Side:
    def __init__(self, user):
        self.user = user
        self.cards: dict[str, int] = {}                 # player_key -> copies
        self.rows: dict[str, object] = {}               # player_key -> card row
        self.locked = self.confirmed = False
        self.avatar: bytes | None = None

    @property
    def count(self) -> int:
        return sum(self.cards.values())

    def flat(self) -> list:
        out = [self.rows[k] for k, n in self.cards.items() for _ in range(n)]
        return sorted(out, key=lambda c: -int(c["ovr"]))

    def state(self) -> str:
        return "CONFIRMED" if self.confirmed else "LOCKED" if self.locked else f"CHOOSING  {self.count}/{bet.MAX_CARDS}"


class Bet:
    def __init__(self, a, b, channel):
        self.sides = {a.id: Side(a), b.id: Side(b)}
        self.channel = channel
        self.message: discord.Message | None = None
        self.view: BetView | None = None
        self.lock = asyncio.Lock()                      # one change at a time
        self.over = False
        self.locked_at: float | None = None
        self.task: asyncio.Task | None = None

    @property
    def both(self) -> list[Side]:
        return list(self.sides.values())

    @property
    def final(self) -> bool:
        return all(s.locked for s in self.both)

    def embed(self, title: str, text: str, color=GOLD) -> discord.Embed:
        e = discord.Embed(title=title, description=text, color=color)
        e.set_image(url=f"attachment://{bet_image.FILENAME}")
        return e

    async def file(self, phase: str, winner: int | None = None) -> discord.File:
        sides = [{"name": s.user.display_name, "avatar": s.avatar, "state": s.state(), "cards": s.flat(),
                  "won": None if winner is None else s.user.id == winner} for s in self.both]
        return discord.File(io.BytesIO(await asyncio.to_thread(bet_image.build, sides, phase)), bet_image.FILENAME)

    async def show(self) -> None:
        """Draw the open bet again."""
        if self.over or self.message is None:
            return
        if self.final:
            e = self.embed("Final check", "Both sides are locked. Look at the cards once more, then press **Confirm**.\n"
                           "**The winner takes every card. This can't be undone.**")
        else:
            e = self.embed("Card Bet", f"Press **Add cards** or write `rcbet add <card>, <card>`, then press **Lock**.\n"
                           f"Up to **{bet.MAX_CARDS}** cards each. Fair **50-50** draw, winner takes all.")
        e.set_footer(text="Free cards only: no cards from packs, drafts or the store" if sales.OPEN else "Any card can be used. The winner takes all.")
        self.view.refresh()
        try:
            await self.message.edit(embed=e, attachments=[await self.file("confirm" if self.final else "choose")], view=self.view)
        except discord.HTTPException as ex:
            print(f"[bet] screen update failed: {ex}")

    def close(self) -> None:
        self.over = True
        for uid in self.sides:
            if _active.get(uid) is self:
                del _active[uid]
        if self.view is not None:
            self.view.stop()
        if self.task is not None and self.task is not asyncio.current_task():
            self.task.cancel()

    async def cancel(self, why: str) -> None:
        if self.over:
            return
        self.close()
        if self.message is not None:
            try:
                await self.message.edit(embed=discord.Embed(title="Bet cancelled", description=f"{why}\nNobody lost a card.", color=RED),
                                        attachments=[], view=None)
            except discord.HTTPException:
                pass

    async def expire(self) -> None:
        await asyncio.sleep(OPEN_SECONDS)
        async with self.lock:
            await self.cancel("The bet was open for too long.")

    async def finish(self) -> None:
        """Both confirmed (called with self.lock held)."""
        a, b = self.both
        if _in_match(self.view.bot, a.user.id) or _in_match(self.view.bot, b.user.id):
            await self.cancel("One of the players is in a match.")
            return
        res = await asyncio.to_thread(bet.settle, a.user.id, b.user.id, dict(a.cards), dict(b.cards))
        if isinstance(res, str):
            await self.cancel(res)
            return
        self.close()                                    # the cards have moved: everything below is only show
        try:
            await self.message.edit(embed=self.embed("Drawing the winner...", f"{a.user.mention} or {b.user.mention}?"),
                                    attachments=[await self.file("draw")], view=None)
            await asyncio.sleep(3)
        except discord.HTTPException:
            pass
        w = self.sides[res["winner"]]
        lo = self.sides[res["loser"]]
        got = "\n".join(f"{emojis.TICK} **{esc(c['playername'])}** {c['ovr']} OVR" for c in lo.flat())
        text = f"{w.user.mention} wins the draw and takes **{lo.count}** card{'s' if lo.count != 1 else ''} from {lo.user.mention}.\n\n{got}"
        if res["waiting"]:
            text += f"\n\nSquad full: **{res['waiting']}** card(s) are waiting in `rcpending`."
        e = self.embed(f"{esc(w.user.display_name)} wins", text)
        try:
            await self.message.edit(embed=e, attachments=[await self.file("done", res["winner"])])
        except discord.HTTPException:
            try:
                await self.channel.send(embed=discord.Embed(title=e.title, description=text, color=GOLD))
            except discord.HTTPException:
                pass

    # ── changing a side (always with self.lock held) ──
    async def put(self, uid: int, wanted: dict[str, int], replace: bool = False) -> str | None:
        """Add cards (replace=True: exactly these cards). None = done, else the reason."""
        s = self.sides[uid]
        if self.over:
            return "This bet is over."
        if s.locked:
            return "You already locked your cards."
        have = await asyncio.to_thread(bet.available, uid)
        new = dict(wanted) if replace else {**s.cards}
        if not replace:
            for k, n in wanted.items():
                new[k] = new.get(k, 0) + n
        for k, n in new.items():
            if have.get(k, 0) < n:
                return NOT_ALLOWED if not have.get(k) else "You have no more free copies of that card."
        if sum(new.values()) > bet.MAX_CARDS:
            return f"You can put in up to {bet.MAX_CARDS} cards."
        rows = await asyncio.to_thread(card_db.get_cards, list(new)) if new else {}
        s.cards = {k: n for k, n in new.items() if k in rows}
        s.rows = {k: rows[k] for k in s.cards}
        return None


HELP = (f"`rcbet @user` to challenge a player\n`rcbet add <card>, <card>` to put cards in\n`rcbet remove <card>` to take one out\n"
        f"`rcbet cancel` to stop\n`rcbet history` for your last bets\n\nBoth put in 1 to {bet.MAX_CARDS} cards, a fair **50-50** draw "
        f"picks one player and the winner takes **every card**. {WHICH}")
NOT_ALLOWED = (f"That card can't be used. {WHICH} Your last copy can't be used if it is in your XI, an impact sub or "
               "your favourite.")


class InviteView(ui.View):
    def __init__(self, cog, a, b):
        super().__init__(timeout=INVITE_SECONDS)
        self.cog, self.a, self.b, self.message, self.done = cog, a, b, None, False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.b.id or (interaction.user.id == self.a.id and interaction.data.get("custom_id") == self.no.custom_id):
            return True
        await interaction.response.send_message("This invite isn't for you.", ephemeral=True)
        return False

    @ui.button(label="Accept", style=discord.ButtonStyle.success)
    async def yes(self, interaction: discord.Interaction, button: ui.Button):
        if self.done:
            return
        self.done = True
        self.stop()
        self.cog.invites.pop(self.a.id, None)
        await interaction.response.defer()
        bad = await self.cog.why_not(self.a, self.b)
        if bad:
            await interaction.edit_original_response(embed=discord.Embed(title="Bet not started", description=bad, color=RED), view=None)
            return
        g = Bet(self.a, self.b, interaction.channel)
        g.view = BetView(self.cog.bot, g)
        g.message = interaction.message
        _active[self.a.id] = _active[self.b.id] = g      # no await between the check above and this line
        g.task = asyncio.create_task(g.expire())
        for s in g.both:
            try:
                s.avatar = await asyncio.wait_for(s.user.display_avatar.replace(size=128, format="png").read(), 4)
            except Exception:
                s.avatar = None
        async with g.lock:
            await g.show()

    @ui.button(label="Decline", style=discord.ButtonStyle.secondary)
    async def no(self, interaction: discord.Interaction, button: ui.Button):
        self.done = True
        self.stop()
        self.cog.invites.pop(self.a.id, None)
        await interaction.response.edit_message(embed=discord.Embed(title="Bet declined", color=RED), view=None)

    async def on_timeout(self):
        self.done = True
        self.cog.invites.pop(self.a.id, None)
        if self.message is not None:
            try:
                await self.message.edit(embed=discord.Embed(title="Bet invite expired", color=RED), view=None)
            except discord.HTTPException:
                pass


class BetView(ui.View):
    def __init__(self, bot, g: Bet):
        super().__init__(timeout=None)                  # Bet.expire closes it
        self.bot, self.g = bot, g
        self.refresh()

    def refresh(self) -> None:
        self.clear_items()
        for item in ((self.confirm, self.stop_bet) if self.g.final else (self.add_cards, self.reset, self.lock_side, self.stop_bet)):
            self.add_item(item)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id in self.g.sides and not security.is_banned(interaction.user.id):
            return True
        await interaction.response.send_message("You are not part of this bet.", ephemeral=True)
        return False

    @ui.button(label="Add cards", style=discord.ButtonStyle.primary)
    async def add_cards(self, interaction: discord.Interaction, button: ui.Button):
        await open_picker(interaction, self.g)

    @ui.button(label="Reset", style=discord.ButtonStyle.secondary)
    async def reset(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.defer()
        async with self.g.lock:
            bad = await self.g.put(interaction.user.id, {}, replace=True)
            if not bad:
                await self.g.show()
        if bad:
            await interaction.followup.send(bad, ephemeral=True)

    @ui.button(label="Lock", style=discord.ButtonStyle.success)
    async def lock_side(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.defer()
        async with self.g.lock:
            s = self.g.sides[interaction.user.id]
            bad = "You already locked your cards." if s.locked else None if s.count else "Add at least one card first."
            if not bad and not self.g.over:
                s.locked = True
                if self.g.final:
                    self.g.locked_at = time.monotonic()
                await self.g.show()
        if bad:
            await interaction.followup.send(bad, ephemeral=True)

    @ui.button(label="Confirm", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: ui.Button):
        if time.monotonic() - (self.g.locked_at or 0) < CONFIRM_DELAY:
            await interaction.response.send_message("Take a second to look at both sides, then press Confirm again.", ephemeral=True)
            return
        await interaction.response.defer()
        async with self.g.lock:
            s = self.g.sides[interaction.user.id]
            if self.g.over or s.confirmed or not self.g.final:
                return
            s.confirmed = True
            if all(x.confirmed for x in self.g.both):
                await self.g.finish()
            else:
                await self.g.show()

    @ui.button(label="Cancel", style=discord.ButtonStyle.danger)
    async def stop_bet(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.defer()
        async with self.g.lock:
            await self.g.cancel(f"{interaction.user.mention} left the bet.")

    async def on_error(self, interaction, error, item):
        print(f"[bet] button failed: {type(error).__name__}: {error}")
        async with self.g.lock:
            await self.g.cancel("Something went wrong.")


class PickView(ui.View):
    """Private menu of the caught cards, 25 on a page. Ticks are kept over the pages, Save puts them in."""

    def __init__(self, g: Bet, uid: int, cards: list, have: dict[str, int]):
        super().__init__(timeout=180)
        self.g, self.uid, self.cards, self.have, self.page = g, uid, cards, have, 0
        self.picked = dict(g.sides[uid].cards)
        self.pages = max(1, (len(cards) + 24) // 25)
        self.draw()

    def draw(self):
        self.clear_items()
        part = self.cards[self.page * 25:self.page * 25 + 25]
        sel = ui.Select(placeholder=f"Choose cards ({sum(self.picked.values())}/{bet.MAX_CARDS})", min_values=0,
                        max_values=min(len(part), bet.MAX_CARDS), options=[discord.SelectOption(
                            label=str(c["playername"])[:100], value=c["playername_key"][:100],
                            description=f"{c['ovr']} OVR" + (f", {self.have[c['playername_key']]} copies" if self.have[c["playername_key"]] > 1 else ""),
                            default=c["playername_key"] in self.picked) for c in part])

        async def chosen(interaction: discord.Interaction):
            here = {c["playername_key"] for c in part}
            self.picked = {k: n for k, n in self.picked.items() if k not in here or k in sel.values}
            for k in sel.values:
                self.picked.setdefault(k, 1)
            self.draw()
            await interaction.response.edit_message(content=self.text(), view=self)
        sel.callback = chosen
        self.add_item(sel)
        if self.pages > 1:
            for label, step in (("Previous", -1), ("Next", 1)):
                b = ui.Button(label=label, disabled=not 0 <= self.page + step < self.pages)

                async def turn(interaction: discord.Interaction, step=step):
                    self.page += step
                    self.draw()
                    await interaction.response.edit_message(content=self.text(), view=self)
                b.callback = turn
                self.add_item(b)
        self.add_item(self.save)

    def text(self) -> str:
        n = sum(self.picked.values())
        warn = f"\nToo many: take out {n - bet.MAX_CARDS}." if n > bet.MAX_CARDS else ""
        return f"**{n}/{bet.MAX_CARDS}** cards chosen. Page {self.page + 1}/{self.pages}.{warn}\nUse `rcbet add` for a second copy of the same card."

    @ui.button(label="Save", style=discord.ButtonStyle.success)
    async def save(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.defer()
        async with self.g.lock:
            bad = await self.g.put(self.uid, self.picked, replace=True)
            if not bad:
                await self.g.show()
        if bad:
            await interaction.followup.send(bad, ephemeral=True)
            return
        self.stop()
        await interaction.edit_original_response(content="Saved.", view=None)


async def open_picker(interaction: discord.Interaction, g: Bet) -> None:
    await interaction.response.defer(ephemeral=True, thinking=True)
    uid = interaction.user.id
    if g.sides[uid].locked:
        await interaction.followup.send("You already locked your cards.", ephemeral=True)
        return
    have = await asyncio.to_thread(bet.available, uid)
    found = await asyncio.to_thread(card_db.get_cards, list(have)) if have else {}
    cards = sorted(found.values(), key=lambda c: (-int(c["ovr"]), c["playername_key"]))
    if not cards:
        await interaction.followup.send(NONE_LEFT, ephemeral=True)
        return
    v = PickView(g, uid, cards, have)
    await interaction.followup.send(v.text(), view=v, ephemeral=True)


class BetCog(commands.Cog, name="Bet"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.invites: dict[int, float] = {}

    async def cog_load(self):
        self.bot.add_check(_bet_check)
        try:
            n = await asyncio.to_thread(bet.init)
            if n:
                print(f"[bet] {n} cards caught earlier are ready for rcbet")
        except Exception as e:
            print(f"[bet] setup failed: {type(e).__name__}: {e}")

    async def cog_unload(self):
        self.bot.remove_check(_bet_check)
        for g in set(_active.values()):
            await g.cancel("The bot is restarting.")

    async def why_not(self, a, b) -> str | None:
        import economy_cog
        for u in (a, b):
            why = await asyncio.to_thread(bet.problem, u.id)
            if why:
                return why.replace("{who}", u.mention)
        for u in (a, b):                                # plain memory checks last: nothing can change after them
            if u.id in _active:
                return f"{u.mention} already has an open bet."
            if _in_match(self.bot, u.id):
                return f"{u.mention} is in a match."
            if economy_cog.has_pending(u.id):
                return f"{u.mention} has a sale or trade waiting for an answer."
        return None

    async def mine(self, ctx: commands.Context) -> Bet | None:
        g = _active.get(ctx.author.id)
        if g is None:
            await ctx.send("You have no open bet. Start one with `rcbet @user`.")
        return g

    @commands.group(name="rcbet", invoke_without_command=True)
    @commands.guild_only()
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def rcbet(self, ctx: commands.Context, member: Optional[discord.Member] = None):
        """`rcbet @user`: invite a player to a card bet. `rcbet` alone shows how it works / the open bet."""
        a = ctx.author
        if member is None:
            g = _active.get(a.id)
            if g is not None and g.message is not None:
                await ctx.send(f"Your open bet: {g.message.jump_url}")
                return
            await ctx.send(embed=discord.Embed(title="Card Bet", color=GOLD, description=HELP))
            return
        if member.bot or member.id == a.id:
            await ctx.send("Pick another real player.")
            return
        if security.is_banned(member.id):
            await ctx.send("That player can't use bets.")
            return
        if time.monotonic() - self.invites.get(a.id, -1e9) < INVITE_SECONDS:
            await ctx.send("Your last invite is still open.")
            return
        bad = await self.why_not(a, member)
        if not bad and not await asyncio.to_thread(bet.available, a.id):
            bad = NONE_LEFT
        if bad:
            await ctx.send(embed=discord.Embed(description=bad, color=RED))
            return
        self.invites[a.id] = time.monotonic()
        e = discord.Embed(title="Card Bet", color=GOLD, description=(
            f"{a.mention} challenges {member.mention}.\n\n"
            f"**1.** Both add 1 to {bet.MAX_CARDS} cards, then lock and confirm\n"
            "**2.** A fair 50-50 draw picks one player\n"
            "**3.** The winner takes **every card** of both sides\n\n"
            f"**You can lose your cards for good.** {WHICH} "
            "Other economy commands are paused for both players while the bet is open."))
        e.set_footer(text=f"{member.display_name}: answer within {INVITE_SECONDS} seconds")
        v = InviteView(self, a, member)
        v.message = await ctx.send(content=member.mention, embed=e, view=v,
                                   allowed_mentions=discord.AllowedMentions(users=[member]))

    async def _change(self, ctx: commands.Context, text: str, take: bool):
        """Add / take out one or many cards: names separated by commas. All of them or none."""
        g = await self.mine(ctx)
        if g is None:
            return
        uid = ctx.author.id
        names = [n for n in (security.clean_input(x, 80).lower() for x in text.split(",")) if n]
        if not names or len(names) > 25:
            await ctx.send("Write the card name, or many with commas: `rcbet add Virat Kohli, Joe Root`", delete_after=15)
            return
        async with g.lock:
            s = g.sides[uid]
            pool = list(s.cards) if take else list(await asyncio.to_thread(bet.available, uid))
            left, bad = dict(s.cards), None
            for n in names:
                hit = [n] if n in pool else [k for k in pool if n in k]
                if len(hit) != 1:
                    bad = (f"**{esc(n)}** matches several cards: " + ", ".join(esc(k.title()) for k in hit[:5]) + ". Write the full name."
                           if hit else f"**{esc(n)}** is not in your bet." if take else f"**{esc(n)}**: {NOT_ALLOWED}")
                    break
                left[hit[0]] = left.get(hit[0], 0) + (-1 if take else 1)
            if not bad:
                bad = await g.put(uid, {k: n for k, n in left.items() if n > 0}, replace=True)
            if not bad:
                await g.show()
        if bad:
            await ctx.send(bad, delete_after=20)
            return
        try:
            await ctx.message.add_reaction(emojis.TICK)
        except discord.HTTPException:
            await ctx.send("Done.", delete_after=8)

    @rcbet.command(name="add")
    async def add(self, ctx: commands.Context, *, cards: str = ""):
        """`rcbet add Virat Kohli` or many: `rcbet add Virat Kohli, Joe Root`"""
        await self._change(ctx, cards, False)

    @rcbet.command(name="remove")
    async def remove(self, ctx: commands.Context, *, cards: str = ""):
        await self._change(ctx, cards, True)

    @rcbet.command(name="cancel")
    async def cancel(self, ctx: commands.Context):
        """Stop the open bet. Nobody loses a card."""
        g = await self.mine(ctx)
        if g is None:
            return
        async with g.lock:
            was_over = g.over
            await g.cancel(f"{ctx.author.mention} left the bet.")
        await ctx.send("The bet was already finished." if was_over else "Bet cancelled. Nobody lost a card.")

    @rcbet.command(name="history")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def history(self, ctx: commands.Context):
        uid = ctx.author.id
        h = await asyncio.to_thread(bet.history, uid)
        if not h["rows"]:
            await ctx.send("You haven't played a bet yet.")
            return
        lines = []
        for r in h["rows"]:
            am_a = r["a_id"] == uid
            mine, theirs = (r["a_cards"], r["b_cards"]) if am_a else (r["b_cards"], r["a_cards"])
            won = r["winner_id"] == uid
            n = sum((theirs if won else mine).values())
            lines.append(f"{'**Won**' if won else 'Lost'} {n} card{'s' if n != 1 else ''} against "
                         f"<@{r['b_id'] if am_a else r['a_id']}>  <t:{int(r['ts'])}:R>")
        e = discord.Embed(title="Your bets", description="\n".join(lines), color=GOLD)
        e.set_footer(text=f"Won {h['won']} of {h['played']} ({round(100 * h['won'] / h['played'])}%)")
        await ctx.send(embed=e)


async def setup(bot: commands.Bot):
    await bot.add_cog(BetCog(bot))
