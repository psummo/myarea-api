# Patch integrazione HA `myarea` (v0.1.6): init_mese e ferie programmate

Problema: `init_mese` in `custom_components/myarea/api.py` scrive 8 ore su tutti i
giorni lavorativi, senza guardare le richieste già presenti. Un giorno con FERIE
programmata finisce a 8 invece di 0.

Correzione (stessa logica dello script, `ore_da_richieste`):

1. In `api.py`, in cima al file (dopo gli import), aggiungi:

```python
from math import ceil


def _hm(v) -> str | None:
    if not v:
        return None
    s = str(v)
    return s[11:16] if "T" in s else s[:5]


def ore_da_richieste(model: dict, day_iso: str) -> int:
    """FERIE o ROL intero -> 0, ROL a fascia -> 8 - ore (per eccesso), altrimenti 8."""
    rol_min = 0
    for stato in ("waiting", "approved"):
        for r in model.get(stato) or []:
            j = r.get("justification") or {}
            dal = str(j.get("fromDate") or "")[:10]
            al = str(j.get("toDate") or j.get("fromDate") or "")[:10]
            if not dal or not (dal <= day_iso <= al):
                continue
            cau = str(j.get("code") or j.get("name") or "").upper()
            t0 = _hm(j.get("tooltipFromTime") or j.get("gridFromTime"))
            t1 = _hm(j.get("tooltipToTime") or j.get("gridToTime"))
            if cau == "FERIE":
                return 0
            if cau == "ROL":
                if not (t0 and t1):
                    return 0
                h0, m0 = map(int, t0.split(":"))
                h1, m1 = map(int, t1.split(":"))
                rol_min += (h1 * 60 + m1) - (h0 * 60 + m0)
    return max(8 - ceil(rol_min / 60), 0) if rol_min else 8
```

2. In `init_mese`, subito prima di `n = skip = 0` (circa riga 370):

```python
        req = (await self.month_requests(year, month)).get("model") or {}
```

3. Nei due `AddTimeSheetHour` di `init_mese` (righe ~389 e ~414) sostituisci
   `"value": 8,` con:

```python
                        "value": ore_da_richieste(req, iso),
```

Nota: le approvate poi revocate compaiono anche in `revoked`; lo script le
scarta, qui no. Effetto pratico: una FERIE approvata e poi revocata potrebbe
dare 0 ore. Se serve, saltare le richieste il cui `idRequest` è in `revoked`.

Poi riavvio di HA (lo fa l'utente).
