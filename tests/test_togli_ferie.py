"""Test di --togli-ferie. python3 -m unittest discover -s tests"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import myarea_tm  # noqa: E402

DAY = "2026-12-21"


def voce(**kw):
    v = {
        "dayJustifId": 7, "name": "FERIE", "description": "Ferie", "origin": "Piano",
        "fromDate": DAY + "T00:00:00", "toDate": DAY + "T00:00:00",
        "delete": False, "revoke": True,
    }
    v.update(kw)
    return v


class TogliFerie(unittest.TestCase):
    def esegui(self, voci, prova=False, result=True):
        c = myarea_tm.MyArea()
        chiamate = []

        def tmapi(path, payload, module="core"):
            if path == "daily/getDayJustifications":
                return {"model": {"justifications": voci}}
            chiamate.append((path, payload))
            return {"model": {"result": result, "message": "no"}}

        with mock.patch.object(c, "tmapi", side_effect=tmapi):
            return c.togli_ferie(DAY, prova=prova), chiamate

    def test_revoca_e_elimina(self):
        ok, ch = self.esegui([voce()])
        self.assertTrue(ok)
        self.assertEqual(ch[0][0], "managerequests/RevokeJustification")
        self.assertEqual(ch[0][1]["dayJustifId"], 7)
        ok, ch = self.esegui([voce(delete=True)])
        self.assertTrue(ok)
        self.assertEqual(ch[0][0], "managerequests/DeleteJustification")

    def test_non_tocca(self):
        casi = [
            [],
            [voce(name="SMWO", description="Smart working")],
            [voce(toDate="2026-12-24T00:00:00")],
            [voce(revoke=False)],
            [voce(revokeWaiting=True)],
            [voce(dayJustifId=None)],
            [voce(), voce(dayJustifId=8)],
        ]
        for voci in casi:
            with self.subTest(voci=voci):
                ok, ch = self.esegui(voci)
                self.assertFalse(ok)
                self.assertEqual(ch, [])

    def test_prova_non_scrive(self):
        ok, ch = self.esegui([voce()], prova=True)
        self.assertTrue(ok)
        self.assertEqual(ch, [])

    def test_rifiuto(self):
        self.assertFalse(self.esegui([voce()], result=False)[0])


class RifaiFerie(unittest.TestCase):
    """Finto MyArea: blocchi {(dal, al): id}; ogni giorno del blocco ha la voce."""

    VOLUTI = ["2026-12-%02d" % d for d in (23, 24, 28, 29, 30, 31)]

    def esegui(self, blocchi, voluti=None, lavorati=None, smwo=False, revoca_in_attesa=False, conferma=True, prova=False, **extra):
        c = myarea_tm.MyArea()
        blocchi = {b: dict(voce(fromDate=b[0], toDate=b[1], dayJustifId=i), **extra)
                   for i, b in enumerate(blocchi, 1)}
        tolti, creati, ore = [], [], []

        def tmapi(path, payload, module="core"):
            if path == "daily/getDayJustifications":
                d = payload["date"][:10]
                return {"model": {"justifications": [v for b, v in blocchi.items() if b[0] <= d <= b[1]]}}
            self.assertTrue(path.endswith("Justification"), path)
            b = next(b for b, v in blocchi.items() if v["dayJustifId"] == payload["dayJustifId"])
            tolti.append(b)
            if revoca_in_attesa:
                blocchi[b]["revokeWaiting"] = True
            else:
                del blocchi[b]
            return {"model": {"result": True}}

        with mock.patch.multiple(
            c, tmapi=mock.Mock(side_effect=tmapi),
            month_requests=lambda y, m: {"model": {}},
            justif_id=lambda *a: 1,
            justification_details=lambda *a: {"model": {"approvers": [{"idApprover": 5}]}},
            add_justification=lambda cau, d, approver=None, al=None: creati.extend(
                "2026-12-%02d" % x if cau == "FERIE" else cau for x in range(int(d[8:]), int((al or d)[8:]) + 1)),
            open_timesheet=lambda y, m: (1, {}),
            extract_order=lambda d: {},
            set_hours_if_needed=lambda t, det, d, h, o: ore.append((d, h)),
        ):
            ok = c.rifai_ferie(2026, 12, voluti or self.VOLUTI, lavorati=lavorati, smwo=smwo, prova=prova, conferma=lambda: conferma)
        return ok, tolti, creati, ore

    B1 = ("2026-12-21", "2026-12-24")
    B2 = ("2026-12-28", "2026-12-31")

    def test_due_blocchi(self):
        ok, tolti, creati, ore = self.esegui([self.B1, self.B2])
        self.assertTrue(ok)
        self.assertEqual(tolti, [self.B1])
        self.assertEqual(creati, ["2026-12-23", "2026-12-24"])
        self.assertEqual(ore, [("2026-12-23", 0), ("2026-12-24", 0)])

    def test_lavorati(self):
        ok, tolti, creati, ore = self.esegui([self.B1, self.B2], lavorati=["2026-12-21", "2026-12-22"])
        self.assertTrue(ok)
        self.assertEqual(tolti, [self.B1])
        self.assertEqual(creati, ["2026-12-23", "2026-12-24"])
        self.assertEqual(ore, [("2026-12-23", 0), ("2026-12-24", 0), ("2026-12-21", 8), ("2026-12-22", 8)])
        ok, tolti, creati, ore = self.esegui([self.B2], lavorati=["2026-12-18"], smwo=True)
        self.assertEqual((ok, tolti, creati, ore), (True, [], ["SMWO"], [("2026-12-18", 8)]))
        ok, tolti, creati, ore = self.esegui([self.B1], lavorati=["2026-12-21"], prova=True)
        self.assertEqual((ok, tolti, creati, ore), (True, [], [], []))

    def test_blocco_non_elencato_resta(self):
        ok, tolti, creati, _ = self.esegui([self.B1, self.B2], voluti=["2026-12-23", "2026-12-24"])
        self.assertTrue(ok)
        self.assertEqual(tolti, [self.B1])
        self.assertEqual(creati, ["2026-12-23", "2026-12-24"])

    def test_blocco_unico_e_blocchi_di_un_giorno(self):
        ok, tolti, creati, _ = self.esegui([("2026-12-21", "2026-12-31")])
        self.assertTrue(ok)
        self.assertEqual(len(tolti), 1)
        self.assertEqual(creati, self.VOLUTI)
        singoli = [("2026-12-%02d" % d,) * 2 for d in (21, 22, 23, 24, 28, 29, 30, 31)]
        ok, tolti, creati, _ = self.esegui(singoli)
        self.assertTrue(ok)
        self.assertEqual(tolti, [])
        self.assertEqual(creati, [])

    def test_nessuna_modifica(self):
        casi = [
            dict(blocchi=[("2026-12-21", "2027-01-05")]),
            dict(blocchi=[self.B1], revoke=False),
            dict(blocchi=[self.B1], conferma=False),
            dict(blocchi=[self.B1], prova=True),
        ]
        for kw in casi:
            with self.subTest(kw=kw):
                ok, tolti, creati, ore = self.esegui(**kw)
                self.assertEqual(ok, bool(kw.get("prova")))
                self.assertEqual((tolti, creati, ore), ([], [], []))

    def test_revoca_da_approvare(self):
        ok, tolti, creati, _ = self.esegui([self.B1], revoca_in_attesa=True)
        self.assertFalse(ok)
        self.assertEqual((tolti, creati), ([self.B1], []))


if __name__ == "__main__":
    unittest.main()
