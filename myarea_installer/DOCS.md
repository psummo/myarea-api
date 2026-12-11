# MyArea (installatore)

A ogni avvio scarica il repo `psummo/myarea-api`, confronta `custom_components/myarea` con quello installato in
`/config/custom_components/myarea` e, se è cambiato, lo sostituisce (la versione precedente resta in
`/config/myarea_backup`) e lascia una notifica in Home Assistant. **Il riavvio di Home Assistant lo fai tu.**

L'add-on non va aggiornato quando cambia l'integrazione: il codice viene sempre preso dal repo. Per ricevere una
modifica basta premere **Avvia** (parte anche da solo a ogni avvio di Home Assistant) e poi riavviare Home Assistant.

## Configurazione
- `branch`: ramo da installare (di default `main`).
- `github_token`: non serve, il repo è pubblico.

## Credenziali MyArea
Utente e password non stanno nell'add-on ma nell'integrazione:
- se il portale rifiuta la password, HA mostra **Riautenticazione richiesta** e te le chiede;
- per cambiarle quando vuoi: *Impostazioni > Dispositivi e servizi > MyArea > ⋮ > Riconfigura*.
