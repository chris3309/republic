"""Citizen-run businesses: founding, owner decisions, succession and bankruptcy.

The rules are documented in docs/SIMULATION_RULES.md §9 and
docs/DECISION_ENGINE.md (venture decision, owner pricing). In short:

- Once a day each adult who could afford it decides whether to start a
  business (a recorded decision over named factors, like family planning).
  A "yes" becomes a plan: a kind of business and a site (an empty lot or
  vacant premises). The citizen then has to go there; founding is an action
  the engine validates like any other, so two founders racing for one lot are
  resolved in the tick's priority order.
- Founding moves start-up capital from the founder's savings into the new
  business's account. Building on an empty lot uses raw materials bought from
  a workshop and consumed. Nothing is created.
- The owner works in their own business, sets its prices by a daily choice,
  takes draws from surplus cash, may put savings in when it runs short, and
  hires through the usual staffing rules.
- A business that stays insolvent is wound down: staff are let go, stock is
  sold off to other businesses (the rest goes to the owner), cash pays wage
  arrears first and the rest goes to the owner, and the premises stand vacant
  for the next founder. Every step is a ledger transaction and an event.

Random draws use the `business` stream only.
"""

from republic.economy.closure import owner_died, wind_down
from republic.economy.founding import (
    capital_for,
    daily_ventures,
    found,
    free_sites,
    funds_needed,
    opportunity,
    owned_by,
    validate_founding,
)
from republic.economy.ownership import (
    check_insolvency,
    owner_draws,
    owner_price,
    settle_accounts,
)

__all__ = [
    "capital_for",
    "check_insolvency",
    "daily_ventures",
    "found",
    "free_sites",
    "funds_needed",
    "opportunity",
    "owned_by",
    "owner_died",
    "owner_draws",
    "owner_price",
    "settle_accounts",
    "validate_founding",
    "wind_down",
]
