import frappe


def execute():
	"""Flag the Test Lab's subjects, which the lab first found by name (a rename in the tree hid them from its reset)."""
	frappe.db.sql("""update `tabFile Subject` set is_lab = 1 where description like 'Test Lab only%%'""")
