"""Phase 6 setup: the starting retention categories and the Disposal Approval workflow.

Created once, as the desk would, and HEA's to edit afterwards. The categories are the periods in HEA's brief from the
Public Finance Management (General) Regulations 2020; the rest of HEA's approved schedule is added in the desk.
"""

import frappe

PFM = "Public Finance Management (General) Regulations 2020"
CATEGORIES = (  # category, years, trigger, final action, records covered
	("Cash Books and Ledgers", 10, "File Closure", "Destroy", "Cash books, general and subsidiary ledgers."),
	("Receipts", 10, "File Closure", "Destroy", "Receipt books and copies of receipts issued."),
	("Payment and Journal Vouchers", 7, "File Closure", "Destroy", "Payment vouchers, journal vouchers and their supporting documents."),
	("Electronic Accounting Records", 10, "File Closure", "Destroy", "Accounting records kept electronically."),
	("Pension Records (Staff)", 60, "Officer Leaving Service", "Destroy",
		"Staff pension records, kept 60 years after the officer leaves service. Action at the end to be confirmed by HEA."),
)

WORKFLOW = "Disposal Approval"
OFFICER, APPROVER = "Documentation and Registry Officer", "Management and Authorised Auditors"
STATES = (("Draft", "Primary", "0", OFFICER), ("Proposed", "Warning", "0", APPROVER), ("Approved", "Success", "0", OFFICER),
	("Rejected", "Danger", "0", OFFICER), ("Carried Out", "Inverse", "1", OFFICER))
TRANSITIONS = (("Draft", "Propose", "Proposed", OFFICER, 1), ("Proposed", "Approve", "Approved", APPROVER, 0),
	("Proposed", "Reject", "Rejected", APPROVER, 0), ("Rejected", "Revise", "Draft", OFFICER, 1),
	("Approved", "Carry Out", "Carried Out", OFFICER, 1))


def ensure_categories():
	if not frappe.db.table_exists("Retention Schedule") or frappe.db.count("Retention Schedule"):
		return
	for category, years, trigger, action, covered in CATEGORIES:
		frappe.get_doc({"doctype": "Retention Schedule", "category": category, "retention_years": years, "trigger": trigger,
			"final_action": action, "legal_basis": PFM, "description": covered}).insert(ignore_permissions=True)


def ensure_workflow():
	if not frappe.db.exists("DocType", "Disposal Record") or frappe.db.exists("Workflow", WORKFLOW):
		return
	if not frappe.get_meta("Disposal Record").has_field("workflow_state"):
		return
	for state, style, _ds, _r in STATES:
		if not frappe.db.exists("Workflow State", state):
			frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": state, "style": style}).insert(ignore_permissions=True)
	for action in {t[1] for t in TRANSITIONS}:
		if not frappe.db.exists("Workflow Action Master", action):
			frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": action}).insert(ignore_permissions=True)
	wf = frappe.get_doc({"doctype": "Workflow", "workflow_name": WORKFLOW, "document_type": "Disposal Record",
		"workflow_state_field": "workflow_state", "is_active": 1, "send_email_alert": 0, "override_status": 1})
	for state, _style, docstatus, role in STATES:
		wf.append("states", {"state": state, "doc_status": docstatus, "allow_edit": role})
	for state, action, nxt, role, self_ok in TRANSITIONS:
		# The approver must not be the person who proposed it.
		wf.append("transitions", {"state": state, "action": action, "next_state": nxt, "allowed": role, "allow_self_approval": self_ok})
	wf.insert(ignore_permissions=True)


def ensure_notifications():
	if not frappe.db.exists("DocType", "Disposal Record"):
		return
	link = '<p><a href="{{ frappe.utils.get_url_to_form(doc.doctype, doc.name) }}">Open</a></p>'
	for name, condition, recipients, subject, message in (
		("Disposal Proposed", 'doc.workflow_state == "Proposed"', [{"receiver_by_role": APPROVER}],
			"Disposal for approval: {{ doc.name }} ({{ doc.action }}, {{ doc.files|length }} files)",
			"<p>{{ doc.name }} proposes to {{ doc.action|lower }} {{ doc.files|length }} files whose retention period has ended. Please approve or reject it.</p>" + link),
		("Disposal Decided", 'doc.workflow_state in ("Approved", "Rejected")', [{"receiver_by_document_field": "proposed_by"}],
			"Disposal {{ doc.name }} {{ doc.workflow_state|lower }}",
			"<p>{{ doc.name }} was {{ doc.workflow_state|lower }}.{% if doc.approver_remarks %} {{ doc.approver_remarks }}{% endif %}</p>" + link),
	):
		if frappe.db.exists("Notification", name):
			continue
		doc = frappe.new_doc("Notification")
		doc.update({"document_type": "Disposal Record", "event": "Value Change", "value_changed": "workflow_state",
			"condition": condition, "recipients": recipients, "subject": subject, "message": message,
			"channel": "System Notification", "enabled": 1, "message_type": "HTML"})
		doc.insert(ignore_permissions=True, set_name=name)


def setup_retention():
	ensure_categories()
	ensure_workflow()
	ensure_notifications()
