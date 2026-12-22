"""The PDF button, on a server that cannot reach its own public address.

The PDF tool runs on the server and fetches the site's stylesheet from the site's address. Where the network does not let
the server call its own public address, every PDF waits and fails with a TimeoutError. With pdf_host_name in the site's
config (for example http://127.0.0.1:8001) the stylesheet comes from there instead. Without it, nothing changes.
"""

import frappe
from frappe.utils.print_format import download_pdf as frappe_download_pdf


@frappe.whitelist(allow_guest=True)  # as in Frappe, which checks the print permission itself
def download_pdf(doctype, name, format=None, doc=None, no_letterhead=0, language=None, letterhead=None, pdf_generator=None):
	conf = frappe.local.conf
	public = conf.host_name
	if conf.pdf_host_name:
		conf.host_name = conf.pdf_host_name
	try:
		return frappe_download_pdf(doctype, name, format=format, doc=doc, no_letterhead=no_letterhead, language=language,
			letterhead=letterhead, pdf_generator=pdf_generator)
	finally:
		conf.host_name = public
