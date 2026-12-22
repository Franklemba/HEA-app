"""The printed correspondence record: every action, who took it and what they said, up to the current stage.
Rolled back. Pass a path to keep the PDF of the test letter."""
import sys

import frappe

frappe.init(site="dev.local", sites_path="."); frappe.connect(); frappe.set_user("Administrator")
res = []
def check(n, desc, ok, detail=""):
    res.append(bool(ok)); print(f"{'PASS' if ok else 'FAIL'}  {n}. {desc}  [{detail}]")

real_commit = frappe.db.commit
frappe.db.commit = lambda *a, **k: None
import frappe.email.doctype.notification.notification as notif_mod
notif_mod.enqueue_create_notification = lambda *a, **k: None
from frappe.model.workflow import apply_workflow
from hea.registry.printing import PRINT_FORMAT, correspondence_trail

QA, FILE = "Quality Assurance - HEA", "HEA/101/1/2"
ONE, TWO, WHY = "First reply drafted <b>without</b> the fee.", "Reply redrafted.\nFee schedule attached.", "Add the inspection fee."


def run():
    def user(name, *roles):
        return frappe.get_doc({"doctype": "User", "email": f"t.{name.lower()}@test.local", "first_name": name, "last_name": "Tester",
            "send_welcome_email": 0, "roles": [{"role": r} for r in roles]}).insert(ignore_permissions=True).name
    reg, head, off = user("Clerk", "Registry Staff"), user("Head", "Departmental Head"), user("Officer", "General Staff")
    st = frappe.get_single("Registry Settings")
    st.department_heads = [r for r in st.department_heads if r.department != QA]
    st.append("department_heads", {"department": QA, "head": head}); st.save()
    frappe.clear_document_cache("Registry Settings", "Registry Settings")

    def act(u, name, action, values=None):
        frappe.set_user(u)
        if values: frappe.get_doc("Correspondence", name).prepare_action(action, values)
        apply_workflow(frappe.get_doc("Correspondence", name), action)
    def new(**kw):
        frappe.set_user(reg)
        return frappe.get_doc({"doctype": "Correspondence", "subject": "Print test", "registry_file": FILE, "department": QA, **kw}).insert().name

    a = new(direction="Incoming", sender="Test College")
    act(reg, a, "Assign to Department"); act(head, a, "Assign to Officer", {"assigned_officer": off, "due_date": "2027-01-05"})
    act(off, a, "Record Action", {"action_taken": ONE}); act(head, a, "Start Review")
    act(head, a, "Send Back", {"reason": WHY}); act(off, a, "Record Action", {"action_taken": TWO}); act(head, a, "Start Review")
    doc = frappe.get_doc("Correspondence", a); t = correspondence_trail(doc)
    got = [(s.title, s.by.name.split()[0]) for s in t.steps]
    want = [("Registered", "Clerk"), ("Assigned to Department", "Clerk"), ("Assigned to Officer", "Head"), ("Action Taken", "Officer"),
        ("Review Started", "Head"), ("Sent Back", "Head"), ("Action Taken", "Officer"), ("Review Started", "Head")]
    check(1, "Every action is listed in order with the person who took it", got == want, len(got))
    said = [text for s in t.steps for label, text in s.detail if label in ("Response", "Reason")]
    check(2, "The first response still shows after it was replaced, with the send-back reason between them", said == [ONE, WHY, TWO]
        and ("Due", "05 Jan 2027") in t.steps[2].detail, said + t.steps[2].detail)
    check(3, "The stage strip stops at the current stage, and the holder is named", [s.state for s in t.route] ==
        ["done"] * 4 + ["now"] + ["next"] * 3 and t.holder.name.startswith("Head") and t.complete, doc.workflow_state)
    frappe.set_user(off)
    html = frappe.get_print("Correspondence", a, PRINT_FORMAT)
    check(4, "It prints for the officer, with the logo inside; typed text cannot add its own markup",
        "data:image/png;base64," in html and "&lt;b&gt;without" in html and "<b>without" not in html and "Fee schedule attached." in html)
    act(head, a, "Approve"); act(reg, a, "File"); act(reg, a, "Close")
    t = correspondence_trail(frappe.get_doc("Correspondence", a))
    check(5, "A closed letter shows the whole route done", t.complete and {s.state for s in t.route} == {"done"} and len(t.steps) == 11, len(t.steps))
    o = new(direction="Outgoing", recipient="Test College"); act(reg, o, "File"); act(reg, o, "Close")
    t2 = correspondence_trail(frappe.get_doc("Correspondence", o))
    check(6, "An outgoing letter shows its own short route", [s.stage for s in t2.route] == ["Registered", "Filed", "Closed"], [s.title for s in t2.steps])

    frappe.set_user("Administrator")
    from werkzeug.test import EnvironBuilder
    from werkzeug.wrappers import Request
    frappe.local.request = Request(EnvironBuilder(path="/", base_url="http://155.0.21.12:8001/").get_environ())
    from hea.overrides.print_pdf import download_pdf
    public = frappe.local.conf.host_name
    if frappe.local.conf.pdf_host_name:
        download_pdf("Correspondence", a, PRINT_FORMAT)
        pdf = frappe.local.response.filecontent
        from io import BytesIO
        from pypdf import PdfReader
        pages = PdfReader(BytesIO(pdf)).pages
        fonts = {f.get_object()["/BaseFont"].split("+")[-1] for p in pages for f in p["/Resources"]["/Font"].values()}
        check(7, "The PDF button makes the file, in HEA's typeface, and leaves the site address as it was",
            pdf[:4] == b"%PDF" and all("Inter" in f for f in fonts) and frappe.local.conf.host_name == public, f"{len(pages)} page(s); {sorted(fonts)}")
        if len(sys.argv) > 1: open(sys.argv[1], "wb").write(pdf)
    else:
        check(7, "pdf_host_name is set in the site config, so PDFs can be made", False)


import logging
logging.disable(logging.CRITICAL)
try:
    run()
finally:
    frappe.set_user("Administrator"); frappe.db.rollback(); frappe.db.commit = real_commit
print("ALL PASS" if all(res) and len(res) == 7 else f"{res.count(False)} FAILED of {len(res)}")
print("after rollback: test letters", frappe.db.count("Correspondence", {"subject": "Print test"}))
frappe.clear_document_cache("Registry Settings", "Registry Settings")
frappe.destroy()
