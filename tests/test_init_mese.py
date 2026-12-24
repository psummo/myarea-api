"""Test di init_mese: ferie da piano annuale (0 ore attese) e festivi.

python3 -m unittest discover -s tests
"""

import asyncio
import importlib
import os
import sys
import types
import unittest
from datetime import date
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import myarea_tm  # noqa: E402

# Carica l'integrazione HA senza Home Assistant: pacchetto finto che punta
# alla cartella, così __init__.py (che importa homeassistant) non gira.
_pkg = types.ModuleType("myarea_ha")
_pkg.__path__ = [os.path.join(ROOT, "custom_components", "myarea")]
sys.modules["myarea_ha"] = _pkg
cal = importlib.import_module("myarea_ha.calendario")
try:
    ha_api = importlib.import_module("myarea_ha.api")
except ImportError:  # aiohttp mancante
    ha_api = None


def detail_dicembre():
    """Timesheet 12/2026 come lo restituisce GetTimeSheetDetail (ridotto)."""
    days, checks = [], []
    for d in range(1, 32):
        iso = "2026-12-%02d" % d
        rest = date(2026, 12, d).weekday() >= 5
        days.append({"date": iso + "T00:00:00", "isRest": rest, "isHoliday": False, "isVacancy": False})
        att = "0,00" if rest or d in (8, 21, 22, 23, 24, 25, 28, 29, 30, 31) else "8,00"
        checks.append({"day": iso + "T00:00:00", "orderHours": "8,00", "presenceHours": att})
    return {"model": {"days": days, "checks": [{"id": 1, "name": "QUADRATURA ORE", "days": checks}]}}


RICHIESTE = {"model": {
    "approved": [{"idRequest": 1, "justification": {
        "code": "ROL", "fromDate": "2026-12-07T00:00:00", "toDate": "2026-12-07T00:00:00",
        "tooltipFromTime": "09:00", "tooltipToTime": "13:00"}}],
    "rejected": [{"idRequest": 2, "justification": {
        "code": "FERIE", "fromDate": "2026-12-08T00:00:00", "toDate": "2026-12-08T00:00:00"}}],
}}

ATTESI_ZERO = {"2026-12-%02d" % d for d in (8, 21, 22, 23, 24, 28, 29, 30, 31)}


class TestCalendario(unittest.TestCase):
    def test_festivi(self):
        for mod in (cal, myarea_tm):
            self.assertTrue(mod.festivo_nazionale("2026-12-08"))
            self.assertTrue(mod.festivo_nazionale("2026-04-06"))  # Pasquetta 2026
            self.assertTrue(mod.festivo_nazionale("2027-03-29"))  # Pasquetta 2027
            self.assertFalse(mod.festivo_nazionale("2026-12-09"))

    def test_ore_attese(self):
        att = cal.ore_attese(detail_dicembre())
        self.assertEqual(att["2026-12-21"], 0)
        self.assertEqual(att["2026-12-15"], 8)
        self.assertEqual(att, myarea_tm.ore_attese(detail_dicembre()))

    def test_ore_init(self):
        att = cal.ore_attese(detail_dicembre())
        self.assertEqual(cal.ore_init(8, "2026-12-08", {})[0], 0)   # festivo anche senza checks
        self.assertEqual(cal.ore_init(8, "2026-12-22", att)[0], 0)  # piano ferie
        self.assertEqual(cal.ore_init(8, "2026-12-15", att)[0], 8)
        self.assertEqual(cal.ore_init(4, "2026-12-07", att)[0], 4)  # ROL a fascia


PIANO = ["2026-12-%02d" % d for d in (21, 22, 23, 24, 28, 29, 30, 31)]


class TestPianoFerie(unittest.TestCase):
    def test_giorni(self):
        for mod in (cal, myarea_tm):
            att = mod.ore_attese(detail_dicembre())
            self.assertEqual(mod.giorni_piano_ferie(att, []), PIANO)
            # una FERIE richiesta spiega lo zero, uno SMWO no
            ric = [{"causale": "FERIE", "dal": "2026-12-22", "al": "2026-12-23"},
                   {"causale": "SMWO", "dal": "2026-12-24", "al": "2026-12-24"}]
            self.assertEqual(
                mod.giorni_piano_ferie(att, ric),
                [g for g in PIANO if g not in ("2026-12-22", "2026-12-23")],
            )

    def test_stato_giorno(self):
        data = {"year": 2026, "month": 12, "ferie_piano": PIANO, "elenco": {"approved": [
            {"causale": "SMWO", "dal": "2026-12-07", "al": "2026-12-07", "fascia": "13:00-18:00"},
            {"causale": "ROL", "dal": "2026-12-07", "al": "2026-12-07", "fascia": "09:00-13:00"}]}}
        for giorno, atteso in (
            ("2026-12-24", "ferie (piano)"), ("2026-12-25", "festivo"), ("2026-12-26", "festivo"),
            ("2026-12-27", "weekend"), ("2026-12-15", "lavorativo"),
            ("2026-12-07", "ROL 09:00-13:00, SMWO 13:00-18:00"), ("2027-01-04", None),
        ):
            self.assertEqual(cal.stato_giorno(data, giorno), atteso, giorno)
        self.assertIsNone(cal.stato_giorno({**data, "ferie_piano": None}, "2026-12-15"))


def lavorativi():
    return {"2026-12-%02d" % d for d in range(1, 32) if date(2026, 12, d).weekday() < 5}


class TestInitScript(unittest.TestCase):
    def test_init_mese(self):
        c = myarea_tm.MyArea.__new__(myarea_tm.MyArea)
        scritte = {}
        c.timesheet_row = lambda y, m: {"timeSheetId": 99, "status": 1}
        c.save_visit = lambda: None
        c.open_timesheet = lambda y, m: (99, detail_dicembre())
        c.previous_month_orders = lambda tsid: [{}]
        c.extract_order = lambda d: {"orderId": 1, "stepId": 2, "nodeId": 3}
        c.month_requests = lambda y, m: RICHIESTE
        c.set_hours_if_needed = lambda tsid, det, iso, ore, order: scritte.__setitem__(iso, ore)
        with mock.patch.object(myarea_tm, "datetime", wraps=myarea_tm.datetime) as dt, \
                mock.patch("builtins.print"):
            dt.now.return_value = myarea_tm.datetime(2026, 12, 1, 8, 5)
            c.init_mese(2026, 12)
        self.assertEqual(set(scritte), lavorativi())
        for iso, ore in scritte.items():
            atteso = 0 if iso in ATTESI_ZERO or iso == "2026-12-25" else (4 if iso == "2026-12-07" else 8)
            self.assertEqual(ore, atteso, iso)


@unittest.skipIf(ha_api is None, "aiohttp non installato")
class TestInitHA(unittest.TestCase):
    def test_snapshot_piano_ferie(self):
        api = ha_api.MyAreaApi.__new__(ha_api.MyAreaApi)
        api.anag_id = 1
        rotto = False

        async def tmapi(path, payload, module="core"):
            if path.endswith("GetMonthRequests"):
                return RICHIESTE
            if rotto:
                raise RuntimeError("timesheet non disponibile")
            return {"model": 99} if path.endswith("GetTimeSheetId") else detail_dicembre()

        api.tmapi = tmapi
        self.assertEqual(asyncio.run(api.snapshot(2026, 12))["ferie_piano"], PIANO)
        rotto = True
        self.assertIsNone(asyncio.run(api.snapshot(2026, 12))["ferie_piano"])

    def test_init_mese(self):
        api = ha_api.MyAreaApi.__new__(ha_api.MyAreaApi)
        scritte = {}

        async def tmapi(path, payload, module="core"):
            if path.endswith("GetTimeSheetSummary"):
                return {"model": {"timeSheets": [{"monthNumber": 12, "timeSheetId": 99, "status": 1}]}}
            if path.endswith("GetTimeSheetDetail"):
                d = detail_dicembre()
                d["model"]["orders"] = [{"id": 1, "steps": [{"id": 2, "nodeId": 3}]}]
                return d
            if path.endswith("GetMonthRequests"):
                return RICHIESTE
            if path.endswith("AddTimeSheetHour"):
                scritte[payload["day"][:10]] = payload["value"]
            return {}

        api.tmapi = tmapi
        api.anag_id = 1
        fake_date = mock.Mock(wraps=date)
        fake_date.today.return_value = date(2026, 12, 1)
        with mock.patch.object(ha_api, "date", fake_date):
            msg = asyncio.run(api.init_mese(2026, 12))
        self.assertIn("a 0", msg)
        self.assertEqual(set(scritte), lavorativi())
        for iso, ore in scritte.items():
            atteso = 0 if iso in ATTESI_ZERO or iso == "2026-12-25" else (4 if iso == "2026-12-07" else 8)
            self.assertEqual(ore, atteso, iso)


if __name__ == "__main__":
    unittest.main()
