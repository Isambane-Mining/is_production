"""Consolidated Mining Prospect workbook using ERP-calculated values."""

from decimal import Decimal
from io import BytesIO
from math import isfinite

import frappe
import xlsxwriter

from frappe import _
from frappe.desk.utils import provide_binary_file

from .prospect_excel import require_export_access

from .mining_prospect_decision_matrix import (
    get_scoring_matrix,
    get_prospect_evaluation,
    get_prospect_checklist,
    get_prospect_report,
)

from is_production.production.doctype.mining_prospect_checklist.checklist_scoring import (
    REQUIREMENTS,
)


def percentage(value):

    if value is None:
        return None

    return float(Decimal(str(value)) / Decimal("100"))


def write_row(sheet, row, values, formats):

    if len(values) != len(formats):
        raise ValueError("Excel row width does not match formats")

    for column, value in enumerate(values):

        fmt = formats[column]

        if value is None:

            sheet.write_blank(row, column, None, fmt)

        elif isinstance(value, bool):

            sheet.write_boolean(row, column, value, fmt)

        elif isinstance(value, (int, float, Decimal)):

            number = float(value)

            if not isfinite(number):
                raise ValueError("Invalid numeric Excel value")

            sheet.write_number(
                row, column, number, fmt
            )

        else:

            text = str(value)

            if len(text) > 32767:
                raise ValueError("Excel text exceeds cell limit")

            sheet.write_string(
                row, column, text, fmt
            )


def build_workbook(scoring, evaluation, checklist, report):

    output = BytesIO()

    with xlsxwriter.Workbook(
        output,
        {
            "in_memory": True,
            "strings_to_formulas": False,
            "strings_to_urls": False,
            "strings_to_numbers": False,
        },
    ) as book:

        title = book.add_format({
            "font_name": "Aptos Display",
            "font_size": 16,
            "bold": True,
            "font_color": "#FFFFFF",
            "bg_color": "#17365D",
            "valign": "vcenter",
        })

        note = book.add_format({
            "font_name": "Aptos",
            "font_size": 10,
            "font_color": "#7F7F7F",
            "text_wrap": True,
            "valign": "vcenter",
        })

        header = book.add_format({
            "font_name": "Calibri",
            "font_size": 9,
            "bold": True,
            "font_color": "#FFFFFF",
            "bg_color": "#1F4E78",
            "text_wrap": True,
            "align": "center",
            "valign": "vcenter",
            "border": 1,
            "border_color": "#000000",
        })

        def cell_format(
            background="#EAF2F8",
            colour="#0000FF",
            number_format="General",
            border_colour="#000000",
            **options,
        ):

            return book.add_format({
                "font_name": "Aptos",
                "font_size": 9,
                "font_color": colour,
                "bg_color": background,
                "num_format": number_format,
                "border": 1,
                "border_color": border_colour,
                "valign": "vcenter",
                "text_wrap": True,
                **options,
            })

        normal = cell_format()

        derived = cell_format(
            "#F8F8F8", "#000000"
        )

        decimal = cell_format(
            "#EAF2F8", "#0000FF", "0.00"
        )

        derived_decimal = cell_format(
            "#F8F8F8", "#000000", "0.00"
        )

        percent = cell_format(
            "#F8F8F8", "#000000", "0.0%"
        )

        weight_format = cell_format(
            "#EAF2F8", "#0000FF", "0.0%"
        )

        one_decimal = cell_format(
            "#EAF2F8", "#0000FF", "0.0"
        )

        integer = cell_format(
            "#EAF2F8", "#0000FF", "#,##0"
        )

        plain = cell_format(
            "#FFFFFF", "#000000"
        )

        group_formats = {}

        for colour in (
            "#1F4E78",
            "#17365D",
            "#5B9BD5",
            "#70AD47",
            "#C65911",
            "#8064A2",
        ):

            group_formats[colour] = book.add_format({
                "bold": True,
                "font_color": "#FFFFFF",
                "bg_color": colour,
                "align": "center",
                "valign": "vcenter",
                "text_wrap": True,
                "border": 1,
                "border_color": "#000000",
            })

        # =================================================
        # 1. SCORING MATRIX
        # =================================================

        sheet = book.add_worksheet("Scoring Matrix")

        sheet.hide_gridlines(2)

        sheet.merge_range(
            "A1:H1",
            "Mining Prospect Project Decision Matrix - Scoring Guide",
            title,
        )

        sheet.merge_range(
            "A2:H2",
            "ERP scoring configuration. Scores range from 1 to 5. "
            "Weights total 100%.",
            note,
        )

        sheet.set_row(0, 28)
        sheet.set_row(1, 30)
        sheet.set_row(3, 38)

        headings = [
            "Criterion",
            "Weight",
            "5 - Very Favourable",
            "4 - Favourable",
            "3 - Moderate",
            "2 - Poor",
            "1 - Very Poor",
            "Evaluation Method",
        ]

        sheet.write_row(3, 0, headings, header)

        criterion_codes = (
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

        criteria = {
            row["criterion_code"]: row
            for row in scoring["criteria"]
        }

        if set(criteria) != set(criterion_codes):
            raise ValueError("Unexpected scoring criteria")

        for index, code in enumerate(
            criterion_codes, start=4
        ):

            row = criteria[code]

            values = [
                row["criterion"],
                percentage(row["weight"]),
                row["score_5"],
                row["score_4"],
                row["score_3"],
                row["score_2"],
                row["score_1"],
                row["evaluation_method"],
            ]

            sheet.set_row(index, 48)

            write_row(
                sheet,
                index,
                values,
                [plain, weight_format] + [plain] * 6,
            )

        total_row = 4 + len(criterion_codes)

        write_row(
            sheet,
            total_row,
            [
                "TOTAL WEIGHT",
                percentage(scoring["total_weight"]),
            ],
            [header, percent],
        )

        for column in range(2, 8):

            sheet.write_blank(
                total_row, column, None, plain
            )

        sheet.autofilter(
            3, 0, total_row - 1, 7
        )

        fatal_title = total_row + 3

        sheet.merge_range(
            fatal_title, 0, fatal_title, 7,
            "Fatal-Flaw Screening",
            group_formats["#C65911"],
        )

        fatal_header = fatal_title + 1

        sheet.write(
            fatal_header, 0, "Fatal-Flaw Test", header
        )

        sheet.write(
            fatal_header, 1, "Typical Trigger", header
        )

        sheet.merge_range(
            fatal_header, 2, fatal_header, 7,
            "Action", header,
        )

        for index, row in enumerate(
            scoring["fatal_flaws"],
            start=fatal_header + 1,
        ):

            sheet.set_row(index, 48)

            write_row(
                sheet, index,
                [
                    row["fatal_flaw_test"],
                    row["typical_trigger"],
                ],
                [plain, plain],
            )

            sheet.merge_range(
                index, 2, index, 7,
                row["action"], plain,
            )

        config_row = (
            fatal_header + len(scoring["fatal_flaws"]) + 3
        )

        sheet.merge_range(
            config_row, 0, config_row, 7,
            "ERP Scoring Configuration", header,
        )

        for index, values in enumerate(
            [
                ["Coal Density", scoring["coal_density"]],
                [
                    "Geological Weight",
                    percentage(scoring["geological_weight"]),
                ],
                [
                    "Legal Weight",
                    percentage(scoring["legal_weight"]),
                ],
            ],
            start=config_row + 1,
        ):

            write_row(
                sheet, index, values,
                [
                    plain,
                    decimal if index == config_row + 1
                    else percent,
                ],
            )

            for column in range(2, 8):

                sheet.write_blank(
                    index, column, None, plain
                )

        sheet.set_column("A:A", 23)
        sheet.set_column("B:B", 20)
        sheet.set_column("C:F", 28)
        sheet.set_column("G:G", 32)
        sheet.set_column("H:H", 38)

        sheet.freeze_panes(4, 0)

        # =================================================
        # 2. PROSPECT EVALUATION - ORIGINAL 41 COLUMNS
        # =================================================

        sheet = book.add_worksheet("Prospect Evaluation")

        sheet.hide_gridlines(2)

        sheet.merge_range(
            "A1:AO1",
            "Mining Prospect Evaluation",
            title,
        )

        sheet.merge_range(
            "A2:AO2",
            "Current ERP data and calculated results. "
            "Up to six coal seams per prospect.",
            note,
        )

        sheet.set_row(0, 28)
        sheet.set_row(1, 28)
        sheet.set_row(2, 22)
        sheet.set_row(3, 54)

        groups = (
            ("A3:C3", "Project & Risk", "#1F4E78"),
            ("D3:U3", "Coal Seams - up to 6", "#17365D"),
            ("V3:AA3", "Geological Scores", "#5B9BD5"),
            ("AB3:AE3", "Coal Quality", "#1F4E78"),
            ("AF3:AI3", "Economics & Access", "#70AD47"),
            ("AJ3:AK3", "Fatal-Flaw Check", "#C65911"),
            ("AL3:AO3", "Decision Output", "#8064A2"),
        )

        for cells, label, colour in groups:

            sheet.merge_range(
                cells, label, group_formats[colour]
            )

        headings = [
            "Prospect / Area",
            "Community / Infrastructure Risk Score",
            "Environmental Risk Score",
        ]

        for index in range(1, 7):

            headings.extend([
                f"Seam {index} Name",
                f"Seam {index} Present?",
                f"Seam {index} Thickness (m)",
            ])

        headings.extend([
            "Mineable Seam Count",
            "Total Mineable Thickness (m)",
            "Seam Presence Score",
            "Thickness Score",
            "Depth to Coal (m)",
            "Depth Score",
            "Raw CV (kcal/kg)",
            "Ash (%)",
            "Estimated Yield (%)",
            "Coal Quality Score",
            "Strip Ratio (bcm/t)",
            "Strip Ratio Score",
            "Access to Reserve Score",
            "Market Score",
            "Fatal Flaw?",
            "Fatal Flaw Description",
            "Weighted Score (%)",
            "Priority",
            "Rank",
            "Comments",
        ])

        assert len(headings) == 41

        sheet.write_row(3, 0, headings, header)

        formats = [normal] * 41

        for col in (5, 8, 11, 14, 17, 20, 25):
            formats[col] = decimal

        for col in (21, 23, 24, 26, 32, 38, 39):
            formats[col] = derived

        formats[22] = derived_decimal
        formats[27] = integer
        formats[28] = one_decimal
        formats[29] = one_decimal
        formats[31] = derived_decimal
        formats[34] = normal
        formats[35] = normal
        formats[36] = normal
        formats[37] = percent
        formats[38] = derived
        formats[39] = derived
        formats[40] = normal

        for index, row in enumerate(
            evaluation["rows"], start=4
        ):

            scores = row["scores"]

            values = [
                row["prospect_name"],
                scores.get("infrastructure_risk"),
                scores.get("environmental_risk"),
            ]

            seams = {
                int(seam["seam_number"]): seam
                for seam in row["coal_seams"]
            }

            for number in range(1, 7):

                seam = seams.get(number, {})

                values.extend([
                    seam.get("seam_name"),
                    seam.get("present"),
                    seam.get("thickness"),
                ])

            values.extend([
                row["mineable_seam_count"],
                row["total_mineable_thickness"],
                scores.get("coal_seam_present"),
                scores.get("coal_seam_thickness"),
                row["depth_to_coal"],
                scores.get("depth_to_coal"),
                row["raw_cv"],
                row["ash"],
                row["estimated_yield"],
                scores.get("coal_quality"),
                row["strip_ratio"],
                scores.get("strip_ratio"),
                scores.get("access_to_reserve"),
                scores.get("market"),
                row["fatal_flaw"],
                row["fatal_flaw_description"],
                percentage(row["weighted_score"]),
                row["priority"],
                row["rank"],
                row["comments"],
            ])

            assert len(values) == 41

            sheet.set_row(index, 24)

            write_row(
                sheet, index, values, formats
            )

        sheet.set_column("A:A", 20)
        sheet.set_column("B:C", 14)
        sheet.set_column("D:AJ", 12)
        sheet.set_column("AK:AK", 45)
        sheet.set_column("AL:AM", 14)
        sheet.set_column("AN:AN", 8)
        sheet.set_column("AO:AO", 30)

        if evaluation["rows"]:

            sheet.conditional_format(
                4, 37,
                3 + len(evaluation["rows"]), 37,
                {
                    "type": "3_color_scale",
                    "min_color": "#F8696B",
                    "mid_color": "#FFEB84",
                    "max_color": "#63BE7B",
                },
            )

        sheet.freeze_panes(4, 3)

        sheet.autofilter(
            3, 0, 3 + len(evaluation["rows"]), 40
        )

        # =================================================
        # 3. CHECKLIST - ORIGINAL 30 COLUMNS
        # =================================================

        sheet = book.add_worksheet("Checklist")

        sheet.hide_gridlines(2)

        checklist_labels = (
            "WUL",
            "EA",
            "EIA",
            "EMPr",
            "Surface Right",
            "Mining Right",
            "Mine Works Programme",
            "Risk Assessment",
            "Blast Design & Approval",
        )

        assert len(REQUIREMENTS) == len(checklist_labels)

        headings = ["No.", "Project Name"]

        for label in checklist_labels:

            headings.extend([
                label,
                "Comments",
                "Score",
            ])

        headings.append("Legal Confidence")

        assert len(headings) == 30

        sheet.set_row(1, 35)

        checklist_header = cell_format(
            "#D9D9D9",
            "#000000",
            border_colour="#000000",
            bold=True,
            align="center",
        )

        requirement_header = cell_format(
            "#DEDCC8",
            "#000000",
            border_colour="#000000",
            bold=True,
            align="center",
        )

        checklist_cell = cell_format(
            "#FFFFFF",
            "#000000",
            border_colour="#000000",
        )

        checklist_score = cell_format(
            "#FFFFFF",
            "#000000",
            "0",
            border_colour="#000000",
            align="right",
        )

        checklist_percent = cell_format(
            "#FFFFFF",
            "#000000",
            "0.0%",
            border_colour="#000000",
        )

        checkbox_unchecked = cell_format(
            "#DEDCC8",
            "#000000",
            border_colour="#000000",
            align="center",
        )

        checkbox_checked = cell_format(
            "#C6EFCE",
            "#006100",
            border_colour="#000000",
            align="center",
        )

        checkbox_columns = [
            2 + index * 3
            for index in range(len(REQUIREMENTS))
        ]

        for column, heading in enumerate(headings):

            sheet.write_string(
                1,
                column,
                heading,
                requirement_header
                if column in checkbox_columns
                else checklist_header,
            )

        formats = (
            [checklist_cell, checklist_cell]
            + [
                checkbox_unchecked,
                checklist_cell,
                checklist_score,
            ] * 9
            + [checklist_percent]
        )

        for index, row in enumerate(
            checklist["rows"], start=2
        ):

            requirements = {
                item["code"]: item
                for item in row["requirements"]
            }

            values = [
                index - 1,
                row["prospect_name"],
            ]

            for code, label in REQUIREMENTS:

                item = requirements.get(code, {})

                values.extend([
                    item.get("checked"),
                    item.get("comments"),
                    item.get("score"),
                ])

            values.append(
                percentage(row["legal_confidence"])
            )

            assert len(values) == 30

            sheet.set_row(index, 28)

            write_row(
                sheet, index, values, formats
            )

            for column in checkbox_columns:

                value = values[column]

                # Missing assessments must remain blank.
                if value is None or value == "":
                    continue

                if value not in (0, 1, "0", "1"):

                    raise ValueError(
                        "Invalid checklist checkbox value"
                    )

                checked = value in (1, "1")

                result = sheet.insert_checkbox(
                    index,
                    column,
                    checked,
                    checkbox_checked
                    if checked
                    else checkbox_unchecked,
                )

                if result != 0:

                    raise ValueError(
                        "Unable to write Excel checkbox"
                    )

        sheet.set_column("A:A", 5)
        sheet.set_column("B:B", 22)

        for index in range(9):

            col = 2 + index * 3

            sheet.set_column(col, col, 15)
            sheet.set_column(col + 1, col + 1, 30)
            sheet.set_column(col + 2, col + 2, 9)

        sheet.set_column("AD:AD", 16)

        sheet.freeze_panes(2, 2)

        sheet.autofilter(
            1, 0, 1 + len(checklist["rows"]), 29
        )

        # =================================================
        # 4. REPORT - ORIGINAL 9 COLUMNS
        # =================================================

        sheet = book.add_worksheet("Report")

        sheet.hide_gridlines(2)

        headings = [
            "Prospect / Area",
            "Geological Confidence",
            "Legal Requirement",
            "Weighted Score (%)",
            "Priority",
            "Strip Ratio (bcm/t)",
            "Rank",
            "Fatal Flaw?",
            "Fatal Flaw Description / Comments",
        ]

        sheet.set_row(0, 30)

        report_header = cell_format(
            "#1F4E78",
            "#FFFFFF",
            border_colour="#000000",
            bold=True,
            align="center",
            font_name="Calibri",
        )

        sheet.write_row(
            0, 0, headings, report_header
        )

        report_input = cell_format(
            "#E8F1F6",
            "#0000FF",
            border_colour="#000000",
        )

        report_confidence = cell_format(
            "#E8F1F6",
            "#0000FF",
            "0.0%",
            border_colour="#000000",
        )

        report_weighted_score = cell_format(
            "#F8F8F8",
            "#000000",
            "0.0%",
            border_colour="#000000",
        )

        report_normal = cell_format(
            "#F8F8F8",
            "#000000",
            border_colour="#000000",
        )

        report_decimal = cell_format(
            "#F8F8F8",
            "#000000",
            "0.00",
            border_colour="#000000",
        )

        report_rank = cell_format(
            "#FFFFFF",
            "#000000",
            "0",
            border_colour="#000000",
        )

        report_white = cell_format(
            "#FFFFFF",
            "#000000",
            border_colour="#000000",
        )

        formats = [
            report_input,
            report_confidence,
            report_confidence,
            report_weighted_score,
            report_normal,
            report_decimal,
            report_rank,
            report_white,
            report_white,
        ]

        for index, row in enumerate(
            report["rows"], start=1
        ):

            description = row.get("fatal_flaw_description")
            comments = row.get("comments")

            combined = "\n".join(
                str(value)
                for value in (description, comments)
                if value
            )

            values = [
                row["prospect_name"],
                percentage(row["geological_confidence"]),
                percentage(row["legal_confidence"]),
                percentage(row["weighted_score"]),
                row["priority"],
                row["strip_ratio"],
                row["rank"],
                row["fatal_flaw"],
                combined,
            ]

            sheet.set_row(index, 30)

            write_row(
                sheet, index, values, formats
            )

        sheet.set_column("A:A", 23)
        sheet.set_column("B:D", 16)
        sheet.set_column("E:E", 18)
        sheet.set_column("F:F", 15)
        sheet.set_column("G:G", 8)
        sheet.set_column("H:H", 14)
        sheet.set_column("I:I", 74)

        # Conditional formatting follows exported values.
        # Blank scores and ranks retain their base formatting.

        if report["rows"]:

            last_row = len(report["rows"])

            sheet.conditional_format(
                1, 3, last_row, 3,
                {
                    "type": "3_color_scale",
                    "min_color": "#F8696B",
                    "mid_color": "#FFEB84",
                    "max_color": "#63BE7B",
                },
            )

            sheet.conditional_format(
                1, 6, last_row, 6,
                {
                    "type": "3_color_scale",
                    "min_color": "#63BE7B",
                    "mid_color": "#FFEB84",
                    "max_color": "#F8696B",
                },
            )

        sheet.freeze_panes(1, 1)

        sheet.autofilter(
            0, 0, len(report["rows"]), 8
        )

    return output.getvalue()


def export_complete_excel():

    # Report requires access to all three protected DocTypes.
    require_export_access("report")

    scoring = get_scoring_matrix()
    evaluation = get_prospect_evaluation()
    checklist = get_prospect_checklist()
    report = get_prospect_report()

    for data in (scoring, evaluation, report):

        if not data.get("configured"):

            frappe.throw(
                _("Mining Prospect configuration is unavailable.")
            )

    content = build_workbook(
        scoring,
        evaluation,
        checklist,
        report,
    )

    provide_binary_file(
        "Mining_Prospect_Project_Decision_Matrix",
        "xlsx",
        content,
    )
