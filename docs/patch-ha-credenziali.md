# Patch integrazione HA `myarea` (v0.1.6): cambiare utente e password

Problema: le credenziali stanno nella config entry, inserite una sola volta.
Se la password MyArea cambia, il login fallisce, HA riprova all'infinito
("Riprovo la configurazione") e l'unico modo per cambiarla è togliere e
rimettere l'integrazione.

Dopo la patch:

- **Riautenticazione automatica**: se all'avvio di HA (o a un refresh) il
  portale rifiuta utente/password, in *Impostazioni* compare
  "Riautenticazione richiesta" per MyArea: si inseriscono le credenziali nuove
  e l'integrazione si ricarica da sola.
- **Riconfigura a mano**: *Impostazioni > Dispositivi e servizi > MyArea > ⋮ >
  Riconfigura* chiede utente e password quando si vuole (es. prima di cambiare
  la password sul portale).

Le credenziali restano dove sono (`.storage/core.config_entries`), nessun dato
nel codice. Serve HA 2024.11 o successivo.

## 1. File da copiare così come sono

Da `ha/custom_components/myarea/` di questo repo a
`/config/custom_components/myarea/` (sostituendo quelli esistenti):

- `config_flow.py`
- `coordinator.py`
- `strings.json`
- `translations/it.json`, `translations/en.json` (cartella nuova)

## 2. Modifica a mano di `api.py`

a) Dopo la funzione `_https` (circa riga 39) aggiungi:

```python
class MyAreaAuthError(Exception):
    """Utente o password rifiutati dal portale."""
```

b) In `login()`, sostituisci il blocco della chiamata `ssoLogin`:

```python
            ) as r:
                body = await r.json()
            if body.get("twoFactorAuthenticationMethod"):
                raise RuntimeError("2FA non gestita")
            login_auth = _b64d(body["successfullLoginRedirect"])
```

con:

```python
            ) as r:
                status = r.status
                try:
                    body = await r.json(content_type=None)
                except Exception:
                    body = {}
            if body.get("twoFactorAuthenticationMethod"):
                raise RuntimeError("2FA non gestita")
            redir = body.get("successfullLoginRedirect")
            if not redir:
                if status in (400, 401, 403) or status < 300:
                    raise MyAreaAuthError(f"login rifiutato (HTTP {status})")
                raise RuntimeError(f"ssoLogin HTTP {status}: {body}")
            login_auth = _b64d(redir)
```

`__init__.py` non cambia.

## 3. Riavvio

Riavvia HA. Per provare: *Dispositivi e servizi > MyArea > ⋮ > Riconfigura*.
