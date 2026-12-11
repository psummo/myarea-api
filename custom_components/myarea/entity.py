from __future__ import annotations

import asyncio
from datetime import date, timedelta

from homeassistant.components.button import ButtonEntity
from homeassistant.components.date import DateEntity
from homeassistant.components.select import SelectEntity
from homeassistant.components.text import TextEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN


def _device(entry: ConfigEntry) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name="MyArea Cartellino",
        manufacturer="F2A",
        model="MyArea",
    )


class Store:
    def __init__(self) -> None:
        self.giorno = date.today()
        self.causale = "SMWO"
        self.dalle = "10:30"
        self.alle = "12:30"
        self.revoca_giorno = date.today()
        self.revoca_causale = "SMWO"
        self.modo = "Giornata intera"
        self.selected_days: set[int] = set()
        self.date_entity: MyAreaDate | None = None
        self.revoca_date_entity: MyAreaDate | None = None
        self.day_buttons: list = []
        self.selezione_entity = None
        self.esito = "nessuna operazione"
        self.esito_ok = True
        self.esito_entity = None

    def set_esito(self, text: str, ok: bool = True) -> None:
        self.esito = text
        self.esito_ok = ok
        if self.esito_entity:
            self.esito_entity.async_write_ha_state()

    def iso_days(self, revoca: bool = False) -> list[str]:
        today = date.today()
        if self.selected_days:
            out = []
            for d in sorted(self.selected_days):
                try:
                    out.append(date(today.year, today.month, d).isoformat())
                except ValueError:
                    pass
            return out
        return [today.isoformat()]


async def async_setup_date(hass: HomeAssistant, entry: ConfigEntry, async_add: AddEntitiesCallback):
    store: Store = hass.data[DOMAIN][entry.entry_id]["store"]
    crea = MyAreaDate(entry, store, "giorno", "Giorno richiesta", "giorno")
    rev = MyAreaDate(entry, store, "revoca_giorno", "Giorno revoca", "revoca_giorno")
    store.date_entity = crea
    store.revoca_date_entity = rev
    async_add([crea, rev])


async def async_setup_select(hass: HomeAssistant, entry: ConfigEntry, async_add: AddEntitiesCallback):
    store: Store = hass.data[DOMAIN][entry.entry_id]["store"]
    async_add(
        [
            MyAreaCausale(entry, store, "causale", "Causale richiesta", "causale"),
            MyAreaCausale(entry, store, "revoca_causale", "Causale revoca", "revoca_causale"),
            MyAreaModo(entry, store),
        ]
    )


async def async_setup_text(hass: HomeAssistant, entry: ConfigEntry, async_add: AddEntitiesCallback):
    store: Store = hass.data[DOMAIN][entry.entry_id]["store"]
    async_add([MyAreaDalle(entry, store), MyAreaAlle(entry, store)])


async def async_setup_button(hass: HomeAssistant, entry: ConfigEntry, async_add: AddEntitiesCallback):
    store: Store = hass.data[DOMAIN][entry.entry_id]["store"]
    async_add(
        [
            MyAreaRun(entry, store, "invia", "Invia", False),
            MyAreaRun(entry, store, "cancella", "Cancella", True),
            MyAreaRefresh(entry),
            MyAreaClearDays(entry, store),
            MyAreaChiudi(entry),
            MyAreaApri(entry),
            MyAreaInit(entry),
        ]
        + [MyAreaDayBtn(entry, store, d) for d in range(1, 32)]
    )


class MyAreaDate(DateEntity):
    _attr_has_entity_name = True

    def __init__(self, entry: ConfigEntry, store: Store, key: str, name: str, attr: str) -> None:
        self._store = store
        self._attr_name = name
        self._attr = attr
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = _device(entry)
        self.entity_id = f"date.myarea_{key}"

    @property
    def native_value(self) -> date:
        return getattr(self._store, self._attr)

    async def async_set_value(self, value: date) -> None:
        setattr(self._store, self._attr, value)
        self.async_write_ha_state()


class MyAreaCausale(SelectEntity):
    _attr_has_entity_name = True
    _attr_options = ["SMWO", "ROL", "FERIE"]

    def __init__(self, entry: ConfigEntry, store: Store, key: str, name: str, attr: str) -> None:
        self._store = store
        self._attr_name = name
        self._attr = attr
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = _device(entry)
        self.entity_id = f"select.myarea_{key}"

    @property
    def current_option(self) -> str:
        return getattr(self._store, self._attr)

    async def async_select_option(self, option: str) -> None:
        setattr(self._store, self._attr, option)
        self.async_write_ha_state()


class MyAreaModo(SelectEntity):
    _attr_has_entity_name = True
    _attr_name = "Modalita"
    _attr_options = ["Giornata intera", "Intervallo"]

    def __init__(self, entry: ConfigEntry, store: Store) -> None:
        self._store = store
        self._attr_unique_id = f"{entry.entry_id}_modo"
        self._attr_device_info = _device(entry)
        self.entity_id = "select.myarea_modo"

    @property
    def current_option(self) -> str:
        return self._store.modo

    async def async_select_option(self, option: str) -> None:
        self._store.modo = option
        self.async_write_ha_state()


class MyAreaDalle(TextEntity):
    _attr_has_entity_name = True
    _attr_name = "Dalle"
    _attr_native_min = 5
    _attr_native_max = 5
    _attr_pattern = r"^[0-2][0-9]:[0-5][0-9]$"
    _attr_mode = "text"

    def __init__(self, entry: ConfigEntry, store: Store) -> None:
        self._store = store
        self._attr_unique_id = f"{entry.entry_id}_dalle"
        self._attr_device_info = _device(entry)
        self.entity_id = "text.myarea_dalle"

    @property
    def native_value(self) -> str:
        return self._store.dalle

    async def async_set_value(self, value: str) -> None:
        self._store.dalle = value
        self.async_write_ha_state()


class MyAreaAlle(TextEntity):
    _attr_has_entity_name = True
    _attr_name = "Alle"
    _attr_native_min = 5
    _attr_native_max = 5
    _attr_pattern = r"^[0-2][0-9]:[0-5][0-9]$"
    _attr_mode = "text"

    def __init__(self, entry: ConfigEntry, store: Store) -> None:
        self._store = store
        self._attr_unique_id = f"{entry.entry_id}_alle"
        self._attr_device_info = _device(entry)
        self.entity_id = "text.myarea_alle"

    @property
    def native_value(self) -> str:
        return self._store.alle

    async def async_set_value(self, value: str) -> None:
        self._store.alle = value
        self.async_write_ha_state()


class MyAreaShiftDate(ButtonEntity):
    _attr_has_entity_name = True

    def __init__(self, entry: ConfigEntry, store: Store, key: str, name: str, days: int | None) -> None:
        self._store = store
        self._days = days
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = _device(entry)
        self.entity_id = f"button.myarea_{key}"

    async def async_press(self) -> None:
        today = date.today()
        if self._days is None:
            delta = (7 - today.weekday()) % 7 or 7
            self._store.giorno = today + timedelta(days=delta)
        else:
            self._store.giorno = today + timedelta(days=self._days)
        if self._store.date_entity:
            self._store.date_entity.async_write_ha_state()


class MyAreaRun(ButtonEntity):
    _attr_has_entity_name = True

    def __init__(self, entry, store: Store, key: str, name: str, cancella: bool) -> None:
        self._store = store
        self._cancella = cancella
        self._entry_id = entry.entry_id
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = _device(entry)
        self.entity_id = f"button.myarea_{key}"

    async def async_press(self) -> None:
        hass = self.hass
        giorni = self._store.iso_days(revoca=self._cancella)
        if not giorni:
            self._store.set_esito("Nessun giorno selezionato nel mese corrente", False)
            return
        giorni_lbl = ", ".join(str(int(g[8:10])) for g in giorni)
        try:
            for day in giorni:
                if self._cancella:
                    cau = self._store.revoca_causale
                    await hass.services.async_call(
                        DOMAIN,
                        "cancella",
                        {"giorno": day, "causale": cau, "anche_in_attesa": True},
                        blocking=True,
                    )
                else:
                    data = {"giorno": day, "causale": self._store.causale}
                    if self._store.modo == "Intervallo":
                        data["dalle"] = self._store.dalle
                        data["alle"] = self._store.alle
                    await hass.services.async_call(DOMAIN, "crea", data, blocking=True)
            if self._cancella:
                text = f"Revoca {self._store.revoca_causale} sui giorni {giorni_lbl} (anche in attesa). Timesheet riportato a 8h."
            elif self._store.causale == "FERIE":
                text = f"FERIE sui giorni {giorni_lbl}: cancellato il resto del giorno, timesheet 0."
            elif self._store.causale == "ROL" and self._store.modo == "Intervallo":
                text = (
                    f"ROL {self._store.dalle}-{self._store.alle} sui giorni {giorni_lbl}. "
                    "SMWO esistente rimosso e ricreato intorno al ROL."
                )
            elif self._store.causale == "SMWO" and self._store.modo != "Intervallo":
                text = (
                    f"SMWO giornata intera sui giorni {giorni_lbl}. "
                    "Se c'era un ROL a fascia, SMWO spezzato intorno."
                )
            else:
                extra = f" {self._store.dalle}-{self._store.alle}" if self._store.modo == "Intervallo" else ""
                text = f"{self._store.causale}{extra} sui giorni {giorni_lbl}."
            self._store.set_esito(text, True)
            await hass.services.async_call(
                "persistent_notification",
                "create",
                {"title": "MyArea ok", "message": text, "notification_id": "myarea_esito"},
                blocking=False,
            )
        except Exception as err:
            import traceback
            text = f"Errore v0.1.7: {err}\n{traceback.format_exc()[-400:]}"
            self._store.set_esito(text, False)
            await hass.services.async_call(
                "persistent_notification",
                "create",
                {"title": "MyArea errore", "message": text, "notification_id": "myarea_esito"},
                blocking=False,
            )
            raise
        await asyncio.sleep(4)
        coord = hass.data[DOMAIN][self._entry_id]["coordinator"]
        await coord.async_request_refresh()


INIZ = ["Lu", "Ma", "Me", "Gi", "Ve", "Sa", "Do"]


class MyAreaDayBtn(ButtonEntity):
    _attr_has_entity_name = False

    def __init__(self, entry: ConfigEntry, store: Store, day: int) -> None:
        self._store = store
        self._day = day
        self._attr_unique_id = f"{entry.entry_id}_g{day:02d}"
        self._attr_device_info = None
        self.entity_id = f"button.myarea_g{day:02d}"
        store.day_buttons.append(self)

    def _info(self):
        today = date.today()
        try:
            d = date(today.year, today.month, self._day)
        except ValueError:
            return None
        return d

    @property
    def name(self) -> str:
        info = self._info()
        if not info:
            return str(self._day)
        return f"{self._day} {INIZ[info.weekday()]}"

    @property
    def icon(self) -> str:
        return "mdi:check-circle" if self._day in self._store.selected_days else "mdi:circle-outline"

    @property
    def available(self) -> bool:
        info = self._info()
        return bool(info) and info.weekday() < 5

    async def async_press(self) -> None:
        if not self.available:
            return
        if self._day in self._store.selected_days:
            self._store.selected_days.discard(self._day)
        else:
            self._store.selected_days.add(self._day)
        for b in self._store.day_buttons:
            b.async_write_ha_state()
        if self._store.selezione_entity:
            self._store.selezione_entity.async_write_ha_state()


class MyAreaClearDays(ButtonEntity):
    _attr_has_entity_name = True
    _attr_name = "Azzera giorni"
    _attr_icon = "mdi:close-circle-outline"

    def __init__(self, entry: ConfigEntry, store: Store) -> None:
        self._store = store
        self._attr_unique_id = f"{entry.entry_id}_clear_days"
        self._attr_device_info = _device(entry)
        self.entity_id = "button.myarea_azzera_giorni"

    async def async_press(self) -> None:
        self._store.selected_days.clear()
        for b in self._store.day_buttons:
            b.async_write_ha_state()
        if self._store.selezione_entity:
            self._store.selezione_entity.async_write_ha_state()


class MyAreaRefresh(ButtonEntity):
    _attr_has_entity_name = True
    _attr_name = "Aggiorna elenco"
    _attr_icon = "mdi:refresh"

    def __init__(self, entry) -> None:
        self._entry_id = entry.entry_id
        self._attr_unique_id = f"{entry.entry_id}_refresh"
        self._attr_device_info = _device(entry)
        self.entity_id = "button.myarea_refresh"

    async def async_press(self) -> None:
        await self.hass.data[DOMAIN][self._entry_id]["coordinator"].async_request_refresh()


class MyAreaChiudi(ButtonEntity):
    _attr_has_entity_name = True
    _attr_name = "Chiudi timesheet"
    _attr_icon = "mdi:lock"

    def __init__(self, entry) -> None:
        self._entry_id = entry.entry_id
        self._attr_unique_id = f"{entry.entry_id}_chiudi"
        self._attr_device_info = _device(entry)
        self.entity_id = "button.myarea_chiudi"

    async def async_press(self) -> None:
        await self.hass.services.async_call(DOMAIN, "chiudi", {}, blocking=True)


class MyAreaApri(ButtonEntity):
    _attr_has_entity_name = True
    _attr_name = "Apri timesheet"
    _attr_icon = "mdi:lock-open-variant"

    def __init__(self, entry) -> None:
        self._entry_id = entry.entry_id
        self._attr_unique_id = f"{entry.entry_id}_apri"
        self._attr_device_info = _device(entry)
        self.entity_id = "button.myarea_apri"

    async def async_press(self) -> None:
        await self.hass.services.async_call(DOMAIN, "apri", {}, blocking=True)


class MyAreaInit(ButtonEntity):
    _attr_has_entity_name = True
    _attr_name = "Init mese"
    _attr_icon = "mdi:calendar-start"

    def __init__(self, entry) -> None:
        self._entry_id = entry.entry_id
        self._attr_unique_id = f"{entry.entry_id}_init"
        self._attr_device_info = _device(entry)
        self.entity_id = "button.myarea_init_mese"

    async def async_press(self) -> None:
        await self.hass.services.async_call(DOMAIN, "init_mese", {}, blocking=True)
