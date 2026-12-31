import json
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.shanghai_water import api

DATA = Path(__file__).with_name("bills.json").read_bytes()
ROWS = json.loads(json.loads(DATA)["data"])


def response(rows):
    return json.dumps({"code": 1, "data": rows})


def test_period_and_units():
    latest, old = api.parse(DATA)
    assert latest.period == "2027-01" and old.period == "2026-12"
    assert latest.usage == latest.sewage == Decimal("8.50")
    assert (
        latest.total == 22
        and latest.water_fee == 17
        and latest.sewage_fee == Decimal("4.25")
    )
    assert latest.meter == 3 < old.meter == latest.previous
    assert latest.read_date.isoformat() == "2026-12-30"
    assert latest.next_date.isoformat() == "2027-02-28"
    assert old.usage == 0 and old.total is None
    assert latest.status == "未缴"


def test_duplicates():
    assert api.parse(response(ROWS[::-1] + ROWS)) == api.parse(DATA)
    with pytest.raises(api.BillError):
        api.parse(response(ROWS + [dict(ROWS[0], SUMPAY=99)]))


@pytest.mark.parametrize("missing", [None, "", "  "])
def test_partial(missing):
    row = dict(
        ROWS[0],
        WATERNUM=missing,
        SUMPAY=missing,
        BILLSTATUS="1",
        NEXTDATE="bad",
        NAME="private",
        ADDRESS="private",
    )
    (bill,) = api.parse(response([row]))
    assert bill.usage is bill.total is bill.status is bill.next_date is None
    assert "private" not in repr(bill)


@pytest.mark.parametrize(
    "bad",
    [
        "bad",
        "[]",
        "{}",
        '{"code":0}',
        response(None),
        response([]),
        response([1]),
        response([{}]),
        response([{"YEAR": 2026, "MONTH": 1}]),
    ]
    + [
        response([dict(ROWS[0], **{k: v})])
        for k, v in [
            ("MONTH", 13),
            ("YEAR", "bad"),
            ("WATERNUM", "NaN"),
            ("METERDATA", -1),
            ("SUMPAY", True),
        ]
    ],
)
def test_errors(bad):
    with pytest.raises(api.BillError):
        api.parse(bad)


def session(status, body=DATA):
    async def chunks(size):
        yield body[:5]
        yield body[5:]

    mock = MagicMock()
    resp = mock.get.return_value.__aenter__.return_value
    resp.status = status
    resp.content.iter_chunked = chunks
    return mock


@pytest.mark.parametrize(
    ("status", "body", "error", "calls"),
    [
        (401, b"", api.Unauthorized, 1),
        (403, b"", api.Unauthorized, 1),
        (302, b"", api.Unauthorized, 1),
        (200, b"<html>", api.Unauthorized, 1),
        (400, b"", api.BillError, 1),
        (429, b"", api.RateLimited, 1),
        (503, b"", api.Temporary, 2),
        (200, b"x" * (api.LIMIT + 1), api.BillError, 1),
        (200, response([]).encode(), api.NoBills, 1),
    ],
)
async def test_http(monkeypatch, status, body, error, calls):
    monkeypatch.setattr(api.asyncio, "sleep", AsyncMock())
    mock = session(status, body)
    with pytest.raises(error):
        await api.Client(mock, "fake").fetch()
    assert mock.get.call_count == calls
    assert not mock.get.call_args.kwargs["allow_redirects"]


async def test_retry(monkeypatch):
    monkeypatch.setattr(api.asyncio, "sleep", AsyncMock())
    mock = session(200)
    mock.get.side_effect = [TimeoutError(), mock.get.return_value]
    assert await api.Client(mock, "fake").fetch() == api.parse(DATA)
    assert mock.get.call_count == 2
