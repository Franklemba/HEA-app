"""Correspondence scans in Frappe Drive: one folder per registry file, in a Drive team only Registry belongs to.

The letter decides who sees its scan. Everyone opens a scan through open_scan, which checks the letter's permissions;
Drive's own screens are for Registry only. The scan follows its letter: replaced, refiled, restricted or deleted with
it (sync_scan). Drive itself cannot move, rename, trash or share anything here (hea.overrides.drive_file).
"""

import mimetypes
import os
from contextlib import contextmanager
from pathlib import Path

import frappe
from frappe import _
from frappe.utils import cint

DRIVE_URL_PREFIX = "/api/method/hea.registry.drive.open_scan?entity_name="
OLD_URL_PREFIX = "/api/method/drive.api.files.get_file_content?entity_name="  # scans filed before open_scan
TEAM_KEY = "hea_registry_drive_team"
TEAM_ROLES = ("Registry Staff", "Documentation and Registry Officer")
SYSTEM_OWNER = "Administrator"  # an uploader who owned the scan could change it in Drive


def drive_url(entity):
	return f"{DRIVE_URL_PREFIX}{entity}"


def is_drive_url(url):
	return (url or "").startswith((DRIVE_URL_PREFIX, OLD_URL_PREFIX))


@contextmanager
def registry_work():
	"""Lets the registry's own code change registry folders that Drive users cannot."""
	was = frappe.flags.registry_drive
	frappe.flags.registry_drive = True
	try:
		yield
	finally:
		frappe.flags.registry_drive = was


# ---- opening a scan --------------------------------------------------------------------------------

@frappe.whitelist()
def open_scan(entity_name, trigger_download=0):
	"""Stream a letter's scan to anyone who may read the letter."""
	letter = frappe.db.get_value("Correspondence", {"drive_file": entity_name}, "name")
	if not letter:
		frappe.throw(_("This scan no longer belongs to a letter."), frappe.DoesNotExistError)
	frappe.get_doc("Correspondence", letter).check_permission("read")

	from drive.api.files import get_file_internal

	f = frappe.db.get_value("Drive File", entity_name, ["name", "is_group", "team", "is_link", "path", "title",
		"mime_type", "is_active", "document"], as_dict=True)
	if not f or f.is_group or f.is_active != 1:
		frappe.throw(_("The scan of {0} is not in Drive.").format(letter), frappe.DoesNotExistError)
	# Only PDFs and pictures open in the browser: an uploaded web page must not run on this site.
	inline = f.mime_type == "application/pdf" or (f.mime_type or "").startswith("image/") and "svg" not in f.mime_type
	response = get_file_internal(f, 0 if inline and not cint(trigger_download) else 1)
	if response is not None:
		response.headers["Cache-Control"] = "private, no-store"
	return response


# ---- the scan follows its letter ------------------------------------------------------------------

def sync_scan(doc):
	"""Bring a letter's scan into line after every save."""
	from hea.registry.confidentiality import is_restricted

	if doc.drive_file and not str(doc.scan or "").endswith(f"entity_name={doc.drive_file}"):
		# Replaced or removed: the earlier scan stays with the letter, as a private attachment.
		kept = pull_out_of_drive(doc, _("Replaced"))
		doc.db_set("drive_file", None, update_modified=False)
		if kept:
			doc.add_comment("Info", _("The scan was replaced; the earlier one is kept as an attachment."))

	if is_restricted(doc.confidentiality_level) or not doc.registry_file:
		if doc.drive_file:
			make_private(doc)
	elif doc.drive_file:
		refile_scan(doc)
	elif doc.scan and not is_drive_url(doc.scan):
		file_scan_in_drive(doc)


def make_private(doc):
	"""Take a letter's scan out of Drive: it becomes a private attachment, seen only by those who may open the letter."""
	url = pull_out_of_drive(doc)
	if not url:
		return
	doc.db_set({"scan": url, "drive_file": None}, update_modified=False)
	doc.add_comment("Info", _("Scan taken out of Drive and kept as a private attachment."))


def pull_out_of_drive(doc, prefix=None):
	from drive.utils.files import FileManager

	f = frappe.db.get_value("Drive File", doc.drive_file, ["name", "title", "team", "path", "trash_path", "is_active"], as_dict=True)
	if not f:
		return None
	if f.is_active != 1 and f.trash_path:
		f.path = f.trash_path
	content = FileManager().get_file(f).read()
	attachment = frappe.get_doc({
		"doctype": "File",
		"file_name": f"{prefix} - {f.title}" if prefix else f.title,
		"attached_to_doctype": doc.doctype,
		"attached_to_name": doc.name,
		"attached_to_field": None if prefix else "scan",
		"is_private": 1,
		"content": content,
	}).insert(ignore_permissions=True)
	delete_scan(f.name)
	return attachment.file_url


def refile_scan(doc):
	"""The letter moved to another file or folio: its scan moves to that file's folder and takes the new name."""
	from drive.api.files import get_unused_title
	from drive.utils import get_home_folder
	from drive.utils.files import FileManager

	f = frappe.get_doc("Drive File", doc.drive_file) if frappe.db.exists("Drive File", doc.drive_file) else None
	if not f or f.is_active != 1:
		return
	home = get_home_folder(f.team)
	folder = ensure_file_folder(doc.registry_file, f.team, home, FileManager(), root_folder_title())
	title = scan_title(doc, os.path.splitext(f.title)[1])
	# The letter's permissions decided this already; the person saving it has no rights in Drive itself.
	with registry_work():
		f.flags.ignore_permissions = True
		if f.parent_entity != folder:
			f.title = title  # moved and renamed in one step on disk: two would not undo in order on a rollback
			f.move(folder)
		elif f.title != title:
			title = get_unused_title(title, folder, entity=f.name)
			if f.title != title:
				f.rename(title)


def delete_scan(entity):
	"""Delete a scan from Drive, with its bytes and thumbnail once the change is saved."""
	from drive.utils import update_file_size
	from drive.utils.files import FileManager

	f = frappe.db.get_value("Drive File", entity, ["name", "team", "path", "trash_path", "is_active", "file_size", "parent_entity"], as_dict=True)
	if not f:
		return
	manager = FileManager()
	thumbnail = manager.get_thumbnail_path(f.team, f.name)
	f.path = f.trash_path if f.is_active != 1 and f.trash_path else f.path
	with registry_work():
		if f.is_active == 1 and f.parent_entity:
			update_file_size(f.parent_entity, -(f.file_size or 0))
		if f.path and manager.exists(f.team, f.path):
			# Out of the folder at once, so a new scan can take its name; put back if this is rolled back.
			trash = manager.get_unused_path(f.team, thumbnail.parent.parent / ".trash" / f"{f.name}{Path(f.path).suffix}")
			f.path = str(manager.move(f, trash))
		frappe.delete_doc("Drive File", f.name, force=True, ignore_permissions=True)
	frappe.db.after_commit.add(lambda: manager.delete_file(f))
	if not manager.s3_enabled:  # a thumbnail shows the first page: never leave one behind
		for path in (thumbnail, thumbnail.with_suffix(".png")):
			frappe.db.after_commit.add(lambda p=manager.resolve(path): p.unlink(missing_ok=True))


# ---- filing ----------------------------------------------------------------------------------------

def safe_title(title):
	# Drive stores files on disk under their titles, so a / would make sub-folders.
	return title.replace("/", "-").strip()


def scan_title(doc, ext):
	return safe_title(f"Folio {doc.folio_number} - {doc.name}" if doc.folio_number else doc.name) + ext


def root_folder_title():
	return frappe.db.get_single_value("Registry Settings", "drive_root_folder")


def uploaded_file(doc):
	"""The attachment behind the Scan field: this letter's own, or one just uploaded. Identical uploads share one
	address, so another letter's attachment is never taken for this one's."""
	own = {"file_url": doc.scan, "attached_to_doctype": doc.doctype, "attached_to_name": doc.name}
	new = {"file_url": doc.scan, "attached_to_name": ["is", "not set"]}
	unsaved = {"file_url": doc.scan, "attached_to_name": ["like", "new-%"], "owner": frappe.session.user}
	for filters in (own, new, unsaved):
		name = frappe.db.get_value("File", filters, "name", order_by="creation desc")
		if name:
			return frappe.get_doc("File", name)


def file_scan_in_drive(doc):
	settings = frappe.get_cached_doc("Registry Settings")
	if not settings.drive_team or "drive" not in frappe.get_installed_apps():
		return
	from hea.registry.confidentiality import is_restricted
	if is_restricted(doc.confidentiality_level):
		return  # need to know: the scan stays a private attachment, seen only by those who may open the item

	from drive.api.files import get_unused_title, get_upload_path
	from drive.utils import create_drive_file, get_home_folder, update_file_size
	from drive.utils.files import FileManager

	file_doc = uploaded_file(doc)
	if not file_doc:
		return
	content = file_doc.get_content()
	if isinstance(content, str):
		content = content.encode()

	sync_team_members()
	team = settings.drive_team
	home = get_home_folder(team)
	manager = FileManager()
	with registry_work():
		folder = ensure_file_folder(doc.registry_file, team, home, manager, settings.drive_root_folder)
		title = get_unused_title(scan_title(doc, os.path.splitext(file_doc.file_name or "")[1]), folder)
		mime_type = mimetypes.guess_type(title)[0] or "application/octet-stream"

		temp_path = get_upload_path(home["path"], f"{frappe.generate_hash(length=10)}_{title}")
		temp_path.write_bytes(content)
		drive_file = create_drive_file(team, title, folder, mime_type,
			lambda entity: manager.get_disk_path(entity, home), len(content), owner=SYSTEM_OWNER)
		manager.upload_file(temp_path, drive_file)
		update_file_size(folder, len(content))

	# If this save is rolled back, don't leave the copy on disk.
	disk_path = manager.resolve(drive_file.path)
	frappe.db.after_rollback.add(lambda: disk_path.unlink(missing_ok=True))

	# Keep the scan once: drop Frappe's copy once the Drive copy is committed.
	old_path = Path(file_doc.get_full_path())
	shared = frappe.db.exists("File", {"file_url": file_doc.file_url, "name": ["!=", file_doc.name]})
	frappe.db.delete("File", file_doc.name)
	if not shared:  # Frappe reuses one copy on disk for identical uploads
		frappe.db.after_commit.add(lambda: old_path.unlink(missing_ok=True))

	doc.db_set({"drive_file": drive_file.name, "scan": drive_url(drive_file.name)}, update_modified=False)
	doc.add_comment("Info", _("Scan filed in Drive as {0}.").format(title))


def ensure_file_folder(registry_file, team, home, manager, root_title=None):
	"""The registry file's Drive folder, created under the Registry Files folder the first time it is needed."""
	current = frappe.db.get_value("Registry File", registry_file, "drive_folder")
	if current and frappe.db.get_value("Drive File", current, "is_active") == 1:
		return current
	root = find_or_create_folder(team, safe_title(root_title or "Registry Files"), home["name"], home, manager)
	folder = find_or_create_folder(team, safe_title(registry_file), root, home, manager)
	frappe.db.set_value("Registry File", registry_file, "drive_folder", folder, update_modified=False)
	return folder


def find_or_create_folder(team, title, parent, home, manager):
	from drive.utils import create_drive_file

	existing = frappe.db.get_value(
		"Drive File", {"title": title, "is_group": 1, "is_active": 1, "team": team, "parent_entity": parent}, "name")
	if existing:
		return existing
	parent_path = frappe.db.get_value("Drive File", parent, "path") or ""
	with registry_work():
		path = manager.create_folder(
			frappe._dict(title=title, team=team, parent_path=Path(parent_path)), home)
		return create_drive_file(team, title, parent, "folder", lambda _: path, is_group=True, owner=SYSTEM_OWNER).name


# ---- the Registry Drive team -----------------------------------------------------------------------

def registry_team():
	"""The Drive team made for the registry, or None where scans go to a team that is also used for other things."""
	return frappe.db.get_default(TEAM_KEY)


def sync_team_members():
	"""Keep the Registry Drive team to the people who hold a registry desk role, able to read only. Runs when a scan is
	filed and when Registry Settings are saved. A shared team chosen in the settings is never touched."""
	team = registry_team()
	if not team or frappe.db.get_single_value("Registry Settings", "drive_team") != team:
		return
	holders = frappe.get_all("Has Role", {"role": ["in", TEAM_ROLES], "parenttype": "User"}, pluck="parent")
	holders = frappe.get_all("User", {"name": ["in", holders or [""]], "enabled": 1}, pluck="name")
	wanted = {**{u: 0 for u in holders}, SYSTEM_OWNER: 2}
	doc = frappe.get_doc("Drive Team", team)
	if {m.user: m.access_level for m in doc.users} == wanted:
		return
	doc.set("users", [{"user": u, "access_level": level} for u, level in sorted(wanted.items())])
	doc.save(ignore_permissions=True)


def setup_registry_team():
	"""Make the Registry Drive team and move the scans filed so far into it. Safe to run again."""
	if "drive" not in frappe.get_installed_apps():
		return
	from drive.utils import get_home_folder

	old = frappe.db.get_single_value("Registry Settings", "drive_team")
	team = registry_team()
	if not team or not frappe.db.exists("Drive Team", team):
		team = frappe.get_doc({"doctype": "Drive Team", "title": "Registry", "personal": 0}).insert(ignore_permissions=True).name
		frappe.db.set_default(TEAM_KEY, team)
	root = safe_title(root_folder_title() or "Registry Files")
	if old and old != team:
		current = frappe.db.get_value("Drive File", {"team": old, "title": root, "is_group": 1, "is_active": 1,
			"parent_entity": get_home_folder(old)["name"]}, "name")
		if current:
			path = frappe.db.get_value("Drive File", current, "path").rstrip("/")
			scans = frappe.get_all("Drive File", {"path": ["like", path + "/%"], "is_group": 0}, pluck="name")
			with registry_work():
				frappe.get_doc("Drive File", current).move(get_home_folder(team)["name"])
			from drive.utils.files import FileManager
			manager = FileManager()
			for name in scans:  # thumbnails are kept per team
				here, there = manager.get_thumbnail_path(old, name), manager.get_thumbnail_path(team, name)
				if manager.exists(old, here):
					manager.move(frappe._dict(team=old, path=str(here)), str(there))
	frappe.db.set_single_value("Registry Settings", "drive_team", team)
	frappe.clear_document_cache("Registry Settings", "Registry Settings")

	moved = frappe.get_all("Drive File", {"team": team}, pluck="name")
	frappe.db.set_value("Drive File", {"team": team}, "owner", SYSTEM_OWNER, update_modified=False)
	frappe.db.delete("Drive Permission", {"entity": ["in", moved or [""]]})  # shares made while they were in the old team
	for name, scan in frappe.db.sql("select name, drive_file from `tabCorrespondence` where ifnull(drive_file, '') != ''"):
		frappe.db.set_value("Correspondence", name, "scan", drive_url(scan), update_modified=False)
	for name in moved:
		frappe.clear_document_cache("Drive File", name)
	sync_team_members()
	return team
