import unittest

from decimal import Decimal
from itertools import product

try:
    from is_production.production.controllers.mining_prospect_calculations import (
        REQUIREMENTS,
        requirement_score,
        calculate_legal_confidence,
    )
except ImportError:
    from is_production.production.controllers.mining_prospect_calculations import (
        REQUIREMENTS,
        requirement_score,
        calculate_legal_confidence,
    )


class TestChecklistScoring(unittest.TestCase):

    def test_all_checkbox_combinations(self):

        tested = 0

        for values in product((0, 1), repeat=9):

            checklist = {
                code: value
                for (code, label), value
                in zip(REQUIREMENTS, values)
            }

            result = calculate_legal_confidence(
                checklist
            )

            checked = sum(values)

            expected_total = 9 + checked * 4

            expected_confidence = (
                Decimal(expected_total)
                / Decimal(45)
                * Decimal(100)
            )

            with self.subTest(values=values):

                self.assertEqual(
                    result["confirmed_count"],
                    checked
                )

                self.assertEqual(
                    result["outstanding_count"],
                    9 - checked
                )

                self.assertEqual(
                    result["total_score"],
                    expected_total
                )

                self.assertEqual(
                    result["maximum_score"],
                    45
                )

                self.assertEqual(
                    result["legal_confidence"],
                    expected_confidence
                )

            tested += 1

        print(
            "Checkbox combinations tested:",
            tested
        )

        self.assertEqual(tested, 512)

    def test_checked_score(self):
        self.assertEqual(requirement_score(1), 5)
        self.assertEqual(requirement_score(True), 5)
        self.assertEqual(requirement_score("1"), 5)

    def test_unchecked_score(self):
        self.assertEqual(requirement_score(0), 1)
        self.assertEqual(requirement_score(False), 1)
        self.assertEqual(requirement_score("0"), 1)

    def test_invalid_values(self):

        for value in (
            None, "", "Yes", "No", 2, -1, "invalid"
        ):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    requirement_score(value)

    def test_missing_requirement(self):

        checklist = {
            code: 0
            for code, label in REQUIREMENTS
        }

        del checklist["wul"]

        with self.assertRaises(ValueError):
            calculate_legal_confidence(checklist)


if __name__ == "__main__":
    unittest.main(verbosity=2)
