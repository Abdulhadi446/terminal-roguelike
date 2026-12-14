"""Turn/energy scheduler: advance_turn, tick_world, can_player_act.

Energy system: 100 energy = 1 action. Player starts at 100.
Player action subtracts cost, then world ticks until player >= 100.
Monsters act at >= 100 energy (subtract 100, call monster_act, cap actions/tick).
World ticks: statuses, cooldowns, regen, torch, hunger, physics, FOV.
Stops on death/victory. Cap total ticks to avoid infinite loops.
"""
from __future__ import annotations

from game.core.rules import effective_stat
from game.core.state import GameState
from game.core.ecs import Entity
from game.entities.components import Actor, Player, StatusSet, Stats
from game.systems.status import tick_statuses


def can_player_act(state: GameState) -> bool:
    """Check if player has enough energy to act."""
    if state.dead or state.victory:
        return False
    player = state.player
    actor = player.components.get("Actor")
    if not isinstance(actor, Actor):
        return False
    return actor.energy >= 100


def advance_turn(state: GameState, cost: int = 100) -> None:
    """Advance the turn after a player action.

    Subtracts cost from player energy, increments player_turns,
    then ticks the world until player has >= 100 energy.
    """
    if state.dead or state.victory:
        return

    player = state.player
    actor = player.components.get("Actor")
    if not isinstance(actor, Actor):
        return

    # Spend energy
    actor.energy = max(0, actor.energy - cost)
    state.player_turns += 1

    # Tick world until player can act again
    max_ticks = 1000  # Safety cap
    ticks = 0
    while actor.energy < 100 and not state.dead and not state.victory and ticks < max_ticks:
        tick_world(state, 1)
        ticks += 1

    # Ensure player has at least some energy (should be >= 100 after loop)
    if actor.energy < 100:
        actor.energy = 100


def tick_world(state: GameState, ticks: int = 1) -> None:
    """Advance world by N ticks.

    Each tick:
    - Increment state.turn
    - Add each actor's effective Speed to energy
    - Monsters with >= 100 energy act (subtract 100, call monster_act, cap at 3 actions/tick)
    - Tick statuses, cooldowns, regen, torch fuel, hunger
    - Call physics.tick_environment
    - Recompute FOV
    - Stop on death/victory
    """
    for _ in range(ticks):
        if state.dead or state.victory:
            break

        state.turn += 1

        # Energy gain for all actors
        for entity in list(state.entities.values()):
            if not entity.alive:
                continue
            actor = entity.components.get("Actor")
            if not isinstance(actor, Actor):
                continue
            speed = effective_stat(state, entity, "speed")
            actor.energy += speed

        # Monster actions (cap at 3 per monster per tick to prevent runaway)
        for entity in list(state.entities.values()):
            if not entity.alive or entity.kind != "monster":
                continue
            actor = entity.components.get("Actor")
            if not isinstance(actor, Actor):
                continue

            actions_this_tick = 0
            while actor.energy >= 100 and actions_this_tick < 3 and not state.dead and not state.victory:
                actor.energy -= 100
                actions_this_tick += 1
                from game.systems.ai import monster_act
                monster_act(state, entity)

        # Player energy cap (prevent overflow)
        player_actor = state.player.components.get("Actor")
        if isinstance(player_actor, Actor):
            player_actor.energy = min(player_actor.energy, 200)

        # Tick statuses for all entities
        for entity in list(state.entities.values()):
            if not entity.alive:
                continue
            tick_statuses(state, entity)

        # Tick cooldowns (Player and AI)
        player = state.player
        player_comp = player.components.get("Player")
        if isinstance(player_comp, Player):
            for key in list(player_comp.cooldowns.keys()):
                player_comp.cooldowns[key] = max(0, player_comp.cooldowns[key] - 1)
                if player_comp.cooldowns[key] == 0:
                    del player_comp.cooldowns[key]

        for entity in list(state.entities.values()):
            if not entity.alive or entity.kind != "monster":
                continue
            ai = entity.components.get("AI")
            if ai and hasattr(ai, "cooldowns"):
                for key in list(ai.cooldowns.keys()):
                    ai.cooldowns[key] = max(0, ai.cooldowns[key] - 1)
                    if ai.cooldowns[key] == 0:
                        del ai.cooldowns[key]

        # Regen component
        for entity in list(state.entities.values()):
            if not entity.alive:
                continue
            regen = entity.components.get("Regen")
            if regen:
                stats = entity.components.get("Stats")
                if stats:
                    if regen.hp_per_tick > 0:
                        stats.hp = min(stats.max_hp, stats.hp + regen.hp_per_tick)
                    if regen.mp_per_tick > 0:
                        stats.mp = min(stats.max_mp, stats.mp + regen.mp_per_tick)

        # Torch fuel
        if isinstance(player_comp, Player):
            if player_comp.torch_fuel > 0:
                player_comp.torch_fuel = max(0, player_comp.torch_fuel - 1)

        # Hunger
        if isinstance(player_comp, Player):
            player_comp.hunger = max(0, player_comp.hunger - 1)
            if player_comp.hunger <= 0:
                stats = player.components.get("Stats")
                if stats:
                    stats.hp = max(1, stats.hp - 1)
                    if stats.hp <= 0:
                        from game.systems.combat import kill
                        kill(state, player, cause="starvation")

        # Carried item tick (regen etc.)
        try:
            from game.systems.items import tick_carried
            tick_carried(state)
        except Exception:
            pass

        # Physics/environment (lazy import)
        try:
            from game.world.physics import tick_environment
            tick_environment(state)
        except Exception:
            pass
        # FOV recompute (lazy import)
        try:
            from game.world.fov import compute_fov
            compute_fov(state)
        except Exception:
            pass  # FOV not yet implemented

        # Check for death/victory after all systems
        if state.dead or state.victory:
            break