"""Scans and Drive: who can open a scan, what Drive refuses, and that a scan follows its letter.
Uses the Drive team set in Registry Settings. Rolled back; the private files on disk are compared before and after."""
import json
from pathlib import Path

import frappe
from frappe.utils import add_years, getdate, nowdate

frappe.init(site="dev.local", sites_path="."); frappe.connect()
frappe.set_user("Administrator")
res = []
def check(n, desc, fn):
    try: ok, detail = fn()
    except Exception as e: ok, detail = False, f"{type(e).__name__}: {str(e)[:110]}"
    frappe.set_user("Administrator")
    res.append(bool(ok)); print(f"{'PASS' if ok else 'FAIL'}  {n}. {desc}  [{detail}]")

real_commit = frappe.db.commit
frappe.db.commit = lambda *a, **k: None
import frappe.email.doctype.notification.notification as notif_mod
notif_mod.enqueue_create_notification = lambda *a, **k: None
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request
frappe.local.request = Request(EnvironBuilder(path="/").get_environ())
from frappe.model.workflow import apply_workflow
from drive.api.files import get_file_content
from hea.overrides.drive_file import remove_or_restore

ROOT = Path(frappe.get_site_path("private/files"))
QA = "Quality Assurance - HEA"
LEVEL = "Scan test level"
def disk(): return {p for p in ROOT.rglob("*")}


def run():
    def user(email, *roles):
        frappe.get_doc({"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0,
                        "roles": [{"role": r} for r in roles]}).insert(ignore_permissions=True)
        return email
    reg = user("t.clerk@test.local", "Registry Staff")
    off = user("t.records@test.local", "Documentation and Registry Officer")
    staff = user("t.staff@test.local", "General Staff")
    norole = user("t.norole@test.local", "Employee")
    frappe.get_doc({"doctype": "Confidentiality Level", "level_name": LEVEL, "rank": 9,
                    "allowed_roles": [{"role": "Documentation and Registry Officer"}]}).insert()
    hea_team = frappe.db.get_value("Drive Team", {"title": "HEA Team"}, "name")
    t = frappe.get_doc("Drive Team", hea_team)
    for u in (reg, off, staff, norole): t.append("users", {"user": u, "access_level": 1})
    t.save(ignore_permissions=True)
    try:
        from hea.registry.drive import sync_team_members
        sync_team_members()
    except ImportError: pass

    def as_(u): frappe.set_user(u)
    def refused(fn):
        try: fn(); return False
        except (frappe.PermissionError, frappe.ValidationError, frappe.DoesNotExistError): return True
    def browser(dt, name): return frappe.get_doc(json.loads(frappe.as_json(frappe.get_doc(dt, name).as_dict())))
    n = [0]
    def upload():
        from io import BytesIO
        from pypdf import PdfWriter
        n[0] += 1
        w = PdfWriter(); w.add_blank_page(500 + n[0], 800); b = BytesIO(); w.write(b)
        return frappe.get_doc({"doctype": "File", "file_name": f"t{n[0]}.pdf", "content": b.getvalue(), "is_private": 1}).insert().file_url
    def file_(title):
        as_(reg)
        return frappe.get_doc({"doctype": "Registry File", "file_subject": "101/4", "file_title": title, "department": QA}).insert().name
    def letter(f, **kw):
        as_(reg)
        d = frappe.get_doc({"doctype": "Correspondence", "direction": "Outgoing", "recipient": "Somebody", "subject": "Scan test",
                            "registry_file": f, "scan": upload(), **kw}).insert()
        return frappe.get_doc("Correspondence", d.name)
    def drive(name): return frappe.db.get_value("Drive File", name, ["name", "title", "parent_entity", "is_active", "team", "owner", "path"], as_dict=True)
    def folder(f): return frappe.db.get_value("Registry File", f, "drive_folder")
    def can(u, name):
        as_(u)
        try: get_file_content(name); return True
        except frappe.PermissionError: return False
    def opens(u, name):
        from hea.registry.drive import open_scan
        as_(u)
        try: return open_scan(name).status_code == 200
        except frappe.PermissionError: return False

    A, Bf = file_("SCAN TEST FILE A"), file_("SCAN TEST FILE B")

    def t1():
        d = letter(A); as_(reg); f = d.drive_file
        r = {"trash": refused(lambda: remove_or_restore(json.dumps([f]))), "rename": refused(lambda: frappe.get_doc("Drive File", f).rename("x.pdf")),
             "delete": refused(lambda: frappe.get_doc("Drive File", f).permanent_delete()), "trash folder": refused(lambda: remove_or_restore(json.dumps([folder(A)])))}
        return all(r.values()), f"undeclared letter: {r}"
    check(1, "An undeclared letter's scan cannot be trashed, renamed or deleted in Drive, even by its uploader", t1)

    def t2():
        d = letter(A); f = d.drive_file
        r = {"no role, Drive": can(norole, f), "staff, Drive": can(staff, f), "staff, letter": opens(staff, f), "clerk": opens(reg, f), "no role, letter": opens(norole, f)}
        return r == {"no role, Drive": False, "staff, Drive": False, "staff, letter": True, "clerk": True, "no role, letter": False}, f"{r}"
    check(2, "Scans open through their letter's permissions; other HEA Team members cannot read them in Drive", t2)

    def t3():
        d = letter(A); old = d.drive_file; as_(reg)
        x = browser("Correspondence", d.name); x.scan = upload(); x.save()
        d = frappe.get_doc("Correspondence", d.name)
        kept = frappe.get_all("File", {"attached_to_name": d.name, "is_private": 1, "file_name": ["like", "Replaced%"]}, pluck="file_name")
        return d.drive_file != old and not drive(old) and drive(d.drive_file) and kept, f"old scan in Drive: {bool(drive(old))}; kept on the letter: {kept}"
    check(3, "Replacing a scan leaves no orphan in Drive; the earlier one stays privately on the letter", t3)

    def t4():
        d = letter(A); as_(reg)
        x = browser("Correspondence", d.name); x.registry_file = Bf; x.save()
        d = frappe.get_doc("Correspondence", d.name); f = drive(d.drive_file)
        return f.parent_entity == folder(Bf) and (ROOT / f.path).exists() and f"Folio {d.folio_number} " in f.title, f"in B's folder: {f.parent_entity == folder(Bf)}; {f.title}"
    check(4, "Moving a letter to another file moves its scan and renames it to the new folio", t4)

    def t5():
        d = letter(A); as_(off)
        from hea.registry.records import delete_record
        delete_record("Correspondence", d.name, "Registered twice by mistake")
        return not drive(d.drive_file), f"scan left in Drive: {bool(drive(d.drive_file))}"
    check(5, "Delete with Reason takes the scan with the letter", t5)

    def t6():
        d = letter(A); old = d.drive_file; as_(off)
        x = browser("Correspondence", d.name); x.confidentiality_level = LEVEL; x.save()
        d = frappe.get_doc("Correspondence", d.name)
        fl = frappe.db.get_value("File", {"file_url": d.scan, "attached_to_name": d.name}, "name")
        as_(staff); blocked = not frappe.has_permission("File", "read", fl) if fl else False
        return not d.drive_file and not drive(old) and fl and blocked, f"private attachment: {bool(fl)}; staff blocked: {blocked}"
    check(6, "Restricting a letter pulls its scan out of Drive into a private attachment", t6)

    def t7():
        f = file_("SCAN TEST FILE C"); d = letter(f); e = letter(f)
        as_(reg); [apply_workflow(frappe.get_doc("Correspondence", e.name), a) for a in ("File", "Close")]
        as_(off); c = browser("Registry File", f); c.confidentiality_level = LEVEL; c.save()
        lv = [frappe.db.get_value("Correspondence", x.name, ["confidentiality_level", "drive_file"]) for x in (d, e)]
        as_(staff); hidden = not frappe.has_permission("Correspondence", "read", d.name)
        as_(off); apply_workflow(frappe.get_doc("Correspondence", d.name), "File")
        return lv == [(LEVEL, None)] * 2 and hidden, f"levels {[l[0] for l in lv]}; hidden from staff: {hidden}; work continues"
    check(7, "Making a file Confidential covers the letters already on it, declared or not, and doesn't block their work", t7)

    def t8():
        old_file = file_("SCAN TEST CASH BOOK"); d = letter(old_file); as_(reg)
        x = browser("Correspondence", d.name); x.registry_file = Bf; x.save()
        d = frappe.get_doc("Correspondence", d.name)
        # a scan left behind in the old folder, as before this fix
        stray = letter(old_file); frappe.db.set_value("Correspondence", stray.name, "registry_file", Bf)
        from hea.registry.doctype.disposal_record.disposal_record import carry_out
        as_("Administrator")
        dsp = frappe.get_doc({"doctype": "Disposal Record", "action": "Destroy", "files": [{"registry_file": old_file}]}).insert()
        carry_out(old_file, frappe._dict(name=dsp.name, action="Destroy", approved_by="Administrator"))
        a, b = drive(d.drive_file), drive(stray.drive_file)
        return bool(a) and bool(b) and b.parent_entity == folder(Bf), f"moved letter's scan kept: {bool(a)}; misplaced scan rescued: {bool(b)}"
    check(8, "Destroying a file never destroys the scan of a letter that is on another file", t8)

    def t9():
        d = letter(A); as_(reg)
        share = refused(lambda: frappe.get_doc("Drive File", d.drive_file).share(user="", read=1))
        fshare = refused(lambda: frappe.get_doc("Drive File", folder(A)).share(user="", read=1))
        return share and fshare and not can("Guest", d.drive_file), f"scan refused: {share}; folder refused: {fshare}"
    check(9, "A registry scan or folder cannot be shared from Drive, by public link or otherwise", t9)

    def t10():
        letter(A)
        from drive.utils import create_drive_file
        fo = folder(A); team = drive(fo).team; as_(reg)
        direct = refused(lambda: create_drive_file(team, "stray.pdf", fo, "application/pdf", lambda e: "x/stray.pdf", 1))
        return direct, f"direct upload refused: {direct}"
    check(10, "Nothing can be put in a registry folder in Drive except by registering a letter", t10)

    def t11():
        from hea.registry.drive import registry_team
        d = letter(A); team = registry_team()
        members = set(frappe.get_all("Drive Team Member", {"parent": team}, pluck="user"))
        first = reg in members and off in members and staff not in members
        as_("Administrator"); frappe.get_doc("User", reg).remove_roles("Registry Staff")
        from hea.registry.drive import sync_team_members
        sync_team_members()
        after = reg in set(frappe.get_all("Drive Team Member", {"parent": team}, pluck="user"))
        return first and not after and drive(d.drive_file).owner == "Administrator", f"registry in, staff out: {first}; removed on losing the role: {not after}"
    check(11, "The Registry Drive team holds only registry role holders; scans are owned by the system", t11)

before = disk()
try:
    run()
finally:
    frappe.set_user("Administrator"); frappe.db.rollback(); frappe.db.commit = real_commit
    from hea.registry.confidentiality import clear_cache
    clear_cache()
    lost = before - disk()
    for p in sorted(disk() - before, reverse=True): p.unlink() if p.is_file() else p.rmdir()
print("ALL PASS" if all(res) and len(res) == 11 else f"{res.count(False)} FAILED of {len(res)}")
print("after rollback: test files", frappe.db.count("Registry File", {"file_title": ["like", "SCAN TEST%"]}), "| disk lost:", [str(p) for p in lost])
frappe.destroy()
