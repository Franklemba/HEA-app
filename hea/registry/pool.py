"""Correspondence Pool: items awaiting the logged-in user's workflow action right now."""

import frappe
from frappe import _
from frappe.utils import date_diff, getdate

STAGE_ORDER = (
	"Registered",
	"Assigned to Department",
	"Assigned to Officer",
	"Action Taken",
	"Under Review",
	"Approved",
	"Filed",
)


class _DocProxy(frappe._dict):
	"""Lightweight dict wrapper exposing as_dict() for Frappe's workflow condition evaluator."""

	def as_dict(self):
		return self


@frappe.whitelist()
def get_my_correspondence_pool():
	"""Return active Correspondence records the current user can transition right now, grouped by stage."""
	user = frappe.session.user
	if not user or user == "Guest":
		return {"total": 0, "items": [], "counts": []}

	from frappe.model.workflow import get_workflow, is_transition_condition_satisfied

	try:
		workflow = get_workflow("Correspondence")
	except Exception:
		return {"total": 0, "items": [], "counts": []}

	roles = set(frappe.get_roles(user))
	by_state = {}
	for t in workflow.transitions:
		if t.allowed in roles:
			by_state.setdefault(t.state, []).append(t)

	if not by_state:
		return {"total": 0, "items": [], "counts": []}

	# Registry-held stages leave current_holder empty; routed stages set current_holder to the actor.
	rows = frappe.get_list(
		"Correspondence",
		filters=[
			["docstatus", "=", 0],
			["workflow_state", "in", list(by_state.keys())],
		],
		or_filters=[
			["current_holder", "=", user],
			["current_holder", "is", "not set"],
		],
		fields=[
			"name",
			"subject",
			"direction",
			"workflow_state",
			"current_holder",
			"department",
			"department_head",
			"assigned_officer",
			"sender",
			"recipient",
			"urgency",
			"register_date",
			"due_date",
			"modified",
			"modified_by",
			"send_back_reason",
			"escalation_level",
			"registry_file",
			"folio_number",
			"docstatus",
			"owner",
		],
		limit_page_length=0,
	)

	if not rows:
		return {"total": 0, "items": [], "counts": []}

	urgency_colours = {
		u.name: u.colour
		for u in frappe.get_all("Correspondence Urgency", ["name", "colour"])
		if u.colour
	}
	today = getdate()
	items = []

	for row in rows:
		proxy = _DocProxy(row)
		actions = []
		for t in by_state.get(row.workflow_state, ()):
			if not t.allow_self_approval and row.modified_by == user:
				continue
			if is_transition_condition_satisfied(t, proxy):
				if t.action not in actions:
					actions.append(t.action)
		if not actions:
			continue

		is_outgoing = row.direction == "Outgoing"
		due_date = row.due_date if not is_outgoing else None
		days_overdue = max(date_diff(today, due_date), 0) if due_date else 0
		days_until_due = date_diff(due_date, today) if due_date else None
		days_waiting = max(date_diff(today, getdate(row.modified)), 0)

		if row.direction == "Incoming":
			party = row.sender
		elif row.direction == "Outgoing":
			party = row.recipient
		else:
			party = " → ".join(p for p in (row.sender, row.recipient) if p)

		items.append({
			"name": row.name,
			"subject": row.subject,
			"direction": row.direction,
			"state": row.workflow_state,
			"actions": actions,
			"next_action": " / ".join(actions),
			"party": party,
			"department": row.department,
			"urgency": row.urgency,
			"urgency_colour": urgency_colours.get(row.urgency),
			"due_date": str(due_date) if due_date else None,
			"days_overdue": days_overdue,
			"days_until_due": days_until_due,
			"days_waiting": days_waiting,
			"waiting_since": str(row.modified),
			"send_back_reason": row.send_back_reason if row.workflow_state == "Assigned to Officer" else None,
			"escalation_level": row.escalation_level,
			"registry_file": row.registry_file,
			"folio_number": row.folio_number,
		})

	items.sort(key=lambda i: (
		-i["days_overdue"],
		i["days_until_due"] if i["days_until_due"] is not None else 999999,
		-i["days_waiting"],
		i["waiting_since"],
	))

	stage_rank = {s: idx for idx, s in enumerate(STAGE_ORDER)}
	state_counts = {}
	for i in items:
		state_counts[i["state"]] = state_counts.get(i["state"], 0) + 1

	counts = [
		{"state": st, "label": _(st), "count": cnt}
		for st, cnt in sorted(state_counts.items(), key=lambda kv: (stage_rank.get(kv[0], 999), kv[0]))
	]

	return {
		"total": len(items),
		"items": items,
		"counts": counts,
	}


BLOCK_NAME = "Correspondence Pool"

BLOCK_HTML = """<!-- Correspondence Awaiting My Action -->
<div class="card corr-pool" id="corrPool">
  <div class="card-header corr-pool-head">
    <div class="corr-pool-heading">
      <span class="corr-pool-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="18" height="18"><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M9 11l3 3L22 4M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/></svg>
      </span>
      <div>
        <h2>Correspondence Awaiting My Action <span class="corr-count-badge" id="corrPoolCount">0</span></h2>
        <div class="corr-pool-sub" id="corrPoolSub">Correspondence items waiting for your action</div>
      </div>
    </div>
    <div class="corr-pool-tools">
      <span id="corrPoolUpdated"></span>
      <button type="button" class="corr-pool-refresh" id="corrPoolRefresh" title="Reload correspondence pool">
        <svg class="corr-pool-refresh-icon" viewBox="0 0 24 24" width="13" height="13" aria-hidden="true">
          <path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"
                d="M21 12a9 9 0 1 1-2.64-6.36M21 4v5h-5"/>
        </svg>
        Refresh
      </button>
    </div>
  </div>
  <div class="corr-pool-body" id="corrPoolBody"></div>
</div>"""

BLOCK_STYLE = """.corr-pool[hidden] { display: none !important; }

.card.corr-pool {
  border: 1px solid #1d4f91;
  border-radius: 10px;
  overflow: hidden;
  box-shadow: 0 10px 28px rgba(29, 79, 145, 0.14);
  margin-bottom: 4px;
  background: #fff;
}

.corr-pool .corr-pool-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: linear-gradient(135deg, #1d4f91 0%, #163d70 100%);
  border-bottom: none;
  padding: 14px 20px;
  gap: 12px;
}

.corr-pool-heading {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.corr-pool-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  flex-shrink: 0;
  border-radius: 9px;
  background: rgba(255, 255, 255, 0.15);
  color: #fff;
}

.corr-pool .corr-pool-head h2 {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  color: #fff;
}

.corr-pool .corr-pool-head .corr-count-badge {
  display: inline-block;
  min-width: 22px;
  margin-left: 6px;
  padding: 1px 8px;
  border-radius: 10px;
  background: #fff;
  color: #b23a48;
  font-size: 12px;
  font-weight: 700;
  text-align: center;
  vertical-align: middle;
}

.corr-pool .corr-pool-head .corr-count-badge.is-zero {
  background: rgba(255, 255, 255, 0.2);
  color: #fff;
}

.corr-pool-sub {
  margin-top: 2px;
  font-size: 11px;
  color: rgba(255, 255, 255, 0.78);
}

.corr-pool-sub.has-late {
  display: inline-block;
  margin-top: 4px;
  padding: 1px 8px;
  border-radius: 10px;
  background: #b23a48;
  color: #fff;
  font-weight: 600;
}

.corr-pool-tools {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}

.corr-pool .corr-pool-tools #corrPoolUpdated {
  font-size: 11px;
  color: rgba(255, 255, 255, 0.75);
}

.corr-pool-refresh {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font: inherit;
  font-size: 11px;
  font-weight: 600;
  color: #fff;
  background: rgba(255, 255, 255, 0.14);
  border: 1px solid rgba(255, 255, 255, 0.35);
  border-radius: 6px;
  padding: 4px 10px;
  cursor: pointer;
}

.corr-pool-refresh:hover { background: rgba(255, 255, 255, 0.24); }
.corr-pool-refresh:disabled { opacity: 0.6; cursor: default; }
.corr-pool-refresh.spinning .corr-pool-refresh-icon { animation: corr-spin 0.8s linear infinite; }
@keyframes corr-spin { to { transform: rotate(360deg); } }

.corr-pool-body {
  max-height: 340px;
  overflow-y: auto;
  background: #f7f9fd;
}

.corr-pool-group-head {
  position: sticky;
  top: 0;
  z-index: 1;
  display: flex;
  justify-content: space-between;
  padding: 7px 20px;
  background: #e5effa;
  border-bottom: 1px solid #d3e1f3;
  font-size: 10px;
  font-weight: 700;
  color: #1d4f91;
  text-transform: uppercase;
  letter-spacing: 0.6px;
}

.corr-pool-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.corr-pool-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 11px 20px;
  background: #fff;
  border-left: 4px solid #1d4f91;
  border-bottom: 1px solid #e9eef6;
  cursor: pointer;
  transition: background 0.12s ease;
}

.corr-pool-row:hover { background: #eef4fc; }
.corr-pool-row.warn { border-left-color: #c96c00; }
.corr-pool-row.late { border-left-color: #b23a48; }

.corr-pool-main { min-width: 0; flex: 1; }

.corr-pool-title {
  font-size: 13px;
  font-weight: 600;
  color: #1f272e;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.corr-pool-meta {
  margin-top: 2px;
  font-size: 12px;
  color: #6b7280;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.corr-pool-action {
  font-weight: 600;
  color: #1d4f91;
}

.corr-pool-sentback {
  display: inline-block;
  margin-top: 4px;
  padding: 1px 7px;
  border-radius: 4px;
  background: #fff3e4;
  color: #c96c00;
  font-size: 11px;
  font-weight: 600;
}

.corr-pool-right {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 4px;
  flex-shrink: 0;
}

.corr-pool-urgency {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11px;
  font-weight: 600;
  color: #344054;
}

.corr-pool-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  display: inline-block;
}

.corr-pool-age {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 10px;
  font-size: 11px;
  background: #eef2f7;
  color: #475467;
}

.corr-pool-age.warn { background: #fff3e4; color: #c96c00; font-weight: 600; }
.corr-pool-age.late { background: #fdebec; color: #b23a48; font-weight: 600; }

.corr-empty-state {
  padding: 18px 20px;
  font-size: 13px;
  color: #6b7280;
}

@media (max-width: 600px) {
  .corr-pool .corr-pool-head { flex-wrap: wrap; gap: 8px; }
  .corr-pool .corr-pool-tools { width: 100%; justify-content: flex-start; }
  .corr-pool-row { flex-direction: column; align-items: flex-start; }
  .corr-pool-right { flex-direction: row; align-items: center; }
}"""

BLOCK_SCRIPT = """const POOL_METHOD = "hea.registry.pool.get_my_correspondence_pool";
const REFRESH_MS = 60000;

const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
const poolBox = root_element.querySelector("#corrPool");
const poolBody = root_element.querySelector("#corrPoolBody");
const poolBtn = root_element.querySelector("#corrPoolRefresh");
const poolCount = root_element.querySelector("#corrPoolCount");
const poolSub = root_element.querySelector("#corrPoolSub");
const poolUpdated = root_element.querySelector("#corrPoolUpdated");
const host = root_element.host || null;

let poolItems = [];
let poolLoading = false;
let poolTimer = null;

function rowUrgencyClass(item) {
  if (item.days_overdue > 0) return "late";
  if (item.send_back_reason) return "warn";
  if (item.days_until_due !== null && item.days_until_due <= 1) return "warn";
  if ((item.days_waiting || 0) >= 7) return "late";
  if ((item.days_waiting || 0) >= 3) return "warn";
  return "";
}

function dueBadgeText(item) {
  if (item.days_overdue > 0) {
    return item.days_overdue === 1 ? "1d overdue" : `${item.days_overdue}d overdue`;
  }
  if (item.days_until_due === 0) return "Due today";
  if (item.days_until_due === 1) return "Due tomorrow";
  if (item.days_until_due !== null && item.days_until_due > 1) return `Due in ${item.days_until_due}d`;
  const d = item.days_waiting || 0;
  return d <= 0 ? "Today" : d === 1 ? "1 day ago" : `${d} days ago`;
}

function loadPool() {
  if (poolLoading) return;
  poolLoading = true;
  poolBtn.disabled = true;
  poolBtn.classList.add("spinning");

  frappe.call({
    method: POOL_METHOD,
    callback: (r) => renderPool(r.message || { total: 0, items: [], counts: [] }),
    error: () => {
      poolCount.textContent = "!";
      poolCount.classList.remove("is-zero");
      poolBody.innerHTML = `<div class="corr-empty-state">Could not load your correspondence pool. Click Refresh to try again.<\\/div>`;
    },
    always: () => {
      poolLoading = false;
      poolBtn.disabled = false;
      poolBtn.classList.remove("spinning");
      poolUpdated.textContent = new Date().toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
    },
  });
}

function renderPool(data) {
  poolItems = data.items || [];
  if (!data.total) {
    poolCount.textContent = "0";
    poolCount.classList.add("is-zero");
    poolSub.textContent = "Correspondence items waiting for your action";
    poolSub.classList.remove("has-late");
    poolBody.innerHTML = `<div class="corr-empty-state">No correspondence awaiting your action.<\\/div>`;
    return;
  }
  poolCount.textContent = data.total;
  poolCount.classList.remove("is-zero");

  const overdue = poolItems.filter((i) => (i.days_overdue || 0) > 0).length;
  const sentBack = poolItems.filter((i) => i.send_back_reason).length;
  if (overdue || sentBack) {
    const parts = [];
    if (overdue) parts.push(`${overdue} overdue`);
    if (sentBack) parts.push(`${sentBack} sent back`);
    poolSub.textContent = parts.join(" · ");
    poolSub.classList.add("has-late");
  } else {
    poolSub.textContent = "Correspondence items waiting for your action";
    poolSub.classList.remove("has-late");
  }

  poolBody.innerHTML = (data.counts || []).map((c) => {
    const rows = poolItems
      .map((i, idx) => ({ i, idx }))
      .filter(({ i }) => i.state === c.state)
      .map(({ i, idx }) => {
        const cls = rowUrgencyClass(i);
        const meta = [i.direction, i.party, i.department].filter(Boolean).map(esc).join(" &middot; ");
        const action = i.next_action ? `<span class="corr-pool-action">Next: ${esc(i.next_action)}<\\/span>` : "";
        const sb = i.send_back_reason
          ? `<div class="corr-pool-sentback">Sent back: ${esc(i.send_back_reason)}<\\/div>`
          : "";
        const urg = i.urgency
          ? `<div class="corr-pool-urgency">${i.urgency_colour ? `<span class="corr-pool-dot" style="background:${esc(i.urgency_colour)}"><\\/span>` : ""}${esc(i.urgency)}<\\/div>`
          : "";
        return `
          <li class="corr-pool-row ${cls}" data-idx="${idx}">
            <div class="corr-pool-main">
              <div class="corr-pool-title">${esc(i.name)}${i.subject ? ` &middot; ${esc(i.subject)}` : ""}<\\/div>
              <div class="corr-pool-meta">${meta}${meta && action ? " &middot; " : ""}${action}<\\/div>
              ${sb}
            <\\/div>
            <div class="corr-pool-right">
              ${urg}
              <div class="corr-pool-age ${cls}">${esc(dueBadgeText(i))}<\\/div>
            <\\/div>
          <\\/li>`;
      }).join("");
    return `
      <div class="corr-pool-group">
        <div class="corr-pool-group-head"><span>${esc(c.label)}<\\/span><span>${c.count}<\\/span><\\/div>
        <ul class="corr-pool-list">${rows}<\\/ul>
      <\\/div>`;
  }).join("");
}

poolBtn.addEventListener("click", loadPool);

poolBody.addEventListener("click", (e) => {
  const row = e.target.closest(".corr-pool-row");
  if (!row) return;
  const item = poolItems[Number(row.dataset.idx)];
  if (item) frappe.set_route("Form", "Correspondence", item.name);
});

const alive = () => !host || host.isConnected;

const onVisible = () => {
  if (!alive()) return stopPool();
  if (!document.hidden) loadPool();
};
const onRoute = () => {
  if (!alive()) return stopPool();
  const route = frappe.get_route() || [];
  if (route[0] === "Workspaces" || route[0] === "registry") setTimeout(loadPool, 300);
};
function stopPool() {
  if (poolTimer) clearInterval(poolTimer);
  document.removeEventListener("visibilitychange", onVisible);
  if (frappe.router && frappe.router.off) frappe.router.off("change", onRoute);
}

if (REFRESH_MS > 0) {
  poolTimer = setInterval(() => {
    if (!alive()) return stopPool();
    if (!document.hidden) loadPool();
  }, REFRESH_MS);
}
document.addEventListener("visibilitychange", onVisible);
if (frappe.router && frappe.router.on) frappe.router.on("change", onRoute);

loadPool();"""


def ensure_correspondence_pool():
	"""Create or update the Correspondence Pool Custom HTML Block used on the Registry workspace."""
	if not frappe.db.exists("DocType", "Custom HTML Block"):
		return
	if frappe.db.exists("Custom HTML Block", BLOCK_NAME):
		doc = frappe.get_doc("Custom HTML Block", BLOCK_NAME)
		if doc.html == BLOCK_HTML and doc.style == BLOCK_STYLE and doc.script == BLOCK_SCRIPT and not doc.private:
			return
		doc.update({"html": BLOCK_HTML, "style": BLOCK_STYLE, "script": BLOCK_SCRIPT, "private": 0})
		doc.save(ignore_permissions=True)
	else:
		doc = frappe.get_doc({
			"doctype": "Custom HTML Block",
			"private": 0,
			"html": BLOCK_HTML,
			"style": BLOCK_STYLE,
			"script": BLOCK_SCRIPT,
		})
		doc.insert(ignore_permissions=True, set_name=BLOCK_NAME)
