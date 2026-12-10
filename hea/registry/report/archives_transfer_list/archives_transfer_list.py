"""The list that goes with files transferred to the National Archives, from one Disposal Record."""

import frappe
from frappe import _

from hea.registry.mail_register import col


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = [col("idx", "No.", "Int", 60), col("registry_file", "File Number", "Link", 150, "Registry File"),
		col("file_title", "Title", width=320), col("retention_category", "Category", width=190),
		col("opened_on", "Opened", "Date", 110), col("closed_on", "Closed", "Date", 110), col("outcome", "Status", width=130)]
	if not filters.disposal_record:
		return columns, [], _("Choose the Disposal Record.")
	rec = frappe.get_doc("Disposal Record", filters.disposal_record)
	rec.check_permission("read")
	rows = [{"idx": r.idx, "registry_file": r.registry_file, "file_title": r.file_title, "retention_category": r.retention_category,
		"opened_on": r.opened_on, "closed_on": r.closed_on, "outcome": r.outcome or _(rec.workflow_state or "Draft")} for r in rec.files]
	message = _("{0} · {1} · {2} files · approved by {3} on {4} · National Archives reference: {5}").format(
		rec.name, _(rec.action), len(rows), frappe.utils.get_fullname(rec.approved_by) if rec.approved_by else _("not yet approved"),
		frappe.format(rec.approved_on, "Date") if rec.approved_on else "—", rec.archives_reference or "—")
	return columns, rows, message
