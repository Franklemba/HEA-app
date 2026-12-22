"""Leave allowance: paid once a year through payroll to employees proceeding on annual leave
of not less than 22 working days.

The grade rates (Employee Grade > Leave Allowance (Net)) are NET, i.e. what the employee must
receive, so the allowance is grossed up for the PAYE and NAPSA it attracts on top of the
employee's regular pay for that month.
"""

import frappe
from frappe import _
from frappe.utils import add_months, flt, fmt_money, get_first_day, get_last_day, getdate
from hrms.payroll.doctype.salary_slip.salary_slip import _safe_eval, calculate_tax_by_tax_slab
from hrms.payroll.doctype.salary_structure.salary_structure import make_salary_slip

LEAVE_TYPE = "Annual Leave"
MIN_WORKING_DAYS = 22
COMPONENT = "Leave Allowance"


def on_leave_application_submit(doc, method=None):
	if doc.leave_type != LEAVE_TYPE or doc.status != "Approved" or flt(doc.total_leave_days) < MIN_WORKING_DAYS:
		return

	grade = frappe.db.get_value("Employee", doc.employee, "grade")
	net = flt(frappe.db.get_value("Employee Grade", grade, "custom_leave_allowance_net")) if grade else 0
	if not net:
		return

	if already_paid(doc.employee, getdate(doc.from_date).year):
		frappe.msgprint(
			_("Leave Allowance was not added: {0} has already received it for {1}.").format(
				doc.employee_name, getdate(doc.from_date).year
			)
		)
		return

	payroll_date = next_unpaid_payroll_date(doc.employee, doc.from_date)
	gross = gross_up(doc.employee, payroll_date, net)

	additional_salary = frappe.get_doc(
		{
			"doctype": "Additional Salary",
			"employee": doc.employee,
			"company": doc.company,
			"salary_component": COMPONENT,
			"amount": gross,
			"payroll_date": payroll_date,
			"overwrite_salary_structure_amount": 1,
			"ref_doctype": doc.doctype,
			"ref_docname": doc.name,
		}
	)
	additional_salary.insert(ignore_permissions=True)
	additional_salary.submit()

	frappe.msgprint(
		_("Leave Allowance of {0} (net {1}) added to the {2} payroll.").format(
			fmt_money(gross, currency="ZMW"),
			fmt_money(net, currency="ZMW"),
			getdate(payroll_date).strftime("%B %Y"),
		)
	)


def on_leave_application_cancel(doc, method=None):
	for name in frappe.get_all(
		"Additional Salary",
		{"ref_doctype": doc.doctype, "ref_docname": doc.name, "salary_component": COMPONENT, "docstatus": 1},
		pluck="name",
	):
		additional_salary = frappe.get_doc("Additional Salary", name)
		if is_paid(additional_salary):
			frappe.msgprint(
				_("Leave Allowance {0} has already been paid and was not reversed.").format(name)
			)
			continue
		additional_salary.cancel()


def already_paid(employee, year):
	"""One leave allowance per calendar year of leave."""
	return frappe.db.sql(
		"""select 1 from `tabAdditional Salary` a
		join `tabLeave Application` l on l.name = a.ref_docname and a.ref_doctype = 'Leave Application'
		where a.employee = %s and a.salary_component = %s and a.docstatus = 1 and year(l.from_date) = %s
		limit 1""",
		(employee, COMPONENT, year),
	)


def is_paid(additional_salary):
	return frappe.db.exists(
		"Salary Slip",
		{
			"employee": additional_salary.employee,
			"docstatus": 1,
			"start_date": ["<=", additional_salary.payroll_date],
			"end_date": [">=", additional_salary.payroll_date],
		},
	)


def next_unpaid_payroll_date(employee, from_date):
	"""The month the leave starts, or the next month whose payroll has not been run yet."""
	date = get_first_day(from_date)
	while frappe.db.exists(
		"Salary Slip",
		{"employee": employee, "docstatus": 1, "start_date": ["<=", date], "end_date": [">=", date]},
	):
		date = add_months(date, 1)
	return date


def gross_up(employee, payroll_date, net):
	"""Gross amount that leaves `net` in the employee's hands after the extra PAYE and NAPSA."""
	assignment = frappe.get_last_doc(
		"Salary Structure Assignment",
		{"employee": employee, "docstatus": 1, "from_date": ["<=", payroll_date]},
		order_by="from_date desc",
	)
	slip = make_salary_slip(
		assignment.salary_structure, employee=employee, posting_date=get_last_day(payroll_date), ignore_permissions=True
	)
	slip.start_date, slip.end_date = get_first_day(payroll_date), get_last_day(payroll_date)
	slip.payroll_frequency = "Monthly"
	slip.process_salary_structure()
	slip.calculate_net_pay()

	structure = frappe.get_cached_doc("Salary Structure", assignment.salary_structure)
	tax_slab = frappe.get_cached_doc("Income Tax Slab", assignment.income_tax_slab) if assignment.income_tax_slab else None

	def deductions(gross_pay):
		local = dict(slip.data, gross_pay=gross_pay)
		total = calculate_tax_by_tax_slab(gross_pay, tax_slab, slip.whitelisted_globals, dict(local))[0] if tax_slab else 0
		for row in structure.deductions:
			if row.statistical_component or not row.amount_based_on_formula or not row.formula:
				continue
			if row.condition and not _safe_eval(row.condition, slip.whitelisted_globals, local):
				continue
			total += flt(_safe_eval(row.formula, slip.whitelisted_globals, local))
		return total

	base_gross, base_deductions = slip.gross_pay, deductions(slip.gross_pay)

	def take_home(extra):
		return extra - (deductions(base_gross + extra) - base_deductions)

	low, high = net, net * 3
	for _i in range(60):
		mid = (low + high) / 2
		if take_home(mid) < net:
			low = mid
		else:
			high = mid
	return flt(high, 2)
