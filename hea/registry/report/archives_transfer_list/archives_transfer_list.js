frappe.query_reports["Archives Transfer List"] = {
	filters: [
		{ fieldname: "disposal_record", label: __("Disposal Record"), fieldtype: "Link", options: "Disposal Record", reqd: 1,
			get_query: () => ({ filters: { action: "Transfer to National Archives" } }) },
	],
};
