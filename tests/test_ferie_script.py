"""Test di --cancella e --crea su giorni di ferie. python3 -m unittest discover -s tests"""

import os
import sys
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import myarea_tm  # noqa: E402


def g(d):
    return "2026-12-%02d" % d


class Oggi(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 25, 12, 0)


class Server:
    """Finto MyArea: blocchi del piano ferie e richieste in attesa."""

    def __init__(self, blocchi, approva_subito=True, **extra):
        self.piano = {
            i: dict({"dayJustifId": i, "name": "FERIE", "fromDate": g(a), "toDate": g(b),
                     "delete": False, "revoke": True}, **extra)
            for i, (a, b) in enumerate(blocchi, 1)
        }
        self.approva_subito = approva_subito
        self.approvate = []
        self.attesa, self.ore, self.scritture = {}, {}, []

    def chiedi(self, causale, dal, al):
        self.attesa[1000 + len(self.scritture)] = (causale, dal, al)

    def tmapi(self, path, p, module="core"):
        if path == "daily/getDayJustifications":
            d = p["date"][:10]
            return {"model": {"justifications": [v for v in self.piano.values() if v["fromDate"] <= d <= v["toDate"]]}}
        if path == "dashboard/GetMonthRequests":
            return {"model": {"waiting": [
                {"idRequest": i, "justification": {"code": c, "fromDate": a, "toDate": b}}
                for i, (c, a, b) in self.attesa.items()],
                "approved": self.approvate}}
        if path == "daily/GetJustificationDetails":
            return {"model": {"approvers": [{"idApprover": 5}]}}
        self.scritture.append(path)
        if path == "managerequests/RevokeJustification":
            if self.approva_subito:
                del self.piano[p["dayJustifId"]]
            else:
                self.piano[p["dayJustifId"]]["revokeWaiting"] = True
            return {"model": {"result": True}}
        if path == "managerequests/DeleteRequest":
            del self.attesa[p["idRequest"]]
            return {}
        if path == "managerequests/AddJustification":
            self.chiedi(p["justifId"], p["fromDay"], p["toDay"])
            return {}
        raise AssertionError(path)

    def stato(self):
        return sorted((c, int(a[8:]), int(b[8:])) for c, a, b in self.attesa.values())


class FerieScript(unittest.TestCase):
    def lancia(self, server, *argv):
        M = myarea_tm.MyArea
        with mock.patch.multiple(
            M, tmapi=lambda s, *a, **k: server.tmapi(*a, **k),
            assert_timesheet_aperto=lambda *a: {},
            justif_id=lambda s, c, d: c,
            open_timesheet=lambda *a: (1, {}), extract_order=lambda *a: {},
            set_hours_if_needed=lambda s, t, det, d, h, o: server.ore.__setitem__(int(d[8:]), h),
        ), mock.patch.object(myarea_tm, "datetime", Oggi), mock.patch.object(
            myarea_tm, "cache_jwt_valid", lambda: "x"
        ), mock.patch.dict(os.environ, MYAREA_USER="u", MYAREA_PASS="p"), mock.patch.object(
            sys, "argv", ["myarea_tm.py", *argv]
        ):
            return myarea_tm.main()

    def test_21_annulla_ferie_22_smwo(self):
        s = Server([(21, 24), (28, 31)])
        s.chiedi("SMWO", g(22), g(22))  # SMWO già inviato: resta quello
        self.assertEqual(self.lancia(s, "--cancella", "--causale", "FERIE", "--data", "21"), 0)
        self.assertEqual(s.stato(), [("FERIE", 22, 24), ("SMWO", 22, 22)])
        self.assertEqual(self.lancia(s, "--crea", "--causale", "SMWO", "--data", "22"), 0)
        self.assertEqual(s.stato(), [("FERIE", 23, 24), ("SMWO", 22, 22)])
        self.assertEqual(s.ore, {21: 8, 22: 8, 23: 0, 24: 0})
        self.assertEqual(list(s.piano), [2])

    def test_smwo_nuovo_al_posto_delle_ferie(self):
        s = Server([(21, 24)])
        self.assertEqual(self.lancia(s, "--crea", "--causale", "SMWO", "--data", "22"), 0)
        self.assertEqual(s.stato(), [("FERIE", 21, 21), ("FERIE", 23, 24), ("SMWO", 22, 22)])

    def test_rilancio_con_ferie_revocate_ancora_in_elenco(self):
        # caso reale del 25/12: la FERIE 21-24 revocata resta tra le approvate
        s = Server([(28, 31)])
        s.approvate = [{"idRequest": 9, "justification": {"code": "FERIE", "fromDate": g(21), "toDate": g(24)}}]
        self.assertEqual(self.lancia(s, "--crea", "--causale", "SMWO", "--data", "22"), 0)
        self.assertEqual(self.lancia(s, "--cancella", "--causale", "FERIE", "--data", "21"), 0)
        self.assertEqual((s.stato(), s.ore), ([("SMWO", 22, 22)], {21: 8, 22: 8}))

    def test_cancella_su_un_festivo_lascia_zero_ore(self):
        s = Server([])
        s.chiedi("SMWO", g(25), g(25))
        self.assertEqual(self.lancia(s, "--cancella", "--ancheInAttesa", "--data", "25"), 0)
        self.assertEqual((s.stato(), s.ore), ([], {25: 0}))

    def test_prova(self):
        s = Server([(21, 24)])
        self.assertEqual(self.lancia(s, "--cancella", "--causale", "FERIE", "--data", "21", "--prova"), 0)
        self.assertEqual((s.scritture, s.ore), ([], {}))

    def test_non_possibile(self):
        for extra in ({"revoke": False}, {"toDate": "2027-01-05"}, {"revokeWaiting": True}):
            with self.subTest(extra=extra):
                s = Server([(28, 31)], **extra)
                self.assertEqual(self.lancia(s, "--cancella", "--causale", "FERIE", "--data", "28"), 1)
                self.assertEqual((s.scritture, s.ore), ([], {}))

    def test_revoca_da_approvare(self):
        s = Server([(21, 24)], approva_subito=False)
        self.assertEqual(self.lancia(s, "--crea", "--causale", "SMWO", "--data", "22"), 1)
        self.assertEqual((s.stato(), s.ore), ([], {}))

    def test_senza_ferie(self):
        s = Server([(28, 31)])
        self.assertEqual(self.lancia(s, "--crea", "--causale", "SMWO", "--data", "18"), 0)
        self.assertEqual((s.stato(), s.ore, list(s.piano)), ([("SMWO", 18, 18)], {18: 8}, [1]))


if __name__ == "__main__":
    unittest.main()
