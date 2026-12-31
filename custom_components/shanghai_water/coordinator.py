import logging
from datetime import timedelta

from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import BillError, Unauthorized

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

    async def _async_update_data(self):
        try:
            bills = await self.client.fetch()
        except Unauthorized:
            raise ConfigEntryAuthFailed("Authorization required") from None
        except BillError as exc:
            raise UpdateFailed(exc.reason) from None
        self.synced = dt_util.utcnow()
        return bills
