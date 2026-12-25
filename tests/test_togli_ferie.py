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


if __name__ == "__main__":
    unittest.main()
