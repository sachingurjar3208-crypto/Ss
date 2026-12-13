"""Discord side of the field setup.

* post_board(channel, game, uid): the public field picture with two buttons:
    [Set Field]  only the bowling captain, opens the private editor
    [View Field] anyone (the batter too): the field as it stands right now, privately
* FieldEditView: private editor. Pick a ready-made formation, or move any fielder to any spot.
  Every change redraws the picture and is checked against the real T20 rules before it is kept.
  Nothing changes in the match until the captain presses Save.

Nothing here can stop or slow a match: these are plain views (not match prompts), so they are
never the "live" prompt, never time a player out and are never clicked by autoplay / ranked bots.
"""
from __future__ import annotations

import asyncio
import io

import discord
from discord import ui

import field_image as fi
import field_setup as fs

BOARD_TIMEOUT = 3 * 3600
EDIT_TIMEOUT = 600


def _active(game, channel_id) -> bool:
    try:
        from views import active_games
        return active_games.get(channel_id) is game
    except Exception:
        return True


def _team_name(game, uid: int) -> str:
    try:
        return str(game.teams.get(uid, {}).get("name") or "")
    except Exception:
        return ""


def _is_bot(game, uid: int) -> bool:
    return uid in getattr(game, "bot_ids", ())


async def _picture(game, uid: int, plan: fs.FieldPlan | None = None) -> tuple[fs.LiveField | None, discord.File | None]:
    lf = fs.resolve(game, uid, plan)
    if lf is None:
        return None, None
    data = await asyncio.to_thread(fi.render, lf, _team_name(game, uid))
    return lf, discord.File(io.BytesIO(data), filename="field.png")


def _remember_shown(game, uid: int, lf: fs.LiveField) -> None:
    game.__dict__.setdefault("_field_shown", {})[uid] = (lf.phase, lf.formation, lf.mode)


async def post_board(channel, game, uid: int | None = None, *, note: str = "") -> None:
    """Post the field picture + buttons. Never raises (a failed picture must not hurt the match)."""
    try:
        uid = uid if uid is not None else game.bowling_user_id
        lf, file = await _picture(game, uid)
        if lf is None or file is None:
            return
        _remember_shown(game, uid, lf)
        view = FieldBoardView(game, uid, channel)
        who = getattr(getattr(game, "bowling_user", None), "mention", "") if uid == game.bowling_user_id else ""
        lines = [note] if note else []
        lines.append(f"**Field:** {lf.name}  ·  {lf.outside()} on the rope  ·  "
                     f"{'auto (changes with the game)' if lf.mode == 'auto' else 'set by the captain'}")
        if not _is_bot(game, uid):
            lines.append(f"-# {who} press **Set Field** to place your fielders. Everyone can press **View Field**.")
        msg = await channel.send(content="\n".join(lines), file=file, view=view)
        view.message = msg
    except Exception as e:
        print(f"[field] board skipped ({type(e).__name__}: {e})")


async def maybe_post_phase_change(channel, game) -> None:
    """At the start of an over: if the bowling side's field just changed because the phase
    changed (powerplay -> middle overs -> death), show the new field once."""
    try:
        uid = game.bowling_user_id
        lf = fs.resolve(game, uid)
        if lf is None:
            return
        shown = game.__dict__.get("_field_shown", {}).get(uid)
        if shown is None or shown[0] == lf.phase:
            return
        if shown[1] == lf.formation and shown[2] == lf.mode:
            _remember_shown(game, uid, lf)
            return
        note = {"middle": "**Powerplay is over.** The field spreads out.",
                "death": "**Death overs.** Boundary riders go back."}.get(lf.phase, "")
        await post_board(channel, game, uid, note=note)
    except Exception as e:
        print(f"[field] phase notice skipped ({type(e).__name__}: {e})")


def announcement_line(game) -> str:
    """'-# Field: Balanced · 3 on the rope' for the delivery announcement ('' if none)."""
    try:
        lf = fs.resolve(game)
        return f"\n-# {fs.short_label(lf)}" if lf else ""
    except Exception:
        return ""


# ── public board ──────────────────────────────────────────────────────────────
class FieldBoardView(ui.View):
    def __init__(self, game, uid: int, channel):
        super().__init__(timeout=BOARD_TIMEOUT)
        self.game = game
        self.uid = uid
        self.channel = channel
        self.message = None
        if not _is_bot(game, uid):
            b = ui.Button(label="Set Field", style=discord.ButtonStyle.success, custom_id=f"fld_set_{id(self)}")
            b.callback = self._set
            self.add_item(b)
        v = ui.Button(label="View Field", style=discord.ButtonStyle.secondary, custom_id=f"fld_view_{id(self)}")
        v.callback = self._view
        self.add_item(v)

    async def _set(self, interaction: discord.Interaction):
        g = self.game
        if not _active(g, interaction.channel_id):
            return await interaction.response.send_message("This match is over.", ephemeral=True)
        if interaction.user.id != self.uid:
            return await interaction.response.send_message("Only the bowling captain can set this field.", ephemeral=True)
        if g.bowling_user_id != self.uid:
            return await interaction.response.send_message("Your team is batting now. You can set your field when you bowl.", ephemeral=True)
        editor = FieldEditView(g, self.uid, self.channel)
        lf, file = await _picture(g, self.uid, editor.draft)
        if lf is None:
            return await interaction.response.send_message("The field can't be shown right now.", ephemeral=True)
        await interaction.response.send_message(content=editor.text(lf), file=file, view=editor, ephemeral=True)

    async def _view(self, interaction: discord.Interaction):
        g = self.game
        if not _active(g, interaction.channel_id):
            return await interaction.response.send_message("This match is over.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        lf, file = await _picture(g, g.bowling_user_id)
        if lf is None:
            return await interaction.followup.send("The field can't be shown right now.", ephemeral=True)
        await interaction.followup.send(content=f"**{lf.name}**  ·  {lf.outside()} on the rope", file=file, ephemeral=True)


# ── private editor ────────────────────────────────────────────────────────────
class FieldEditView(ui.View):
    def __init__(self, game, uid: int, channel):
        super().__init__(timeout=EDIT_TIMEOUT)
        self.game = game
        self.uid = uid
        self.channel = channel
        lf = fs.resolve(game, uid)
        self.saved_mode = lf.mode if lf else "auto"
        self.draft: fs.FieldPlan = fs.plan_from_live(lf) if lf else fs.FieldPlan()
        if lf is not None and lf.mode == "auto":
            self.draft.mode = "auto"
        self.picked: str | None = None          # player name chosen in the player menu
        self.warning = ""
        self._build()

    # text above the picture
    def text(self, lf: fs.LiveField) -> str:
        phase = {"powerplay": "Powerplay: max 2 outside the circle",
                 "middle": "Middle overs: max 5 outside the circle",
                 "death": "Death overs: max 5 outside the circle"}.get(lf.phase, "")
        lines = [f"**Field editor**  ·  {lf.name}  ·  {lf.outside()} on the rope",
                 f"-# {phase}  ·  max 5 on the leg side  ·  max 2 behind square leg"]
        if self.picked:
            lines.append(f"Moving **{fs._clean_name(self.picked)}**. Now pick the new spot.")
        else:
            lines.append("Pick a formation, or pick a player and then a spot. Press **Save** when done.")
        if self.warning:
            lines.append(f"**Not allowed:** {self.warning}")
        return "\n".join(lines)

    def _live(self) -> fs.LiveField | None:
        return fs.resolve(self.game, self.uid, self.draft)

    def _build(self):
        self.clear_items()
        lf = self._live()
        phase = lf.phase if lf else fs.current_phase(self.game)

        # Row 0: formation
        opts = [discord.SelectOption(label="Auto (changes with the game)", value="auto",
                                     description="Powerplay, middle and death fields picked for you",
                                     default=self.draft.mode == "auto")]
        for f in fs.FORMATIONS.values():
            ok = fs.check_spots(f.spots, phase) is None
            opts.append(discord.SelectOption(
                label=f.name + ("" if ok else "  (after powerplay)"), value=f.key,
                description=f.blurb[:100],
                default=self.draft.mode == "manual" and self.draft.formation == f.key))
        sel = ui.Select(placeholder="Choose a formation", options=opts[:25], row=0, custom_id=f"fld_form_{id(self)}")
        sel.callback = self._on_formation
        self.add_item(sel)

        # Row 1: player
        popts = []
        if lf:
            for spot, p in sorted(lf.spots.items(), key=lambda kv: fs._name(kv[1])):
                nm = fs._name(p)
                popts.append(discord.SelectOption(label=fs._clean_name(nm)[:100], value=nm[:100],
                                                  description=f"Now at {spot}", default=nm == self.picked))
        if popts:
            ps = ui.Select(placeholder="Move a player…", options=popts[:25], row=1, custom_id=f"fld_ply_{id(self)}")
            ps.callback = self._on_player
            self.add_item(ps)

        # Row 2: spot
        taken = {spot: fs._clean_name(fs._name(p)) for spot, p in (lf.spots.items() if lf else [])}
        sopts = []
        for spot in fs.PICKABLE:
            where = "boundary" if fs.is_deep(spot) else ("close catcher" if fs.POSITIONS[spot][1] < 0.3 else "inside the circle")
            desc = f"{taken[spot]} is here · {where}" if spot in taken else f"Free · {where}"
            sopts.append(discord.SelectOption(label=spot, value=spot, description=desc[:100]))
        ss = ui.Select(placeholder=("…to this spot" if self.picked else "Pick a player first"),
                       options=sopts[:25], row=2, disabled=self.picked is None, custom_id=f"fld_spot_{id(self)}")
        ss.callback = self._on_spot
        self.add_item(ss)

        # Row 3: buttons
        save = ui.Button(label="Save Field", style=discord.ButtonStyle.success, row=3, custom_id=f"fld_save_{id(self)}")
        save.callback = self._on_save
        reset = ui.Button(label="Undo changes", style=discord.ButtonStyle.secondary, row=3, custom_id=f"fld_reset_{id(self)}")
        reset.callback = self._on_reset
        self.add_item(save)
        self.add_item(reset)

    async def _guard(self, interaction) -> bool:
        if interaction.user.id != self.uid:
            await interaction.response.send_message("Only the bowling captain can change this field.", ephemeral=True)
            return False
        if not _active(self.game, interaction.channel_id) or self.game.bowling_user_id != self.uid:
            self.stop()
            await interaction.response.edit_message(content="The innings has moved on. Open **Set Field** again when you bowl.",
                                                    attachments=[], view=None)
            return False
        return True

    async def _refresh(self, interaction):
        self._build()
        lf, file = await _picture(self.game, self.uid, self.draft)
        if lf is None:
            return await interaction.response.edit_message(content="The field can't be shown right now.", view=self)
        await interaction.response.edit_message(content=self.text(lf), attachments=[file], view=self)

    async def _on_formation(self, interaction: discord.Interaction):
        if not await self._guard(interaction):
            return
        key = interaction.data["values"][0]
        self.warning = ""
        self.picked = None
        if key == "auto":
            self.draft = fs.FieldPlan("auto")
        else:
            phase = fs.current_phase(self.game)
            why = fs.check_spots(fs.FORMATIONS[key].spots, phase)
            if why:
                self.warning = f"{fs.FORMATIONS[key].name}: {why}"
            else:
                lf = fs.resolve(self.game, self.uid)
                fielders = list(lf.spots.values()) if lf else []
                self.draft = fs.FieldPlan("manual", key, fs.auto_assign(fs.FORMATIONS[key].spots, fielders))
        await self._refresh(interaction)

    async def _on_player(self, interaction: discord.Interaction):
        if not await self._guard(interaction):
            return
        self.picked = interaction.data["values"][0]
        self.warning = ""
        # moving a player freezes the field (auto stops following the game)
        if self.draft.mode == "auto":
            lf = self._live()
            if lf:
                self.draft = fs.plan_from_live(lf)
        await self._refresh(interaction)

    async def _on_spot(self, interaction: discord.Interaction):
        if not await self._guard(interaction):
            return
        target = interaction.data["values"][0]
        self.warning = ""
        lf = self._live()
        if not self.picked or lf is None:
            self.warning = "Pick a player first."
            return await self._refresh(interaction)
        assign = {s: fs._name(p) for s, p in lf.spots.items()}
        cur = next((s for s, n in assign.items() if n == self.picked), None)
        if cur is None:
            self.picked = None
            self.warning = "That player is not fielding now (he may be bowling this over)."
            return await self._refresh(interaction)
        if target == cur:
            self.picked = None
            return await self._refresh(interaction)
        new = dict(assign)
        if target in new:                      # swap two fielders
            new[cur], new[target] = new[target], new[cur]
        else:                                  # move to an empty spot
            del new[cur]
            new[target] = self.picked
        why = fs.check_spots(list(new), lf.phase)
        if why:
            self.warning = why
        else:
            self.draft = fs.FieldPlan("manual", fs.matching_formation(new), new)
            self.picked = None
        await self._refresh(interaction)

    async def _on_reset(self, interaction: discord.Interaction):
        if not await self._guard(interaction):
            return
        lf = fs.resolve(self.game, self.uid)
        self.draft = fs.plan_from_live(lf) if lf else fs.FieldPlan()
        if lf is not None and lf.mode == "auto":
            self.draft.mode = "auto"
        self.picked = None
        self.warning = ""
        await self._refresh(interaction)

    async def _on_save(self, interaction: discord.Interaction):
        if not await self._guard(interaction):
            return
        lf = self._live()
        if lf is None:
            return await interaction.response.edit_message(content="The field can't be saved right now.", view=None)
        if self.draft.mode == "manual":
            why = fs.check_spots(list(lf.spots), lf.phase)
            if why:
                self.warning = why
                return await self._refresh(interaction)
            fs.set_plan(self.game, self.uid, fs.FieldPlan("manual", lf.formation, {s: fs._name(p) for s, p in lf.spots.items()}))
        else:
            fs.set_plan(self.game, self.uid, fs.FieldPlan("auto"))
        self.stop()
        await interaction.response.edit_message(content=f"Field saved: **{lf.name}**. It counts from the next ball.",
                                                attachments=[], view=None)
        await post_board(self.channel, self.game, self.uid,
                         note=f"{interaction.user.mention} changed the field.")


# ── post-match wagon wheel ────────────────────────────────────────────────────
def record_shot(game, batter: str, outcome: str, zone: str) -> None:
    """Remember one scoring ball for the wagon wheel (innings, batter, runs, zone)."""
    try:
        if outcome in ("1", "2", "3", "4", "6") and zone in fs.ZONES:
            game.__dict__.setdefault("_wagon", []).append((int(game.innings), batter, int(outcome), zone))
    except Exception:
        pass


async def post_wagon_wheel(channel, game) -> None:
    """After the result: both innings' scoring shots on one picture. Never raises."""
    try:
        data = game.__dict__.get("_wagon") or []
        if not data:
            return
        first = getattr(game, "innings1_batting_user_id", None)
        uids = [first, next((u for u in game.teams if u != first), None)] if first is not None else list(game.teams)
        innings = []
        for i, uid in enumerate(uids[:2]):
            shots = [(r, z) for inn, _b, r, z in data if inn == i + 1]
            if not shots and i == 1 and int(getattr(game, "innings", 1)) < 2:
                continue
            balls = game.legal_balls[i] if i < len(game.legal_balls) else 0
            sub = f"{game.runs[i]}/{game.wickets[i]}  ({balls // 6}.{balls % 6} ov)"
            innings.append({"title": _team_name(game, uid).upper()[:24] or f"INNINGS {i + 1}", "sub": sub, "shots": shots})
        if not innings:
            return
        png = await asyncio.to_thread(fi.render_wagon, innings)
        await channel.send(file=discord.File(io.BytesIO(png), filename="wagon_wheel.png"))
    except Exception as e:
        print(f"[field] wagon wheel skipped ({type(e).__name__}: {e})")
