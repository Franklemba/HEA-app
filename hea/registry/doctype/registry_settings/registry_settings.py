# Copyright (c) 2026, Higher Education Authority and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class RegistrySettings(Document):
	def on_update(self):
		from hea.registry.drive import sync_team_members
		sync_team_members()
