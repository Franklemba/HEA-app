"""Retention: how long each file is kept, when it falls due, and the daily review list (Phase 6).

A file's Retention Category (Retention Schedule) says how many years to keep it, what starts the clock (the file's
closure, or for pension records the officer leaving service) and what happens at the end. The disposal date follows
from those. Nothing is destroyed or transferred here: files only appear on the review list, and a Disposal Record,
approved through its workflow, carries out the action.
"""

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.utils import add_years, get_url_to_form, getdate, nowdate

FINAL = ("Disposed", "Transferred")


def schedule(category):
	return frappe.get_cached_doc("Retention Schedule", category) if category else None


def compute(doc):
	"""Work out a Registry File's retention fields from its category. Called from the file's validate."""
	if doc.disposal_status in FINAL:
		return
	cat = schedule(doc.retention_category)
	if not cat:
		doc.final_action = doc.retention_starts = doc.disposal_due = None
		if doc.disposal_status in ("Due for Review", "Retained Permanently"):
			doc.disposal_status = None
		return
	doc.final_action = cat.final_action
	if cat.trigger == "Officer Leaving Service":
		start = frappe.db.get_value("Employee", doc.officer, "relieving_date") if doc.officer else None
	else:
		start = doc.closed_on if doc.status == "Closed" else None
	doc.retention_starts = start
	if cat.final_action == "Keep Permanently":
		doc.disposal_due = None
		if doc.disposal_status != "Proposed":
			doc.disposal_status = "Retained Permanently"
		return
	doc.disposal_due = add_years(getdate(start), int(cat.retention_years or 0)) if start else None
	if doc.disposal_status == "Retained Permanently":
		doc.disposal_status = None
	if doc.disposal_status == "Due for Review" and not is_due(doc.disposal_due):
		doc.disposal_status = None


def is_due(disposal_due, as_at=None):
	return bool(disposal_due) and getdate(disposal_due) <= getdate(as_at or nowdate())


def recompute_category(category):
	"""A category's period or action changed: recalculate every open entry of its files."""
	for name in frappe.get_all("Registry File", {"retention_category": category, "disposal_status": ["not in", FINAL]}, pluck="name"):
		refresh(name)


def refresh(name):
	doc = frappe.get_doc("Registry File", name)
	before = (doc.retention_starts, doc.disposal_due, doc.disposal_status, doc.final_action)
	compute(doc)
	after = (doc.retention_starts, doc.disposal_due, doc.disposal_status, doc.final_action)
	if before != after:
		frappe.db.set_value("Registry File", name, {"retention_starts": doc.retention_starts, "disposal_due": doc.disposal_due,
			"disposal_status": doc.disposal_status, "final_action": doc.final_action}, update_modified=False)


def records_officers():
	users = frappe.get_all("Has Role", {"role": "Documentation and Registry Officer", "parenttype": "User"}, pluck="parent")
	return [u for u in frappe.get_all("User", {"name": ["in", users or [""]], "enabled": 1}, pluck="name")]


def review_due_files():
	"""Daily: refresh dates counted from an officer leaving (HR may have changed), then list newly due files."""
	pension = frappe.get_all("Retention Schedule", {"trigger": "Officer Leaving Service"}, pluck="name")
	for name in frappe.get_all("Registry File", {"retention_category": ["in", pension or [""]],
			"disposal_status": ["not in", FINAL]}, pluck="name"):
		refresh(name)
	newly = frappe.get_all("Registry File", [["disposal_due", "is", "set"], ["disposal_due", "<=", nowdate()],
		["disposal_status", "in", ["", None]]],
		["name", "file_title", "disposal_due", "final_action"])
	newly = [f for f in newly if f.disposal_due]
	for f in newly:
		frappe.db.set_value("Registry File", f.name, "disposal_status", "Due for Review", update_modified=False)
	officers = records_officers()
	if newly and officers:
		make_notification_logs({
			"type": "Alert",
			"document_type": "Registry File",
			"document_name": newly[0].name,
			"subject": _("{0} files are due for disposal review").format(len(newly)) if len(newly) > 1
				else _("File {0} is due for disposal review").format(newly[0].name),
			"email_content": "<p>" + _("These files have reached the end of their retention period:") + "</p><ul>" + "".join(
				f"<li><a href=\"{get_url_to_form('Registry File', f.name)}\">{frappe.utils.escape_html(f.name)}</a> "
				f"{frappe.utils.escape_html(f.file_title or '')}: {frappe.utils.escape_html(f.final_action or '')}</li>" for f in newly[:50])
				+ "</ul>",
		}, officers)
	frappe.db.commit()
	return [f.name for f in newly]


@frappe.whitelist()
def due_files(action=None, as_at=None):
	"""Files due for disposal (not yet in a proposal), for a Disposal Record: optionally only those whose category
	ends in this action."""
	frappe.has_permission("Disposal Record", "create", throw=True)
	filters = [["disposal_due", "is", "set"], ["disposal_due", "<=", getdate(as_at or nowdate())],
		["disposal_status", "in", ["Due for Review", "", None]], ["status", "=", "Closed"]]
	if action:
		filters.append(["final_action", "=", action])
	return frappe.get_all("Registry File", filters, ["name", "file_title", "retention_category", "disposal_due"],
		order_by="disposal_due asc", limit_page_length=500)
