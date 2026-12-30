"""Ready-made experiments.

Each preset is an ordinary `ExperimentSpec`; `republic experiment show NAME`
prints it as JSON to copy and edit. The engine has no scripted outcomes:
every preset only changes starting conditions or rules and lets the town
respond. `limitations` says what each one cannot capture yet.
"""

from __future__ import annotations

from collections.abc import Callable

from pydantic import JsonValue

from republic.experiments.spec import (
    Arm,
    ExperimentSpec,
    NudgeTrait,
    Redistribute,
    ReputationImmune,
    SetConfig,
    SetDeposit,
    SplitLanguages,
)

COMMON_LIMITS = (
    "Tier 3 runs on the mock provider, so citizens' rare deliberate choices are rule-based."
)

# Theft is off unless a run asks for it (simulation/config.py `CrimeConfig`).
THEFT: dict[str, JsonValue] = {"crime.enabled": True}

# Plenty of wild food that regrows fast and is quick to gather (defaults: 6 per
# citizen, 0.8 a day per citizen, 0.3 food per tick of foraging).
EDEN = {
    "economy.wild_food_capacity_per_capita": 60,
    "economy.wild_food_regrowth_per_capita_per_day": 12.0,
    "economy.forage_food_per_tick": 1.2,
}


def garden_of_eden() -> ExperimentSpec:
    return ExperimentSpec(
        name="garden_of_eden",
        title="Garden of Eden",
        question="What do people do when nature gives them all the food they need, "
        "and what happens when it stops?",
        description="In Eden the woods hold ten times the wild food, regrow fifteen times "
        "as fast and take a quarter of the time to gather. In the Fall arm the garden "
        "returns to normal on day 30.",
        arms=[
            Arm(name="baseline", description="The default town."),
            Arm(name="eden", description="Abundant wild food all along.", overrides=dict(EDEN)),
            Arm(
                name="fall",
                description="Eden until day 30, then the woods return to normal.",
                overrides=dict(EDEN),
                interventions=[
                    SetDeposit(
                        day=30,
                        resource="wild_food",
                        capacity_per_capita=6,
                        regrowth_per_capita_per_day=0.8,
                        note="the Fall",
                    ),
                    SetConfig(day=30, path="economy.forage_food_per_tick", value=0.3),
                ],
            ),
        ],
        focus=[
            "population",
            "deaths_starvation",
            "avg_hunger",
            "employed",
            "unemployment_rate",
            "food_price",
            "businesses",
            "gini",
            "mean_trust",
            "councils",
        ],
        limitations=[
            COMMON_LIMITS,
            "Food and houses are the only things to buy, so freed time has little to go to: "
            "there is no leisure, art or other goods.",
            "Foraging still takes time and travel to the woods; nobody stores a harvest for "
            "later beyond what they carry.",
        ],
    )


def tower_of_babel() -> ExperimentSpec:
    return ExperimentSpec(
        name="tower_of_babel",
        title="Tower of Babel",
        question="What happens to a town when its people suddenly stop understanding each other?",
        description="On day 20 households are dealt into four languages. People who speak "
        "different languages can no longer hold a conversation, so they cannot pass on "
        "news, make deals or grow friendships; they can still work, trade at shops and "
        "read the notice board.",
        arms=[
            Arm(name="baseline", description="One language for everyone."),
            Arm(
                name="babel",
                description="Four languages from day 20.",
                interventions=[SplitLanguages(day=20, count=4, note="the tower falls")],
            ),
        ],
        focus=[
            "friendships",
            "mean_trust",
            "agreements_made",
            "promise_keep_rate",
            "partnerships",
            "births",
            "councils",
            "council_members",
            "laws_in_force",
            "population",
        ],
        limitations=[
            COMMON_LIMITS,
            "Languages cannot be learned and nobody translates; children speak their "
            "household's language.",
            "A council keeps meeting across languages: votes and meetings do not need a "
            "shared language yet.",
        ],
    )


def ring_of_gyges() -> ExperimentSpec:
    return ExperimentSpec(
        name="ring_of_gyges",
        title="Ring of Gyges",
        question="If one person could break their word with no one ever holding it against "
        "them, would they, and would it make them richer?",
        description="The first founding citizen wears the ring from day 0: their broken "
        "promises leave how others see them untouched, and their own choices to make and "
        "keep promises leave their reputation out. A second arm gives everyone the ring.",
        subjects=[0],
        arms=[
            Arm(name="baseline", description="Nobody wears the ring."),
            Arm(
                name="ring",
                description="The first founding citizen wears the ring.",
                interventions=[ReputationImmune(citizens=[0])],
            ),
            Arm(
                name="everyone",
                description="Every founding citizen wears the ring.",
                interventions=[ReputationImmune(everyone=True)],
            ),
        ],
        focus=[
            "promises_broken",
            "promises_kept",
            "promise_keep_rate",
            "agreements_made",
            "mean_trust",
            "friendships",
            "gini",
            "population",
        ],
        limitations=[
            COMMON_LIMITS,
            "Broken promises are the only wrong a citizen can do here. For theft, see the "
            "preset ring_of_gyges_with_theft.",
            "Children born later do not wear the ring, even in the everyone arm.",
        ],
    )


def veil_of_ignorance() -> ExperimentSpec:
    return ExperimentSpec(
        name="veil_of_ignorance",
        title="Veil of Ignorance",
        question="Not knowing who you would be born as, which town would you choose?",
        description="Four towns that differ in their rules. The report ranks them the way "
        "Rawls suggests choosing behind the veil: first by how the people who started "
        "poorest fared, then by how the worst-off person ends up.",
        arms=[
            Arm(name="baseline", description="Unequal start; citizens may found a council."),
            Arm(
                name="equal_start",
                description="Everyone starts with the same savings.",
                overrides={"economy.initial_wealth_distribution": "equal"},
            ),
            Arm(name="no_government", description="No council can exist.", government="off"),
            Arm(
                name="philosopher_king",
                description="The wisest, most benevolent adult rules by decree.",
                government="philosopher_king",
            ),
        ],
        rank_by=["poorest_start_survival", "worst_off_balance", "survival_rate"],
        focus=[
            "poorest_start_survival",
            "worst_off_balance",
            "p10_balance",
            "bottom_20_wealth_share",
            "survival_rate",
            "median_balance",
            "gini",
            "deaths_starvation",
        ],
        limitations=[
            COMMON_LIMITS,
            "The veil is the reader's, not the citizens': citizens still judge laws from "
            "their own position. Choosing rules behind a veil inside the simulation would "
            "need a new kind of vote.",
        ],
    )


def ring_of_gyges_with_theft() -> ExperimentSpec:
    return ExperimentSpec(
        name="ring_of_gyges_with_theft",
        title="Ring of Gyges with theft",
        question="If one person could take whatever they liked and never be named for it, "
        "would they, and who would be blamed instead?",
        description="People can steal in all three towns. In the second, the first founding "
        "citizen wears the ring from day 0: nobody who sees them steal can say who it was, so "
        "they are never suspected or fined, and they know it. In the third, everyone wears it.",
        subjects=[0],
        arms=[
            Arm(name="baseline", description="Nobody wears the ring.", overrides=dict(THEFT)),
            Arm(
                name="ring",
                description="The first founding citizen wears the ring.",
                overrides=dict(THEFT),
                interventions=[ReputationImmune(citizens=[0])],
            ),
            Arm(
                name="everyone",
                description="Every founding citizen wears the ring.",
                overrides=dict(THEFT),
                interventions=[ReputationImmune(everyone=True)],
            ),
        ],
        focus=[
            "thefts",
            "theft_worth",
            "thefts_detected",
            "wrongly_blamed",
            "theft_fines",
            "promises_broken",
            "mean_trust",
            "gini",
        ],
        limitations=[
            COMMON_LIMITS,
            "The first founder may happen to be honest or greedy: with few seeds, look at each "
            "of them and not only at the mean.",
            "Children born later do not wear the ring, even in the everyone arm.",
        ],
    )


def state_of_nature() -> ExperimentSpec:
    return ExperimentSpec(
        name="state_of_nature",
        title="State of Nature",
        question="How do people who can steal from each other fare without government, a "
        "property market or new enterprise?",
        description="People can steal in all three towns. In the first they may found a council "
        "and pass laws against it; in the second no council can form; the third is a state of "
        "nature with no government, no ownership or rent of houses and no citizen-run "
        "businesses. There, only what people think of each other holds anyone back.",
        arms=[
            Arm(
                name="baseline",
                description="The default town, with theft.",
                overrides=dict(THEFT),
            ),
            Arm(
                name="no_government",
                description="No council can exist.",
                government="off",
                overrides=dict(THEFT),
            ),
            Arm(
                name="state_of_nature",
                description="No government, no housing market, no new businesses.",
                government="off",
                overrides={**THEFT, "housing.enabled": False, "businesses.enabled": False},
            ),
        ],
        focus=[
            "thefts",
            "theft_worth",
            "wrongly_blamed",
            "mean_trust",
            "population",
            "survival_rate",
            "deaths_starvation",
            "gini",
            "worst_off_balance",
            "promise_keep_rate",
            "unemployment_rate",
            "food_price",
        ],
        limitations=[
            COMMON_LIMITS,
            "People can steal but not use force: there is no violence and no fighting over land, "
            "so this is not yet a war of all against all.",
            "The town's founding farm, grocery and workshop always exist and nobody owns them.",
        ],
    )


def automation() -> ExperimentSpec:
    return ExperimentSpec(
        name="automation",
        title="Automation",
        question="What happens to work and wages when machines make farm and workshop "
        "workers four times as productive?",
        description="On day 20 each farm and workshop worker starts producing four times "
        "as much. Businesses staff to match demand, so they need fewer people.",
        arms=[
            Arm(name="baseline", description="Today's productivity."),
            Arm(
                name="automation",
                description="Four times the output per worker from day 20.",
                interventions=[
                    SetConfig(
                        day=20,
                        path="economy.farm_food_per_worker_tick",
                        factor=4.0,
                        note="machines arrive",
                    ),
                    SetConfig(day=20, path="economy.workshop_raw_per_worker_tick", factor=4.0),
                ],
            ),
        ],
        focus=[
            "unemployment_rate",
            "employed",
            "average_daily_wage",
            "food_price",
            "median_balance",
            "gini",
            "owner_mean_balance",
            "deaths_starvation",
            "businesses",
        ],
        limitations=[
            COMMON_LIMITS,
            "The machines cost nothing and nobody has to buy or maintain them.",
            "Food is the main product, and people eat only so much, so extra output mostly "
            "lowers prices and staff.",
        ],
    )


def philosopher_king() -> ExperimentSpec:
    return ExperimentSpec(
        name="philosopher_king",
        title="Philosopher King",
        question="Does a town do better ruled by its wisest citizen, an ordinary one, a "
        "council of its own making, or nobody?",
        description="Four governments. The philosopher king is the adult with the highest "
        "mix of wisdom (openness, conscientiousness, curiosity) and benevolence (empathy, "
        "honesty, agreeableness); the ruler arm crowns the first founding citizen instead.",
        arms=[
            Arm(name="baseline", description="Citizens may found a council.", government="free"),
            Arm(
                name="philosopher_king",
                description="The wisest adult rules.",
                government="philosopher_king",
            ),
            Arm(name="ruler", description="An ordinary citizen rules.", government="ruler"),
            Arm(name="no_government", description="No council can exist.", government="off"),
        ],
        focus=[
            "laws_in_force",
            "laws_enacted",
            "treasury",
            "aid_paid_total",
            "taxes_collected_total",
            "survival_rate",
            "deaths_starvation",
            "median_balance",
            "gini",
            "food_price",
        ],
        limitations=[
            COMMON_LIMITS,
            "Rulers choose from the same six laws as councils and judge them from their own "
            "position and character; there is no corruption, succession fight or overthrow.",
        ],
    )


def great_reset() -> ExperimentSpec:
    return ExperimentSpec(
        name="great_reset",
        title="Great Reset",
        question="If everyone's money were made equal on one day, how fast would inequality "
        "come back?",
        description="On day 30 every living citizen's savings are pooled and shared out "
        "equally, through the ledger. Houses and businesses stay with their owners.",
        arms=[
            Arm(name="baseline", description="No reset."),
            Arm(
                name="reset",
                description="Savings made equal on day 30.",
                interventions=[Redistribute(day=30, share=1.0, note="the great reset")],
            ),
        ],
        focus=[
            "gini",
            "gini_net_worth",
            "median_balance",
            "worst_off_balance",
            "bottom_20_wealth_share",
            "deaths_starvation",
            "unemployment_rate",
            "businesses_founded",
            "home_ownership_rate",
        ],
        limitations=[
            COMMON_LIMITS,
            "Only money is shared out; houses, businesses and food stay where they were.",
            "Citizens do not expect the reset or remember it as a policy; they only notice "
            "their own new balance.",
        ],
    )


def free_will() -> ExperimentSpec:
    return ExperimentSpec(
        name="free_will",
        title="Free Will",
        question="Rewind the town and run it again: does history repeat? And if one person "
        "is a hair more outgoing, does everything change?",
        description="The replay arm changes nothing, so it should match the baseline exactly, "
        "event for event. The nudge arm makes the first founding citizen's extraversion "
        "0.001 higher on day 0. The report shows the day each nudged run first differs.",
        subjects=[0],
        arms=[
            Arm(name="baseline", description="The town as it is."),
            Arm(name="replay", description="Exactly the same town again."),
            Arm(
                name="nudge",
                description="One citizen a hair more outgoing.",
                interventions=[NudgeTrait(citizen=0, trait="extraversion", delta=0.001)],
            ),
        ],
        focus=[
            "population",
            "births",
            "partnerships",
            "friendships",
            "gini",
            "councils",
            "laws_in_force",
            "businesses",
        ],
        limitations=[
            COMMON_LIMITS,
            "The engine is deterministic: here free will can only mean how much a tiny "
            "difference in who someone is changes what happens, not a choice outside cause "
            "and effect.",
        ],
    )


def minds() -> ExperimentSpec:
    # Every second founder, for towns of up to 200. Citizens are drawn one after
    # another from the same stream, so the two halves are alike on average.
    even, odd = list(range(0, 200, 2)), list(range(1, 200, 2))
    return ExperimentSpec(
        name="minds",
        title="Minds",
        question="Do citizens whose decisions a model makes fare differently from the "
        "neighbours who go by the rules?",
        description="The same town twice. In the baseline everyone decides by the rules. In the "
        "other arm every second founder has a model mind: it makes their bigger decisions, plans "
        "their mornings and words what they learn. The rules of the world are the same for all. "
        "The groups below are the same people in both arms.",
        population=30,
        days=30,
        seeds=[1, 2, 3],
        groups={"even_founders": even, "odd_founders": odd},
        arms=[
            Arm(
                name="all_rules",
                description="Everyone goes by the rules.",
                # Here nobody may use a model, whatever provider the experiment
                # runs with: neither in a crisis nor to speak. In the other arm
                # the model is for model minds only.
                overrides={
                    "cognition.global_daily_budget": 0,
                    "cognition.provider": "mock",
                    "conversation.model_share": 0.0,
                },
            ),
            Arm(
                name="half_model",
                description="Every second founder (the even ones) has a model mind.",
                overrides={
                    "cognition.global_daily_budget": 0,
                    "minds.founders": list(even),
                    "minds.wait": True,
                },
            ),
        ],
        focus=[
            "population",
            "median_balance",
            "gini",
            "friendships",
            "mean_trust",
            "promise_keep_rate",
            "businesses_founded",
            "councils",
        ],
        limitations=[
            "On the mock provider a model mind follows the rules' own choice three times out of "
            "four and picks at random otherwise. That tests the machinery; it says nothing about "
            "how a real model would live. For that, set `cognition.provider` in the second arm "
            "and pass --allow-models.",
            "The two halves live in one town, so what one half does also changes the other's "
            "life. Compare each group with the same people in the baseline as well.",
        ],
    )


PRESETS: dict[str, Callable[[], ExperimentSpec]] = {
    "garden_of_eden": garden_of_eden,
    "tower_of_babel": tower_of_babel,
    "ring_of_gyges": ring_of_gyges,
    "ring_of_gyges_with_theft": ring_of_gyges_with_theft,
    "veil_of_ignorance": veil_of_ignorance,
    "state_of_nature": state_of_nature,
    "automation": automation,
    "philosopher_king": philosopher_king,
    "great_reset": great_reset,
    "free_will": free_will,
    "minds": minds,
}


def preset(name: str) -> ExperimentSpec:
    key = name.lower().replace("-", "_").replace(" ", "_")
    if key not in PRESETS:
        raise KeyError(f"unknown preset {name!r}; choose from {', '.join(PRESETS)}")
    return PRESETS[key]()
