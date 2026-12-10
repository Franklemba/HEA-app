# Copyright (c) 2026, Higher Education Authority and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class RetentionSchedule(Document):
	def validate(self):
		if self.final_action != "Keep Permanently" and not self.retention_years:
			frappe.throw(_("Give the number of years to keep these records."))

	def on_update(self):
		# Files of this category take the new period at once.
		if self.has_value_changed("retention_years") or self.has_value_changed("trigger") or self.has_value_changed("final_action"):
			from hea.registry.retention import recompute_category
			recompute_category(self.name)
