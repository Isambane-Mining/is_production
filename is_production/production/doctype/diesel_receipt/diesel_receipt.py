# Copyright (c) 2025, Isambane Mining (Pty) Ltd and contributors
# For license information, please see license.txt

import importlib

import frappe
from frappe import _
from frappe.model.document import Document

from is_production.production.doctype.diesel_receipt import receipt_scan

HISTORY_LIMIT = 20000  # past receipts looked at to learn sites, bowsers, tanks and operators

# Fields the clerk types from the scan (handwriting isn't read).
TYPED_FROM_SCAN = ("bowser_plant_hours_km", "open_reading_ltrs", "close_reading_ltrs")


class DieselReceipt(Document):
	pass


@frappe.whitelist()
def scan_receipt(file_url: str, docname: str | None = None) -> dict:
	"""Read the attached diesel sheet and suggest values for the form.

	Nothing is saved: the form shows the suggestions for the clerk to review,
	with the handwritten parts of the scan beside the fields they belong to.
	"""
	frappe.has_permission("Diesel Receipt", "write", throw=True)

	file_doc = frappe.get_doc("File", {"file_url": file_url})
	file_doc.check_permission("read")
	content = file_doc.get_content()
	if isinstance(content, str):  # Frappe decodes files that happen to be valid UTF-8
		content = content.encode()

	try:
		# Imported here so a missing OpenCV only affects scanning, not the whole form.
		sheet_reader = importlib.import_module("is_production.production.doctype.diesel_receipt.sheet_reader")
	except ImportError as exc:
		frappe.throw(_("Scanning needs extra Python packages on the server: {0}").format(exc))

	try:
		sheet = sheet_reader.read_sheet(content, file_doc.file_name or file_url)
	except sheet_reader.SheetError as exc:
		frappe.throw(str(exc), title=_("Could not read the scan"))

	return build_suggestions(sheet, docname)


def receipt_history(docname: str | None = None) -> list:
	"""Every receipt captured so far (submitted or draft), newest first."""
	return frappe.get_all(
		"Diesel Receipt",
		filters={"docstatus": ["<", 2], "name": ["!=", docname or ""]},
		fields=["diesel_receipt", "location", "asset_name", "diesel_receipt_tank", "employee_name", "date_time_diesel_receipt"],
		order_by="date_time_diesel_receipt desc",
		limit=HISTORY_LIMIT,
	)


def build_suggestions(sheet: dict, docname: str | None = None) -> dict:
	"""Turn what was read off the sheet (receipt number, crops) into suggested values."""
	FieldValue = receipt_scan.FieldValue
	result = receipt_scan.ScanResult(crops=sheet.get("crops") or {})
	fields = result.fields
	history = receipt_history(docname)

	# 1. Receipt number: printed, so read reliably.
	raw = sheet.get("receipt_number")
	number, warning = receipt_scan.parse_receipt_number(raw)
	fields["diesel_receipt"] = FieldValue(number, raw, "missing" if not number else ("check" if warning else "ok"))
	if warning:
		result.warnings.append(warning)
	elif not number:
		result.warnings.append(_("Could not read the receipt number; please type it from the scan."))
	if sheet.get("more_rows"):
		result.warnings.append(_("The sheet has more than one filled-in row; this receipt is for the first."))

	# 2. Site: the site of the receipts numbered around this one.
	site, sure = receipt_scan.site_by_receipt_number(number, history)
	if site:
		fields["location"] = FieldValue(site, None, "ok" if sure else "check")
		if not sure:
			result.notes.append(_("Site {0}: from receipts numbered near this one, but those come from more than one site.").format(site))
	else:
		last = [r for r in history if r.get("location")]
		mine = frappe.get_all(
			"Diesel Receipt", filters={"owner": frappe.session.user, "docstatus": ["<", 2]}, pluck="location", order_by="creation desc", limit=1
		)
		site = (mine or [None])[0] or (last[0]["location"] if last else None)
		fields["location"] = FieldValue(site, None, "check" if site else "missing")
		if site:
			result.notes.append(_("No receipts numbered near this one yet; site set to {0}, the site of your last receipt.").format(site))
		else:
			result.warnings.append(_("Could not work out the site; please choose it."))

	if site:
		# 3. Bowser, tank and operator: what's usual at that site.
		bowser, only = receipt_scan.usual(history, site, "asset_name")
		fields["asset_name"] = FieldValue(bowser, None, "ok" if only else "check")
		if bowser and not only:
			result.notes.append(_("Bowser {0} is the one used most at {1} lately; check it against the scan.").format(bowser, site))

		tanks = _records(result, "Diesel Site Tank Setup", filters={"location": site, "docstatus": ["!=", 2]}, pluck="name")
		if len(tanks) == 1:
			fields["diesel_receipt_tank"] = FieldValue(tanks[0], None, "ok")
		else:
			tank, _only = receipt_scan.usual(history, site, "diesel_receipt_tank", allowed=set(tanks), asset_name=bowser)
			if not tank:
				tank, _only = receipt_scan.usual(history, site, "diesel_receipt_tank", allowed=set(tanks))
			fields["diesel_receipt_tank"] = FieldValue(tank, None, "check" if tank else "missing")
			if tank:
				result.notes.append(_("{0} has {1} tanks; {2} is the one usually used with this bowser.").format(site, len(tanks), tank))

		active = set(_records(result, "Employee", filters={"status": "Active"}, pluck="name")) or None
		operator, only = receipt_scan.usual(history, site, "employee_name", allowed=active)
		fields["employee_name"] = FieldValue(operator, None, "ok" if only else "check")
		if operator and not only:
			result.notes.append(_("Operator {0} does most receipts at {1}; check it against the scan.").format(operator, site))

	# 4. Date: from the receipts either side of this one in its book. The time is typed.
	day, how = receipt_scan.estimate_date(number, history, site)
	if day:
		fields["date_time_diesel_receipt"] = FieldValue(f"{day:%Y-%m-%d} 00:00:00", None, "check")
		result.notes.append(how + " " + _("Correct the date if needed and type the time from the scan."))
	else:
		fields["date_time_diesel_receipt"] = FieldValue(None, None, "type")

	# 5. The handwritten numbers: typed from the crops shown beside them.
	for fieldname in TYPED_FROM_SCAN:
		fields[fieldname] = FieldValue(None, None, "type")

	warn_if_duplicate(result, docname)
	return result.to_dict()


def _records(result, doctype: str, **kwargs) -> list:
	"""frappe.get_list, but a user without access gets a warning instead of a failed scan."""
	try:
		return frappe.get_list(doctype, **kwargs)
	except frappe.PermissionError:
		frappe.clear_messages()
		result.warnings.append(_("You don't have access to {0} records, so that field was not suggested.").format(_(doctype)))
		return []


def warn_if_duplicate(result: receipt_scan.ScanResult, docname: str | None = None) -> None:
	number = result.fields["diesel_receipt"].value
	if not number:
		return
	existing = frappe.get_all(
		"Diesel Receipt", filters={"diesel_receipt": number, "docstatus": ["!=", 2], "name": ["!=", docname or ""]}, pluck="name"
	)
	if existing:
		result.fields["diesel_receipt"].status = "check"
		result.warnings.append(_("Receipt number {0} has already been captured: {1}.").format(number, ", ".join(existing)))
