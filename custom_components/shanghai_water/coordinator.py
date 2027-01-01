import logging
from dataclasses import asdict
from datetime import timedelta

from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import BillError, Unauthorized
from .energy import MeterGuard

DOMAIN = "shanghai_water"


class WaterCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry, client):
        super().__init__(
            hass,
            logging.getLogger(__name__),
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(hours=entry.options.get("hours", 24)),
        )
        self.client = client
        self.synced = None
        self.guard = MeterGuard(hass, DOMAIN, entry.entry_id)

    async def _async_update_data(self):
        try:
            bills = await self.client.fetch()
        except Unauthorized:
            raise ConfigEntryAuthFailed("Authorization required") from None
        except BillError as exc:
            raise UpdateFailed(exc.reason) from None
        self.synced = dt_util.utcnow()
        try:
            await self.guard.update([asdict(b) for b in bills], dt_util.now().date())
        except HomeAssistantError, OSError, KeyError, TypeError, ValueError:
            self.guard.value = None
        return bills
