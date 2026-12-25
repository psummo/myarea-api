"""Client async MyArea (stessa catena dello script)."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import random
import string
import time
from datetime import date, datetime, timedelta
from math import ceil
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

import aiohttp

from .calendario import giorni_piano_ferie, ore_attese, ore_init
from .const import (
    ANAG_ID,
    API,
    AUTHORIZE_CLIENT,
    CLIENT_INFO_B64,
    DEFAULT_APPROVER,
    JUSTIF,
    LOGIN,
    TM,
    TMAPI,
    WWW,
)

_LOGGER = logging.getLogger(__name__)


class MyAreaAuthError(Exception):
    """Utente o password rifiutati dal portale."""


def _b64(s: str) -> str:
    return base64.b64encode(s.encode()).decode()


def _b64d(s: str) -> str:
    return base64.b64decode(s + "=" * (-len(s) % 4)).decode()


def _https(url: str) -> str:
    return "https://" + url[7:] if url.startswith("http://") else url


def pick(d: Any, *names: str) -> Any:
    if not isinstance(d, dict):
        return None
    lower = {str(k).lower(): v for k, v in d.items()}
    for n in names:
        if n in d and d[n] not in (None, ""):
            return d[n]
        if n.lower() in lower and lower[n.lower()] not in (None, ""):
            return lower[n.lower()]
    return None


def _find_instances(obj: Any) -> list:
    """Primo elenco di dict con 'idCliente' trovato nel JSON (a qualsiasi livello)."""
    if isinstance(obj, list):
        if obj and all(isinstance(x, dict) and "idCliente" in x for x in obj):
            return obj
        for x in obj:
            r = _find_instances(x)
            if r:
                return r
    elif isinstance(obj, dict):
        for v in obj.values():
            r = _find_instances(v)
            if r:
                return r
    return []


def _hm(v) -> str | None:
    if not v:
        return None
    s = str(v)
    return s[11:16] if "T" in s else s[:5]


def ore_da_richieste(model: dict, day_iso: str) -> int:
    """FERIE o ROL intero -> 0, ROL a fascia -> 8 - ore (per eccesso), altrimenti 8."""
    rol_min = 0
    revocate = {r.get("idRequest") for r in model.get("revoked") or []}
    for stato in ("waiting", "approved"):
        for r in model.get(stato) or []:
            if stato == "approved" and r.get("idRequest") in revocate:
                continue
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


def jwt_exp(token: str) -> int | None:
    try:
        part = token.split(".")[1]
        part += "=" * (-len(part) % 4)
        return int(json.loads(base64.urlsafe_b64decode(part))["exp"])
    except Exception:
        return None


def _hhmm_to_utc(hhmm: str) -> str:
    h, m = (int(x) for x in hhmm.split(":"))
    return f"{h:02d}:{m:02d}"


class MyAreaApi:
    def __init__(self, session: aiohttp.ClientSession, user: str, password: str) -> None:
        self._s = session
        self._user = user
        self._password = password
        self.jwt: str | None = None
        self.anag_id = ANAG_ID
        self._ts_opened = False
        self._lock = asyncio.Lock()

    def _anag(self) -> int:
        if not self.anag_id:
            raise RuntimeError("ID anagrafica sconosciuto: il login non ha restituito currentAnagId")
        return int(self.anag_id)

    async def ensure_jwt(self) -> None:
        if self.jwt and jwt_exp(self.jwt) and jwt_exp(self.jwt) - time.time() > 120:
            return
        async with self._lock:
            if self.jwt and jwt_exp(self.jwt) and jwt_exp(self.jwt) - time.time() > 120:
                return
            await self.login()

    async def _get(self, url: str, allow_redirects: bool = False, **kw) -> aiohttp.ClientResponse:
        headers = kw.pop("headers", {})
        headers.setdefault(
            "User-Agent",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36",
        )
        return await self._s.get(_https(url), allow_redirects=allow_redirects, headers=headers, timeout=45, **kw)

    async def _follow(self, url: str) -> tuple[aiohttp.ClientResponse, list[str]]:
        urls = []
        url = _https(url)
        resp = None
        for _ in range(12):
            resp = await self._get(url)
            urls.append(str(resp.url))
            loc = resp.headers.get("Location")
            if loc and resp.status in (301, 302, 303, 307, 308):
                await resp.release()
                url = _https(urljoin(url, loc))
                urls.append(url)
                continue
            return resp, urls
        raise RuntimeError("troppi redirect")

    def _qid(self, urls: list[str], key: str) -> str | None:
        for u in urls:
            q = parse_qs(urlparse(u).query)
            if key in q:
                return q[key][0]
        return None

    async def _check_user_instances(self, ess: str, refresh: str | None, user: dict) -> list:
        """checkUserInstancesDirect: istanze (idCliente) dell'utente e currentUser completo.
        Se fallisce ritorna [] e si usa il ripiego."""
        body = {
            "access_token": ess,
            "refresh_token": refresh,
            "language_code": user.get("language_Code") or "IT",
            "client_info": "%s_%s" % (
                "".join(random.choices("0123456789abcdef", k=32)),
                "".join(random.choices(string.ascii_letters + string.digits, k=20)),
            ),
            "user_name": user.get("user_Name"),
            "company_anag_code": user.get("company_Anag_Code"),
            "ignoreEmptyCustomers": True,
        }
        try:
            async with self._s.post(
                f"{TMAPI}/authentication/v1/api/auth/checkUserInstancesDirect",
                json=body,
                headers={"Origin": TM, "Referer": f"{TM}/"},
                timeout=30,
            ) as r:
                r.raise_for_status()
                resp = await r.json(content_type=None)
            cu = (resp.get("model") or {}).get("currentUser")
            if isinstance(cu, dict):
                user.update({k: v for k, v in cu.items() if v is not None})
            return _find_instances(resp)
        except Exception:
            return []

    async def login(self) -> None:
        resp, urls = await self._follow(AUTHORIZE_CLIENT)
        text = await resp.text()
        await resp.release()
        sso_data = self._qid(urls, "ssoData")
        if not sso_data:
            request_id = self._qid(urls, "requestId")
            if not request_id:
                import re
                m = re.search(r"requestId=([A-Za-z0-9_-]+)", text or "")
                request_id = m.group(1) if m else None
            if not request_id:
                raise RuntimeError("requestId mancante. URL: " + " | ".join(urls[-3:]))
            saved = _b64(request_id)
            await self._s.post(
                f"{API}/v1/auth/loginAuth/checkSavedRequest",
                data=saved,
                headers={"Content-Type": "text/plain", "Origin": LOGIN},
                timeout=30,
            )
            async with self._s.post(
                f"{API}/v1/login/ssoLogin",
                json={
                    "username": _b64(self._user),
                    "password": _b64(self._password),
                    "clientInfo": CLIENT_INFO_B64,
                    "savedRequest": saved,
                    "mobile": False,
                },
                headers={"Origin": LOGIN, "Referer": f"{LOGIN}/"},
                timeout=30,
            ) as r:
                status = r.status
                try:
                    body = await r.json(content_type=None)
                except Exception:
                    body = {}
            if not isinstance(body, dict):
                body = {}
            if body.get("twoFactorAuthenticationMethod"):
                raise RuntimeError("2FA non gestita")
            redir = body.get("successfullLoginRedirect")
            if not redir:
                if status in (400, 401, 403) or status < 300:
                    raise MyAreaAuthError(f"login rifiutato (HTTP {status})")
                raise RuntimeError(f"ssoLogin HTTP {status}")
            login_auth = _b64d(redir)
            resp, urls = await self._follow(login_auth)
            await resp.release()
            sso_data = self._qid(urls, "ssoData")
        if not sso_data:
            raise RuntimeError("ssoData mancante. URL: " + " | ".join(urls[-3:]))
        async with self._s.post(
            f"{API}/v1/ess-fe/sso/decrypt",
            data=sso_data,
            headers={"Content-Type": "text/plain", "Origin": WWW},
            timeout=30,
        ) as r:
            dec = await r.json()
        ess = dec.get("access_token")
        refresh = dec.get("refresh_token")
        async with self._s.get(
            f"{API}/v1/ess/user/userInfo",
            headers={"Authorization": f"Bearer {ess}", "Origin": WWW},
            timeout=30,
        ) as r:
            info = await r.json()
        if not isinstance(info, dict):
            info = {}
        # /ess/user (chiamata dall'app TM) aggiunge user_id, type, ecc.
        try:
            async with self._s.get(
                f"{API}/v1/ess/user",
                headers={"Authorization": f"Bearer {ess}", "Origin": TM, "Referer": f"{TM}/"},
                timeout=30,
            ) as r:
                extra = await r.json(content_type=None)
            if isinstance(extra, dict):
                for k in ("model", "data", "result", "user", "currentUser"):
                    if isinstance(extra.get(k), dict):
                        extra = extra[k]
                        break
                info = {**info, **{k: v for k, v in extra.items() if v not in (None, "")}}
        except Exception:
            pass
        company_code = pick(info, "company_Code", "company_code")
        client = pick(info, "selectedClientId", "clientId", "client_id") or pick(
            dec, "selectedClientId", "clientId", "client_id"
        )
        if not client:
            # ripiego: prima parola di company_code, in maiuscolo (come lo script)
            cc = str(company_code or "").split()
            client = cc[0].upper() if cc else None
        user = {
            "language_Code": pick(info, "language_Code", "language_code") or "IT",
            "company_Id": pick(info, "company_Id", "company_id"),
            "user_Id": pick(info, "user_Id", "user_id"),
            "user_Name": pick(info, "user_Name", "user_name") or self._user,
            "surname": pick(info, "surname"),
            "company_Anag_Code": pick(info, "company_Anag_Code", "company_anag_code")
            or dec.get("company_anag_code"),
            "xpers_Key": pick(info, "xpers_Key", "xpers_key"),
            "name": pick(info, "name"),
            "company_Code": company_code,
            "fiscal_Code": pick(info, "fiscal_Code", "fiscal_code"),
            "email": pick(info, "email"),
            "type": pick(info, "type") or "DP",
            "selectedClientId": client,
            "selectedClientDescription": None,
        }
        instances = await self._check_user_instances(ess, refresh, user)
        if instances:
            user["selectedClientId"] = instances[0].get("idCliente")
        if not user.get("selectedClientId"):
            raise RuntimeError("ID cliente/azienda non trovato al login")
        if not instances:
            instances = [
                {
                    "idCliente": user["selectedClientId"],
                    "descrizione": company_code or user["selectedClientId"],
                    "applicationUrl": None,
                    "blockMessages": [],
                    "alertMessages": [],
                }
            ]
        pl = {
            "essToken": ess,
            "refreshToken": refresh,
            "essExpire": None,
            "token": None,
            "currentAnagId": None,
            "isAdmin": False,
            "currentUser": user,
            "activeInstances": instances,
            "language": "it",
            "impersonatedUser": None,
            "hasColleagues": False,
            "showTutorial": False,
            "confirmationCode": None,
            "applicationUrl": None,
            "ticketId": None,
            "useSegregation": False,
            "forcedDate": None,
        }
        async with self._s.post(
            f"{TMAPI}/authentication/v1/api/auth/PerformLogin",
            json=pl,
            headers={"Origin": TM, "Content-Type": "application/json"},
            timeout=30,
        ) as r:
            out = await r.json()
        model = out.get("model") or {}
        self.jwt = model.get("token")
        if model.get("currentAnagId"):
            self.anag_id = int(model["currentAnagId"])
        if not self.jwt:
            raise RuntimeError(f"PerformLogin senza JWT: {out}")
        self._ts_opened = False

    async def tmapi(self, path: str, payload: dict, module: str = "core") -> dict:
        async with self._lock:
            return await self._tmapi(path, payload, module)

    async def _tmapi(self, path: str, payload: dict, module: str = "core") -> dict:
        if not (self.jwt and jwt_exp(self.jwt) and jwt_exp(self.jwt) - time.time() > 120):
            await self.login()
        await asyncio.sleep(0.6)
        url = f"{TMAPI}/{module}/v1/api/{path}"
        for attempt in (1, 2):
            async with self._s.post(
                url,
                json=payload,
                headers={
                    "Authorization": f"Bearer {self.jwt}",
                    "Content-Type": "application/json",
                    "timezone-offset": "-120",
                    "Origin": TM,
                },
                timeout=30,
            ) as r:
                if r.status == 401:
                    self.jwt = None
                    await self.login()
                    continue
                data = await r.json()
            msg = str(data.get("errorMessage") or data)
            if data.get("didError") and "DbContext" in msg and attempt == 1:
                await asyncio.sleep(1.5)
                continue
            if data.get("didError"):
                raise RuntimeError(data.get("errorMessage") or str(data))
            return data
        raise RuntimeError("tmapi fallita dopo retry")

    async def month_requests(self, year: int, month: int) -> dict:
        return await self.tmapi(
            "dashboard/GetMonthRequests",
            {"isLoan": False, "selectedPersonId": None, "year": year, "month": month},
        )

    async def save_visit(self) -> None:
        await self.tmapi("log/SaveVisit", {"pageName": "ts-details"})

    async def timesheet_row(self, year: int, month: int) -> dict:
        data = await self.tmapi(
            "timeSheet/GetTimeSheetSummary",
            {"idAnag": self._anag(), "year": year, "showSquaring": False},
            module="timesheet",
        )
        for row in (data.get("model") or {}).get("timeSheets") or []:
            if int(row.get("monthNumber") or 0) == month:
                return row
        return {}

    async def assert_aperto(self, year: int, month: int) -> dict:
        row = await self.timesheet_row(year, month)
        status = row.get("status")
        tsid = int(row.get("timeSheetId") or 0)
        if status == 2 or tsid == 0 or status == -1:
            raise RuntimeError(
                f"Timesheet {month:02d}/{year} chiuso o inesistente (status={status}). "
                "Solo elenco/quadratura."
            )
        return row

    async def chiudi_mese(self, year: int, month: int) -> str:
        row = await self.timesheet_row(year, month)
        tsid = int(row.get("timeSheetId") or 0)
        if not tsid:
            raise RuntimeError(f"Nessun timesheet {month:02d}/{year}")
        if row.get("status") == 2:
            return f"Timesheet {month:02d}/{year} già chiuso"
        req = await self.month_requests(year, month)
        waiting = (req.get("model") or {}).get("waiting") or []
        if waiting:
            raise RuntimeError(
                f"Non chiudo {month:02d}/{year}: {len(waiting)} richieste in attesa"
            )
        chk = await self.tmapi(
            "timeSheet/CheckTimeSheet",
            {"closing": True, "timesheetId": tsid},
            module="timesheet",
        )
        infos = ((chk.get("model") or {}).get("checkinfos") or {})
        if infos.get("error"):
            raise RuntimeError(f"CheckTimeSheet ko: {infos.get('errormsgs')}")
        out = await self.tmapi(
            "timeSheet/TimesheetOperation",
            {
                "timesheetIds": [tsid],
                "operation": 0,
                "approverId": None,
                "closedTo": None,
            },
            module="timesheet",
        )
        ok = ((out.get("model") or [{}])[0] or {}).get("result")
        if ok is False:
            raise RuntimeError(f"Chiusura fallita: {out}")
        return f"Timesheet {month:02d}/{year} chiuso (id {tsid})"

    async def apri_mese(self, year: int, month: int) -> str:
        row = await self.timesheet_row(year, month)
        tsid = int(row.get("timeSheetId") or 0)
        if not tsid:
            raise RuntimeError(f"Nessun timesheet {month:02d}/{year}")
        await self.save_visit()
        if row.get("status") != 2:
            return f"Timesheet {month:02d}/{year} già aperto (id {tsid})"
        out = await self.tmapi(
            "timeSheet/TimesheetOperation",
            {"timesheetIds": [tsid], "operation": 1, "approverId": None, "closedTo": None},
            module="timesheet",
        )
        ok = ((out.get("model") or [{}])[0] or {}).get("result")
        if ok is False:
            raise RuntimeError(f"Apertura fallita: {out}")
        return f"Timesheet {month:02d}/{year} aperto (id {tsid})"

    async def init_mese(self, year: int, month: int) -> str:
        today = date.today()
        if (year, month) != (today.year, today.month):
            raise RuntimeError(f"Init solo sul mese attuale ({today.month:02d}/{today.year})")
        row = await self.timesheet_row(year, month)
        tsid = int(row.get("timeSheetId") or 0)
        if not tsid:
            raise RuntimeError(f"Mese {month:02d}/{year} non esiste (id=0)")
        if row.get("status") == 2:
            raise RuntimeError(f"Timesheet {month:02d}/{year} chiuso, non inizializzo")
        await self.save_visit()
        detail = await self.tmapi(
            "timeSheet/GetTimeSheetDetail",
            {"timesheetId": tsid, "day": None},
            module="timesheet",
        )
        model = detail.get("model") or {}
        orders = model.get("orders") or []
        if not orders:
            prev = await self.tmapi(
                "timeSheet/GetPreviousMonthOrders",
                {"timesheetId": tsid, "day": None},
                module="timesheet",
            )
            orders = prev.get("model") or []
        if not orders:
            raise RuntimeError("GetPreviousMonthOrders vuoto")
        step = (orders[0].get("steps") or [{}])[0]
        order_id = orders[0].get("id") or step.get("orderId")
        step_id = step.get("id")
        node_id = step.get("nodeId")
        # Ore per giorno: richieste già presenti (FERIE -> 0, ROL -> 8 - ore),
        # poi festivi nazionali e giorni con 0 ore attese nel timesheet (piano
        # ferie annuale, che non compare tra le richieste del mese) -> 0.
        req = (await self.month_requests(year, month)).get("model") or {}
        attese = ore_attese(detail)
        n = skip = zero = 0
        giorni = []
        for d in model.get("days") or []:
            iso = str(d.get("date") or d.get("day") or "")[:10]
            if not iso or iso == "None":
                continue
            giorni.append((iso, bool(d.get("isRest") or d.get("isHoliday") or d.get("isVacancy"))))
        if not giorni:
            import calendar
            for d in range(1, calendar.monthrange(year, month)[1] + 1):
                giorni.append((f"{year:04d}-{month:02d}-{d:02d}", date(year, month, d).weekday() >= 5))
        for iso, rosso in giorni:
            if rosso:
                skip += 1
                continue
            ore, _motivo = ore_init(ore_da_richieste(req, iso), iso, attese)
            if ore == 0:
                zero += 1
            await self.tmapi(
                "timeSheet/AddTimeSheetHour",
                {
                    "day": iso + "T00:00:00",
                    "hourTypeId": 2,
                    "notes": None,
                    "orderId": order_id,
                    "stepId": step_id,
                    "nodeId": node_id,
                    "timesheetId": tsid,
                    "value": ore,
                    "planned": False,
                    "dayOnly": False,
                },
                module="timesheet",
            )
            n += 1
        code = orders[0].get("code") or ""
        return f"Init {month:02d}/{year} id {tsid}: ore su {n} giorni ({code}), {zero} a 0 (ferie/festivi), skip {skip}. Nessuna riapertura."

    def flatten_month(self, data: dict) -> dict[str, list]:
        model = (data or {}).get("model") or {}
        out = {k: [] for k in ("waiting", "approved", "rejected", "suspended", "revoked")}
        for stato in out:
            for r in model.get(stato) or []:
                j = r.get("justification") or {}
                t0 = j.get("tooltipFromTime") or j.get("gridFromTime")
                t1 = j.get("tooltipToTime") or j.get("gridToTime")
                fascia = ""
                if t0:
                    s0 = str(t0)
                    s1 = str(t1 or "")
                    fascia = f"{s0[11:16] if 'T' in s0 else s0[:5]}-{s1[11:16] if 'T' in s1 else s1[:5]}"
                dal = str(j.get("fromDate") or "")[:10]
                wd = ""
                try:
                    wd = ["lunedì","martedì","mercoledì","giovedì","venerdì","sabato","domenica"][datetime.strptime(dal, "%Y-%m-%d").weekday()]
                except Exception:
                    pass
                out[stato].append(
                    {
                        "id": r.get("idRequest"),
                        "causale": (j.get("code") or j.get("name") or "").upper(),
                        "dal": dal,
                        "al": str(j.get("toDate") or j.get("fromDate") or "")[:10],
                        "fascia": fascia,
                        "wd": wd,
                    }
                )
        rev_ids = {x["id"] for x in out["revoked"] if x.get("id")}
        rev_sig = {(x["causale"], x["dal"], x["al"], x["fascia"]) for x in out["revoked"]}
        out["approved"] = [
            x
            for x in out["approved"]
            if x.get("id") not in rev_ids
            and (x["causale"], x["dal"], x["al"], x["fascia"]) not in rev_sig
        ]
        return out

    async def snapshot(self, year: int, month: int) -> dict:
        req = await self.month_requests(year, month)
        elenco = self.flatten_month(req)
        first = datetime(year, month, 1)
        prev = first - timedelta(days=1)
        stamp = prev.strftime("%Y-%m-%dT23:00:00.000Z")
        quad = []
        # None = timesheet non leggibile (diverso da "nessun giorno di ferie")
        piano = None
        try:
            ts = await self.tmapi(
                "timeSheet/GetTimeSheetId",
                {"idAnag": self._anag(), "timeSheetDate": stamp},
                module="timesheet",
            )
            detail = await self.tmapi(
                "timeSheet/GetTimeSheetDetail",
                {"timesheetId": int(ts["model"]), "day": None},
                module="timesheet",
            )
            attese = ore_attese(detail)
            if attese:
                piano = giorni_piano_ferie(attese, elenco["waiting"] + elenco["approved"])
            model = detail.get("model") or {}
            for c in model.get("checks") or []:
                if c.get("id") == 1 or "QUADRATURA" in str(c.get("name") or "").upper():
                    for d in c.get("days") or []:
                        err = d.get("errors") or []
                        dich = d.get("orderHours")
                        att = d.get("presenceHours")
                        if err or (dich is not None and att is not None and str(dich) != str(att)):
                            quad.append(
                                {
                                    "giorno": str(d.get("day") or "")[:10],
                                    "dichiarato": dich,
                                    "atteso": att,
                                    "errori": "; ".join(str(x) for x in err) if err else "",
                                }
                            )
        except Exception as err:
            _LOGGER.warning("Timesheet %02d/%s non letto: %s", month, year, err)
        return {
            "elenco": elenco,
            "quadratura": quad,
            "ferie_piano": piano,
            "year": year,
            "month": month,
        }

    async def add_justification(
        self,
        causale: str,
        day: str,
        dalle: str | None = None,
        alle: str | None = None,
        al: str | None = None,
    ) -> dict:
        jid = JUSTIF[causale.upper()]
        det = await self.tmapi(
            "daily/GetJustificationDetails",
            {
                "justifId": jid,
                "selectedDay": day + "T00:00:00.000Z",
                "selectedPersonId": None,
                "isLoan": False,
                "forSplit": False,
            },
        )
        apps = (det.get("model") or {}).get("approvers") or []
        approver = apps[0]["idApprover"] if apps else DEFAULT_APPROVER
        if approver is None:
            raise RuntimeError(f"Nessun approvatore trovato per {causale} del {day}")
        intera = not (dalle and alle)
        body = {
            "justifId": jid,
            "idApprover": approver,
            "selectedPersonId": None,
            "isLoan": False,
            "selectedDay": day,
            "timeSlot": 1 if intera else 0,
            "fromDay": day,
            "toDay": al or day,
            "fromTime": None if intera else f"2000-01-31T{_hhmm_to_utc(dalle)}:00.000Z",
            "toTime": None if intera else f"2000-01-31T{_hhmm_to_utc(alle)}:00.000Z",
        }
        return await self.tmapi("managerequests/AddJustification", body)

    async def day_justifications(self, day: str) -> list:
        """Giustificativi del giorno, compresi quelli del piano ferie annuale."""
        data = await self.tmapi(
            "daily/getDayJustifications",
            {"date": day + "T00:00:00.000Z", "selectedPersonId": None, "isLoan": False},
        )
        return (data.get("model") or {}).get("justifications") or []

    async def togli_giustificativo(self, day: str, voce: dict) -> None:
        azione = "DeleteJustification" if voce.get("delete") else "RevokeJustification"
        out = await self.tmapi(
            f"managerequests/{azione}",
            {
                "dayJustifId": voce["dayJustifId"],
                "selectedDay": day + "T00:00:00.000Z",
                "selectedPersonId": None,
                "isLoan": False,
            },
        )
        model = out.get("model") or {}
        if not model.get("result"):
            raise RuntimeError(f"ferie del {day} non tolte: {model.get('message') or model}")

    async def delete_or_revoke(self, id_request: int, waiting: bool) -> dict:
        path = "managerequests/DeleteRequest" if waiting else "managerequests/RevokeRequest"
        return await self.tmapi(
            path, {"idRequest": id_request, "selectedPersonId": None, "isLoan": False}
        )

    async def set_hours(self, day: str, hours: float) -> None:
        y, m, _ = (int(x) for x in day.split("-"))
        first = datetime(y, m, 1)
        prev = first - timedelta(days=1)
        stamp = prev.strftime("%Y-%m-%dT23:00:00.000Z")
        ts = await self.tmapi(
            "timeSheet/GetTimeSheetId",
            {"idAnag": self._anag(), "timeSheetDate": stamp},
            module="timesheet",
        )
        tsid = int(ts["model"])
        if not self._ts_opened:
            await self.tmapi("log/SaveVisit", {"pageName": "ts-details"})
            self._ts_opened = True
        detail = await self.tmapi(
            "timeSheet/GetTimeSheetDetail",
            {"timesheetId": tsid, "day": None},
            module="timesheet",
        )
        model = detail.get("model") or {}
        orders = model.get("orders") or []
        if not orders:
            return
        step = (orders[0].get("steps") or [{}])[0]
        # scrive sempre il valore richiesto (prima saltava se ne leggeva uno uguale
        # su un'altra voce ore, e le FERIE restavano a 8)
        await self.tmapi(
            "timeSheet/AddTimeSheetHour",
            {
                "day": day + "T00:00:00",
                "hourTypeId": 2,
                "notes": None,
                "orderId": orders[0].get("id") or step.get("orderId"),
                "stepId": step.get("id"),
                "nodeId": step.get("nodeId"),
                "timesheetId": tsid,
                "value": hours,
                "planned": False,
                "dayOnly": False,
            },
            module="timesheet",
        )
