"""Drive guard: registry folders and scans change only through the registry.

A scan belongs to its letter from the moment it is filed, declared or not, so Drive cannot trash, delete, move, rename
or share it, or add files beside it. Drive moves files on disk before it saves them, so the checks run first: in the
Drive File class and around Drive's trash endpoint. validate and on_trash are a backstop.
"""

import frappe
from frappe import _
from drive.drive.doctype.drive_file.drive_file import DriveFile

from hea.registry.drive import registry_team


def registry_working():
	# The registry's own code, the Test Lab's reset, or an approved disposal being carried out.
	return frappe.flags.registry_drive or frappe.flags.registry_lab_reset or frappe.flags.registry_disposal


def protecting_record(entity):
	"""The letter or registry file that a Drive file or folder (or anything inside it) belongs to, if any."""
	name = entity.name if hasattr(entity, "name") else entity
	record = frappe.db.get_value("Correspondence", {"drive_file": name}, "name") or frappe.db.get_value(
		"Registry File", {"drive_folder": name}, "name")
	if record:
		return record
	info = frappe.db.get_value("Drive File", name, ["is_group", "path", "team"], as_dict=True)
	if info and info.is_group and info.path:
		inside = frappe.db.sql(
			"""select c.name from `tabCorrespondence` c join `tabDrive File` d on d.name = c.drive_file
			where d.path like %s limit 1""",
			(info.path.rstrip("/") + "/%",),
		)
		if inside:
			return inside[0][0]
	if info and info.team and info.team == registry_team():
		return _("the Registry")
	return None


def refuse_if_protected(entity, action):
	if registry_working():
		return
	record = protecting_record(entity)
	if record:
		frappe.throw(
			_("This belongs to {0} in the registry, so it cannot be {1} in Drive.").format(frappe.bold(record), _(action)),
			frappe.PermissionError,
		)


class RegistryDriveFile(DriveFile):
	def before_insert(self):
		if registry_working() or not self.parent_entity:
			return
		if self.team and self.team == registry_team() or frappe.db.exists("Registry File", {"drive_folder": self.parent_entity}):
			frappe.throw(_("Scans are filed here by registering a letter in the registry, not by uploading to Drive."),
				frappe.PermissionError)

	def move(self, *args, **kwargs):
		refuse_if_protected(self, "moved")
		return super().move(*args, **kwargs)

	def rename(self, *args, **kwargs):
		refuse_if_protected(self, "renamed")
		return super().rename(*args, **kwargs)

	def share(self, *args, **kwargs):
		refuse_if_protected(self, "shared")
		return super().share(*args, **kwargs)

	def permanent_delete(self, *args, **kwargs):
		refuse_if_protected(self, "deleted")
		return super().permanent_delete(*args, **kwargs)

	def validate(self):
		if not self.is_new():
			before = self.get_doc_before_save()
			changed = before and any(before.get(f) != self.get(f) for f in ("is_active", "title", "parent_entity", "path"))
			if changed:
				refuse_if_protected(self, "changed")
		return super().validate()

	def on_trash(self):
		refuse_if_protected(self, "deleted")
		return super().on_trash()


@frappe.whitelist()
def remove_or_restore(entity_names, client=None):
	"""Drive's trash, with registry scans and folders refused before anything moves on disk."""
	import json

	from drive.api.files import remove_or_restore as drive_remove_or_restore

	names = json.loads(entity_names) if isinstance(entity_names, str) else entity_names
	for name in names or []:
		if frappe.db.get_value("Drive File", name, "is_active") == 1:
			refuse_if_protected(name, "moved to the trash")
	return drive_remove_or_restore(entity_names, client)
