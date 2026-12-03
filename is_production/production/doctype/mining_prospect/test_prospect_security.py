import unittest

from types import SimpleNamespace
from unittest.mock import patch

import frappe

from is_production.production.controllers import mining_prospect_permissions as security


class TestProspectSecurity(unittest.TestCase):

    def setUp(self):

        translator = patch.object(
            security,
            "_",
            lambda message: message,
        )

        translator.start()
        self.addCleanup(translator.stop)


    def test_native_sharing_denied_for_protected_doctypes(self):

        for doctype in security.PROTECTED_DOCTYPES:

            with self.subTest(doctype=doctype):

                with patch.object(
                    frappe,
                    "throw",
                    side_effect=frappe.PermissionError,
                ):

                    with self.assertRaises(frappe.PermissionError):

                        security.validate_prospect_share(
                            SimpleNamespace(doctype=doctype),
                            "validate_share",
                            None,
                        )

    def test_unrelated_doctype_sharing_unchanged(self):

        with patch.object(frappe, "throw") as throw:

            security.validate_prospect_share(
                SimpleNamespace(doctype="Asset"),
                "validate_share",
                None,
            )

            throw.assert_not_called()

    def test_management_roles(self):

        self.assertEqual(
            security.MANAGEMENT_ROLES,
            {
                "System Manager",
                "Production Area Manager",
            },
        )

    def test_obsolete_share_link_endpoint_removed(self):

        self.assertFalse(
            hasattr(security, "get_secure_share_link")
        )
