'use strict';

const API = '';
const API_KEY = 'dev-secret-key';
const HEADERS = { 'Content-Type': 'application/json', 'X-API-Key': API_KEY };

let _tickets = [];
let _selectedId = null;
let _filter = 'all';
let _ws = null;

// ---------------------------------------------------------------------------
// WebSocket
// ---------------------------------------------------------------------------

function connectWs() {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  _ws = new WebSocket(`${proto}://${location.host}/ws`);

  _ws.onopen = () => {
    setWsStatus(true);
    loadTickets();
  };
  _ws.onmessage = (ev) => {
    try {
      const msg = JSON.parse(ev.data);
      if (msg.type === 'ticket_created' || msg.type === 'ticket_updated') {
        loadTickets();
        if (_selectedId === msg.ticket_id) {
          loadTicket(_selectedId);
        }
      }
    } catch {}
  };
  _ws.onclose = () => {
    setWsStatus(false);
    setTimeout(connectWs, 3000);
  };
  _ws.onerror = () => setWsStatus(false);
}

function setWsStatus(ok) {
  const el = document.getElementById('wsStatus');
  el.textContent = ok ? '● Connected' : '● Disconnected';
  el.className = 'ws-status ' + (ok ? 'connected' : 'disconnected');
}

// ---------------------------------------------------------------------------
// Data loading
// ---------------------------------------------------------------------------

async function loadTickets() {
  try {
    const r = await fetch(`${API}/api/tickets?limit=100`);
    _tickets = await r.json();
    renderTicketList();
    if (_selectedId) {
      const t = _tickets.find(t => t.id === _selectedId);
      if (t) renderTicketDetail(t);
    }
  } catch (e) {
    console.error('loadTickets error', e);
  }
}

async function loadTicket(id) {
  try {
    const r = await fetch(`${API}/api/tickets/${id}`);
    const t = await r.json();
    renderTicketDetail(t);
    renderHitl(t);
    // Update in local list
    const idx = _tickets.findIndex(x => x.id === id);
    if (idx >= 0) { _tickets[idx] = t; renderTicketList(); }
  } catch (e) { console.error('loadTicket error', e); }
}

// ---------------------------------------------------------------------------
// Render: Ticket list
// ---------------------------------------------------------------------------

function setFilter(f, el) {
  _filter = f;
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  el.classList.add('active');
  renderTicketList();
}

function renderTicketList() {
  const el = document.getElementById('ticketList');
  let filtered = _tickets;
  if (_filter !== 'all') filtered = _tickets.filter(t => t.status === _filter);
  if (!filtered.length) {
    el.innerHTML = '<div class="empty-state">No tickets.</div>';
    return;
  }
  el.innerHTML = filtered.map(t => {
    const pClass = t.priority ? `badge-${t.priority.toLowerCase()}` : 'badge-none';
    const pLabel = t.priority || '—';
    const dotClass = `dot-${t.status.replace(' ', '.')}`;
    const selected = t.id === _selectedId ? ' selected' : '';
    return `
    <div class="ticket-card${selected}" onclick="selectTicket(${t.id})">
      <div class="ticket-card-top">
        <span class="ticket-id">#${t.id} · ${t.source}</span>
        <span class="priority-badge ${pClass}">${pLabel}</span>
      </div>
      <div class="ticket-msg">${escHtml(t.message)}</div>
      <div class="ticket-meta">
        <span><span class="status-dot ${dotClass}"></span><span class="status-label">${t.status}</span></span>
        ${t.customer_name ? `<span class="source-tag">${escHtml(t.customer_name)}</span>` : '<span class="source-tag">Anon</span>'}
      </div>
    </div>`;
  }).join('');
}

// ---------------------------------------------------------------------------
// Render: Ticket detail
// ---------------------------------------------------------------------------

function selectTicket(id) {
  _selectedId = id;
  renderTicketList();
  const t = _tickets.find(x => x.id === id);
  if (t) {
    renderTicketDetail(t);
    renderHitl(t);
    updatePipelineViz(t);
  }
}

function renderTicketDetail(t) {
  const el = document.getElementById('ticketDetail');
  const conf = t.confidence_score;
  const confPct = conf !== null && conf !== undefined ? Math.round(conf * 100) : null;
  const barClass = conf >= 0.7 ? 'bar-high' : conf >= 0.4 ? 'bar-medium' : 'bar-low';

  el.innerHTML = `
    <div class="detail-section">
      <div class="detail-label">Customer Message</div>
      <div class="detail-value">${escHtml(t.message)}</div>
    </div>
    <div class="detail-grid">
      <div class="detail-chip">
        <div class="detail-label">Status</div>
        <div class="detail-value">${t.status}</div>
      </div>
      <div class="detail-chip">
        <div class="detail-label">Priority</div>
        <div class="detail-value">${t.priority || '—'}</div>
      </div>
      <div class="detail-chip">
        <div class="detail-label">Source</div>
        <div class="detail-value">${t.source}</div>
      </div>
      <div class="detail-chip">
        <div class="detail-label">Customer</div>
        <div class="detail-value">${t.customer_name ? escHtml(t.customer_name) : 'Anonymous'}</div>
      </div>
    </div>
    ${t.customer_tier ? `<div class="detail-section">
      <div class="detail-label">Customer Tier</div>
      <div class="detail-value">${t.customer_tier}</div>
    </div>` : ''}
    ${confPct !== null ? `
    <div class="detail-section">
      <div class="detail-label">AI Confidence</div>
      <div class="confidence-bar-wrap">
        <div class="detail-value">${confPct}%</div>
        <div class="confidence-bar-track">
          <div class="confidence-bar-fill ${barClass}" style="width:${confPct}%"></div>
        </div>
      </div>
    </div>` : ''}
    ${t.draft_response ? `<div class="detail-section">
      <div class="detail-label">AI Draft Response</div>
      <div class="detail-value">${escHtml(t.draft_response)}</div>
    </div>` : ''}
    <div class="detail-section">
      <div class="detail-label">Ticket ID / Timestamps</div>
      <div class="detail-value" style="font-size:11px;color:var(--text-muted)">
        #${t.id} · Created: ${fmtDate(t.created_at)} · Updated: ${fmtDate(t.updated_at)}
      </div>
    </div>`;
}

// ---------------------------------------------------------------------------
// Render: HITL Panel
// ---------------------------------------------------------------------------

function renderHitl(t) {
  const el = document.getElementById('hitlContent');
  const isPending = t.status === 'Pending Review';

  if (!isPending) {
    el.innerHTML = `<div class="empty-state">${
      t.status === 'Resolved' ? '✓ Ticket resolved.' : 'Not in review queue.'
    }</div>`;
    return;
  }

  el.innerHTML = `
    <div class="hitl-section">
      <div class="hitl-label">Customer Message</div>
      <div class="hitl-message-box">${escHtml(t.message)}</div>
    </div>
    <div class="hitl-section">
      <div class="hitl-label">AI Draft (editable)</div>
      <textarea class="hitl-draft-area" id="hitlDraft">${escHtml(t.draft_response || '')}</textarea>
    </div>
    <div class="hitl-section">
      <div class="hitl-label">Actions</div>
      <div class="hitl-actions">
        <button class="btn btn-success btn-full" onclick="hitlApprove(${t.id})">✓ Approve &amp; Send Draft</button>
        <button class="btn btn-warning btn-full" onclick="hitlEdit(${t.id})">✏️ Edit &amp; Send</button>
        <div style="border-top:1px solid var(--glass-border);padding-top:10px">
          <div class="hitl-label" style="margin-bottom:8px">Custom rejection message</div>
          <input class="reject-input" id="hitlRejectMsg" placeholder="Type custom message…" />
          <button class="btn btn-danger btn-full" style="margin-top:8px" onclick="hitlReject(${t.id})">✗ Reject &amp; Send Custom</button>
        </div>
      </div>
    </div>`;
}

// ---------------------------------------------------------------------------
// Pipeline visualization
// ---------------------------------------------------------------------------

const NODES = ['pn-ingest','pn-classify','pn-retrieve','pn-draft','pn-send'];

function clearPipeline() {
  NODES.forEach(id => {
    const el = document.getElementById(id);
    if (el) el.className = 'p-node';
  });
}

function updatePipelineViz(t) {
  clearPipeline();
  const s = t.status;
  const p = t.priority;

  if (s === 'New') {
    // Still processing
    setNode('pn-ingest', 'state-active');
    return;
  }
  // Ingest always done
  setNode('pn-ingest', 'state-done-auto');

  if (!p) return; // classifier not done yet
  setNode('pn-classify', p === 'Escalated' ? 'state-escalated' : 'state-done-auto');
  setNode('pn-retrieve', 'state-done-auto');
  setNode('pn-draft', 'state-done-auto');

  if (s === 'Pending Review') {
    setNode('pn-send', 'state-hitl');
  } else if (s === 'Resolved') {
    setNode('pn-send', 'state-done-auto');
  }
}

function setNode(id, cls) {
  const el = document.getElementById(id);
  if (el) el.className = `p-node ${cls}`;
}

// ---------------------------------------------------------------------------
// HITL actions
// ---------------------------------------------------------------------------

async function hitlApprove(id) {
  try {
    await fetch(`${API}/api/tickets/${id}/approve`, { method: 'POST', headers: HEADERS });
    toast('Draft sent and ticket resolved.', 'success');
    loadTicket(id);
  } catch { toast('Action failed.', 'error'); }
}

async function hitlEdit(id) {
  const draft = document.getElementById('hitlDraft')?.value?.trim();
  if (!draft) { toast('Draft cannot be empty.', 'error'); return; }
  try {
    await fetch(`${API}/api/tickets/${id}/edit`, {
      method: 'POST',
      headers: HEADERS,
      body: JSON.stringify({ draft }),
    });
    toast('Edited draft sent.', 'success');
    loadTicket(id);
  } catch { toast('Action failed.', 'error'); }
}

async function hitlReject(id) {
  const msg = document.getElementById('hitlRejectMsg')?.value?.trim();
  if (!msg) { toast('Rejection message required.', 'error'); return; }
  try {
    await fetch(`${API}/api/tickets/${id}/reject`, {
      method: 'POST',
      headers: HEADERS,
      body: JSON.stringify({ message: msg }),
    });
    toast('Custom response sent.', 'success');
    loadTicket(id);
  } catch { toast('Action failed.', 'error'); }
}

// ---------------------------------------------------------------------------
// Ingest modal
// ---------------------------------------------------------------------------

function openIngestModal() {
  document.getElementById('ingestModal').classList.add('open');
}
function closeIngestModal(e) {
  if (e && e.target !== document.getElementById('ingestModal')) return;
  document.getElementById('ingestModal').classList.remove('open');
}
async function submitIngest() {
  const message = document.getElementById('ingestMessage').value.trim();
  const source = document.getElementById('ingestSource').value;
  const cidVal = document.getElementById('ingestCustomerId').value.trim();
  const customer_id = cidVal ? parseInt(cidVal) : null;

  if (!message) { toast('Message is required.', 'error'); return; }

  try {
    const r = await fetch(`${API}/api/tickets`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message, source, customer_id }),
    });
    const t = await r.json();
    toast(`Ticket #${t.id} submitted.`, 'success');
    document.getElementById('ingestMessage').value = '';
    document.getElementById('ingestCustomerId').value = '';
    document.getElementById('ingestModal').classList.remove('open');
    loadTickets();
  } catch { toast('Ingest failed.', 'error'); }
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function escHtml(s) {
  return String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

function fmtDate(iso) {
  if (!iso) return '—';
  return new Date(iso).toLocaleString();
}

let _toastTimer = null;
function toast(msg, type = 'info') {
  const existing = document.querySelector('.toast');
  if (existing) existing.remove();
  clearTimeout(_toastTimer);
  const el = document.createElement('div');
  el.className = `toast toast-${type}`;
  el.textContent = msg;
  document.body.appendChild(el);
  _toastTimer = setTimeout(() => el.remove(), 3500);
}

// ---------------------------------------------------------------------------
// Init
// ---------------------------------------------------------------------------

document.addEventListener('DOMContentLoaded', () => {
  connectWs();
  // Fallback polling every 10s if WS disconnected
  setInterval(() => {
    if (!_ws || _ws.readyState !== WebSocket.OPEN) loadTickets();
  }, 10000);
});
