# Copyright (c) 2025, Isambane Mining (Pty) Ltd and contributors
# For license information, please see license.txt

import importlib
from collections import Counter

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from is_production.production.doctype.diesel_receipt import receipt_scan

BOWSER_CATEGORY = "Diesel Bowsers"  # same filter as the asset_name query in diesel_receipt.js


class DieselReceipt(Document):
	pass


@frappe.whitelist()
def scan_receipt(file_url: str, docname: str | None = None) -> dict:
	"""Read the attached diesel sheet and suggest values for the form.

	Nothing is saved: the form shows the suggestions for the clerk to review.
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
		sheet = sheet_reader.read_sheet(content, file_doc.file_name or file_url, hints=reading_hints())
	except sheet_reader.SheetError as exc:
		frappe.throw(str(exc), title=_("Could not read the scan"))

	return build_suggestions(sheet, docname)


def reading_hints() -> dict:
	"""How many digits recent receipts' meter readings and operator numbers have.

	Helps the reader split touching digits. If a sheet doesn't fit (a different
	meter, say), the readings won't add up to the total and get flagged anyway.
	"""
	recent = frappe.get_all(
		"Diesel Receipt", filters={"docstatus": 1}, fields=["close_reading_ltrs", "employee_name"], order_by="creation desc", limit=100
	)
	readings = Counter(len(str(int(r.close_reading_ltrs))) for r in recent if r.close_reading_ltrs)
	operators = Counter(len(r.employee_name) for r in recent if (r.employee_name or "").isdigit())
	hints = {}
	if readings:
		hints["reading_digits"] = readings.most_common(1)[0][0]
	if operators:
		hints["employee_digits"] = operators.most_common(1)[0][0]
	return hints


def known_operators(location: str | None = None) -> list[str]:
	"""Employees who have done a diesel receipt before (at this site, if given)."""
	filters = {"docstatus": 1}
	if location:
		filters["location"] = location
	return list(dict.fromkeys(frappe.get_all("Diesel Receipt", filters=filters, pluck="employee_name") or []))


def build_suggestions(sheet: dict, docname: str | None = None) -> dict:
	"""Normalise a sheet read and resolve its link fields. Split out so tests can skip the image."""
	result = receipt_scan.normalise(sheet, today=getdate())
	resolve_links(result, docname)
	warn_if_duplicate(result, docname)
	return result.to_dict()


def resolve_links(result: receipt_scan.ScanResult, docname: str | None = None) -> None:
	fields, lookups = result.fields, result.lookups
	FieldValue = receipt_scan.FieldValue

	# 1. Bowser first: its location tells us the site.
	bowsers = _records(
		result,
		"Asset",
		filters={"asset_category": BOWSER_CATEGORY, "docstatus": ["!=", 2]},
		fields=["name", "asset_name", "location"],
	)
	written_fleet = lookups.get("asset_name")

	fleet_probs = (result.sheet.get("probs") or {}).get("fleet_no")

	def match_bowser(candidates):
		records = [(b.name, b.asset_name) for b in candidates]
		found = receipt_scan.match_record(written_fleet, records, loose=False)
		if not found.name and found.method != "ambiguous":
			by_number = {}
			for b in candidates:
				by_number.setdefault(receipt_scan.fleet_number(b.asset_name or b.name), []).append(b.name)
			found = receipt_scan.fit_record(fleet_probs, by_number)
			if found.method == "none":
				found = receipt_scan.match_fleet_number(written_fleet, records)
		if found.method == "ambiguous":
			found = _by_history(result, found)
		return found

	asset_match = match_bowser(bowsers)
	bowser_location = {b.name: b.location for b in bowsers}

	# 2. Site: the bowser's location (or the location all candidate bowsers share),
	#    else what's written, else this clerk's last receipt.
	candidate_sites = {bowser_location.get(c) for c in ([asset_match.name] if asset_match.name else asset_match.candidates)}
	location = candidate_sites.pop() if len(candidate_sites) == 1 else None
	written_site = lookups.get("location")
	if location:
		fields["location"] = FieldValue(location, written_site, "ok" if asset_match.confident else "check")
	else:
		locations = _records(result, "Location", fields=["name", "location_name"])
		site_match = receipt_scan.match_record(written_site, [(l.name, l.location_name) for l in locations], allow_initials=True)
		location = site_match.name
		if location:
			fields["location"] = _link_field(result, "Site", written_site, site_match)
		else:
			last = frappe.get_all(
				"Diesel Receipt",
				filters={"owner": frappe.session.user, "docstatus": ["!=", 2]},
				fields=["location"],
				order_by="creation desc",
				limit=1,
			)
			location = last[0].location if last else None
			fields["location"] = FieldValue(location, written_site, "check" if location else "missing")
			if location:
				result.notes.append(_("Site set to {0}, the site of your last diesel receipt.").format(location))
			else:
				result.warnings.append(_("Could not work out the site; please choose it."))

	# A fleet number shared across sites can be settled once the site is known.
	if not asset_match.name and location:
		in_site = match_bowser([b for b in bowsers if b.location == location])
		if in_site.name or in_site.method == "ambiguous":
			asset_match = in_site
	fields["asset_name"] = _link_field(result, "Diesel Bowser", written_fleet, asset_match)

	# 3. Tank: only fill it in when the site has exactly one.
	if location:
		tanks = _records(result, "Diesel Site Tank Setup", filters={"location": location, "docstatus": ["!=", 2]}, pluck="name")
		if len(tanks) == 1:
			fields["diesel_receipt_tank"] = FieldValue(tanks[0], None, "ok")
		else:
			fields["diesel_receipt_tank"] = FieldValue(None, None, "missing")
			result.warnings.append(
				_("{0} has {1} diesel tanks set up; choose the Diesel Receipt Tank yourself.").format(location, len(tanks))
			)

	# 4. Operator
	fields["employee_name"] = resolve_operator(result, location)

	# 5. Readings again, now that we know the meter: its last reading fixes
	#    the leading digits that subtraction alone can't.
	reference = last_reading(fields.get("diesel_receipt_tank") and fields["diesel_receipt_tank"].value, fields["asset_name"].value, docname)
	if reference:
		receipt_scan.refine_readings(result, reference)


def last_reading(tank: str | None, bowser: str | None, docname: str | None = None) -> str | None:
	"""The closing reading of the latest receipt from the same tank (else the same bowser)."""
	for field, value in (("diesel_receipt_tank", tank), ("asset_name", bowser)):
		if not value:
			continue
		rows = frappe.get_all(
			"Diesel Receipt",
			filters={"docstatus": 1, field: value, "name": ["!=", docname or ""]},
			fields=["close_reading_ltrs"],
			order_by="date_time_diesel_receipt desc",
			limit=1,
		)
		if rows and rows[0].close_reading_ltrs:
			return str(int(rows[0].close_reading_ltrs))
	return None


def _by_history(result, match: receipt_scan.Match) -> receipt_scan.Match:
	"""Several bowsers fit (e.g. duplicate asset records): take the one past receipts use most."""
	used = Counter(
		frappe.get_all(
			"Diesel Receipt",
			filters={"docstatus": 1, "asset_name": ["in", match.candidates]},
			pluck="asset_name",
			order_by="creation desc",
			limit=500,
		)
	)
	ranked = used.most_common(2)
	if ranked and (len(ranked) == 1 or ranked[0][1] > ranked[1][1]):
		result.notes.append(
			_("Bowser could be {0}; chose {1}, the one used on past receipts.").format(", ".join(match.candidates), ranked[0][0])
		)
		return receipt_scan.Match(ranked[0][0], "history")
	return match


def resolve_operator(result: receipt_scan.ScanResult, location: str | None) -> receipt_scan.FieldValue:
	"""Employee numbers are dense (2741, 2742, 2743 can all be real people), so
	no loose matching: an exact match, preferably on someone who has done diesel
	receipts before, or else the known operator whose number best fits the
	handwriting, flagged."""
	FieldValue = receipt_scan.FieldValue
	lookups = result.lookups
	received, issued = lookups.get("employee_name"), lookups.get("other_operator")

	number_fields = [f for f in ("employee_number", "attendance_device_id") if frappe.get_meta("Employee").has_field(f)]
	employees = _records(result, "Employee", filters={"status": "Active"}, fields=["name", "employee_name", *number_fields])
	records = [(e.name, *(e.get(f) for f in number_fields)) for e in employees]
	active = {e.name for e in employees}
	known = [o for o in known_operators(location) if o in active] or [o for o in known_operators() if o in active]

	for written, primary in ((received, True), (issued, False)):
		if not written:
			continue
		match = receipt_scan.match_record(written, records, loose=False)
		if not match.name:
			continue
		trusted = primary and not lookups.get("operator_unclear") and (match.name in known or not known)
		if not primary:
			result.notes.append(_("Received By read as '{0}' (no match); using Issued By: {1}.").format(received or "", match.name))
		elif known and match.name not in known:
			result.notes.append(_("{0} has not done a diesel receipt before. Check the operator.").format(match.name))
		return FieldValue(match.name, written, "ok" if trusted else "check")

	probs = result.sheet.get("probs") or {}
	for column, written in ((receipt_scan.OPERATOR_COLUMN, received), (receipt_scan.OTHER_OPERATOR_COLUMN, issued)):
		match = receipt_scan.fit_record(probs.get(column), {o: [o] for o in known})
		if match.name:
			result.notes.append(
				_("Operator read as '{0}', which matches no one; the closest fit among people who have done receipts here is {1}.").format(
					written or "", match.name
				)
			)
			return FieldValue(match.name, written, "check")

	if received or issued:
		result.warnings.append(_("Could not match the operator (read as '{0}'); please choose them.").format(received or issued))
	else:
		result.warnings.append(_("Diesel Operator is blank on the sheet."))
	return FieldValue(None, received or issued, "missing")


def _records(result, doctype: str, **kwargs) -> list:
	"""frappe.get_list, but a user without access gets a warning instead of a failed scan."""
	try:
		return frappe.get_list(doctype, **kwargs)
	except frappe.PermissionError:
		frappe.clear_messages()
		result.warnings.append(_("You don't have access to {0} records, so those fields were not matched.").format(_(doctype)))
		return []


def _link_field(result, label: str, written, match: receipt_scan.Match) -> receipt_scan.FieldValue:
	FieldValue = receipt_scan.FieldValue
	if match.name:
		if match.method == "fit" and not match.confident:
			result.notes.append(_("{0}: read as '{1}'; the closest fit is {2}.").format(label, written, match.name))
		elif not match.confident:
			result.notes.append(_("{0}: matched '{1}' to {2} on its last digits only.").format(label, written, match.name))
		return FieldValue(match.name, written, "ok" if match.confident else "check")
	if not written:
		result.warnings.append(_("{0} is blank on the sheet.").format(label))
	elif match.method == "ambiguous":
		result.warnings.append(_("{0} '{1}' could be any of: {2}.").format(label, written, ", ".join(match.candidates)))
	else:
		result.warnings.append(_("{0} '{1}' does not match any record.").format(label, written))
	return FieldValue(None, written, "missing")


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
