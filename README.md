# myarea-api

Script Python per usare MyArea F2A (cartellino/timesheet) via API, senza browser.

## Uso

```bash
pip install -r requirements.txt
export MYAREA_USER=... MYAREA_PASS=...
python3 myarea_tm.py --help
```

Versione corrente: 0.1.6 (`python3 myarea_tm.py --version`).

Il JWT viene salvato in `~/.cache/myarea_tm_token.json` (override con `MYAREA_TOKEN_FILE`).

Funzioni principali: elenco richieste, creazione/cancellazione di SMWO, ROL e FERIE,
quadratura, apertura/chiusura timesheet, inizializzazione del mese.

## Variabili d'ambiente opzionali

| Variabile | Scopo |
|---|---|
| `MYAREA_TOKEN_FILE` | percorso della cache del JWT |
| `MYAREA_ANAG_ID` | ID anagrafica (di norma ricavato al login) |
| `MYAREA_APPROVER` | approvatore di fallback se l'API non lo restituisce |
| `MYAREA_CLIENT_ID` | ID cliente/azienda, solo se `checkUserInstancesDirect` non lo restituisce |

Gli ID delle causali (SMWO, ROL, FERIE) e quelli di anagrafica, azienda e approvatore
vengono letti da MyArea al login e alla prima richiesta: non serve configurare nulla.

## Integrazione Home Assistant

Il codice dell'integrazione `myarea` è in `custom_components/myarea/`. Si installa e si aggiorna con l'add-on
**MyArea (installatore)** di questo repo:

1. *Impostazioni > Componenti aggiuntivi > Store > ⋮ > Repository*: aggiungi `https://github.com/psummo/myarea-api`.
2. Installa **MyArea (installatore)** e avvialo: copia `custom_components/myarea` in `/config` (la versione
   precedente va in `/config/myarea_backup`).
3. Riavvia Home Assistant.

Per ogni modifica successiva basta riavviare l'add-on (lo fa da solo a ogni avvio di HA) e poi Home Assistant.
Utente e password si cambiano da *Dispositivi e servizi > MyArea > ⋮ > Riconfigura*; se il login fallisce HA le
chiede da solo. Nessun dato personale nel codice: anagrafica, azienda e approvatore arrivano da MyArea al login.
