DOMAIN = "myarea"
PLATFORMS: list[str] = ["date", "select", "text", "button", "sensor"]

# ID delle causali (di ripiego: dipendono dall'azienda)
JUSTIF = {"SMWO": 617, "ROL": 20, "FERIE": 19}
# Nessun dato personale nel codice: anagrafica e approvatore arrivano da MyArea
# (currentAnagId al login, approvers di GetJustificationDetails).
DEFAULT_APPROVER: int | None = None
ANAG_ID: int | None = None

SSO = "https://sso.myareaf2a.com"
API = "https://api.myareaf2a.com"
TMAPI = "https://tmapi.myareaf2a.com"
LOGIN = "https://login.myareaf2a.com"
WWW = "https://www.myareaf2a.com"
TM = "https://tm.myareaf2a.com"

AUTHORIZE_CLIENT = (
    f"{SSO}/oauth2/authorize-client/"
    "essapplicationKHtxWIP6GD6v8F37FTl7m91fI33WbRkwf4l9rcCp22Q"
)
CLIENT_INFO_B64 = (
    "ZXNzYXBwbGljYXRpb25KREpoSkRFd0pFRjRiMDk2VUd4dU1XTldUbW81TjB4bWN5"
    "NXVUQzVqWkcxd00xSlNjMEl4UkZCYVpUSlZSRXB0VjJFdlNrSnpXSEZxUzNKUC5t"
    "eUFyZWFGMkEuY29t"
)
