const state = {
  token: localStorage.getItem('token') || '',
  user: null,
  lastScan: null,
  lastMovementId: null,
};

function $(id) { return document.getElementById(id); }
function esc(s) { return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }

async function api(path, opts = {}) {
  const headers = { 'Content-Type': 'application/json', ...(opts.headers || {}) };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  const res = await fetch(path, { ...opts, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(data.error || `HTTP ${res.status}`), { data, status: res.status });
  return data;
}

function showMsg(text, type = 'ok') {
  const el = $('actionMsg');
  el.className = `message ${type}`;
  el.textContent = text;
}
function focusScan() { $('scanInput').focus(); selectScan(); }
function selectScan() { const i = $('scanInput'); i.focus(); i.select(); }

function updateAuthUI() {
  const canAct = !!state.user;
  const reason = 'Sign in with a staff PIN first';
  ['issueBtn', 'returnGaugeBtn', 'returnToolBtn', 'toggleReservationFormBtn'].forEach(id => {
    const el = $(id);
    if (!el) return;
    el.disabled = !canAct;
    el.title = canAct ? '' : reason;
  });
}

function applyTheme(theme) {
  const mode = theme === 'dark' ? 'dark' : 'light';
  document.documentElement.dataset.theme = mode;
  try { localStorage.setItem('toolroom-theme', mode); } catch {}
  const btn = $('themeToggleBtn');
  if (btn) {
    const next = mode === 'dark' ? 'light' : 'dark';
    const label = next === 'dark' ? '🌙 Dark' : '☀ Day';
    btn.textContent = label;
    btn.setAttribute('aria-label', `Switch to ${next} mode`);
    btn.title = `Switch to ${next} mode`;
  }
}

function toggleTheme() {
  applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
}

function setUser(user) {
  state.user = user;
  $('userLabel').textContent = user ? `${user.name} (${user.role})` : 'Not signed in';
  $('logoutBtn').style.display = user ? '' : 'none';
  updateAuthUI();
}

async function login() {
  const pin = $('pinInput').value.trim();
  if (!pin) return showMsg('Enter PIN to sign in.', 'warn');
  try {
    const data = await api('/api/login', { method: 'POST', body: JSON.stringify({ pin }) });
    state.token = data.token;
    localStorage.setItem('token', state.token);
    setUser(data.user);
    $('pinInput').value = '';
    showMsg(`Signed in as ${data.user.name} (${data.user.role}).`, 'ok');
    focusScan();
  } catch (e) { showMsg(e.message, 'err'); }
}
async function logout() {
  try { await api('/api/logout', { method: 'POST' }); } catch {}
  state.token = ''; state.user = null; localStorage.removeItem('token');
  setUser(null); showMsg('Signed out.', 'ok'); focusScan();
}
async function loadMe() {
  try { const d = await api('/api/me'); setUser(d.user); $('todayLabel').textContent = d.today || '2026-11-10'; }
  catch { setUser(null); }
}

function calBadge(cal) {
  if (!cal || cal.status === 'NOT_APPLICABLE') return '<span class="badge gray">N/A</span>';
  if (cal.expired) return `<span class="badge red">EXPIRED (${cal.daysUntil}d)</span>`;
  if (cal.dueToday) return '<span class="badge amber">DUE TODAY</span>';
  if (cal.dueSoon) return `<span class="badge amber">DUE IN ${cal.daysUntil}d</span>`;
  return '<span class="badge green">OK</span>';
}

function renderScanResult(data) {
  const el = $('scanResult');
  state.lastScan = data;
  if (data.kind === 'item') {
    const i = data.item;
    if (i.type === 'gauge') $('itemInput').value = i.id; else $('itemInput').value = i.id;
    const extra = i.type === 'gauge'
      ? `Calibration: ${i.calibrated_until} ${calBadge(i.calibration)} | Status: ${i.status}${i.custody ? ` | Out to ${esc(i.custody.operator_name)} (${esc(i.custody.operator_id)})${i.custody.job_id ? ` job ${esc(i.custody.job_id)}` : ' (no job)'}` : ''}`
      : `Stock: ${i.stock_qty} (min ${i.min_qty}) | Out: ${i.toolCustody.map(c=>`${esc(c.operator_name)}:${c.qty_out}`).join(', ') || 'none'}`;
    const resv = (i.reservations||[]).map(r=>`${esc(r.operator_name)} ${esc(r.job_id||'')} ${esc(r.from_ts)}→${esc(r.to_ts)}`).join('; ');
    el.innerHTML = `<strong>${data.kind.toUpperCase()}</strong>: ${esc(i.id)} — ${esc(i.description)} <span class="badge gray">${esc(i.type)}</span><br>${extra}${resv?`<br><span class="badge amber">Reservations:</span> ${resv}`:''}`;
  } else if (data.kind === 'operator') {
    $('operatorInput').value = data.operator.id;
    const warn = data.operator.active ? '<span class="badge green">ACTIVE</span>' : `<span class="badge red">INACTIVE (left ${esc(data.operator.left_at||'?')})</span>`;
    el.innerHTML = `<strong>OPERATOR</strong>: ${esc(data.operator.id)} — ${esc(data.operator.name)} ${warn}`;
  } else if (data.kind === 'job') {
    $('jobInput').value = data.job.id;
    el.innerHTML = `<strong>JOB</strong>: ${esc(data.job.id)} — machine ${esc(data.job.machine)} part ${esc(data.job.part_no)}`;
  } else if (data.kind === 'operator_name_matches') {
    el.innerHTML = `<strong>Name matches</strong> (pick exact badge): ${data.matches.map(m=>`<button class="secondary pickOp" data-badge="${esc(m.id)}">${esc(m.name)} (${esc(m.id)}) ${m.active?'':'INACTIVE'}</button>`).join(' ')}`;
    el.querySelectorAll('.pickOp').forEach(btn => btn.addEventListener('click', () => { $('operatorInput').value = btn.dataset.badge; $('scanInput').value = btn.dataset.badge; showMsg(`Selected operator ${btn.dataset.badge}.`, 'ok'); focusScan(); }));
  } else {
    el.textContent = JSON.stringify(data);
  }
}

async function handleScan() {
  const code = $('scanInput').value.trim();
  if (!code) return;
  try {
    const data = await api('/api/scan', { method: 'POST', body: JSON.stringify({ code }) });
    renderScanResult(data);
    // Smart default: if item scanned and gauge is issued, keep operator from custody visible in message only
    showMsg(`Scanned ${data.kind}: ${code}`, 'ok');
  } catch (e) {
    $('scanResult').innerHTML = `<span class="badge red">NOT FOUND</span> ${esc(e.message)}`;
    showMsg(e.message, 'err');
  } finally {
    selectScan();
  }
}

function nonce() { return `${Date.now()}-${Math.random().toString(36).slice(2,8)}`; }

async function issue() {
  const itemCode = $('itemInput').value.trim();
  const operatorCode = $('operatorInput').value.trim();
  const jobId = $('jobInput').value.trim() || null;
  const notes = $('notesInput').value.trim() || null;
  const qty = Number($('qtyInput').value || 1);
  if (!itemCode || !operatorCode) return showMsg('Need item and operator (scan or type).', 'warn');
  // decide type by last scan or fetch
  let item = state.lastScan?.kind === 'item' && (normalizeClient(state.lastScan.item.id) === normalizeClient(itemCode) || normalizeClient(state.lastScan.item.serial||'') === normalizeClient(itemCode)) ? state.lastScan.item : null;
  if (!item) {
    try { const s = await api('/api/scan', { method:'POST', body: JSON.stringify({code:itemCode}) }); if (s.kind==='item') item=s.item; } catch {}
  }
  if (!item) return showMsg('Scan/resolve item first.', 'err');
  const path = item.type === 'gauge' ? '/api/gauges/issue' : '/api/tools/issue';
  const body = item.type === 'gauge'
    ? { itemCode, operatorCode, jobId, notes, nonce: nonce() }
    : { itemCode, operatorCode, qty, jobId, notes, nonce: nonce() };
  try {
    const d = await api(path, { method: 'POST', body: JSON.stringify(body) });
    state.lastMovementId = d.movementId;
    showMsg(`${d.message}${d.warning ? ' WARNING: '+d.warning : ''} (movement #${d.movementId})`, d.warning ? 'warn' : 'ok');
    await refreshAll();
  } catch (e) {
    const extra = e.data?.conflicts ? `\nConflicts: ${JSON.stringify(e.data.conflicts)}` : '';
    showMsg(`${e.message}${extra}${e.data?.movementId ? ` (blocked movement #${e.data.movementId})` : ''}`, 'err');
    await refreshAll();
  }
  focusScan();
}

function normalizeClient(s){ return String(s||'').trim().toUpperCase().replace(/[^A-Z0-9]/g,''); }

async function returnGauge() {
  const itemCode = $('itemInput').value.trim();
  const condition = $('gaugeCondition').value;
  const notes = $('notesInput').value.trim() || null;
  const jobId = $('jobInput').value.trim() || null;
  if (!itemCode) return showMsg('Scan/type gauge item to return.', 'warn');
  try {
    const d = await api('/api/gauges/return', { method:'POST', body: JSON.stringify({ itemCode, condition, notes, jobId }) });
    state.lastMovementId = d.movementId;
    showMsg(`${d.message} (movement #${d.movementId})`, 'ok');
    await refreshAll();
  } catch (e) { showMsg(e.message + (e.data?.movementId?` (movement #${e.data.movementId})`:''), 'err'); await refreshAll(); }
  focusScan();
}

async function returnTool() {
  const itemCode = $('itemInput').value.trim();
  const operatorCode = $('operatorInput').value.trim();
  const notes = $('notesInput').value.trim() || null;
  const jobId = $('jobInput').value.trim() || null;
  const qtyGood = Number($('qtyGood').value||0);
  const qtyWornScrapped = Number($('qtyWorn').value||0);
  const qtyConsumed = Number($('qtyConsumed').value||0);
  if (!itemCode || !operatorCode) return showMsg('Need item and operator for tool return.', 'warn');
  try {
    const d = await api('/api/tools/return', { method:'POST', body: JSON.stringify({ itemCode, operatorCode, qtyGood, qtyWornScrapped, qtyConsumed, notes, jobId }) });
    state.lastMovementId = d.movementId;
    showMsg(`${d.message} (movement #${d.movementId})`, 'ok');
    await refreshAll();
  } catch (e) { showMsg(e.message + (e.data?.movementId?` (movement #${e.data.movementId})`:''), 'err'); await refreshAll(); }
  focusScan();
}

async function undoMovement(id) {
  const reason = $('notesInput').value.trim() || prompt('Reason for undo (required):');
  if (!reason) return showMsg('Undo reason is required.', 'warn');
  try {
    const d = await api(`/api/movements/${id}/undo`, { method:'POST', body: JSON.stringify({ reason }) });
    state.lastMovementId = d.reversalId;
    showMsg(`${d.message}`, 'ok');
    await refreshAll();
  } catch (e) { showMsg(e.message, 'err'); }
  focusScan();
}

function toggleReservationForm() {
  const form = $('reservationForm');
  const opening = form.classList.contains('hidden');
  form.classList.toggle('hidden', !opening);
  if (opening) {
    if (!$('resFromInput').value) $('resFromInput').value = '2026-11-11T06:00:00+05:30';
    if (!$('resToInput').value) $('resToInput').value = '2026-11-11T14:00:00+05:30';
    $('resItemInput').focus();
  } else {
    focusScan();
  }
}

async function createReservation() {
  const body = {
    itemCode: $('resItemInput').value.trim(),
    operatorCode: $('resOperatorInput').value.trim(),
    jobId: $('resJobInput').value.trim() || null,
    fromTs: $('resFromInput').value.trim(),
    toTs: $('resToInput').value.trim(),
    notes: $('resNotesInput').value.trim() || null,
  };
  if (!body.itemCode || !body.operatorCode || !body.fromTs || !body.toTs) {
    return showMsg('Reservation needs gauge, badge, from and to times.', 'warn');
  }
  try {
    const d = await api('/api/reservations', { method:'POST', body: JSON.stringify(body) });
    showMsg(`${d.message} (reservation #${d.reservationId})`, 'ok');
    $('reservationForm').classList.add('hidden');
    ['resItemInput','resOperatorInput','resJobInput','resNotesInput'].forEach(id => $(id).value = '');
    await refreshAll();
  } catch (e) {
    const extra = e.data?.conflicts ? `\nConflicts: ${JSON.stringify(e.data.conflicts)}` : '';
    showMsg(e.message + extra, 'err');
  }
  focusScan();
}

async function cancelReservation(id) {
  const reason = prompt('Reason for cancelling this reservation (required):');
  if (!reason) return showMsg('Cancel reason is required.', 'warn');
  try {
    const d = await api(`/api/reservations/${id}/cancel`, { method:'POST', body: JSON.stringify({ reason }) });
    showMsg(d.message, 'ok');
    await refreshAll();
  } catch (e) { showMsg(e.message, 'err'); }
  focusScan();
}

async function verifyAudit(silent = false) {
  const pill = $('auditStatus');
  try {
    const d = await api('/api/audit/verify');
    const el = $('auditVerifyResult');
    el.className = `verify-result ${d.ok ? 'ok-text' : 'err-text'}`;
    el.textContent = d.ok
      ? `Chain verified: ${d.checked} audit rows, no tampering detected.`
      : `Chain problem: ${d.issues.length} row(s) failed verification. See audit table/API.`;
    if (pill) {
      pill.textContent = d.ok ? `AUDIT OK · ${d.checked}` : 'AUDIT ALERT';
      pill.className = `pill audit-pill ${d.ok ? 'ok' : 'alert'}`;
    }
    if (!silent) showMsg(el.textContent, d.ok ? 'ok' : 'err');
  } catch (e) {
    if (pill) { pill.textContent = 'AUDIT ALERT'; pill.className = 'pill audit-pill alert'; }
    if (!silent) showMsg(e.message, 'err');
  }
  if (!silent) focusScan();
}

async function copyShiftBrief() {
  try {
    const d = await api('/api/dashboard');
    const outLines = [`SHIFT HANDOFF — ${d.today} IST`];
    outLines.push(`Still out: ${d.stillOutGauges.length} gauge(s), ${d.stillOutTools.length} tool issue(s)`);
    d.stillOutGauges.forEach(i => {
      const c = i.custody || {};
      const flags = [i.calibration?.expired ? 'EXPIRED WHILE OUT' : '', Number(c.operator_active) === 0 ? 'INACTIVE HOLDER' : '', !c.job_id ? 'NO JOB' : ''].filter(Boolean).join(', ');
      outLines.push(`  ${i.id} — ${c.operator_name || '?'} (${c.operator_id || '?'}) job=${c.job_id || 'none'} since=${c.issued_at || '?'}${flags ? ` [${flags}]` : ''}`);
    });
    d.stillOutTools.forEach(t => outLines.push(`  ${t.item_id} x${t.qty_out} — ${t.operator_name} (${t.operator_id}) job=${t.job_id || 'none'}`));
    outLines.push(`Expired: ${d.expiredGauges.map(i => i.id).join(', ') || 'none'}`);
    outLines.push(`Due within 7 days: ${d.dueSoon.map(i => `${i.id}(${i.calibrated_until})`).join(', ') || 'none'}`);
    outLines.push(`Blocked attempts: ${d.blocked.length} | Low stock: ${d.lowStock.map(i => i.id).join(', ') || 'none'}`);
    outLines.push(`Active reservations: ${d.reservations.map(r => `${r.item_id}→${r.operator_id} ${r.from_ts}`).join('; ') || 'none'}`);
    const text = outLines.join('\n');
    try {
      await navigator.clipboard.writeText(text);
      showMsg(`Shift brief copied (${outLines.length} lines).`, 'ok');
    } catch {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      const copied = document.execCommand('copy');
      document.body.removeChild(ta);
      showMsg(copied ? `Shift brief copied (${outLines.length} lines).` : text, copied ? 'ok' : 'warn');
    }
  } catch (e) { showMsg(e.message, 'err'); }
  focusScan();
}

function table(headers, rowsHtml) {
  return `<table><thead><tr>${headers.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${rowsHtml || '<tr><td colspan="'+headers.length+'" class="muted">None</td></tr>'}</tbody></table>`;
}

async function refreshAll() {
  await Promise.all([loadDashboard(), loadItems(), loadAudit()]);
}

async function loadDashboard() {
  const d = await api('/api/dashboard');
  $('todayLabel').textContent = d.today;
  const cards = [
    { label: 'Expired gauges', num: d.expiredGauges.length, cls: d.expiredGauges.length?'red':'green' },
    { label: 'Due within 7 days', num: d.dueSoon.length, cls: d.dueSoon.length?'amber':'green' },
    { label: 'Expired while out', num: d.expiredWhileOut.length, cls: d.expiredWhileOut.length?'red':'green' },
    { label: 'Inactive-holder anomalies', num: d.issuedToInactive.length, cls: d.issuedToInactive.length?'red':'green' },
    { label: 'Blocked attempts', num: d.blocked.length, cls: d.blocked.length?'amber':'green' },
    { label: 'Low stock tools', num: d.lowStock.length, cls: d.lowStock.length?'amber':'green' },
  ];
  $('alertCards').innerHTML = cards.map(c=>`<div class="card ${c.cls}"><div class="num">${c.num}</div><div>${esc(c.label)}</div></div>`).join('');

  const calRows = [...d.expiredGauges, ...d.dueSoon.filter(x=>!d.expiredGauges.find(e=>e.id===x.id))]
    .sort((a,b)=> (a.calibrated_until||'').localeCompare(b.calibrated_until||''))
    .map(i=>`<tr><td>${esc(i.id)}</td><td>${esc(i.description)}</td><td>${esc(i.calibrated_until)}</td><td>${calBadge(i.calibration)}</td><td>${esc(i.status)}</td></tr>`).join('');
  $('calibrationTable').innerHTML = table(['ID','Description','Calibrated until','Status','Item status'], calRows);

  const outRows = [];
  d.stillOutGauges.forEach(i => {
    const inactive = i.custody && Number(i.custody.operator_active)===0;
    const expiredOut = i.calibration && i.calibration.expired;
    const flags = [inactive?'<span class="badge red">INACTIVE HOLDER</span>':'', expiredOut?'<span class="badge red">EXPIRED WHILE OUT</span>':'', !i.custody?.job_id?'<span class="badge amber">NO JOB</span>':''].filter(Boolean).join(' ');
    outRows.push(`<tr><td>${esc(i.id)}</td><td>${esc(i.description)}</td><td>Gauge</td><td>${esc(i.custody?.operator_name||'?')} (${esc(i.custody?.operator_id||'?')})</td><td>${esc(i.custody?.job_id||'—')}</td><td>${esc(i.custody?.issued_at||'—')}</td><td>${flags||'<span class="badge green">OK</span>'} <button class="secondary impactBtn" data-id="${esc(i.id)}">Impact</button></td></tr>`);
  });
  d.stillOutTools.forEach(t => {
    const inactive = Number(t.operator_active)===0;
    outRows.push(`<tr><td>${esc(t.item_id)}</td><td>${esc(t.description)}</td><td>Cutting tool qty ${esc(t.qty_out)}</td><td>${esc(t.operator_name)} (${esc(t.operator_id)})</td><td>${esc(t.job_id||'—')}</td><td>—</td><td>${inactive?'<span class="badge red">INACTIVE HOLDER</span>':'<span class="badge amber">STILL OUT</span>'}</td></tr>`);
  });
  $('stillOutTable').innerHTML = table(['Item','Description','Type/Qty','Operator','Job','Issued at','Flags'], outRows.join(''));
  $('stillOutTable').querySelectorAll('.impactBtn').forEach(btn => btn.addEventListener('click', () => showImpact(btn.dataset.id)));

  const resRows = d.reservations.map(r=>`<tr><td>${esc(r.item_id)}</td><td>${esc(r.item_description)}</td><td>${esc(r.operator_name)} (${esc(r.operator_id)})</td><td>${esc(r.job_id||'')}</td><td>${esc(r.from_ts)}</td><td>${esc(r.to_ts)}</td><td><span class="badge green">${esc(r.status||'active')}</span> <button class="secondary small cancelResvBtn" data-id="${r.id}" title="${state.user ? 'Cancel reservation' : 'Sign in with a staff PIN first'}" ${state.user ? '' : 'disabled'}>Cancel</button></td></tr>`).join('');
  $('reservationsTable').innerHTML = table(['Item','Description','Reserved for','Job','From','To','Status / action'], resRows);
  $('reservationsTable').querySelectorAll('.cancelResvBtn').forEach(btn => btn.addEventListener('click', () => cancelReservation(btn.dataset.id)));

  const lowRows = d.lowStock.map(i=>`<tr><td>${esc(i.id)}</td><td>${esc(i.description)}</td><td>${esc(i.stock_qty)}</td><td>${esc(i.min_qty)}</td><td><span class="badge amber">LOW/AT MIN</span></td></tr>`).join('');
  $('lowStockTable').innerHTML = table(['ID','Description','Stock','Min','Flag'], lowRows);
}

async function loadItems() {
  const d = await api('/api/items');
  const rows = d.items.map(i => {
    const cal = i.type==='gauge' ? calBadge(i.calibration) : '<span class="badge gray">N/A</span>';
    const status = i.status === 'issued' ? '<span class="badge amber">issued</span>' : i.status === 'available' ? '<span class="badge green">available</span>' : i.status === 'sent_for_calibration' ? '<span class="badge amber">sent for calibration</span>' : `<span class="badge gray">${esc(i.status)}</span>`;
    const stock = i.type==='cutting_tool' ? `${i.stock_qty} (min ${i.min_qty})` : '—';
    const custody = i.custody ? `${esc(i.custody.operator_name)} (${esc(i.custody.operator_id)}) ${i.custody.job_id?`job ${esc(i.custody.job_id)}`:'no job'}` : (i.toolCustody?.length? i.toolCustody.map(c=>`${esc(c.operator_name)}:${c.qty_out}`).join(', '): '—');
    return `<tr><td>${esc(i.id)}</td><td>${esc(i.description)}</td><td>${esc(i.type)}</td><td>${esc(i.serial||'—')}</td><td>${esc(i.calibrated_until||'—')} ${cal}</td><td>${stock}</td><td>${status}</td><td>${custody}</td></tr>`;
  }).join('');
  $('itemsTable').innerHTML = table(['ID','Description','Type','Serial','Calibration','Stock','Status','Custody/Out'], rows);
}

async function loadAudit() {
  const d = await api('/api/movements?limit=60');
  const rows = d.movements.map(m => {
    const canUndo = !!state.user && m.result === 'APPLIED' && !['REVERSAL','BLOCKED_ISSUE','RESERVATION_OVERRIDE','RESERVATION_CREATE','RESERVATION_CANCEL'].includes(m.event_type);
    const res = m.result === 'BLOCKED' ? '<span class="badge red">BLOCKED</span>' : m.result === 'APPLIED' ? '<span class="badge green">APPLIED</span>' : `<span class="badge gray">${esc(m.result)}</span>`;
    const rev = m.reversal_of_id ? `reverses #${m.reversal_of_id}` : '';
    return `<tr>
      <td>${m.id}</td><td>${esc(m.occurred_at)}</td><td>${esc(m.event_type)}</td><td>${esc(m.item_id||'')}</td><td>${esc(m.operator_name||m.operator_id||'')}</td>
      <td>${esc(m.actor_name||m.actor_user_id||'')}</td><td>${m.qty ?? ''}</td><td>${esc(m.job_id||'')}</td><td>${esc(m.condition||'')}</td><td>${res}</td>
      <td>${esc(m.notes||'')} ${rev?`<span class="badge amber">${esc(rev)}</span>`:''}</td>
      <td>${canUndo?`<button class="danger undoBtn" data-id="${m.id}">Undo</button>`:(m.result === 'APPLIED' && !state.user ? '<span class="muted">Sign in to undo</span>' : '')}</td>
    </tr>`;
  }).join('');
  $('auditTable').innerHTML = table(['ID','Time','Event','Item','Operator','Actor','Qty','Job','Condition','Result','Notes','Action'], rows);
  $('auditTable').querySelectorAll('.undoBtn').forEach(btn => btn.addEventListener('click', () => undoMovement(btn.dataset.id)));
}

async function showImpact(itemId) {
  try {
    const d = await api(`/api/impact/${encodeURIComponent(itemId)}`);
    const jobs = d.jobsTouched.map(j=>`${j.job_id} (${j.machine}/${j.part_no})`).join(', ') || 'No jobs recorded';
    showMsg(`Impact trace for ${d.item.id} (${d.item.description})\nJobs touched: ${jobs}\nMovements: ${d.movements.length}. See audit table / API for details.`, 'warn');
    // also show in scan result
    $('scanResult').innerHTML = `<strong>IMPACT TRACE ${esc(d.item.id)}</strong><br>Jobs touched: ${esc(jobs)}<br>` +
      d.movements.map(m=>`#${m.id} ${esc(m.occurred_at)} ${esc(m.event_type)} ${esc(m.result)} op=${esc(m.operator_name||m.operator_id||'-')} job=${esc(m.job_id||'-')} ${esc(m.notes||'')}`).join('<br>');
  } catch (e) { showMsg(e.message, 'err'); }
}

function wire() {
  $('loginBtn').addEventListener('click', login);
  $('logoutBtn').addEventListener('click', logout);
  $('pinInput').addEventListener('keydown', e => { if (e.key==='Enter') login(); });
  $('scanInput').addEventListener('keydown', e => { if (e.key==='Enter') { e.preventDefault(); handleScan(); } });
  $('clearScanBtn').addEventListener('click', () => { $('scanInput').value=''; focusScan(); });
  $('issueBtn').addEventListener('click', issue);
  $('returnGaugeBtn').addEventListener('click', returnGauge);
  $('returnToolBtn').addEventListener('click', returnTool);
  $('refreshBtn').addEventListener('click', async () => { await refreshAll(); showMsg('Refreshed.', 'ok'); focusScan(); });
  $('toggleReservationFormBtn').addEventListener('click', toggleReservationForm);
  $('cancelReservationFormBtn').addEventListener('click', toggleReservationForm);
  $('createReservationBtn').addEventListener('click', createReservation);
  $('verifyAuditBtn').addEventListener('click', () => verifyAudit());
  $('copyShiftBriefBtn').addEventListener('click', copyShiftBrief);
  $('themeToggleBtn').addEventListener('click', toggleTheme);
  // keep scan focused when clicking around except inputs/buttons that need focus
  document.addEventListener('click', (e) => {
    const tag = (e.target.tagName||'').toLowerCase();
    if (['input','select','textarea','button','a','code'].includes(tag)) return;
    focusScan();
  });
}

(async function init() {
  applyTheme(document.documentElement.dataset.theme);
  wire();
  await loadMe();
  await refreshAll();
  await verifyAudit(true);
  focusScan();
})();
