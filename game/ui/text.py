"""Small formatting helpers shared by screens and panels."""
from __future__ import annotations

from rich.text import Text

from game.core.data import CONTENT
from game.entities.components import Item, Player
from game.ui.theme import Theme, blend, item_rarity_color


def item_component(entity) -> Item | None:
    return entity.get("Item") if entity is not None else None


def item_label(entity, state=None, *, show_charges: bool = True) -> str:
    item = item_component(entity)
    if item is None:
        return entity.name if entity is not None else ""
    known = item.identified or (state is not None and state.is_identified(item.base_id))
    name = item.true_name if known else item.display_name
    if not name:
        name = item.true_name or item.base_id
    if item.quantity > 1:
        name = f"{name} x{item.quantity}"
    if show_charges and item.max_charges:
        name = f"{name} ({item.charges}/{item.max_charges})"
    if item.enchant:
        name = f"{name} {item.enchant:+d}"
    return name


def item_text(entity, state, theme: Theme) -> Text:
    item = item_component(entity)
    if item is None:
        return Text(entity.name if entity is not None else "", style=theme.text)
    color = item_rarity_color(item, theme)
    if not (item.identified or state.is_identified(item.base_id)):
        color = theme.dim
    out = Text(item_label(entity, state), style=color)
    if item.cursed:
        out.append(" cursed", style=f"italic {theme.red}")
    return out


def equipment_short(state, theme: Theme, slots=("weapon", "offhand", "armor", "ring")) -> Text:
    out = Text()
    player = state.player_or_none
    if player is None:
        return out
    equipment = player.get("Equipment")
    if equipment is None:
        return out
    icons = {"weapon": "⚔", "offhand": "◈", "helm": "◒", "armor": "▣",
             "gloves": "◇", "boots": "△", "ring": "○", "amulet": "✦"}
    first = True
    for slot in slots:
        eid = equipment.slots.get(slot)
        if not eid:
            continue
        item = state.entity(eid)
        if item is None:
            continue
        if not first:
            out.append("  ", style=theme.faint)
        first = False
        out.append(icons.get(slot, "·") + " ", style=theme.dim)
        out.append_text(item_text(item, state, theme))
    return out


def status_text(state, theme: Theme) -> Text:
    out = Text()
    player = state.player_or_none
    statuses = player.get("StatusSet") if player is not None else None
    if statuses is None or not statuses.effects:
        return Text("steady", style=theme.dim)
    weights = {
        "poisoned": theme.poison, "poison": theme.poison,
        "burning": theme.fire, "frozen": theme.ice, "chilled": theme.ice,
        "stunned": theme.gold, "bleeding": theme.red, "haste": theme.green,
        "slow": theme.blue, "invisible": theme.accent, "confused": theme.purple,
        "blessed": theme.gold, "cursed": theme.red, "wet": theme.water,
        "regenerating": theme.green, "shielded": theme.blue, "weakened": theme.red,
        "fortified": theme.green, "might": theme.orange, "blind": theme.dim,
    }
    for i, status in enumerate(statuses.effects):
        if i:
            out.append(" ", style=theme.faint)
        glyph = {
            "poisoned": "☠", "poison": "☠", "burning": "▲", "frozen": "❄",
            "chilled": "❄", "stunned": "✶", "bleeding": "♦", "haste": "»",
            "slow": "«", "invisible": "◌", "confused": "?", "blessed": "✧",
            "cursed": "☓", "wet": "≈", "regenerating": "♥", "shielded": "◈",
            "weakened": "▽", "fortified": "△", "might": "⚔",
        }.get(status.kind, "•")
        out.append(f"{glyph}{status.turns}", style=weights.get(status.kind, theme.text))
    return out


def hunger_label(player: Player) -> tuple[str, str]:
    ratio = player.hunger / max(1, player.max_hunger)
    if ratio > 0.8:
        return "Sated", "#7fdf9f"
    if ratio > 0.55:
        return "Fed", "#b8d77a"
    if ratio > 0.35:
        return "Peckish", "#e0b45c"
    if ratio > 0.18:
        return "Hungry", "#e08a5c"
    if ratio > 0.06:
        return "Famished", "#e05d6f"
    return "Starving", "#ff3f6f"


def depth_title(state) -> str:
    try:
        return state.floor_name()
    except Exception:
        return f"Floor {state.depth}"


def class_label(state) -> str:
    player = state.player_or_none
    cid = player.get("Player").class_id if player is not None and player.get("Player") else "warrior"
    info = CONTENT.classes.get(cid, {})
    return str(info.get("name", cid.title()))


def spell_label(spell_id: str) -> str:
    return str(CONTENT.spells.get(spell_id, {}).get("name", spell_id.replace("_", " ").title()))


def ability_label(state) -> tuple[str, int, int]:
    player = state.player_or_none
    p = player.get("Player") if player is not None else None
    if p is None:
        return ("Ability", 0, 0)
    info = CONTENT.classes.get(p.class_id, {})
    ability = info.get("ability") or {}
    return (str(ability.get("name", "Ability")), 0, int(ability.get("cooldown", 0) or 0))


def text_width_progress(value: float, maximum: float, width: int = 10) -> Text:
    out = Text()
    ratio = max(0.0, min(1.0, value / max(1.0, maximum)))
    fill = int(round(ratio * width))
    out.append("█" * fill, style="#5ff0e0")
    out.append("░" * (width - fill), style="#354255")
    return out
