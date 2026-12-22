// The Registry Test Lab screen: set up lab users and files, move the lab clock, test retention, reset.
const LAB = "hea.registry.lab";
const DEMO = "hea.registry.lab_demo";

frappe.ui.form.on("Registry Lab", {
	refresh(frm) {
		frm.get_field("intro").$wrapper.html(`
			<div class="text-muted" style="max-width:780px">
				<p>${__("The lab adds eight sample users (one per registry role, ending in @hea-lab.test) and a lab subject with sample files. Real files and correspondence are never touched.")}</p>
				<p>${__("To act as a lab user: log in as Administrator, open the user (Settings → User), and choose <b>Impersonate</b>. Log out to come back as Administrator.")}</p>
			</div>`);
		load_status(frm);
		frm.add_custom_button(__("Set Up Lab"), () => run(frm, "setup_lab", {}, __("Lab is ready")));
		frm.add_custom_button(__("Apply Cast"), () => {
			if (frm.is_dirty()) return frappe.msgprint(__("Save the cast first."));
			frappe.confirm(__("Give each person in the cast their registry role, and make the two heads and the Director General the department heads and escalation contact in Registry Settings?"),
				() => run(frm, "apply_cast", {}, __("Cast applied")));
		});
		frm.add_custom_button(__("Load Demo Data"), () =>
			frappe.confirm(__("Clear the lab and fill it with two weeks of sample registry work (letters at every stage, paper files out and overdue, a confidential case, and retention files)? Takes about a minute."),
				() => run(frm, "load_demo", {}, __("Demo data loaded"), DEMO)));
		frm.add_custom_button(__("Fast-Forward and Run Morning Jobs"), () =>
			run(frm, "fast_forward", { days: frm.doc.days || 0 }, __("Morning jobs run")).then((r) => {
				if (!r) return;
				const lines = [
					__("Correspondence escalated: {0}", [(r.escalated || []).join(", ") || __("none")]),
					__("Paper files flagged overdue: {0}", [(r.overdue_files || []).join(", ") || __("none")]),
					__("Files flagged for disposal: {0}", [(r.due_for_disposal || []).join(", ") || __("none")]),
					__("Reminders sent: {0}", [(r.reminders || []).join(", ") || __("none")]),
				];
				frm.set_value("last_run", `${frappe.datetime.now_datetime()} (+${frm.doc.days || 0} days)\n${lines.join("\n")}`);
				frappe.msgprint(lines.join("<br>"), __("Morning jobs"));
			}));

		const RET = __("Retention Lab");
		frm.add_custom_button(__("Load Retention Demo"), () =>
			frappe.confirm(__("Create (or reset) the 7 retention test files covering Destroy (with Drive scans), Transfer to National Archives, 1 year away, Officer Leaving Service (pension), and Keep Permanently?"),
				() => run(frm, "load_retention_demo", {}, __("Retention demo ready"), DEMO).then((r) => {
					if (r && r.newly_due) {
						frm.set_value("last_retention_run", `${frappe.datetime.now_datetime()} (Initial setup)\nNewly due: ${r.newly_due.join(", ") || __("none")}`);
					}
				})), RET);
		frm.add_custom_button(__("Fast-Forward Retention (Years)"), () => {
			const years = cint(frm.doc.retention_years || 1);
			run(frm, "fast_forward_retention", { years }, __("Retention clock moved +{0} year(s)", [years])).then((r) => {
				if (!r) return;
				const due = (r.newly_due || []).join(", ") || __("none");
				const msg = __("Fast-forwarded +{0} year(s).<br>Newly due for review: <b>{1}</b>", [years, frappe.utils.escape_html(due)]);
				frm.set_value("last_retention_run", `${frappe.datetime.now_datetime()} (+${years} yr)\nNewly due: ${due}`);
				frappe.msgprint(msg, __("Retention Review"));
			});
		}, RET);
		frm.add_custom_button(__("Open Files Due for Disposal"), () => frappe.set_route("query-report", "Files Due for Disposal"), RET);
		frm.add_custom_button(__("New Disposal Record"), () => frappe.new_doc("Disposal Record"), RET);

		frm.add_custom_button(__("Reset Lab Data"), () =>
			frappe.confirm(__("Delete all lab correspondence, file movements, requests, disposals, scans and logs, and start again with fresh lab files? Lab users stay."),
				() => run(frm, "reset_lab", { remove_users: 0 }, __("Lab data reset")).then(() => run(frm, "setup_lab", {}, __("Lab is ready")))), __("Reset"));
		frm.add_custom_button(__("Remove Lab Completely"), () =>
			frappe.confirm(__("Remove everything the lab made, including the lab users and their Registry Settings rows?"),
				() => run(frm, "reset_lab", { remove_users: 1 }, __("Lab removed"))), __("Reset"));
	},
});

function run(frm, method, args, done, module) {
	return frappe.xcall(`${module || LAB}.${method}`, args, { freeze: true, freeze_message: __("Working…") }).then((r) => {
		frappe.show_alert({ message: done, indicator: "green" });
		load_status(frm);
		return r;
	});
}

function load_status(frm) {
	frappe.xcall(`${LAB}.status`).then((s) => {
		const esc = frappe.utils.escape_html;
		if (!s.ready) {
			frm.get_field("lab_status").$wrapper.html(`<p>${__("The lab is not set up. Click <b>Set Up Lab</b> or <b>Retention Lab → Load Retention Demo</b>.")}</p>`);
			frm.get_field("retention_status").$wrapper.html("");
			return;
		}
		const users = s.users.map((u) => `<tr><td><a href="/app/user/${encodeURIComponent(u.user)}">${esc(u.user)}</a></td><td>${esc(u.name || "")}</td><td>${esc(u.role)}</td></tr>`).join("");
		const files = s.files.map((f) => `<tr><td><a href="/app/registry-file/${encodeURIComponent(f.name)}">${esc(f.name)}</a></td><td>${esc(f.title)}</td></tr>`).join("");
		frm.get_field("lab_status").$wrapper.html(`
			<p><b>${__("Lab users")}</b> ${__("(open one and choose Impersonate)")}</p>
			<table class="table table-bordered table-sm"><thead><tr><th>${__("User")}</th><th>${__("Name")}</th><th>${__("Role")}</th></tr></thead><tbody>${users}</tbody></table>
			<p><b>${__("Lab files")}</b> ${__("under subject")} ${esc(s.subject || "")}</p>
			<table class="table table-bordered table-sm"><tbody>${files}</tbody></table>
			<p class="text-muted">${__("{0} lab correspondence items, {1} file movements so far.", [s.correspondence, s.movements])}</p>`);

		const ret = s.retention || [];
		if (!ret.length) {
			frm.get_field("retention_status").$wrapper.html(
				`<p class="text-muted">${__("No retention demo files loaded yet. Choose <b>Retention Lab → Load Retention Demo</b> to create them.")}</p>`);
			return;
		}
		const when = (d) => (d ? frappe.datetime.str_to_user(d) : "—");
		const badge = (st) => {
			const map = {
				"Due for Review": "orange",
				"Proposed": "blue",
				"Disposed": "red",
				"Transferred": "purple",
				"Retained Permanently": "green",
			};
			const color = map[st] || "gray";
			return `<span class="indicator-pill ${color}">${esc(st || __("Not Due Yet"))}</span>`;
		};
		const rrows = ret.map((r) => `<tr>
			<td><a href="/app/registry-file/${encodeURIComponent(r.name)}">${esc(r.name)}</a><br><small class="text-muted">${esc(r.file_title || "")}</small></td>
			<td>${esc(r.retention_category || "")}</td>
			<td>${esc(r.final_action || "")}</td>
			<td>${when(r.retention_starts)}</td>
			<td>${when(r.disposal_due)}</td>
			<td>${badge(r.disposal_status)}${r.disposal_record ? `<br><small><a href="/app/disposal-record/${encodeURIComponent(r.disposal_record)}">${esc(r.disposal_record)}</a></small>` : ""}</td>
			<td>${r.letter_count} ${__("letters")} / ${r.drive_scan_count} ${__("Drive scans")}${r.drive_folder ? ` (<a href="/drive/folder/${encodeURIComponent(r.drive_folder)}" target="_blank">${__("Open Folder")}</a>)` : ""}</td>
		</tr>`).join("");
		frm.get_field("retention_status").$wrapper.html(`
			<table class="table table-bordered table-sm">
				<thead><tr>
					<th>${__("File")}</th><th>${__("Category")}</th><th>${__("At the End")}</th>
					<th>${__("Clock Starts")}</th><th>${__("Disposal Due")}</th><th>${__("Status")}</th><th>${__("Records & Drive")}</th>
				</tr></thead>
				<tbody>${rrows}</tbody>
			</table>
			<div class="text-muted" style="font-size:12px">
				<b>${__("Client Demo Flow:")}</b>
				1) ${__("Inspect the files above and open a Drive folder to show the archived PDF scan.")}
				2) ${__("Set <b>Years to Fast-Forward Retention</b> = 1 and click <b>Fast-Forward Retention (Years)</b> to watch <i>RECEIPTS 2017</i> cross its 10-year limit and become <b>Due for Review</b>.")}
				3) ${__("Impersonate <b>lab.officer@hea-lab.test</b> → open <b>Disposal Record</b> (Action: <i>Destroy</i>) → click <b>Get Files Due</b> → Save → Actions → <b>Propose</b>.")}
				4) ${__("Impersonate <b>lab.dg@hea-lab.test</b> → open the Disposal Record → Actions → <b>Approve</b> (cannot approve own proposal).") }
				5) ${__("Back as <b>lab.officer@hea-lab.test</b> → enter <i>How It Was Done</i> → Save → Actions → <b>Carry Out</b> → verify the Drive folder & scans are deleted, <a href='/app/registry-deletion-log'>Registry Deletion Log</a> records each letter, and the Registry File stays as a tombstone.")}
				6) ${__("Repeat with Action: <i>Transfer to National Archives</i> for <i>ANNUAL REPORTS 2013</i> and open <a href='/app/query-report/Archives%20Transfer%20List'>Archives Transfer List</a> (Drive scans stay intact).")}
			</div>`);
	});
}
