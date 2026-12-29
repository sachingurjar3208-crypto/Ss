"""Owner-only card-creation slash commands.

    /cardmaker      create a new player card
    /editcard       edit an existing player card (only pass fields you want to change)
    /eventplayermaker  make an event card from an existing card (reuses its foreground; new stats / background / design / event)
    /bgadder        add a new background template
    /foregroundfix  nudge position and/or resize a card's foreground cutout
    /removecard     delete a player card
    /refreshcards   redraw EVERY card image with the latest code/data (optionally put one panel on all cards)
    /logoadderofplaystyle  add a playstyle logo to the logo list
    /playstylelogoremover  remove a playstyle logo from the logo list (then re-add with /logoadderofplaystyle)
    /setplaystylelogo      put up to 2 playstyle logos on a card
    /logofixer             move / resize a card's playstyle logos
    /countrylogoadder      add (or replace) a country's logo - shown just above the country name
    /countrylogofixer      move / resize a card's country logo
    /playtypefixer         move / resize a card's batting-hand text (RIGHT / LEFT HAND BAT)
    /paneladder     add a new stats-panel overlay image (sits IN FRONT of the foreground)
    /panelremover   remove a stats-panel overlay from the panel list
    /panelfixer     move / resize a card's stats-panel overlay
    /panelmerge     move a panel's artwork onto another pathname, then retire the first one (same as /bgmerge)
    /eventmaker     make an event (name + emoji id). Cards of an event show its emoji first in every XI
    /eventdisable   switch an event off: nobody can get any card of it any more (/eventenable switches it on)
    /eventlist      list all events
    /rcrarity       (everyone) paged list of all cards: name, OVR, BAT, BOWL, price
    /rename card    rename a card's player name (frees the old name for a new card)
    /rename event   rename an event (cards of that event move to the new name automatically)

Only OWNER_ID may run any of these — everyone else gets a plain refusal.
"""

from __future__ import annotations

from coinfmt import short_coins as _sc
import asyncio
import io
import os
import shutil

import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image

from card_countries import CRICKET_COUNTRIES, resolve_country
from card_db import (
    is_obtainable,
    init_card_db,
    card_exists, get_card, create_card, clone_card, update_card, update_card_offset,
    set_card_image_path, list_playernames, list_all_cards, delete_card,
    cards_using_background, cards_on_background_any, reassign_cards_background, delete_background,
    set_card_style,
    background_exists, get_background, add_background, list_backgrounds,
    set_playstyles, update_logo_layout, update_card_layout,
    playstyle_logo_exists, get_playstyle_logo, add_playstyle_logo, list_playstyle_logos,
    remove_playstyle_logo, cards_using_playstyle_logo,
    panel_exists, get_panel, add_panel, list_panels, remove_panel,
    update_panel_layout, set_card_panel, set_style2_options, set_card_tag,
    cards_using_panel, reassign_cards_panel,
    get_country_logo, add_country_logo, list_country_logos, update_country_logo_layout,
    set_card_event, set_card_obtainable, set_card_buy_price, set_card_sellable, is_sellable,
    get_event, list_events, create_event, rename_event,
    set_event_disabled, parse_emoji_input, count_event_cards, event_emoji_str,
    set_event_bg, set_card_own_bg, set_card_panel_mode, set_card_border, cards_in_event, set_event_for_background, update_card_full_offset,
    GENERATED_DIR, BACKGROUNDS_DIR, LOGOS_DIR, PANELS_DIR, COUNTRY_LOGOS_DIR,
)
from card_image import generate_card_image, cache_all_foregrounds
import card_cache
from card_narratives import NARRATIVES, NARRATIVE_NAMES, ROLES, HANDS, BOWLING_TYPES

import aiohttp

# Owner / admin role / server id now live in bot_guard.py (one place for the whole bot).
# Members with the admin role can use every command in this file
# (/cardmaker, /editcard, /bgadder, /foregroundfix ...), same as the owner.
from bot_guard import ADMIN_ROLE_IDS as ALLOWED_ROLE_IDS, MaintenanceActive, OWNER_ID, admin_only, is_staff, ADMIN_GUILD_ID, card_maker_or_staff, is_card_maker
MAX_STAT = 150
MIN_SCALE_PCT = 10
MAX_SCALE_PCT = 400


def is_owner():
    """Card command: hidden from normal members, exists only in the main server; the owner, the
    admin role and the card-maker role can run it (see bot_guard.card_maker_or_staff)."""
    return card_maker_or_staff()


def _can_make_cards(user) -> bool:
    return is_staff(user) or is_card_maker(user)


ROLE_CHOICES = [app_commands.Choice(name=label, value=code) for code, label in ROLES.items()]
HAND_CHOICES = [app_commands.Choice(name=label, value=code) for code, label in HANDS.items()]
BOWLTYPE_CHOICES = [app_commands.Choice(name=label, value=code) for code, label in BOWLING_TYPES.items()]
NARRATIVE_CHOICES = [app_commands.Choice(name=n, value=n) for n in NARRATIVE_NAMES]
# /editcard only: lets you clear a narrative slot.
NARRATIVE_CHOICES_EDIT = NARRATIVE_CHOICES + [app_commands.Choice(name="None (remove)", value="NONE")]

# Playstyle levels: 1 Silver (half power), 2 Gold (normal power), 3 Golden Pink (1.5x power)
LEVEL_CHOICES = [
    app_commands.Choice(name="L1 Silver", value=1),
    app_commands.Choice(name="L2 Gold", value=2),
    app_commands.Choice(name="L3 Golden Pink", value=3),
]
LEVEL_LABELS = {1: "L1 Silver", 2: "L2 Gold", 3: "L3 Golden Pink"}

# Card theme (Style 2). Halloween = Halloween frame + orange / bone-white text. It always uses the
# Style 2 design. The `background` you pick (add the Halloween frame image with /bgadder) is used as its frame.
THEME_CHOICES = [
    app_commands.Choice(name="Normal", value="default"),
    app_commands.Choice(name="Halloween 🎃", value="halloween"),
    app_commands.Choice(name="Signature Edition", value="signature"),
    app_commands.Choice(name="Signature Gold (your own background)", value="sig_gold"),
    app_commands.Choice(name="Diwali", value="diwali"),
    app_commands.Choice(name="End of an Era", value="eoae"),
    app_commands.Choice(name="Arena (rectangle)", value="arena"),
    app_commands.Choice(name="Crest (gold shield)", value="crest"),
    app_commands.Choice(name="Rangoli (Diwali arch)", value="rangoli"),
    app_commands.Choice(name="Prestige (black marble, ribbons)", value="prestige"),
    app_commands.Choice(name="Prestige Diwali", value="prestige_diwali"),
    app_commands.Choice(name="Black & Gold (premium)", value="gold"),
    app_commands.Choice(name="Winter Wonder (snow, ice panel)", value="winter"),
    app_commands.Choice(name="TOTY (blue & gold)", value="toty"),
    app_commands.Choice(name="UTOTY (black, gold & platinum)", value="utoty"),
    app_commands.Choice(name="TOTY 2 (swirl, blue & gold)", value="toty2"),
    app_commands.Choice(name="Artwork (your own full design)", value="art"),
    app_commands.Choice(name="Picture 750x996 (finished card, as it is)", value="picture"),
]
THEME_HELP = ("Card theme. Halloween = background used as frame + orange text. "
              "Signature Edition = autograph card (add the PNG with /signatureadd). "
              "Diwali = gold Diwali frame with diyas + gold text")


def _apply_theme(playername: str, theme, frame_bg: str | None = None) -> None:
    """Switch a card to a theme. Halloween forces Style 2 and uses `frame_bg` (a /bgadder name) as its
    frame; Normal only clears the theme."""
    if theme is None:
        return
    if theme.value == "halloween":
        set_card_style(playername, "style2")
        if frame_bg:
            set_style2_options(playername, theme="halloween", bg=frame_bg)
        else:
            set_style2_options(playername, theme="halloween")
    elif theme.value in ("eoae", "arena", "art", "picture", "crest", "rangoli", "prestige", "prestige_diwali", "gold", "winter",
                         "sig_gold", "toty", "utoty", "toty2"):
        # END OF AN ERA (years / jersey / ribbon via /eoae) or ARENA (rectangle design)
        set_card_style(playername, "style2")
        set_style2_options(playername, theme=theme.value)
    elif theme.value == "diwali":
        # Diwali uses its built-in frame (diwali_frame.png); the background option is not needed
        set_card_style(playername, "style2")
        set_style2_options(playername, theme="diwali")
    elif theme.value == "signature":
        # Signature Edition always uses the Style 2 design; the signature PNG comes from /signatureadd
        set_card_style(playername, "style2")
        set_style2_options(playername, theme="signature")
    else:
        set_style2_options(playername, theme=None)


TARGET_CHOICES = [
    app_commands.Choice(name="Both logos", value="both"),
    app_commands.Choice(name="Logo 1 only", value="1"),
    app_commands.Choice(name="Logo 2 only", value="2"),
]


# ── Autocomplete providers ──────────────────────────────────────────────

async def logo_autocomplete(interaction: discord.Interaction, current: str):
    current_l = current.lower()
    names = [n for n in list_playstyle_logos() if current_l in n.lower()]
    return [app_commands.Choice(name=n, value=n) for n in names[:25]]


async def narrative_name_autocomplete(interaction: discord.Interaction, current: str):
    """Suggests the narrative names for /logoadderofplaystyle's pathname (you can still type your own)."""
    current_l = current.lower()
    names = [n for n in NARRATIVE_NAMES if current_l in n.lower()]
    return [app_commands.Choice(name=n, value=n) for n in names[:25]]


def _canon_narrative(text: str | None) -> str | None:
    """Typed playstyle -> its exact name ("none" -> "NONE"); None if it is not a known playstyle."""
    t = (text or "").strip()
    if not t:
        return None
    if t.lower() in ("none", "none (remove)", "remove"):
        return "NONE"
    for n in NARRATIVE_NAMES:
        if n.lower() == t.lower():
            return n
    return None


async def narrative_autocomplete(interaction: discord.Interaction, current: str):
    """Playstyle picker (search box): every playstyle, filtered by what you type."""
    cur = current.lower()
    names = [n for n in NARRATIVE_NAMES if cur in n.lower()]
    return [app_commands.Choice(name=n, value=n) for n in names[:25]]


async def narrative_edit_autocomplete(interaction: discord.Interaction, current: str):
    cur = current.lower()
    out = [app_commands.Choice(name="None (remove)", value="NONE")] if (not cur or "none".startswith(cur)) else []
    out += [app_commands.Choice(name=n, value=n) for n in NARRATIVE_NAMES if cur in n.lower()]
    return out[:25]


async def background_autocomplete(interaction: discord.Interaction, current: str):
    current_l = current.lower()
    names = [n for n in list_backgrounds() if current_l in n.lower()]
    return [app_commands.Choice(name=n, value=n) for n in names[:25]]


async def panel_autocomplete(interaction: discord.Interaction, current: str):
    current_l = current.lower()
    names = [n for n in list_panels() if current_l in n.lower()]
    return [app_commands.Choice(name=n, value=n) for n in names[:25]]


async def country_autocomplete(interaction: discord.Interaction, current: str):
    current_l = current.lower()
    names = [name for name, _ in CRICKET_COUNTRIES if current_l in name.lower()]
    return [app_commands.Choice(name=n, value=n) for n in names[:25]]


async def event_autocomplete(interaction: discord.Interaction, current: str):
    cur = current.lower()
    names = [e["eventname"] for e in list_events() if cur in e["eventname"].lower()]
    return [app_commands.Choice(name=n, value=n) for n in names[:25]]


async def playername_autocomplete(interaction: discord.Interaction, current: str):
    # Shows "Virat Kohli · 95 OVR · RCB Event" so cards with similar names can be told apart.
    # The value is still the exact playername, so the right card is always the one edited.
    current_l = current.lower()
    ev_names = {e["event_key"]: e["eventname"] for e in list_events()}
    out = []
    for c in list_all_cards():
        n = c["playername"]
        if current_l not in n.lower():
            continue
        ev = ev_names.get((c["event_key"] or "").lower()) if c["event_key"] else None
        label = f"{n} · {c['ovr']} OVR" + (f" · {ev}" if ev else "")
        out.append(app_commands.Choice(name=label[:100], value=n[:100]))
        if len(out) >= 25:
            break
    return out


async def _regenerate_silently(playername: str) -> bool:
    """Redraw a card's image without posting anything. True on success."""
    try:
        card = get_card(playername)
        bg = get_background(card["background"]) if card else None
        if bg is None:
            return False
        buf = await generate_card_image(card, bg["local_path"])
        out_path = GENERATED_DIR / f"{playername.strip().lower().replace(' ', '_')}.png"
        with open(out_path, "wb") as f:
            f.write(buf.getvalue())
        set_card_image_path(playername, str(out_path))
        await card_cache.warm(str(out_path))
        return True
    except Exception:
        return False


async def _regenerate_and_send(interaction: discord.Interaction, playername: str, verb: str) -> None:
    card = get_card(playername)
    bg = get_background(card["background"])
    if bg is None:
        await interaction.followup.send(
            f"⚠️ Card saved, but background template `{card['background']}` "
            f"no longer exists — image not regenerated."
        )
        return
    buf = await generate_card_image(card, bg["local_path"])
    out_path = GENERATED_DIR / f"{playername.strip().lower().replace(' ', '_')}.png"
    with open(out_path, "wb") as f:
        f.write(buf.getvalue())
    set_card_image_path(playername, str(out_path))
    await card_cache.warm(str(out_path))   # so rcview/rcbuy/rcsell are instant
    buf.seek(0)
    file = discord.File(buf, filename=f"{card['displayname']}.png")
    extras = ""
    if card["role"]:
        extras += f" • {ROLES.get(card['role'], card['role'])}"
    if card["batting_hand"]:
        extras += f" • {HANDS.get(card['batting_hand'], card['batting_hand'])} bat"
    styles = [s for s in (card["playstyle1"], card["playstyle2"]) if s]
    if styles:
        extras += " • " + " + ".join(styles)
    embed = discord.Embed(
        title=f"🏏 {card['playername']}",
        description=(
            f"{verb} • OVR **{card['ovr']}** • BAT **{card['bat']}** • "
            f"BOWL **{card['bowl']}** • {card['country_emoji']} {card['country']} • "
            f"Size **{card['scale_pct']}%**{extras}"
        ),
        color=discord.Color.gold(),
    )
    embed.set_image(url=f"attachment://{card['displayname']}.png")
    await interaction.followup.send(embed=embed, file=file)


def _missing_logo_note(names) -> str:
    """Every playstyle now has a built-in badge, so nothing is ever missing. Playstyles set
    here start at Gold; change the level with /playstyle add."""
    if any(names):
        return "\nℹ️ Playstyles start at **L2 Gold**. Change the level with `/playstyle add`."
    return ""


def _event_note(event_row, obtainable: bool) -> str:
    """One short line telling the admin what event / obtainable setting the card has now."""
    ev = "no event" if not event_row else f"event **{event_row['eventname']}** {event_emoji_str(event_row)}"
    if event_row and int(event_row.get("disabled") or 0):
        ev += " (⛔ disabled)"
    how = ("obtainable: **True** (packs and everything else)" if obtainable
           else "obtainable: **False** (not found anywhere, only added by hand)")
    return f"🎴 {ev} · {how}"


async def _check_emoji(interaction: discord.Interaction, emoji_id: str):
    """Ask Discord about the emoji so we know if it is animated and that the bot can see it.
    Returns (animated: bool | None, found: bool). None = couldn't tell."""
    client = interaction.client
    try:
        if hasattr(client, "fetch_application_emoji"):            # Developer Portal (application) emojis
            em = await client.fetch_application_emoji(int(emoji_id))
            return bool(em.animated), True
    except Exception:
        pass
    try:
        em = client.get_emoji(int(emoji_id))                      # emojis of servers the bot is in
        if em is not None:
            return bool(em.animated), True
    except Exception:
        pass
    return None, False


# ── /rcrarity: paged player list (20 per page, one line per card) ─────────
RARITY_PER_PAGE = 20


def _short_price(n: int) -> str:
    """28000000 -> 28M, 500000 -> 500K, 900 -> 900 (keeps each line short)."""
    n = int(n)
    if n >= 1_000_000:
        v = n / 1_000_000 + 1e-9
        return f"{v:.1f}".rstrip("0").rstrip(".") + "M"
    if n >= 1_000:
        v = n / 1_000 + 1e-9
        return f"{v:.1f}".rstrip("0").rstrip(".") + "K"
    return str(n)


def _card_price(card) -> int:
    from squad_logic import base_price as buy_price   # imported here to avoid a circular import
    try:
        return buy_price(card)
    except Exception:
        return 0


def _rarity_summary_embed(cards) -> discord.Embed:
    """The old view: card names grouped by OVR."""
    groups: dict[int, list[str]] = {}
    for c in cards:
        groups.setdefault(c["ovr"], []).append(c["playername"])
    embed = discord.Embed(
        title="📊 Cards added, by OVR",
        description=f"**{len(cards)}** card(s) total across **{len(groups)}** OVR rating(s).",
        color=discord.Color.gold(),
    )
    for ovr in sorted(groups.keys(), reverse=True):
        names = groups[ovr]
        value = ", ".join(names)
        if len(value) > 1024:
            value = value[:1000] + f"… (+{len(names)} total)"
        embed.add_field(name=f"{ovr} OVR  ·  {len(names)} card(s)", value=value, inline=False)
        if len(embed.fields) >= 25:
            break  # Discord embeds cap out at 25 fields
    return embed



# ── Foreground from an uploaded picture (no link needed) ─────────────────────
MAX_UPLOAD = 15 * 1024 * 1024


async def _prepare_foreground(image: discord.Attachment | None, link: str | None) -> tuple[str | None, str | None]:
    """An uploaded picture is saved in the permanent foregrounds folder under an `upload://...`
    name (so it never expires like a copied Discord link does) and used exactly as it is.
    No upload = the link is used as before. Returns (foreground_link, error)."""
    if image is None:
        return ((link or "").strip() or None), None
    import hashlib
    import card_image
    name = (image.filename or "").lower()
    if not ((image.content_type or "").startswith("image/") or name.endswith((".png", ".jpg", ".jpeg", ".webp"))):
        return None, "That file is not a picture. Upload a PNG or JPG."
    if image.size and image.size > MAX_UPLOAD:
        return None, "That picture is too big (max 15 MB)."
    try:
        data = await image.read()

        def save() -> str:
            img = Image.open(io.BytesIO(data)).convert("RGBA")
            buf = io.BytesIO()
            img.save(buf, "PNG")
            png = buf.getvalue()
            key = "upload://" + hashlib.sha1(png).hexdigest()[:24]
            path = card_image._foreground_file(key)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(png)
            return key

        return await asyncio.to_thread(save), None
    except Exception as e:
        print(f"[cardmaker] foreground upload failed: {type(e).__name__}: {e}")
        return None, "Couldn't read that picture. Try another PNG / JPG."


from card_shapes import SHAPES as _CARD_SHAPES

BORDER_CHOICES = [app_commands.Choice(name="White (default)", value="white"),
                  app_commands.Choice(name="Golden", value="gold"),
                  app_commands.Choice(name="Yellow", value="yellow"),
                  app_commands.Choice(name="Green", value="green"),
                  app_commands.Choice(name="Blue", value="blue"),
                  app_commands.Choice(name="No border line", value="none")]


RARITY_ROLE_TAG = {"BAT": "BAT", "BOWL": "BOWL", "AR": "AR", "WK": "WK"}
RARITY_ROLE_NAME = {"ALL": "All players", "BAT": "Batters", "BOWL": "Bowlers", "AR": "All-rounders", "WK": "Keepers"}
RARITY_TYPE_TAG = {"fast": "Fast", "medium pacer": "Med", "off spin": "Off", "leg spin": "Leg", "orthodox": "SLA"}
RARITY_SORTS = {"ovr": "OVR", "bat": "Batting", "bowl": "Bowling", "price": "Price", "name": "Name A-Z"}


def _rarity_role(c) -> str:
    from card_db import effective_role
    try:
        return effective_role(c)
    except Exception:
        return "BAT"


def _rarity_type(c) -> str:
    try:
        bt = str(c["bowling_type"] or "").strip().lower()
    except (KeyError, IndexError):
        bt = ""
    return RARITY_TYPE_TAG.get(bt, "")


def _rarity_special(c) -> bool:
    import re
    return bool(re.search(r"\([^)]+\)\s*$", str(c["playername"])))


class RarityListView(discord.ui.View):
    """All cards with filters: role, card type, sort. 15 per page; every line shows role + bowling type."""

    PER_PAGE = 15

    def __init__(self, cards, owner_id: int, role: str = "ALL", sort: str = "ovr", kind: str = "all",
                 country: str | None = None, min_ovr: int | None = None, max_ovr: int | None = None,
                 search: str | None = None):
        super().__init__(timeout=600)
        self.all_cards = list(cards)
        self.owner_id = owner_id
        self.role, self.sort, self.kind = role, sort, kind
        self.country, self.min_ovr, self.max_ovr = country, min_ovr, max_ovr
        self.search = (search or "").strip().lower() or None
        self.page = 0
        self.message: discord.Message | None = None
        self._apply()
        self.add_item(_RaritySelect(self, "role"))
        self.add_item(_RaritySelect(self, "sort"))
        self.add_item(_RaritySelect(self, "kind"))
        self._sync_buttons()

    # ---- filtering ---------------------------------------------------
    def _apply(self):
        out = []
        for c in self.all_cards:
            r = _rarity_role(c)
            if self.role != "ALL" and r != self.role:
                continue
            if self.kind == "base" and _rarity_special(c):
                continue
            if self.kind == "special" and not _rarity_special(c):
                continue
            if self.country and str(c["country"] or "").strip().lower() != self.country.lower():
                continue
            if self.min_ovr is not None and c["ovr"] < self.min_ovr:
                continue
            if self.max_ovr is not None and c["ovr"] > self.max_ovr:
                continue
            if self.search and self.search not in str(c["playername"]).lower():
                continue
            out.append(c)
        key = {"ovr": lambda c: (-c["ovr"], -max(c["bat"], c["bowl"]), str(c["playername"]).lower()),
               "bat": lambda c: (-c["bat"], -c["ovr"], str(c["playername"]).lower()),
               "bowl": lambda c: (-c["bowl"], -c["ovr"], str(c["playername"]).lower()),
               "price": lambda c: (-_card_price(c), -c["ovr"]),
               "name": lambda c: str(c["playername"]).lower()}[self.sort]
        self.cards = sorted(out, key=key)
        self.pages = max(1, -(-len(self.cards) // self.PER_PAGE))
        self.page = min(self.page, self.pages - 1)

    # ---- building the embed ------------------------------------------
    def build_embed(self) -> discord.Embed:
        start = self.page * self.PER_PAGE
        chunk = self.cards[start:start + self.PER_PAGE]
        lines = []
        for i, c in enumerate(chunk, start=start + 1):
            name = str(c["playername"])
            if len(name) > 20:
                name = name[:19] + "…"
            flag = c["country_emoji"] or ""
            r = _rarity_role(c)
            tag = RARITY_ROLE_TAG.get(r, r)
            typ = _rarity_type(c)
            if r in ("BOWL", "AR") and typ:
                tag += f" {typ}"
            lines.append(f"`{i:>3}` **{c['ovr']}** {name} {flag}\n"
                         f"\u2003`{tag:<9}` BAT **{c['bat']}** · BOWL **{c['bowl']}** · {_short_price(_card_price(c))}")
        if not lines:
            lines = ["No cards match these filters."]
        f = [RARITY_ROLE_NAME[self.role], {"all": "base + special", "base": "base cards", "special": "special cards"}[self.kind],
             f"sorted by {RARITY_SORTS[self.sort]}"]
        if self.country:
            f.append(self.country)
        if self.min_ovr is not None or self.max_ovr is not None:
            f.append(f"OVR {self.min_ovr or 0}-{self.max_ovr or 150}")
        if self.search:
            f.append(f"name has '{self.search}'")
        counts = {k: 0 for k in ("BAT", "BOWL", "AR", "WK")}
        for c in self.cards:
            counts[_rarity_role(c)] = counts.get(_rarity_role(c), 0) + 1
        embed = discord.Embed(title="🃏 All Cards", description=" · ".join(f) + "\n\n" + "\n".join(lines),
                              color=discord.Color.gold())
        embed.set_footer(text=f"Page {self.page + 1}/{self.pages} · {len(self.cards)} cards · "
                              f"BAT {counts['BAT']} · BOWL {counts['BOWL']} · AR {counts['AR']} · WK {counts['WK']}\n"
                              "BAT/BOWL/AR/WK = role · Fast/Med/Off/Leg/SLA = bowling type")
        return embed

    # ---- button state ------------------------------------------------
    def _sync_buttons(self):
        self.btn_first.disabled = self.btn_prev.disabled = self.page <= 0
        self.btn_next.disabled = self.btn_last.disabled = self.page >= self.pages - 1

    async def _refresh(self, interaction: discord.Interaction):
        self._sync_buttons()
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("This list isn't yours. Run `/rcrarity` yourself.", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        for child in self.children:
            child.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass

    # ---- buttons -----------------------------------------------------
    @discord.ui.button(label="⏪", style=discord.ButtonStyle.secondary, row=3)
    async def btn_first(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = 0
        await self._refresh(interaction)

    @discord.ui.button(label="<", style=discord.ButtonStyle.primary, row=3)
    async def btn_prev(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = max(0, self.page - 1)
        await self._refresh(interaction)

    @discord.ui.button(label=">", style=discord.ButtonStyle.primary, row=3)
    async def btn_next(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = min(self.pages - 1, self.page + 1)
        await self._refresh(interaction)

    @discord.ui.button(label="⏩", style=discord.ButtonStyle.secondary, row=3)
    async def btn_last(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = self.pages - 1
        await self._refresh(interaction)


class _RaritySelect(discord.ui.Select):
    def __init__(self, view: "RarityListView", what: str):
        self.what = what
        if what == "role":
            opts = [discord.SelectOption(label=v, value=k, default=k == view.role) for k, v in RARITY_ROLE_NAME.items()]
            ph, row = "Role", 0
        elif what == "sort":
            opts = [discord.SelectOption(label=f"Sort: {v}", value=k, default=k == view.sort) for k, v in RARITY_SORTS.items()]
            ph, row = "Sort", 1
        else:
            opts = [discord.SelectOption(label="Base + special cards", value="all", default=view.kind == "all"),
                    discord.SelectOption(label="Base cards only", value="base", default=view.kind == "base"),
                    discord.SelectOption(label="Special cards only (S1, S2, RS...)", value="special",
                                         default=view.kind == "special")]
            ph, row = "Card type", 2
        super().__init__(placeholder=ph, options=opts, row=row)

    async def callback(self, interaction: discord.Interaction):
        v: RarityListView = self.view
        setattr(v, self.what, self.values[0])
        for o in self.options:
            o.default = o.value == self.values[0]
        v.page = 0
        v._apply()
        await v._refresh(interaction)


class CardMakerCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._refresh_running = False
        init_card_db()

    async def cog_load(self) -> None:
        # On every start, quietly save any foreground that isn't in the
        # permanent folder yet (e.g. cards made before this feature existed).
        async def _warm():
            try:
                new, have, failed = await cache_all_foregrounds(list_all_cards())
                print(f"[foregrounds] saved {new} new, {have} already saved, {len(failed)} failed")
                if failed:
                    print("[foregrounds] dead links for: " + ", ".join(failed))
            except Exception as e:
                print(f"[foregrounds] startup save failed: {e}")
        asyncio.get_running_loop().create_task(_warm())

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        if isinstance(error, MaintenanceActive):
            return   # the user was already told about maintenance
        if isinstance(error, app_commands.CheckFailure):
            msg = "❌ Only the bot owner or an authorised role can use this command."
        else:
            msg = f"⚠️ Something went wrong: `{error}`"
        if interaction.response.is_done():
            try:
                await interaction.followup.send(msg, ephemeral=True)
            except discord.NotFound:
                pass
        else:
            await interaction.response.send_message(msg, ephemeral=True)

    # ── /rename card  and  /rename event ─────────────────────────────
    # One command group: /rename card playername:<card> newname:<new name>
    #                    /rename event eventname:<event> newname:<new name>
    rename = app_commands.Group(
        name="rename", description="Rename a card or an event",
        guild_only=True, default_permissions=discord.Permissions(use_external_apps=True),
    )
    app_commands.guilds(ADMIN_GUILD_ID)(rename)      # only exists in your server (like admin_only)

    @rename.command(name="card", description="Change a card's player name (image + owners stay; old name becomes free again)")
    @app_commands.describe(
        playername="Card to rename (pick from the list)",
        newname="The new player name, e.g. Virat Kohli Season 1",
    )
    @app_commands.autocomplete(playername=playername_autocomplete)
    @app_commands.check(lambda i: _can_make_cards(i.user))
    async def rename_card(self, interaction: discord.Interaction, playername: str, newname: str):
        await interaction.response.defer()
        import card_rename
        card = get_card(playername)
        old_shown = card["playername"] if card else playername
        err, changed = await asyncio.to_thread(card_rename.rename_card, playername, newname)
        if err:
            await interaction.followup.send(f"❌ {err}")
            return
        clean = " ".join(newname.split())
        await interaction.followup.send(
            f"✅ Renamed **{old_shown}** → **{clean}**.\n"
            f"Card image and its corner name are unchanged, and everyone who owns it still has it.\n"
            f"The name **{old_shown}** is free now: you can make a new card with it using `/cardmaker`. "
            f"Both cards stay the same real player (only one of them fits in an XI)."
            if clean.lower() != old_shown.strip().lower() else
            f"✅ Name updated to **{clean}**."
        )

    # ── /cardmaker ───────────────────────────────────────────────────
    @app_commands.command(name="cardmaker", description="Create a new player card")
    @app_commands.describe(
        playername="Full player name — the unique ID for this card, e.g. Virat Kohli",
        displayname="Short name shown big in the card corner, e.g. Kohli",
        background="Card background template (added via /bgadder)",
        ovr="Overall rating (1–150)",
        bat="Batting power (1–150)",
        bowl="Bowling power (1–150)",
        countryflag="Country",
        role="Player role (shown on the card)",
        battinghand="Right hand or left hand batter",
        narrative1="Playstyle 1 (optional) — its logo shows on the card",
        narrative2="Playstyle 2 (optional) — its logo shows on the card",
        bowlingtype="Bowling type for bowlers/all-rounders (Fast / Medium Pacer / Off Spin / Leg Spin / Orthodox; default Fast)",
        event="Event of this card (from /eventmaker). Its emoji shows in the XI. Empty = normal card",
        obtainable="True = packs & all sources. False = not found anywhere, only added by hand. Default True",
        player="Real player this card belongs to, e.g. Virat Kohli. Many cards can share it; XI takes only one. Empty = same as playername",
        theme=THEME_HELP,
        tag="Pill text on the card, e.g. PLAYER OF THE MONTH. off = hide the pill, default = automatic",
        image="Player cutout picture: just upload it here (PNG with transparent background works best)",
        foregroundlink="OR a direct link to the player cutout image (old way)",
        design="Card design. Default: New design (Style 2)",
        border="Border line around the card. Default: White",
    )
    @app_commands.choices(
        role=ROLE_CHOICES, battinghand=HAND_CHOICES,
        bowlingtype=BOWLTYPE_CHOICES, theme=THEME_CHOICES, border=BORDER_CHOICES,
        design=[app_commands.Choice(name="New design (Style 2)", value="style2"),
                app_commands.Choice(name="Old design (Classic)", value="classic")],
    )
    @app_commands.autocomplete(background=background_autocomplete, countryflag=country_autocomplete,
                               event=event_autocomplete, narrative1=narrative_autocomplete,
                               narrative2=narrative_autocomplete)
    @is_owner()
    async def cardmaker(
        self,
        interaction: discord.Interaction,
        playername: str,
        displayname: str,
        background: str,
        ovr: app_commands.Range[int, 1, MAX_STAT],
        bat: app_commands.Range[int, 1, MAX_STAT],
        bowl: app_commands.Range[int, 1, MAX_STAT],
        countryflag: str,
        role: str,
        battinghand: str,
        narrative1: str | None = None,
        narrative2: str | None = None,
        bowlingtype: str | None = None,
        event: str | None = None,
        obtainable: bool = True,
        player: str | None = None,
        theme: app_commands.Choice[str] | None = None,
        image: discord.Attachment | None = None,
        foregroundlink: str | None = None,
        design: app_commands.Choice[str] | None = None,
        border: app_commands.Choice[str] | None = None,
        tag: str | None = None,
    ):
        await interaction.response.defer()

        if image is None and not (foregroundlink or "").strip():
            await interaction.followup.send("❌ Add the player photo: upload it in `image` (or give `foregroundlink`).")
            return

        event_row = None
        if event is not None and event.strip():
            event_row = get_event(event)
            if event_row is None:
                names = ", ".join(e["eventname"] for e in list_events()) or "(none yet — use `/eventmaker` first)"
                await interaction.followup.send(f"❌ Unknown event `{event}`.\nAvailable: {names}")
                return

        for typed in (narrative1, narrative2):
            if typed and _canon_narrative(typed) in (None, "NONE"):
                await interaction.followup.send(f"❌ Unknown playstyle `{typed}`. Pick one from the list.")
                return
        narrative1 = _canon_narrative(narrative1) if narrative1 else None
        narrative2 = _canon_narrative(narrative2) if narrative2 else None
        if narrative1 and narrative2 and narrative1 == narrative2:
            await interaction.followup.send("❌ narrative1 and narrative2 can't be the same — pick two different playstyles.")
            return

        if card_exists(playername):
            await interaction.followup.send(
                f"❌ A card for **{playername}** already exists. "
                f"Use `/editcard` to change it instead."
            )
            return

        if playername.strip().lower().startswith("myp_"):
            await interaction.followup.send("❌ That name is reserved. Pick another player name.")
            return
        country = resolve_country(countryflag)
        if country is None:
            await interaction.followup.send(
                f"❌ Unknown country `{countryflag}` — pick one from the autocomplete list."
            )
            return
        country_name, country_emoji = country

        bg = get_background(background)
        if bg is None:
            names = list_backgrounds()
            hint = ", ".join(names) if names else "(none added yet — use `/bgadder` first)"
            await interaction.followup.send(f"❌ Unknown background `{background}`.\nAvailable: {hint}")
            return

        foregroundlink, fg_err = await _prepare_foreground(image, foregroundlink)
        if fg_err:
            await interaction.followup.send(f"❌ {fg_err}")
            return

        create_card(
            playername=playername,
            displayname=displayname,
            foreground_link=foregroundlink,
            background=bg["pathname"],
            ovr=ovr, bat=bat, bowl=bowl,
            country=country_name, country_emoji=country_emoji,
            created_by=interaction.user.id,
            role=role, batting_hand=battinghand,
            playstyle1=narrative1, playstyle2=narrative2,
            bowling_type=bowlingtype,
            event_key=event_row["event_key"] if event_row else None,
            obtainable=obtainable,
            player_group=player,
        )
        # New cards use the new design (Style 2) unless Classic was picked
        set_card_style(playername, design.value if design is not None else "style2")
        # Style 2 reads its own background column (s2_bg), not the classic template: use the picked one
        # (without this a new Style 2 card always showed the built-in purple background)
        if (design.value if design is not None else "style2") == "style2":
            set_style2_options(playername, bg=bg["pathname"])
        _apply_theme(playername, theme, bg["pathname"])
        if border is not None and border.value != "white":
            set_card_border(playername, border.value)
        if tag is not None:
            set_card_tag(playername, tag)

        try:
            await _regenerate_and_send(interaction, playername, "✅ Card created")
            await interaction.followup.send(_event_note(event_row, obtainable))
            note = _missing_logo_note([narrative1, narrative2])
            if note:
                await interaction.followup.send(note.strip())
        except Exception as e:
            await interaction.followup.send(
                f"⚠️ Card saved to the database, but image generation failed: `{e}`\n"
                f"This is usually the foreground image link — check it loads directly as "
                f"an image (not a webpage), then try `/editcard` with a new link, or "
                f"nudge it with `/foregroundfix`."
            )

    # ── /eventplayermaker ────────────────────────────────────────────
    @app_commands.command(
        name="eventplayermaker",
        description="Make an event card from an existing card (reuses its foreground, no new image needed)",
    )
    @app_commands.describe(
        foreground="Existing card to copy: its foreground, position, country, role, hand, bowling type and playstyles are reused",
        playername="Name of the NEW card — the unique ID, e.g. Virat Kohli RCB",
        ovr="Overall rating (1–150)",
        bat="Batting power (1–150)",
        bowl="Bowling power (1–150)",
        background="Card background template for the new card (added via /bgadder)",
        design="Old design (Classic) or New design (Style 2)",
        eventname="Event of this card (from /eventmaker). Its emoji shows in the XI",
        obtainable="True = packs & all sources. False = not found anywhere, only added by hand. Default True",
        displayname="Short name shown big in the card corner. Empty = same as the copied card",
        theme=THEME_HELP,
        tag="Pill text on the card, e.g. PLAYER OF THE MONTH. off = hide the pill, default = automatic",
    )
    @app_commands.choices(design=[
        app_commands.Choice(name="Old design (Classic)", value="classic"),
        app_commands.Choice(name="New design (Style 2)", value="style2"),
    ], theme=THEME_CHOICES)
    @app_commands.autocomplete(foreground=playername_autocomplete, background=background_autocomplete,
                               eventname=event_autocomplete)
    @is_owner()
    async def eventplayermaker(
        self,
        interaction: discord.Interaction,
        foreground: str,
        playername: str,
        ovr: app_commands.Range[int, 1, MAX_STAT],
        bat: app_commands.Range[int, 1, MAX_STAT],
        bowl: app_commands.Range[int, 1, MAX_STAT],
        background: str,
        design: str,
        eventname: str,
        obtainable: bool = True,
        displayname: str | None = None,
        theme: app_commands.Choice[str] | None = None,
        tag: str | None = None,
    ):
        await interaction.response.defer()

        if not playername.strip():
            await interaction.followup.send("❌ playername can't be empty.")
            return

        src = get_card(foreground)
        if src is None:
            await interaction.followup.send(f"❌ No card named `{foreground}`. Pick one from the list.")
            return

        event_row = get_event(eventname)
        if event_row is None:
            names = ", ".join(e["eventname"] for e in list_events()) or "(none yet — use `/eventmaker` first)"
            await interaction.followup.send(f"❌ Unknown event `{eventname}`.\nAvailable: {names}")
            return

        if card_exists(playername):
            await interaction.followup.send(
                f"❌ A card for **{playername}** already exists. Use `/editcard` to change it, "
                f"or pick another playername."
            )
            return

        bg = get_background(background)
        if bg is None:
            names = list_backgrounds()
            hint = ", ".join(names) if names else "(none added yet — use `/bgadder` first)"
            await interaction.followup.send(f"❌ Unknown background `{background}`.\nAvailable: {hint}")
            return

        themed = theme.value if theme is not None and theme.value != "default" else None
        err = await asyncio.to_thread(
            clone_card, src["playername"], playername,
            ovr=ovr, bat=bat, bowl=bowl, background=bg["pathname"],
            style="style2" if themed else design,             # Halloween / Diwali / Signature are always Style 2
            event_key=event_row["event_key"], obtainable=obtainable,
            created_by=interaction.user.id, displayname=displayname,
            theme=themed,
        )
        if err:
            reason = {
                "source": f"No card named `{foreground}`.",
                "exists": f"A card for **{playername}** already exists.",
                "style": "Unknown design.",
            }.get(err, "Could not create the card.")
            await interaction.followup.send(f"❌ {reason}")
            return

        if tag is not None:
            set_card_tag(playername, tag)

        try:
            await _regenerate_and_send(interaction, playername, "✅ Event card created")
            await interaction.followup.send(
                _event_note(event_row, obtainable)
                + f"\n📋 Copied from **{src['playername']}**: foreground, position, country, role, hand, "
                  f"bowling type, playstyles and layout."
            )
        except Exception as e:
            await interaction.followup.send(
                f"⚠️ Card saved to the database, but image generation failed: `{e}`\n"
                f"Try `/refreshcards`, or nudge the foreground with `/foregroundfix`."
            )

    # ── /editcard ────────────────────────────────────────────────────
    @app_commands.command(name="editcard", description="Edit an existing player card")
    @app_commands.describe(
        playername="Which card to edit",
        displayname="New short display name (leave blank to keep current)",
        foregroundlink="New cutout image link (leave blank to keep current)",
        background="New background template (leave blank to keep current)",
        ovr="New overall rating (1–150)",
        bat="New batting power (1–150)",
        bowl="New bowling power (1–150)",
        countryflag="New country",
        role="New role",
        battinghand="New batting hand",
        narrative1="New playstyle 1 (choose None to remove)",
        narrative2="New playstyle 2 (choose None to remove)",
        bowlingtype="New bowling type (Fast / Medium Pacer / Off Spin / Leg Spin / Orthodox)",
        panel="Stats-panel overlay image (added via /paneladder) — type none to remove",
        event="Event of this card (from /eventmaker) — type none to remove it from its event",
        obtainable="True = packs & all sources. False = not found anywhere, only added by hand",
        theme="Card theme. Halloween = Halloween frame + orange text. Normal = back to purple",
        tag="Pill text on the card, e.g. PLAYER OF THE MONTH. off = hide the pill, default = automatic",
        image="New player cutout picture: just upload it here (instead of a link)",
        panelstyle="Stats panel look: Normal = theme colour, Glass = blurred background, Clear = background as it is",
        border="Border line around the card: White (default), Golden, Yellow, Green, Blue or none",
        buyprice="Shop buy price in coins (sell value follows it). Type 0 to go back to the normal OVR price",
        sellable="True = players can sell this card. False = unsellable",
    )
    @app_commands.choices(
        role=ROLE_CHOICES, battinghand=HAND_CHOICES,
        bowlingtype=BOWLTYPE_CHOICES, theme=THEME_CHOICES, border=BORDER_CHOICES,
        panelstyle=[app_commands.Choice(name="Normal (theme colour)", value="normal"),
                    app_commands.Choice(name="Glass (blurred background)", value="glass"),
                    app_commands.Choice(name="Clear (background as it is)", value="clear"),
                    app_commands.Choice(name="Transparent (dark, photo shows through)", value="tint"),
                    app_commands.Choice(name="Auto (event decides)", value="auto")],
    )
    @app_commands.autocomplete(
        playername=playername_autocomplete,
        background=background_autocomplete,
        countryflag=country_autocomplete,
        panel=panel_autocomplete,
        event=event_autocomplete,
        narrative1=narrative_edit_autocomplete,
        narrative2=narrative_edit_autocomplete,
    )
    @is_owner()
    async def editcard(
        self,
        interaction: discord.Interaction,
        playername: str,
        displayname: str | None = None,
        foregroundlink: str | None = None,
        background: str | None = None,
        ovr: app_commands.Range[int, 1, MAX_STAT] | None = None,
        bat: app_commands.Range[int, 1, MAX_STAT] | None = None,
        bowl: app_commands.Range[int, 1, MAX_STAT] | None = None,
        countryflag: str | None = None,
        role: str | None = None,
        battinghand: str | None = None,
        narrative1: str | None = None,
        narrative2: str | None = None,
        bowlingtype: str | None = None,
        panel: str | None = None,
        event: str | None = None,
        obtainable: bool | None = None,
        theme: app_commands.Choice[str] | None = None,
        image: discord.Attachment | None = None,
        panelstyle: app_commands.Choice[str] | None = None,
        border: app_commands.Choice[str] | None = None,
        buyprice: app_commands.Range[int, 0, 2_000_000_000] | None = None,
        sellable: bool | None = None,
        tag: str | None = None,
    ):
        await interaction.response.defer()

        if not card_exists(playername):
            await interaction.followup.send(
                f"❌ No card exists for **{playername}** yet. Use `/cardmaker` to create it first."
            )
            return

        updates: dict = {}
        if border is not None:
            set_card_border(playername, border.value)
        if panelstyle is not None:
            set_card_panel_mode(playername, None if panelstyle.value == "auto" else panelstyle.value)
        if displayname is not None:
            updates["displayname"] = displayname
        if image is not None:
            new_fg, fg_err = await _prepare_foreground(image, None)
            if fg_err:
                await interaction.followup.send(f"❌ {fg_err}")
                return
            updates["foreground_link"] = new_fg
        elif foregroundlink is not None:
            updates["foreground_link"] = foregroundlink
        if background is not None:
            bg = get_background(background)
            if bg is None:
                names = list_backgrounds()
                hint = ", ".join(names) if names else "(none added yet)"
                await interaction.followup.send(f"❌ Unknown background `{background}`.\nAvailable: {hint}")
                return
            updates["background"] = bg["pathname"]
        if countryflag is not None:
            country = resolve_country(countryflag)
            if country is None:
                await interaction.followup.send(
                    f"❌ Unknown country `{countryflag}` — pick one from the autocomplete list."
                )
                return
            updates["country"], updates["country_emoji"] = country
        if ovr is not None:
            updates["ovr"] = ovr
        if bat is not None:
            updates["bat"] = bat
        if bowl is not None:
            updates["bowl"] = bowl
        if role is not None:
            updates["role"] = role
        if battinghand is not None:
            updates["batting_hand"] = battinghand
        if bowlingtype is not None:
            updates["bowling_type"] = bowlingtype

        # Playstyle slots: only touch the slot(s) that were given ("NONE" clears one).
        for typed in (narrative1, narrative2):
            if typed is not None and _canon_narrative(typed) is None:
                await interaction.followup.send(f"❌ Unknown playstyle `{typed}`. Pick one from the list (or None).")
                return
        if narrative1 is not None:
            narrative1 = _canon_narrative(narrative1)
        if narrative2 is not None:
            narrative2 = _canon_narrative(narrative2)
        slot_updates: dict = {}
        if narrative1 is not None:
            slot_updates["playstyle1"] = None if narrative1 == "NONE" else narrative1
        if narrative2 is not None:
            slot_updates["playstyle2"] = None if narrative2 == "NONE" else narrative2

        # Panel overlay: "none" (any case) clears it; otherwise it must be a
        # known /paneladder pathname.
        panel_update_pending = False
        new_panel_value: str | None = None
        if panel is not None:
            if panel.strip().lower() == "none":
                panel_update_pending = True
                new_panel_value = None
            else:
                prow = get_panel(panel)
                if prow is None:
                    names = list_panels()
                    hint = ", ".join(names) if names else "(none added yet — use `/paneladder` first)"
                    await interaction.followup.send(f"❌ Unknown panel `{panel}`.\nAvailable: {hint}")
                    return
                panel_update_pending = True
                new_panel_value = prow["pathname"]

        # Event: "none" (any case) takes the card out of its event; otherwise it must be a known event.
        event_update_pending = False
        new_event_key: str | None = None
        if event is not None:
            if event.strip().lower() == "none":
                event_update_pending = True
            else:
                erow = get_event(event)
                if erow is None:
                    names = ", ".join(e["eventname"] for e in list_events()) or "(none yet — use `/eventmaker` first)"
                    await interaction.followup.send(f"❌ Unknown event `{event}`.\nAvailable: {names}")
                    return
                event_update_pending = True
                new_event_key = erow["event_key"]

        if (not updates and not slot_updates and not panel_update_pending
                and not event_update_pending and obtainable is None and theme is None and panelstyle is None
                and border is None and buyprice is None and sellable is None and tag is None):
            await interaction.followup.send("❌ Nothing to change — give at least one field besides playername.")
            return

        if slot_updates:
            current = get_card(playername)
            final1 = slot_updates.get("playstyle1", current["playstyle1"])
            final2 = slot_updates.get("playstyle2", current["playstyle2"])
            if final1 and final2 and final1.lower() == final2.lower():
                await interaction.followup.send("❌ A card can't have the same playstyle twice — pick two different ones.")
                return

        if updates:
            update_card(playername, **updates)
            # Style 2 cards ignore the classic template, so a new background picked here
            # is also used as the Style 2 background.
            if "background" in updates and (get_card(playername)["card_style"] or "") == "style2":
                set_style2_options(playername, bg=updates["background"])
        if slot_updates:
            set_playstyles(playername, **slot_updates)
        if panel_update_pending:
            set_card_panel(playername, new_panel_value)
        if event_update_pending:
            set_card_event(playername, new_event_key)
        if obtainable is not None:
            set_card_obtainable(playername, obtainable)
        if buyprice is not None:
            set_card_buy_price(playername, None if buyprice == 0 else buyprice)
        if sellable is not None:
            set_card_sellable(playername, sellable)
        _apply_theme(playername, theme, updates.get("background"))
        if tag is not None:
            set_card_tag(playername, tag)

        try:
            await _regenerate_and_send(interaction, playername, "✏️ Card updated")
            if buyprice is not None or sellable is not None:
                from squad_logic import base_price as _bp, sell_value as _sv
                now_row = get_card(playername)
                sell_txt = "✅ sellable" if is_sellable(now_row) else "🔒 unsellable"
                await interaction.followup.send(
                    f"💰 **{now_row['playername']}**: buy price **{_sc(_bp(now_row))}**"
                    + (" (custom)" if buyprice else " (normal OVR price)" if buyprice == 0 else "")
                    + f" · sell value **{_sc(_sv(now_row))}** · {sell_txt}"
                )
            if event_update_pending or obtainable is not None:
                now_row = get_card(playername)
                await interaction.followup.send(_event_note(
                    get_event(now_row["event_key"]) if now_row["event_key"] else None,
                    int(now_row["obtainable"]) != 0,
                ))
            note = _missing_logo_note(list(slot_updates.values()))
            if note:
                await interaction.followup.send(note.strip())
        except Exception as e:
            await interaction.followup.send(f"⚠️ Card updated in the database, but image regeneration failed: `{e}`")

    # ── /eventmaker, /eventdisable, /eventenable, /eventlist ─────────────
    @app_commands.command(name="eventmaker", description="Make an event (name + emoji) for event cards")
    @app_commands.describe(
        eventname="Event name, e.g. Diwali 2026",
        emojiid="Optional: emoji id (digits) shown first in the XI. Empty = normal card emoji",
        animated="Only if the emoji is animated and the bot could not find it itself (default No)",
    )
    @is_owner()
    async def eventmaker(self, interaction: discord.Interaction, eventname: str, emojiid: str | None = None,
                         animated: bool = False):
        await interaction.response.defer()
        name = eventname.strip()
        if not name or len(name) > 40:
            await interaction.followup.send("❌ The event name must be 1–40 characters.")
            return
        if name.lower() == "none":
            await interaction.followup.send("❌ `none` is reserved (it removes a card from its event). Pick another name.")
            return
        if not (emojiid or "").strip():
            result = create_event(name, "", False, interaction.user.id)
            ev = get_event(name)
            verb = "created" if result == "created" else "updated (emoji removed)"
            await interaction.followup.send(
                f"✅ Event **{ev['eventname']}** {verb} (no emoji, its cards use the normal card emoji).\n"
                f"Give it to cards with `/cardmaker event:`, `/editcard event:` or `/eventfrombg`.")
            return
        parsed = parse_emoji_input(emojiid)
        if parsed is None:
            await interaction.followup.send("❌ That doesn't look like an emoji id. Paste only the digits, e.g. `1562083735879295057`.")
            return
        emoji_id, anim_from_text = parsed
        anim_found, found = await _check_emoji(interaction, emoji_id)
        if anim_found is not None:
            is_anim = anim_found
        elif anim_from_text is not None:
            is_anim = anim_from_text
        else:
            is_anim = animated
        result = create_event(name, emoji_id, is_anim, interaction.user.id)
        ev = get_event(name)
        shown = event_emoji_str(ev)
        verb = "created" if result == "created" else "updated (emoji changed)"
        msg = (f"✅ Event **{ev['eventname']}** {verb}. Emoji: {shown}\n"
               f"Give it to cards with `/cardmaker event:` or `/editcard event:`.")
        if not found:
            msg += ("\n⚠️ I couldn't check this emoji. If it shows as plain text above, the id is wrong, "
                    "or the bot can't use it (it must be a Developer Portal emoji or from a server the bot is in).")
        await interaction.followup.send(msg)

    @app_commands.command(name="eventbg",
                          description="Give an event a background: every card of the event uses it (Full Size)")
    @app_commands.describe(eventname="Which event",
                           background="Background from /bgadder, or none to remove the event's background",
                           panel_bg="Show the background behind the stats panel too (frosted glass). Empty = keep as it is")
    @app_commands.autocomplete(eventname=event_autocomplete, background=background_autocomplete)
    @is_owner()
    async def eventbg(self, interaction: discord.Interaction, eventname: str, background: str,
                      panel_bg: bool | None = None):
        await interaction.response.defer()
        ev = get_event(eventname)
        if ev is None:
            await interaction.followup.send(f"❌ No event called `{eventname}`. See `/eventlist`.")
            return
        bg_name = None
        if background.strip().lower() != "none":
            bg = get_background(background)
            if bg is None:
                await interaction.followup.send(f"❌ Unknown background `{background}`. Add it with `/bgadder` first.")
                return
            bg_name = bg["pathname"]
        set_event_bg(ev["eventname"], bg_name, panel_bg)
        names = cards_in_event(ev["event_key"])
        what = f"background **{bg_name}**" if bg_name else "no background (theme colours)"
        await interaction.followup.send(
            f"🖼️ Event **{ev['eventname']}** now uses {what}. Redrawing its **{len(names)}** card(s)…")
        ok = 0
        for n in names:
            if await _regenerate_silently(n):
                ok += 1
            await asyncio.sleep(0.2)
        await interaction.followup.send(f"✅ Done: {ok}/{len(names)} card(s) of **{ev['eventname']}** redrawn.")

    @app_commands.command(name="cardbg",
                          description="Give ONE card its own background (beats the event background)")
    @app_commands.describe(playername="Which card",
                           background="Background from /bgadder, or none to remove the card's own background",
                           panel_bg="Show the background behind the stats panel too (glass). Empty = keep as it is")
    @app_commands.autocomplete(playername=playername_autocomplete, background=background_autocomplete)
    @is_owner()
    async def cardbg(self, interaction: discord.Interaction, playername: str, background: str,
                     panel_bg: bool | None = None):
        await interaction.response.defer()
        if not card_exists(playername):
            await interaction.followup.send(f"❌ No card called **{playername}**.")
            return
        bg_name = None
        if background.strip().lower() != "none":
            bg = get_background(background)
            if bg is None:
                await interaction.followup.send(f"❌ Unknown background `{background}`. Add it with `/bgadder` first.")
                return
            bg_name = bg["pathname"]
        set_card_own_bg(playername, bg_name, panel_bg)
        await _regenerate_silently(playername)
        what = f"its own background **{bg_name}**" if bg_name else "no own background (event / normal again)"
        await interaction.followup.send(f"🖼️ **{playername}** now uses {what}. Card redrawn.")

    @app_commands.command(name="eventfrombg",
                          description="Put every card of one background into an event (e.g. ICONS cards -> Icon event)")
    @app_commands.describe(background="Cards with this background (Classic or Style 2)",
                           eventname="Event they all join (make it first with /eventmaker)")
    @app_commands.autocomplete(background=background_autocomplete, eventname=event_autocomplete)
    @is_owner()
    async def eventfrombg(self, interaction: discord.Interaction, background: str, eventname: str):
        await interaction.response.defer()
        ev = get_event(eventname)
        if ev is None:
            await interaction.followup.send(f"❌ No event called `{eventname}`. Make it with `/eventmaker` first.")
            return
        bg = get_background(background)
        if bg is None:
            await interaction.followup.send(f"❌ Unknown background `{background}`.")
            return
        names = set_event_for_background(bg["pathname"], ev["event_key"])
        await interaction.followup.send(
            f"🏷️ **{len(names)}** card(s) on `{bg['pathname']}` are now in event **{ev['eventname']}** "
            f"{event_emoji_str(ev)}. Redrawing them…")
        ok = 0
        for n in names:
            if await _regenerate_silently(n):
                ok += 1
            await asyncio.sleep(0.2)
        await interaction.followup.send(f"✅ Done: {ok}/{len(names)} card(s) redrawn.")

    @app_commands.command(name="eventdisable",
                          description="Switch an event off: nobody can get any card of it any more")
    @app_commands.describe(eventname="Which event to disable")
    @app_commands.autocomplete(eventname=event_autocomplete)
    @is_owner()
    async def eventdisable(self, interaction: discord.Interaction, eventname: str):
        await interaction.response.defer()
        ev = get_event(eventname)
        if ev is None:
            await interaction.followup.send(f"❌ No event called `{eventname}`. See `/eventlist`.")
            return
        if int(ev.get("disabled") or 0):
            await interaction.followup.send(f"ℹ️ **{ev['eventname']}** is already disabled.")
            return
        set_event_disabled(eventname, True)
        n = count_event_cards(ev["event_key"])
        await interaction.followup.send(
            f"⛔ Event **{ev['eventname']}** disabled. Its {n} card(s) can't be given to anybody now "
            f"(packs, claims, draft, shop, trades, Star Pass, admin give). Cards players already own stay with them.\n"
            f"Switch it back on with `/eventenable`."
        )

    @app_commands.command(name="eventenable", description="Switch a disabled event back on")
    @app_commands.describe(eventname="Which event to enable")
    @app_commands.autocomplete(eventname=event_autocomplete)
    @is_owner()
    async def eventenable(self, interaction: discord.Interaction, eventname: str):
        await interaction.response.defer()
        ev = get_event(eventname)
        if ev is None:
            await interaction.followup.send(f"❌ No event called `{eventname}`. See `/eventlist`.")
            return
        if not int(ev.get("disabled") or 0):
            await interaction.followup.send(f"ℹ️ **{ev['eventname']}** is already enabled.")
            return
        set_event_disabled(eventname, False)
        await interaction.followup.send(f"✅ Event **{ev['eventname']}** is enabled again.")

    @app_commands.command(name="eventlist", description="List all events and how many cards each has")
    @is_owner()
    async def eventlist(self, interaction: discord.Interaction):
        evs = list_events()
        if not evs:
            await interaction.response.send_message("No events yet. Make one with `/eventmaker`.")
            return
        lines = []
        for e in evs:
            state = "⛔ disabled" if int(e.get("disabled") or 0) else "✅ enabled"
            lines.append(f"{event_emoji_str(e)} **{e['eventname']}** · {count_event_cards(e['event_key'])} card(s) · {state}")
        await interaction.response.send_message("\n".join(lines)[:1900])

    @rename.command(name="event", description="Rename an event (all its cards keep the event)")
    @app_commands.describe(eventname="Which event to rename (pick from the list)",
                           newname="The new name for this event")
    @app_commands.autocomplete(eventname=event_autocomplete)
    @app_commands.check(lambda i: _can_make_cards(i.user))
    async def rename_event_cmd(self, interaction: discord.Interaction, eventname: str, newname: str):
        await interaction.response.defer()
        status, ev = rename_event(eventname, newname)
        if status == "missing":
            await interaction.followup.send(f"❌ No event called `{eventname}`. See `/eventlist`.")
        elif status == "empty":
            await interaction.followup.send("❌ The new name can't be empty.")
        elif status == "exists":
            await interaction.followup.send(f"❌ An event called `{newname.strip()}` already exists. Pick a different name.")
        elif status == "same":
            await interaction.followup.send(f"ℹ️ That event is already called **{ev['eventname']}**.")
        else:
            n = count_event_cards(ev["event_key"])
            await interaction.followup.send(
                f"✅ Event renamed: `{eventname}` → {event_emoji_str(ev)} **{ev['eventname']}** · {n} card(s) moved with it."
            )

    # ── /rcrarity ────────────────────────────────────────────────────
    @app_commands.command(
        name="rcrarity",
        description="All cards with role, bowling type, BAT, BOWL, price. Filter and sort (only you see it)",
    )
    @app_commands.describe(role="Show only batters, bowlers, all-rounders or keepers",
                           sort="Order of the list (default: OVR)",
                           cards="Base cards, special cards (S1, S2, RS...) or both",
                           country="Only this country, e.g. India",
                           min_ovr="Lowest OVR to show", max_ovr="Highest OVR to show",
                           search="Part of a player name, e.g. kohli")
    @app_commands.choices(
        role=[app_commands.Choice(name=v, value=k) for k, v in RARITY_ROLE_NAME.items()],
        sort=[app_commands.Choice(name=v, value=k) for k, v in RARITY_SORTS.items()],
        cards=[app_commands.Choice(name="Base + special", value="all"),
               app_commands.Choice(name="Base only", value="base"),
               app_commands.Choice(name="Special only", value="special")])
    async def rcrarity(self, interaction: discord.Interaction,
                       role: app_commands.Choice[str] | None = None,
                       sort: app_commands.Choice[str] | None = None,
                       cards: app_commands.Choice[str] | None = None,
                       country: str | None = None,
                       min_ovr: app_commands.Range[int, 1, 150] | None = None,
                       max_ovr: app_commands.Range[int, 1, 150] | None = None,
                       search: str | None = None):
        await interaction.response.defer(ephemeral=True)

        all_cards = list_all_cards()
        if not all_cards:
            await interaction.followup.send("No cards have been added yet.", ephemeral=True)
            return
        view = RarityListView(all_cards, interaction.user.id,
                              role=role.value if role else "ALL", sort=sort.value if sort else "ovr",
                              kind=cards.value if cards else "all", country=country,
                              min_ovr=min_ovr, max_ovr=max_ovr, search=search)
        view.message = await interaction.followup.send(
            embed=view.build_embed(), view=view, ephemeral=True, wait=True
        )

    # ── /bgmerge ─────────────────────────────────────────────────────
    @app_commands.command(
        name="bgmerge",
        description="Move a background's artwork onto another pathname, then retire the first one",
    )
    @app_commands.describe(
        keep="Pathname that survives (e.g. rcbase) — every card ends up using this name",
        replace_with="Pathname whose artwork takes over `keep`'s slot, then gets deleted (e.g. tester)",
        style="Card design for every card on this background (default: leave each card as it is)",
    )
    @app_commands.choices(style=[
        app_commands.Choice(name="Leave as it is", value="keep"),
        app_commands.Choice(name="New style (Style 2) - random stats just below OVR", value="style2"),
        app_commands.Choice(name="Old style (Classic)", value="classic"),
    ])
    @app_commands.autocomplete(keep=background_autocomplete, replace_with=background_autocomplete)
    @is_owner()
    async def bgmerge(self, interaction: discord.Interaction, keep: str, replace_with: str,
                      style: app_commands.Choice[str] | None = None):
        await interaction.response.defer()

        if keep.strip().lower() == replace_with.strip().lower():
            await interaction.followup.send("❌ `keep` and `replace_with` can't be the same pathname.")
            return

        keep_bg = get_background(keep)
        new_bg = get_background(replace_with)
        if keep_bg is None or new_bg is None:
            names = list_backgrounds()
            hint = ", ".join(names) if names else "(none added yet)"
            missing = keep if keep_bg is None else replace_with
            await interaction.followup.send(f"❌ Unknown background `{missing}`.\nAvailable: {hint}")
            return

        # Cards already on `keep` (will be redrawn with the new art) and cards
        # on `replace_with` (will be switched over to `keep`'s name).
        already_on_keep = cards_using_background(keep_bg["pathname"])

        # 1) Physically overwrite keep's template file with replace_with's artwork,
        #    so the `keep` pathname now points at the new design permanently.
        try:
            shutil.copyfile(new_bg["local_path"], keep_bg["local_path"])
        except OSError as e:
            await interaction.followup.send(f"❌ Could not copy artwork onto `{keep_bg['pathname']}`: `{e}`")
            return

        # 2) Point every card that was on replace_with at keep instead.
        moved_count = reassign_cards_background(new_bg["pathname"], keep_bg["pathname"])

        # 3) Retire replace_with — its art now lives under `keep`.
        delete_background(new_bg["pathname"])
        try:
            os.remove(new_bg["local_path"])
        except OSError:
            pass

        # 4) Redraw every card now sitting on `keep` so their generated PNG
        #    picks up the new artwork. Cards with a dead foreground link will
        #    fail silently here — that's a separate, pre-existing problem.
        affected = sorted(
            set(already_on_keep) | set(cards_using_background(keep_bg["pathname"]))
            | set(cards_on_background_any(keep_bg["pathname"]))
        )

        # 4a) Optional: switch every one of those cards to the chosen design.
        style_line = None
        style_value = style.value if style is not None else "keep"
        if style_value == "style2":
            from style2bulk_logic import apply_style2_bulk
            n_ok = 0
            for name in affected:
                try:
                    if apply_style2_bulk(name, bg=keep_bg["pathname"], fade_legs=True) is not None:
                        n_ok += 1
                except Exception:
                    pass
            style_line = f"🎨 {n_ok}/{len(affected)} card(s) switched to the new style (Style 2)."
        elif style_value == "classic":
            n_ok = sum(1 for name in affected if set_card_style(name, "classic"))
            style_line = f"🎨 {n_ok}/{len(affected)} card(s) switched back to the old style (Classic)."
        refreshed, skipped = [], []
        for name in affected:
            if await _regenerate_silently(name):
                refreshed.append(name)
            else:
                skipped.append(name)

        summary = [
            f"🔀 `{new_bg['pathname']}` merged into `{keep_bg['pathname']}` and removed.",
            f"📇 {moved_count} card(s) switched from `{new_bg['pathname']}` to `{keep_bg['pathname']}`.",
            f"🔄 Redrew {len(refreshed)}/{len(affected)} card(s) using `{keep_bg['pathname']}`.",
        ]
        if style_line:
            summary.insert(2, style_line)
        if skipped:
            summary.append(
                f"⚠️ Skipped {len(skipped)} (likely a dead `foregroundlink` — fix with `/editcard` then "
                f"it'll pick up the new background automatically): " + ", ".join(skipped)[:800]
            )

        text = "\n".join(summary)
        if len(text) > 1900:
            text = text[:1900] + "…"
        file = discord.File(io.BytesIO("\n".join(affected).encode() or b"(none)"), filename="affected_cards.txt")
        await interaction.followup.send(content=text, file=file)

    # ── /bgadder ─────────────────────────────────────────────────────
    @app_commands.command(name="bgadder", description="Add a new card background template")
    @app_commands.describe(
        link="Direct link to the background template image",
        pathname="Name to pick this background by in /cardmaker and /editcard",
    )
    @is_owner()
    async def bgadder(self, interaction: discord.Interaction, link: str, pathname: str):
        await interaction.response.defer()

        if background_exists(pathname):
            await interaction.followup.send(f"❌ A background named `{pathname}` already exists — pick a different name.")
            return

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(link, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                    resp.raise_for_status()
                    data = await resp.read()
        except Exception as e:
            await interaction.followup.send(f"❌ Couldn't download that link: `{e}`")
            return

        local_path = BACKGROUNDS_DIR / f"{pathname.strip().lower().replace(' ', '_')}.png"
        with open(local_path, "wb") as f:
            f.write(data)

        add_background(pathname, link, str(local_path), interaction.user.id)
        await interaction.followup.send(f"✅ Background **{pathname}** added. Pick it in `/cardmaker`'s `background` option.")

    # ── /panelmerge ──────────────────────────────────────────────────
    @app_commands.command(
        name="panelmerge",
        description="Move a panel's artwork onto another pathname, then retire the first one",
    )
    @app_commands.describe(
        keep="Pathname that survives (e.g. rcbase) — every card ends up using this name",
        replace_with="Pathname whose artwork takes over `keep`'s slot, then gets deleted (e.g. tester)",
    )
    @app_commands.autocomplete(keep=panel_autocomplete, replace_with=panel_autocomplete)
    @is_owner()
    async def panelmerge(self, interaction: discord.Interaction, keep: str, replace_with: str):
        await interaction.response.defer()

        if keep.strip().lower() == replace_with.strip().lower():
            await interaction.followup.send("❌ `keep` and `replace_with` can't be the same pathname.")
            return

        keep_panel = get_panel(keep)
        new_panel = get_panel(replace_with)
        if keep_panel is None or new_panel is None:
            names = list_panels()
            hint = ", ".join(names) if names else "(none added yet)"
            missing = keep if keep_panel is None else replace_with
            await interaction.followup.send(f"❌ Unknown panel `{missing}`.\nAvailable: {hint}")
            return

        # Cards already on `keep` (will be redrawn with the new art) and cards
        # on `replace_with` (will be switched over to `keep`'s name).
        already_on_keep = cards_using_panel(keep_panel["pathname"])

        # 1) Physically overwrite keep's panel file with replace_with's artwork,
        #    so the `keep` pathname now points at the new design permanently.
        try:
            shutil.copyfile(new_panel["local_path"], keep_panel["local_path"])
        except OSError as e:
            await interaction.followup.send(f"❌ Could not copy artwork onto `{keep_panel['pathname']}`: `{e}`")
            return

        # 2) Point every card that was on replace_with at keep instead.
        moved_count = reassign_cards_panel(new_panel["pathname"], keep_panel["pathname"])

        # 3) Retire replace_with — its art now lives under `keep`.
        remove_panel(new_panel["pathname"])
        try:
            os.remove(new_panel["local_path"])
        except OSError:
            pass

        # 4) Redraw every card now sitting on `keep` so their generated PNG
        #    picks up the new artwork. Cards with a dead foreground link will
        #    fail silently here — that's a separate, pre-existing problem.
        affected = sorted(set(already_on_keep) | set(cards_using_panel(keep_panel["pathname"])))
        refreshed, skipped = [], []
        for name in affected:
            if await _regenerate_silently(name):
                refreshed.append(name)
            else:
                skipped.append(name)

        summary = [
            f"🔀 `{new_panel['pathname']}` merged into `{keep_panel['pathname']}` and removed.",
            f"📇 {moved_count} card(s) switched from `{new_panel['pathname']}` to `{keep_panel['pathname']}`.",
            f"🔄 Redrew {len(refreshed)}/{len(affected)} card(s) using `{keep_panel['pathname']}`.",
        ]
        if skipped:
            summary.append(
                f"⚠️ Skipped {len(skipped)} (likely a dead `foregroundlink` — fix with `/editcard` then "
                f"it'll pick up the new panel automatically): " + ", ".join(skipped)[:800]
            )

        text = "\n".join(summary)
        if len(text) > 1900:
            text = text[:1900] + "…"
        file = discord.File(io.BytesIO("\n".join(affected).encode() or b"(none)"), filename="affected_cards.txt")
        await interaction.followup.send(content=text, file=file)

    # ── /paneladder ──────────────────────────────────────────────────
    @app_commands.command(
        name="paneladder",
        description="Add a new stats panel overlay image (always drawn in front of the foreground)",
    )
    @app_commands.describe(
        url="Direct link to the panel image (transparent PNG works best)",
        pathname="Name to pick this panel by in /editcard's `panel` option",
    )
    @is_owner()
    async def paneladder(self, interaction: discord.Interaction, url: str, pathname: str):
        await interaction.response.defer()

        if panel_exists(pathname):
            await interaction.followup.send(f"❌ A panel named `{pathname}` already exists — pick a different name.")
            return

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                    resp.raise_for_status()
                    data = await resp.read()
            # Decode it now so a link that isn't a real image fails here, not later on a card.
            Image.open(io.BytesIO(data)).convert("RGBA")
        except Exception as e:
            await interaction.followup.send(f"❌ Couldn't download that link as an image: `{e}`")
            return

        local_path = PANELS_DIR / f"{pathname.strip().lower().replace(' ', '_')}.png"
        with open(local_path, "wb") as f:
            f.write(data)

        add_panel(pathname, url, str(local_path), interaction.user.id)
        await interaction.followup.send(
            f"✅ Panel **{pathname}** added. Put it on a card with "
            f"`/editcard playername:<card> panel:{pathname}`, then nudge it with `/panelfixer`.\n"
            f"ℹ️ The panel always renders IN FRONT of the foreground — the foreground never "
            f"covers it, whatever position/size you set."
        )

    # ── /cardshape: one card's outline (playername) or the outline of ALL cards ───────
    @app_commands.command(name="cardshape", description="Change the outline shape of one card (pick playername) or of ALL cards")
    @app_commands.describe(shape="Shape. The 'ALL CARDS' ones need no playername and change every card",
                           playername="Card to change. Leave empty only with an 'ALL CARDS' shape")
    @app_commands.choices(shape=[app_commands.Choice(name="Normal (back to default)", value="normal")]
                          + [app_commands.Choice(name=label, value=key) for key, (label, _) in _CARD_SHAPES.items()]
                          + [app_commands.Choice(name="ALL CARDS: Shield", value="all_shield"),
                             app_commands.Choice(name="ALL CARDS: Rectangle", value="all_rect"),
                             app_commands.Choice(name="ALL CARDS: Full Size", value="all_full")])
    @app_commands.autocomplete(playername=playername_autocomplete)
    @admin_only()
    async def cardshape(self, interaction: discord.Interaction, shape: app_commands.Choice[str],
                        playername: str | None = None):
        if not shape.value.startswith("all_"):
            if interaction.user.id != OWNER_ID:
                await interaction.response.send_message("Only the bot owner can change card shapes.", ephemeral=True)
                return
            if not playername:
                await interaction.response.send_message("Pick a **playername** for this shape.", ephemeral=True)
                return
            card = get_card(playername)
            if card is None:
                await interaction.response.send_message(f"No card named `{playername}`. Pick one from the list.",
                                                        ephemeral=True)
                return
            await interaction.response.defer()
            from card_db import set_card_shape_of
            set_card_shape_of(card["playername"], None if shape.value == "normal" else shape.value)
            await _regenerate_and_send(interaction, card["playername"], f"✅ Shape: {shape.name}")
            return
        shape = app_commands.Choice(name=shape.name.replace("ALL CARDS: ", ""), value=shape.value[4:])
        if interaction.user.id != OWNER_ID:
            await interaction.response.send_message("Only the bot owner can change the card shape.", ephemeral=True)
            return
        if getattr(self, "_shape_busy", False):
            await interaction.response.send_message("Cards are already being redrawn. Wait for it to finish.", ephemeral=True)
            return
        import card_style2
        involves_full = "full" in (card_style2.CARD_SHAPE, shape.value)   # Full Size changes EVERY card
        await asyncio.to_thread(card_style2.set_card_shape, shape.value)
        names = [c["playername"] for c in list_all_cards()
                 if involves_full or str(c["card_style"] if "card_style" in c.keys() else "").lower() == "style2"]
        await interaction.response.send_message(
            f"Card shape: **{shape.name}**. Redrawing **{len(names)}** cards in the background "
            "(about 1-2 seconds each). I'll post here when it's done.", ephemeral=True)
        self._shape_busy = True

        async def redraw():
            ok = 0
            try:
                for n in names:
                    if await _regenerate_silently(n):
                        ok += 1
                    await asyncio.sleep(0.2)        # leave room for matches and commands
            finally:
                self._shape_busy = False
            try:
                await interaction.followup.send(f"Done: {ok}/{len(names)} cards redrawn as **{shape.name}**.", ephemeral=True)
            except discord.HTTPException:
                pass
        asyncio.create_task(redraw())

    # ── /eoae (END OF AN ERA card) ──────────────────────────────────
    @app_commands.command(name="eoae", description="Make a card an END OF AN ERA card (retired player): years, jersey, ribbon")
    @app_commands.describe(
        playername="Card to change",
        start="First year of the career, e.g. 2012",
        end="Last year, e.g. 2026",
        jersey="Jersey number shown big behind the player (empty = none)",
        ribbon="Ribbon text (empty = END OF AN ERA)",
    )
    @app_commands.autocomplete(playername=playername_autocomplete)
    @is_owner()
    async def eoae(self, interaction: discord.Interaction, playername: str,
                   start: app_commands.Range[int, 1900, 2100] | None = None,
                   end: app_commands.Range[int, 1900, 2100] | None = None,
                   jersey: app_commands.Range[str, 0, 3] | None = None,
                   ribbon: app_commands.Range[str, 0, 30] | None = None):
        await interaction.response.defer()
        from card_db import set_eoae
        card = get_card(playername)
        if card is None:
            await interaction.followup.send(f"❌ No card named `{playername}`. Pick one from the list.")
            return
        if start and end and end < start:
            await interaction.followup.send("❌ The last year can't be before the first year.")
            return
        set_eoae(card["playername"], start, end, jersey, ribbon)
        ok = await _regenerate_silently(card["playername"])
        card = get_card(card["playername"])
        years = f"{card['eoae_start'] or '?'} - {card['eoae_end'] or '?'}" if "eoae_start" in card.keys() else ""
        msg = (f"✅ **{card['playername']}** is now an END OF AN ERA card ({years}"
               + (f", jersey {card['eoae_jersey']}" if card["eoae_jersey"] else "") + ").")
        if not ok:
            msg += " The image will refresh on the next edit (the background or foreground could not be loaded)."
        file = None
        if ok and card["image_path"] and os.path.exists(card["image_path"]):
            file = discord.File(card["image_path"], filename="eoae_card.png")
        await interaction.followup.send(msg, file=file) if file else await interaction.followup.send(msg)

    # ── /showcase ────────────────────────────────────────────────────
    @app_commands.command(
        name="showcase",
        description="Put your own 16:9 artwork in a box on a card (Showcase look), or turn it off",
    )
    @app_commands.describe(
        playername="The card",
        artwork="Your edited artwork, 16:9 works best (e.g. 1920x1080). Not needed to turn it off/on again",
        active="True = Showcase on (default) · False = back to the normal card (artwork is kept)",
    )
    @app_commands.autocomplete(playername=playername_autocomplete)
    @is_owner()
    async def showcase(self, interaction: discord.Interaction, playername: str,
                       artwork: discord.Attachment | None = None, active: bool = True):
        await interaction.response.defer()
        import card_showcase
        card = get_card(playername)
        if card is None:
            await interaction.followup.send(f"❌ No card named `{playername}`. Pick one from the list.")
            return
        name = card["playername"]
        if artwork is not None:
            if artwork.size > 10 * 1024 * 1024:
                await interaction.followup.send("❌ That file is too big (max 10 MB).")
                return
            try:
                data = await artwork.read()
                await asyncio.to_thread(card_showcase.save_art, name, data)
            except Exception as e:
                await interaction.followup.send(f"❌ Couldn't use that file as artwork: `{e}`")
                return
        if active:
            if not card_showcase.art_path(name).exists():
                await interaction.followup.send(f"❌ **{name}** has no artwork yet. Add one with `artwork:`.")
                return
            set_card_style(name, "style2")
            set_style2_options(name, theme="showcase")
        else:
            cur = str(card["s2_theme"] or "").lower() if "s2_theme" in card.keys() else ""
            if cur == "showcase":
                set_style2_options(name, theme=None)
        ok = await _regenerate_silently(name)
        card = get_card(name)
        msg = (f"✅ **{name}** is now a Showcase card." if active
               else f"✅ Showcase is off for **{name}**, it is back to the normal card (the artwork is kept).")
        if not ok:
            msg += " The image will refresh on the next edit (the background or foreground could not be loaded)."
        file = None
        if ok and card["image_path"] and os.path.exists(card["image_path"]):
            file = discord.File(card["image_path"], filename="showcase_card.png")
        await interaction.followup.send(msg, file=file) if file else await interaction.followup.send(msg)

    # ── /signatureadd  /signatureremove ─────────────────────────────
    @app_commands.command(
        name="signatureadd",
        description="Add (or replace) the autograph PNG of a player for Signature Edition cards",
    )
    @app_commands.describe(
        playername="Card to add the signature to",
        image="Signature PNG (transparent works best; a white background is removed automatically)",
        make_signature_card="Also switch this card to the Signature Edition theme now",
    )
    @app_commands.autocomplete(playername=playername_autocomplete)
    @is_owner()
    async def signatureadd(self, interaction: discord.Interaction, playername: str,
                           image: discord.Attachment, make_signature_card: bool = True):
        await interaction.response.defer()
        import card_signature
        card = get_card(playername)
        if card is None:
            await interaction.followup.send(f"❌ No card named `{playername}`. Pick one from the list.")
            return
        if image.size > 8 * 1024 * 1024:
            await interaction.followup.send("❌ That file is too big (max 8 MB).")
            return
        try:
            data = await image.read()
            await asyncio.to_thread(card_signature.save_signature, card["playername"], data)
        except Exception as e:
            await interaction.followup.send(f"❌ Couldn't use that file as a signature: `{e}`")
            return
        if make_signature_card:
            set_card_style(card["playername"], "style2")
            set_style2_options(card["playername"], theme="signature")
        ok = await _regenerate_silently(card["playername"])
        card = get_card(card["playername"])
        is_sig = str(card["s2_theme"] or "").lower() == "signature" if "s2_theme" in card.keys() else False
        msg = f"✅ Signature saved for **{card['playername']}**."
        if is_sig:
            msg += " The card is a Signature Edition card." + ("" if ok else " (image will refresh on the next edit)")
        else:
            msg += " Turn it into a Signature Edition card with `/editcard theme:Signature Edition`."
        file = None
        if ok and card["image_path"] and os.path.exists(card["image_path"]):
            file = discord.File(card["image_path"], filename="signature_card.png")
        await interaction.followup.send(msg, file=file) if file else await interaction.followup.send(msg)

    @app_commands.command(name="signatureremove", description="Remove the autograph PNG of a player")
    @app_commands.describe(playername="Card to remove the signature from")
    @app_commands.autocomplete(playername=playername_autocomplete)
    @is_owner()
    async def signatureremove(self, interaction: discord.Interaction, playername: str):
        await interaction.response.defer()
        import card_signature
        card = get_card(playername)
        if card is None:
            await interaction.followup.send(f"❌ No card named `{playername}`.")
            return
        removed = await asyncio.to_thread(card_signature.remove_signature, card["playername"])
        if not removed:
            await interaction.followup.send(f"❌ **{card['playername']}** has no signature file.")
            return
        await _regenerate_silently(card["playername"])
        await interaction.followup.send(
            f"🗑️ Signature removed for **{card['playername']}**. A Signature Edition card now shows "
            f"the player's name in its place (change the theme with `/editcard theme:Normal`).")

    # ── /panelremover ────────────────────────────────────────────────
    @app_commands.command(name="panelremover", description="Remove a stats panel overlay from the panel list")
    @app_commands.describe(pathname="Which panel to remove")
    @app_commands.autocomplete(pathname=panel_autocomplete)
    @is_owner()
    async def panelremover(self, interaction: discord.Interaction, pathname: str):
        await interaction.response.defer()

        removed = remove_panel(pathname)
        if removed is None:
            names = list_panels()
            hint = ", ".join(names) if names else "(none added yet)"
            await interaction.followup.send(f"❌ No panel found named `{pathname}`.\nAvailable: {hint}")
            return

        # Best-effort cleanup of the local file — the DB rows are already
        # gone either way, so a missing/locked file here is not an error.
        try:
            os.remove(removed["local_path"])
        except OSError:
            pass

        await interaction.followup.send(
            f"🗑️ Removed panel **{removed['pathname']}**. "
            f"Any cards that had it set now render without a panel overlay."
        )

    # ── /foregroundsaveall ───────────────────────────────────────────
    @app_commands.command(
        name="foregroundsaveall",
        description="Save every card's foreground image permanently (use once for older cards)",
    )
    @is_owner()
    async def foregroundsaveall(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        new, have, failed = await cache_all_foregrounds(list_all_cards())
        msg = f"✅ Saved **{new}** new foreground(s). **{have}** were already saved."
        if failed:
            msg += (f"\n⚠️ {len(failed)} have a dead link and could not be saved — fix them with "
                    f"`/editcard`: " + ", ".join(f"`{n}`" for n in failed[:40]))
        try:
            await interaction.followup.send(msg, ephemeral=True)
        except discord.NotFound:
            pass

    # ── /foregroundfix ───────────────────────────────────────────────
    @app_commands.command(name="foregroundfix", description="Nudge position and/or resize a card's foreground cutout")
    @app_commands.describe(
        playername="Which card to adjust",
        foregroundup="Pixels to move the cutout up",
        foregrounddown="Pixels to move the cutout down",
        foregroundleft="Pixels to move the cutout left",
        foregroundright="Pixels to move the cutout right",
        foregroundsizebig="Percent to make the cutout bigger, e.g. 10 = +10% size",
        foregroundsizesmall="Percent to make the cutout smaller, e.g. 10 = -10% size",
    )
    @app_commands.autocomplete(playername=playername_autocomplete)
    @is_owner()
    async def foregroundfix(
        self,
        interaction: discord.Interaction,
        playername: str,
        foregroundup: app_commands.Range[int, 0, 2000] = 0,
        foregrounddown: app_commands.Range[int, 0, 2000] = 0,
        foregroundleft: app_commands.Range[int, 0, 2000] = 0,
        foregroundright: app_commands.Range[int, 0, 2000] = 0,
        foregroundsizebig: app_commands.Range[int, 0, 500] = 0,
        foregroundsizesmall: app_commands.Range[int, 0, 90] = 0,
    ):
        await interaction.response.defer()

        card = get_card(playername)
        if card is None:
            names = list_playernames()
            hint = ", ".join(names) if names else "(no cards yet)"
            await interaction.followup.send(f"❌ No card found for **{playername}**.\nExisting cards: {hint}")
            return

        import card_style2
        if card_style2.CARD_SHAPE == "full":
            # Full Size cards keep their own position/size (the shield values stay untouched)
            keys = card.keys()
            fx = (card["full_dx"] if "full_dx" in keys else 0) or 0
            fy = (card["full_dy"] if "full_dy" in keys else 0) or 0
            fs = (card["full_scale"] if "full_scale" in keys else 100) or 100
            new_offset_x = fx - foregroundleft + foregroundright
            new_offset_y = fy - foregroundup + foregrounddown
            new_scale_pct = max(MIN_SCALE_PCT, min(MAX_SCALE_PCT, fs + foregroundsizebig - foregroundsizesmall))
            update_card_full_offset(playername, new_offset_x, new_offset_y, new_scale_pct)
        else:
            new_offset_x = card["offset_x"] - foregroundleft + foregroundright
            new_offset_y = card["offset_y"] - foregroundup + foregrounddown
            new_scale_pct = card["scale_pct"] + foregroundsizebig - foregroundsizesmall
            new_scale_pct = max(MIN_SCALE_PCT, min(MAX_SCALE_PCT, new_scale_pct))
            update_card_offset(playername, new_offset_x, new_offset_y, new_scale_pct)

        try:
            await _regenerate_and_send(
                interaction, playername,
                f"🔧 Adjusted (offset x={new_offset_x}, y={new_offset_y}, size={new_scale_pct}%)",
            )
        except Exception as e:
            await interaction.followup.send(f"⚠️ Offset/size saved, but image regeneration failed: `{e}`")

    # ── /playstyle add  /playstyle remove ────────────────────────────
    # The old link-logo commands (/logoadderofplaystyle, /playstylelogoremover, /setplaystylelogo)
    # are gone: every playstyle now has its own built-in badge in 3 levels (playstyle_badges.py).
    playstyle = app_commands.Group(
        name="playstyle", description="Put playstyles (with a level) on a player card",
        guild_only=True, default_permissions=discord.Permissions(use_external_apps=True),
    )
    app_commands.guilds(ADMIN_GUILD_ID)(playstyle)   # only exists in your server (set on the GROUP, not the subcommands)

    @playstyle.command(name="add", description="Put 1 or 2 playstyles on a card, each with a level (Silver / Gold / Golden Pink)")
    @app_commands.describe(
        playername="Card to change",
        key1="Playstyle for slot 1",
        level1="Level of playstyle 1",
        key2="Playstyle for slot 2 (optional)",
        level2="Level of playstyle 2 (optional, default Gold)",
    )
    @app_commands.choices(level1=LEVEL_CHOICES, level2=LEVEL_CHOICES)
    @app_commands.autocomplete(playername=playername_autocomplete, key1=narrative_autocomplete,
                               key2=narrative_autocomplete)
    @app_commands.check(lambda i: _can_make_cards(i.user))
    async def playstyle_add(self, interaction: discord.Interaction, playername: str,
                            key1: str, level1: app_commands.Choice[int],
                            key2: str | None = None,
                            level2: app_commands.Choice[int] | None = None):
        await interaction.response.defer()
        from types import SimpleNamespace
        picks = []
        for typed in (key1, key2):
            if typed is None:
                picks.append(None)
                continue
            canon = _canon_narrative(typed)
            if canon in (None, "NONE"):
                await interaction.followup.send(f"❌ Unknown playstyle `{typed}`. Pick one from the list.")
                return
            picks.append(SimpleNamespace(value=canon))
        key1, key2 = picks
        card = get_card(playername)
        if card is None:
            await interaction.followup.send(f"❌ No card named `{playername}`. Pick one from the list.")
            return
        if key2 is not None and key2.value == key1.value:
            await interaction.followup.send("❌ Slot 1 and slot 2 can't be the same playstyle.")
            return
        if key2 is None and level2 is not None:
            await interaction.followup.send("❌ Pick `key2` too, or leave `level2` empty.")
            return
        name = card["playername"]
        kwargs = {"playstyle1": key1.value, "level1": level1.value}
        if key2 is not None:
            kwargs.update(playstyle2=key2.value, level2=(level2.value if level2 else 2))
        else:
            # slot 2 stays as it is, but it may not repeat slot 1
            old2 = card["playstyle2"] if "playstyle2" in card.keys() else None
            if old2 and str(old2).strip().lower() == key1.value.lower():
                kwargs.update(playstyle2=None)
        set_playstyles(name, **kwargs)
        await self._send_playstyle_card(interaction, name)

    @playstyle.command(name="remove", description="Remove a playstyle from a card")
    @app_commands.describe(playername="Card to change", slot="Which playstyle to remove")
    @app_commands.choices(slot=[
        app_commands.Choice(name="Slot 1", value="1"),
        app_commands.Choice(name="Slot 2", value="2"),
        app_commands.Choice(name="Both", value="both"),
    ])
    @app_commands.autocomplete(playername=playername_autocomplete)
    @app_commands.check(lambda i: _can_make_cards(i.user))
    async def playstyle_remove(self, interaction: discord.Interaction, playername: str,
                               slot: app_commands.Choice[str]):
        await interaction.response.defer()
        card = get_card(playername)
        if card is None:
            await interaction.followup.send(f"❌ No card named `{playername}`.")
            return
        kwargs = {}
        if slot.value in ("1", "both"):
            kwargs["playstyle1"] = None
        if slot.value in ("2", "both"):
            kwargs["playstyle2"] = None
        set_playstyles(card["playername"], **kwargs)
        await self._send_playstyle_card(interaction, card["playername"])

    async def _send_playstyle_card(self, interaction: discord.Interaction, name: str) -> None:
        """Redraw the card and show what it carries now."""
        card = get_card(name)
        lines = []
        for slot in (1, 2):
            ps = card[f"playstyle{slot}"] if f"playstyle{slot}" in card.keys() else None
            if ps:
                lv = card[f"playstyle{slot}_level"] if f"playstyle{slot}_level" in card.keys() else None
                lines.append(f"Slot {slot}: **{ps}** · {LEVEL_LABELS.get(lv if lv in (1, 2, 3) else 2)}")
            else:
                lines.append(f"Slot {slot}: (empty)")
        ok = await _regenerate_silently(name)
        msg = f"✅ **{name}**\n" + "\n".join(lines)
        card = get_card(name)
        if ok and card["image_path"] and os.path.exists(card["image_path"]):
            try:
                await interaction.followup.send(msg, file=discord.File(card["image_path"], filename="card.png"))
            except discord.NotFound:
                pass
        else:
            await interaction.followup.send(msg + "\n⚠️ Saved, but the card image could not be redrawn now.")

    # ── /logofixer ───────────────────────────────────────────────────
    @app_commands.command(name="logofixer", description="Move and/or resize a card's playstyle logos")
    @app_commands.describe(
        playername="Which card to adjust",
        target="Adjust both logos together, or just logo 1 / logo 2 (default: both)",
        logoup="Pixels to move the logo up",
        logodown="Pixels to move the logo down",
        logoleft="Pixels to move the logo left",
        logoright="Pixels to move the logo right",
        logosizebig="Percent to make the logo bigger, e.g. 10 = +10% size",
        logosizesmall="Percent to make the logo smaller, e.g. 10 = -10% size",
    )
    @app_commands.choices(target=TARGET_CHOICES)
    @app_commands.autocomplete(playername=playername_autocomplete)
    @is_owner()
    async def logofixer(
        self,
        interaction: discord.Interaction,
        playername: str,
        target: str = "both",
        logoup: app_commands.Range[int, 0, 2000] = 0,
        logodown: app_commands.Range[int, 0, 2000] = 0,
        logoleft: app_commands.Range[int, 0, 2000] = 0,
        logoright: app_commands.Range[int, 0, 2000] = 0,
        logosizebig: app_commands.Range[int, 0, 500] = 0,
        logosizesmall: app_commands.Range[int, 0, 90] = 0,
    ):
        await interaction.response.defer()

        card = get_card(playername)
        if card is None:
            names = list_playernames()
            hint = ", ".join(names) if names else "(no cards yet)"
            await interaction.followup.send(f"❌ No card found for **{playername}**.\nExisting cards: {hint}")
            return

        slots = (1, 2) if target == "both" else (int(target),)
        slots = [s for s in slots if card[f"playstyle{s}"]]
        if not slots:
            await interaction.followup.send(
                f"❌ **{card['playername']}** has no logo in that slot — set one with `/setplaystylelogo` first."
            )
            return

        summary = []
        for s in slots:
            new_dx = card[f"logo{s}_dx"] - logoleft + logoright
            new_dy = card[f"logo{s}_dy"] - logoup + logodown
            new_scale = card[f"logo{s}_scale"] + logosizebig - logosizesmall
            new_scale = max(MIN_SCALE_PCT, min(MAX_SCALE_PCT, new_scale))
            update_logo_layout(playername, s, new_dx, new_dy, new_scale)
            summary.append(f"logo {s}: x={new_dx}, y={new_dy}, size={new_scale}%")

        try:
            await _regenerate_and_send(interaction, playername, "🔧 Logo adjusted (" + "; ".join(summary) + ")")
        except Exception as e:
            await interaction.followup.send(f"⚠️ Logo position/size saved, but image regeneration failed: `{e}`")

    # ── /countrylogoadder ────────────────────────────────────────────
    @app_commands.command(
        name="countrylogoadder",
        description="Add a country logo - it shows just above the country name on every card of that country",
    )
    @app_commands.describe(
        country="Which country this logo is for",
        url="Direct link to the logo image (transparent PNG works best)",
    )
    @app_commands.autocomplete(country=country_autocomplete)
    @is_owner()
    async def countrylogoadder(self, interaction: discord.Interaction, country: str, url: str):
        await interaction.response.defer()

        resolved = resolve_country(country)
        if resolved is None:
            await interaction.followup.send(
                f"❌ Unknown country `{country}` — pick one from the autocomplete list."
            )
            return
        country_name, _emoji = resolved

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                    resp.raise_for_status()
                    data = await resp.read()
            if len(data) > 15_000_000:
                raise ValueError("image is bigger than 15 MB")
            # Decode it now so a link that isn't a real image fails here, not later on a card.
            logo = Image.open(io.BytesIO(data)).convert("RGBA")
        except Exception as e:
            await interaction.followup.send(f"❌ Couldn't download that link as an image: `{e}`")
            return

        # country_name comes from the fixed country list, so this file name is always safe.
        local_path = COUNTRY_LOGOS_DIR / f"{country_name.strip().lower().replace(' ', '_')}.png"
        logo.save(local_path, format="PNG")
        replaced = add_country_logo(country_name, url, str(local_path), interaction.user.id)

        verb = "replaced" if replaced else "added"
        await interaction.followup.send(
            f"✅ Country logo for **{country_name}** {verb}. It now shows above the country name on every "
            f"{country_name} card (cards update the next time they are generated — e.g. with "
            f"`/countrylogofixer` or `/editcard`). Fine-tune one card with `/countrylogofixer`."
        )

    # ── /countrylogofixer ────────────────────────────────────────────
    @app_commands.command(name="countrylogofixer", description="Move and/or resize a card's country logo")
    @app_commands.describe(
        playername="Which card to adjust",
        logoup="Pixels to move the country logo up",
        logodown="Pixels to move the country logo down",
        logoleft="Pixels to move the country logo left",
        logoright="Pixels to move the country logo right",
        logosizebig="Percent to make the logo bigger, e.g. 10 = +10% size",
        logosizesmall="Percent to make the logo smaller, e.g. 10 = -10% size",
    )
    @app_commands.autocomplete(playername=playername_autocomplete)
    @is_owner()
    async def countrylogofixer(
        self,
        interaction: discord.Interaction,
        playername: str,
        logoup: app_commands.Range[int, 0, 2000] = 0,
        logodown: app_commands.Range[int, 0, 2000] = 0,
        logoleft: app_commands.Range[int, 0, 2000] = 0,
        logoright: app_commands.Range[int, 0, 2000] = 0,
        logosizebig: app_commands.Range[int, 0, 500] = 0,
        logosizesmall: app_commands.Range[int, 0, 90] = 0,
    ):
        await interaction.response.defer()

        card = get_card(playername)
        if card is None:
            names = list_playernames()
            hint = ", ".join(names) if names else "(no cards yet)"
            await interaction.followup.send(f"❌ No card found for **{playername}**.\nExisting cards: {hint}")
            return

        if get_country_logo(card["country"]) is None:
            have = list_country_logos()
            hint = ", ".join(have) if have else "(none added yet)"
            await interaction.followup.send(
                f"❌ There is no logo for **{card['country']}** yet — add one with "
                f"`/countrylogoadder country:{card['country']}` first.\nCountries with a logo: {hint}"
            )
            return

        new_dx = card["countrylogo_dx"] - logoleft + logoright
        new_dy = card["countrylogo_dy"] - logoup + logodown
        new_scale = card["countrylogo_scale"] + logosizebig - logosizesmall
        new_scale = max(MIN_SCALE_PCT, min(MAX_SCALE_PCT, new_scale))

        update_country_logo_layout(playername, new_dx, new_dy, new_scale)

        try:
            await _regenerate_and_send(
                interaction, playername,
                f"🔧 Country logo adjusted (x={new_dx}, y={new_dy}, size={new_scale}%)",
            )
        except Exception as e:
            await interaction.followup.send(f"⚠️ Country logo position/size saved, but image regeneration failed: `{e}`")

    # ── /playtypefixer ───────────────────────────────────────────────
    @app_commands.command(
        name="playtypefixer",
        description="Move and/or resize the batting-hand text (RIGHT / LEFT HAND BAT) on a card",
    )
    @app_commands.describe(
        playername="Which card to adjust",
        playtypeup="Pixels to move the text up",
        playtypedown="Pixels to move the text down",
        playtypeleft="Pixels to move the text left",
        playtyperight="Pixels to move the text right",
        playtypesizebig="Make the text bigger, e.g. 4 = +4px",
        playtypesizesmall="Make the text smaller, e.g. 4 = -4px",
    )
    @app_commands.autocomplete(playername=playername_autocomplete)
    @is_owner()
    async def playtypefixer(
        self,
        interaction: discord.Interaction,
        playername: str,
        playtypeup: app_commands.Range[int, 0, 500] = 0,
        playtypedown: app_commands.Range[int, 0, 500] = 0,
        playtypeleft: app_commands.Range[int, 0, 500] = 0,
        playtyperight: app_commands.Range[int, 0, 500] = 0,
        playtypesizebig: app_commands.Range[int, 0, 60] = 0,
        playtypesizesmall: app_commands.Range[int, 0, 15] = 0,
    ):
        await interaction.response.defer()

        card = get_card(playername)
        if card is None:
            names = list_playernames()
            hint = ", ".join(names) if names else "(no cards yet)"
            await interaction.followup.send(f"❌ No card found for **{playername}**.\nExisting cards: {hint}")
            return

        if not card["batting_hand"]:
            await interaction.followup.send(
                f"❌ **{card['playername']}** has no batting hand set, so there is no text to move — "
                f"set one with `/editcard playername:{card['playername']} battinghand:<Right/Left>`."
            )
            return

        new_dx = card["hand_dx"] - playtypeleft + playtyperight
        new_dy = card["hand_dy"] - playtypeup + playtypedown
        new_size = max(8, min(80, card["hand_size"] + playtypesizebig - playtypesizesmall))

        update_card_layout(playername, hand_dx=new_dx, hand_dy=new_dy, hand_size=new_size)

        try:
            await _regenerate_and_send(
                interaction, playername,
                f"🔧 Play type text adjusted (x={new_dx}, y={new_dy}, size={new_size}px)",
            )
        except Exception as e:
            await interaction.followup.send(f"⚠️ Play type position/size saved, but image regeneration failed: `{e}`")

    # ── /panelfixer ──────────────────────────────────────────────────
    @app_commands.command(name="panelfixer", description="Move and/or resize a card's stats panel overlay")
    @app_commands.describe(
        playername="Which card to adjust",
        panelup="Pixels to move the panel up",
        paneldown="Pixels to move the panel down",
        panelleft="Pixels to move the panel left",
        panelright="Pixels to move the panel right",
        panelsizebig="Percent to make the panel bigger, e.g. 10 = +10% size",
        panelsizesmall="Percent to make the panel smaller, e.g. 10 = -10% size",
    )
    @app_commands.autocomplete(playername=playername_autocomplete)
    @is_owner()
    async def panelfixer(
        self,
        interaction: discord.Interaction,
        playername: str,
        panelup: app_commands.Range[int, 0, 2000] = 0,
        paneldown: app_commands.Range[int, 0, 2000] = 0,
        panelleft: app_commands.Range[int, 0, 2000] = 0,
        panelright: app_commands.Range[int, 0, 2000] = 0,
        panelsizebig: app_commands.Range[int, 0, 500] = 0,
        panelsizesmall: app_commands.Range[int, 0, 90] = 0,
    ):
        await interaction.response.defer()

        card = get_card(playername)
        if card is None:
            names = list_playernames()
            hint = ", ".join(names) if names else "(no cards yet)"
            await interaction.followup.send(f"❌ No card found for **{playername}**.\nExisting cards: {hint}")
            return

        if not card["panel_image"]:
            await interaction.followup.send(
                f"❌ **{card['playername']}** has no panel set yet — pick one first with "
                f"`/editcard playername:{card['playername']} panel:<name>`."
            )
            return

        new_dx = card["panelimg_dx"] - panelleft + panelright
        new_dy = card["panelimg_dy"] - panelup + paneldown
        new_scale = card["panelimg_scale"] + panelsizebig - panelsizesmall
        new_scale = max(MIN_SCALE_PCT, min(MAX_SCALE_PCT, new_scale))

        update_panel_layout(playername, new_dx, new_dy, new_scale)

        try:
            await _regenerate_and_send(
                interaction, playername,
                f"🔧 Panel adjusted (x={new_dx}, y={new_dy}, size={new_scale}%)",
            )
        except Exception as e:
            await interaction.followup.send(f"⚠️ Panel position/size saved, but image regeneration failed: `{e}`")

    # ── /cardlayout ──────────────────────────────────────────────────
    @app_commands.command(
        name="cardlayout",
        description="Move/resize the name, OVR, stats, or country text on a card",
    )
    @app_commands.describe(
        playername="Which card to adjust",
        nameup="Move the display name up (px)",
        namedown="Move the display name down (px)",
        nameleft="Move the display name left (px)",
        nameright="Move the display name right (px)",
        namesizebig="Make the display name bigger, e.g. 10 = +10px",
        namesizesmall="Make the display name smaller, e.g. 10 = -10px",
        ovrup="Move the OVR number + role word up (px)",
        ovrdown="Move the OVR number + role word down (px)",
        ovrsizebig="Make the OVR number bigger, e.g. 10 = +10px",
        ovrsizesmall="Make the OVR number smaller, e.g. 10 = -10px",
        statsup="Move the BAT/BOWL hexagon numbers up (px)",
        statsdown="Move the BAT/BOWL hexagon numbers down (px)",
        statsleft="Move the BAT/BOWL hexagon numbers left (px)",
        statsright="Move the BAT/BOWL hexagon numbers right (px)",
        statssizebig="Make the BAT/BOWL numbers bigger, e.g. 10 = +10px",
        statssizesmall="Make the BAT/BOWL numbers smaller, e.g. 10 = -10px",
        countryup="Move the country text up (px)",
        countrydown="Move the country text down (px)",
        roleup="Move the batting role word (BATTER/BOWLER...) up (px)",
        roledown="Move the batting role word down (px)",
        handup="Move the batting-hand text (RIGHT/LEFT HAND BAT) up (px)",
        handdown="Move the batting-hand text down (px)",
    )
    @app_commands.autocomplete(playername=playername_autocomplete)
    @is_owner()
    async def cardlayout(
        self,
        interaction: discord.Interaction,
        playername: str,
        nameup: app_commands.Range[int, 0, 2000] = 0,
        namedown: app_commands.Range[int, 0, 2000] = 0,
        nameleft: app_commands.Range[int, 0, 2000] = 0,
        nameright: app_commands.Range[int, 0, 2000] = 0,
        namesizebig: app_commands.Range[int, 0, 300] = 0,
        namesizesmall: app_commands.Range[int, 0, 110] = 0,
        ovrup: app_commands.Range[int, 0, 2000] = 0,
        ovrdown: app_commands.Range[int, 0, 2000] = 0,
        ovrsizebig: app_commands.Range[int, 0, 300] = 0,
        ovrsizesmall: app_commands.Range[int, 0, 40] = 0,
        statsup: app_commands.Range[int, 0, 2000] = 0,
        statsdown: app_commands.Range[int, 0, 2000] = 0,
        statsleft: app_commands.Range[int, 0, 2000] = 0,
        statsright: app_commands.Range[int, 0, 2000] = 0,
        statssizebig: app_commands.Range[int, 0, 300] = 0,
        statssizesmall: app_commands.Range[int, 0, 60] = 0,
        countryup: app_commands.Range[int, 0, 500] = 0,
        countrydown: app_commands.Range[int, 0, 500] = 0,
        roleup: app_commands.Range[int, 0, 500] = 0,
        roledown: app_commands.Range[int, 0, 500] = 0,
        handup: app_commands.Range[int, 0, 500] = 0,
        handdown: app_commands.Range[int, 0, 500] = 0,
    ):
        await interaction.response.defer()

        card = get_card(playername)
        if card is None:
            names = list_playernames()
            hint = ", ".join(names) if names else "(no cards yet)"
            await interaction.followup.send(f"❌ No card found for **{playername}**.\nExisting cards: {hint}")
            return

        new_name_dx = card["name_dx"] - nameleft + nameright
        new_name_dy = card["name_dy"] - nameup + namedown
        new_name_size = max(20, card["name_size"] + namesizebig - namesizesmall)

        new_ovr_dx = card["ovr_dx"]
        new_ovr_dy = card["ovr_dy"] - ovrup + ovrdown
        new_ovr_size = max(10, card["ovr_size"] + ovrsizebig - ovrsizesmall)

        new_stats_dx = card["stats_dx"] - statsleft + statsright
        new_stats_dy = card["stats_dy"] - statsup + statsdown
        new_stats_size = max(15, card["stats_size"] + statssizebig - statssizesmall)

        new_country_dy = card["country_dy"] - countryup + countrydown

        new_role_dy = card["role_dy"] - roleup + roledown
        new_hand_dy = card["hand_dy"] - handup + handdown

        update_card_layout(
            playername,
            name_dx=new_name_dx, name_dy=new_name_dy, name_size=new_name_size,
            ovr_dx=new_ovr_dx, ovr_dy=new_ovr_dy, ovr_size=new_ovr_size,
            stats_dx=new_stats_dx, stats_dy=new_stats_dy, stats_size=new_stats_size,
            country_dy=new_country_dy,
            role_dy=new_role_dy, hand_dy=new_hand_dy,
        )

        try:
            await _regenerate_and_send(
                interaction, playername,
                f"🔧 Layout adjusted (name size={new_name_size}, ovr size={new_ovr_size}, "
                f"stats size={new_stats_size})",
            )
        except Exception as e:
            await interaction.followup.send(f"⚠️ Layout saved, but image regeneration failed: `{e}`")

    # ── /refreshcards ────────────────────────────────────────────────
    # After the card design changes (new font, new element, new panel...) the old
    # PNGs on disk are still the old look. Run this ONCE and every card is redrawn.
    # Optional `panel`: also put that stats-panel overlay on every card first.
    async def _ps_auto(self, interaction: discord.Interaction, current: str):
        cur = (current or "").lower()
        return [app_commands.Choice(name=n, value=n) for n in NARRATIVE_NAMES if cur in n.lower()][:25]

    @app_commands.command(name="playstylehide",
                          description="Owner: hide or show a playstyle on card pictures (it still works in matches)")
    @app_commands.describe(playstyle="Playstyle name", show="False = hide it on cards, True = show it again")
    @app_commands.autocomplete(playstyle=_ps_auto)
    async def playstylehide(self, interaction: discord.Interaction, playstyle: str, show: bool = False):
        if interaction.user.id != OWNER_ID:
            await interaction.response.send_message("Only the bot owner can do this.", ephemeral=True)
            return
        import hidden_playstyles
        match = next((n for n in NARRATIVE_NAMES if n.lower() == playstyle.strip().lower()), None)
        if match is None:
            await interaction.response.send_message(f"No playstyle called `{playstyle}`. Pick one from the list.",
                                                    ephemeral=True)
            return
        now = await asyncio.to_thread(hidden_playstyles.set_hidden, match, not show)
        await interaction.response.send_message(
            f"**{match}** is now {'shown' if show else 'hidden'} on card pictures (it still works in matches).\n"
            f"Hidden now: {', '.join(sorted(now)) or 'none'}\nRun `/refreshcards` to redraw the cards.", ephemeral=True)

    @app_commands.command(
        name="refreshcards",
        description="Redraw cards with the latest design (optional: one panel or one THEME for many cards at once)",
    )
    @app_commands.describe(
        event="(optional) only the cards of this event. Empty = ALL cards",
        theme="(optional) put this theme on the cards before redrawing",
        players="(optional) only these cards, comma separated",
        panel="(optional) put this stats panel on the cards before redrawing",
        keep_special="With a theme: keep Signature / End of an Era / Halloween / Diwali / Rangoli cards as they are (default Yes, but No when an event is picked)",
    )
    @app_commands.choices(theme=THEME_CHOICES, keep_special=[
        app_commands.Choice(name="Yes", value="yes"), app_commands.Choice(name="No", value="no")])
    @app_commands.autocomplete(panel=panel_autocomplete, event=event_autocomplete)
    @is_owner()
    async def refreshcards(self, interaction: discord.Interaction, event: str | None = None,
                           theme: app_commands.Choice[str] | None = None, players: str | None = None,
                           panel: str | None = None,
                           keep_special: app_commands.Choice[str] | None = None):
        if self._refresh_running:
            await interaction.response.send_message(
                "⏳ A refresh is already running. Wait for it to finish.", ephemeral=True
            )
            return
        if panel is not None and not panel_exists(panel):
            names = list_panels()
            hint = ", ".join(names) if names else "(no panels yet)"
            await interaction.response.send_message(
                f"❌ No panel named **{panel}**.\nExisting panels: {hint}", ephemeral=True
            )
            return

        names = list_playernames()
        missing = []
        if players and players.strip():
            wanted = [p.strip() for p in players.split(",") if p.strip()]
            names = []
            for w in wanted:
                c = get_card(w)
                if c is None:
                    missing.append(w)
                else:
                    names.append(c["playername"])
        if event and event.strip():
            ev = get_event(event)
            if ev is None:
                evs = ", ".join(e["eventname"] for e in list_events()) or "(none)"
                await interaction.response.send_message(f"❌ No event named **{event}**.\nEvents: {evs}", ephemeral=True)
                return
            key = ev["event_key"]
            in_event = [c["playername"] for c in list_all_cards()
                        if str((c["event_key"] if "event_key" in c.keys() else "") or "").lower() == key]
            # with `players` too: only the listed cards that are in this event
            names = [n for n in names if n in set(in_event)] if (players and players.strip()) else in_event
        skipped = []
        # picking an event means "all of this event's cards", so its special cards are changed too
        keep_default = "no" if (event and event.strip()) else "yes"
        if theme is not None and (keep_special.value if keep_special else keep_default) == "yes":
            special = {"signature", "eoae", "halloween", "diwali", "rangoli", "prestige_diwali", "showcase"}
            keep = []
            for n in names:
                c = get_card(n)
                cur = str((c["s2_theme"] if c is not None and "s2_theme" in c.keys() else "") or "").lower()
                (skipped if cur in special and cur != theme.value else keep).append(n)
            names = keep
        if not names:
            await interaction.response.send_message(
                "❌ No cards to refresh." + (f" Not found: {', '.join(missing)}" if missing else ""), ephemeral=True)
            return

        await interaction.response.defer()
        self._refresh_running = True
        total = len(names)
        note = f" + panel **{panel}** on every card" if panel else ""
        if theme is not None:
            note += f" + theme **{theme.name}**"
        if skipped:
            note += f" (kept {len(skipped)} special cards as they are)"
        if missing:
            note += f" (not found: {', '.join(missing[:10])})"
        progress = await interaction.followup.send(f"⏳ Refreshing **{total}** cards{note}...", wait=True)
        channel = interaction.channel

        async def _job():
            done, failed = 0, []
            try:
                for name in names:
                    try:
                        if panel is not None:
                            set_card_panel(name, panel)
                        if theme is not None:
                            _apply_theme(name, theme)
                        ok = await _regenerate_silently(name)
                    except Exception:
                        ok = False
                    if ok:
                        done += 1
                    else:
                        failed.append(name)
                    # Cards are redrawn ONE at a time (the VPS has 1GB RAM); this also lets
                    # other commands run in between so the bot never freezes.
                    await asyncio.sleep(0.2)
                    if (done + len(failed)) % 10 == 0:
                        try:
                            await progress.edit(
                                content=f"⏳ Refreshing cards... **{done + len(failed)}/{total}**"
                            )
                        except Exception:
                            pass   # the interaction token may have expired, not important
                msg = f"✅ Refreshed **{done}/{total}** cards{note}."
                if failed:
                    shown = ", ".join(failed[:15]) + (" ..." if len(failed) > 15 else "")
                    msg += f"\n⚠️ Failed ({len(failed)}): {shown}\n(usually a missing background template or a dead foreground link)"
                try:
                    await progress.edit(content=msg)
                except Exception:
                    if channel is not None:
                        await channel.send(msg)
            finally:
                self._refresh_running = False

        asyncio.get_running_loop().create_task(_job())

    # ── /removecard ──────────────────────────────────────────────────
    @app_commands.command(name="removecard", description="Delete a player card from the database")
    @app_commands.describe(cardname="Which card to remove")
    @app_commands.autocomplete(cardname=playername_autocomplete)
    @admin_only()      # deleting a card: owner / admin role only (not the card-maker role)
    async def removecard(self, interaction: discord.Interaction, cardname: str):
        await interaction.response.defer()

        deleted = delete_card(cardname)
        if deleted is None:
            # Fallback: the autocomplete value is cut at 100 chars, so a very long
            # (glitched / URL) name never matches exactly. Match by prefix, by
            # "contains", or by the foreground link instead.
            q = cardname.strip().lower()
            matches = []
            for c in list_all_cards():
                n = (c["playername"] or "").lower()
                fl = (c["foreground_link"] or "").lower()
                if q and (n.startswith(q) or q in n or q in fl):
                    matches.append(c["playername"])
            if len(matches) == 1:
                deleted = delete_card(matches[0])
            elif len(matches) > 1:
                shown = "\n".join(f"• {m[:80]}" for m in matches[:10])
                await interaction.followup.send(
                    f"⚠️ {len(matches)} cards match **{cardname[:100]}**. Type more of the name:\n{shown}"[:1900]
                )
                return

        if deleted is None:
            names = list_playernames()
            hint = ", ".join(n[:40] for n in names) if names else "(no cards yet)"
            msg = f"❌ No card found for **{cardname[:100]}**.\nExisting cards: {hint}"
            if len(msg) > 1900:
                msg = msg[:1900] + " ..."
            await interaction.followup.send(msg)
            return

        # Best-effort cleanup of the generated image file �� the DB row is
        # already gone either way, so a missing/locked file here is not an error.
        if deleted["image_path"]:
            try:
                os.remove(deleted["image_path"])
            except OSError:
                pass

        await interaction.followup.send(
            f"🗑️ Removed **{deleted['playername']}**'s card from the database."
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(CardMakerCog(bot))
