"""Independent implementation of the historical Pudong GetBill format."""

import asyncio
import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import aiohttp

URL = "https://mtu.pudongwater.com/wkf/WX/GetBill"
LIMIT = 512 * 1024


class BillError(Exception):
    reason = "invalid_response"


class Unauthorized(BillError):
    reason = "invalid_auth"


class NoBills(BillError):
    reason = "no_bills"


class Temporary(BillError):
    reason = "cannot_connect"


class RateLimited(Temporary):
    pass


@dataclass(frozen=True)
class Bill:
    period: str
    meter: Decimal | None
    previous: Decimal | None
    usage: Decimal | None
    sewage: Decimal | None
    water_fee: Decimal | None
    sewage_fee: Decimal | None
    total: Decimal | None
    read_date: date | None
    next_date: date | None
    status: str | None


def number(value):
    if value is None or not str(value).strip():
        return None
    raw = str(value).strip()
    if not re.fullmatch(r"-?[0-9]{1,12}(?:\.[0-9]{1,8})?", raw):
        raise BillError
    return Decimal(raw)


def day(value):
    if not value:
        return None
    try:
        local = datetime.fromisoformat(str(value).strip())
        if local.tzinfo:
            local = local.astimezone(ZoneInfo("Asia/Shanghai"))
        return local.date()
    except ValueError:
        return None


def parse_row(row):
    if not isinstance(row, dict):
        raise BillError
    y, m = str(row.get("YEAR", "")).strip(), str(row.get("MONTH", "")).strip()
    if not re.fullmatch(r"20[0-9]{2}", y) or not re.fullmatch(r"0?[1-9]|1[0-2]", m):
        raise BillError
    meter, prev, usage, sewage, water_fee, sewage_fee, total = (
        number(row.get(key))
        for key in (
            "METERDATA",
            "PREVMETERDATA",
            "WATERNUM",
            "DIRTYNUM",
            "WATERFEE",
            "DIRTYFEE",
            "SUMPAY",
        )
    )
    if all(v is None for v in (meter, usage, water_fee, total)) or any(
        v is not None and v < 0 for v in (meter, prev, usage, sewage)
    ):
        raise BillError
    status = str(row.get("BILLSTATUS", "")).strip()
    return Bill(
        f"{y}-{int(m):02}",
        meter,
        prev,
        usage,
        sewage,
        water_fee,
        sewage_fee,
        total,
        day(row.get("COPYMETERDATE")),
        day(row.get("NEXTDATE")),
        status if status in ("已缴", "未缴", "已缴费", "未缴费", "部分缴费") else None,
    )


def parse(payload):
    try:
        obj = json.loads(payload, parse_float=Decimal)
        if not isinstance(obj, dict):
            raise BillError
        if str(obj.get("code")) in ("401", "403"):
            raise Unauthorized
        if str(obj.get("code")) != "1":
            raise BillError
        rows = obj.get("data")
        if isinstance(rows, str):
            rows = json.loads(rows, parse_float=Decimal)
    except ValueError, UnicodeError, RecursionError:
        raise BillError from None
    if not isinstance(rows, list):
        raise BillError
    if not rows:
        raise NoBills
    bills = {}
    for row in rows:
        bill = parse_row(row)
        if bills.setdefault(bill.period, bill) != bill:
            raise BillError
    return tuple(bills[key] for key in sorted(bills, reverse=True))


class Client:
    def __init__(self, session: aiohttp.ClientSession, account: str):
        self.session = session
        self.account = account

    async def fetch(self):
        for delay in (0, 2):
            if delay:
                await asyncio.sleep(delay)
            try:
                return await self._request()
            except RateLimited:
                raise
            except Temporary:
                if delay:
                    raise
        raise Temporary

    async def _request(self):
        now = datetime.now(ZoneInfo("Asia/Shanghai"))
        params = {
            "cid": self.account,
            "kaishisj": f"{now.year - 1}-{now.month:02}",
            "jieshusj": "",
        }
        try:
            async with self.session.get(
                URL,
                params=params,
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=12, connect=5),
            ) as response:
                if response.status in (401, 403) or 300 <= response.status < 400:
                    raise Unauthorized
                if response.status == 429:
                    raise RateLimited
                if response.status >= 500:
                    raise Temporary
                if response.status != 200:
                    raise BillError
                buf = bytearray()
                async for chunk in response.content.iter_chunked(16384):
                    if len(buf) + len(chunk) > LIMIT:
                        raise BillError
                    buf.extend(chunk)
                if buf.lstrip().startswith(b"<"):
                    raise Unauthorized
                return parse(buf)
        except aiohttp.ClientError, TimeoutError:
            raise Temporary from None
