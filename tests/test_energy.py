from datetime import date
from decimal import Decimal as D

import pytest

from custom_components.shanghai_water.energy import MeterGuard, advance

TODAY = date(2026, 12, 1)


def reading(month, prev, cur):
    return dict(
        period=month,
        read_date=date.fromisoformat(month + "-03"),
        previous=D(prev),
        meter=D(cur),
        usage=D(cur) - D(prev),
    )


A = reading("2025-11", "40", "45")
B = reading("2025-12", "45", "50")
C = reading("2026-01", "50", "53.5")
DROW = reading("2026-02", "53.5", "55")
ANCHOR = advance([B, A], None, TODAY)


def test_baseline_and_cross_year():
    assert advance([B], None, TODAY) is None
    assert advance([B, A], ANCHOR, TODAY) == ANCHOR
    assert advance([C, B, A], ANCHOR, TODAY)["meter"] == "53.5"
    assert advance([DROW, C, B, A], ANCHOR, TODAY)["meter"] == "55"
    assert (
        advance([dict(C, meter=D("50"), usage=D("0")), B], ANCHOR, TODAY)["meter"]
        == ANCHOR["meter"]
    )


@pytest.mark.parametrize(
    "rows",
    [
        [A],
        [DROW, C],
        [DROW, B],
        [B, B, A, C],
        [dict(B, meter=D(52), usage=D(7)), A],
        [dict(C, read_date=B["read_date"]), B],
        [dict(C, read_date=date(2030, 1, 1)), B],
        [reading("2026-01", "50", "2"), B],
        [reading("2026-01", "0", "100"), B],
        [dict(C, usage=D("3")), B],
        [dict(C, usage=None), B],
        [dict(C, previous=None), B],
        [dict(C, meter=None), B],
        [dict(C, read_date=None), B],
        [C, dict(B, previous=D("46"), usage=D(4))],
    ],
)
def test_reject(rows):
    assert advance(rows, ANCHOR, TODAY) is None


async def test_isolation_reload(tmp_path):
    from homeassistant.core import HomeAssistant

    hass = HomeAssistant(str(tmp_path))
    first = MeterGuard(hass, "shanghai_water", "one")
    await first.update([B, A], TODAY)
    assert first.value == 50
    await first.update([DROW, B], TODAY)
    assert first.value is None
    restored = MeterGuard(hass, "shanghai_water", "one")
    await restored.update([C, B, A], TODAY)
    assert restored.value == D("53.5")
    await restored.update([B, A], TODAY)
    assert restored.value is None
    other = MeterGuard(hass, "shanghai_water", "two")
    await other.update([B, A], TODAY)
    assert other.value == 50
    await hass.async_stop(force=True)
