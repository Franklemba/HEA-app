"""One sign-in form for everyone: Active Directory first, then the system password.

Staff sign in with their AD username, UPN or email and Windows password. Accounts that are
not in AD (Administrator, consultants) or staff who only have a system password fall back
to Frappe's normal login, which keeps its lockout, 2FA and login-attempt tracking.
"""

import frappe
from frappe.integrations.doctype.ldap_settings.ldap_settings import login as ldap_login
from frappe.rate_limiter import rate_limit


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=10, seconds=60)
def login():
	if frappe.get_cached_doc("LDAP Settings").enabled:
		try:
			ldap_login()
			return
		except Exception:
			# Not an AD user, wrong AD password, no matching system user, or AD unreachable:
			# discard the LDAP error and try the system password instead.
			frappe.clear_messages()
			frappe.local.response.pop("exc_type", None)

	frappe.local.login_manager.login()
