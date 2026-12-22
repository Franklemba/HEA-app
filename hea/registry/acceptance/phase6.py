"""Phase 6 acceptance: retention, disposal and archival transfer. Rolled back; files written to disk are removed."""
import json
from io import BytesIO
from pathlib import Path

import frappe
from frappe.utils import add_days, add_years, getdate, nowdate

frappe.init(site="dev.local", sites_path="."); frappe.connect()
frappe.set_user("Administrator")
res = []
def check(n, desc, ok, detail=""):
    res.append(bool(ok)); print(f"{'PASS' if ok else 'FAIL'}  {n}. {desc}  {detail}")

real_commit = frappe.db.commit
frappe.db.commit = lambda *a, **k: None
import frappe.email.doctype.notification.notification as notif_mod
notif_mod.enqueue_create_notification = lambda *a, **k: None
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request
frappe.local.request = Request(EnvironBuilder(path="/").get_environ())
from frappe.model.workflow import apply_workflow
TEAM, SUBJECT = "lsblg32uos", "101/4"
cleanup = []


def run():
    def user(email, *roles):
        frappe.get_doc({"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0,
                        "roles": [{"role": r} for r in roles]}).insert(ignore_permissions=True)
        return email
    off = user("t.records@test.local", "Documentation and Registry Officer")
    staff = user("t.registry@test.local", "Registry Staff")
    dg = user("t.dg@test.local", "Management and Authorised Auditors")
    both = user("t.both@test.local", "Documentation and Registry Officer", "Management and Authorised Auditors")
    frappe.db.set_single_value("Registry Settings", "drive_team", TEAM)
    frappe.clear_document_cache("Registry Settings", "Registry Settings")
    team = frappe.get_doc("Drive Team", TEAM); team.append("users", {"user": staff, "access_level": 1}); team.save(ignore_permissions=True)
    for cat, years, action in (("Board Minutes (test)", 0, "Keep Permanently"), ("Correspondence Files (test)", 5, "Transfer to National Archives")):
        frappe.get_doc({"doctype": "Retention Schedule", "category": cat, "retention_years": years, "final_action": action}).insert()

    def refused(fn):
        try: fn(); return False
        except (frappe.ValidationError, frappe.PermissionError): return True

    def closed_file(title, category, years_ago, officer=None, with_letter=False):
        frappe.set_user(staff)
        f = frappe.get_doc({"doctype": "Registry File", "file_subject": SUBJECT, "file_title": title, "retention_category": category,
                            "officer": officer}).insert()
        if with_letter:
            from pypdf import PdfWriter
            w = PdfWriter(); w.add_blank_page(595, 842); b = BytesIO(); w.write(b)
            fl = frappe.get_doc({"doctype": "File", "file_name": "voucher.pdf", "content": b.getvalue(), "is_private": 1}).insert()
            cleanup.append(Path(fl.get_full_path()))
            c = frappe.get_doc({"doctype": "Correspondence", "direction": "Outgoing", "recipient": "Supplier", "subject": "Payment advice",
                                "registry_file": f.name, "scan": fl.file_url}).insert()
            for p in frappe.get_all("Drive File", {"name": frappe.db.get_value("Correspondence", c.name, "drive_file")}, pluck="path"):
                cleanup.append(Path(frappe.get_site_path("private/files", p)))
            apply_workflow(frappe.get_doc("Correspondence", c.name), "File")
            apply_workflow(frappe.get_doc("Correspondence", c.name), "Close")
        frappe.get_doc("Registry File", f.name).close_file("Year ended")
        frappe.db.set_value("Registry File", f.name, "closed_on", add_years(getdate(nowdate()), -years_ago) if years_ago is not None else None)
        from hea.registry.retention import refresh
        refresh(f.name)
        return f.name

    # 1. Due after its period, not before
    already = set(frappe.get_all("Registry File", {"disposal_due": ["is", "set"]}, pluck="name"))
    old = closed_file("TEST CASH BOOK 2014", "Cash Books and Ledgers", 11, with_letter=True)
    young = closed_file("TEST CASH BOOK 2018", "Cash Books and Ledgers", 7)
    frappe.set_user("Administrator")
    from hea.registry.retention import review_due_files
    newly = review_due_files()
    from hea.registry.report.files_due_for_disposal.files_due_for_disposal import execute as due_report
    listed = [r.name for r in due_report({})[1]]
    o = frappe.db.get_value("Registry File", old, ["disposal_due", "disposal_status"], as_dict=True)
    y = frappe.db.get_value("Registry File", young, ["disposal_due", "disposal_status"], as_dict=True)
    check(1, "File closed 11 years ago under a 10-year category is due; one with 3 years left is not; files without a category never listed",
          old in newly and old in listed and young not in listed and set(listed) <= {old} | already and o.disposal_status == "Due for Review" and not y.disposal_status
          and getdate(y.disposal_due) == add_years(getdate(nowdate()), 3), f"[{old} due {o.disposal_due}; {young} due {y.disposal_due}]")

    # 2. Pension records count from the officer leaving service
    emp = frappe.get_all("Employee", {"status": "Active"}, pluck="name", limit=1)[0]
    left = add_years(getdate(nowdate()), -2)
    frappe.db.set_value("Employee", emp, "relieving_date", left)
    pension = closed_file("TEST PENSION RECORD", "Pension Records (Staff)", 30, officer=emp)
    p = frappe.db.get_value("Registry File", pension, ["retention_starts", "disposal_due", "disposal_status"], as_dict=True)
    check(2, "A pension record's date is counted from the officer's leaving date, not the file's closure",
          getdate(p.retention_starts) == left and getdate(p.disposal_due) == add_years(left, 60) and not p.disposal_status,
          f"[left {left} → due {p.disposal_due}; file closed 30 years ago]")

    # 3. Proposed, approved by the right role, carried out; tombstone kept
    frappe.set_user(off)
    dr = frappe.get_doc({"doctype": "Disposal Record", "action": "Destroy", "files": [{"registry_file": old}]}).insert()
    apply_workflow(frappe.get_doc("Disposal Record", dr.name), "Propose")
    proposed = frappe.db.get_value("Registry File", old, "disposal_status") == "Proposed"
    off_cannot_approve = refused(lambda: apply_workflow(frappe.get_doc("Disposal Record", dr.name), "Approve"))
    frappe.set_user(staff); staff_cannot = refused(lambda: apply_workflow(frappe.get_doc("Disposal Record", dr.name), "Approve"))
    frappe.set_user(dg); apply_workflow(frappe.get_doc("Disposal Record", dr.name), "Approve")
    frappe.set_user(off)
    no_method = refused(lambda: apply_workflow(frappe.get_doc("Disposal Record", dr.name), "Carry Out"))
    d = frappe.get_doc("Disposal Record", dr.name); d.method = "Shredded on site by Registry, witnessed by Internal Audit."; d.save()
    apply_workflow(frappe.get_doc("Disposal Record", dr.name), "Carry Out")
    d = frappe.get_doc("Disposal Record", dr.name)
    tomb = frappe.db.get_value("Registry File", old, ["disposal_status", "disposal_record", "file_title", "closed_on", "drive_folder"], as_dict=True)
    letters_left = frappe.db.count("Correspondence", {"registry_file": old})
    logged = frappe.get_all("Registry Deletion Log", {"reason": ["like", f"%{dr.name}%"]}, pluck="deleted_name")
    frappe.set_user(staff)
    locked = refused(lambda: (lambda f: (setattr(f, "physical_location", "Shelf 9"), f.save()))(frappe.get_doc("Registry File", old)))
    check(3, "Proposed by the Officer, approved by Management (not the Officer or Registry), carried out; the file keeps a tombstone entry",
          proposed and off_cannot_approve and staff_cannot and no_method and d.docstatus == 1 and d.approved_by == dg
          and tomb.disposal_status == "Disposed" and tomb.disposal_record == dr.name and tomb.file_title and not tomb.drive_folder
          and letters_left == 0 and logged and locked,
          f"[{dr.name}: {d.files[0].outcome}; deletion log {logged}]")

    # 4. Nothing is carried out without approval
    due2 = closed_file("TEST RECEIPTS 2012", "Receipts", 13)
    frappe.set_user(off)
    dr2 = frappe.get_doc({"doctype": "Disposal Record", "action": "Destroy", "files": [{"registry_file": due2}], "method": "x"}).insert()
    apply_workflow(frappe.get_doc("Disposal Record", dr2.name), "Propose")
    no_jump = refused(lambda: apply_workflow(frappe.get_doc("Disposal Record", dr2.name), "Carry Out"))
    no_submit = refused(lambda: frappe.get_doc("Disposal Record", dr2.name).submit())
    frappe.set_user(dg)
    no_reason = refused(lambda: apply_workflow(frappe.get_doc("Disposal Record", dr2.name), "Reject"))
    r = frappe.get_doc("Disposal Record", dr2.name); r.approver_remarks = "Wait for the audit to finish."; r.save()
    apply_workflow(frappe.get_doc("Disposal Record", dr2.name), "Reject")
    back = frappe.db.get_value("Registry File", due2, "disposal_status")
    # someone holding both roles cannot approve their own proposal
    due3 = closed_file("TEST RECEIPTS 2011", "Receipts", 14)
    frappe.set_user(both)
    dr3 = frappe.get_doc({"doctype": "Disposal Record", "action": "Destroy", "files": [{"registry_file": due3}]}).insert()
    apply_workflow(frappe.get_doc("Disposal Record", dr3.name), "Propose")
    self_approve = refused(lambda: apply_workflow(frappe.get_doc("Disposal Record", dr3.name), "Approve"))
    young_refused = refused(lambda: frappe.get_doc({"doctype": "Disposal Record", "action": "Destroy",
        "files": [{"registry_file": young}]}).insert() and apply_workflow(frappe.get_all("Disposal Record", {"docstatus": 0}, pluck="name", order_by="creation desc")[0] and frappe.get_doc("Disposal Record", frappe.get_all("Disposal Record", {"docstatus": 0}, pluck="name", order_by="creation desc")[0]), "Propose"))
    check(4, "A disposal cannot be carried out without approval; rejection needs a reason; no one approves their own; a file not yet due cannot be proposed",
          no_jump and no_submit and no_reason and back == "Due for Review" and self_approve and young_refused
          and frappe.db.get_value("Registry File", due2, "disposal_status") != "Disposed")

    # 5. Transfer to the National Archives with its transfer list
    tr = closed_file("TEST GENERAL FILE 2015", "Correspondence Files (test)", 6)
    frappe.set_user(off)
    dt = frappe.get_doc({"doctype": "Disposal Record", "action": "Transfer to National Archives", "files": [{"registry_file": tr}]}).insert()
    wrong_action = refused(lambda: (lambda x: apply_workflow(x, "Propose"))(frappe.get_doc({"doctype": "Disposal Record", "action": "Destroy",
        "files": [{"registry_file": tr}]}).insert()))
    apply_workflow(frappe.get_doc("Disposal Record", dt.name), "Propose")
    frappe.set_user(dg); apply_workflow(frappe.get_doc("Disposal Record", dt.name), "Approve")
    frappe.set_user(off)
    x = frappe.get_doc("Disposal Record", dt.name); x.method = "Delivered to the National Archives, Lusaka."; x.archives_reference = "NAZ/2026/114"; x.save()
    apply_workflow(frappe.get_doc("Disposal Record", dt.name), "Carry Out")
    from hea.registry.report.archives_transfer_list.archives_transfer_list import execute as transfer_list
    cols, rows, msg = transfer_list({"disposal_record": dt.name})
    check(5, "A transfer to the National Archives is approved, carried out and produces the transfer list (a destroy action is refused for a transfer category)",
          wrong_action and frappe.db.get_value("Registry File", tr, "disposal_status") == "Transferred" and rows and rows[0]["registry_file"] == tr
          and "NAZ/2026/114" in msg, f"[{msg}]")

    # 6. Permanent files never appear
    perm = closed_file("TEST BOARD MINUTES 1995", "Board Minutes (test)", 30)
    frappe.set_user("Administrator"); review_due_files()
    listed = [r.name for r in due_report({"as_at": add_years(getdate(nowdate()), 100)})[1]]
    frappe.set_user(off)
    perm_refused = refused(lambda: (lambda x: apply_workflow(x, "Propose"))(frappe.get_doc({"doctype": "Disposal Record", "action": "Destroy",
        "files": [{"registry_file": perm}]}).insert()))
    check(6, "A permanent file never appears on the review list, even 100 years ahead, and cannot be proposed",
          perm not in listed and frappe.db.get_value("Registry File", perm, "disposal_status") == "Retained Permanently" and perm_refused)

try:
    run()
finally:
    frappe.set_user("Administrator")
    frappe.db.rollback()
    frappe.db.commit = real_commit
    for p in cleanup: p.unlink(missing_ok=True)
    root = Path(frappe.get_site_path("private/files", "Administrator (Administrator)", "Registry Files"))
    for d in sorted(root.glob("**/*"), reverse=True) + [root]:
        if d.is_dir() and not any(d.iterdir()): d.rmdir()
print("ALL PASS" if all(res) and len(res) == 6 else f"{res.count(False)} FAILED of {len(res)}")
print("after rollback: disposal records", frappe.db.count("Disposal Record"), "| categories", frappe.db.count("Retention Schedule"),
      "| leftovers", [str(p) for p in cleanup if p.exists()])
frappe.destroy()
