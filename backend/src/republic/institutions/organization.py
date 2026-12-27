"""Organizations: the common base for businesses and future institutions.

An organization has members, optional leadership, rules, resources (a ledger
account), objectives and a record of what it has done. The MVP has one kind,
`Business` (see republic.economy.business). Councils, parties, courts, unions
or newspapers will be further subclasses with their own decision procedures,
created by citizen actions rather than scripted into the world.
"""

from __future__ import annotations

from pydantic import BaseModel

RECORDS_KEPT = 50


class OrgRecord(BaseModel):
    tick: int
    text: str


class Organization(BaseModel):
    id: str
    name: str
    kind: str
    member_ids: list[str] = []
    leader_id: str | None = None
    rules: dict[str, str] = {}
    objectives: list[str] = []
    records: list[OrgRecord] = []
    # Ledger account.
    balance: int = 0
    inventory: dict[str, int] = {}

    def record(self, tick: int, text: str) -> None:
        self.records.append(OrgRecord(tick=tick, text=text))
        if len(self.records) > RECORDS_KEPT:
            del self.records[: len(self.records) - RECORDS_KEPT]
