import unittest

from larkspur import util


class FoldTest(unittest.TestCase):
    def test_accents_are_dropped(self):
        self.assertEqual(util.fold("Žofie Křemenová"), "Zofie Kremenova")

    def test_letters_without_a_decomposition(self):
        cases = {
            "Łucja Strauß": "Lucja Strauss",
            "ŁÓDŹ, STRAẞE": "LODZ, STRASSE",
            "Sørensen, Ærø": "Sorensen, Aero",
            "Þórður Guðmundsson": "Thordur Gudmundsson",
            "Đorđe, Ħal Għaxaq": "Dorde, Hal Ghaxaq",
            "Œuvre, cœur": "Oeuvre, coeur",
            "Işık": "Isik",
            "Ǿ, ǽ": "O, ae",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(util.fold(text), expected)


if __name__ == "__main__":
    unittest.main()
