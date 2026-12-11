#!/bin/sh
# Scarica il repo myarea-api, confronta custom_components/myarea con quello installato e, se è cambiato, lo sostituisce
# e lascia una notifica. Il riavvio di Home Assistant resta manuale.
set -eu

REPO="${MYAREA_REPO:-github.com/psummo/myarea-api}"
OPTIONS="${OPTIONS_FILE:-/data/options.json}"
CONFIG=/config
[ -d "$CONFIG" ] || CONFIG=/homeassistant
DST="$CONFIG/custom_components/myarea"
WORK=$(mktemp -d)
export GIT_TERMINAL_PROMPT=0

TOKEN=""
BRANCH="main"
if [ -f "$OPTIONS" ]; then
  TOKEN=$(jq -r '.github_token // ""' "$OPTIONS")
  # accetta anche l'URL o utente:token incollato per intero: tengo solo il token
  TOKEN=$(printf '%s' "$TOKEN" | tr -d ' \n\r' | sed -e 's#^https\{0,1\}://##' -e 's#@.*$##' -e 's#^.*:##')
  BRANCH=$(jq -r '.branch // "main"' "$OPTIONS")
  [ -n "$BRANCH" ] || BRANCH=main
fi

mask() { if [ -n "$TOKEN" ]; then sed "s#$TOKEN#***#g"; else cat; fi; }

notify() {
  # $1 = titolo, $2 = messaggio (senza virgolette doppie né a capo)
  curl -sS -X POST \
    -H "Authorization: Bearer ${SUPERVISOR_TOKEN:-}" \
    -H "Content-Type: application/json" \
    -d "{\"notification_id\":\"myarea_installer\",\"title\":\"$1\",\"message\":\"$2\"}" \
    http://supervisor/core/api/services/persistent_notification/create >/dev/null 2>&1 \
    || echo "Notifica non inviata (non è un problema)"
}

if [ ! -d "$CONFIG" ]; then
  echo "ERRORE: la cartella di configurazione non è montata"
  exit 1
fi

if [ -n "$TOKEN" ]; then URL="https://x-access-token:$TOKEN@$REPO"; else URL="https://$REPO"; fi
case "$REPO" in /*|file://*) URL="$REPO" ;; esac

echo "Scarico $REPO (ramo $BRANCH)"
git clone -q --depth 1 --branch "$BRANCH" "$URL" "$WORK/repo" 2>&1 | mask || true
if [ ! -d "$WORK/repo/.git" ]; then
  if [ -z "$TOKEN" ]; then
    WHY="manca la rete o GitHub non risponde (il repo è pubblico, il token non serve)."
  else
    WHY="GitHub non accetta il token (deve essere solo la parte che inizia con github_pat_, senza utente né URL, con accesso al repo myarea-api e non scaduto) oppure il ramo $BRANCH non esiste o manca la rete."
  fi
  echo "ERRORE: non riesco a scaricare il repo: $WHY Lascio tutto com'è."
  notify "MyArea" "Non riesco a scaricare il repo myarea-api: $WHY Il componente installato non è stato toccato."
  exit 1
fi

SRC="$WORK/repo/custom_components/myarea"
if [ ! -f "$SRC/manifest.json" ]; then
  echo "ERRORE: nel repo non c'è custom_components/myarea"
  exit 1
fi
VERSION=$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$SRC/manifest.json")

# BusyBox diff non ha -x: confronto i file a mano (ignoro __pycache__, creata da Home Assistant)
list_files() { (cd "$1" && find . -type f -not -path '*/__pycache__/*' | sort); }
same=0
if [ -d "$DST" ] && [ "$(list_files "$SRC")" = "$(list_files "$DST")" ]; then
  same=1
  for f in $(list_files "$SRC"); do
    cmp -s "$SRC/$f" "$DST/$f" || { same=0; break; }
  done
fi
if [ "$same" = 1 ]; then
  echo "myarea $VERSION già installato e aggiornato: niente da fare"
  exit 0
fi

OLD="nessuna"
if [ -f "$DST/manifest.json" ]; then
  OLD=$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$DST/manifest.json")
fi

mkdir -p "$CONFIG/custom_components"
# copia di sicurezza della versione precedente (fuori da custom_components)
if [ -d "$DST" ]; then
  rm -rf "$CONFIG/myarea_backup"
  cp -r "$DST" "$CONFIG/myarea_backup"
  find "$CONFIG/myarea_backup" -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null || true
fi
rm -rf "$DST"
cp -r "$SRC" "$DST"
find "$DST" -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null || true
echo "myarea installato: $OLD -> $VERSION"

MSG="myarea $VERSION installato (prima: $OLD). Riavvia Home Assistant per caricarlo. La versione precedente è in /config/myarea_backup."
notify "MyArea" "$MSG"
