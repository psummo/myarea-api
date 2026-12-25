"""Giorno di ferie in cui invece si è lavorato (senza dipendenze da HA).

MyArea non permette di togliere un solo giorno da un blocco di ferie: si toglie
tutto il blocco e si ricreano gli altri giorni. Tra un passo e l'altro può
servire aspettare (timesheet chiuso, revoca da approvare), quindi ogni conferma
è una "voce" salvata su disco che si riprende da dove era rimasta:

{"giorno": "2026-12-21", "smwo": True, "da_ricreare": ["2026-12-23", ...]}
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Awaitable, Callable

from .calendario import festivo_nazionale


class Attesa(Exception):
    """Non si può ancora andare avanti: si riprova più tardi."""


class NonPossibile(Exception):
    """Non si potrà fare in automatico: la voce va tolta."""


def voci_ferie(voci: list) -> list:
    return [
        v
        for v in voci
        if "FERIE" in f"{v.get('code')} {v.get('name')} {v.get('description')}".upper()
    ]


def blocco(v: dict) -> tuple[str, str]:
    dal = str(v.get("fromDate") or "")[:10]
    return dal, str(v.get("toDate") or "")[:10] or dal


def giorni_feriali(dal: str, al: str) -> list[str]:
    d, fine = date.fromisoformat(dal), date.fromisoformat(al)
    out = []
    while d <= fine:
        if d.weekday() < 5 and not festivo_nazionale(d.isoformat()):
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def aggiungi_voce(voci: list[dict], giorno: str, smwo: bool) -> dict:
    """Registra la conferma. Una seconda conferma sullo stesso giorno aggiorna
    la prima; un giorno lavorato non va più ricreato dalle altre voci."""
    for v in voci:
        if giorno in v["da_ricreare"]:
            v["da_ricreare"].remove(giorno)
    for v in voci:
        if v["giorno"] == giorno:
            v["smwo"] = smwo
            return v
    voce = {"giorno": giorno, "smwo": smwo, "da_ricreare": []}
    voci.append(voce)
    return voce


def sequenze(giorni: list[str]) -> list[tuple[str, str]]:
    """Raggruppa i giorni consecutivi: 23, 24, 28 -> (23, 24), (28, 28)."""
    out: list[tuple[str, str]] = []
    for g in sorted(giorni):
        if out and date.fromisoformat(g) - date.fromisoformat(out[-1][1]) == timedelta(days=1):
            out[-1] = (out[-1][0], g)
        else:
            out.append((g, g))
    return out


def ore_rol(elenco: list, giorno: str) -> int:
    """Ore di ROL a fascia sul giorno, arrotondate per eccesso."""
    minuti = 0
    for r in elenco:
        if r["causale"] == "ROL" and r["fascia"] and r["dal"] <= giorno <= r["al"]:
            a, b = (int(x[:2]) * 60 + int(x[3:5]) for x in r["fascia"].split("-"))
            minuti += max(b - a, 0)
    return -(-minuti // 60)


async def avanza(
    api,
    voce: dict,
    voci: list[dict],
    salva: Callable[[], Awaitable[None]],
    crea_smwo: Callable[[str], Awaitable[None]],
) -> str:
    """Porta avanti una voce fino in fondo e restituisce il testo dell'esito.
    Solleva Attesa o NonPossibile; altri errori sono temporanei (rete, login)."""
    giorno = voce["giorno"]
    anno, mese = int(giorno[:4]), int(giorno[5:7])
    oggi = date.today()
    if (anno, mese) != (oggi.year, oggi.month):
        raise NonPossibile("il giorno non è nel mese corrente, va corretto a mano su MyArea")
    if (await api.timesheet_row(anno, mese)).get("status") == 2:
        raise Attesa("il timesheet è chiuso, riprovo quando lo riapri")

    async def leggi() -> dict:
        return api.flatten_month(await api.month_requests(anno, mese))

    elenco = await leggi()
    await _togli_richieste(api, voce, voci, elenco, salva)
    ferie = voci_ferie(await api.day_justifications(giorno))
    if ferie:
        await _togli_blocco(api, voce, voci, ferie, salva)

    elenco = await leggi()
    mancanti = []
    for d in voce["da_ricreare"]:
        chiesta = any(r["causale"] == "FERIE" and r["dal"] <= d <= r["al"] for r in elenco["waiting"])
        if not chiesta and not voci_ferie(await api.day_justifications(d)):
            mancanti.append(d)
    ricreate = sequenze(mancanti)
    for dal, al in ricreate:
        await api.add_justification("FERIE", dal, al=al)
    for d in list(voce["da_ricreare"]):
        await api.set_hours(d, 0)
        voce["da_ricreare"].remove(d)
        await salva()

    attive = elenco["waiting"] + elenco["approved"]
    if voce["smwo"] and not any(
        r["causale"] == "SMWO" and r["dal"] <= giorno <= r["al"] for r in attive
    ):
        await crea_smwo(giorno)
    ore = max(8 - ore_rol(attive, giorno), 0)
    await api.set_hours(giorno, ore)

    testo = f"{ore} ore" + (" e SMWO" if voce["smwo"] else "")
    if ricreate:
        testo += "; ferie rifatte: " + ", ".join(
            f"{a[8:]}/{a[5:7]}" if a == b else f"{a[8:]}-{b[8:]}/{b[5:7]}" for a, b in ricreate
        )
    return testo


def _da_ricreare(voce: dict, voci: list[dict], giorni) -> None:
    lavorati = {v["giorno"] for v in voci}
    voce["da_ricreare"] = sorted((set(voce["da_ricreare"]) | set(giorni)) - lavorati)


def _nel_mese(b: tuple[str, str], giorno: str) -> None:
    if not all(len(x) == 10 and x[:7] == giorno[:7] for x in b):
        raise NonPossibile(f"le ferie {b[0]} - {b[1]} toccano altri mesi, vanno corrette a mano")


async def _togli_richieste(api, voce, voci, elenco, salva) -> None:
    """Richieste normali sul giorno lavorato: FERIE in attesa e ROL intero. Le
    FERIE approvate sono tra i giustificativi e passano da _togli_blocco."""
    giorno = voce["giorno"]
    for stato in ("waiting", "approved"):
        for r in elenco[stato]:
            b = (r["dal"], r["al"])
            if not b[0] <= giorno <= b[1]:
                continue
            if r["causale"] == "FERIE" and stato == "waiting":
                _nel_mese(b, giorno)
                _da_ricreare(voce, voci, giorni_feriali(*b))
                await salva()
            elif not (r["causale"] == "ROL" and not r["fascia"] and b[0] == b[1]):
                continue
            await api.delete_or_revoke(r["id"], stato == "waiting")


async def _togli_blocco(api, voce: dict, voci: list[dict], ferie: list, salva) -> None:
    giorno = voce["giorno"]
    if len({blocco(v) for v in ferie}) > 1:
        raise NonPossibile("ci sono più ferie sullo stesso giorno, va corretto a mano su MyArea")
    b = blocco(ferie[0])
    _nel_mese(b, giorno)

    presenti = {}
    for d in giorni_feriali(*b):
        for v in voci_ferie(await api.day_justifications(d)):
            if blocco(v) == b:
                presenti[d] = v
    for d, v in presenti.items():
        if not v.get("revokeWaiting") and (
            v.get("dayJustifId") is None or not (v.get("delete") or v.get("revoke"))
        ):
            raise NonPossibile(f"MyArea non permette di togliere le ferie del {d}, serve chi approva")

    # Salvato prima di togliere: dopo, il blocco non è più leggibile.
    _da_ricreare(voce, voci, presenti)
    await salva()

    # Si rilegge a ogni giro: togliere una voce può far sparire tutto il blocco.
    for d in presenti:
        for v in voci_ferie(await api.day_justifications(d)):
            if blocco(v) == b and not v.get("revokeWaiting"):
                await api.togli_giustificativo(d, v)
    for d in presenti:
        if any(blocco(v) == b for v in voci_ferie(await api.day_justifications(d))):
            raise Attesa("la revoca delle ferie attende l'approvazione, poi completo da solo")
