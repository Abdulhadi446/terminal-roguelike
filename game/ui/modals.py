"""Modal screens: spells, inventory, equipment, skills, seed, help and meta."""
from __future__ import annotations

from typing import Any

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Markdown, OptionList, Static
from textual.widgets.option_list import Option

from game import actions
from game.core.data import CONTENT
from game.entities.components import Item
from game.ui.text import (
    ability_label, class_label, item_label, item_text, spell_label, status_text,
)
from game.ui.theme import Theme, blend, item_rarity_color


def _title(text: str, theme: Theme, subtitle: str = "") -> Text:
    out = Text(no_wrap=True)
    out.append("╭─ ", style=theme.border_alt)
    out.append(text.upper(), style=f"bold {theme.accent2}")
    if subtitle:
        out.append("  ·  ", style=theme.faint)
        out.append(subtitle, style=theme.dim)
    out.append(" " + "─" * 18, style=theme.border_alt)
    return out


def _format_stats(stats: dict) -> Text:
    out = Text()
    for i, (key, value) in enumerate(stats.items()):
        if i:
            out.append("  ", style="#354255")
        out.append(f"{key.replace('_', ' ')} ", style="#5f7186")
        out.append(f"{int(value):+d}", style="#6bff9e" if value >= 0 else "#ff4d6d")
    return out


def _format_effect(effect: dict) -> str:
    kind = effect.get("kind") or effect.get("type") or "effect"
    parts = [str(kind).replace("_", " ")]
    for key in ("dice", "amount", "nutrition", "status", "turns", "potency",
                "resist", "radius", "range", "element"):
        value = effect.get(key)
        if value not in (None, "", 0):
            parts.append(f"{key} {value}")
    return ", ".join(parts)


def _item_detail(state, entity, theme: Theme) -> Text:
    item: Item | None = entity.get("Item") if entity is not None else None
    if item is None:
        return Text("Nothing to inspect.", style=theme.dim)
    known = item.identified or state.is_identified(item.base_id)
    name = item.true_name if known else item.display_name
    out = Text(no_wrap=False)
    out.append(name or item.base_id, style=f"bold {item_rarity_color(item, theme)}")
    if item.quantity > 1:
        out.append(f"  ×{item.quantity}", style=theme.gold)
    out.append("\n")
    out.append(f"{item.category}", style=theme.accent)
    if item.rarity and item.rarity != "common":
        out.append(f" · {item.rarity}", style=item_rarity_color(item, theme))
    if item.cursed:
        out.append(" · cursed", style=theme.red)
    if item.artifact:
        out.append(" · artifact", style=theme.accent2)
    out.append("\n\n")
    if known:
        if item.stats:
            out.append_text(_format_stats(item.stats))
            out.append("\n")
        if item.effect:
            out.append(_format_effect(item.effect), style=theme.green)
            out.append("\n")
        if item.use_spell:
            out.append(f"casts {spell_label(item.use_spell)}", style=theme.blue)
            if item.charges:
                out.append(f"  ({item.charges}/{item.max_charges} charges)", style=theme.dim)
            out.append("\n")
        if item.affixes:
            out.append(" · ".join(str(a) for a in item.affixes), style=theme.purple)
            out.append("\n")
        if item.set_id:
            set_info = CONTENT.sets.get(item.set_id)
            if set_info:
                out.append(f"set: {set_info.get('name', item.set_id)}", style=theme.gold)
                out.append("\n")
        if item.tags:
            out.append("tags: " + ", ".join(str(t) for t in item.tags), style=theme.dim)
            out.append("\n")
        if item.lore:
            out.append("\n")
            out.append(str(item.lore), style=f"italic {theme.dim}")
    else:
        out.append("Its nature is a rumour. Use it, or read a scroll of identify.",
                   style=f"italic {theme.dim}")
    out.append("\n\n")
    out.append(f"weight {item.weight}   value {item.value}", style=theme.faint)
    return out


class SpellScreen(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "cancel", "close")]

    def __init__(self, state, theme: Theme, prompt: str = "Choose a spell") -> None:
        super().__init__()
        self.state = state
        self.theme = theme
        self.prompt = prompt

    def compose(self) -> ComposeResult:
        with Vertical(classes="neon-modal", id="spell-modal"):
            yield Static(_title(self.prompt, self.theme), id="modal-title")
            player = self.state.player
            book = player.get("Spellbook")
            spells = list(book.spells) if book is not None else []
            if not spells:
                yield Static("You have no spells yet. The dungeon has opinions about this.",
                             classes="muted")
                yield Static("Esc to close", classes="hint")
                return
            options = []
            for spell_id in spells:
                spell = CONTENT.spells.get(spell_id, {})
                prompt_text = Text()
                prompt_text.append(f" {spell.get('name', spell_label(spell_id)):<22}",
                                   style=f"bold {self.theme.text}")
                prompt_text.append(f"{spell.get('mp', 0):>3} MP  ", style=self.theme.mp)
                prompt_text.append(f"range {spell.get('range', 0)}", style=self.theme.dim)
                if spell.get("radius"):
                    prompt_text.append(f"  radius {spell['radius']}", style=self.theme.purple)
                prompt_text.append(f"  {spell.get('element', '')}", style=self.theme.faint)
                options.append(Option(prompt_text, id=spell_id))
            yield OptionList(*options, id="spell-list")
            yield Static("", id="spell-detail")
            yield Static("↑↓ choose   Enter cast   Esc close", classes="hint")

    def on_mount(self) -> None:
        if self.query("#spell-list"):
            option_list = self.query_one(OptionList)
            option_list.focus()
            if option_list.option_count:
                option_list.highlighted = 0
                self._show_detail(option_list.get_option_at_index(0))

    def _show_detail(self, option) -> None:
        spell = CONTENT.spells.get(str(option.id), {})
        if not spell:
            return
        t = self.theme
        out = Text(no_wrap=False)
        out.append(f"{spell.get('name', option.id)}", style=f"bold {t.accent2}")
        out.append(f"  {spell.get('school', '')}", style=t.purple)
        out.append("\n")
        out.append(f"{spell.get('mp', 0)} MP", style=t.mp)
        out.append(f" · range {spell.get('range', 0)}", style=t.dim)
        if spell.get("radius"):
            out.append(f" · radius {spell['radius']}", style=t.purple)
        out.append(f" · {spell.get('target', 'enemy')}", style=t.faint)
        out.append("\n\n")
        out.append(str(spell.get("desc") or spell.get("description") or "No description."),
                   style=t.text)
        if spell.get("dice"):
            out.append(f"\n\n{spell['dice']} {spell.get('element', '')}",
                       style=t.orange)
        self.query_one("#spell-detail", Static).update(out)

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        self._show_detail(event.option)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(str(event.option.id))

    def action_cancel(self) -> None:
        self.dismiss(None)


class InventoryScreen(ModalScreen[dict | None]):
    BINDINGS = [
        Binding("escape", "close", "close"),
        Binding("d", "drop", "drop"),
        Binding("e", "equip", "equip / unequip"),
        Binding("u", "use", "use"),
    ]

    def __init__(self, state, theme: Theme, view: str = "inventory") -> None:
        super().__init__()
        self.state = state
        self.theme = theme
        self.view = view
        self._entry_ids: dict[str, int | str] = {}

    @property
    def player(self):
        return self.state.player

    def _entries(self) -> list[tuple[int, Any]]:
        player = self.player
        if self.view == "equipment":
            equipment = player.get("Equipment")
            if equipment is None:
                return []
            out = []
            for slot in ("weapon", "offhand", "helm", "armor", "gloves", "boots", "ring", "amulet"):
                eid = equipment.slots.get(slot)
                item = self.state.entity(eid)
                if item is not None:
                    out.append((0, (slot, item)))
            return out
        inventory = player.get("Inventory")
        if inventory is None:
            return []
        out = []
        for eid in inventory.items:
            item = self.state.entity(eid)
            if item is not None:
                out.append((0, (None, item)))
        return out

    def _options(self) -> list[Option]:
        self._entry_ids = {}
        options = []
        t = self.theme
        if self.view == "equipment":
            equipment = self.player.get("Equipment")
            if equipment is not None:
                for slot in ("weapon", "offhand", "helm", "armor", "gloves", "boots", "ring", "amulet"):
                    eid = equipment.slots.get(slot)
                    item = self.state.entity(eid)
                    if item is None:
                        prompt = Text()
                        prompt.append(f" {slot:<9}", style=f"bold {t.faint}")
                        prompt.append("— empty —", style=t.faint)
                        options.append(Option(prompt, id=f"empty_{slot}", disabled=True))
                    else:
                        key = f"eq_{slot}"
                        self._entry_ids[key] = slot
                        prompt = Text()
                        prompt.append(f" {slot:<9}", style=f"bold {t.dim}")
                        prompt.append_text(item_text(item, self.state, t))
                        options.append(Option(prompt, id=key))
            return options
        for eid in (self.player.get("Inventory").items if self.player.get("Inventory") else []):
            item = self.state.entity(eid)
            if item is None:
                continue
            key = f"bag_{eid}"
            self._entry_ids[key] = eid
            prompt = Text()
            comp = item.get("Item")
            slot = ""
            if comp is not None:
                slot = (comp.meta or {}).get("slot", "") if comp.meta else ""
            if item.get("Equipment") or (comp is not None and comp.category in {
                "weapon", "armor", "helm", "gloves", "boots", "shield", "ring", "amulet"}):
                prompt.append(" ⚒ ", style=t.faint)
            else:
                prompt.append(" · ", style=t.faint)
            prompt.append_text(item_text(item, self.state, t))
            options.append(Option(prompt, id=key))
        if not options:
            options.append(Option(Text(" The pack is empty.", style=t.dim), id="none", disabled=True))
        return options

    def compose(self) -> ComposeResult:
        with Vertical(classes="neon-modal", id="inventory-modal"):
            title = "Pack" if self.view != "equipment" else "Worn Kit"
            subtitle = f"{len(self.player.get('Inventory').items) if self.player.get('Inventory') else 0} items"
            yield Static(_title(title, self.theme, subtitle), id="modal-title")
            with Horizontal(id="inv-body"):
                with Vertical(classes="inv-list-wrap"):
                    yield OptionList(*self._options(), id="item-list")
                with VerticalScroll(classes="inv-detail-wrap"):
                    yield Static("", id="item-detail")
            yield Static("↑↓ choose   u/Enter use   e equip   d drop   Esc close",
                         classes="hint")

    def on_mount(self) -> None:
        option_list = self.query_one(OptionList)
        option_list.focus()
        if option_list.option_count:
            option_list.highlighted = 0
            self._show_detail()
        self._refresh_detail()

    def _selected(self) -> tuple[int | None, Any]:
        option_list = self.query_one(OptionList)
        if option_list.highlighted is None:
            return (None, None)
        option = option_list.get_option_at_index(option_list.highlighted)
        if option is None or option.disabled:
            return (None, None)
        key = str(option.id)
        if key.startswith("bag_"):
            return (int(key[4:]), None)
        if key.startswith("eq_"):
            return (None, key[3:])
        return (None, None)

    def _show_detail(self) -> None:
        eid, slot = self._selected()
        if eid is not None:
            entity = self.state.entity(eid)
        elif slot is not None:
            equipment = self.player.get("Equipment")
            entity = self.state.entity(equipment.slots.get(slot)) if equipment else None
        else:
            entity = None
        detail = _item_detail(self.state, entity, self.theme)
        if slot is not None and entity is not None:
            detail.append(f"\n\nworn in: {slot}", style=self.theme.accent)
        self.query_one("#item-detail", Static).update(detail)

    def _refresh_detail(self) -> None:
        try:
            self._show_detail()
        except Exception:
            pass

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        self._refresh_detail()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self._use_selected()

    def _use_selected(self) -> None:
        eid, slot = self._selected()
        if slot is not None:
            ok = actions.unequip_slot(self.state, slot)
            if ok:
                self.dismiss({"kind": "turn"})
            else:
                self._refresh_all()
            return
        if eid is None:
            return
        entity = self.state.entity(eid)
        comp = entity.get("Item") if entity is not None else None
        if comp is None:
            return
        if comp.category in {"weapon", "armor", "helm", "gloves", "boots", "shield", "ring", "amulet"}:
            ok = actions.equip_item(self.state, entity)
            if ok:
                self.dismiss({"kind": "turn"})
            else:
                self._refresh_all()
            return
        if self._needs_target(comp):
            self.dismiss({"kind": "target_item", "eid": eid})
            return
        ok = actions.use_item(self.state, entity)
        if ok:
            self.dismiss({"kind": "turn"})
        else:
            self._refresh_all()

    def _needs_target(self, item: Item) -> bool:
        if item.use_spell:
            spell = CONTENT.spells.get(item.use_spell, {})
            return spell.get("target") in {"enemy", "tile", "ally"}
        effect = item.effect or {}
        if effect.get("kind") in {"use_spell", "wand"} and effect.get("spell"):
            spell = CONTENT.spells.get(str(effect.get("spell")), {})
            return spell.get("target") in {"enemy", "tile", "ally"}
        return False

    def _refresh_all(self) -> None:
        option_list = self.query_one(OptionList)
        keep = option_list.highlighted
        option_list.clear_options()
        option_list.add_options(self._options())
        if option_list.option_count:
            option_list.highlighted = min(keep or 0, option_list.option_count - 1)
        self._refresh_detail()

    def action_use(self) -> None:
        self._use_selected()

    def action_drop(self) -> None:
        eid, slot = self._selected()
        if eid is None:
            return
        item = self.state.entity(eid)
        if item is None:
            return
        if actions.drop_item(self.state, item):
            self.dismiss({"kind": "turn"})
        else:
            self._refresh_all()

    def action_equip(self) -> None:
        eid, slot = self._selected()
        if slot is not None:
            if actions.unequip_slot(self.state, slot):
                self.dismiss({"kind": "turn"})
            else:
                self._refresh_all()
            return
        self._use_selected()

    def action_close(self) -> None:
        self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class SkillsScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape", "close", "close")]

    def __init__(self, state, theme: Theme) -> None:
        super().__init__()
        self.state = state
        self.theme = theme

    def compose(self) -> ComposeResult:
        with Vertical(classes="neon-modal", id="skills-modal"):
            player = self.state.player
            p = player.get("Player")
            points = p.skill_points if p else 0
            yield Static(_title("Character", self.theme,
                                f"{class_label(self.state)} · {points} skill points"),
                         id="modal-title")
            with Horizontal(id="skills-body"):
                with VerticalScroll(classes="skills-list-wrap"):
                    yield OptionList(id="skill-list")
                with VerticalScroll(classes="skills-detail-wrap"):
                    yield Static("", id="skill-detail")
            yield Static("↑↓ choose   Enter learn   Esc close", classes="hint")

    def _learnable(self) -> set[str]:
        return {str(row.get("id")) for row in actions.available_skills(self.state)}

    def _options(self) -> list[Option]:
        player = self.state.player
        p = player.get("Player")
        cid = p.class_id if p else "warrior"
        info = CONTENT.classes.get(cid, {})
        skills = player.get("Skills")
        learned = set(skills.ranks) if skills is not None else set()
        learnable = self._learnable()
        out = []
        branch = ""
        for skill in info.get("skills", []):
            if skill.get("branch") != branch:
                branch = str(skill.get("branch"))
                out.append(Option(Text(f"  ── {branch} ──", style=f"bold {self.theme.purple}"),
                                  id=f"branch_{branch}", disabled=True))
            sid = str(skill.get("id"))
            prompt = Text()
            if sid in learned:
                prompt.append(" ✓ ", style=self.theme.green)
            elif sid in learnable:
                prompt.append(" + ", style=self.theme.gold)
            else:
                prompt.append(" · ", style=self.theme.faint)
            prompt.append(f"T{skill.get('tier', 1)} ", style=self.theme.dim)
            prompt.append(str(skill.get("name", sid)), style=self.theme.text if sid in learned else self.theme.dim)
            out.append(Option(prompt, id=sid))
        return out

    def on_mount(self) -> None:
        self._refresh()
        self.query_one(OptionList).focus()

    def _refresh(self) -> None:
        option_list = self.query_one(OptionList)
        option_list.clear_options()
        option_list.add_options(self._options())
        if option_list.option_count:
            # Skip disabled branch headers.
            for i in range(option_list.option_count):
                if not option_list.get_option_at_index(i).disabled:
                    option_list.highlighted = i
                    break
        self._detail()

    def _selected_skill(self) -> dict | None:
        option_list = self.query_one(OptionList)
        if option_list.highlighted is None:
            return None
        option = option_list.get_option_at_index(option_list.highlighted)
        if option is None or option.disabled:
            return None
        sid = str(option.id)
        p = self.state.player.get("Player")
        info = CONTENT.classes.get(p.class_id if p else "warrior", {})
        for skill in info.get("skills", []):
            if skill.get("id") == sid:
                return skill
        return None

    def _detail(self) -> None:
        skill = self._selected_skill()
        t = self.theme
        if skill is None:
            self.query_one("#skill-detail", Static).update(Text("Choose a discipline.", style=t.dim))
            return
        out = Text(no_wrap=False)
        out.append(str(skill.get("name", skill.get("id"))), style=f"bold {t.accent}")
        out.append(f"   Tier {skill.get('tier', 1)}", style=t.dim)
        out.append(f"   {skill.get('branch', '')}", style=t.purple)
        out.append("\n\n")
        out.append(str(skill.get("desc", "")), style=t.text)
        if skill.get("requires"):
            out.append("\n\nrequires: ", style=t.faint)
            out.append(", ".join(skill["requires"]), style=t.dim)
        if skill.get("stats"):
            out.append("\n")
            out.append_text(_format_stats(skill["stats"]))
        if skill.get("flags"):
            out.append("\n")
            out.append("flags: " + ", ".join(skill["flags"]), style=t.purple)
        self.query_one("#skill-detail", Static).update(out)

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        self._detail()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        sid = str(event.option.id)
        if event.option.disabled:
            return
        if actions.learn_skill(self.state, sid):
            self._refresh()
        else:
            self.notify("That discipline is not available yet.", severity="warning")
            self._refresh()

    def action_close(self) -> None:
        self.dismiss(None)


class SeedScreen(ModalScreen[int | None]):
    BINDINGS = [Binding("escape", "cancel", "close")]

    def compose(self) -> ComposeResult:
        with Vertical(classes="neon-modal small-modal"):
            yield Static(_title("Custom seed", Theme()), id="modal-title")
            yield Static("A seed is destiny with a number. Enter decimal or 0x hex.",
                         classes="muted")
            yield Input(placeholder="e.g. 1337 or 0xDEADBEEF", id="seed-input")
            with Horizontal(classes="button-row"):
                yield Button("Descend", variant="primary", id="seed-go")
                yield Button("Cancel", id="seed-cancel")
            yield Static("Enter to begin   Esc to close", classes="hint")

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    def _submit(self) -> None:
        from game.core.rng import parse_seed
        value = self.query_one(Input).value.strip()
        if not value:
            self.notify("A nameless seed will be rolled for you.", severity="warning")
            self.dismiss(None)
            return
        try:
            seed = int(value, 0)
        except ValueError:
            seed = parse_seed(value)
        self.dismiss(seed)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._submit()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "seed-go":
            self._submit()
        else:
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class MetaScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape", "close", "close")]

    def compose(self) -> ComposeResult:
        with Vertical(classes="neon-modal", id="meta-modal"):
            yield Static(_title("Hall of the dead", Theme(), "persistent record"),
                         id="modal-title")
            with VerticalScroll():
                yield Static(self._content(), id="meta-content")
            yield Static("Esc close", classes="hint")

    def _content(self) -> Text:
        theme = Theme()
        out = Text(no_wrap=False)
        try:
            from game.core.meta import load_meta
            meta = load_meta()
        except Exception:
            meta = None
        if meta is None:
            out.append("No records yet. The dungeon forgets you before you arrive.",
                       style=theme.dim)
            return out
        out.append("ACHIEVEMENTS\n", style=f"bold {theme.accent}")
        earned = meta.achievements if meta.achievements else {}
        for ach in CONTENT.achievements.values():
            aid = str(ach.get("id"))
            got = aid in earned
            out.append(" ✓ " if got else " · ",
                       style=theme.green if got else theme.faint)
            out.append(str(ach.get("name", aid)),
                       style=theme.text if got else theme.dim)
            out.append(f"  {ach.get('points', 0)} pts\n", style=theme.faint)
        out.append("\nRUN HISTORY\n", style=f"bold {theme.accent2}")
        history = list(getattr(meta, "history", []) or [])
        if not history:
            out.append("No runs recorded.\n", style=theme.dim)
        for run in history[-12:][::-1]:
            mark = "VICTORY" if run.get("victory") else "death"
            color = theme.gold if run.get("victory") else theme.red
            out.append(f" {mark:<8}", style=f"bold {color}")
            out.append(f" {run.get('class_id', '?')}  floor {run.get('depth', 0)}", style=theme.text)
            out.append(f"  seed {run.get('seed', 0):016X}", style=theme.faint)
            out.append(f"  {run.get('date', '')}\n", style=theme.dim)
        out.append("\nLEADERBOARD\n", style=f"bold {theme.accent}")
        for i, run in enumerate((getattr(meta, "leaderboard", []) or [])[:10], 1):
            out.append(f" {i:>2}. ", style=theme.dim)
            out.append(f"{run.get('class_id', '?')} floor {run.get('depth', 0)}",
                       style=theme.text)
            out.append(f"  turns {run.get('turns', 0)}  seed {run.get('seed', 0):016X}\n",
                       style=theme.faint)
        out.append(f"\nmeta: {meta.runs} runs · {meta.wins} wins · best depth {meta.best_depth}",
                   style=theme.dim)
        return out

    def action_close(self) -> None:
        self.dismiss(None)


HELP_MD = """# NEON DEPTHS

A turn-based descent through twenty-seven floors of reactive dungeon. You are
what the dark keeps finding.

## Movement
`h j k l` or arrow keys move; `y u b n` move diagonally. Bump a monster to
attack it. `.` or `5` waits one turn. Doors open when you walk into them;
locked doors need a key in your pack.

`>` descends while standing on stairs. `<` ascends. The way back collapses
after floor one. Floors 5, 10, 15, 20, 25 and 27 hold bosses; you cannot descend
past a living boss.

## Actions
`g` take item underfoot · `i` pack · `e` worn kit · `c` cast spell · `a` class
ability · `x` look cursor · `M` minimap · `v` character and skills · `S` save
and quit · `?` this help · `Esc` closes windows or targeting.

In targeting mode, move the cursor with movement keys, `Tab` jumps to the
nearest hostile, `Enter` confirms, `Esc` cancels.

## The systems under your feet
Fire spreads through grass, webbing, shrubs and trees. Water extinguishes it
and conducts electricity. Gas vents explode near flame. Lava and chasms are
lethal. Deep water drags at the lungs. Braziers, crystals and lit rooms extend
sight; your torch burns down as you explore.

Potions, scrolls, wands, rings and amulets are unidentified until used, worn or
identified. Cursed gear stays on until a remove-curse scroll. Shops buy, sell
and gamble; alchemy benches and forges make recipes. Skills are bought with
skill points when you level.

## The seed
Every run has a seed. The same seed and the same choices replay the same
dungeon. `--daily` gives everyone the day's seed; use `--seed NUMBER` for a
specific descent.
"""


class HelpScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape", "close", "close")]

    def compose(self) -> ComposeResult:
        with Vertical(classes="neon-modal", id="help-modal"):
            yield Static(_title("Field manual", Theme()), id="modal-title")
            with VerticalScroll():
                yield Markdown(HELP_MD, id="help-md")
            yield Static("Esc close", classes="hint")

    def action_close(self) -> None:
        self.dismiss(None)
