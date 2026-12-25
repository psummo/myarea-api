from __future__ import annotations

import asyncio
import datetime as dt
from datetime import datetime

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store as DiskStore

from .api import MyAreaApi
from .calendario import festivo_nazionale
from .const import DOMAIN, JUSTIF, PLATFORMS
from .coordinator import MyAreaCoordinator
from .entity import Store
from .ferie import Attesa, NonPossibile, aggiungi_voce, avanza, voci_ferie


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    session = async_get_clientsession(hass)
    api = MyAreaApi(session, entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD])
    store = Store()
    coordinator = MyAreaCoordinator(hass, api)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "api": api,
        "store": store,
        "coordinator": coordinator,
    }
    await coordinator.async_config_entry_first_refresh()

    async def _midnight(_now) -> None:
        await coordinator.async_request_refresh()

    entry.async_on_unload(async_track_time_change(hass, _midnight, hour=0, minute=5, second=0))

    # Giorni da togliere dalle ferie, ancora da completare
    disco = DiskStore(hass, 1, f"{DOMAIN}.ferie.{entry.entry_id}")
    da_togliere: list[dict] = (await disco.async_load() or {}).get("voci") or []
    coordinator.ferie_da_togliere = da_togliere
    lock_ferie = asyncio.Lock()

    async def _salva_ferie() -> None:
        await disco.async_save({"voci": da_togliere})

    async def _smwo_al_posto(day: str) -> None:
        # stessa logica di myarea.crea: lo SMWO si spezza intorno a un ROL
        await _crea(day, "SMWO", None, None, store)

    async def _avanza_ferie(voce: dict, automatico: bool) -> str:
        try:
            stato, testo = "ok", await avanza(
                api, voce, da_togliere, _salva_ferie, _smwo_al_posto
            )
        except Attesa as err:
            stato, testo = "attesa", str(err)
        except NonPossibile as err:
            stato, testo = "errore", str(err)
        except Exception as err:  # rete, login, rifiuto di MyArea: si riprova
            stato, testo = "attesa", f"errore di MyArea ({err}), riprovo più tardi"
        if stato != "attesa":
            da_togliere.remove(voce)
        cambiato = voce.get("ultimo") != testo
        voce["ultimo"] = testo
        await _salva_ferie()
        cosa = "SMWO al posto delle ferie" if voce["smwo"] else "ferie annullate"
        prefisso = {"ok": "", "attesa": "IN ATTESA ", "errore": "ERRORE "}[stato]
        esito = f"{prefisso}{cosa} {voce['giorno']}: {testo}"
        store.set_esito(esito, stato != "errore")
        # I tentativi automatici avvisano solo se è cambiato qualcosa
        if automatico and cambiato:
            hass.bus.async_fire(
                f"{DOMAIN}_ferie",
                {"giorno": voce["giorno"], "smwo": voce["smwo"], "stato": stato, "testo": esito},
            )
        return stato

    async def _togli_ferie(day: str, smwo: bool) -> bool:
        """Se il giorno è in ferie (anche dal piano annuale) lo toglie, e rifà il
        blocco con i giorni rimasti. False se il giorno non è in ferie."""
        async with lock_ferie:
            if not any(v["giorno"] == day for v in da_togliere):
                in_ferie = bool(voci_ferie(await api.day_justifications(day)))
                if not in_ferie:
                    y, m = (int(x) for x in day.split("-")[:2])
                    attesa = api.flatten_month(await api.month_requests(y, m))["waiting"]
                    in_ferie = any(
                        r["causale"] == "FERIE" and r["dal"] <= day <= r["al"] for r in attesa
                    )
                if not in_ferie:
                    return False
            voce = aggiungi_voce(da_togliere, day, smwo)
            await _salva_ferie()
            stato = await _avanza_ferie(voce, False)
        hass.async_create_task(_refresh_later())
        if stato == "errore":
            raise HomeAssistantError(voce["ultimo"])
        return True

    async def _riprendi_ferie(_now=None) -> None:
        if not da_togliere:
            return
        async with lock_ferie:
            for voce in list(da_togliere):
                await _avanza_ferie(voce, True)
        await coordinator.async_request_refresh()

    for ora, minuto in ((8, 15), (17, 25)):
        entry.async_on_unload(
            async_track_time_change(hass, _riprendi_ferie, hour=ora, minute=minuto, second=0)
        )

    async def _refresh_later() -> None:
        await asyncio.sleep(4)
        await coordinator.async_request_refresh()

    async def _day(call: ServiceCall) -> str:
        raw = call.data.get("giorno") or call.data.get("data") or ""
        text = str(raw)
        return text[:10]

    def _solo_mese(day: str) -> None:
        t = dt.date.today()
        d = dt.date.fromisoformat(day)
        if (d.year, d.month) != (t.year, t.month):
            raise HomeAssistantError(
                f"Si opera solo nel mese corrente ({t.month}/{t.year}), non {day}"
            )

    async def handle_crea(call: ServiceCall) -> None:
        store = hass.data[DOMAIN][entry.entry_id]["store"]
        store.set_esito("crea in corso", True)
        try:
            await _handle_crea(call, store)
        except Exception as err:
            store.set_esito(f"ERRORE crea: {err}", False)
            raise HomeAssistantError(str(err)) from err

    async def _handle_crea(call: ServiceCall, store: Store) -> None:
        day = await _day(call)
        _solo_mese(day)
        y, m = (int(x) for x in day.split("-")[:2])
        causale = str(call.data["causale"]).upper()
        dalle = call.data.get("dalle") or None
        alle = call.data.get("alle") or None
        if causale not in JUSTIF:
            raise ValueError("Causale non valida")
        if causale == "SMWO" and not (dalle and alle) and await _togli_ferie(day, True):
            return
        await api.assert_aperto(y, m)
        await _crea(day, causale, dalle, alle, store)

    async def _crea(
        day: str, causale: str, dalle: str | None, alle: str | None, store: Store
    ) -> None:
        if causale == "FERIE":
            data = await api.month_requests(*map(int, day.split("-")[:2]))
            model = data.get("model") or {}
            for stato, waiting in (("waiting", True), ("approved", False)):
                for r in model.get(stato) or []:
                    j = r.get("justification") or {}
                    fd = str(j.get("fromDate") or "")[:10]
                    td = str(j.get("toDate") or fd)[:10]
                    if fd <= day <= td:
                        await api.delete_or_revoke(r["idRequest"], waiting)
            await api.add_justification("FERIE", day)
            await api.set_hours(day, 0)
            store.set_esito(f"FERIE {day} inviata, ore 0", True)
            hass.async_create_task(_refresh_later())
            return
        if causale == "ROL" and dalle and alle:
            data = await api.month_requests(*map(int, day.split("-")[:2]))
            model = data.get("model") or {}
            for stato, waiting in (("waiting", True), ("approved", False)):
                for r in model.get(stato) or []:
                    code = ((r.get("justification") or {}).get("code") or "").upper()
                    fd = str((r.get("justification") or {}).get("fromDate") or "")[:10]
                    td = str((r.get("justification") or {}).get("toDate") or fd)[:10]
                    if code == "SMWO" and fd <= day <= td:
                        await api.delete_or_revoke(r["idRequest"], waiting)
            await api.add_justification("ROL", day, dalle, alle)
            def minutes(hhmm: str) -> int:
                h, m = (int(x) for x in hhmm.split(":"))
                return h * 60 + m
            if minutes(dalle) > minutes("09:00"):
                await api.add_justification("SMWO", day, "09:00", dalle)
            if minutes(alle) < minutes("18:00"):
                await api.add_justification("SMWO", day, alle, "18:00")
            from math import ceil
            ore = max(8 - int(ceil((minutes(alle) - minutes(dalle)) / 60.0)), 0)
            await api.set_hours(day, ore)
            store.set_esito(f"ROL {day} {dalle}-{alle}, SMWO intorno, ore {ore}", True)
            hass.async_create_task(_refresh_later())
            return
        if causale == "SMWO" and not (dalle and alle):
            data = await api.month_requests(*map(int, day.split("-")[:2]))
            model = data.get("model") or {}
            rols = []
            rol_intera = False
            for stato, waiting in (("waiting", True), ("approved", False)):
                for r in model.get(stato) or []:
                    j = r.get("justification") or {}
                    code = (j.get("code") or "").upper()
                    fd = str(j.get("fromDate") or "")[:10]
                    td = str(j.get("toDate") or fd)[:10]
                    if not (fd <= day <= td):
                        continue
                    if code == "SMWO":
                        await api.delete_or_revoke(r["idRequest"], waiting)
                    if code == "ROL":
                        t0 = j.get("tooltipFromTime") or j.get("gridFromTime")
                        t1 = j.get("tooltipToTime") or j.get("gridToTime")
                        if t0 and t1:
                            s0, s1 = str(t0), str(t1)
                            rols.append((s0[11:16] if "T" in s0 else s0[:5], s1[11:16] if "T" in s1 else s1[:5]))
                        else:
                            rol_intera = True
            if rol_intera:
                await api.set_hours(day, 0)
            elif rols:
                from math import ceil

                def minutes(hhmm: str) -> int:
                    h, m = (int(x) for x in hhmm.split(":"))
                    return h * 60 + m

                def hh(total: int) -> str:
                    return "%02d:%02d" % (total // 60, total % 60)

                t0, t1 = minutes("09:00"), minutes("18:00")
                cur = t0
                rol_min = 0
                for a, b in sorted((minutes(x), minutes(y)) for x, y in rols):
                    if a > cur:
                        await api.add_justification("SMWO", day, hh(cur), hh(a))
                    rol_min += max(b - a, 0)
                    cur = max(cur, b)
                if cur < t1:
                    await api.add_justification("SMWO", day, hh(cur), hh(t1))
                await api.set_hours(day, max(8 - int(ceil(rol_min / 60.0)), 0))
                store.set_esito(f"SMWO {day} intorno ai ROL, ore aggiornate", True)
            else:
                await api.add_justification("SMWO", day)
                await api.set_hours(day, 8)
                store.set_esito(f"SMWO giornata intera {day}, ore 8", True)
            hass.async_create_task(_refresh_later())
            return
        await api.add_justification(causale, day, dalle, alle)
        await api.set_hours(day, 8 if causale != "FERIE" else 0)
        store.set_esito(f"{causale} {day} {dalle or ''}-{alle or ''} inviata", True)
        hass.async_create_task(_refresh_later())

    async def handle_cancella(call: ServiceCall) -> None:
        store = hass.data[DOMAIN][entry.entry_id]["store"]
        day = await _day(call)
        _solo_mese(day)
        y, m = (int(x) for x in day.split("-")[:2])
        causale = (call.data.get("causale") or "").upper() or None
        anche = call.data.get("anche_in_attesa", True)
        if causale in (None, "FERIE") and await _togli_ferie(day, False):
            return
        await api.assert_aperto(y, m)
        data = await api.month_requests(*map(int, day.split("-")[:2]))
        model = data.get("model") or {}
        stati = (("waiting", True), ("approved", False)) if anche else (("approved", False),)
        for stato, waiting in stati:
            for r in model.get(stato) or []:
                j = r.get("justification") or {}
                code = (j.get("code") or "").upper()
                fd = str(j.get("fromDate") or "")[:10]
                td = str(j.get("toDate") or fd)[:10]
                if fd <= day <= td and (causale is None or code == causale):
                    await api.delete_or_revoke(r["idRequest"], waiting)
        await api.set_hours(day, 0 if festivo_nazionale(day) else 8)
        store.set_esito(f"Cancellate richieste del {day}", True)
        hass.async_create_task(_refresh_later())

    async def handle_init(call: ServiceCall) -> None:
        today = dt.date.today()
        msg = await api.init_mese(today.year, today.month)
        store = hass.data[DOMAIN][entry.entry_id]["store"]
        store.set_esito(msg, True)
        await hass.services.async_call(
            "persistent_notification",
            "create",
            {"title": "MyArea", "message": msg, "notification_id": "myarea_esito"},
            blocking=False,
        )

    async def handle_apri(call: ServiceCall) -> None:
        today = dt.date.today()
        msg = await api.apri_mese(today.year, today.month)
        store = hass.data[DOMAIN][entry.entry_id]["store"]
        store.set_esito(msg, True)
        hass.async_create_task(_riprendi_ferie())
        await hass.services.async_call(
            "persistent_notification",
            "create",
            {"title": "MyArea", "message": msg, "notification_id": "myarea_esito"},
            blocking=False,
        )

    async def handle_chiudi(call: ServiceCall) -> None:
        today = dt.date.today()
        msg = await api.chiudi_mese(today.year, today.month)
        store = hass.data[DOMAIN][entry.entry_id]["store"]
        store.set_esito(msg, True)
        await hass.services.async_call(
            "persistent_notification",
            "create",
            {"title": "MyArea", "message": msg, "notification_id": "myarea_esito"},
            blocking=False,
        )

    hass.services.async_register(DOMAIN, "crea", handle_crea)
    hass.services.async_register(DOMAIN, "cancella", handle_cancella)
    hass.services.async_register(DOMAIN, "chiudi", handle_chiudi)
    hass.services.async_register(DOMAIN, "apri", handle_apri)
    hass.services.async_register(DOMAIN, "init_mese", handle_init)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    hass.data[DOMAIN].pop(entry.entry_id, None)
    hass.services.async_remove(DOMAIN, "crea")
    hass.services.async_remove(DOMAIN, "cancella")
    hass.services.async_remove(DOMAIN, "chiudi")
    hass.services.async_remove(DOMAIN, "apri")
    hass.services.async_remove(DOMAIN, "init_mese")
    return ok
