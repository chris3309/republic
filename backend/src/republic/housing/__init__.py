"""Housing: home ownership, rent, sales, evictions and sleeping rough.

Hooks for other systems:

- `rules.set_rent_cap(sim, cap)` and `rules.set_evictions(sim, allowed)`
  change the market's runtime rules (an institution such as a council can
  call them); the rules are stored in the world state.
- `Lease.origin` records how a lease began, so agreements made in
  conversation can create or change leases and be checked later.
- Rent and sales are ledger transfers with reasons "rent" and
  "house_purchase" and the house id as `ref`, so taxes can be computed from
  the ledger without touching this package.
"""
