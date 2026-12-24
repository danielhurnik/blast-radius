import unittest

from larkspur import money
from larkspur.errors import Invalid


class FormatAmountTest(unittest.TestCase):
    def test_two_decimals_and_symbol(self):
        self.assertEqual(money.format_amount(123450, "EUR"), "1,234.50 €")
        self.assertEqual(money.format_amount(7, "CZK"), "0.07 Kč")

    def test_yen_has_no_decimals(self):
        self.assertEqual(money.format_amount(1234, "JPY"), "1,234 ¥")

    def test_negative(self):
        self.assertEqual(money.format_amount(-123450, "EUR"), "-1,234.50 €")
        self.assertEqual(money.format_amount(-5, "GBP"), "-0.05 £")

    def test_unknown_currency(self):
        with self.assertRaises(Invalid) as caught:
            money.format_amount(100, "XXX")
        self.assertEqual(caught.exception.field, "currency")


class ParseAmountTest(unittest.TestCase):
    def test_accepted_forms(self):
        cases = {
            "1 234,50": 123450,
            "1234.5": 123450,
            "1\u00a0234.50": 123450,
            "+12": 1200,
            "-42,88": -4288,
            "0.07": 7,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(money.parse_amount(text, "EUR"), expected)

    def test_yen(self):
        self.assertEqual(money.parse_amount("16 095", "JPY"), 16095)

    def test_refused_forms(self):
        cases = [("", "EUR"), ("12,", "EUR"), ("1,234.50", "EUR"), ("12.123", "EUR"),
                 ("ten", "EUR"), ("5.0", "JPY")]
        for text, currency in cases:
            with self.subTest(text=text), self.assertRaises(Invalid) as caught:
                money.parse_amount(text, currency)
            self.assertEqual(caught.exception.field, "amount")


class RoundMinorTest(unittest.TestCase):
    def test_nearest_whole_unit(self):
        self.assertEqual(money.round_minor(124.975), 125)
        self.assertEqual(money.round_minor(30.85), 31)
        self.assertEqual(money.round_minor(30.2), 30)

    def test_result_is_an_integer(self):
        self.assertIsInstance(money.round_minor(4309.695), int)

    def test_minor_units(self):
        self.assertEqual(money.minor_units("CZK"), 100)
        self.assertEqual(money.minor_units("JPY"), 1)


if __name__ == "__main__":
    unittest.main()
