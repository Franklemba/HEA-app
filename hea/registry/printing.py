"""What the printed correspondence record needs: who acted on a letter, when, and what they said.

Nothing extra is stored for this. Frappe keeps a Version for every save of a letter, with the values before and after,
so each stage change, action response and send-back reason is there even after a later one replaced it.
"""

import base64
import json
from pathlib import Path

import frappe
from frappe import _
from frappe.utils import formatdate, get_datetime, getdate

PRINT_FORMAT = "HEA Correspondence Record"
TEMPLATES = Path(__file__).parent.parent / "templates" / "print_formats"
FULL_ROUTE = ["Registered", "Assigned to Department", "Assigned to Officer", "Action Taken", "Under Review", "Approved", "Filed", "Closed"]
SHORT_ROUTE = ["Registered", "Filed", "Closed"]  # outgoing letters are not routed
LAYOUT_FIELDS = ("Section Break", "Column Break", "Tab Break", "HTML", "Button", "Heading", "Fold", "Image", "Table", "Table MultiSelect")


def hea_logo():
	"""The logo inside the page itself, so the PDF never depends on fetching it."""
	image = Path(__file__).parent.parent / "public" / "images" / "hea_logo.png"
	return "data:image/png;base64," + base64.b64encode(image.read_bytes()).decode()


def person(user):
	if not user:
		return frappe._dict(name="", designation="")
	employee = frappe.db.get_value("Employee", {"user_id": user}, ["employee_name", "designation"], as_dict=True) or frappe._dict()
	return frappe._dict(name=employee.employee_name or frappe.db.get_value("User", user, "full_name") or user,
		designation=employee.designation or "")


def correspondence_trail(doc):
	"""The letter's journey to its current stage: `steps` in order, `route` for the stage strip, `holder` it is with now,
	and `complete` = False when the history doesn't reach the current stage (so the print says so, not guesses)."""
	kinds = {f.fieldname: f.fieldtype for f in doc.meta.fields}
	stored = lambda data: [(f, as_typed(old, kinds.get(f)), as_typed(new, kinds.get(f)))
		for f, old, new in json.loads(data or "{}").get("changed") or []]
	versions = [(v.owner, v.creation, stored(v.data)) for v in frappe.get_all(
		"Version", {"ref_doctype": doc.doctype, "docname": doc.name}, ["owner", "creation", "data"], order_by="creation asc, name asc")]

	# Replay the changes: each field starts at the value its first change replaced, or never changed.
	first = {}
	for _owner, _on, changed in versions:
		for field, old, _new in changed:
			first.setdefault(field, old)
	now = frappe._dict({f.fieldname: first.get(f.fieldname, doc.get(f.fieldname)) for f in doc.meta.fields})

	steps = [step(_("Registered"), doc.owner, doc.creation, registered_detail(doc, now))]
	stage = "Registered"
	for owner, on, changed in versions:
		now.update({field: new for field, _old, new in changed})
		moved = next((c for c in changed if c[0] == "workflow_state"), None)
		if moved and moved[2] != moved[1]:
			steps.append(stage_step(moved[1], moved[2], owner, on, now))
			stage = moved[2]

	for c in frappe.get_all("Comment", {"reference_doctype": doc.doctype, "reference_name": doc.name, "comment_type": "Info"},
			["owner", "creation", "content"]):
		text = frappe.utils.strip_html(c.content or "")
		if text.startswith("Overdue: escalated to"):
			steps.append(step(_("Escalated"), None, c.creation, [(None, with_names(text))], "alert"))
		elif text.startswith("Due date changed"):
			steps.append(step(_("Due Date Changed"), c.owner, c.creation, [(None, text)]))
	steps[1:] = sorted(steps[1:], key=lambda s: get_datetime(s.on))

	route = FULL_ROUTE if doc.direction != "Outgoing" or doc.workflow_state not in SHORT_ROUTE else SHORT_ROUTE
	if doc.workflow_state in ("Filed", "Closed") and stage == doc.workflow_state and "Assigned to Department" not in stages_seen(versions):
		route = SHORT_ROUTE  # filed directly, without routing
	at = route.index(doc.workflow_state) if doc.workflow_state in route else 0
	return frappe._dict(
		steps=steps,
		complete=stage == (doc.workflow_state or "Registered"),
		route=[frappe._dict(stage=s, state="done" if i < at or doc.workflow_state == "Closed" else "now" if i == at else "next")
			for i, s in enumerate(route)],
		holder=person(doc.current_holder) if doc.current_holder else None,
	)


def as_typed(value, fieldtype):
	"""History keeps values as they were shown: line breaks as <br>, dates day first (05-01-2027 is 5 January)."""
	if not isinstance(value, str):
		return value
	if fieldtype == "Date":
		return getdate(value) if value[:4].isdigit() else getdate(value, parse_day_first=True)
	return value.replace("<br>", "\n")


def stages_seen(versions):
	return {c[2] for _owner, _on, changed in versions for c in changed if c[0] == "workflow_state"}


def step(title, user, on, detail=None, tone=""):
	return frappe._dict(title=title, by=person(user), on=on, detail=[d for d in detail or [] if d[1]], tone=tone)


def registered_detail(doc, now):
	placed = _("{0}, folio {1}").format(now.registry_file, now.folio_number) if now.registry_file and now.folio_number else now.registry_file
	return [(_("Placed on"), placed)]


def stage_step(before, stage, owner, on, now):
	if stage == "Assigned to Department":
		return step(_("Assigned to Department"), owner, on, [
			(_("Department"), short_department(now.department)), (_("Head"), person(now.department_head).name)])
	if stage == "Assigned to Officer" and before == "Under Review":
		return step(_("Sent Back"), owner, on, [
			(_("Reason"), now.send_back_reason), (_("Returned to"), person(now.assigned_officer).name)], "alert")
	if stage == "Assigned to Officer":
		return step(_("Assigned to Officer"), owner, on, [
			(_("Officer"), person(now.assigned_officer).name), (_("Due"), formatdate(now.due_date, "dd MMM yyyy") if now.due_date else None)])
	if stage == "Action Taken":
		return step(_("Action Taken"), owner, on, [(_("Response"), now.action_taken)], "response")
	if stage == "Under Review":
		return step(_("Review Started"), owner, on)
	if stage == "Filed":
		return step(_("Filed"), owner, on, registered_detail(None, now))
	if stage == "Closed":
		return step(_("Closed"), owner, on, [(None, _("Declared as a record"))])
	return step(_(stage), owner, on)


def with_names(text):
	"""Escalation notes name people by their login: print their names."""
	import re
	return re.sub(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", lambda m: person(m.group(0)).name, text)


def short_department(department):
	return frappe.db.get_value("Department", department, "department_name") or department if department else ""


def added_fields(doc):
	"""Fields HEA added to the form in Customize Form that are filled in, so they print without changing the format."""
	return [(_(f.label or f.fieldname), doc.get_formatted(f.fieldname)) for f in doc.meta.fields
		if f.get("is_custom_field") and f.fieldtype not in LAYOUT_FIELDS and not f.print_hide and doc.get(f.fieldname)]


def ensure_correspondence_print():
	"""Create the print format once. After that it is HEA's to change in the Print Format screen."""
	if frappe.db.exists("Print Format", PRINT_FORMAT) or not frappe.db.exists("DocType", "Correspondence"):
		return
	payslip = frappe.db.get_value("Print Format", "HEA Payslip", "css") or ""
	# The payslip's typeface. Frappe adds "!important" to a url() that comes first in a rule, and the PDF then drops the
	# font: with a local() before it, it is left alone.
	fonts = "\n".join(line.replace("src: url(", "src: local('HEA Inter'), url(") for line in payslip.splitlines()
		if line.startswith("@font-face"))
	frappe.get_doc({
		"doctype": "Print Format",
		"name": PRINT_FORMAT,
		"doc_type": "Correspondence",
		"module": "Registry",
		"standard": "No",
		"custom_format": 1,
		"print_format_type": "Jinja",
		"html": (TEMPLATES / "correspondence_record.html").read_text(),
		"css": fonts + "\n" + (TEMPLATES / "correspondence_record.css").read_text(),
	}).insert(ignore_permissions=True)
	if not frappe.get_meta("Correspondence").default_print_format:
		frappe.make_property_setter({"doctype": "Correspondence", "doctype_or_field": "DocType",
			"property": "default_print_format", "value": PRINT_FORMAT, "property_type": "Data"}, validate_fields_for_doctype=False)
