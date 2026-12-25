from __future__ import annotations

import logging
from datetime import date

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import MyAreaApi, MyAreaAuthError
from .const import DOMAIN


class MyAreaCoordinator(DataUpdateCoordinator[dict]):
    def __init__(self, hass: HomeAssistant, api: MyAreaApi) -> None:
        super().__init__(hass, logger=logging.getLogger(__name__), name=DOMAIN, update_interval=None)
        self.api = api
        # giorni di ferie da annullare ancora da completare, riempito dal setup
        self.ferie_da_togliere: list[dict] = []

    async def _async_update_data(self) -> dict:
        today = date.today()
        try:
            return await self.api.snapshot(today.year, today.month)
        except MyAreaAuthError as err:
            # HA mostra "Riautenticazione richiesta" e chiede utente/password
            raise ConfigEntryAuthFailed(str(err)) from err
        except Exception as err:
            raise UpdateFailed(str(err)) from err
