"""Validate consecutive physical readings before publishing a non-resetting total."""

from datetime import date
from decimal import Decimal

from homeassistant.helpers.storage import Store


def checkpoint(row, today):
    stamp = row.get("read_date")
    values = [row.get(k) for k in ("meter", "previous", "usage")]
    if (
        not isinstance(stamp, date)
        or stamp > today
        or not all(isinstance(v, Decimal) and v.is_finite() and v >= 0 for v in values)
    ):
        return None
    current, previous, usage = values
    if current - previous != usage:
        return None
    return {
        "period": row["period"],
        "date": stamp.isoformat(),
        "meter": format(current.normalize(), "f"),
        "previous": format(previous.normalize(), "f"),
    }


def advance(rows, saved, today):
    """Rows are newest first. Require an unchanged anchor and every intervening link."""
    if len(rows) < 2 or any(a["period"] <= b["period"] for a, b in zip(rows, rows[1:])):
        return None
    if saved is None:
        window = rows[:2]
    else:
        index = next(
            (i for i, r in enumerate(rows) if r["period"] == saved["period"]), None
        )
        if index is None:
            return None
        window = rows[: index + 1]
    prior = checkpoint(window[-1], today)
    if prior is None or (saved is not None and prior != saved):
        return None
    for row in reversed(window[:-1]):
        new = checkpoint(row, today)
        if (
            new is None
            or new["period"] <= prior["period"]
            or new["date"] <= prior["date"]
            or new["previous"] != prior["meter"]
        ):
            return None
        prior = new
    return prior


class MeterGuard:
    def __init__(self, hass, domain, entry_id):
        self.store = Store(
            hass, 1, f"{domain}.meter.{entry_id}", private=True, atomic_writes=True
        )
        self.value = None

    async def update(self, rows, today):
        self.value = None
        saved = await self.store.async_load()
        accepted = advance(rows, saved, today)
        if accepted is None:
            return
        if accepted != saved:
            await self.store.async_save(accepted)
        self.value = Decimal(accepted["meter"])
