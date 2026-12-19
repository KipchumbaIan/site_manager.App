'use strict';
/* Pages: Dashboard, Employees (Workers), Attendance. */

/* ====================== Dashboard ====================== */
App.pages.dashboard = async (view) => {
  const d = await api('/dashboard');
  const t = d.totals;
  const bar = (s) => {
    const n = Math.max(s.employees, 1), x = s.today;
    return `<div class="progress" role="img" aria-label="Today: ${x.present} present, ${x.half_day} half-day, ${x.absent} absent, ${x.not_marked} not marked">
      <i class="p" style="width:${x.present / n * 100}%"></i><i class="h" style="width:${x.half_day / n * 100}%"></i><i class="a" style="width:${x.absent / n * 100}%"></i></div>
      <div class="legend"><span>${x.present} present</span><span>${x.half_day} half-day</span><span>${x.absent} absent</span><span>${x.not_marked} not marked</span></div>`;
  };
  view.innerHTML = `
    <div class="page-head"><h1>Dashboard</h1><span class="muted">${fmtDate(d.date)}</span></div>
    <div class="stats dashboard-stats">
      <div class="stat workers"><b>${num(t.employees, 0)}</b><span>Active workers</span></div>
      <div class="stat attendance"><b>${num(t.present_today, 0)}</b><span>Working today</span></div>
      <div class="stat wages"><b>${kes(t.wages_payable)}</b><span>Wages still unpaid<br>${rangeLabel(d.start, d.end)}</span></div>
      <div class="stat expenses"><b>${kes(t.expenses_total)}</b><span>Expenses this period<br>${rangeLabel(d.start, d.end)}</span></div>
      <div class="stat stock ${t.low_stock_items ? 'alert' : ''}"><b>${num(t.low_stock_items, 0)}</b><span>Low-stock items</span></div>
    </div>
    <div class="cards two dashboard-sites">${d.sites.map((s) => `
      <article class="card dashboard-site">
        <header><h3>${esc(s.name)}</h3><span class="chip ${!isSiteActive(s) ? 'bad' : s.status === 'active' ? 'ok' : ''}">${!isSiteActive(s) ? 'Deactivated' : s.status === 'active' ? 'Active' : 'Completed'}</span></header>
        <p class="muted" style="margin:0 0 .7rem">${esc(s.location)}</p>
        <div class="row" style="margin-bottom:.7rem"><div class="grow"><b>${s.employees}</b><br><small>workers</small></div>
          <div class="grow"><b>${kes(s.wages_payable)}</b><br><small>wages unpaid this period</small></div></div>
        <div class="row" style="margin-bottom:.7rem"><div class="grow"><b>${kes(s.expenses_total)}</b><br><small>expenses this period</small></div>
          <div class="grow"><b>${kes(s.expenses_payable)}</b><br><small>expenses unpaid</small></div></div>
        <small>Today's attendance</small>${bar(s)}
        <p style="margin:.8rem 0 .3rem">${s.low_stock.length
          ? `<span class="chip bad">Low stock</span> ${s.low_stock.map((m) => `${esc(m.name)} (${num(m.quantity_in_stock)} ${esc(m.unit)})`).join(', ')}`
          : '<span class="chip ok">Stock OK</span>'}</p>
        <div class="btn-row" style="margin-top:.7rem">${isSiteActive(s) ? `<a class="btn primary small" href="#/attendance?site=${s.id}">Take attendance</a>` : ''}
          <a class="btn small" href="#/materials?site=${s.id}">Materials</a></div>
      </article>`).join('') || '<p class="empty">No sites yet.</p>'}</div>`;
};

/* ====================== Employees ====================== */
const EF = { site: '', dept: '', q: '', removed: false };

function employeeForm(e) {
  const editing = !!e;
  const activeSites = App.sites.filter(isSiteActive);
  const siteId = e ? e.site_id : (activeSites.find((s) => s.status === 'active') || activeSites[0])?.id;
  return `
    ${fld('Full name', input('full_name', { value: e?.full_name, required: true, attrs: 'maxlength="120" autocomplete="off"' }))}
    <div class="grid2">${fld('National ID', input('national_id', { value: e?.national_id, required: true, attrs: 'maxlength="12" inputmode="text" autocomplete="off"' }))}
    ${fld('Phone', input('phone', { type: 'tel', value: e?.phone, required: true, attrs: 'placeholder="0712 345 678"' }))}</div>
    ${fld('Job role', input('job_role', { value: e?.job_role, required: true, attrs: 'placeholder="Mason, Electrician…"' }))}
    ${editing ? '' : `<div class="grid2">${fld('Site', select('site_id', siteOpts(false, true), siteId))}
      ${fld('Department', select('department_id', deptOpts(siteId), ''))}</div>`}
    <div class="grid2">${fld('Daily wage (KES)', input('daily_wage', { type: 'number', value: e?.daily_wage, required: true, attrs: 'min="1" step="0.01" inputmode="decimal"' }),
      editing ? 'A new wage applies from today. Past pay does not change.' : '')}
    ${editing ? '' : fld('Date joined', input('date_joined', { type: 'date', value: App.today, required: true, attrs: `max="${App.today}"` }))}</div>`;
}

function employeeValues(v, editing) {
  const body = { full_name: v.full_name, national_id: v.national_id, phone: v.phone, job_role: v.job_role, daily_wage: Number(v.daily_wage) };
  if (!editing) Object.assign(body, { site_id: Number(v.site_id), department_id: Number(v.department_id), date_joined: v.date_joined });
  return body;
}

async function openEmployee(id, reload) {
  const e = await api('/employees/' + id);
  const removed = e.status === 'removed';
  const siteActive = isSiteActive(App.sites.find((s) => s.id === e.site_id));
  const m = modal(e.full_name, `
    <p>${removed ? '<span class="chip bad">Removed ' + esc(e.removed_on || '') + '</span>' : '<span class="chip ok">Active</span>'}</p>
    <dl class="kv"><dt>Job role</dt><dd>${esc(e.job_role)}</dd><dt>Site</dt><dd>${esc(e.site_name)}</dd><dt>Department</dt><dd>${esc(e.department_name)}</dd>
      <dt>National ID</dt><dd>${esc(e.national_id)}</dd><dt>Phone</dt><dd><a href="tel:${esc(e.phone)}">${esc(e.phone)}</a></dd>
      <dt>Daily wage</dt><dd>${kes(e.daily_wage)}</dd><dt>Joined</dt><dd>${fmtShort(e.date_joined)}</dd></dl>
    <div class="btn-row">${!siteActive
      ? '<span class="chip bad">Site deactivated · read-only</span>'
      : removed
      ? '<button class="btn primary" data-act="restore">Restore worker</button>'
      : '<button class="btn primary" data-act="edit">Edit</button><button class="btn" data-act="transfer">Transfer</button><button class="btn danger" data-act="remove">Remove</button>'}</div>
    <h3 style="margin-top:1.2rem">Wage history</h3>
    <div class="table-wrap"><table><thead><tr><th>From</th><th class="num">Daily wage</th></tr></thead><tbody>
      ${e.wage_history.map((w) => `<tr><td>${fmtShort(w.effective_from)}</td><td class="num">${kes(w.daily_wage)}</td></tr>`).join('')}</tbody></table></div>
    ${e.transfers.length ? `<h3>Transfers</h3><div class="table-wrap"><table><thead><tr><th>Date</th><th>From</th><th>To</th></tr></thead><tbody>
      ${e.transfers.map((t) => `<tr><td>${fmtShort(t.transfer_date)}</td><td>${esc(t.from_site)} / ${esc(t.from_department)}</td><td>${esc(t.to_site)} / ${esc(t.to_department)}</td></tr>`).join('')}</tbody></table></div>` : ''}`);
  m.el.addEventListener('click', async (ev) => {
    const act = ev.target.closest('[data-act]')?.dataset.act;
    if (!act) return;
    if (act === 'edit') {
      m.close();
      formModal('Edit ' + e.full_name, employeeForm(e), 'Save changes', async (v) => {
        const r = await api('/employees/' + id, { method: 'PATCH', body: employeeValues(v, true) });
        toast(r.changed ? 'Saved' : 'No changes', 'ok'); reload();
      });
    } else if (act === 'transfer') {
      m.close();
      formModal('Transfer ' + e.full_name, `${fld('To site', select('site_id', siteOpts(false, true), e.site_id))}
        ${fld('To department', select('department_id', deptOpts(e.site_id), e.department_id))}
        ${fld('Notes (optional)', input('notes', { attrs: 'maxlength="300"' }))}`, 'Transfer', async (v) => {
        await api(`/employees/${id}/transfer`, { method: 'POST', body: { site_id: Number(v.site_id), department_id: Number(v.department_id), notes: v.notes || null } });
        toast('Transferred', 'ok'); reload();
      });
    } else if (act === 'remove') {
      if (await confirmBox(`Remove ${e.full_name}? Their records are kept, but they will not appear on future attendance sheets.`, { ok: 'Remove', danger: true })) {
        try { await api('/employees/' + id, { method: 'DELETE' }); m.close(); toast('Worker removed', 'ok'); reload(); } catch (ex) { toast(ex.message, 'err'); }
      }
    } else if (act === 'restore') {
      try { await api(`/employees/${id}/restore`, { method: 'POST' }); m.close(); toast('Worker restored', 'ok'); reload(); } catch (ex) { toast(ex.message, 'err'); }
    }
  });
}

App.pages.employees = async (view, params) => {
  if (App.sites.length === 1) EF.site = String(App.sites[0].id);
  if (params.site) EF.site = params.site;
  view.innerHTML = `
    <div class="page-head"><h1>Workers</h1><div class="btn-row">
      ${App.user.role === 'site_manager' && App.sites.some(isSiteActive) ? '<button class="btn" id="add-department">+ Department</button>' : ''}
      ${App.sites.some(isSiteActive) ? '<button class="btn primary" id="add">+ Add worker</button>' : ''}</div></div>
    <div class="filters">
      ${App.sites.length > 1 ? `<label class="fld"><span>Site</span>${select('site', siteOpts(true), EF.site)}</label>` : ''}
      <label class="fld"><span>Department</span>${select('dept', deptOpts(EF.site, 'All departments'), EF.dept)}</label>
      <label class="fld wide"><span>Search</span><input type="search" name="q" value="${esc(EF.q)}" placeholder="Name, ID, phone or role" autocomplete="off"></label>
      <label class="check wide"><input type="checkbox" name="removed" ${EF.removed ? 'checked' : ''}><span>Show removed workers</span></label>
    </div>
    <div id="list">${loading()}</div>`;
  const list = $('#list', view);
  const load = async () => {
    const rows = await api('/employees?' + qs({ site_id: EF.site, department_id: EF.dept, q: EF.q, status: EF.removed ? 'all' : 'active' }));
    list.innerHTML = rows.length ? `<p class="muted">${rows.length} worker${rows.length === 1 ? '' : 's'}</p><div class="cards two">${rows.map((e) => `
      <button class="card" data-id="${e.id}"><div class="row"><div class="grow"><b>${esc(e.full_name)}</b> ${e.status === 'removed' ? '<span class="chip bad">Removed</span>' : ''}<br>
        <small>${esc(e.job_role)} · ${esc(e.department_name)}${App.sites.length > 1 ? ' · ' + esc(e.site_name) : ''}</small></div>
        <div class="right num"><b>${num(e.daily_wage)}</b><br><small>KES / day</small></div></div></button>`).join('')}</div>`
      : '<p class="empty">No workers match.</p>';
  };
  const safeLoad = () => load().catch((ex) => { list.innerHTML = `<p class="form-error">${esc(ex.message)}</p>`; });
  view.addEventListener('change', (e) => {
    const t = e.target;
    if (t.name === 'site') { EF.site = t.value; EF.dept = ''; const d = $('[name=dept]', view); d.innerHTML = deptOpts(EF.site, 'All departments').map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join(''); }
    else if (t.name === 'dept') EF.dept = t.value;
    else if (t.name === 'removed') EF.removed = t.checked;
    else return;
    safeLoad();
  });
  let timer;
  $('[name=q]', view).addEventListener('input', (e) => { clearTimeout(timer); timer = setTimeout(() => { EF.q = e.target.value; safeLoad(); }, 250); });
  list.addEventListener('click', (e) => { const c = e.target.closest('[data-id]'); if (c) openEmployee(c.dataset.id, safeLoad).catch((ex) => toast(ex.message, 'err')); });
  const addDepartment = $('#add-department', view);
  if (addDepartment) addDepartment.onclick = () => {
    const activeSites = App.sites.filter(isSiteActive);
    const selectedSite = activeSites.find((s) => String(s.id) === String(EF.site)) || activeSites[0];
    if (!selectedSite) return toast('No assigned site is available for this account.', 'err');
    formModal('Add department', `${fld('Site', select('site_id', siteOpts(false, true), selectedSite.id))}
      ${fld('Department name', input('name', { required: true, attrs: 'maxlength="60"' }))}`, 'Add department',
      async (v) => {
        await api('/departments', { method: 'POST', body: { site_id: Number(v.site_id), name: v.name } });
        toast('Department added', 'ok');
        try {
          await loadRefs();
          EF.site = String(v.site_id);
          EF.dept = '';
          const siteFilter = $('[name=site]', view);
          if (siteFilter) siteFilter.value = EF.site;
          const departmentFilter = $('[name=dept]', view);
          departmentFilter.innerHTML = deptOpts(EF.site, 'All departments')
            .map(([value, label]) => `<option value="${esc(value)}" ${String(value) === EF.dept ? 'selected' : ''}>${esc(label)}</option>`)
            .join('');
          await safeLoad();
        } catch (ex) {
          toast(`Department was added, but the page could not refresh: ${ex.message}`, 'err');
        }
      });
  };
  $('#add', view)?.addEventListener('click', () => {
    if (!App.deps.length) return toast('Add a department first (Admin page)', 'err');
    formModal('Add worker', employeeForm(null), 'Add worker', async (v) => {
      await api('/employees', { method: 'POST', body: employeeValues(v, false) });
      toast('Worker added', 'ok'); safeLoad();
    });
  });
  await load();
};

/* ====================== Attendance ====================== */
const AT = { site: '', date: '', rows: [], mult: 1.5, loaded: null };
const rowPay = (r) => {
  if (!r.status || r.status === 'absent') return 0;
  const base = r.status === 'present' ? r.daily_wage : r.daily_wage / 2;
  return Math.round((base + r.daily_wage / 8 * AT.mult * (Number(r.ot) || 0)) * 100) / 100;
};

App.pages.attendance = async (view, params) => {
  if (params.site) AT.site = params.site;
  if (!AT.site || !App.sites.some((s) => String(s.id) === String(AT.site))) {
    AT.site = String((App.sites.find((s) => isSiteActive(s) && s.status === 'active') ||
      App.sites.find(isSiteActive) || App.sites[0] || {}).id || '');
  }
  if (!AT.date) AT.date = App.today;
  if (!AT.site) { view.innerHTML = '<p class="empty">No sites available yet.</p>'; return; }
  const siteActive = () => isSiteActive(App.sites.find((s) => String(s.id) === String(AT.site)));

  view.innerHTML = `
    <div class="page-head"><h1>Attendance</h1></div>
    <p id="site-status" class="alertbox" role="status" ${siteActive() ? 'hidden' : ''}>This site is deactivated. Historical attendance is view-only.</p>
    ${App.sites.length > 1 ? `<label class="fld"><span>Site</span>${select('site', siteOpts(), AT.site)}</label>` : `<p class="muted">${esc(App.sites[0].name)}</p>`}
    <div class="datebar"><button class="btn" id="prev" aria-label="Previous day">&#9664;</button>
      <input type="date" id="date" value="${AT.date}" max="${App.today}" aria-label="Date"><button class="btn" id="next" aria-label="Next day">&#9654;</button></div>
    <div id="summary"></div><div id="sheet">${loading()}</div>
    <div class="actionbar"><button class="btn" id="allp" ${siteActive() ? '' : 'disabled'}>Mark all present</button><button class="btn primary" id="save" ${siteActive() ? '' : 'disabled'}>Save attendance</button></div>`;

  const sheet = $('#sheet', view), summary = $('#summary', view);
  const updateSiteStatus = () => {
    const active = siteActive();
    $('#site-status', view).hidden = active;
    $('#allp', view).disabled = !active;
    $('#save', view).disabled = !active;
  };
  const changed = (r) => r.status !== r.orig.status || (Number(r.ot) || 0) !== r.orig.ot || (r.notes || '') !== r.orig.notes;
  const isDirty = () => AT.rows.some(changed);
  const sync = () => { App.dirty = isDirty() ? 'attendance' : null; };

  function paintSummary() {
    const c = { present: 0, half_day: 0, absent: 0, none: 0 };
    let pay = 0;
    AT.rows.forEach((r) => { c[r.status || 'none']++; pay += rowPay(r); });
    const n = Math.max(AT.rows.length, 1);
    summary.innerHTML = `<div class="progress" aria-hidden="true"><i class="p" style="width:${c.present / n * 100}%"></i><i class="h" style="width:${c.half_day / n * 100}%"></i><i class="a" style="width:${c.absent / n * 100}%"></i></div>
      <div class="legend" style="margin-bottom:.8rem"><span><b>${AT.rows.length - c.none}</b> of ${AT.rows.length} marked</span><span>${c.present} present</span><span>${c.half_day} half-day</span><span>${c.absent} absent</span><span>Day total: <b>${kes(pay)}</b></span></div>`;
  }
  function paintRow(el, r) {
    el.classList.toggle('changed', changed(r));
    $$('.seg button', el).forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.st === r.status)));
    const extra = $('.extra', el);
    extra.hidden = !r.status;
    extra.classList.toggle('noot', r.status === 'absent');
    $('[data-ot]', el).hidden = r.status === 'absent';
    $('.pay', el).textContent = r.status ? kes(rowPay(r)) : '';
  }
  function paintAll() {
    if (!AT.rows.length) { sheet.innerHTML = '<p class="empty">No active workers on this site for this date.</p>'; summary.innerHTML = ''; return; }
    sheet.innerHTML = AT.rows.map((r, i) => `<div class="att" data-i="${i}">
      <div class="who"><b>${esc(r.full_name)}</b>${r.employee_removed ? ' <span class="chip bad">Removed</span>' : ''}${r.paid ? ' <span class="chip ok">Paid</span>' : ''}${r._offlinePending ? ' <span class="chip warn">Pending sync</span>' : ''}<small>${esc(r.job_role)} · ${esc(r.department_name)}</small></div>
      <div class="seg" role="group" aria-label="Attendance for ${esc(r.full_name)}">
        <button data-st="present" aria-pressed="false" ${r.paid || !siteActive() ? 'disabled' : ''}>Present</button><button data-st="half_day" aria-pressed="false" ${r.paid || !siteActive() ? 'disabled' : ''}>Half-day</button><button data-st="absent" aria-pressed="false" ${r.paid || !siteActive() ? 'disabled' : ''}>Absent</button></div>
      <div class="extra"><input data-ot type="number" min="0" max="16" step="0.25" inputmode="decimal" placeholder="OT hrs" aria-label="Overtime hours" value="${r.ot || ''}" ${r.paid || !siteActive() ? 'disabled' : ''}>
        <input data-note maxlength="300" placeholder="Note (optional)" aria-label="Note" value="${esc(r.notes)}" ${r.paid || !siteActive() ? 'disabled' : ''}><span class="pay num"></span></div></div>`).join('');
    $$('.att', sheet).forEach((el) => paintRow(el, AT.rows[el.dataset.i]));
    paintSummary();
  }
  async function load() {
    sheet.innerHTML = loading();
    const d = await api(`/attendance/sheet?site_id=${AT.site}&date=${AT.date}`);
    AT.mult = d.overtime_multiplier;
    AT.rows = d.employees.map((e) => ({ ...e, ot: e.overtime_hours, notes: e.notes || '', orig: { status: e.status, ot: e.overtime_hours || 0, notes: e.notes || '' } }));
    sync(); paintAll();
  }
  const guard = async () => !isDirty() || confirmBox('Discard your unsaved changes?', { ok: 'Discard', danger: true });
  const goto = async (site, date) => {
    if (!(await guard())) { $('#date', view).value = AT.date; const s = $('[name=site]', view); if (s) s.value = AT.site; return; }
    AT.site = site; AT.date = date > App.today ? App.today : date; App.dirty = null;
    updateSiteStatus();
    $('#date', view).value = AT.date; $('#next', view).disabled = AT.date >= App.today;
    load().catch((ex) => { sheet.innerHTML = `<p class="form-error">${esc(ex.message)}</p>`; });
  };

  view.addEventListener('click', (e) => {
    const btn = e.target.closest('.seg button');
    if (!btn || btn.disabled) return;
    const el = btn.closest('.att'), r = AT.rows[el.dataset.i];
    r.status = btn.dataset.st;
    if (r.status === 'absent') r.ot = 0;
    paintRow(el, r); paintSummary(); sync();
  });
  view.addEventListener('input', (e) => {
    const el = e.target.closest('.att'); if (!el) return;
    const r = AT.rows[el.dataset.i];
    if (e.target.matches('[data-ot]')) r.ot = e.target.value; else if (e.target.matches('[data-note]')) r.notes = e.target.value; else return;
    paintRow(el, r); paintSummary(); sync();
  });
  $('[name=site]', view)?.addEventListener('change', (e) => goto(e.target.value, AT.date));
  $('#date', view).addEventListener('change', (e) => e.target.value && goto(AT.site, e.target.value));
  $('#prev', view).onclick = () => goto(AT.site, addDays(AT.date, -1));
  $('#next', view).onclick = () => goto(AT.site, addDays(AT.date, 1));
  $('#next', view).disabled = AT.date >= App.today;
  $('#allp', view).onclick = () => {
    const open = AT.rows.filter((r) => !r.status);
    if (!open.length) return toast('Everyone is already marked');
    open.forEach((r) => { r.status = 'present'; });
    paintAll(); sync();
    toast(`${open.length} marked present. Change anyone who was not, then save.`);
  };
  $('#save', view).onclick = async (e) => {
    const entries = AT.rows.filter((r) => r.status && !r.paid).map((r) => ({
      employee_id: r.employee_id, status: r.status, overtime_hours: r.status === 'absent' ? 0 : Number(r.ot) || 0, notes: r.notes.trim() || null }));
    if (!entries.length) return toast('Mark at least one worker first', 'err');
    const btn = e.currentTarget; btn.disabled = true;
    try {
      const r = await api('/attendance/sheet', { method: 'PUT', body: { site_id: Number(AT.site), date: AT.date, entries } });
      App.dirty = null;
      toast(r.queued ? 'Saved on this device. Attendance will sync when online.' :
        r.created + r.updated ? `Saved: ${r.created} new, ${r.updated} changed` : 'Nothing had changed', 'ok');
      await load();
    } catch (ex) { toast(ex.message, 'err'); }
    btn.disabled = false;
  };
  await load();
};
