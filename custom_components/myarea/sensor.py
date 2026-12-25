from __future__ import annotations

from datetime import date

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .calendario import stato_giorno
from .const import DOMAIN
from .coordinator import MyAreaCoordinator
from .entity import _device


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add: AddEntitiesCallback):
    coord: MyAreaCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    sel = MyAreaSelezione(entry)
    esi = MyAreaEsito(entry)
    store = hass.data[DOMAIN][entry.entry_id]["store"]
    store.selezione_entity = sel
    store.esito_entity = esi
    async_add([MyAreaElenco(coord, entry), MyAreaOggi(coord, entry), MyAreaQuadratura(coord, entry), sel, esi])


class MyAreaElenco(CoordinatorEntity[MyAreaCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Elenco richieste"
    _attr_icon = "mdi:calendar-text"

    def __init__(self, coordinator: MyAreaCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_elenco"
        self._attr_device_info = _device(entry)
        self.entity_id = "sensor.myarea_elenco"

    @property
    def native_value(self) -> str:
        data = self.coordinator.data or {}
        el = data.get("elenco") or {}
        w = len(el.get("waiting") or [])
        a = len(el.get("approved") or [])
        r = len(el.get("revoked") or [])
        text = f"{w} attesa, {a} approvate, {r} revocate"
        p = len(data.get("ferie_piano") or [])
        return f"{text}, {p} ferie da piano" if p else text

    @property
    def extra_state_attributes(self) -> dict:
        el = (self.coordinator.data or {}).get("elenco") or {}
        return {
            "waiting": el.get("waiting") or [],
            "approved": el.get("approved") or [],
            "revoked": el.get("revoked") or [],
            "rejected": el.get("rejected") or [],
            "ferie_piano": (self.coordinator.data or {}).get("ferie_piano"),
            "ferie_da_togliere": [v["giorno"] for v in self.coordinator.ferie_da_togliere],
            "month": (self.coordinator.data or {}).get("month"),
            "year": (self.coordinator.data or {}).get("year"),
        }


class MyAreaOggi(CoordinatorEntity[MyAreaCoordinator], SensorEntity):
    """Situazione di oggi: piano ferie, richiesta, festivo, weekend o lavorativo."""

    _attr_has_entity_name = True
    _attr_name = "Oggi"
    _attr_icon = "mdi:calendar-today"

    def __init__(self, coordinator: MyAreaCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_oggi"
        self._attr_device_info = _device(entry)
        self.entity_id = "sensor.myarea_oggi"

    @property
    def native_value(self) -> str | None:
        return stato_giorno(self.coordinator.data or {}, date.today().isoformat())

    @property
    def extra_state_attributes(self) -> dict:
        piano = (self.coordinator.data or {}).get("ferie_piano")
        oggi = date.today().isoformat()
        return {"giorno": oggi, "ferie_piano": None if piano is None else oggi in piano}


class MyAreaQuadratura(CoordinatorEntity[MyAreaCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Quadratura"
    _attr_icon = "mdi:scale-balance"

    def __init__(self, coordinator: MyAreaCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_quadratura"
        self._attr_device_info = _device(entry)
        self.entity_id = "sensor.myarea_quadratura"

    @property
    def native_value(self) -> str:
        q = (self.coordinator.data or {}).get("quadratura") or []
        return "ok" if not q else f"{len(q)} incongruenze"

    @property
    def extra_state_attributes(self) -> dict:
        return {"giorni": (self.coordinator.data or {}).get("quadratura") or []}


class MyAreaSelezione(SensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Giorni selezionati"
    _attr_icon = "mdi:calendar-multiselect"

    def __init__(self, entry: ConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_selezione"
        self._attr_device_info = _device(entry)
        self.entity_id = "sensor.myarea_selezione"

    @property
    def native_value(self) -> str:
        store = self.hass.data[DOMAIN][self._entry.entry_id]["store"]
        if not store.selected_days:
            return "nessuno"
        today = __import__("datetime").date.today()
        iniz = ["Lu", "Ma", "Me", "Gi", "Ve", "Sa", "Do"]
        bits = []
        for n in sorted(store.selected_days):
            try:
                d = today.replace(day=n)
                bits.append("%d %s" % (n, iniz[d.weekday()]))
            except ValueError:
                bits.append(str(n))
        return ", ".join(bits)

    @property
    def extra_state_attributes(self) -> dict:
        store = self.hass.data[DOMAIN][self._entry.entry_id]["store"]
        return {"giorni": store.iso_days(), "numeri": sorted(store.selected_days)}


class MyAreaEsito(SensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Esito ultima operazione"
    _attr_icon = "mdi:information-outline"

    def __init__(self, entry: ConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_esito"
        self._attr_device_info = _device(entry)
        self.entity_id = "sensor.myarea_esito"

    @property
    def native_value(self) -> str:
        store = self.hass.data[DOMAIN][self._entry.entry_id]["store"]
        text = store.esito or ""
        return text.splitlines()[0][:255] if text else "—"

    @property
    def extra_state_attributes(self) -> dict:
        store = self.hass.data[DOMAIN][self._entry.entry_id]["store"]
        return {"dettaglio": store.esito, "ok": store.esito_ok}
