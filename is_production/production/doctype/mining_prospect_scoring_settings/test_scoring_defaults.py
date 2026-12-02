import importlib.util
import sys
import unittest

from pathlib import Path
from unittest.mock import MagicMock, patch


class TestScoringDefaults(unittest.TestCase):

    def setUp(self):

        self.frappe = MagicMock()
        self.settings = MagicMock()

        self.frappe.db.exists.return_value = True
        self.frappe.db.sql_list.return_value = []
        self.frappe.get_single.return_value = self.settings

        self.values = {
            "criteria": [],
            "fatal_flaws": [],
        }

        self.settings.get.side_effect = self.values.get

        spec = importlib.util.spec_from_file_location(
            "isolated_scoring_defaults",
            Path(__file__).with_name("scoring_defaults.py"),
        )

        self.module = importlib.util.module_from_spec(spec)

        with patch.dict(
            sys.modules,
            {"frappe": self.frappe},
        ):
            spec.loader.exec_module(self.module)

    def test_missing_doctype(self):

        self.frappe.db.exists.return_value = False

        self.assertEqual(
            self.module.ensure_scoring_defaults(),
            "missing_doctype",
        )

        self.frappe.get_single.assert_not_called()

    def test_initialize_empty_configuration(self):

        self.assertEqual(
            self.module.ensure_scoring_defaults(),
            "initialized",
        )

        config = self.settings.update.call_args.args[0]

        self.assertEqual(len(config["criteria"]), 9)
        self.assertEqual(len(config["fatal_flaws"]), 5)

        self.assertEqual(
            sum(row["weight"] for row in config["criteria"]),
            100,
        )

        self.assertEqual(config["coal_density"], 1.5)
        self.assertEqual(config["geological_weight"], 50)
        self.assertEqual(config["legal_weight"], 50)

        self.settings.save.assert_called_once_with(
            ignore_permissions=True,
        )

    def test_preserve_existing_configuration(self):

        self.values["criteria"] = [{"weight": 100}]
        self.values["fatal_flaws"] = [{"action": "Reject / Hold"}]

        self.assertEqual(
            self.module.ensure_scoring_defaults(),
            "preserved",
        )

        self.settings.validate.assert_called_once()
        self.settings.update.assert_not_called()
        self.settings.save.assert_not_called()

    def test_preserve_stored_scalar_configuration(self):

        self.frappe.db.sql_list.return_value = [
            "coal_density",
        ]

        self.assertEqual(
            self.module.ensure_scoring_defaults(),
            "preserved",
        )

        self.settings.validate.assert_called_once()
        self.settings.save.assert_not_called()

    def test_partial_configuration_not_overwritten(self):

        self.values["criteria"] = [{"weight": 10}]

        self.settings.validate.side_effect = ValueError(
            "Incomplete configuration"
        )

        with self.assertRaisesRegex(
            ValueError,
            "Incomplete configuration",
        ):
            self.module.ensure_scoring_defaults()

        self.settings.update.assert_not_called()
        self.settings.save.assert_not_called()

    def test_invalid_configuration_not_overwritten(self):

        self.values["criteria"] = [{"weight": 110}]

        self.settings.validate.side_effect = ValueError(
            "Invalid weights"
        )

        with self.assertRaisesRegex(
            ValueError,
            "Invalid weights",
        ):
            self.module.ensure_scoring_defaults()

        self.settings.update.assert_not_called()
        self.settings.save.assert_not_called()

    def test_repeated_initialization_does_not_save_again(self):

        self.module.ensure_scoring_defaults()

        self.values["criteria"] = [{"weight": 100}]
        self.values["fatal_flaws"] = [{"action": "Reject / Hold"}]

        self.assertEqual(
            self.module.ensure_scoring_defaults(),
            "preserved",
        )

        self.assertEqual(self.settings.save.call_count, 1)

    def test_transaction_not_committed_by_initializer(self):

        self.module.ensure_scoring_defaults()

        self.frappe.db.commit.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
