# myarea-api

Strumenti per usare MyArea F2A (cartellino/timesheet) via API, senza browser: uno script da terminale e
un'integrazione per Home Assistant.

> **Avviso.** Questo progetto **non** è un'API ufficiale né è fornito, supportato o approvato dagli sviluppatori
> di MyArea. È uno sviluppo indipendente che usa le API web di MyArea, le stesse chiamate dal portale nel browser.
> Le API possono cambiare senza preavviso e rompere il funzionamento. Si usa con le proprie credenziali e sotto la
> propria responsabilità.

## Indice

- [Quale installazione scegliere](#quale-installazione-scegliere)
- [Installazione su Home Assistant (HACS)](#installazione-su-home-assistant-hacs)
- [Installazione standalone (script da terminale)](#installazione-standalone-script-da-terminale)
- [Privacy e dati personali](#privacy-e-dati-personali)

## Quale installazione scegliere

| Modalità | Per chi | Cosa serve |
|---|---|---|
| [Home Assistant](#installazione-su-home-assistant-hacs) | chi vuole servizi, sensori e automazioni in HA | Home Assistant con HACS |
| [Standalone](#installazione-standalone-script-da-terminale) | chi vuole lanciare i comandi da terminale o da cron | Python 3 e `requests` |

Le due modalità sono indipendenti: non serve installarle entrambe.

---

## Installazione su Home Assistant (HACS)

Integrazione `myarea` (versione 0.1.9), codice in `custom_components/myarea/`.

### Installazione

1. In HACS apri **⋮ > Repository personalizzati** e aggiungi `https://github.com/psummo/myarea-api` con tipo
   **Integrazione**.
2. Cerca **MyArea F2A Cartellino** in HACS e scaricala.
3. Riavvia Home Assistant.
4. *Impostazioni > Dispositivi e servizi > Aggiungi integrazione > MyArea F2A Cartellino*: inserisci utente e
   password del portale MyArea.

Gli aggiornamenti compaiono in HACS come per le altre integrazioni; dopo l'aggiornamento serve riavviare Home Assistant.

### Credenziali

Utente e password si cambiano da *Dispositivi e servizi > MyArea > ⋮ > Riconfigura*. Se il login fallisce
(per esempio dopo un cambio password), Home Assistant chiede da solo le nuove credenziali.

### Cosa offre

- **Servizi**: `myarea.crea`, `myarea.cancella`, `myarea.chiudi`, `myarea.apri`, `myarea.init_mese`
  (stessa logica dei comandi dello script).
- **Ho lavorato in un giorno di ferie**: `myarea.lavorato` con i soli giorni lavorati (`giorno:
  "2026-12-21,2026-12-22"`, `smwo: true` se da casa) li toglie dalle ferie, anche del piano annuale, rifà il blocco con
  i giorni rimasti e mette 8 ore. Se il timesheet è chiuso o la
  revoca va approvata, riprova da solo alle 8:15, alle 17:25 e dopo `myarea.apri`. L'esito arriva con l'evento
  `myarea_lavorato` (`giorno`, `smwo`, `stato`: `ok`/`attesa`/`errore`, `testo`); i giorni
  ancora da completare sono in `lavorato_in_attesa` di `sensor.myarea_elenco`.
- **Entità**: sensori con esito dell'ultima operazione, elenco richieste del mese e quadratura, più pulsanti,
  selettori e campi per inviare le richieste dalla dashboard.
- **Piano ferie annuale**: MyArea non lo mette tra le richieste, quindi viene ricavato dal timesheet (giorni feriali
  non festivi con 0 ore attese e senza una richiesta che lo spieghi). I giorni sono nell'attributo `ferie_piano` di
  `sensor.myarea_elenco`; `sensor.myarea_oggi` dice com'è la giornata di oggi (`ferie (piano)`, le causali richieste,
  `festivo`, `weekend` o `lavorativo`).

### Alternativa senza HACS: add-on installatore

Nel repo c'è anche l'add-on **MyArea (installatore)** (`myarea_installer/`), che copia l'integrazione in
`/config/custom_components/myarea` a ogni avvio (backup in `/config/myarea_backup`). Con HACS non serve: usalo
solo se non hai HACS.

1. *Impostazioni > Componenti aggiuntivi > Store > ⋮ > Repository*: aggiungi `https://github.com/psummo/myarea-api`.
2. Installa **MyArea (installatore)** e avvialo.
3. Riavvia Home Assistant.

Non usare insieme add-on e HACS: entrambi scrivono nella stessa cartella.

---

## Installazione standalone (script da terminale)

Script Python `myarea_tm.py` (versione 0.1.9, `python3 myarea_tm.py --version`). Non richiede Home Assistant.

### Installazione

```bash
git clone https://github.com/psummo/myarea-api.git
cd myarea-api
pip install -r requirements.txt
export MYAREA_USER=... MYAREA_PASS=...
python3 myarea_tm.py --help
```

Il JWT viene salvato in `~/.cache/myarea_tm_token.json` (permessi 0600) e riusato finché è valido.

### Comandi principali

| Comando | Cosa fa |
|---|---|
| *(nessun flag)* | riepilogo delle richieste del mese e giorni del piano ferie annuale (`--json` per il dato grezzo) |
| `--crea --causale SMWO\|ROL\|FERIE [--data ...] [--dalle HH:MM --alle HH:MM]` | crea la richiesta e scrive le ore |
| `--cancella [--data ...] [--causale ...] [--ancheInAttesa]` | revoca le richieste e ripristina le ore |
| `--togli-ferie --data ... [--prova]` | toglie la FERIE dai giorni indicati, anche se viene dal piano ferie annuale; con `--prova` mostra solo cosa farebbe. Non cambia le ore |
| `--lavorato --data ... [--smwo] [--prova]` | "in questi giorni ho lavorato": li toglie dalle ferie, anche del piano annuale, e rifà il blocco con i giorni rimasti (21-24 con `--data 21,22` diventa 23-24), poi mette 8 ore. `--smwo` se da casa. Chiede conferma; con `--prova` mostra solo cosa farebbe |
| `--rifai-ferie --data ... [--prova]` | rifà un blocco di ferie del mese corrente: con `--data` si danno i giorni da tenere. Il blocco che li contiene insieme ad altri giorni viene tolto per intero e ricreato solo con quelli; gli altri blocchi non cambiano. Chiede conferma; con `--prova` mostra solo i blocchi e cosa farebbe |
| `--ore N --data ...` | scrive solo le ore del timesheet, senza toccare le richieste |
| `--quadratura` | dettagli del timesheet e anomalie del mese |
| `--chiudi` / `--apri` / `--init-mese` | chiude, riapre o inizializza il timesheet del mese |
| `export MYAREA_PASS='nuova_password'` poi `--force-login --login-only` | se lo script dà errore 401 (password cambiata): aggiorna la password e rifà il login |

`--data` accetta un giorno del mese corrente (`22`), intervalli e liste (`22-24,18`); se manca usa oggi.
Esempi completi con `python3 myarea_tm.py --help`.

### Variabili d'ambiente opzionali

| Variabile | Scopo |
|---|---|
| `MYAREA_TOKEN_FILE` | percorso della cache del JWT |
| `MYAREA_ANAG_ID` | ID anagrafica (di norma ricavato al login) |
| `MYAREA_APPROVER` | approvatore di fallback se l'API non lo restituisce |
| `MYAREA_CLIENT_ID` | ID cliente/azienda, solo se `checkUserInstancesDirect` non lo restituisce |

---

## Privacy e dati personali

Nel codice non ci sono dati personali. Gli ID delle causali (SMWO, ROL, FERIE) e quelli di anagrafica, azienda e
approvatore vengono letti da MyArea al login e alla prima richiesta: non serve configurare nulla. Le credenziali
restano sul tuo computer (variabili d'ambiente) o in Home Assistant (configurazione dell'integrazione).
