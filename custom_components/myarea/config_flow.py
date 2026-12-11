"""Config flow MyArea: primo inserimento, riautenticazione e riconfigura.

- Riautenticazione: se all'avvio (o a un refresh) il login fallisce per
  credenziali errate, HA mostra "Riautenticazione richiesta" e chiede
  utente e password, senza dover togliere e rimettere l'integrazione.
- Riconfigura: da Impostazioni > Dispositivi e servizi > MyArea > ⋮ >
  "Riconfigura" si cambiano utente e password quando si vuole.
"""
from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import MyAreaApi, MyAreaAuthError
from .const import DOMAIN


def _schema(username: str = "") -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_USERNAME, default=username): str,
            vol.Required(CONF_PASSWORD): str,
        }
    )


class MyAreaConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def _try_login(self, user_input: dict[str, Any]) -> str | None:
        """Prova il login. Ritorna la chiave d'errore o None se ok."""
        session = async_get_clientsession(self.hass)
        api = MyAreaApi(session, user_input[CONF_USERNAME], user_input[CONF_PASSWORD])
        try:
            await api.login()
        except MyAreaAuthError:
            return "invalid_auth"
        except Exception:  # rete, portale giù, 2FA...
            return "cannot_connect"
        return None

    # --- primo inserimento -------------------------------------------------
    async def async_step_user(self, user_input=None):
        errors: dict[str, str] = {}
        if user_input is not None:
            err = await self._try_login(user_input)
            if err:
                errors["base"] = err
            else:
                await self.async_set_unique_id(user_input[CONF_USERNAME].lower())
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"MyArea ({user_input[CONF_USERNAME]})",
                    data=user_input,
                )
        return self.async_show_form(step_id="user", data_schema=_schema(), errors=errors)

    # --- riautenticazione (parte da sola se il login fallisce) -------------
    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            err = await self._try_login(user_input)
            if err:
                errors["base"] = err
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=user_input[CONF_USERNAME].lower(),
                    title=f"MyArea ({user_input[CONF_USERNAME]})",
                    data_updates=user_input,
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=_schema(entry.data.get(CONF_USERNAME, "")),
            errors=errors,
        )

    # --- riconfigura (manuale, dal menu dell'integrazione) -----------------
    async def async_step_reconfigure(self, user_input=None):
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            err = await self._try_login(user_input)
            if err:
                errors["base"] = err
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=user_input[CONF_USERNAME].lower(),
                    title=f"MyArea ({user_input[CONF_USERNAME]})",
                    data_updates=user_input,
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_schema(entry.data.get(CONF_USERNAME, "")),
            errors=errors,
        )
