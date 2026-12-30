"""The ledger: the only way money and resources change hands or exist.

Rules enforced here:

- Money is created only by `genesis` at initialisation and is never destroyed.
  Every later change is a `transfer` between two account holders.
- Resources (food, raw materials) are created by `produce` and destroyed by
  `consume`, each with a recorded reason. Movements use `move_resource`.
- No balance or inventory may go negative; violating calls raise
  `LedgerError` and change nothing.

Every operation is recorded as a `Transaction`. The ledger keeps cumulative
totals so conservation can be checked: for each resource,
``current total == genesis + produced - consumed``.
"""

from __future__ import annotations

import hashlib
from collections import deque
from collections.abc import Callable
from typing import Protocol

from pydantic import BaseModel

CURRENCY = "currency"
FOOD = "food"
RAW = "raw_materials"
RESOURCES: tuple[str, ...] = (FOOD, RAW)

GENESIS = "genesis"
ENDOWMENT = "initial_endowment"  # the reason for what the town starts with
NATURE = "nature"  # source of produced resources
CONSUMED = "consumed"  # sink of consumed resources


class LedgerError(Exception):
    pass


class AccountHolder(Protocol):
    """Anything with a balance and an inventory (citizens, businesses)."""

    id: str
    balance: int
    inventory: dict[str, int]


class Transaction(BaseModel):
    seq: int
    tick: int
    resource: str  # "currency" or a resource name
    amount: int
    from_id: str
    to_id: str
    reason: str
    ref: str | None = None


class LedgerTotals(BaseModel):
    genesis_money: int = 0
    genesis_resources: dict[str, int] = {}
    produced: dict[str, int] = {}
    consumed: dict[str, int] = {}
    tx_count: int = 0
    money_volume: int = 0
    # Rolling per-day counters (reset by the engine at day start).
    tx_count_today: int = 0
    money_volume_today: int = 0
    produced_today: dict[str, int] = {}
    consumed_today: dict[str, int] = {}
    next_seq: int = 0
    digest: str = ""


TransactionSink = Callable[[Transaction], None]


class Ledger:
    def __init__(
        self,
        resolve: Callable[[str], AccountHolder],
        totals: LedgerTotals | None = None,
        recent_size: int = 2000,
    ) -> None:
        self._resolve = resolve
        self.totals = totals or LedgerTotals(digest=hashlib.sha256(b"ledger").hexdigest())
        self.recent: deque[Transaction] = deque(maxlen=recent_size)
        self._sinks: list[TransactionSink] = []
        self.tick = 0

    def add_sink(self, sink: TransactionSink) -> None:
        self._sinks.append(sink)

    def remove_sink(self, sink: TransactionSink) -> None:
        self._sinks.remove(sink)

    # -- recording -------------------------------------------------------
    def _record(
        self, resource: str, amount: int, from_id: str, to_id: str, reason: str, ref: str | None
    ) -> Transaction:
        t = self.totals
        tx = Transaction(
            seq=t.next_seq,
            tick=self.tick,
            resource=resource,
            amount=amount,
            from_id=from_id,
            to_id=to_id,
            reason=reason,
            ref=ref,
        )
        t.next_seq += 1
        t.tx_count += 1
        t.tx_count_today += 1
        if resource == CURRENCY and from_id != GENESIS:
            t.money_volume += amount
            t.money_volume_today += amount
        t.digest = hashlib.sha256(t.digest.encode() + tx.model_dump_json().encode()).hexdigest()
        self.recent.append(tx)
        for sink in self._sinks:
            sink(tx)
        return tx

    # -- money -----------------------------------------------------------
    def genesis(self, holder_id: str, amount: int, reason: str = ENDOWMENT) -> Transaction:
        """Money that is new to the town: what its founders start with, and
        what newcomers bring."""
        if amount < 0:
            raise LedgerError("genesis amount must be non-negative")
        holder = self._resolve(holder_id)
        holder.balance += amount
        self.totals.genesis_money += amount
        return self._record(CURRENCY, amount, GENESIS, holder_id, reason, None)

    def can_pay(self, holder_id: str, amount: int) -> bool:
        return self._resolve(holder_id).balance >= amount

    def transfer(
        self, from_id: str, to_id: str, amount: int, reason: str, ref: str | None = None
    ) -> Transaction:
        if amount <= 0:
            raise LedgerError(f"transfer amount must be positive, got {amount}")
        if from_id == to_id:
            raise LedgerError("cannot transfer to self")
        payer = self._resolve(from_id)
        payee = self._resolve(to_id)
        if payer.balance < amount:
            raise LedgerError(f"{from_id} has {payer.balance}, needs {amount}")
        payer.balance -= amount
        payee.balance += amount
        return self._record(CURRENCY, amount, from_id, to_id, reason, ref)

    # -- resources ---------------------------------------------------------
    def genesis_resource(
        self, holder_id: str, resource: str, qty: int, reason: str = ENDOWMENT
    ) -> Transaction:
        if qty < 0:
            raise LedgerError("genesis quantity must be non-negative")
        holder = self._resolve(holder_id)
        holder.inventory[resource] = holder.inventory.get(resource, 0) + qty
        g = self.totals.genesis_resources
        g[resource] = g.get(resource, 0) + qty
        return self._record(resource, qty, GENESIS, holder_id, reason, None)

    def produce(self, holder_id: str, resource: str, qty: int, reason: str) -> Transaction:
        if qty <= 0:
            raise LedgerError("production quantity must be positive")
        holder = self._resolve(holder_id)
        holder.inventory[resource] = holder.inventory.get(resource, 0) + qty
        t = self.totals
        t.produced[resource] = t.produced.get(resource, 0) + qty
        t.produced_today[resource] = t.produced_today.get(resource, 0) + qty
        return self._record(resource, qty, NATURE, holder_id, reason, None)

    def consume(self, holder_id: str, resource: str, qty: int, reason: str) -> Transaction:
        if qty <= 0:
            raise LedgerError("consumption quantity must be positive")
        holder = self._resolve(holder_id)
        have = holder.inventory.get(resource, 0)
        if have < qty:
            raise LedgerError(f"{holder_id} has {have} {resource}, needs {qty}")
        holder.inventory[resource] = have - qty
        t = self.totals
        t.consumed[resource] = t.consumed.get(resource, 0) + qty
        t.consumed_today[resource] = t.consumed_today.get(resource, 0) + qty
        return self._record(resource, qty, holder_id, CONSUMED, reason, None)

    def move_resource(
        self, from_id: str, to_id: str, resource: str, qty: int, reason: str, ref: str | None = None
    ) -> Transaction:
        if qty <= 0:
            raise LedgerError("quantity must be positive")
        if from_id == to_id:
            raise LedgerError("cannot move to self")
        src = self._resolve(from_id)
        dst = self._resolve(to_id)
        have = src.inventory.get(resource, 0)
        if have < qty:
            raise LedgerError(f"{from_id} has {have} {resource}, needs {qty}")
        src.inventory[resource] = have - qty
        dst.inventory[resource] = dst.inventory.get(resource, 0) + qty
        return self._record(resource, qty, from_id, to_id, reason, ref)

    def trade(
        self,
        buyer_id: str,
        seller_id: str,
        resource: str,
        qty: int,
        unit_price: int,
        reason: str,
    ) -> int:
        """Atomic purchase: checks both sides before moving anything. Returns cost."""
        cost = qty * unit_price
        buyer = self._resolve(buyer_id)
        seller = self._resolve(seller_id)
        if qty <= 0 or unit_price <= 0:
            raise LedgerError("trade quantity and price must be positive")
        if buyer.balance < cost:
            raise LedgerError(f"{buyer_id} cannot afford {cost}")
        if seller.inventory.get(resource, 0) < qty:
            raise LedgerError(f"{seller_id} lacks {qty} {resource}")
        tx = self.transfer(buyer_id, seller_id, cost, reason)
        self.move_resource(seller_id, buyer_id, resource, qty, reason, ref=str(tx.seq))
        return cost

    def reset_daily(self) -> None:
        t = self.totals
        t.tx_count_today = 0
        t.money_volume_today = 0
        t.produced_today = {}
        t.consumed_today = {}
