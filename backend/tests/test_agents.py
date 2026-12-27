"""Needs, movement, invalid actions and social behaviour."""

from __future__ import annotations

from conftest import make_sim
from republic.agents.actions import Action, ActionKind
from republic.agents.citizen import Activity
from republic.agents.needs import update_needs
from republic.events.models import EventType
from republic.world.grid import Grid, LocationKind
from republic.world.pathfinding import Pathfinder


def test_hunger_rises_over_time() -> None:
    sim = make_sim()
    c = sim.state.citizens[0]
    c.needs.hunger = 10
    c.activity = Activity.IDLE
    for _ in range(8):
        update_needs(c, sim.cfg)
    assert c.needs.hunger > 10
    asleep = sim.state.citizens[1]
    asleep.needs.hunger = 10
    asleep.activity = Activity.SLEEPING
    for _ in range(8):
        update_needs(asleep, sim.cfg)
    assert 10 < asleep.needs.hunger < c.needs.hunger  # slower while asleep


def test_starvation_damages_health() -> None:
    sim = make_sim()
    c = sim.state.citizens[0]
    c.needs.hunger = 100
    health = c.needs.health
    update_needs(c, sim.cfg)
    assert c.needs.health < health


def test_energy_recovers_while_sleeping_and_drains_awake() -> None:
    sim = make_sim()
    c = sim.state.citizens[0]
    c.needs.energy = 30
    c.activity = Activity.SLEEPING
    for _ in range(10):
        update_needs(c, sim.cfg)
    assert c.needs.energy > 50
    c.activity = Activity.WORKING
    before = c.needs.energy
    update_needs(c, sim.cfg)
    assert c.needs.energy < before


def test_citizen_sleeps_at_home_and_recovers() -> None:
    sim = make_sim()
    c = sim.state.citizens[0]
    c.needs.energy = 20
    c.location_id = c.home_id
    c.position = sim.locations[c.home_id].entrance
    sim.inject_action(Action(citizen_id=c.id, kind=ActionKind.SLEEP))
    sim.step()
    assert c.activity == Activity.SLEEPING
    sim.step()  # needs update before actions, so recovery shows on the next tick
    assert c.activity == Activity.SLEEPING
    assert c.needs.energy > 20


def test_sleeping_away_from_home_is_rejected() -> None:
    sim = make_sim()
    c = sim.state.citizens[0]
    c.location_id = sim.first_location(LocationKind.PARK).id
    sim.inject_action(Action(citizen_id=c.id, kind=ActionKind.SLEEP))
    result = sim.step()
    assert any(e.type == EventType.ACTION_REJECTED and c.id in e.actor_ids for e in result.events)


def test_movement_stays_on_passable_tiles_and_moves_step_by_step() -> None:
    sim = make_sim()
    grid = sim.state.town.grid
    last = {c.id: c.position for c in sim.state.citizens}
    max_step = sim.movement_points()
    for _ in range(200):
        sim.step()
        for c in sim.state.citizens:
            x, y = c.position
            assert grid.passable(x, y)
            px, py = last[c.id]
            assert abs(x - px) + abs(y - py) <= max_step + 3
            last[c.id] = c.position


def test_citizens_travel_to_locations() -> None:
    sim = make_sim()
    c = sim.state.citizens[0]
    square = sim.first_location(LocationKind.SQUARE)
    for _ in range(40):
        sim.inject_action(Action(citizen_id=c.id, kind=ActionKind.MOVE, location_id=square.id))
        sim.step()
        if c.location_id == square.id:
            break
    assert c.location_id == square.id
    assert square.contains(c.position)


def test_pathfinder_reports_unreachable_goal() -> None:
    rows = [
        "ggggg",
        "gtttg",
        "gtgtg",
        "gtttg",
        "ggggg",
    ]
    pf = Pathfinder(Grid(width=5, height=5, rows=rows))
    assert pf.path((0, 0), (2, 2)) is None
    assert pf.path((0, 0), (4, 4)) is not None
    assert pf.path((0, 0), (0, 0)) == ()
    assert pf.path((0, 0), (9, 9)) is None


def test_unreachable_destination_fails_travel() -> None:
    sim = make_sim()
    c = sim.state.citizens[0]
    park = sim.first_location(LocationKind.PARK)
    # Wall the park off by replacing its rows' tiles with trees in a fresh pathfinder.
    rows = [list(r) for r in sim.state.town.grid.rows]
    for y in range(park.y - 1, park.y + park.height + 1):
        for x in range(park.x - 1, park.x + park.width + 1):
            if not park.contains((x, y)):
                rows[y][x] = "t"
    grid = Grid(
        width=sim.state.town.grid.width,
        height=sim.state.town.grid.height,
        rows=["".join(r) for r in rows],
    )
    sim.pathfinder = Pathfinder(grid)
    sim.inject_action(Action(citizen_id=c.id, kind=ActionKind.MOVE, location_id=park.id))
    result = sim.step()
    assert any(e.type == EventType.TRAVEL_FAILED and c.id in e.actor_ids for e in result.events)
    assert c.travel is None


def test_invalid_actions_are_rejected_without_state_change() -> None:
    sim = make_sim()
    c = next(c for c in sim.state.citizens if c.employer_id is None)
    other = sim.state.citizens[-1]
    balance, food = c.balance, c.food
    bad = [
        Action(citizen_id=c.id, kind=ActionKind.WORK, business_id="biz-farm"),
        Action(citizen_id=c.id, kind=ActionKind.QUIT),
        Action(citizen_id=c.id, kind=ActionKind.MOVE, location_id="nowhere"),
        Action(citizen_id=c.id, kind=ActionKind.FORAGE),
        Action(citizen_id=c.id, kind=ActionKind.APPLY, business_id="biz-does-not-exist"),
        Action(citizen_id=c.id, kind=ActionKind.TALK, target_citizen_id=c.id),
        Action(citizen_id=c.id, kind=ActionKind.BUY, business_id="biz-farm", quantity=1),
    ]
    if other.location_id != c.location_id:
        bad.append(Action(citizen_id=c.id, kind=ActionKind.TALK, target_citizen_id=other.id))
    for action in bad:
        sim.inject_action(action)
        result = sim.step()
        assert any(
            e.type == EventType.ACTION_REJECTED and c.id in e.actor_ids for e in result.events
        ), action
        assert c.employer_id is None
    assert c.balance == balance
    assert c.food <= food


def test_citizens_meet_and_form_directional_relationships() -> None:
    sim = make_sim(seed=2)
    sim.run(96 * 3)
    asymmetric = 0
    pairs = 0
    for c in sim.state.citizens:
        for oid, rel in c.relationships.items():
            back = sim.citizens[oid].relationships.get(c.id)
            if back is None:
                continue
            pairs += 1
            if abs(rel.affinity - back.affinity) > 1e-6:
                asymmetric += 1
    assert pairs > 0
    assert asymmetric > 0
    assert sim.log.counts.get("introduced", 0) > 0


def test_gossip_carries_provenance() -> None:
    sim = make_sim(seed=2)
    sim.run(96 * 3)
    hearsay = [
        b for c in sim.state.citizens for b in c.beliefs.values() if b.source.value == "hearsay"
    ]
    assert hearsay
    assert all(b.source_citizen_id is not None and b.hops >= 1 for b in hearsay)
