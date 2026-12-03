import unittest

from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch, create_autospec

import frappe

from openpyxl import load_workbook

from . import prospect_excel as excel


class TestProspectExcel(unittest.TestCase):

    def setUp(self):

        self.mock = MagicMock()

        self.mock._ = lambda value: value

        self.mock.PermissionError = PermissionError

        self.mock.session = SimpleNamespace(
            user="manager@example.invalid"
        )

        self.mock.get_roles.return_value = [
            "Production Area Manager"
        ]

        self.mock.db.count.return_value = 0

        self.mock.has_permission = create_autospec(
            frappe.has_permission,
            return_value=True,
        )

        self.mock.throw.side_effect = self.raise_error

        patcher = patch.object(
            excel,
            "frappe",
            self.mock,
        )

        patcher.start()
        self.addCleanup(patcher.stop)

        translator = patch.object(
            excel,
            "_",
            lambda value: value,
        )

        translator.start()
        self.addCleanup(translator.stop)

    @staticmethod
    def raise_error(message, error=ValueError):

        raise error(message)

    def test_management_roles_authorized(self):

        for role in excel.MANAGEMENT_ROLES:

            for export_type in excel.EXPORT_TYPES:

                with self.subTest(
                    role=role,
                    export_type=export_type,
                ):

                    self.mock.get_roles.return_value = [role]

                    excel.require_export_access(export_type)

    def test_administrator_authorized(self):

        self.mock.session.user = "Administrator"
        self.mock.get_roles.return_value = []

        excel.require_export_access("report")

    def test_production_manager_denied(self):

        self.mock.get_roles.return_value = [
            "Production Manager"
        ]

        for export_type in excel.EXPORT_TYPES:

            with self.assertRaises(PermissionError):

                excel.require_export_access(export_type)

    def test_employee_denied(self):

        self.mock.get_roles.return_value = [
            "Employee"
        ]

        with self.assertRaises(PermissionError):

            excel.require_export_access("evaluation")

    def test_guest_denied(self):

        self.mock.session.user = "Guest"

        with self.assertRaises(PermissionError):

            excel.require_export_access("evaluation")

    def test_invalid_export_type_denied(self):

        with self.assertRaises(ValueError):

            excel.require_export_access("invalid")

    def test_missing_read_permission_denied(self):

        self.mock.has_permission.return_value = False

        with self.assertRaises(PermissionError):

            excel.require_export_access("report")

    def test_legacy_shares_block_export(self):

        self.mock.db.count.return_value = 1

        with self.assertRaises(PermissionError):

            excel.require_export_access("report")

    def test_native_shares_ignored_during_permission_check(self):

        excel.require_export_access("report")

        for call in self.mock.has_permission.call_args_list:

            self.assertTrue(
                call.kwargs["ignore_share_permissions"]
            )

    def test_unauthorized_export_does_not_load_data(self):

        from . import prospect_matrix_workbook as matrix

        self.mock.get_roles.return_value = [
            "Production Manager"
        ]

        with patch.object(
            matrix, "get_scoring_matrix"
        ) as loader:

            with self.assertRaises(PermissionError):
                excel.export_excel("evaluation")

            loader.assert_not_called()

    def test_unconfigured_export_denied(self):

        from . import prospect_matrix_workbook as matrix

        with patch.object(
            matrix,
            "get_scoring_matrix",
            return_value={"configured": False},
        ), patch.object(
            matrix,
            "get_prospect_evaluation",
            return_value={"configured": True},
        ), patch.object(
            matrix,
            "get_prospect_checklist",
            return_value={"rows": []},
        ), patch.object(
            matrix,
            "get_prospect_report",
            return_value={"configured": True},
        ), patch.object(
            matrix,
            "frappe",
            self.mock,
        ), patch.object(
            matrix,
            "_",
            lambda value: value,
        ), patch.object(
            matrix,
            "provide_binary_file",
        ) as download:

            with self.assertRaises(ValueError):

                excel.export_excel("evaluation")

            download.assert_not_called()

    def test_workbook_cell_types(self):

        from zipfile import ZipFile
        from . import prospect_matrix_workbook as matrix

        codes = (
            "infrastructure_risk",
            "environmental_risk",
            "coal_seam_present",
            "coal_seam_thickness",
            "depth_to_coal",
            "coal_quality",
            "strip_ratio",
            "access_to_reserve",
            "market",
        )

        scoring = {
            "criteria": [
                {
                    "criterion_code": code,
                    "criterion": code,
                    "weight": 100 if index == 0 else 0,
                    "score_5": "Very favourable",
                    "score_4": "Favourable",
                    "score_3": "Moderate",
                    "score_2": "Poor",
                    "score_1": "Very poor",
                    "evaluation_method": "Synthetic",
                }
                for index, code in enumerate(codes)
            ],
            "total_weight": 100,
            "fatal_flaws": [],
            "coal_density": Decimal("1.5"),
            "geological_weight": 70,
            "legal_weight": 30,
        }

        text_values = [
            "=1+1",
            "+1+1",
            "-1+1",
            "@SUM(A1)",
            "https://example.invalid",
        ]

        report = {
            "rows": [
                {
                    "prospect_name": text,
                    "geological_confidence": Decimal("82.456"),
                    "legal_confidence": 50,
                    "weighted_score": 72.5,
                    "priority": "Synthetic",
                    "strip_ratio": 3,
                    "rank": None if index == 4 else index + 1,
                    "fatal_flaw": "No",
                    "fatal_flaw_description": "",
                    "comments": "",
                }
                for index, text in enumerate(text_values)
            ],
        }

        evaluation = {
            "rows": [{
                "prospect_name": "Synthetic",
                "scores": dict.fromkeys(codes, 3),
                "coal_seams": [],
                "mineable_seam_count": 0,
                "total_mineable_thickness": 0,
                "depth_to_coal": None,
                "raw_cv": None,
                "ash": None,
                "estimated_yield": None,
                "strip_ratio": None,
                "fatal_flaw": "No",
                "fatal_flaw_description": "",
                "weighted_score": 72.5,
                "priority": "Synthetic",
                "rank": 1,
                "comments": "",
            }],
        }

        requirements = [
            {
                "code": code,
                "checked": 1 if index == 0 else (
                    0 if index == 1 else None
                ),
                "comments": "",
                "score": 5 if index == 0 else (
                    1 if index == 1 else None
                ),
            }
            for index, (code, label) in enumerate(
                matrix.REQUIREMENTS
            )
        ]

        checklist = {
            "rows": [{
                "prospect_name": "Synthetic",
                "requirements": requirements,
                "legal_confidence": 50,
            }],
        }

        content = matrix.build_workbook(
            scoring, evaluation, checklist, report
        )

        with ZipFile(BytesIO(content)) as archive:

            self.assertTrue(any(
                "featurepropertybag" in name.lower()
                for name in archive.namelist()
            ))

        book = load_workbook(
            BytesIO(content),
            data_only=False,
        )

        try:

            self.assertEqual(book.sheetnames, [
                "Scoring Matrix",
                "Prospect Evaluation",
                "Checklist",
                "Report",
            ])

            sheet = book["Report"]

            for index, text in enumerate(text_values, start=2):

                cell = sheet.cell(index, 1)

                self.assertEqual(cell.value, text)
                self.assertEqual(cell.data_type, "s")
                self.assertIsNone(cell.hyperlink)

            self.assertAlmostEqual(sheet["B2"].value, 0.82456)
            self.assertEqual(sheet["D2"].value, 0.725)
            self.assertEqual(sheet["D2"].number_format, "0.0%")
            self.assertIsNone(sheet["G6"].value)

            self.assertEqual(
                sheet["G6"].fill.fgColor.rgb[-6:],
                "FFFFFF",
            )

            expected = {
                "D2:D6": ["F8696B", "FFEB84", "63BE7B"],
                "G2:G6": ["63BE7B", "FFEB84", "F8696B"],
            }

            colours = {}

            for item in sheet.conditional_formatting:

                rules = sheet.conditional_formatting[item]

                self.assertEqual(len(rules), 1)
                self.assertEqual(rules[0].type, "colorScale")

                colours[str(item.sqref)] = [
                    colour.rgb[-6:]
                    for colour in rules[0].colorScale.color
                ]

            self.assertEqual(colours, expected)

            sheet = book["Checklist"]

            self.assertIs(sheet["C3"].value, True)
            self.assertIs(sheet["F3"].value, False)
            self.assertIsNone(sheet["I3"].value)

            self.assertEqual(sheet["E3"].value, 5)
            self.assertEqual(sheet["H3"].value, 1)

            self.assertEqual(
                sheet["C3"].fill.fgColor.rgb[-6:],
                "C6EFCE",
            )

            self.assertEqual(
                sheet["F3"].fill.fgColor.rgb[-6:],
                "DEDCC8",
            )

            self.assertEqual(sheet["AD3"].value, 0.5)

            for name, first_row in (
                ("Checklist", 2),
                ("Report", 1),
            ):

                for row in book[name].iter_rows(
                    min_row=first_row
                ):

                    for cell in row:

                        for side in (
                            "top", "bottom", "left", "right"
                        ):

                            border = getattr(cell.border, side)

                            self.assertEqual(
                                border.style, "thin"
                            )

                            self.assertEqual(
                                border.color.rgb[-6:],
                                "000000",
                            )

            sheet = book["Prospect Evaluation"]

            self.assertEqual(sheet.max_column, 41)
            self.assertIsNone(sheet["D5"].value)
            self.assertEqual(sheet["AL5"].value, 0.725)


            # Verify every evaluation heading and data cell,
            # including blank cells, has visible black borders.

            sheet = book["Prospect Evaluation"]

            for row in sheet.iter_rows(
                min_row=4,
                max_row=sheet.max_row,
                max_col=41,
            ):

                for cell in row:

                    for side in (
                        "top", "bottom", "left", "right"
                    ):

                        border = getattr(cell.border, side)

                        self.assertEqual(
                            border.style, "thin",
                            cell.coordinate,
                        )

                        self.assertEqual(
                            border.color.rgb[-6:],
                            "000000",
                            cell.coordinate,
                        )

            # Verify grouped headings match the ERP columns.

            expected_groups = {
                "A3:C3": "Project & Risk",
                "D3:U3": "Coal Seams - up to 6",
                "V3:AA3": "Geological Scores",
                "AB3:AE3": "Coal Quality",
                "AF3:AI3": "Economics & Access",
                "AJ3:AK3": "Fatal-Flaw Check",
                "AL3:AO3": "Decision Output",
            }

            merged = {
                str(item)
                for item in sheet.merged_cells.ranges
            }

            for cells, heading in expected_groups.items():

                self.assertIn(cells, merged)

                first_cell = cells.split(":")[0]

                self.assertEqual(
                    sheet[first_cell].value,
                    heading,
                )

            # Verify evaluation weighted-score colour scale.

            rules_by_range = {
                str(item.sqref):
                    sheet.conditional_formatting[item]
                for item in sheet.conditional_formatting
            }

            self.assertEqual(
                set(rules_by_range),
                {"AL5"},
            )

            rule = rules_by_range["AL5"][0]

            self.assertEqual(rule.type, "colorScale")

            self.assertEqual(
                [
                    colour.rgb[-6:]
                    for colour in rule.colorScale.color
                ],
                ["F8696B", "FFEB84", "63BE7B"],
            )

            # Verify scoring guide and Total Weight borders.

            sheet = book["Scoring Matrix"]

            self.assertEqual(
                sheet["A14"].value,
                "TOTAL WEIGHT",
            )

            for row in sheet.iter_rows(
                min_row=4,
                max_row=14,
                max_col=8,
            ):

                for cell in row:

                    for side in (
                        "top", "bottom", "left", "right"
                    ):

                        border = getattr(cell.border, side)

                        self.assertEqual(
                            border.style, "thin",
                            cell.coordinate,
                        )

                        self.assertEqual(
                            border.color.rgb[-6:],
                            "000000",
                            cell.coordinate,
                        )

            # Verify Calculation Settings table lines.

            for row in sheet.iter_rows():

                if row[0].value not in (
                    "Coal Density",
                    "Geological Weight",
                    "Legal Weight",
                ):
                    continue

                for cell in row[:8]:

                    for side in (
                        "top", "bottom", "left", "right"
                    ):

                        border = getattr(cell.border, side)

                        self.assertEqual(
                            border.style, "thin",
                            cell.coordinate,
                        )

                        self.assertEqual(
                            border.color.rgb[-6:],
                            "000000",
                            cell.coordinate,
                        )

            for sheet in book:

                for row in sheet.iter_rows():

                    for cell in row:

                        self.assertNotEqual(cell.data_type, "f")
                        self.assertIsNone(cell.hyperlink)

        finally:

            book.close()

    def test_invalid_numeric_values_rejected(self):

        from . import prospect_matrix_workbook as matrix

        for value in (
            float("nan"),
            float("inf"),
            float("-inf"),
        ):

            sheet = MagicMock()

            with self.assertRaises(ValueError):

                matrix.write_row(
                    sheet, 0, [value], [None]
                )

            sheet.write_number.assert_not_called()

    def test_invalid_row_width_rejected(self):

        from . import prospect_matrix_workbook as matrix

        sheet = MagicMock()

        with self.assertRaises(ValueError):

            matrix.write_row(
                sheet, 0, [1, 2], [None]
            )

        sheet.write_number.assert_not_called()

    def test_report_download_response(self):

        from . import prospect_matrix_workbook as matrix

        for export_type in excel.EXPORT_TYPES:

            with self.subTest(export_type=export_type):

                with patch.object(
                    matrix,
                    "export_complete_excel",
                ) as download:

                    excel.export_excel(export_type)

                    download.assert_called_once_with()

    def test_complete_export_requires_all_document_permissions(self):

        from . import prospect_matrix_workbook as matrix

        with patch.object(
            matrix,
            "require_export_access",
            side_effect=PermissionError,
        ) as authorize, patch.object(
            matrix,
            "get_scoring_matrix",
        ) as loader:

            with self.assertRaises(PermissionError):

                matrix.export_complete_excel()

            authorize.assert_called_once_with("report")
            loader.assert_not_called()

    def test_unauthorized_requests_never_reach_complete_export(self):

        from . import prospect_matrix_workbook as matrix

        self.mock.get_roles.return_value = [
            "Production Manager"
        ]

        with patch.object(
            matrix,
            "export_complete_excel",
        ) as download:

            for export_type in excel.EXPORT_TYPES:

                with self.assertRaises(PermissionError):

                    excel.export_excel(export_type)

            download.assert_not_called()
