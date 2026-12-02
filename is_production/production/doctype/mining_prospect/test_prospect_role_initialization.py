"""Tests for safe Mining Prospect role initialization."""

import unittest

from unittest.mock import MagicMock, patch

from . import prospect_security as security


class TestProspectRoleInitialization(unittest.TestCase):

    def setUp(self):

        self.frappe = MagicMock()
        self.roles = set()

        self.frappe.db.exists.side_effect = (
            lambda doctype, name: name in self.roles
        )

        def get_doc(values):

            document = MagicMock()

            def insert(**kwargs):

                self.roles.add(values["role_name"])

            document.insert.side_effect = insert

            return document

        self.frappe.get_doc.side_effect = get_doc

        patcher = patch.object(
            security, "frappe", self.frappe
        )

        patcher.start()
        self.addCleanup(patcher.stop)

    def test_missing_roles_created(self):

        security.ensure_prospect_roles()

        self.assertEqual(self.roles, {
            "Mining Prospect Manager",
            "Project Manager",
        })

        self.assertEqual(
            self.frappe.get_doc.call_count, 2
        )

        for call in self.frappe.get_doc.call_args_list:

            values = call.args[0]

            self.assertEqual(
                values["doctype"], "Role"
            )

            self.assertEqual(
                values["desk_access"], 1
            )

    def test_existing_roles_preserved(self):

        self.roles.update({
            "Mining Prospect Manager",
            "Project Manager",
        })

        security.ensure_prospect_roles()

        self.frappe.get_doc.assert_not_called()

    def test_only_missing_role_created(self):

        self.roles.add("Project Manager")

        security.ensure_prospect_roles()

        self.frappe.get_doc.assert_called_once_with({
            "doctype": "Role",
            "role_name": "Mining Prospect Manager",
            "desk_access": 1,
        })

    def test_repeated_initialization_is_idempotent(self):

        security.ensure_prospect_roles()
        security.ensure_prospect_roles()

        self.assertEqual(
            self.frappe.get_doc.call_count, 2
        )

        self.frappe.db.commit.assert_not_called()
