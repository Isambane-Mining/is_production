"""Regression tests for controlled prospect migration."""

import hashlib
import json
import tempfile
import unittest

from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from is_production.production.controllers import mining_prospect_migration as migration


class TestProspectMigration(unittest.TestCase):

    def setUp(self):

        def raise_validation_error(message, *args, **kwargs):
            raise ValueError(message)

        self.throw = patch.object(
            migration.frappe,
            "throw",
            side_effect=raise_validation_error,
        )

        self.throw.start()
        self.addCleanup(self.throw.stop)

        prospect = {
            field: None
            for field in migration.PROSPECT_FIELDS
        }

        prospect.update({
            "prospect_name": "Synthetic Test Prospect",
            "infrastructure_risk": "3",
            "environmental_risk": "3",
            "depth_to_coal": "25",
            "coal_quality": "3",
            "access_to_reserve": "3",
            "market": "3",
            "strip_ratio_method": "Automatic",
            "fatal_flaw": "No",
            "coal_seams": [{
                "seam_number": "1",
                "seam_name": "Test Seam",
                "present": "Yes",
                "thickness": "3",
            }],
        })

        checklist = {
            field: (
                None if field.endswith("_comments") else 0
            )
            for field in migration.CHECKLIST_FIELDS
        }

        self.record = {
            "source_id": "SYNTHETIC-001",
            "prospect": prospect,
            "checklist": checklist,
        }

        self.payload = {
            "schema_version": 1,
            "source_site": "example.invalid",
            "exported_at": "2026-01-01T00:00:00",
            "counts": {
                "prospects": 1,
                "coal_seams": 1,
                "checklists": 1,
            },
            "scoring_configuration": {
                "coal_density": 1.5,
                "geological_weight": 50,
                "legal_weight": 50,
                "criteria": [],
                "fatal_flaws": [],
            },
            "records": [self.record],
            "expected_report": {
                "configured": True,
                "rows": [{
                    "prospect_id": "SYNTHETIC-001",
                    "prospect_name": "Synthetic Test Prospect",
                }],
            },
        }

    def test_valid_package_structure(self):
        migration.validate_package(self.payload)

    def test_unsupported_schema(self):
        self.payload["schema_version"] = 99

        with self.assertRaises(ValueError):
            migration.validate_package(self.payload)

    def test_duplicate_source_identifier(self):
        self.payload["records"].append(
            deepcopy(self.record)
        )

        with self.assertRaisesRegex(
            ValueError, "Duplicate source identifier"
        ):
            migration.validate_package(self.payload)

    def test_duplicate_prospect_name(self):
        duplicate = deepcopy(self.record)
        duplicate["source_id"] = "SYNTHETIC-002"

        self.payload["records"].append(duplicate)

        with self.assertRaisesRegex(
            ValueError, "Duplicate prospect name"
        ):
            migration.validate_package(self.payload)

    def test_missing_checklist(self):
        del self.record["checklist"]

        with self.assertRaises(ValueError):
            migration.validate_package(self.payload)

    def test_invalid_checkbox(self):
        field = migration.REQUIREMENTS[0][0]
        self.record["checklist"][field] = 2

        with self.assertRaisesRegex(
            ValueError, "Invalid legal checklist"
        ):
            migration.validate_package(self.payload)

    def test_unexpected_document_metadata(self):
        self.record["prospect"]["owner"] = "Administrator"

        with self.assertRaises(ValueError):
            migration.validate_package(self.payload)

    def test_unexpected_seam_metadata(self):
        seam = self.record["prospect"]["coal_seams"][0]
        seam["doctype"] = "Mining Prospect Coal Seam"

        with self.assertRaises(ValueError):
            migration.validate_package(self.payload)

    def test_invalid_record_counts(self):
        self.payload["counts"]["coal_seams"] = 10

        with self.assertRaisesRegex(
            ValueError, "record counts"
        ):
            migration.validate_package(self.payload)

    def test_report_identifier_mismatch(self):
        self.payload["expected_report"]["rows"][0][
            "prospect_id"
        ] = "OTHER-ID"

        with self.assertRaises(ValueError):
            migration.validate_package(self.payload)

    def test_valid_checksum(self):
        content = json.dumps(self.payload).encode()

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.json"
            path.write_bytes(content)

            result = migration.load_package(
                str(path),
                hashlib.sha256(content).hexdigest(),
            )

            self.assertEqual(result, self.payload)

    def test_invalid_checksum(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.json"
            path.write_text(json.dumps(self.payload))

            with self.assertRaisesRegex(
                ValueError, "checksum mismatch"
            ):
                migration.load_package(
                    str(path),
                    "0" * 64,
                )

    def test_duplicate_json_keys(self):
        with self.assertRaisesRegex(
            ValueError, "Duplicate JSON key"
        ):
            migration.reject_duplicate_keys([
                ("name", "first"),
                ("name", "second"),
            ])

    def test_blank_and_null_equivalence(self):
        self.assertTrue(
            migration.equivalent("", None)
        )

    def test_changed_measurement_is_conflict(self):
        changed = deepcopy(self.record["prospect"])
        changed["depth_to_coal"] = "26"

        self.assertFalse(
            migration.equivalent(
                changed,
                self.record["prospect"],
            )
        )

    def test_changed_comment_is_conflict(self):
        self.assertFalse(
            migration.equivalent(
                "Original comment",
                "Different comment",
            )
        )

    def test_report_numeric_precision(self):
        expected = {
            field: None
            for field in migration.REPORT_FIELDS
        }

        expected.update({
            "prospect_name": "Synthetic Test Prospect",
            "weighted_score": "53.3333333333333",
        })

        actual = deepcopy(expected)

        actual["weighted_score"] = Decimal(
            "53.333333333333333333"
        )

        migration.verify_report([actual], [expected])

    def test_report_score_difference_rejected(self):
        expected = {
            field: None
            for field in migration.REPORT_FIELDS
        }

        expected.update({
            "prospect_name": "Synthetic Test Prospect",
            "weighted_score": "50",
        })

        actual = deepcopy(expected)
        actual["weighted_score"] = "51"

        with self.assertRaisesRegex(
            ValueError, "Report reconciliation failed"
        ):
            migration.verify_report([actual], [expected])

    def test_prepare_does_not_mutate_payload(self):
        original = deepcopy(self.payload)

        def get_doc(values):
            # Simulate Frappe modifying nested dictionaries.
            values["coal_seams"][0]["doctype"] = (
                "Mining Prospect Coal Seam"
            )

            doc = Mock()

            for key, value in values.items():
                setattr(doc, key, value)

            return doc

        settings = SimpleNamespace(
            geological_weight=50,
            legal_weight=50,
        )

        with (
            patch.object(
                migration.frappe,
                "get_doc",
                side_effect=get_doc,
            ),
            patch.object(
                migration,
                "calculate_prospect",
                return_value={},
            ),
            patch.object(
                migration,
                "calculate_legal_confidence",
                return_value={},
            ),
            patch.object(
                migration,
                "calculate_report_rows",
                return_value=[],
            ),
            patch.object(migration, "verify_report"),
            patch.object(migration, "verify_report_counts"),
        ):
            migration.prepare_records(
                self.payload,
                settings,
            )

        self.assertEqual(self.payload, original)

    def test_empty_destination_plans_insert(self):
        prospect = SimpleNamespace(
            prospect_name="Synthetic Test Prospect"
        )

        with patch.object(
            migration.frappe,
            "get_all",
            return_value=[],
        ):
            plan = migration.plan_import([
                (self.record, prospect),
            ])

        self.assertEqual(len(plan), 1)
        self.assertEqual(plan[0][0], "insert")

    def test_additional_destination_prospect_rejected(self):
        prospect = SimpleNamespace(
            prospect_name="Synthetic Test Prospect"
        )

        with patch.object(
            migration.frappe,
            "get_all",
            return_value=["Unrelated Prospect"],
        ):
            with self.assertRaisesRegex(
                ValueError, "additional mining prospects"
            ):
                migration.plan_import([
                    (self.record, prospect),
                ])

    def test_existing_prospect_conflict_rejected(self):
        prospect = SimpleNamespace(
            prospect_name="Synthetic Test Prospect"
        )

        existing = Mock()

        changed = deepcopy(self.record["prospect"])
        changed["depth_to_coal"] = "99"

        with (
            patch.object(
                migration.frappe,
                "get_all",
                side_effect=[
                    [prospect.prospect_name],
                    ["DESTINATION-001"],
                ],
            ),
            patch.object(
                migration.frappe,
                "get_doc",
                return_value=existing,
            ),
            patch.object(
                migration,
                "prospect_values",
                return_value=changed,
            ),
        ):
            with self.assertRaisesRegex(
                ValueError, "Existing prospect conflict"
            ):
                migration.plan_import([
                    (self.record, prospect),
                ])


if __name__ == "__main__":
    unittest.main()
