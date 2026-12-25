"""Test di ferie annullate o sostituite (HA). python3 -m unittest discover -s tests"""

import asyncio
import importlib
import os
import sys
import types
import unittest
from datetime import date
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if "myarea_ha" not in sys.modules:
    _pkg = types.ModuleType("myarea_ha")
    _pkg.__path__ = [os.path.join(ROOT, "custom_components", "myarea")]
    sys.modules["myarea_ha"] = _pkg
ferie = importlib.import_module("myarea_ha.ferie")


def g(d):
    return "2026-12-%02d" % d


class FintoMyArea:
    def __init__(self, blocchi, approva_subito=True, id_per_giorno=False, **extra):
        self.voci = []
        for i, (a, b) in enumerate(blocchi):
            giorni = range(a, b + 1)
            for d in giorni:
                self.voci.append(dict(
                    {"giorno": g(d), "dayJustifId": (i + 1) * 100 + (d if id_per_giorno else 0),
                     "name": "FERIE", "fromDate": g(a) + "T00:00:00", "toDate": g(b) + "T00:00:00",
                     "delete": False, "revoke": True, "revokeWaiting": False}, **extra))
        self.approva_subito = approva_subito
        self.status = 1
        self.richieste = []
        self.ore = {}
        self.tolti = []
        self.n = 1000

    async def timesheet_row(self, y, m):
        return {"status": self.status}

    async def day_justifications(self, d):
        return [v for v in self.voci if v["giorno"] == d]

    async def togli_giustificativo(self, d, v):
        self.tolti.append(d)
        for x in [x for x in self.voci if x["dayJustifId"] == v["dayJustifId"]]:
            x["revokeWaiting"] = True
        if self.approva_subito:
            self.approva()

    def approva(self):
        self.voci = [v for v in self.voci if not v["revokeWaiting"]]

    async def month_requests(self, y, m):
        return {"model": {}}

    def flatten_month(self, data):
        return {"waiting": list(self.richieste), "approved": []}

    async def delete_or_revoke(self, i, waiting):
        self.richieste = [r for r in self.richieste if r["id"] != i]

    async def add_justification(self, causale, d, al=None):
        self.richieste.append({"id": self.n, "causale": causale, "dal": d, "al": al or d, "fascia": ""})
        self.n += 1

    async def set_hours(self, d, h):
        self.ore[d] = h

    def stato(self):
        return sorted((r["causale"], int(r["dal"][8:]), int(r["al"][8:])) for r in self.richieste)


class FerieHA(unittest.TestCase):
    def setUp(self):
        class Oggi(date):
            @classmethod
            def today(cls):
                return cls(2026, 12, 25)

        p = mock.patch.object(ferie, "date", Oggi)
        p.start()
        self.addCleanup(p.stop)
        self.voci = []

    def conferma(self, api, d, smwo=False):
        return self.riprendi(api, ferie.aggiungi_voce(self.voci, g(d), smwo))

    def riprendi(self, api, voce):
        async def salva():
            pass

        async def smwo(d):
            await api.add_justification("SMWO", d)

        testo = asyncio.run(ferie.avanza(api, voce, self.voci, salva, smwo))
        self.voci.remove(voce)
        return testo

    def test_21_ufficio_poi_22_smwo(self):
        for per_giorno in (False, True):
            with self.subTest(id_per_giorno=per_giorno):
                api = FintoMyArea([(21, 24), (28, 31)], id_per_giorno=per_giorno)
                self.conferma(api, 21)
                self.assertEqual(api.stato(), [("FERIE", 22, 24)])
                self.conferma(api, 22, smwo=True)
                self.assertEqual(api.stato(), [("FERIE", 23, 24), ("SMWO", 22, 22)])
                self.assertEqual(api.ore, {g(21): 8, g(22): 8, g(23): 0, g(24): 0})
                self.assertEqual({v["giorno"] for v in api.voci}, {g(d) for d in range(28, 32)})

    def test_21_e_22_insieme(self):
        api = FintoMyArea([(21, 24), (28, 31)])
        voci = [ferie.aggiungi_voce(self.voci, g(d), False) for d in (21, 22)]
        testi = [self.riprendi(api, v) for v in voci]
        self.assertEqual(api.stato(), [("FERIE", 23, 24)])
        self.assertEqual(api.ore, {g(21): 8, g(22): 8, g(23): 0, g(24): 0})
        self.assertIn("23-24/12", testi[0])

    def test_giorno_in_mezzo_e_rol(self):
        api = FintoMyArea([(21, 24)])
        self.conferma(api, 22)
        self.assertEqual(api.stato(), [("FERIE", 21, 21), ("FERIE", 23, 24)])
        api = FintoMyArea([])
        api.richieste = [{"id": 1, "causale": "ROL", "dal": g(18), "al": g(18), "fascia": ""}]
        self.conferma(api, 18)
        self.assertEqual((api.stato(), api.ore), ([], {g(18): 8}))
        api.richieste = [{"id": 1, "causale": "ROL", "dal": g(18), "al": g(18), "fascia": "09:00-13:00"}]
        self.conferma(api, 18)
        self.assertEqual((api.stato(), api.ore), ([("ROL", 18, 18)], {g(18): 4}))

    def test_revoca_da_approvare(self):
        api = FintoMyArea([(21, 24)], approva_subito=False)
        with self.assertRaises(ferie.Attesa):
            self.conferma(api, 21)
        with self.assertRaises(ferie.Attesa):
            self.conferma(api, 22, smwo=True)
        self.assertEqual((api.stato(), api.ore, api.tolti), ([], {}, [g(21)]))
        api.approva()
        for v in list(self.voci):
            self.riprendi(api, v)
        self.assertEqual(api.stato(), [("FERIE", 23, 24), ("SMWO", 22, 22)])
        self.assertEqual(api.ore, {g(21): 8, g(22): 8, g(23): 0, g(24): 0})

    def test_timesheet_chiuso(self):
        api = FintoMyArea([(21, 24)])
        api.status = 2
        with self.assertRaises(ferie.Attesa):
            self.conferma(api, 21)
        self.assertEqual(api.tolti, [])
        api.status = 1
        self.riprendi(api, self.voci[0])
        self.assertEqual(api.ore[g(21)], 8)

    def test_non_possibile(self):
        altro_mese = FintoMyArea([(28, 31)], toDate="2027-01-05T00:00:00")
        bloccato = FintoMyArea([(28, 31)], revoke=False)
        for api in (altro_mese, bloccato):
            self.voci = []
            with self.assertRaises(ferie.NonPossibile):
                self.conferma(api, 28)
            self.assertEqual((api.tolti, api.ore), ([], {}))

    def test_giorno_senza_ferie_e_festivo_nel_blocco(self):
        api = FintoMyArea([(24, 28)])
        self.conferma(api, 24)
        self.assertEqual(api.stato(), [("FERIE", 28, 28)])
        api = FintoMyArea([])
        self.conferma(api, 18, smwo=True)
        self.assertEqual((api.stato(), api.ore), ([("SMWO", 18, 18)], {g(18): 8}))


if __name__ == "__main__":
    unittest.main()
