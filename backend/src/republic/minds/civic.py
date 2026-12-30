"""Model minds in public life: their view of the council, what to propose, how to vote.

Taking a view and choosing a proposal happen in the morning. Votes come up at
the meeting; a vote stays open until members who are still thinking have
decided (institutions/civics.py), so a slow model has its say too.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.agents.observe_choices import civic_observation
from republic.institutions import civics
from republic.minds.registry import (
    Data,
    DecisionKind,
    Option,
    Priority,
    Question,
    Verdict,
    register,
)
from republic.minds.words import Words, bond, considerations, count

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

MOST_PROPOSALS = 5

VIEW: Words = {
    "grievance": ("Things have been going badly for you.", ""),
    "status": ("You would like to be someone in this town.", ""),
    "civic_duty": ("You feel people should do their part for the town.", ""),
    "compassion": ("You care about people who are worse off.", ""),
    "distrust": ("", "You do not like others deciding for you."),
    "self_interest": ("", "You are doing fine and would rather not pay for others."),
    "approval": ("The council's laws have done you good.", "The council's laws have hurt you."),
    "stake": ("The council's laws matter to you.", ""),
    "friends_inside": ("Friends of yours are members.", ""),
    "leader": ("You lead the council.", ""),
    "insecurity": ("Things get stolen here, and someone should see to it.", ""),
}
# What a law would mean to someone: when it speaks for the law, and against it.
LAW: Words = {
    "own_food_bill": ("your food would cost less", "your food would cost more"),
    "own_tax_bill": ("you would keep more of your wage", "it would take part of your wage"),
    "solidarity": ("it would do the town good", "you would rather not pay for others"),
    "funds_aid": ("it pays for help you count on", "it takes money from help you count on"),
    "cheaper_food": ("your food would cost less", "your food would cost more"),
    "shortage_risk": ("the shops would fill up again", "the shops might run out of food"),
    "empty_shelves": ("the shops have been empty under it", "the shops are empty as it is"),
    "fairness": ("it seems fair to you", "it seems unfair to you"),
    "own_wage": ("you would earn more", "you would earn less"),
    "job_risk": ("jobs would be safer", "it might cost people their jobs"),
    "own_relief": ("you would get money from it", "you would lose money you get now"),
    "own_meals": ("you would get meals from it", "you would lose meals you get now"),
    "compassion": ("it would help people in need", "you do not think much of handouts"),
    "funding": ("it would save money the town lacks", "nothing pays for it"),
    "tax_payer": ("you would pay less for others", "you would be paying for others"),
    "safety": ("it would make thieves think twice", "thieves would have it easier"),
    "severity": ("thieves deserve no less", "it is hard on people who may be in need"),
    "own_thefts": ("it would be good for you if you are caught", "it could hit you as well"),
    "redress": ("you might get back what you lost", "you would not get back what you lost"),
    "mercy": ("nobody should die for stealing", "nobody should die for stealing"),
    "own_people": ("it has hit people you care about", "it has hit people you care about"),
    "own_job": ("you could do with that work", "that work would be gone"),
    "own_hunger": ("you may need it yourself", "you would lose it when you need it"),
    "victims": ("it is fairer to those who were robbed", "it is unfair to those who were robbed"),
    "proposer": ("you like the person who proposes it", "you do not like who proposes it"),
}


# -- the council ---------------------------------------------------------------


def _ask_view(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    known = civic_observation(sim, c)
    if known is None or c.civic is None:
        return None
    join, support = "", "stay out of it, though you are glad there is one"
    oppose = "stay out of it; the town would be better off without one"
    text = "Do you join the town council?"
    if known.member:
        inst = civics.council(sim)
        if inst is None or not civics.may_leave(inst, c):
            return None
        text = "Do you stay in the town council?"
        options = [Option(civics.SUPPORT, "stay a member"), Option(civics.LEAVE, "leave it")]
    else:
        if known.council_id is not None:
            join = "go and join it"
        else:
            text = "The town has no council. Do you want one?"
            support = "you like the idea but leave it to others"
            oppose = "no, the town is better off without one"
            if known.may_start:
                join = "yes, go and gather signatures to found one"
            elif known.drive_id is not None:
                join = "yes, go and sign up for the one being founded"
        if not join:
            return None  # there is nothing they could do about it today
        options = [
            Option(civics.JOIN, join),
            Option(civics.SUPPORT, support),
            Option(civics.OPPOSE, oppose),
        ]
    return Question(
        text=text, options=options, considerations=considerations(c.civic.factors, VIEW)
    )


def _decide_view(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    return civics.made_up_mind(sim, c, verdict.choice, verdict.by)


register(
    DecisionKind(
        "council_view", "Backing the council", Priority.LIFE, 1, 30, _ask_view, _decide_view
    )
)


# -- proposals --------------------------------------------------------------------


def _ask_proposal(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    inst = civics.council(sim)
    if inst is None:
        return None
    options = [Option(civics.NOTHING, "propose nothing today")]
    for proposal, _, factors in civics.proposals(sim, inst, c)[:MOST_PROPOSALS]:
        reasons = considerations(factors, LAW, most=2)
        remark = f" ({'; '.join(reasons)})" if reasons else ""
        options.append(Option(proposal.key, proposal.title().lower() + remark))
    laws = [law.title.lower() for law in inst.laws]
    return Question(
        text="What do you want to propose at today's council meeting?",
        options=options,
        facts=[f"The council has {count(inst.balance, 'credit')}."],
        considerations=[f"Laws in force: {', '.join(laws) if laws else 'none'}."],
    )


def _decide_proposal(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    inst = civics.council(sim)
    if inst is None or c.civic is None or inst.last_meeting_day == sim.clock.day:
        return False
    # Without an answer they make up their minds at the meeting, by the rules.
    if verdict.by in ("model", "cache"):
        c.civic.proposal = verdict.choice
    return True


register(
    DecisionKind(
        "propose_law", "Proposing a law", Priority.LIFE, 1, 20, _ask_proposal, _decide_proposal
    )
)


# -- votes -------------------------------------------------------------------------


def _ask_vote(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    found = civics.open_ballot(sim, str(data["council"]), int(str(data["ballot"])))
    if found is None:
        return None
    inst, ballot = found
    proposer = sim.citizens[ballot.proposer_id]
    proposal = civics.on_the_ballot(inst, ballot)
    _, factors = civics.vote_factors(sim, inst, c, proposal, proposer)
    reasons = [s[0].upper() + s[1:] + "." for s in considerations(factors, LAW, most=4)]
    return Question(
        text=f"{proposer.name} proposes to {ballot.title[0].lower()}{ballot.title[1:]}. "
        "How do you vote?",
        topic=ballot.title,
        options=[Option("yes", "yes"), Option("no", "no"), Option("abstain", "abstain")],
        facts=[f"The council has {count(inst.balance, 'credit')}."],
        considerations=[*reasons, bond(sim, c, proposer.id)],
    )


def _vote(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    council, ballot = str(data["council"]), int(str(data["ballot"]))
    return civics.late_vote(sim, c, council, ballot, verdict.choice)


register(DecisionKind("vote", "Voting on a law", Priority.LIFE, 4, 40, _ask_vote, _vote))
