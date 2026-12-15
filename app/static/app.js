const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (x) => (x == null ? "" : `$${Number(x).toFixed(2)}`);
let current = null;

// In the public demo, your tickets live in a private help desk tied to this browser tab.
const SESSION_KEY = "ticketpilot-session";
function sessionId() {
  let sid = sessionStorage.getItem(SESSION_KEY);
  if (!sid) {
    const bytes = crypto.getRandomValues(new Uint8Array(24));
    sid = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
    sessionStorage.setItem(SESSION_KEY, sid);
  }
  return sid;
}
const safeUrl = (u) => (typeof u === "string" && /^https:\/\//.test(u) ? u : null);

// When the server has API_TOKEN set, ask for the token once and remember it in this browser.
const TOKEN_KEY = "ticketpilot-token";
async function api(path, opts = {}) {
  const headers = { "Content-Type": "application/json", "X-TicketPilot-Session": sessionId() };
  const token = localStorage.getItem(TOKEN_KEY);
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(path, { headers, ...opts });
  if (res.status === 401) {
    const entered = prompt("This TicketPilot needs an API token:");
    if (entered) { localStorage.setItem(TOKEN_KEY, entered.trim()); return api(path, opts); }
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail ? JSON.stringify(data.detail) : res.statusText);
  return data;
}

async function loadSidebar() {
  const health = await api("/api/health");
  $("#provider").textContent = `LLM provider: ${health.llm_provider}`;
  if (health.demo_mode) {
    $("#demo-note").hidden = false;
    $("#demo-note").textContent = `Live demo with an offline model, no API key. Your tickets and the refunds you approve are simulated, private to this browser tab and deleted after ${health.demo_session_minutes} minutes.`;
  }
  const project = safeUrl(health.project_url), author = safeUrl(health.author_url);
  const links = [];
  if (project) links.push(`<a href="${esc(project)}" target="_blank" rel="noopener">Source code on GitHub</a>`);
  if (health.author_name) {
    links.push(author ? `Built by <a href="${esc(author)}" target="_blank" rel="noopener">${esc(health.author_name)}</a>` : `Built by ${esc(health.author_name)}`);
  }
  $("#links").innerHTML = links.map((l) => `<div>${l}</div>`).join("");
  const samples = await api("/api/samples");
  $("#samples").innerHTML = samples.map((s, i) =>
    `<button data-i="${i}">${esc(s.label)}<small>${esc(s.email)}</small></button>`).join("");
  $("#samples").querySelectorAll("button").forEach((b) => b.onclick = () => {
    const s = samples[b.dataset.i];
    submit({ email: s.email, subject: s.subject, body: s.body });
  });
  await loadTickets();
}

async function loadTickets() {
  const list = await api("/api/tickets");
  $("#tickets").innerHTML = list.length ? list.map((t) =>
    `<li data-id="${esc(t.ticket_id)}" class="${t.ticket_id === current ? "active" : ""}"><span>${esc(t.subject)}</span><span class="pill ${esc(t.status)}">${esc(t.status.replace("_", " "))}</span></li>`
  ).join("") : `<li class="muted">None yet</li>`;
  $("#tickets").querySelectorAll("li[data-id]").forEach((li) => li.onclick = () => show(li.dataset.id));
}

async function submit(ticket) {
  $("#main").innerHTML = `<div class="spinner">The agent is working on the ticket...</div>`;
  try {
    const t = await api("/api/tickets", { method: "POST", body: JSON.stringify(ticket) });
    render(t);
  } catch (e) {
    $("#main").innerHTML = `<div class="card"><div class="flag">${esc(e.message)}</div></div>`;
  }
  loadTickets();
}

async function show(id) { render(await api(`/api/tickets/${id}`)); loadTickets(); }

function render(t) {
  current = t.ticket_id;
  const tr = t.triage, p = t.proposal, o = t.outcome;
  const steps = t.steps.map((s) => `
    <div class="step"><code><span class="tool">${esc(s.tool)}</span>(${esc(JSON.stringify(s.args))})</code>
    <pre>${esc(JSON.stringify(s.result, null, 1))}</pre></div>`).join("");
  const facts = [["Action", p.action], ["Order", p.order_id], ["Amount", money(p.amount)], ["Team", p.team]]
    .filter(([, v]) => v).map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("");
  const reviewing = t.status === "awaiting_review";

  let html = `
  <div class="card"><div class="head"><div>
      <h1>${esc(t.ticket.subject)}</h1>
      <div class="muted">${esc(t.ticket_id)} &middot; ${esc(t.ticket.email)}</div></div>
      <span class="pill ${esc(t.status)}">${esc(t.status.replace("_", " "))}</span></div>
    <div class="quote">${esc(t.ticket.body)}</div></div>

  <div class="card"><h3><span class="n">1</span> Triage and plan</h3>
    <span class="pill">${esc(tr.category)}</span><span class="pill ${esc(tr.priority)}">${esc(tr.priority)}</span>
    <p>${esc(tr.summary)}</p><ol class="plan">${tr.plan.map((s) => `<li>${esc(s)}</li>`).join("")}</ol></div>

  <div class="card"><h3><span class="n">2</span> Investigation: ${t.steps.length} tool calls</h3>${steps}</div>

  <div class="card ${reviewing ? "review" : ""}"><h3><span class="n">3</span> Proposed resolution</h3>
    <dl class="kv">${facts}</dl>
    <p class="muted">${esc(p.rationale)}</p>
    ${p.flags.map((f) => `<div class="flag">Policy check: ${esc(f)}</div>`).join("")}
    ${reviewing ? p.review_reasons.map((r) => `<div class="reason">Needs approval: ${esc(r)}</div>`).join("") : ""}
    ${reviewing
      ? `<textarea id="reply" rows="8">${esc(p.reply)}</textarea>
         <div class="actions"><button class="primary" id="approve">Approve and send</button>
         <button class="reject" id="reject">Reject, hand to a human</button></div>`
      : `<div class="quote">${esc(p.reply)}</div>`}
  </div>`;

  if (o) {
    const result = o.action_result ? `<dl class="kv">${Object.entries(o.action_result).map(([k, v]) => `<dt>${esc(k.replace("_", " "))}</dt><dd>${esc(k === "amount" ? money(v) : v)}</dd>`).join("")}</dl>` : "";
    const msg = o.status === "resolved"
      ? (t.review ? "Approved by a human. " : "No approval needed: the reply alone solves it. ") + "Reply sent to the customer (simulated)."
      : o.status === "rejected" ? "Rejected by the reviewer. Nothing was changed or sent; the ticket goes to a human agent."
      : `Action failed: ${esc(o.error)}`;
    html += `<div class="card outcome ${esc(o.status)}"><h3><span class="n">4</span> Outcome</h3><p>${msg}</p>${result}</div>`;
  }
  $("#main").innerHTML = html;
  if (reviewing) {
    const decide = async (approved) => {
      document.querySelectorAll(".actions button").forEach((b) => (b.disabled = true));
      const reply = $("#reply").value;
      render(await api(`/api/tickets/${t.ticket_id}/review`, { method: "POST", body: JSON.stringify({ approved, reply: reply !== p.reply ? reply : null }) }));
      loadTickets();
    };
    $("#approve").onclick = () => decide(true);
    $("#reject").onclick = () => decide(false);
  }
}

$("#form").onsubmit = (e) => {
  e.preventDefault();
  submit({ email: $("#email").value, subject: $("#subject").value, body: $("#body").value });
};
loadSidebar();
