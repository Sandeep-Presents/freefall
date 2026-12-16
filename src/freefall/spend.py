"""Local planner reservations shared by app sessions. No prompts or model names."""

from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path
import sqlite3
from uuid import uuid4


class DailySpend:
    def __init__(self, directory, today=date.today):
        self.path = Path(directory).expanduser() / "planner-spend.sqlite"
        self.today = today

    @contextmanager
    def transaction(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path.touch(mode=0o600, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=0.25)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS turns (id TEXT PRIMARY KEY, day TEXT, nanos INTEGER)")
            db.execute("CREATE INDEX IF NOT EXISTS turns_by_day ON turns(day)")
            yield db

    @staticmethod
    def _total(db, day):
        total, missing = db.execute(
            "SELECT SUM(nanos), COUNT(*) - COUNT(nanos) FROM turns WHERE day=?", (day,)
        ).fetchone()
        return None if missing else (total or 0)

    def current(self):
        day = self.today().isoformat()
        if not self.path.exists():
            return day, 0.0
        with self.transaction() as db:
            total = self._total(db, day)
            return day, None if total is None else total / 1e9

    def reserve(self, estimate: float | None, cap: float, *, approved=False) -> str | None:
        """Charge to the local day the turn starts. An interrupted turn stays reserved."""
        day = self.today().isoformat()
        amount = None if estimate is None else round(estimate * 1e9)
        with self.transaction() as db:
            total = self._total(db, day)
            if cap and not approved and (total is None or amount is None or total + amount > round(cap * 1e9)):
                return None
            ticket = uuid4().hex
            db.execute("INSERT INTO turns VALUES (?, ?, ?)", (ticket, day, amount))
            return ticket

    def release(self, ticket: str) -> None:
        """A failed provider request did not consume the reservation."""
        with self.transaction() as db:
            db.execute("DELETE FROM turns WHERE id=?", (ticket,))

    def finish(self, ticket: str, cost: float | None) -> tuple[str, float | None]:
        with self.transaction() as db:
            amount = None if cost is None else round(cost * 1e9)
            db.execute("UPDATE turns SET nanos=? WHERE id=?", (amount, ticket))
            (day,) = db.execute("SELECT day FROM turns WHERE id=?", (ticket,)).fetchone()
            total = self._total(db, day)
            return day, None if total is None else total / 1e9
