"""Registry Lab demo data: two weeks of registry work, played by the lab users, for showing the system.

Load Demo Data resets the lab, then registers letters and moves them through their stages as the people who would
do it, issues paper files, lets some run overdue and runs the morning jobs, so every register, report, notification
and history has something real in it. Senders are fictional; every scan is marked as a sample.
"""

import frappe
from frappe.model.workflow import apply_workflow
from frappe.utils import add_days, add_to_date, add_years, format_date, getdate, now_datetime, nowdate

from hea.registry import lab

QA, LEGAL = lab.QA, lab.LEGAL
CAST = {}


def E(login):
	"""The user playing a lab part: a real user from the Registry Lab's cast, else the lab user."""
	return CAST.get(login) or lab.email(login)


def as_(login):
	frappe.set_user(E(login) if login != "Administrator" else login)


def letter_pdf(sender, address, ref, date, subject, body):
	from frappe.utils.pdf import get_pdf

	html = f"""
	<div style="font-family: Georgia, serif; font-size: 13px; color: #111; padding: 30px 40px;">
	  <div style="text-align:center; border-bottom: 2px solid #333; padding-bottom: 8px; margin-bottom: 18px;">
	    <div style="font-size: 18px; font-weight: bold; letter-spacing: 1px;">{frappe.utils.escape_html(sender)}</div>
	    <div style="font-size: 11px;">{frappe.utils.escape_html(address)}</div>
	  </div>
	  <div style="color:#b00; font-size: 11px; text-align:right; font-weight:bold;">SAMPLE LETTER FOR DEMONSTRATION ONLY</div>
	  <p>Our ref: {frappe.utils.escape_html(ref)}<br>{format_date(date, "d MMMM yyyy")}</p>
	  <p>The Director General<br>Higher Education Authority<br>Lusaka</p>
	  <p>Dear Sir/Madam,</p>
	  <p><b><u>{frappe.utils.escape_html(subject.upper())}</u></b></p>
	  {"".join(f"<p>{frappe.utils.escape_html(p)}</p>" for p in body)}
	  <p>Yours faithfully,</p><p style="margin-top: 36px;">Registrar<br>{frappe.utils.escape_html(sender)}</p>
	</div>"""
	return get_pdf(html)


def scan(login, name, **letter):
	as_(login)
	f = frappe.get_doc({"doctype": "File", "file_name": name, "content": letter_pdf(**letter), "is_private": 1}).insert()
	return f.file_url


def register(login, **values):
	as_(login)
	return frappe.get_doc({"doctype": "Correspondence", **values}).insert()


def act(login, name, action, **prep):
	as_(login)
	doc = frappe.get_doc("Correspondence", name)
	if prep:
		doc.prepare_action(action, prep)
	apply_workflow(frappe.get_doc("Correspondence", name), action)


def chain(name, until):
	"""Move an incoming or internal item along the standard route as far as `until`."""
	steps = [
		("lab.registry", "Assign to Department", {}),
		("lab.qa.head", "Assign to Officer", {"assigned_officer": E("lab.qa.officer")}),
		("lab.qa.officer", "Record Action", {"action_taken": "Reviewed the submission and drafted a reply."}),
		("lab.qa.head", "Start Review", {}),
		("lab.qa.head", "Approve", {}),
		("lab.registry", "File", {}),
		("lab.registry", "Close", {}),
	]
	for login, action, prep in steps:
		act(login, name, action, **prep)
		if frappe.db.get_value("Correspondence", name, "workflow_state") == until:
			return


@frappe.whitelist()
def load_demo():
	lab.require_admin()
	me = frappe.session.user
	lab.reset_lab(0)
	lab.setup_lab()
	CAST.clear()
	CAST.update(lab.cast())
	files = lab.lab_files()
	accreditation, complaints, disciplinary, board, audits = files[:5]
	today = getdate(nowdate())
	try:
		# 1. An accreditation application, sent back once, then approved, filed and closed: a declared record.
		app = register("lab.registry", direction="Incoming", sender="Kafue Valley University", their_reference="KVU/REG/0412",
			letter_date=add_days(today, -12), register_date=add_days(today, -10), department=QA,
			subject="Application for accreditation of Bachelor of Science in Nursing", urgency="Urgent",
			mode_of_delivery="Hand Delivery", enclosures=2, registry_file=accreditation, folio_placement="Folio Number",
			folio_reference=20, scan=scan("lab.registry", "kvu-application.pdf", sender="Kafue Valley University",
				address="P.O. Box 30215, Kafue", ref="KVU/REG/0412", date=add_days(today, -12),
				subject="Application for accreditation of Bachelor of Science in Nursing",
				body=["We submit our application for accreditation of the Bachelor of Science in Nursing programme, with the "
					"curriculum and staffing schedule enclosed.", "We would welcome an inspection visit at the Authority's convenience."]))
		chain(app.name, "Under Review")
		as_("lab.qa.head")
		frappe.get_doc("Correspondence", app.name).prepare_action("Send Back", {"reason": "Please include the inspection fee and the visit dates in the reply."})
		apply_workflow(frappe.get_doc("Correspondence", app.name), "Send Back")
		act("lab.qa.officer", app.name, "Record Action", action_taken="Reply updated: inspection on 15 January, fee schedule attached.")
		act("lab.qa.head", app.name, "Start Review")
		act("lab.qa.head", app.name, "Approve")
		act("lab.registry", app.name, "File")
		act("lab.registry", app.name, "Close")

		# Its enclosure, on the same file as folio 20/1, waiting with Registry.
		register("lab.registry", direction="Incoming", sender="Kafue Valley University", register_date=add_days(today, -10),
			department=QA, subject="Curriculum and staffing schedule (enclosure to the accreditation application)",
			urgency="Routine", registry_file=accreditation, folio_placement="Enclosure", folio_reference=20)

		# 2. The reply, dispatched by courier, filed and closed.
		reply = register("lab.registry", direction="Outgoing", recipient="The Registrar, Kafue Valley University",
			sender_department=QA, register_date=add_days(today, -3),
			subject="Accreditation application: inspection visit and fees", registry_file=accreditation)
		as_("lab.registry")
		frappe.get_doc("Correspondence", reply.name).record_dispatch(dispatch_mode="Courier", received_by="M. Phiri",
			copies_sent_to="Director General\nDirector, Quality Assurance")
		act("lab.registry", reply.name, "File")
		act("lab.registry", reply.name, "Close")

		# 3. A request for more time, with the head for review.
		ext = register("lab.registry", direction="Incoming", sender="Luangwa College of Health Sciences", their_reference="LCHS/ADM/77",
			register_date=add_days(today, -6), department=QA, subject="Request for extension of the self-assessment deadline",
			urgency="Routine", mode_of_delivery="Email", registry_file=accreditation,
			scan=scan("lab.registry", "lchs-extension.pdf", sender="Luangwa College of Health Sciences",
				address="Private Bag 7, Chipata", ref="LCHS/ADM/77", date=add_days(today, -7),
				subject="Request for extension of the self-assessment deadline",
				body=["We request a four-week extension to submit our institutional self-assessment report, owing to the "
					"recent change of Principal."]))
		chain(ext.name, "Under Review")

		# 4. A student complaint, with the officer, overdue: escalated to the head, then to Management.
		complaint = register("lab.registry", direction="Incoming", sender="Student Union, Kafue Valley University",
			register_date=add_days(today, -5), department=QA, subject="Complaint about withheld examination results",
			urgency="Immediate", mode_of_delivery="Hand Delivery", registry_file=complaints)
		chain(complaint.name, "Assigned to Officer")
		as_("Administrator")
		from hea.registry.escalation import escalate_overdue
		escalate_overdue()
		frappe.db.set_value("Correspondence", complaint.name, "escalated_on", add_days(today, -3), update_modified=False)
		escalate_overdue()

		# 5. A query waiting for the head, due tomorrow.
		query = register("lab.registry", direction="Incoming", sender="Mwembeshi Institute of Technology",
			register_date=add_days(today, -2), department=QA, subject="Query on the status of our registration",
			urgency="Urgent", mode_of_delivery="Post", registry_file=complaints)
		act("lab.registry", query.name, "Assign to Department")

		# 6. An internal memo, approved and ready for Registry to file.
		memo = register("lab.registry", direction="Internal", sender="Director, Quality Assurance", sender_department=QA,
			recipient="Director General", department=QA, register_date=add_days(today, -4), urgency="Routine",
			subject="Memo: nomination of the inspection team for Kafue Valley University", registry_file=accreditation)
		chain(memo.name, "Approved")

		# 7. Today's post, registered and waiting for Registry to route it.
		register("lab.registry", direction="Incoming", sender="Lusitu School of Nursing", register_date=today, department=QA,
			subject="Notification of change of Principal", urgency="Routine", mode_of_delivery="Post", registry_file=audits,
			scan=scan("lab.registry", "lusitu-principal.pdf", sender="Lusitu School of Nursing", address="P.O. Box 112, Siavonga",
				ref="LSN/GEN/09", date=add_days(today, -3), subject="Notification of change of Principal",
				body=["We write to inform the Authority that Dr. A. Banda has been appointed Principal with effect from "
					"1 December."]))

		# 8. A confidential matter: the Records Officer classifies the file; the letter stays private to those involved.
		as_("lab.officer")
		f = frappe.get_doc("Registry File", disciplinary)
		f.confidentiality_level = "Confidential"
		f.save()
		conf = register("lab.officer", direction="Incoming", sender="Legal Counsel (sample)", register_date=add_days(today, -1),
			department=LEGAL, subject="Disciplinary hearing outcome – staff member", urgency="Urgent",
			mode_of_delivery="Hand Delivery", registry_file=disciplinary,
			scan=scan("lab.officer", "disciplinary-outcome.pdf", sender="Legal Counsel (sample)", address="Lusaka",
				ref="LC/HEA/03", date=add_days(today, -2), subject="Disciplinary hearing outcome",
				body=["Further to the hearing held last week, we enclose the panel's findings for the Authority's action."]))
		act("lab.officer", conf.name, "Assign to Department")

		# 9. Paper files: one out and overdue, one out with a Bring Up today, one request waiting for Registry.
		as_("lab.qa.officer")
		req = frappe.get_doc({"doctype": "File Request", "registry_file": complaints,
			"purpose": "Reply to the Student Union complaint"}).insert()
		as_("lab.registry")
		mv = frappe.get_doc("File Request", req.name).issue_file(urgency="Immediate")
		frappe.db.set_value("File Movement", mv, {"issued_on": add_to_date(now_datetime(), days=-7), "due_back": add_days(today, -2)})
		frappe.db.set_value("Registry File", complaints, {"due_back": add_days(today, -2), "out_since": add_to_date(now_datetime(), days=-7)})
		frappe.get_doc("Registry File", audits).issue_file(E("lab.qa.officer2"), urgency="Routine")
		as_("lab.qa.officer2")
		frappe.get_doc("Registry File", audits).set_bring_up(nowdate(), "Check whether the audit report was received.")
		frappe.get_doc({"doctype": "File Request", "registry_file": accreditation,
			"purpose": "Prepare for the inspection visit"}).insert()

		# 10. Retention: closed files past, near and beyond their retention period.
		add_retention_demo()

		as_("Administrator")
		frappe.db.commit()
		lab.run_daily_jobs()  # overdue paper file, due-tomorrow and Bring Up reminders
		from hea.registry.retention import review_due_files
		review_due_files()  # the disposal review list, and the Records Officer's notification
	finally:
		frappe.set_user(me)
	frappe.db.commit()
	return lab.status()


# Sample categories the demo adds beside HEA's schedule (removed by Reset Lab, which looks for "(sample)").
SAMPLE_CATEGORIES = (
	("Annual Reports (sample)", 10, "Transfer to National Archives"),
	("Board and Committee Minutes (sample)", 0, "Keep Permanently"),
)
RETENTION_FILES = (  # title, category, closed how many years ago, sample scan filename (or None)
	("PAYMENT VOUCHERS 2017", "Payment and Journal Vouchers", 8, "payment-vouchers-2017.pdf"),
	("CASH BOOKS AND LEDGERS 2014", "Cash Books and Ledgers", 11, "cash-books-2014.pdf"),
	("ANNUAL REPORTS 2013", "Annual Reports (sample)", 11, "annual-report-2013.pdf"),
	("RECEIPTS 2017", "Receipts", 9, "receipts-2017.pdf"),
	("RECEIPTS 2023", "Receipts", 3, None),
	("PENSION RECORD – LAB PENSIONER", "Pension Records (Staff)", 15, "pension-record-sample.pdf"),
	("BOARD MINUTES 2010 TO 2015", "Board and Committee Minutes (sample)", 10, "board-minutes-2010-2015.pdf"),
)


def _clear_retention_demo():
	"""Remove only retention demo files, their disposals/correspondence/Drive folders, and the sample pensioner."""
	from pathlib import Path

	subjects = lab.lab_subjects()
	if not subjects:
		return
	titles = [r[0] for r in RETENTION_FILES]
	files = frappe.get_all(
		"Registry File",
		{"file_subject": ["in", subjects], "file_title": ["in", titles]},
		pluck="name",
	)
	frappe.flags.registry_lab_reset = True
	try:
		if files:
			items = frappe.get_all("Correspondence", {"registry_file": ["in", files]}, pluck="name")
			disposals = frappe.get_all("Disposal Record File",
				{"registry_file": ["in", files], "parenttype": "Disposal Record"}, pluck="parent", distinct=True)
			for name in disposals:
				frappe.db.set_value("Disposal Record", name, "docstatus", 2, update_modified=False)
				frappe.delete_doc("Disposal Record", name, force=True, ignore_permissions=True)
			folder_titles = [f.replace("/", "-") for f in files]
			folders = frappe.get_all("Drive File", {"is_group": 1, "title": ["in", folder_titles]}, ["name", "path"])
			inside = [d for fl in folders if fl.path for d in frappe.get_all("Drive File",
				{"path": ["like", fl.path.rstrip("/") + "/%"]}, ["name", "path"])]
			linked = frappe.get_all("Drive File", {"name": ["in", [n for n in (frappe.db.get_value("Correspondence", i, "drive_file")
				for i in items) if n] or [""]]}, ["name", "path"])
			for name in items:
				frappe.db.set_value("Correspondence", name, "docstatus", 2, update_modified=False)
				frappe.delete_doc("Correspondence", name, force=True, ignore_permissions=True)
			for log_dt, field in (("Confidential View Log", "viewed_name"), ("Registry Deletion Log", "deleted_name")):
				for name in frappe.get_all(log_dt, {field: ["in", (items + files) or [""]]}, pluck="name"):
					frappe.delete_doc(log_dt, name, force=True, ignore_permissions=True)
			for f in files:
				for name in frappe.get_all("Registry Deletion Log", {"data": ["like", f'%"registry_file": "{f}"%']}, pluck="name"):
					frappe.delete_doc("Registry Deletion Log", name, force=True, ignore_permissions=True)
				frappe.delete_doc("Registry File", f, force=True, ignore_permissions=True)
			site_files = Path(frappe.get_site_path("private/files")).resolve()
			for d in inside + linked + folders:
				if frappe.db.exists("Drive File", d.name):
					frappe.delete_doc("Drive File", d.name, force=True, ignore_permissions=True)
				p = (site_files / d.path).resolve() if d.path else None
				if p and p != site_files and p.is_relative_to(site_files):
					frappe.db.after_commit.add(lambda p=p: lab._remove(p))
			# Also remove any orphaned folder on disk for those file numbers (e.g. from a rolled-back run).
			settings = frappe.get_cached_doc("Registry Settings")
			if settings.drive_team and "drive" in frappe.get_installed_apps():
				from drive.utils import get_home_folder
				home = get_home_folder(settings.drive_team)
				root_title = (settings.drive_root_folder or "Registry Files").replace("/", "-").strip()
				if home and home.get("path"):
					for ft in folder_titles:
						orphan = (site_files / home["path"] / root_title / ft).resolve()
						if orphan.exists() and orphan.is_relative_to(site_files):
							frappe.db.after_commit.add(lambda p=orphan: lab._remove(p))
			frappe.db.delete("Notification Log", {"document_name": ["in", (items + files) or [""]]})
		for emp in frappe.get_all("Employee", {"personal_email": lab.LAB_PENSIONER_EMAIL}, pluck="name"):
			frappe.delete_doc("Employee", emp, force=True, ignore_permissions=True)
		frappe.db.commit()
	finally:
		frappe.flags.registry_lab_reset = False


def _ensure_lab_pensioner(today):
	existing = frappe.db.get_value("Employee", {"personal_email": lab.LAB_PENSIONER_EMAIL}, "name")
	if existing:
		return existing
	company = frappe.defaults.get_global_default("company") or frappe.get_all("Company", pluck="name", limit=1)[0]
	gender = "Prefer not to say" if frappe.db.exists("Gender", "Prefer not to say") else frappe.get_all("Gender", pluck="name", limit=1)[0]
	emp = frappe.get_doc({
		"doctype": "Employee",
		"first_name": "Lab",
		"last_name": "Pensioner",
		"gender": gender,
		"date_of_birth": "1964-05-15",
		"date_of_joining": "1998-01-10",
		"status": "Left",
		"relieving_date": add_years(today, -2),
		"company": company,
		"personal_email": lab.LAB_PENSIONER_EMAIL,
	}).insert(ignore_permissions=True)
	return emp.name


@frappe.whitelist()
def load_retention_demo():
	"""Set up only the Retention Test Lab (idempotent): sample categories, closed files with Drive scans,
	a retired officer pension file, and run the daily disposal review."""
	lab.require_admin()
	me = frappe.session.user
	lab.setup_lab()
	CAST.clear()
	CAST.update(lab.cast())
	try:
		_clear_retention_demo()
		add_retention_demo()
		as_("Administrator")
		from hea.registry.retention import review_due_files
		newly_due = review_due_files()
	finally:
		frappe.set_user(me)
	frappe.db.commit()
	return {"newly_due": newly_due, "status": lab.status()}


def add_retention_demo():
	"""Closed demonstration files covering every retention rule: due to destroy (with Drive scans),
	due to transfer to National Archives, 1 year away from expiry (for live fast-forward), not yet due,
	pension record triggered by Officer Leaving Service, and Keep Permanently."""
	from frappe.utils import add_years
	from hea.registry.retention import refresh

	today = getdate(nowdate())
	as_("Administrator")
	for category, years, action in SAMPLE_CATEGORIES:
		if not frappe.db.exists("Retention Schedule", category):
			frappe.get_doc({"doctype": "Retention Schedule", "category": category, "retention_years": years,
				"final_action": action, "description": "Sample category for the demonstration."}).insert(ignore_permissions=True)
	pensioner = _ensure_lab_pensioner(today)
	subject = lab.lab_subject()
	for title, category, years_ago, scan_name in RETENTION_FILES:
		if not frappe.db.exists("Retention Schedule", category):
			continue
		closed = add_years(today, -years_ago)
		as_("lab.registry")
		f = frappe.get_doc({
			"doctype": "Registry File",
			"file_subject": subject,
			"file_title": title,
			"department": QA,
			"retention_category": category,
			"officer": pensioner if category == "Pension Records (Staff)" else None,
			"physical_location": "Archive room, shelf R",
		}).insert(ignore_permissions=True)
		if scan_name:
			letter = register(
				"lab.registry",
				direction="Outgoing",
				recipient="Archive / Finance Record",
				sender_department=QA,
				register_date=add_days(closed, -10),
				subject=f"{title} – Supporting record",
				registry_file=f.name,
				scan=scan(
					"lab.registry",
					scan_name,
					sender="Higher Education Authority",
					address="Lusaka",
					ref=f.name,
					date=add_days(closed, -10),
					subject=f"{title} – Supporting record",
					body=[
						f"Sample archival folio filed inside {title} ({category}).",
						"Used in the Registry Retention Test Lab to verify Drive scan preservation on archival transfer "
						"and Drive scan removal on approved destruction.",
					],
				),
			)
			act("lab.registry", letter.name, "File")
			act("lab.registry", letter.name, "Close")
		fdoc = frappe.get_doc("Registry File", f.name)
		fdoc.flags.ignore_permissions = True
		fdoc.close_file("Year ended")
		frappe.db.set_value("Registry File", f.name, {"closed_on": closed, "opened_on": add_years(closed, -1)}, update_modified=False)
		refresh(f.name)
