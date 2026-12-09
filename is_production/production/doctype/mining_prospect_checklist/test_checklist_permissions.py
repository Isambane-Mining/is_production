import importlib.util
import sys
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


class TestChecklistPermissions(unittest.TestCase):

    def setUp(self):

        self.frappe = MagicMock()

        self.frappe.session.user = "manager@example.test"

        self.frappe.db.exists.return_value = True

        self.frappe.has_permission.return_value = True

        self.frappe.db.escape.side_effect = (
            lambda value: "'"
            + value.replace("'", "''")
            + "'"
        )

        self.frappe.get_list.return_value = [
            "MP-00001"
        ]

        module_path = (
            Path(__file__).resolve().parents[2]
            / "controllers"
            / "mining_prospect_permissions.py"
        )

        spec = importlib.util.spec_from_file_location(
            "isolated_checklist_permissions",
            module_path,
        )

        self.module = importlib.util.module_from_spec(
            spec
        )

        with patch.dict(
            sys.modules,
            {"frappe": self.frappe}
        ):
            spec.loader.exec_module(self.module)

        self.doc = {
            "mining_prospect": "MP-00001"
        }

    def test_authorised_read(self):

        result = self.module.has_checklist_permission(
            self.doc,
            "read"
        )

        self.assertIs(result, True)

    def test_authorised_write(self):

        result = self.module.has_checklist_permission(
            self.doc,
            "write"
        )

        self.assertIs(result, True)

    def test_denied_prospect_read(self):

        self.frappe.has_permission.return_value = False

        self.assertIs(
            self.module.has_checklist_permission(
                self.doc,
                "read"
            ),
            False
        )

    def test_denied_prospect_write(self):

        self.frappe.has_permission.side_effect = (
            lambda *args, **kwargs:
                kwargs.get("ptype") == "read"
        )

        self.assertIs(
            self.module.has_checklist_permission(
                self.doc,
                "write"
            ),
            False
        )

    def test_missing_prospect(self):

        self.assertIs(
            self.module.has_checklist_permission(
                {},
                "read"
            ),
            False
        )

    def test_nonexistent_prospect(self):

        self.frappe.db.exists.return_value = False

        self.assertIs(
            self.module.has_checklist_permission(
                self.doc,
                "read"
            ),
            False
        )

    def test_authorised_delete(self):

        self.assertIs(
            self.module.has_checklist_permission(
                self.doc,
                "delete"
            ),
            True
        )

    def test_delete_without_prospect_write_denied(self):

        self.frappe.has_permission.side_effect = (
            lambda *args, **kwargs:
            kwargs.get("ptype") == "read"
        )

        self.assertIs(
            self.module.has_checklist_permission(
                self.doc,
                "delete"
            ),
            False
        )

    def test_native_share_denied(self):

        self.assertIs(
            self.module.has_checklist_permission(
                self.doc,
                "share"
            ),
            False
        )

    def test_share_without_prospect_write_denied(self):

        self.frappe.has_permission.side_effect = (
            lambda *args, **kwargs:
            kwargs.get("ptype") == "read"
        )

        self.assertIs(
            self.module.has_checklist_permission(
                self.doc,
                "share"
            ),
            False
        )

    def test_authorised_create(self):

        self.assertIs(
            self.module.has_checklist_permission(
                self.doc,
                "create"
            ),
            True
        )

    def test_list_restricts_prospects(self):

        condition = (
            self.module.checklist_query_condition()
        )

        self.assertEqual(
            condition,
            "`tabMining Prospect Checklist`."
            "`mining_prospect` IN ('MP-00001')"
        )

    def test_list_without_read_permission(self):

        self.frappe.has_permission.return_value = False

        self.assertEqual(
            self.module.checklist_query_condition(),
            "1=0"
        )

    def test_list_without_accessible_prospects(self):

        self.frappe.get_list.return_value = []

        self.assertEqual(
            self.module.checklist_query_condition(),
            "1=0"
        )

    def test_list_checks_individual_permissions(self):

        self.frappe.get_list.return_value = [
            "MP-00001",
            "MP-00002",
        ]

        self.frappe.has_permission.side_effect = (
            lambda *args, **kwargs:
                kwargs.get("doc") != "MP-00002"
        )

        condition = (
            self.module.checklist_query_condition()
        )

        self.assertIn("MP-00001", condition)
        self.assertNotIn("MP-00002", condition)

    def test_administrator_list(self):

        self.assertEqual(
            self.module.checklist_query_condition(
                user="Administrator"
            ),
            ""
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
