frappe.ui.form.on("Disposal Record", {
	refresh(frm) {
		const draft = !frm.doc.workflow_state || ["Draft", "Rejected"].includes(frm.doc.workflow_state);
		if (draft && frappe.user.has_role("Documentation and Registry Officer")) {
			frm.add_custom_button(__("Get Files Due"), () => {
				if (!frm.doc.action) return frappe.msgprint(__("Choose the action first."));
				frappe.xcall("hea.registry.retention.due_files", { action: frm.doc.action }).then((files) => {
					const have = new Set((frm.doc.files || []).map((r) => r.registry_file));
					let added = 0;
					(files || []).forEach((f) => { if (!have.has(f.name)) { frm.add_child("files", { registry_file: f.name }); added++; } });
					frm.refresh_field("files");
					frappe.show_alert({ message: added ? __("{0} files added", [added]) : __("No more files are due for this action"), indicator: added ? "green" : "orange" });
				});
			});
		}
		if (frm.doc.action === "Transfer to National Archives" && !frm.is_new()) {
			frm.add_custom_button(__("Transfer List"), () =>
				frappe.set_route("query-report", "Archives Transfer List", { disposal_record: frm.doc.name }));
		}
		const intro = {
			Draft: __("Add the files with Get Files Due, save, then Actions → Propose."),
			Proposed: __("Waiting for approval. The approver can add remarks, save, then Approve or Reject."),
			Approved: __("Approved. Carry out the action, write How It Was Done, save, then Actions → Carry Out."),
			Rejected: __("Rejected: see the approver's remarks. Revise the list, then propose it again."),
			"Carried Out": __("Carried out. The files’ index entries show the outcome."),
		}[frm.doc.workflow_state];
		if (intro && !frm.is_new()) frm.set_intro(intro, frm.doc.workflow_state === "Rejected" ? "orange" : "blue");
	},
});
