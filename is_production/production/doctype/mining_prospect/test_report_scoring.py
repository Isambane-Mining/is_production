import unittest

from decimal import Decimal
from unittest.mock import patch

from is_production.production.controllers.mining_prospect_calculations import calculate_report_rows


def prospect(name="MP-TEST", score=53, fatal="No"):
    return {
        "name": name,
        "prospect_name": name,
        "weighted_score": score,
        "strip_ratio": Decimal("6.338"),
        "fatal_flaw": fatal,
        "fatal_flaw_description": (
            "LAB test" if fatal == "Yes" else None
        ),
        "comments": "Test record",
    }


def checklist(name="MP-TEST", confidence=100):
    return {
        "prospect_id": name,
        "legal_confidence": confidence,
    }


class TestReportScoring(unittest.TestCase):

    def test_actual_lab_calculation(self):

        legal = Decimal(25) / Decimal(45) * 100

        rows = calculate_report_rows(
            [prospect(fatal="Yes")],
            [checklist(confidence=legal)],
            50,
            50,
        )

        row = rows[0]

        expected = (
            Decimal(53) * 50 + legal * 50
        ) / 100

        self.assertEqual(
            row["weighted_score"],
            expected,
        )

        self.assertEqual(
            row["weighted_score"].quantize(
                Decimal("0.01")
            ),
            Decimal("54.28"),
        )

        self.assertEqual(
            row["priority"],
            "REJECT / HOLD",
        )

        self.assertIsNone(row["rank"])

    def test_configurable_weights(self):

        row = calculate_report_rows(
            [prospect(score=60)],
            [checklist(confidence=80)],
            70,
            30,
        )[0]

        self.assertEqual(
            row["weighted_score"],
            Decimal("66"),
        )

        self.assertEqual(
            row["priority"],
            "Priority 2",
        )

    def test_missing_checklist(self):

        row = calculate_report_rows(
            [prospect()],
            [],
            50,
            50,
        )[0]

        self.assertIsNone(row["legal_confidence"])
        self.assertIsNone(row["weighted_score"])
        self.assertEqual(row["priority"], "INCOMPLETE")
        self.assertIsNone(row["rank"])

    def test_missing_geological_score(self):

        row = calculate_report_rows(
            [prospect(score=None)],
            [checklist()],
            50,
            50,
        )[0]

        self.assertIsNone(row["weighted_score"])
        self.assertEqual(row["priority"], "INCOMPLETE")

    def test_fatal_flaw_without_checklist(self):

        row = calculate_report_rows(
            [prospect(fatal="Yes")],
            [],
            50,
            50,
        )[0]

        self.assertEqual(
            row["priority"],
            "REJECT / HOLD",
        )

        self.assertIsNone(row["weighted_score"])
        self.assertIsNone(row["rank"])

    def test_fatal_flaw_not_assessed(self):

        row = calculate_report_rows(
            [prospect(score=100, fatal="Not Assessed")],
            [checklist()],
            50,
            50,
        )[0]

        self.assertEqual(row["priority"], "INCOMPLETE")
        self.assertIsNone(row["rank"])

    def test_priority_boundaries(self):

        cases = [
            ("100", "Priority 1"),
            ("80", "Priority 1"),
            ("79.999", "Priority 2"),
            ("65", "Priority 2"),
            ("64.999", "Priority 3"),
            ("50", "Priority 3"),
            ("49.999", "Low Priority"),
            ("35", "Low Priority"),
            ("34.999", "REJECT / HOLD"),
            ("20", "REJECT / HOLD"),
        ]

        for score, expected in cases:

            with self.subTest(score=score):

                row = calculate_report_rows(
                    [prospect(score=Decimal(score))],
                    [checklist(confidence=Decimal(score))],
                    50,
                    50,
                )[0]

                self.assertEqual(
                    row["priority"],
                    expected,
                )

    def test_competition_ranking(self):

        prospects = [
            prospect("MP-A", 90),
            prospect("MP-B", 90),
            prospect("MP-C", 70),
            prospect("MP-D", 100, "Yes"),
            prospect("MP-E", 20),
            prospect("MP-F", 100, "Not Assessed"),
            prospect("MP-G", 100),
        ]

        checklists = [
            checklist("MP-A", 90),
            checklist("MP-B", 90),
            checklist("MP-C", 70),
            checklist("MP-D", 100),
            checklist("MP-E", 20),
            checklist("MP-F", 100),
        ]

        rows = calculate_report_rows(
            prospects,
            checklists,
            50,
            50,
        )

        ranks = {
            row["prospect_id"]: row["rank"]
            for row in rows
        }

        self.assertEqual(
            ranks,
            {
                "MP-A": 1,
                "MP-B": 1,
                "MP-C": 3,
                "MP-D": None,
                "MP-E": None,
                "MP-F": None,
                "MP-G": None,
            },
        )

    def test_join_uses_permanent_prospect_id(self):

        rows = calculate_report_rows(
            [
                prospect("MP-A", 80),
                prospect("MP-B", 60),
            ],
            [
                checklist("MP-B", 40),
                checklist("MP-A", 100),
                checklist("MP-OTHER", 100),
            ],
            50,
            50,
        )

        values = {
            row["prospect_id"]: row["weighted_score"]
            for row in rows
        }

        self.assertEqual(values["MP-A"], Decimal("90"))
        self.assertEqual(values["MP-B"], Decimal("50"))
        self.assertEqual(len(rows), 2)

    def test_unchecked_checklist_is_not_missing(self):

        row = calculate_report_rows(
            [prospect(score=60)],
            [checklist(confidence=20)],
            50,
            50,
        )[0]

        self.assertEqual(
            row["weighted_score"],
            Decimal("40"),
        )

        self.assertEqual(row["priority"], "Low Priority")

    def test_empty_register(self):

        self.assertEqual(
            calculate_report_rows([], [], 50, 50),
            [],
        )

    def test_invalid_weights(self):

        with patch(
            "frappe.throw",
            side_effect=ValueError("Invalid weights"),
        ):

            for weights in [
                (60, 60),
                (-10, 110),
                (0, 0),
            ]:

                with self.subTest(weights=weights):

                    with self.assertRaises(ValueError):

                        calculate_report_rows(
                            [],
                            [],
                            *weights,
                        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
