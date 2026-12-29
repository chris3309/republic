"""The families view: links, couples and feelings, derived from engine state."""

from __future__ import annotations

from conftest import make_sim
from republic.agents.citizen import Citizen, Relationship
from republic.api.families import MAX_OTHERS, family_overview
from republic.api.schemas import CoupleView, FamilyMember, FamilyOverview
from republic.demographics import births, partnership
from republic.housing.registry import shelter_id
from republic.simulation.engine import Simulation
from republic.simulation.state import Pregnancy


def couple_of(sim: Simulation) -> tuple[Citizen, Citizen]:
    a = sim.state.citizens[0]
    b = next(c for c in sim.state.citizens[1:] if not partnership.are_kin(a, c))
    for me, other, attachment in ((a, b, 0.8), (b, a, 0.5)):
        rel = me.relationship(other.id)
        rel.familiarity, rel.affinity, rel.trust, rel.attachment = 0.8, 0.7, 0.8, attachment
    partnership.form_partnership(sim, a, b)
    return a, b


def expect_child(sim: Simulation, a: Citizen, b: Citizen) -> Pregnancy:
    per_day = sim.clock.ticks_per_day
    return Pregnancy(
        id="test-preg",
        parent_ids=[a.id, b.id],
        home_id=a.home_id,
        conceived_tick=0,
        due_tick=9 * per_day,
    )


def person(view: FamilyOverview, c: Citizen) -> FamilyMember:
    return next(p for p in view.people if p.id == c.id)


def couple(view: FamilyOverview, a: Citizen, b: Citizen) -> CoupleView:
    found = [v for v in view.couples if sorted(v.partner_ids) == sorted((a.id, b.id))]
    assert len(found) == 1, "each couple is listed exactly once"
    return found[0]


def test_a_new_town_has_relatives_but_no_couples() -> None:
    sim = make_sim(population=20)
    view = family_overview(sim)
    assert len(view.people) == 20
    assert view.couples == []
    assert view.relatives, "founders sharing a surname and house are family"
    grouped = [pid for group in view.relatives for pid in group]
    assert len(grouped) == len(dict.fromkeys(grouped)), "nobody is in two groups"
    for group in view.relatives:
        members = [sim.citizens[pid] for pid in group]
        assert len({m.last_name for m in members}) == 1
        for m in members:
            assert sorted([m.id, *person(view, m).relative_ids]) == sorted(group)


def test_couple_with_children_and_feelings_both_ways() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = couple_of(sim)
    first = births.give_birth(sim, expect_child(sim, a, b), [a, b])
    second = births.give_birth(sim, expect_child(sim, a, b), [a, b])
    sim.state.pregnancies.append(expect_child(sim, a, b))
    a.relationship(b.id).affinity = 0.9
    b.relationship(a.id).affinity = 0.2

    view = family_overview(sim)
    pair = couple(view, a, b)
    assert pair.status == "together"
    assert pair.since_day == 0
    assert pair.children_ids == [first.id, second.id]
    assert pair.expecting_due_day == 9
    assert person(view, first).parent_ids == [a.id, b.id]
    assert person(view, first).occupation == "Infant"

    tie = next(t for t in person(view, a).ties if t.person_id == b.id)
    assert (tie.label, tie.affinity, tie.their_affinity) == ("partner", 0.9, 0.2)
    assert tie.attachment == 0.8
    labels = {t.person_id: t.label for t in person(view, first).ties}
    assert labels[a.id] == labels[second.id] == "family"
    # Children are exact links, so they are not mixed in with founders' relatives.
    assert first.id not in person(view, a).relative_ids
    assert all(first.id not in group for group in view.relatives)


def test_people_sleeping_rough_are_not_shown_as_housed() -> None:
    sim = make_sim(population=12, seed=4)
    c = sim.state.citizens[0]
    assert person(family_overview(sim), c).homeless is False
    c.home_id = shelter_id(sim)
    assert person(family_overview(sim), c).homeless is True


def test_separated_couple_stays_visible_as_former_partners() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = couple_of(sim)
    partnership.end_partnership(sim, a, b, "drifted apart")
    view = family_overview(sim)
    pair = couple(view, a, b)
    assert pair.status == "apart"
    assert pair.since_day is None and pair.same_home is False
    assert person(view, a).partner_id is None
    assert person(view, a).former_partner_ids == [b.id]
    assert next(t for t in person(view, a).ties if t.person_id == b.id).label == "former partner"

    partnership.form_partnership(sim, a, b)  # they try again
    view = family_overview(sim)
    assert couple(view, a, b).status == "together"
    assert person(view, a).former_partner_ids == []


def test_a_dead_parent_is_shown_but_has_no_feelings() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = couple_of(sim)
    child = births.give_birth(sim, expect_child(sim, a, b), [a, b])
    sim.die(a, "old age")
    view = family_overview(sim)
    assert couple(view, a, b).status == "widowed"
    gone = person(view, a)
    assert gone.alive is False and gone.died_day == 0
    assert gone.ties == []
    tie = next(t for t in person(view, child).ties if t.person_id == a.id)
    assert tie.their_affinity is None


def test_growing_close_needs_both_and_ends_with_a_partnership() -> None:
    sim = make_sim(population=12, seed=4)
    a = sim.state.citizens[0]
    b, c = [o for o in sim.state.citizens[1:] if not partnership.are_kin(a, o)][:2]
    a.relationship(b.id).attachment, b.relationship(a.id).attachment = 0.3, 0.2
    a.relationship(c.id).attachment, c.relationship(a.id).attachment = 0.9, 0.0  # one-sided

    close = family_overview(sim).growing_close
    assert [sorted(p.person_ids) for p in close] == [sorted((a.id, b.id))]
    assert dict(zip(close[0].person_ids, close[0].attachments, strict=True)) == {
        a.id: 0.3,
        b.id: 0.2,
    }

    partnership.form_partnership(sim, a, b)
    assert family_overview(sim).growing_close == []


def test_only_the_closest_friends_and_coldest_rivals_are_listed() -> None:
    sim = make_sim(population=20)
    me = sim.state.citizens[0]
    others = [c for c in sim.state.citizens[1:] if not partnership.are_kin(me, c)][:12]
    me.relationships = {
        o.id: Relationship(
            target_id=o.id, familiarity=0.9, affinity=(0.4 + i / 20) if i < 6 else -(0.3 + i / 20)
        )
        for i, o in enumerate(others)
    }
    ties = person(family_overview(sim), me).ties
    friends = [t for t in ties if t.label == "friend"]
    rivals = [t for t in ties if t.label == "rival"]
    assert [t.person_id for t in friends] == [o.id for o in reversed(others[:6])][:MAX_OTHERS]
    assert [t.person_id for t in rivals] == [o.id for o in reversed(others[6:])][:MAX_OTHERS]


def test_the_view_changes_nothing() -> None:
    sim = make_sim(population=12, seed=4)
    couple_of(sim)
    sim.run(sim.clock.ticks_per_day)
    before = sim.snapshot_json()
    family_overview(sim)
    assert sim.snapshot_json() == before
