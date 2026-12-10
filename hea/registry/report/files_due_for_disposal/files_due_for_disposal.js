frappe.query_reports["Files Due for Disposal"] = {
	filters: [
		{ fieldname: "as_at", label: __("Due By"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "final_action", label: __("At the End"), fieldtype: "Select", options: "\nDestroy\nTransfer to National Archives" },
		{ fieldname: "retention_category", label: __("Category"), fieldtype: "Link", options: "Retention Schedule" },
		{ fieldname: "department", label: __("Department"), fieldtype: "Link", options: "Department" },
	],
};
