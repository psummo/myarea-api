"""Festivi nazionali e ore attese del timesheet (senza dipendenze da HA)."""

from __future__ import annotations

from datetime import date, timedelta

# Festivi nazionali italiani a data fissa (mese, giorno).
FESTIVI_FISSI = {
    (1, 1), (1, 6), (4, 25), (5, 1), (6, 2),
    (8, 15), (11, 1), (12, 8), (12, 25), (12, 26),
}


def pasqua(anno: int) -> date:
    """Domenica di Pasqua (algoritmo gregoriano anonimo)."""
    a = anno % 19
    b, c = divmod(anno, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mese = (h + l - 7 * m + 114) // 31
    giorno = (h + l - 7 * m + 114) % 31 + 1
    return date(anno, mese, giorno)


def festivo_nazionale(day_iso: str) -> bool:
    d = date.fromisoformat(day_iso[:10])
    if (d.month, d.day) in FESTIVI_FISSI:
        return True
    return d == pasqua(d.year) + timedelta(days=1)


def _num(v) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(str(v).replace(",", "."))
    except ValueError:
        return None


def ore_attese(detail: dict) -> dict[str, float]:
    """Ore attese per giorno (presenceHours della riga QUADRATURA ORE del
    timesheet). Lì MyArea mette 0 sui festivi e sui giorni del piano ferie
    annuale, che non compaiono tra le richieste del mese."""
    model = (detail or {}).get("model") or detail or {}
    for c in model.get("checks") or []:
        if c.get("id") == 1 or "QUADRATURA" in str(c.get("name") or "").upper():
            out = {}
            for d in c.get("days") or []:
                iso = str(d.get("day") or "")[:10]
                att = _num(d.get("presenceHours"))
                if iso and att is not None:
                    out[iso] = att
            return out
    return {}


def ore_init(ore_richieste: float, day_iso: str, attese: dict[str, float]) -> tuple[float, str]:
    """Ore da scrivere all'apertura del mese: 0 sui festivi nazionali e sui
    giorni con 0 ore attese (piano ferie), altrimenti quelle dalle richieste."""
    if festivo_nazionale(day_iso):
        return 0, "festivo"
    if attese.get(day_iso) == 0:
        return 0, "0 ore attese (piano ferie o festivo)"
    return ore_richieste, ""
