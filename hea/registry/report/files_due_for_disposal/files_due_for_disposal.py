"""The disposal review list: files whose retention period has ended by a date (today by default)."""

import frappe
from frappe import _
from frappe.utils import date_diff, getdate, nowdate

from hea.registry.mail_register import col


def execute(filters=None):
	filters = frappe._dict(filters or {})
	as_at = getdate(filters.as_at or nowdate())
	# "is set" first: Frappe compares an empty date as the earliest possible date, which would list every file.
	conditions = [["disposal_due", "is", "set"], ["disposal_due", "<=", as_at], ["disposal_status", "not in", ["Disposed", "Transferred", "Retained Permanently"]],
		["final_action", "!=", "Keep Permanently"]]
	for f in ("retention_category", "final_action", "department"):
		if filters.get(f):
			conditions.append([f, "=", filters.get(f)])
	rows = frappe.get_list("Registry File", filters=conditions, fields=["name", "file_title", "department", "retention_category",
		"final_action", "retention_starts", "disposal_due", "disposal_status", "disposal_record"], order_by="disposal_due asc",
		limit_page_length=0)
	for r in rows:
		r.days_past = date_diff(as_at, r.disposal_due)
		r.disposal_status = r.disposal_status or _("Due for Review")
	columns = [col("name", "File", "Link", 140, "Registry File"), col("file_title", "Title", width=260),
		col("department", "Department", "Link", 160, "Department"), col("retention_category", "Category", "Link", 190, "Retention Schedule"),
		col("final_action", "At the End", width=170), col("retention_starts", "Retention Started", "Date", 120),
		col("disposal_due", "Disposal Due", "Date", 110), col("days_past", "Days Past Due", "Int", 110),
		col("disposal_status", "Status", width=120), col("disposal_record", "Disposal Record", "Link", 140, "Disposal Record")]
	summary = [{"label": _("Files due"), "value": len(rows), "indicator": "orange" if rows else "green"},
		{"label": _("Already proposed"), "value": sum(1 for r in rows if r.disposal_record), "indicator": "blue"}]
	return columns, rows, None, None, summary
