"""Squad Building Challenges.

Admin (slash commands, main server only, hidden from normal members)
    /sbc create   name, cards, reward, amount, [item], [repeat], [total_limit], [days], [description]
    /sbc require  sbc, type, value, [ovr], [text]       add one requirement (run it again for more)
    /sbc unrequire sbc, number                          remove a requirement
    /sbc info | list | toggle | delete

Players
    rcsbc        the open SBCs; pick one, press "Hand in cards", type the card names (one per line),
                 check the tick list and press Confirm. The cards are taken, the reward is paid.

The rules and the database are in sbc.py.
"""
from __future__ import annotations

import asyncio
import re
import time

import discord
from discord import app_commands, ui
from discord.ext import commands

import card_db
import economy
import emojis
import sbc
import squad_logic as sl
from bot_guard import ADMIN_GUILD_ID, is_staff
from security import OwnedView, esc
from squad_cog import _need_debut

COLOR = discord.Color.from_rgb(66, 135, 245)

TYPE_CHOICES = [
    app_commands.Choice(name="Team average OVR (value = minimum average)", value="avg_ovr"),
    app_commands.Choice(name="Every card at least OVR (value)", value="min_ovr_each"),
    app_commands.Choice(name="Every card at most OVR (value)", value="max_ovr_each"),
    app_commands.Choice(name="Count of cards with OVR >= `ovr` (value = how many)", value="count_ovr"),
    app_commands.Choice(name="Count of cards from an event / theme (text)", value="event"),
    app_commands.Choice(name="Count of cards with a role (text: BAT, AR, WK, BOWL)", value="role"),
    app_commands.Choice(name="Count of cards from a country (text)", value="country"),
    app_commands.Choice(name="A specific card, e.g. base Virat Kohli (text = player, value = copies)", value="player"),
    app_commands.Choice(name="Any event card with OVR = `ovr` (text min = OVR or higher)", value="any_event"),
]
REWARD_CHOICES = [
    app_commands.Choice(name="Coins (amount = coins)", value="coins"),
    app_commands.Choice(name="RCP (amount = RCP)", value="rcp"),
    app_commands.Choice(name="Draft vouchers (amount = vouchers)", value="vouchers"),
    app_commands.Choice(name="Pack (item = pack, amount = how many)", value="pack"),
    app_commands.Choice(name="A player card (item = player)", value="card"),
]


# ── helpers ──────────────────────────────────────────────────────────────────

def _sbc_embed(s: dict, my_times: int | None = None) -> discord.Embed:
    e = discord.Embed(title=f"SBC #{s['id']}  {s['name']}", color=COLOR)
    lines = []
    if s["description"]:
        lines.append(s["description"])
        lines.append("")
    lines.append(f"**Hand in:** {s['slots']} card(s)")
    lines.append("**Requirements**")
    if s["reqs"]:
        lines += [f"`{i}.` {sbc.req_text(r)}" for i, r in enumerate(s["reqs"], 1)]
    else:
        lines.append("None yet.")
    lines.append("")
    if int(s.get("cost_coins") or 0):
        lines.append(f"{emojis.COIN} **Cost:** {economy.fmt_coins(int(s['cost_coins']))}")
    lines.append(f"{emojis.GIFT} **Reward:** {sbc.reward_text(s)}")
    bits = []
    bits.append("one time only" if int(s["repeat_limit"]) == 1
                else f"up to {s['repeat_limit']} times each" if int(s["repeat_limit"]) else "repeatable")
    if float(s["ends_at"]):
        bits.append(f"ends <t:{int(s['ends_at'])}:R>")
    if int(s["total_limit"]):
        bits.append(f"{s.get('completed', 0)}/{s['total_limit']} claimed")
    if my_times:
        bits.append(f"you did it {my_times}x")
    e.description = "\n".join(lines)
    e.set_footer(text="  ·  ".join(bits))
    return e


def _parse_names(raw: str) -> list[str]:
    out = []
    for line in re.split(r"[\n;]+", raw or ""):
        line = re.sub(r"^\s*(?:[-*•]|\d+\s*[.)\-:])\s*", "", line).strip()
        if line:
            out.append(line)
    return out


def _resolve(names: list[str], owned: dict[str, int], cards: dict) -> tuple[list[str], list[str]]:
    """Typed names -> owned player keys. Returns (keys, problems). An exact name wins, otherwise a name
    that fits ONE owned card; a card typed twice needs 2 copies."""
    keys: list[str] = []
    problems: list[str] = []
    used: dict[str, int] = {}
    for raw in names:
        q = raw.strip().lower()
        exact = [k for k, c in cards.items() if k in owned and (k == q or str(c["playername"]).lower() == q)]
        hits = exact or [k for k, c in cards.items() if k in owned and q in str(c["playername"]).lower()]
        hits = [k for k in hits if used.get(k, 0) < owned[k]] or hits
        if not hits:
            problems.append(f"**{esc(raw)}**: not in your squad")
            continue
        if len(hits) > 1:
            shown = ", ".join(esc(cards[k]["playername"]) for k in hits[:4])
            problems.append(f"**{esc(raw)}**: which one? ({shown}{'…' if len(hits) > 4 else ''})")
            continue
        k = hits[0]
        if used.get(k, 0) >= owned[k]:
            problems.append(f"**{esc(cards[k]['playername'])}**: you only own {owned[k]} copy/copies")
            continue
        used[k] = used.get(k, 0) + 1
        keys.append(k)
    return keys, problems


async def _sbc_autocomplete(interaction: discord.Interaction, current: str):
    rows = await asyncio.to_thread(sbc.list_all)
    cur = (current or "").lower()
    out = []
    for r in rows:
        label = f"#{r['id']} {r['name']}"
        if cur in label.lower():
            out.append(app_commands.Choice(name=label[:100], value=str(r["id"])))
    return out[:25]


async def _item_autocomplete(interaction: discord.Interaction, current: str):
    cur = (current or "").lower()
    out = [app_commands.Choice(name=f"Pack: {v['label']}"[:100], value=k)
           for k, v in sl.PACKS.items() if cur in k or cur in v["label"].lower()]
    if len(out) < 25 and len(cur) >= 2:
        try:
            cards = await asyncio.to_thread(card_db.list_all_cards)
        except Exception:
            cards = []
        for c in cards:
            if cur in str(c["playername"]).lower():
                out.append(app_commands.Choice(name=f"{c['playername']} ({c['ovr']})"[:100], value=c["playername_key"]))
                if len(out) >= 25:
                    break
    return out[:25]


async def _text_autocomplete(interaction: discord.Interaction, current: str):
    """For /sbc require text: card names (for the 'specific card' type) and the role names."""
    cur = (current or "").lower()
    out = [app_commands.Choice(name=r, value=r) for r in sbc.ROLES if cur in r.lower()] if cur else []
    if len(cur) >= 2:
        try:
            cards = await asyncio.to_thread(card_db.list_all_cards)
        except Exception:
            cards = []
        for c in cards:
            if cur in str(c["playername"]).lower():
                out.append(app_commands.Choice(name=f"{c['playername']} ({c['ovr']})"[:100], value=c["playername_key"]))
                if len(out) >= 25:
                    break
    return out[:25]


async def _staff(interaction: discord.Interaction) -> bool:
    if is_staff(interaction.user):
        return True
    await interaction.response.send_message("🔒 Only the bot owner or an admin can use this.", ephemeral=True)
    return False


def _id(value: str) -> int | None:
    try:
        return int(str(value).strip().lstrip("#"))
    except ValueError:
        return None


# ── player side ──────────────────────────────────────────────────────────────

class _HandInModal(ui.Modal):
    def __init__(self, s: dict, user_id: int):
        super().__init__(title=f"SBC #{s['id']}: hand in {s['slots']} card(s)"[:45])
        self.s, self.user_id = s, user_id
        self.names = ui.TextInput(label=f"Player names, one per line ({s['slots']})",
                                  style=discord.TextStyle.paragraph, required=True, max_length=1500,
                                  placeholder="Virat Kohli\nJasprit Bumrah\n...")
        self.add_item(self.names)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(thinking=True)
        s = await asyncio.to_thread(sbc.get, self.s["id"])
        if s is None:
            await interaction.followup.send("❌ This SBC no longer exists.")
            return
        err = await asyncio.to_thread(sbc.open_error, s, self.user_id)
        if err:
            await interaction.followup.send(f"❌ {err}")
            return
        names = _parse_names(str(self.names.value))
        if not names:
            await interaction.followup.send("❌ Type at least one player name.")
            return
        owned = await asyncio.to_thread(economy.owned_counts, self.user_id)
        cards = await asyncio.to_thread(card_db.get_cards, list(owned))
        keys, problems = _resolve(names, owned, cards)
        if problems:
            await interaction.followup.send("❌ Fix these and try again:\n" + "\n".join(problems[:12]))
            return
        rows = [cards[k] for k in keys]
        result = sbc.check(rows, s)
        cost = int(s.get("cost_coins") or 0)
        if cost:
            bal = await asyncio.to_thread(economy.get_balance, self.user_id)
            result.append((bal >= cost, f"Pay {economy.fmt_coins(cost)}  (you have {economy.fmt_coins(bal)})"))
        ok = all(p for p, _ in result)
        e = discord.Embed(title=f"SBC #{s['id']}  {s['name']}", color=discord.Color.green() if ok else discord.Color.red())
        e.description = ("**Your cards**\n" + "\n".join(f"{c['playername']} · {c['ovr']}" for c in rows)[:1200]
                         + "\n\n**Requirements**\n"
                         + "\n".join(f"{emojis.TICK if p else '❌'} {t}" for p, t in result))
        if not ok:
            e.set_footer(text="Not all requirements are met. Nothing was taken.")
            await interaction.followup.send(embed=e)
            return
        e.add_field(name="Reward", value=sbc.reward_text(s), inline=False)
        e.set_footer(text="Confirm to hand these cards in. They will be taken from your squad.")
        view = _ConfirmView(self.user_id, s["id"], keys)
        view.message = await interaction.followup.send(embed=e, view=view, wait=True)


class _ConfirmView(OwnedView):
    def __init__(self, user_id: int, sbc_id: int, keys: list[str]):
        super().__init__(user_id, timeout=90)
        self.user_id, self.sbc_id, self.keys, self.used = user_id, sbc_id, keys, False

    @ui.button(label="Confirm", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: ui.Button):
        if self.used:
            await interaction.response.defer()
            return
        self.used = True
        self.stop()
        await interaction.response.defer()
        s = await asyncio.to_thread(sbc.get, self.sbc_id)
        if s is None:
            await interaction.edit_original_response(content="❌ This SBC no longer exists.", embed=None, view=None)
            return
        # checked again with fresh data right before the cards are taken
        owned = await asyncio.to_thread(economy.owned_counts, self.user_id)
        cards = await asyncio.to_thread(card_db.get_cards, list(owned))
        if any(k not in cards for k in self.keys):
            await interaction.edit_original_response(content="❌ Your squad changed. Start again.", embed=None, view=None)
            return
        if not all(p for p, _ in sbc.check([cards[k] for k in self.keys], s)):
            await interaction.edit_original_response(content="❌ The SBC rules changed. Start again.", embed=None, view=None)
            return
        left = {k: n for k, n in owned.items()}
        for k in self.keys:
            left[k] = left.get(k, 0) - 1
        bench = sorted((k for k, n in left.items() if n > 0 and k in cards),
                       key=lambda k: (-int(cards[k]["ovr"]), k))
        try:
            from squad_cog import _in_match
            if _in_match(interaction.client, self.user_id):
                await interaction.edit_original_response(content="❌ You can't hand in cards during a match.", embed=None, view=None)
                return
        except ImportError:
            pass
        res = await asyncio.to_thread(sbc.complete, self.user_id, self.sbc_id, self.keys, bench)
        if not res["ok"]:
            await interaction.edit_original_response(content=f"❌ {res['error']}", embed=None, view=None)
            return
        print(f"[sbc] {self.user_id} completed SBC #{self.sbc_id}")
        await interaction.edit_original_response(
            content=(f"✅ **SBC #{s['id']} {esc(s['name'])}** completed!\n"
                     f"{emojis.GIFT} Reward: {res['reward']}"
                     + ("\nOpen your pack with `rcopen`." if s["reward_type"] == "pack" else "")),
            embed=None, view=None)

    @ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: ui.Button):
        self.used = True
        self.stop()
        await interaction.response.edit_message(content="Cancelled. Nothing was taken.", embed=None, view=None)


class _DetailView(OwnedView):
    def __init__(self, s: dict, user_id: int):
        super().__init__(user_id, timeout=180)
        self.s, self.user_id = s, user_id

    @ui.button(label="Hand in cards", style=discord.ButtonStyle.primary)
    async def hand_in(self, interaction: discord.Interaction, button: ui.Button):
        err = await asyncio.to_thread(sbc.open_error, self.s, self.user_id)
        if err:
            await interaction.response.send_message(f"❌ {err}", ephemeral=True)
            return
        await interaction.response.send_modal(_HandInModal(self.s, self.user_id))


class _ListView(OwnedView):
    def __init__(self, rows: list[dict], user_id: int):
        super().__init__(user_id, timeout=180)
        self.user_id = user_id
        sel = ui.Select(placeholder="Pick an SBC", min_values=1, max_values=1, options=[
            discord.SelectOption(label=f"#{r['id']} {r['name']}"[:100], value=str(r["id"]),
                                 description=f"{r['slots']} cards · {sbc.reward_text(r)}"[:100])
            for r in rows[:25]])
        sel.callback = self._picked
        self.add_item(sel)

    async def _picked(self, interaction: discord.Interaction):
        sid = int(interaction.data["values"][0])
        s = await asyncio.to_thread(sbc.get, sid)
        if s is None or not sbc.is_open(s):
            await interaction.response.send_message("❌ That SBC isn't open any more.", ephemeral=True)
            return
        row = [r for r in await asyncio.to_thread(sbc.list_all, False, self.user_id) if r["id"] == sid]
        mine = row[0]["my_times"] if row else 0
        view = _DetailView(s, self.user_id)
        await interaction.response.edit_message(embed=_sbc_embed(s, mine), view=view)
        view.message = interaction.message


# ── cog ──────────────────────────────────────────────────────────────────────

class SBCCog(commands.Cog, name="SBC"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        try:
            await asyncio.to_thread(sbc.ensure_tables)
        except Exception as e:
            print(f"[sbc] could not create the SBC tables: {e}")

    @commands.command(name="rcsbc", aliases=["sbc", "sbcs"])
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def rcsbc(self, ctx: commands.Context):
        """Squad Building Challenges: hand in cards, get a reward."""
        if not await _need_debut(ctx):
            return
        rows = await asyncio.to_thread(sbc.list_all, True, ctx.author.id)
        if not rows:
            await ctx.send("No SBC is running right now.")
            return
        lines = []
        for r in rows[:25]:
            done = " ✅ done" if int(r["repeat_limit"]) and r["my_times"] >= int(r["repeat_limit"]) else ""
            lines.append(f"**#{r['id']} {esc(r['name'])}**{done}\n{r['slots']} card(s) · Reward: {sbc.reward_text(r)}")
        e = discord.Embed(title="Squad Building Challenges", description="\n\n".join(lines), color=COLOR)
        e.set_footer(text="Pick one below to see the requirements and hand in your cards.")
        view = _ListView(rows, ctx.author.id)
        view.message = await ctx.send(embed=e, view=view)

    # ── /sbc (admin) ─────────────────────────────────────────────────────────
    group = app_commands.Group(name="sbc", description="Squad Building Challenges (admin)",
                               guild_only=True, default_permissions=discord.Permissions())
    app_commands.guilds(ADMIN_GUILD_ID)(group)

    @group.command(name="create", description="Make a new SBC (then add requirements with /sbc require)")
    @app_commands.describe(
        name="Name of the SBC",
        cards="How many cards the player must hand in (1-25)",
        reward="What the player gets",
        amount="Coins / RCP / vouchers, or how many packs (ignored for a card reward)",
        item="Pack or player for a pack / card reward",
        repeat="How often one player can do it (1 = once, 0 = unlimited)",
        total_limit="Total completions allowed for everybody (0 = unlimited)",
        days="Ends after this many days (0 = no end)",
        description="Short text shown on top",
        coin_cost="Coins the player must pay on top of the cards (0 = free)")
    @app_commands.choices(reward=REWARD_CHOICES)
    @app_commands.autocomplete(item=_item_autocomplete)
    @app_commands.check(lambda i: is_staff(i.user))
    async def s_create(self, interaction: discord.Interaction, name: str, cards: app_commands.Range[int, 1, 25],
                       reward: app_commands.Choice[str], amount: app_commands.Range[int, 1, 10_000_000_000] = 1,
                       item: str | None = None, repeat: app_commands.Range[int, 0, 1000] = 1,
                       total_limit: app_commands.Range[int, 0, 1_000_000] = 0,
                       days: app_commands.Range[float, 0, 3650] = 0, description: str = "",
                       coin_cost: app_commands.Range[int, 0, 10_000_000_000] = 0):
        rt, value, qty = reward.value, "", int(amount)
        if rt == "pack":
            key = (item or "").strip().lower()
            if key not in sl.PACKS:
                await interaction.response.send_message(
                    "❌ Pick a pack in `item`: " + ", ".join(f"`{k}`" for k in sl.PACKS), ephemeral=True)
                return
            value = key
        elif rt == "card":
            card = await asyncio.to_thread(card_db.get_card, item or "")
            if card is None:
                await interaction.response.send_message("❌ Pick a player in `item` (use the list).", ephemeral=True)
                return
            value, qty = card["playername_key"], 1
        ends = time.time() + float(days) * 86400 if days else 0.0
        sid = await asyncio.to_thread(sbc.create, name.strip()[:80], description.strip()[:400], int(cards), rt,
                                      value, qty, int(repeat), int(total_limit), ends, int(coin_cost))
        s = await asyncio.to_thread(sbc.get, sid)
        await interaction.response.send_message(
            f"✅ SBC **#{sid}** created. Now add its requirements with `/sbc require sbc:{sid}` "
            f"(run it once per requirement). Players see it with `rcsbc`.", embed=_sbc_embed(s), ephemeral=True)

    @group.command(name="require", description="Add one requirement to an SBC")
    @app_commands.describe(
        sbc="The SBC", type="What to check",
        value="The number (min average, min OVR, how many cards ...)",
        ovr="Only for 'count of cards with OVR >= ovr'",
        text="Event / theme (toty), role (BAT, AR, WK, BOWL), country, or a player (for the 'specific card' type)")
    @app_commands.choices(type=TYPE_CHOICES)
    @app_commands.autocomplete(sbc=_sbc_autocomplete, text=_text_autocomplete)
    @app_commands.check(lambda i: is_staff(i.user))
    async def s_require(self, interaction: discord.Interaction, sbc: str, type: app_commands.Choice[str],
                        value: app_commands.Range[int, 1, 1000], ovr: app_commands.Range[int, 0, 200] = 0,
                        text: str = ""):
        import sbc as sbcdb          # the parameter above is called `sbc`
        sid, t, text = _id(sbc), type.value, text.strip()
        if sid is None:
            await interaction.response.send_message("❌ Pick the SBC from the list.", ephemeral=True)
            return
        if t == "count_ovr" and not ovr:
            await interaction.response.send_message("❌ This type needs `ovr` (e.g. value 3, ovr 95 = 3 cards of 95+).", ephemeral=True)
            return
        if t == "any_event":
            text = "min" if text.lower() == "min" else ""
            if not ovr:
                await interaction.response.send_message("❌ This type needs `ovr` (e.g. value 1, ovr 97 = one event card of 97 OVR).", ephemeral=True)
                return
        if t == "player":
            card = await asyncio.to_thread(card_db.get_card, text)
            if card is None:
                await interaction.response.send_message("❌ Pick the player in `text` from the list (the exact card).", ephemeral=True)
                return
            text = card["playername_key"]
        if t in ("event", "role", "country") and not text:
            await interaction.response.send_message("❌ This type needs `text`.", ephemeral=True)
            return
        if t == "role":
            text = text.upper()
            if text not in sbcdb.ROLES:
                await interaction.response.send_message("❌ Role must be BAT, AR, WK or BOWL.", ephemeral=True)
                return
        rid, err = await asyncio.to_thread(sbcdb.add_req, sid, t, int(value), int(ovr), text)
        if err:
            await interaction.response.send_message(f"❌ {err}", ephemeral=True)
            return
        s = await asyncio.to_thread(sbcdb.get, sid)
        extra = ""
        if t == "event":
            n = await asyncio.to_thread(self._count_group, text)
            if n < int(value):
                extra = f"\n⚠️ Only {n} card(s) belong to `{esc(text)}` right now, so nobody can finish this yet."
        await interaction.response.send_message(f"✅ Requirement added.{extra}", embed=_sbc_embed(s), ephemeral=True)

    @staticmethod
    def _count_group(text: str) -> int:
        t = text.strip().lower()
        return sum(1 for c in card_db.list_all_cards()
                   if t in (str(card_db._rget(c, "event_key") or "").lower(), str(card_db._rget(c, "s2_theme") or "").lower()))

    @group.command(name="unrequire", description="Remove a requirement (number as shown in /sbc info)")
    @app_commands.describe(sbc="The SBC", number="Requirement number (1 = the first one in the list)")
    @app_commands.autocomplete(sbc=_sbc_autocomplete)
    @app_commands.check(lambda i: is_staff(i.user))
    async def s_unrequire(self, interaction: discord.Interaction, sbc: str, number: app_commands.Range[int, 1, 50]):
        import sbc as sbcdb
        sid = _id(sbc)
        s = await asyncio.to_thread(sbcdb.get, sid) if sid else None
        if s is None or number > len(s["reqs"]):
            await interaction.response.send_message("❌ No such SBC / requirement number.", ephemeral=True)
            return
        await asyncio.to_thread(sbcdb.remove_req, sid, s["reqs"][number - 1]["id"])
        s = await asyncio.to_thread(sbcdb.get, sid)
        await interaction.response.send_message("🗑️ Requirement removed.", embed=_sbc_embed(s), ephemeral=True)

    @group.command(name="info", description="Show one SBC")
    @app_commands.describe(sbc="The SBC")
    @app_commands.autocomplete(sbc=_sbc_autocomplete)
    @app_commands.check(lambda i: is_staff(i.user))
    async def s_info(self, interaction: discord.Interaction, sbc: str):
        import sbc as sbcdb
        sid = _id(sbc)
        s = await asyncio.to_thread(sbcdb.get, sid) if sid else None
        if s is None:
            await interaction.response.send_message("❌ No such SBC.", ephemeral=True)
            return
        state = "open" if sbcdb.is_open(s) else "closed (off, ended or fully claimed)"
        await interaction.response.send_message(
            f"Status: **{state}**  ·  completed {s['completed']}x", embed=_sbc_embed(s), ephemeral=True)

    @group.command(name="list", description="List every SBC")
    @app_commands.check(lambda i: is_staff(i.user))
    async def s_list(self, interaction: discord.Interaction):
        rows = await asyncio.to_thread(sbc.list_all)
        if not rows:
            await interaction.response.send_message("No SBC yet. Make one with `/sbc create`.", ephemeral=True)
            return
        lines = [f"`#{r['id']}` **{esc(r['name'])}** · {r['slots']} cards · {sbc.reward_text(r)} · "
                 f"{'🟢 open' if sbc.is_open(r) else '🔴 closed'} · done {r['completed']}x" for r in rows[:30]]
        await interaction.response.send_message("\n".join(lines), ephemeral=True)

    @group.command(name="toggle", description="Switch an SBC on or off")
    @app_commands.describe(sbc="The SBC", on="True = open, False = closed")
    @app_commands.autocomplete(sbc=_sbc_autocomplete)
    @app_commands.check(lambda i: is_staff(i.user))
    async def s_toggle(self, interaction: discord.Interaction, sbc: str, on: bool):
        import sbc as sbcdb
        sid = _id(sbc)
        ok = await asyncio.to_thread(sbcdb.set_enabled, sid, on) if sid else False
        await interaction.response.send_message(
            (f"SBC #{sid} is now {'🟢 on' if on else '🔴 off'}." if ok else "❌ No such SBC."), ephemeral=True)

    @group.command(name="delete", description="Delete an SBC for good (also its history)")
    @app_commands.describe(sbc="The SBC")
    @app_commands.autocomplete(sbc=_sbc_autocomplete)
    @app_commands.check(lambda i: is_staff(i.user))
    async def s_delete(self, interaction: discord.Interaction, sbc: str):
        import sbc as sbcdb
        sid = _id(sbc)
        ok = await asyncio.to_thread(sbcdb.delete, sid) if sid else False
        await interaction.response.send_message(
            (f"🗑️ SBC #{sid} deleted." if ok else "❌ No such SBC."), ephemeral=True)

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.CheckFailure):
            msg = "🔒 Only the bot owner or an admin can use this."
        else:
            print(f"[sbc] command error: {type(error).__name__}: {error}")
            msg = "❌ Something went wrong. Try again."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass


async def setup(bot: commands.Bot):
    await bot.add_cog(SBCCog(bot))
