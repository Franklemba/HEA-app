# Copyright (c) 2026, Higher Education Authority and contributors
# For license information, please see license.txt

"""Disposal Record: files proposed for destruction or transfer to the National Archives, approved through the
Disposal Approval workflow, then carried out (submitted). Nothing is disposed of without approval."""

from pathlib import Path

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import nowdate

from hea.registry.retention import is_due

OFFICER = "Documentation and Registry Officer"
ACTIVE = ("Draft", "Proposed", "Approved", "Rejected")
APPROVER_FIELDS = {"workflow_state", "approved_by", "approved_on", "approver_remarks"}


class DisposalRecord(Document):
	def before_cancel(self):
		frappe.throw(_("A carried-out disposal cannot be cancelled."), frappe.PermissionError)

	def validate(self):
		self.check_edit_rights()
		self.files = [r for r in self.files if r.registry_file]
		seen = set()
		for r in self.files:
			if r.registry_file in seen:
				frappe.throw(_("File {0} is listed twice.").format(r.registry_file))
			seen.add(r.registry_file)
		before = self.get_doc_before_save()
		stage, was = self.workflow_state, (before.workflow_state if before else None)
		if not self.is_new() and was not in ("Draft", "Rejected", None) and self.files_changed(before):
			frappe.throw(_("The list of files can only change while the record is a draft."))
		if stage != was:
			if stage == "Proposed":
				self.check_files()
				self.proposed_by, self.proposed_on = frappe.session.user, nowdate()
				self.approved_by = self.approved_on = None
			elif stage == "Approved":
				if self.proposed_by == frappe.session.user:
					frappe.throw(_("The person who proposed a disposal cannot approve it."), frappe.PermissionError)
				self.approved_by, self.approved_on = frappe.session.user, nowdate()
			elif stage == "Rejected" and not (self.approver_remarks or "").strip():
				frappe.throw(_("Give the reason for rejecting the proposal in Approver's Remarks, save, then reject."))

	def before_submit(self):
		if self.workflow_state != "Carried Out" or not self.approved_by:
			frappe.throw(_("A disposal can only be carried out once it has been approved."), frappe.PermissionError)
		if not (self.method or "").strip():
			frappe.throw(_("Record how it was done (How It Was Done) before carrying it out."))
		self.check_files(proposing=False)
		self.carried_out_by, self.carried_out_on = frappe.session.user, nowdate()

	def on_update(self):
		# Files follow the proposal: Proposed while it is open, back on the review list if it is rejected.
		state = {"Proposed": "Proposed", "Approved": "Proposed", "Rejected": "Due for Review", "Draft": "Due for Review"}.get(self.workflow_state)
		if not state:
			return
		for r in self.files:
			current = frappe.db.get_value("Registry File", r.registry_file, ["disposal_status", "disposal_record"], as_dict=True)
			if current and current.disposal_status in ("Disposed", "Transferred"):
				continue
			if state == "Proposed":
				frappe.db.set_value("Registry File", r.registry_file, {"disposal_status": "Proposed", "disposal_record": self.name},
					update_modified=False)
			elif current and current.disposal_record == self.name:
				frappe.db.set_value("Registry File", r.registry_file, {"disposal_status": "Due for Review", "disposal_record": None},
					update_modified=False)

	def on_submit(self):
		for r in self.files:
			outcome = carry_out(r.registry_file, self)
			r.db_set("outcome", outcome)
		self.add_comment("Info", _("{0}: {1} files, carried out by {2}.").format(_(self.action), len(self.files),
			frappe.utils.get_fullname(frappe.session.user)))

	# ---- checks -----------------------------------------------------------------------------

	def check_edit_rights(self):
		if self.is_new() or OFFICER in frappe.get_roles():
			return
		before = self.get_doc_before_save()
		changed = {df.fieldname for df in self.meta.fields if df.fieldtype not in ("Table",)
			and before and str(before.get(df.fieldname) or "") != str(self.get(df.fieldname) or "")}
		if changed - APPROVER_FIELDS or (before and self.files_changed(before)):
			frappe.throw(_("Only the Documentation and Registry Officer prepares disposal records; the approver records a decision."),
				frappe.PermissionError)

	def files_changed(self, before):
		return [r.registry_file for r in before.files] != [r.registry_file for r in self.files]

	def check_files(self, proposing=True):
		if not self.files:
			frappe.throw(_("Add the files to be disposed of."))
		want = self.action
		problems = []
		for r in self.files:
			f = frappe.db.get_value("Registry File", r.registry_file,
				["status", "final_action", "disposal_due", "disposal_status", "disposal_record"], as_dict=True)
			if not f:
				problems.append(_("{0} does not exist").format(r.registry_file)); continue
			if f.status != "Closed":
				problems.append(_("{0} is not closed").format(r.registry_file))
			if f.final_action == "Keep Permanently" or f.disposal_status == "Retained Permanently":
				problems.append(_("{0} is kept permanently").format(r.registry_file))
			elif f.final_action != want:
				problems.append(_("{0}: its category ends in “{1}”, not “{2}”").format(r.registry_file, f.final_action or _("no category"), want))
			if not is_due(f.disposal_due):
				problems.append(_("{0} is not due until {1}").format(r.registry_file, frappe.format(f.disposal_due, "Date") if f.disposal_due else _("its retention starts")))
			if f.disposal_status in ("Disposed", "Transferred"):
				problems.append(_("{0} is already {1}").format(r.registry_file, _(f.disposal_status).lower()))
			elif f.disposal_record and f.disposal_record != self.name and frappe.db.get_value("Disposal Record", f.disposal_record, "workflow_state") in ACTIVE:
				problems.append(_("{0} is already in {1}").format(r.registry_file, f.disposal_record))
			open_items = frappe.db.count("Correspondence", {"registry_file": r.registry_file, "workflow_state": ["not in", ["Filed", "Closed"]]})
			if open_items:
				problems.append(_("{0} has {1} items still being worked on").format(r.registry_file, open_items))
		if problems:
			frappe.throw("<br>".join(problems), title=_("These files cannot be {0}").format(
				_("proposed") if proposing else _("disposed of")))


def carry_out(file_name, record):
	"""Destroy: the file's letters and scans are deleted (each kept in the deletion log); the file's index entry stays.
	Transfer: everything stays, marked as transferred to the National Archives."""
	removed = 0
	if record.action == "Destroy":
		from hea.registry.records import remove_logged
		reason = _("Destroyed under {0}, approved by {1}").format(record.name, frappe.utils.get_fullname(record.approved_by))
		frappe.flags.registry_disposal = True
		try:
			folder = frappe.db.get_value("Registry File", file_name, "drive_folder")
			# Corrections first: each points at the record it corrects.
			items = frappe.get_all("Correspondence", {"registry_file": file_name}, ["name", "corrects_item"], order_by="creation desc")
			for name in [i.name for i in items if i.corrects_item] + [i.name for i in items if not i.corrects_item]:
				remove_logged(frappe.get_doc("Correspondence", name), reason)
				removed += 1
			remove_drive_folder(folder)
		finally:
			frappe.flags.registry_disposal = False
	f = frappe.get_doc("Registry File", file_name)
	f.update({"disposal_status": "Disposed" if record.action == "Destroy" else "Transferred", "disposal_record": record.name,
		"disposed_on": nowdate(), "drive_folder": None if record.action == "Destroy" else f.drive_folder})
	f.flags.from_disposal = True
	f.flags.ignore_permissions = True
	f.save()
	f.add_comment("Info", _("{0} under {1}.").format(_("Destroyed") if record.action == "Destroy" else _("Transferred to the National Archives"), record.name))
	return _("Destroyed; {0} items removed").format(removed) if record.action == "Destroy" else _("Transferred")


def remove_drive_folder(folder):
	"""Delete a destroyed file's Drive folder and the scans in it, on disk once the disposal is saved."""
	if not folder or not frappe.db.exists("Drive File", folder):
		return
	path = frappe.db.get_value("Drive File", folder, "path")
	rescue_other_scans(path)
	inside = frappe.get_all("Drive File", {"path": ["like", (path or "").rstrip("/") + "/%"]}, ["name", "path"]) if path else []
	site = Path(frappe.get_site_path("private/files")).resolve()
	for d in inside + [frappe._dict(name=folder, path=path)]:
		if frappe.db.exists("Drive File", d.name):
			frappe.delete_doc("Drive File", d.name, force=True, ignore_permissions=True)
		p = (site / d.path).resolve() if d.path else None
		if p and p != site and p.is_relative_to(site):
			frappe.db.after_commit.add(lambda p=p: _remove(p))


def rescue_other_scans(path):
	"""A scan here may belong to a letter that is on another file: it goes to that file's folder, never with this one."""
	from hea.registry.drive import refile_scan
	if not path:
		return
	for name in frappe.db.sql("""select c.name from `tabCorrespondence` c join `tabDrive File` d on d.name = c.drive_file
			where d.path like %s""", (path.rstrip("/") + "/%",), pluck=True):
		letter = frappe.get_doc("Correspondence", name)
		if not letter.registry_file:
			frappe.throw(_("The scan of {0} is in this file's folder, but the letter is on no file. File it first.").format(name))
		refile_scan(letter)
		if frappe.db.get_value("Drive File", letter.drive_file, "path").startswith(path.rstrip("/") + "/"):
			frappe.throw(_("The scan of {0} could not be moved out of this file's folder.").format(name))


def _remove(p):
	if p.is_file():
		p.unlink(missing_ok=True)
	elif p.is_dir():
		for c in p.iterdir():
			_remove(c)
		p.rmdir()
