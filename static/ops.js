'use strict';
/* Pages: Payroll / Reports, Materials, Admin. */

const optHtml = (opts) => opts.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join('');
const monthStart = () => App.today.slice(0, 8) + '01';

/** Run an async click handler with the button disabled; errors become toasts. */
async function busy(btn, fn) {
  btn.disabled = true;
  try { await fn(); } catch (ex) { toast(ex.message, 'err'); }
  btn.disabled = false;
}

/* ====================== Payroll / Reports ====================== */
const RP = { period: 'monthly', date: '', start: '', end: '', site: '', dept: '', tab: 'pay', data: null, payments: null };
const rateChip = (r) => (r == null ? '<span class="muted">-</span>' : `<span class="chip ${r >= 85 ? 'ok' : r >= 70 ? 'warn' : 'bad'}">${num(r, 1)}%</span>`);
const METHOD = { cash: 'Cash', mpesa: 'M-Pesa', bank: 'Bank', other: 'Other' };

App.pages.reports = async (view) => {
  if (!RP.date) { RP.date = App.today; RP.start = monthStart(); RP.end = App.today; }
  if (App.sites.length === 1) RP.site = String(App.sites[0].id);
  view.innerHTML = `
    <div class="page-head"><h1>Payroll &amp; reports</h1></div>
    <div class="filters">
      <label class="fld"><span>Period</span>${select('period', [['daily', 'Daily'], ['weekly', 'Weekly (Mon to Sun)'], ['monthly', 'Monthly'], ['custom', 'Custom range']], RP.period)}</label>
      <label class="fld" data-single><span>Any day in the period</span>${input('date', { type: 'date', value: RP.date })}</label>
      <label class="fld" data-custom><span>From</span>${input('start', { type: 'date', value: RP.start })}</label>
      <label class="fld" data-custom><span>To</span>${input('end', { type: 'date', value: RP.end })}</label>
      ${App.sites.length > 1 ? `<label class="fld"><span>Site</span>${select('site', siteOpts(true), RP.site)}</label>` : ''}
      <label class="fld"><span>Department</span>${select('dept', deptOpts(RP.site, 'All departments'), RP.dept)}</label>
    </div>
    <div id="rpt">${loading()}</div>`;
  const out = $('#rpt', view);

  const params = () => (RP.period === 'custom' ? { start: RP.start, end: RP.end } : { period: RP.period, date: RP.date });
  const query = (extra = {}) => qs({ ...params(), site_id: RP.site, department_id: RP.dept, ...extra });
  const syncControls = () => {
    $$('[data-single]', view).forEach((el) => { el.hidden = RP.period === 'custom'; });
    $$('[data-custom]', view).forEach((el) => { el.hidden = RP.period !== 'custom'; });
  };
  const dueCell = (e) => (e.unpaid_pay > 0
    ? `<button class="btn small primary" data-pay="${e.employee_id}">Pay ${num(e.unpaid_pay)}</button>`
    : (e.total_pay > 0 ? '<span class="chip ok">Paid</span>' : '<span class="muted">-</span>'));

  function payTab() {
    const list = RP.payments;
    if (!list) return loading();
    if (!list.length) return '<p class="empty">No wage or expense payments recorded for this period yet.</p>';
    const total = list.reduce((sum, p) => sum + (p.voided ? 0 : Number(p.amount)), 0);
    return `<div class="table-wrap"><table><thead><tr><th>Paid on</th><th class="name">Worker / expense</th><th>Details</th><th class="num">Amount (KES)</th><th>How</th><th>Recorded by</th><th></th></tr></thead><tbody>
      ${list.map((p) => `<tr><td>${fmtShort(p.paid_on)}</td><td class="name">${p.type === 'expense' ? `<span class="chip">Expense</span><br>${esc(p.category)}` : esc(p.full_name)}${App.sites.length > 1 ? `<br><small>${esc(p.site_name)}</small>` : ''}</td>
        <td>${p.type === 'expense' ? `${fmtShort(p.period_start)}${p.description ? `<br><small>${esc(p.description)}</small>` : ''}` : `${rangeLabel(p.period_start, p.period_end)}<br><small>${p.days_count} day${p.days_count === 1 ? '' : 's'}</small>`}</td>
        <td class="num"><b>${num(p.amount)}</b></td><td>${METHOD[p.method]}${p.reference ? `<br><small>${esc(p.reference)}</small>` : ''}</td><td>${esc(p.paid_by_name || '')}</td>
        <td>${p.type === 'expense' ? '<span class="chip ok">Paid</span>' : (p.voided ? '<span class="chip bad">Cancelled</span>' : (isAdmin() ? `<button class="btn small danger" data-void="${p.id}">Cancel</button>` : ''))}</td></tr>`).join('')}
      </tbody><tfoot><tr><td colspan="3">Total payments and expenses</td><td class="num"><b>${kes(total)}</b></td><td colspan="3"></td></tr></tfoot></table></div>`;
  }

  function expensesTab() {
    const expenses = RP.data.expenses;
    return `<div class="stats"><div class="stat"><b>${kes(expenses.total)}</b><span>Total expenses</span></div>
      <div class="stat due"><b>${kes(expenses.unpaid)}</b><span>Expenses to pay</span></div>
      <div class="stat"><b>${kes(expenses.paid)}</b><span>Expenses paid</span></div>
      <div class="stat"><b>${expenses.count}</b><span>Expense entries</span></div></div>
      ${expenses.entries.length ? `<div class="table-wrap"><table><thead><tr><th>Date</th>${App.sites.length > 1 ? '<th>Site</th>' : ''}
        <th>Category</th><th>Description</th><th class="num">Amount (KES)</th><th>Status</th></tr></thead><tbody>
        ${expenses.entries.map((e) => `<tr><td>${fmtShort(e.expense_date)}</td>${App.sites.length > 1 ? `<td>${esc(e.site_name)}</td>` : ''}
          <td><span class="chip">${esc(e.category)}</span></td><td>${esc(e.description)}${e.notes ? `<br><small>${esc(e.notes)}</small>` : ''}</td>
          <td class="num"><b>${num(e.amount)}</b></td><td>${e.paid_on ? `<span class="chip ok">Paid ${fmtShort(e.paid_on)}</span>` : '<span class="chip warn">Unpaid</span>'}</td></tr>`).join('')}
        </tbody><tfoot><tr><td colspan="${App.sites.length > 1 ? 4 : 3}">Total expenses</td><td class="num"><b>${kes(expenses.total)}</b></td><td></td></tr></tfoot></table></div>`
      : '<p class="empty">No expenses recorded for this period.</p>'}`;
  }

  function paint() {
    const d = RP.data, g = d.grand_total;
    const expensesDue = RP.dept ? 0 : d.expenses.unpaid;
    const combinedDue = g.unpaid_pay + expensesDue;
    const tabs = [['pay', 'Pay'], ['paid', 'Payments'], ['expenses', 'Expenses'], ['att', 'Attendance'], ['dept', 'Departments & sites']];
    const pay = `<div class="table-wrap"><table><thead><tr><th class="name">Worker</th><th class="num">Balance due</th><th>Pay</th><th class="num">Earned</th><th class="num">Paid</th>
        <th class="num">Present</th><th class="num">Half</th><th class="num">Absent</th><th class="num">OT hrs</th></tr></thead><tbody>
      ${d.employees.map((e) => `<tr><td class="name">${esc(e.full_name)}${e.removed ? ' <span class="chip bad">Removed</span>' : ''}</td><td class="num"><b>${num(e.unpaid_pay)}</b></td><td>${dueCell(e)}</td>
        <td class="num">${num(e.total_pay)}</td><td class="num">${num(e.paid_pay)}</td><td class="num">${e.present}</td><td class="num">${e.half_days}</td><td class="num">${e.absent}</td>
        <td class="num">${num(e.overtime_hours)}</td></tr>`).join('')}</tbody>
      <tfoot><tr><td class="name">Total</td><td class="num">${num(g.unpaid_pay)}</td><td></td><td class="num">${num(g.total_pay)}</td><td class="num">${num(g.paid_pay)}</td><td class="num">${g.present}</td><td class="num">${g.half_days}</td>
        <td class="num">${g.absent}</td><td class="num">${num(g.overtime_hours)}</td></tr></tfoot></table></div>
      <p class="hint">Days that are paid are locked on the attendance sheet. An Admin can cancel a payment on the Payments tab if it was entered by mistake.</p>`;
    const att = `<p class="hint">Attendance rate = days worked ÷ days recorded (a half-day counts as 0.5).</p>
      <h2 class="section">By site</h2><div class="table-wrap"><table><thead><tr><th class="name">Site</th><th class="num">Workers</th><th class="num">Days recorded</th><th class="num">Present</th><th class="num">Half</th><th class="num">Absent</th><th class="num">Rate</th></tr></thead><tbody>
      ${d.sites.map((s) => `<tr><td class="name">${esc(s.site_name)}</td><td class="num">${s.employees}</td><td class="num">${s.days_recorded}</td><td class="num">${s.present}</td><td class="num">${s.half_days}</td><td class="num">${s.absent}</td><td class="num">${rateChip(s.attendance_rate)}</td></tr>`).join('')}</tbody></table></div>
      <h2 class="section">By worker</h2><div class="table-wrap"><table><thead><tr><th class="name">Worker</th><th class="num">Days recorded</th><th class="num">Present</th><th class="num">Half</th><th class="num">Absent</th><th class="num">Days worked</th><th class="num">Rate</th></tr></thead><tbody>
      ${d.employees.map((e) => `<tr><td class="name">${esc(e.full_name)}</td><td class="num">${e.days_recorded}</td><td class="num">${e.present}</td><td class="num">${e.half_days}</td><td class="num">${e.absent}</td><td class="num">${num(e.days_worked)}</td><td class="num">${rateChip(e.attendance_rate)}</td></tr>`).join('')}</tbody></table></div>`;
    const dept = `<h2 class="section">By department</h2><div class="table-wrap"><table><thead><tr><th class="name">Department</th><th>Site</th><th class="num">Workers</th><th class="num">Present</th><th class="num">Half</th><th class="num">Absent</th><th class="num">Earned (KES)</th><th class="num">Due (KES)</th></tr></thead><tbody>
      ${d.departments.map((x) => `<tr><td class="name">${esc(x.department_name)}</td><td>${esc(x.site_name)}</td><td class="num">${x.employees}</td><td class="num">${x.present}</td><td class="num">${x.half_days}</td><td class="num">${x.absent}</td><td class="num"><b>${num(x.total_pay)}</b></td><td class="num">${num(x.unpaid_pay)}</td></tr>`).join('')}</tbody></table></div>
      <h2 class="section">By site</h2><div class="table-wrap"><table><thead><tr><th class="name">Site</th><th class="num">Workers</th><th class="num">Overtime (KES)</th><th class="num">Wages earned (KES)</th><th class="num">Wages paid (KES)</th><th class="num">Wages due (KES)</th><th class="num">Expenses (KES)</th><th class="num">Expenses due (KES)</th><th class="num">Site total cost (KES)</th><th class="num">Total to pay (KES)</th></tr></thead><tbody>
      ${d.sites.map((x) => `<tr><td class="name">${esc(x.site_name)}</td><td class="num">${x.employees}</td><td class="num">${num(x.overtime_pay)}</td><td class="num"><b>${num(x.total_pay)}</b></td><td class="num">${num(x.paid_pay)}</td><td class="num">${num(x.unpaid_pay)}</td><td class="num">${num(x.expenses_total)}</td><td class="num">${num(x.expenses_due)}</td><td class="num"><b>${kes(x.total_site_cost)}</b></td><td class="num"><b>${kes(x.unpaid_pay + x.expenses_due)}</b></td></tr>`).join('')}</tbody>
      <tfoot><tr><td class="name">Grand total</td><td class="num">${g.employees}</td><td class="num">${num(g.overtime_pay)}</td><td class="num">${num(g.total_pay)}</td><td class="num">${num(g.paid_pay)}</td><td class="num">${num(g.unpaid_pay)}</td><td class="num">${kes(d.expenses.total)}</td><td class="num">${kes(d.expenses.unpaid)}</td><td class="num"><b>${kes(g.total_site_cost)}</b></td><td class="num"><b>${kes(g.unpaid_pay + d.expenses.unpaid)}</b></td></tr></tfoot></table></div>`;
    const bodies = { pay, paid: payTab(), expenses: expensesTab(), att, dept };
    out.innerHTML = `
      <p class="muted">${rangeLabel(d.start, d.end)}</p>
      <div class="stats"><div class="stat ${combinedDue > 0 ? 'due' : ''}"><b>${kes(combinedDue)}</b><span>Total to pay</span></div><div class="stat"><b>${kes(g.unpaid_pay)}</b><span>Wages due</span></div>
        <div class="stat"><b>${kes(d.expenses.unpaid)}</b><span>Expenses due</span></div><div class="stat"><b>${kes(g.paid_pay + d.expenses.paid)}</b><span>Wages and expenses paid</span></div></div>
      <div class="btn-row" style="margin-bottom:.6rem"><button class="btn primary" data-payall ${combinedDue > 0 ? '' : 'disabled'}>Mark all as paid</button>
        ${RP.dept && d.expenses.unpaid > 0 ? '<span class="hint">Clear the department filter to include site expenses in payment.</span>' : ''}</div>
      <div class="btn-row" style="margin-bottom:1rem">
        <button class="btn small" data-exp="pdf">PDF</button><button class="btn small" data-exp="xlsx">Excel</button><button class="btn small" data-exp="csv">CSV</button>
        <button class="btn small" data-sheet>Pay sheet (PDF)</button><button class="btn small" data-slips>All payslips (PDF)</button></div>
      <div class="tabs" role="tablist">${tabs.map(([k, l]) => `<button role="tab" data-tab="${k}" aria-selected="${RP.tab === k}">${l}</button>`).join('')}</div>
      ${d.employees.length || RP.tab === 'paid' || RP.tab === 'expenses' || (RP.tab === 'pay' && d.expenses.unpaid > 0) ? bodies[RP.tab] : '<p class="empty">No attendance recorded for this selection.</p>'}`;
  }

  async function loadPayments() {
    RP.payments = null;
    RP.payments = await api('/payments?' + qs({ start: RP.data.start, end: RP.data.end, site_id: RP.site }));
  }
  async function load() {
    syncControls();
    if (RP.period === 'custom' && (!RP.start || !RP.end)) return;
    out.innerHTML = loading();
    try {
      RP.data = await api('/reports/payroll?' + query());
      RP.payments = null;
      paint();
      if (RP.tab === 'paid') { await loadPayments(); paint(); }
    } catch (ex) { out.innerHTML = `<p class="form-error">${esc(ex.message)}</p>`; }
  }

  /** Ask how it was paid, then record the payment for one worker or everyone in the current selection. */
  function payDialog(employee) {
    const d = RP.data, g = d.grand_total;
    const includeExpenses = !employee && !RP.dept;
    const expenseDue = includeExpenses ? d.expenses.unpaid : 0;
    const due = employee ? employee.unpaid_pay : g.unpaid_pay + expenseDue;
    const who = employee ? employee.full_name : `${d.employees.filter((e) => e.unpaid_pay > 0).length} workers and ${kes(expenseDue)} in site expenses`;
    formModal(employee ? `Pay ${employee.full_name}` : 'Mark all as paid',
      `<div class="alertbox" style="background:var(--soft);color:var(--ink);border-color:var(--line)">Recording <b>${kes(due)}</b> as paid${employee ? ` to ${esc(who)}` : ` for ${esc(who)}`} for ${rangeLabel(d.start, d.end)}.
        ${employee ? 'Those days will be locked.' : `This includes ${kes(g.unpaid_pay)} in wages and ${kes(expenseDue)} in site expenses.`} This does not move any money; it records that you paid.</div>
      ${fld('Date paid', input('paid_on', { type: 'date', value: App.today, required: true, attrs: `max="${App.today}"` }))}
      ${fld('How was it paid?', select('method', [['cash', 'Cash'], ['mpesa', 'M-Pesa'], ['bank', 'Bank'], ['other', 'Other']], 'cash'))}
      ${fld('Reference (optional)', input('reference', { attrs: 'maxlength="100" placeholder="M-Pesa code, cheque no…"' }))}
      ${fld('Notes (optional)', input('notes', { attrs: 'maxlength="300"' }))}`, `Confirm ${kes(due)} paid`,
      async (v) => {
        const r = await api('/payments', { method: 'POST', body: { start: d.start, end: d.end, site_id: RP.site ? Number(RP.site) : null,
          department_id: RP.dept ? Number(RP.dept) : null, employee_ids: employee ? [employee.employee_id] : null,
          include_expenses: includeExpenses, paid_on: v.paid_on, method: v.method, reference: v.reference || null, notes: v.notes || null } });
        toast(`${kes(r.total)} recorded as paid (${kes(r.wage_total ?? r.total)} wages, ${kes(r.expenses_total ?? 0)} expenses)`, 'ok');
        await load();
      });
  }

  view.addEventListener('change', (e) => {
    const t = e.target;
    if (!t.name) return;
    if (t.name === 'site') { RP.site = t.value; RP.dept = ''; $('[name=dept]', view).innerHTML = optHtml(deptOpts(RP.site, 'All departments')); }
    else if (t.name in RP) RP[t.name] = t.value;
    else return;
    load();
  });
  view.addEventListener('click', async (e) => {
    const t = e.target.closest('button'); if (!t) return;
    if (t.dataset.tab) {
      RP.tab = t.dataset.tab; paint();
      if (RP.tab === 'paid') { try { await loadPayments(); } catch (ex) { toast(ex.message, 'err'); } paint(); }
    }
    else if (t.dataset.exp) busy(t, () => download(`/reports/${RP.tab === 'att' ? 'attendance' : 'payroll'}?` + query({ format: t.dataset.exp })));
    else if (t.hasAttribute('data-sheet')) busy(t, () => download('/reports/paysheet?' + query()));
    else if (t.hasAttribute('data-slips')) busy(t, () => download('/reports/payslip?' + query()));
    else if (t.dataset.slip) busy(t, () => download('/reports/payslip?' + qs({ ...params(), employee_id: t.dataset.slip })));
    else if (t.hasAttribute('data-payall')) payDialog(null);
    else if (t.dataset.pay) payDialog(RP.data.employees.find((x) => String(x.employee_id) === t.dataset.pay));
    else if (t.dataset.void) {
      if (await confirmBox('Cancel this payment? Its days will count as unpaid again and can be edited.', { ok: 'Cancel payment', danger: true })) {
        busy(t, async () => { await api(`/payments/${t.dataset.void}/void`, { method: 'POST' }); toast('Payment cancelled', 'ok'); await load(); });
      }
    }
  });
  await load();
};

/* ====================== Materials ====================== */
const MT = { site: '', low: false, q: '' };

function txnForm(m, type) {
  const verb = { received: 'Receive', issued: 'Issue', returned: 'Return' }[type];
  const depts = deptOpts(m.site_id, '— none —');
  return `${fld(`Quantity (${m.unit})`, input('quantity', { type: 'number', required: true, attrs: 'min="0.001" step="any" inputmode="decimal"' }), `In stock now: ${num(m.quantity_in_stock, 3)} ${m.unit}`)}
    ${fld('Date', input('txn_date', { type: 'date', value: App.today, required: true, attrs: `max="${App.today}"` }))}
    ${type === 'issued' ? fld('Issued to department', select('department_id', depts, '')) : ''}
    ${fld(type === 'issued' ? 'Or person / gang' : type === 'received' ? 'Supplier / received from' : 'Returned by', input('person', { attrs: 'maxlength="100"' }), type === 'issued' ? 'Give a department or a person.' : '')}
    ${fld('Notes (optional)', input('notes', { attrs: 'maxlength="300"' }))}`;
}
async function openLedger(m) {
  const d = await api(`/materials/${m.id}/ledger`);
  const sign = { received: '+', returned: '+', issued: '−' };
  const mod = modal(`${m.name} — stock history`, `<p class="muted">Opening stock: ${num(d.opening, 3)} ${esc(m.unit)}</p>
    <div class="table-wrap"><table><thead><tr><th>Date</th><th>Type</th><th class="num">Qty</th><th>Who / department</th><th class="num">Balance</th></tr></thead><tbody>
    ${d.transactions.map((t) => `<tr><td>${fmtShort(t.txn_date)}</td><td><span class="chip ${t.type === 'issued' ? 'warn' : 'ok'}">${t.type}</span></td><td class="num">${sign[t.type]}${num(t.quantity, 3)}</td>
      <td>${esc(t.department_name || t.person || '')}${t.notes ? `<br><small>${esc(t.notes)}</small>` : ''}</td><td class="num"><b>${num(t.balance, 3)}</b></td></tr>`).join('') || '<tr><td colspan="5" class="empty">No movements yet.</td></tr>'}</tbody></table></div>`);
  return mod;
}

App.pages.materials = async (view, params) => {
  if (App.sites.length === 1) MT.site = String(App.sites[0].id);
  if (params.site) MT.site = params.site;
  const today = App.today, from = monthStart();
  view.innerHTML = `
    <div class="page-head"><h1>Materials</h1>${App.sites.some(isSiteActive) ? '<button class="btn primary" id="add">+ Add material</button>' : ''}</div>
    <div class="filters">
      ${App.sites.length > 1 ? `<label class="fld"><span>Site</span>${select('site', siteOpts(true), MT.site)}</label>` : ''}
      <label class="fld wide"><span>Search</span><input type="search" name="q" value="${esc(MT.q)}" placeholder="Material name" autocomplete="off"></label>
      <label class="check wide"><input type="checkbox" name="low" ${MT.low ? 'checked' : ''}><span>Low stock only</span></label>
    </div>
    <div id="alert"></div><div id="list">${loading()}</div>
    <h2 class="section">Inventory report</h2>
    <form class="filters" id="rep" novalidate>
      <label class="fld"><span>From</span>${input('start', { type: 'date', value: from })}</label>
      <label class="fld"><span>To</span>${input('end', { type: 'date', value: today })}</label>
      <div class="btn-row wide" style="align-items:end;margin-bottom:.8rem"><button class="btn primary" type="submit">Show</button>
        <button class="btn" type="button" data-exp="pdf">PDF</button><button class="btn" type="button" data-exp="xlsx">Excel</button><button class="btn" type="button" data-exp="csv">CSV</button></div>
    </form><div id="repout"></div>`;
  const list = $('#list', view);
  let mats = [];

  async function load() {
    mats = await api('/materials?' + qs({ site_id: MT.site, low_only: MT.low, q: MT.q }));
    const low = mats.filter((m) => m.low_stock);
    $('#alert', view).innerHTML = low.length && !MT.low ? `<div class="alertbox" role="alert">⚠ ${low.length} item${low.length === 1 ? ' is' : 's are'} below the reorder level: ${low.map((m) => esc(m.name) + (App.sites.length > 1 ? ' (' + esc(m.site_name) + ')' : '')).join(', ')}</div>` : '';
    list.innerHTML = mats.length ? `<div class="cards two">${mats.map((m) => `
      <article class="card mat" data-id="${m.id}"><header><h3>${esc(m.name)}</h3>${m._offlinePending ? '<span class="chip warn">Pending sync</span>' : m.low_stock ? '<span class="chip bad">Low stock</span>' : '<span class="chip ok">OK</span>'}</header>
        <div class="row"><div class="grow"><span class="qty num">${num(m.quantity_in_stock, 3)}</span> ${esc(m.unit)}<br>
          <small>Reorder at ${num(m.reorder_level, 3)}${App.sites.length > 1 ? ' · ' + esc(m.site_name) : ''}${m.stock_value != null ? ' · worth ' + kes(m.stock_value) : ''}</small></div></div>
        <div class="btn-row" style="margin-top:.7rem">${isSiteActive(App.sites.find((s) => s.id === m.site_id))
          ? `<button class="btn small primary" data-t="received">Receive</button><button class="btn small" data-t="issued">Issue</button>
            <button class="btn small" data-t="returned">Return</button><button class="btn small" data-e>Edit</button>`
          : '<span class="chip bad">Deactivated · read-only</span>'}<button class="btn small" data-h>History</button></div></article>`).join('')}</div>`
      : '<p class="empty">No materials yet. Add one to start tracking stock.</p>';
  }
  const safeLoad = () => load().catch((ex) => { list.innerHTML = `<p class="form-error">${esc(ex.message)}</p>`; });

  view.addEventListener('change', (e) => {
    const t = e.target;
    if (t.name === 'site') MT.site = t.value; else if (t.name === 'low') MT.low = t.checked; else return;
    safeLoad();
  });
  let timer;
  $('[name=q]', view).addEventListener('input', (e) => { clearTimeout(timer); timer = setTimeout(() => { MT.q = e.target.value; safeLoad(); }, 250); });

  list.addEventListener('click', (e) => {
    const b = e.target.closest('button'), card = e.target.closest('[data-id]');
    if (!b || !card) return;
    const m = mats.find((x) => String(x.id) === card.dataset.id);
    if (b.dataset.t) {
      const type = b.dataset.t;
      formModal({ received: 'Receive stock', issued: 'Issue stock', returned: 'Return stock' }[type] + ' — ' + m.name, txnForm(m, type), 'Save', async (v) => {
        const r = await api(`/materials/${m.id}/transactions`, { method: 'POST', body: {
          type, quantity: Number(v.quantity), txn_date: v.txn_date, department_id: v.department_id ? Number(v.department_id) : null, person: v.person || null, notes: v.notes || null } });
        toast(r.queued ? `Saved on this device. ${num(r.quantity_in_stock, 3)} ${m.unit} in stock; will sync when online.` :
          `Saved. ${num(r.quantity_in_stock, 3)} ${m.unit} in stock${r.low_stock ? ' (below reorder level)' : ''}`, r.low_stock ? 'err' : 'ok');
        safeLoad();
      });
    } else if (b.hasAttribute('data-h')) openLedger(m).catch((ex) => toast(ex.message, 'err'));
    else if (b.hasAttribute('data-e')) {
      formModal('Edit ' + m.name, `${fld('Name', input('name', { value: m.name, required: true }))}<div class="grid2">${fld('Unit', input('unit', { value: m.unit, required: true }))}
        ${fld('Reorder level', input('reorder_level', { type: 'number', value: m.reorder_level, required: true, attrs: 'min="0" step="any"' }))}</div>
        ${fld('Unit cost (KES, optional)', input('unit_cost', { type: 'number', value: m.unit_cost ?? '', attrs: 'min="0" step="0.01"' }), 'Used to show stock value and cost of materials used.')}`, 'Save', async (v) => {
        const result = await api('/materials/' + m.id, { method: 'PATCH', body: { name: v.name, unit: v.unit, reorder_level: Number(v.reorder_level), unit_cost: v.unit_cost === '' ? null : Number(v.unit_cost) } });
        toast(result.queued ? 'Saved on this device. It will sync when online.' : 'Saved', 'ok'); safeLoad();
      });
    }
  });
  $('#add', view)?.addEventListener('click', () => {
    const activeSites = App.sites.filter(isSiteActive);
    if (!activeSites.length) return toast('Activate a site before adding materials.', 'err');
    const currentSite = activeSites.find((s) => String(s.id) === String(MT.site));
    const site = String((currentSite || activeSites.find((s) => s.status === 'active') || activeSites[0]).id);
    formModal('Add material', `${activeSites.length > 1 ? fld('Site', select('site_id', siteOpts(false, true), site)) : `<input type="hidden" name="site_id" value="${site}">`}
      ${fld('Material name', input('name', { required: true, attrs: 'placeholder="Cement, Steel bars…" maxlength="100"' }))}
      <div class="grid2">${fld('Unit', input('unit', { required: true, attrs: 'list="units" placeholder="bags" maxlength="20"' }))}
      ${fld('Reorder level', input('reorder_level', { type: 'number', value: 0, required: true, attrs: 'min="0" step="any"' }), 'Alert when stock falls below this.')}</div>
      <datalist id="units"><option>bags</option><option>tonnes</option><option>pieces</option><option>litres</option><option>kg</option><option>metres</option></datalist>
      <div class="grid2">${fld('Opening stock', input('initial_quantity', { type: 'number', value: 0, required: true, attrs: 'min="0" step="any"' }))}
      ${fld('Unit cost (KES, optional)', input('unit_cost', { type: 'number', attrs: 'min="0" step="0.01"' }))}</div>`, 'Add material', async (v) => {
      const result = await api('/materials', { method: 'POST', body: { site_id: Number(v.site_id), name: v.name, unit: v.unit, reorder_level: Number(v.reorder_level),
        initial_quantity: Number(v.initial_quantity), unit_cost: v.unit_cost === '' ? null : Number(v.unit_cost) } });
      toast(result.queued ? 'Material saved on this device. It will sync when online.' : 'Material added', 'ok'); safeLoad();
    });
  });

  const rep = $('#rep', view);
  const repQuery = (extra = {}) => qs({ start: rep.elements.start.value, end: rep.elements.end.value, site_id: MT.site, ...extra });
  rep.addEventListener('submit', async (e) => {
    e.preventDefault();
    const o = $('#repout', view);
    try {
      const d = await api('/materials/report/summary?' + repQuery());
      o.innerHTML = d.materials.length ? `<div class="table-wrap"><table><thead><tr><th class="name">Material</th>${App.sites.length > 1 ? '<th>Site</th>' : ''}<th>Unit</th><th class="num">Opening</th><th class="num">Received</th>
        <th class="num">Issued</th><th class="num">Returned</th><th class="num">Closing</th><th class="num">Value used</th></tr></thead><tbody>
        ${d.materials.map((r) => `<tr><td class="name">${esc(r.name)} ${r.low_stock ? '<span class="chip bad">Low</span>' : ''}</td>${App.sites.length > 1 ? `<td>${esc(r.site_name)}</td>` : ''}<td>${esc(r.unit)}</td>
        <td class="num">${num(r.opening, 3)}</td><td class="num">${num(r.received, 3)}</td><td class="num">${num(r.issued, 3)}</td><td class="num">${num(r.returned, 3)}</td><td class="num"><b>${num(r.closing, 3)}</b></td>
        <td class="num">${r.value_used == null ? '-' : kes(r.value_used)}</td></tr>`).join('')}</tbody></table></div>` : '<p class="empty">No materials.</p>';
    } catch (ex) { o.innerHTML = `<p class="form-error">${esc(ex.message)}</p>`; }
  });
  rep.addEventListener('click', (e) => { const b = e.target.closest('[data-exp]'); if (b) busy(b, () => download('/materials/report/summary?' + repQuery({ format: b.dataset.exp }))); });
  await load();
};

/* ====================== Expenses ====================== */
const EX = { site: '', start: monthStart(), end: App.today, category: '', q: '' };
const EXPENSE_METHOD = { cash: 'Cash', mpesa: 'M-Pesa', bank: 'Bank', other: 'Other' };

App.pages.expenses = async (view) => {
  if (!App.sites.length) {
    view.innerHTML = '<div class="page-head"><h1>Expenses</h1></div><p class="empty">Add a site before recording expenses.</p>';
    return;
  }
  if (App.sites.length === 1) EX.site = String(App.sites[0].id);
  view.innerHTML = `
    <div class="page-head"><h1>Expenses</h1>${App.sites.some(isSiteActive) ? '<button class="btn primary" id="add-expense">+ Add expense</button>' : ''}</div>
    <div class="filters">
      ${App.sites.length > 1 ? `<label class="fld"><span>Site</span>${select('site', siteOpts(true), EX.site)}</label>` : ''}
      <label class="fld"><span>From</span>${input('start', { type: 'date', value: EX.start })}</label>
      <label class="fld"><span>To</span>${input('end', { type: 'date', value: EX.end, attrs: `max="${App.today}"` })}</label>
      <label class="fld wide"><span>Search</span><input type="search" name="q" value="${esc(EX.q)}" placeholder="Category, description or reference" autocomplete="off"></label>
    </div>
    <div id="expense-list">${loading()}</div>`;
  const list = $('#expense-list', view);
  let data = { expenses: [], total: 0 };

  const expenseFields = (e = null) => {
    const activeSites = App.sites.filter(isSiteActive);
    const currentSite = activeSites.find((s) => String(s.id) === String(EX.site));
    const site = e ? e.site_id : (currentSite || activeSites.find((s) => s.status === 'active') || activeSites[0])?.id;
    return `${activeSites.length > 1 ? fld('Site', select('site_id', siteOpts(false, true), site)) : `<input type="hidden" name="site_id" value="${site}">`}
      <div class="grid2">${fld('Expense date', input('expense_date', { type: 'date', value: e ? e.expense_date : App.today, required: true, attrs: `max="${App.today}"` }))}
      ${fld('Amount (KES)', input('amount', { type: 'number', value: e ? e.amount : '', required: true, attrs: 'min="0.01" max="100000000" step="0.01" inputmode="decimal"' }))}</div>
      ${fld('Category', input('category', { value: e ? e.category : '', required: true, attrs: 'maxlength="60" list="expense-categories" placeholder="Transport, Fuel, Meals…"' }))}
      <datalist id="expense-categories"><option>Transport</option><option>Fuel</option><option>Materials</option><option>Meals</option><option>Equipment</option><option>Utilities</option><option>Other</option></datalist>
      ${fld('Description', input('description', { value: e ? e.description : '', attrs: 'maxlength="200" placeholder="What was purchased or paid for?"' }))}
      <div class="grid2">${fld('Payment method', select('payment_method', [['cash', 'Cash'], ['mpesa', 'M-Pesa'], ['bank', 'Bank'], ['other', 'Other']], e ? e.payment_method : 'cash'))}
      ${fld('Reference (optional)', input('reference', { value: e ? e.reference : '', attrs: 'maxlength="100" placeholder="Receipt, M-Pesa code…"' }))}</div>
      ${fld('Notes (optional)', input('notes', { value: e ? e.notes : '', attrs: 'maxlength="300"' }))}`;
  };

  async function load() {
    list.innerHTML = loading();
    try {
      data = await api('/expenses?' + qs({ site_id: EX.site, start: EX.start, end: EX.end, q: EX.q }));
      list.innerHTML = `
        <div class="stats"><div class="stat due"><b>${kes(data.total)}</b><span>Total expenses</span></div><div class="stat"><b>${data.expenses.length}</b><span>Entries</span></div></div>
        ${data.expenses.length ? `<div class="table-wrap"><table><thead><tr><th>Date</th><th>Category</th><th>Description</th><th class="num">Amount (KES)</th><th>Method</th><th>Status</th><th></th></tr></thead><tbody>
          ${data.expenses.map((e) => `<tr><td>${fmtShort(e.expense_date)}</td><td><span class="chip">${esc(e.category)}</span>${e._offlinePending ? ' <span class="chip warn">Pending sync</span>' : ''}${App.sites.length > 1 ? `<br><small>${esc(e.site_name)}</small>` : ''}</td>
          <td>${esc(e.description || '')}${e.notes ? `<br><small>${esc(e.notes)}</small>` : ''}</td><td class="num"><b>${num(e.amount)}</b></td>
          <td>${EXPENSE_METHOD[e.payment_method]}${e.reference ? `<br><small>${esc(e.reference)}</small>` : ''}</td>
          <td>${e.paid_on ? `<span class="chip ok">Paid ${fmtShort(e.paid_on)}</span>` : '<span class="chip warn">Unpaid</span>'}</td>
          <td>${e.paid_on || !isSiteActive(App.sites.find((s) => s.id === e.site_id)) ? '' : `<button class="btn small" data-edit-expense="${e.id}">Edit</button>`}</td></tr>`).join('')}</tbody>
          <tfoot><tr><td class="name" colspan="3">Total</td><td class="num"><b>${kes(data.total)}</b></td><td colspan="3"></td></tr></tfoot></table></div>`
        : '<p class="empty">No expenses recorded for this selection.</p>'}`;
    } catch (ex) { list.innerHTML = `<p class="form-error">${esc(ex.message)}</p>`; }
  }

  $('#add-expense', view)?.addEventListener('click', () => formModal('Add expense', expenseFields(), 'Add expense', async (v) => {
    const result = await api('/expenses', { method: 'POST', body: {
      site_id: Number(v.site_id), expense_date: v.expense_date, category: v.category,
      description: v.description || null, amount: Number(v.amount), payment_method: v.payment_method,
      reference: v.reference || null, notes: v.notes || null,
    } });
    toast(result.queued ? 'Expense saved on this device. It will sync when online.' : 'Expense added', 'ok');
    await load();
  }));

  list.addEventListener('click', (e) => {
    const b = e.target.closest('[data-edit-expense]');
    if (!b) return;
    const expense = data.expenses.find((x) => String(x.id) === b.dataset.editExpense);
    formModal('Edit expense', expenseFields(expense), 'Save', async (v) => {
      const result = await api('/expenses/' + expense.id, { method: 'PATCH', body: {
        expense_date: v.expense_date, category: v.category, description: v.description || null,
        amount: Number(v.amount), payment_method: v.payment_method,
        reference: v.reference || null, notes: v.notes || null,
      } });
      toast(result.queued ? 'Expense saved on this device. It will sync when online.' : 'Expense saved', 'ok');
      await load();
    }, { onMount: (form, m) => deleteButton(form, m, 'Delete this expense?', '/expenses/' + expense.id, 'Expense deleted', load) });
  });

  let timer;
  view.addEventListener('change', (e) => {
    const t = e.target;
    if (t.name === 'site') EX.site = t.value;
    else if (t.name === 'start') EX.start = t.value;
    else if (t.name === 'end') EX.end = t.value;
    else return;
    load();
  });
  $('[name=q]', view).addEventListener('input', (e) => {
    clearTimeout(timer);
    timer = setTimeout(() => { EX.q = e.target.value; load(); }, 250);
  });
  await load();
};

/* ====================== Admin ====================== */
const AD = { tab: 'sites' };

App.pages.admin = async (view) => {
  view.innerHTML = `<div class="page-head"><h1>Admin</h1></div>
    <div class="tabs" role="tablist">${[['sites', 'Sites & departments'], ['users', 'Users'], ['settings', 'Settings'], ['audit', 'Audit log']]
      .map(([k, l]) => `<button role="tab" data-tab="${k}" aria-selected="${AD.tab === k}">${l}</button>`).join('')}</div><div id="tab"></div>`;
  const box = $('#tab', view);
  const show = async () => {
    $$('[data-tab]', view).forEach((b) => b.setAttribute('aria-selected', String(b.dataset.tab === AD.tab)));
    box.innerHTML = loading();
    try { await adminTabs[AD.tab](box); } catch (ex) { box.innerHTML = `<p class="form-error">${esc(ex.message)}</p>`; }
  };
  view.addEventListener('click', (e) => { const b = e.target.closest('[data-tab]'); if (b) { AD.tab = b.dataset.tab; show(); } });
  await show();
};

const siteChecks = (selected = []) => `<fieldset class="fld" style="border:0;padding:0;margin:0 0 .8rem"><legend style="font-weight:600;font-size:.9rem;margin-bottom:.25rem">Sites this user can access</legend>
  ${App.sites.map((s) => `<label class="check"><input type="checkbox" name="site" value="${s.id}" ${selected.includes(s.id) ? 'checked' : ''}><span>${esc(s.name)}</span></label>`).join('')}</fieldset>`;
const checkedSites = (form) => $$('[name=site]:checked', form).map((c) => Number(c.value));

/** Adds a red Delete button to a form dialog. The server refuses (with the reason) if the item has history. */
function deleteButton(form, m, question, path, doneMsg, after) {
  const b = document.createElement('button');
  b.type = 'button'; b.className = 'btn danger'; b.textContent = 'Delete';
  $('.btn-row', form).appendChild(b);
  b.onclick = async () => {
    if (!(await confirmBox(question, { ok: 'Delete', danger: true }))) return;
    b.disabled = true;
    try {
      const result = await api(path, { method: 'DELETE' });
      m.close();
      toast(result.queued ? 'Change saved on this device. It will sync when online.' : doneMsg, 'ok');
      await after();
    }
    catch (ex) { b.disabled = false; const er = $('.form-error', form); er.textContent = ex.message; er.hidden = false; }
  };
}

const adminTabs = {
  async sites(box) {
    const redraw = async () => { await loadRefs(); adminTabs.sites(box); };
    box.innerHTML = `<div class="btn-row" style="margin-bottom:.9rem"><button class="btn primary" id="addsite">+ Add site</button></div>
      <p class="hint">New sites and departments take effect immediately. No code changes are needed.</p>
      <div class="cards two">${App.sites.map((s) => `<article class="card"><header><h3>${esc(s.name)}</h3><span class="chip ${isSiteActive(s) && s.status === 'active' ? 'ok' : !isSiteActive(s) ? 'bad' : ''}">${isSiteActive(s) ? s.status : 'Deactivated'}</span></header>
        <p class="muted" style="margin:0 0 .6rem">${esc(s.location)} · started ${fmtShort(s.start_date)}</p>
        <div class="btn-row" style="margin-bottom:.7rem">${App.deps.filter((d) => d.site_id === s.id).map((d) => `<button class="chip" data-dept="${d.id}" title="Rename">${esc(d.name)}</button>`).join('') || '<small>No departments yet</small>'}</div>
        <div class="btn-row">${isSiteActive(s) ? `<button class="btn small" data-add-dept="${s.id}">+ Department</button>` : ''}
          <button class="btn small" data-toggle-site="${s.id}">${isSiteActive(s) ? 'Deactivate site' : 'Activate site'}</button>
          <button class="btn small" data-edit-site="${s.id}">Edit site</button></div></article>`).join('')}</div>`;
    $('#addsite', box).onclick = () => formModal('Add site', `${fld('Site name', input('name', { required: true, attrs: 'maxlength="100"' }))}
      ${fld('Location', input('location', { required: true, attrs: 'maxlength="150"' }))}${fld('Start date', input('start_date', { type: 'date', value: App.today, required: true }))}`, 'Add site',
      async (v) => { await api('/sites', { method: 'POST', body: v }); toast('Site added', 'ok'); await redraw(); });
    box.onclick = async (e) => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.addDept) formModal('Add department', fld('Department name', input('name', { required: true, attrs: 'placeholder="Masonry, Plumbing…" maxlength="60"' })), 'Add',
        async (v) => { await api('/departments', { method: 'POST', body: { site_id: Number(b.dataset.addDept), name: v.name } }); toast('Department added', 'ok'); await redraw(); });
      else if (b.dataset.toggleSite) {
        const s = App.sites.find((x) => String(x.id) === b.dataset.toggleSite);
        const activating = !isSiteActive(s);
        if (!activating && !(await confirmBox(
          `Deactivate ${s.name}? Existing records remain viewable, but no new records or edits will be allowed.`,
          { ok: 'Deactivate', danger: true }))) return;
        try {
          await api('/sites/' + s.id, { method: 'PATCH', body: { is_active: activating } });
          toast(activating ? 'Site activated' : 'Site deactivated', 'ok');
          await redraw();
        } catch (ex) { toast(ex.message, 'err'); }
      }
      else if (b.dataset.dept) { const d = App.deps.find((x) => String(x.id) === b.dataset.dept);
        formModal('Edit department', fld('Name', input('name', { value: d.name, required: true, attrs: 'maxlength="60"' })), 'Save',
          async (v) => { await api('/departments/' + d.id, { method: 'PATCH', body: { name: v.name } }); toast('Renamed', 'ok'); await redraw(); },
          { onMount: (form, m) => deleteButton(form, m, `Delete department "${d.name}"?`, '/departments/' + d.id, 'Department deleted', redraw) }); }
      else if (b.dataset.editSite) { const s = App.sites.find((x) => String(x.id) === b.dataset.editSite);
        formModal('Edit ' + s.name, `${fld('Site name', input('name', { value: s.name, required: true }))}${fld('Location', input('location', { value: s.location, required: true }))}
          ${fld('Start date', input('start_date', { type: 'date', value: s.start_date, required: true }))}${fld('Status', select('status', [['active', 'Active'], ['completed', 'Completed']], s.status))}
          ${fld('Site access', select('is_active', [['true', 'Active — allow new records'], ['false', 'Deactivated — block new records']], String(isSiteActive(s))))}`, 'Save',
          async (v) => { await api('/sites/' + s.id, { method: 'PATCH', body: v }); toast('Saved', 'ok'); await redraw(); },
          { onMount: (form, m) => deleteButton(form, m, `Permanently delete the site "${s.name}" and its empty departments?`, '/sites/' + s.id, 'Site deleted', redraw) }); }
    };
  },

  async users(box) {
    const users = await api('/users');
    box.innerHTML = `<div class="btn-row" style="margin-bottom:.9rem"><button class="btn primary" id="adduser">+ Add user</button></div>
      <div class="cards two">${users.map((u) => `<button class="card" data-u="${u.id}"><div class="row"><div class="grow"><b>${esc(u.full_name)}</b><br><small>${esc(u.username)} · ${ROLE[u.role]}</small><br>
        <small>${u.role === 'admin' ? 'All sites' : esc(u.site_ids.map((id) => (App.sites.find((s) => s.id === id) || {}).name).filter(Boolean).join(', '))}</small></div>
        ${u.is_active ? '<span class="chip ok">Active</span>' : '<span class="chip bad">Disabled</span>'}</div></button>`).join('')}</div>`;
    const roleChange = (form) => { const r = form.elements.role, f = $('fieldset', form); const f2 = () => { f.hidden = r.value === 'admin'; }; r.addEventListener('change', f2); f2(); };
    $('#adduser', box).onclick = () => formModal('Add user', `${fld('Full name', input('full_name', { required: true }))}
      <div class="grid2">${fld('Username', input('username', { required: true, attrs: 'minlength="3" maxlength="40" autocapitalize="none" autocomplete="off"' }))}
      ${fld('Temporary password', input('password', { type: 'password', required: true, attrs: 'minlength="8" autocomplete="new-password"' }), 'At least 8 characters.')}</div>
      ${fld('Role', select('role', [['site_manager', 'Site Manager'], ['admin', 'Admin']], 'site_manager'))}${siteChecks()}`, 'Add user',
      async (v, form) => { await api('/users', { method: 'POST', body: { username: v.username, full_name: v.full_name, password: v.password, role: v.role, site_ids: v.role === 'admin' ? [] : checkedSites(form) } });
        toast('User added', 'ok'); adminTabs.users(box); }, { onMount: roleChange });
    box.onclick = (e) => {
      const c = e.target.closest('[data-u]'); if (!c) return;
      const u = users.find((x) => String(x.id) === c.dataset.u);
      formModal('Edit ' + u.username, `${fld('Full name', input('full_name', { value: u.full_name, required: true }))}
        ${fld('Role', select('role', [['site_manager', 'Site Manager'], ['admin', 'Admin']], u.role))}${siteChecks(u.site_ids)}
        ${fld('New password (leave blank to keep)', input('password', { type: 'password', attrs: 'minlength="8" autocomplete="new-password"' }), 'Setting one signs the user out everywhere.')}
        <label class="check"><input type="checkbox" name="active" ${u.is_active ? 'checked' : ''}><span>Account is active</span></label>`, 'Save',
        async (v, form) => { const body = { full_name: v.full_name, role: v.role, is_active: form.elements.active.checked, site_ids: v.role === 'admin' ? [] : checkedSites(form) };
          if (v.password) body.password = v.password;
          await api('/users/' + u.id, { method: 'PATCH', body }); toast('Saved', 'ok'); adminTabs.users(box); }, { onMount: roleChange });
    };
  },

  async settings(box) {
    const company = await api('/settings/company');
    box.innerHTML = `<form class="card" id="company-form" novalidate><h3>Company details</h3>
      <p class="hint">This name and logo appear on the pay sheet. Upload a PNG or JPEG logo up to 1 MB.</p>
      ${fld('Company name', input('company_name', { value: company.company_name, required: true, attrs: 'maxlength="120"' }))}
      ${fld('Company logo', '<input name="logo" type="file" accept="image/png,image/jpeg">')}
      <div class="company-logo-preview" id="company-logo-preview">${company.logo_data ? `<img src="${esc(company.logo_data)}" alt="Current company logo">` : '<span class="muted">No logo uploaded</span>'}</div>
      <div class="btn-row"><button class="btn primary" type="submit">Save company details</button>
        <button class="btn danger" id="remove-company-logo" type="button" ${company.logo_data ? '' : 'disabled'}>Remove logo</button></div></form>
      <form class="card" id="overtime-form" novalidate><h3>Overtime</h3><p class="hint">Hourly rate = daily wage ÷ 8. Overtime pay = hours × hourly rate × multiplier.
      A change applies to overtime entered from now on; days already saved keep the multiplier they were saved with.</p>
      ${fld('Overtime multiplier', input('overtime_multiplier', { type: 'number', value: App.settings.overtime_multiplier, required: true, attrs: 'min="0.1" max="5" step="0.05"' }))}
      <button class="btn primary" type="submit">Save</button></form>`;
    const companyForm = $('#company-form', box), logoInput = companyForm.elements.logo;
    let selectedLogo = '';
    const readLogo = (file) => new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => typeof reader.result === 'string' ? resolve(reader.result) : reject(new Error('Could not read the logo file'));
      reader.onerror = () => reject(new Error('Could not read the logo file'));
      reader.readAsDataURL(file);
    });
    logoInput.addEventListener('change', async () => {
      selectedLogo = '';
      if (!logoInput.files.length) return;
      const file = logoInput.files[0];
      if (file.size > 1024 * 1024 || !['image/png', 'image/jpeg'].includes(file.type)) {
        logoInput.value = '';
        toast('Choose a PNG or JPEG logo no larger than 1 MB', 'err');
        return;
      }
      try {
        selectedLogo = await readLogo(file);
        $('#company-logo-preview', box).innerHTML = `<img src="${esc(selectedLogo)}" alt="Selected company logo">`;
      } catch (ex) { toast(ex.message, 'err'); }
    });
    companyForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (!companyForm.reportValidity()) return;
      const btn = $('[type=submit]', companyForm);
      btn.disabled = true;
      try {
        const body = { company_name: companyForm.elements.company_name.value };
        if (selectedLogo) body.logo_data = selectedLogo;
        const result = await api('/settings/company', { method: 'PUT', body });
        App.settings = { ...App.settings, ...result };
        toast('Company details saved', 'ok');
        await adminTabs.settings(box);
      } catch (ex) { toast(ex.message, 'err'); btn.disabled = false; }
    });
    $('#remove-company-logo', box).addEventListener('click', async (e) => {
      if (!(await confirmBox('Remove the company logo from future pay sheets?', { ok: 'Remove logo', danger: true }))) return;
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const result = await api('/settings/company', { method: 'PUT', body: {
          company_name: companyForm.elements.company_name.value, logo_data: null,
        } });
        App.settings = { ...App.settings, ...result };
        toast('Company logo removed', 'ok');
        await adminTabs.settings(box);
      } catch (ex) { toast(ex.message, 'err'); btn.disabled = false; }
    });
    $('#overtime-form', box).addEventListener('submit', async (e) => {
      e.preventDefault();
      try { App.settings = await api('/settings', { method: 'PUT', body: { overtime_multiplier: Number(e.target.elements.overtime_multiplier.value) } }); toast('Saved', 'ok'); }
      catch (ex) { toast(ex.message, 'err'); }
    });
  },

  async audit(box) {
    const rows = await api('/audit?limit=200');
    const short = (d) => { if (!d) return ''; const s = typeof d === 'string' ? d : JSON.stringify(d); return s.length > 90 ? s.slice(0, 90) + '…' : s; };
    box.innerHTML = `<p class="hint">The latest 200 changes to workers, wages, attendance, stock, sites and users. Tap a row for details.</p>
      <div class="table-wrap"><table><thead><tr><th>When</th><th>Who</th><th>Action</th><th>What</th><th>Details</th></tr></thead><tbody>
      ${rows.map((r, i) => `<tr data-i="${i}" style="cursor:pointer"><td>${esc(r.ts.replace('T', ' ').slice(0, 16))}</td><td>${esc(r.username)}</td><td><span class="chip">${esc(r.action)}</span></td><td>${esc(r.entity)} #${r.entity_id ?? ''}</td><td>${esc(short(r.details))}</td></tr>`).join('')}</tbody></table></div>`;
    box.onclick = (e) => {
      const tr = e.target.closest('tr[data-i]'); if (!tr) return;
      const r = rows[tr.dataset.i]; let d = r.details;
      try { d = JSON.stringify(JSON.parse(r.details), null, 2); } catch { /* plain text */ }
      modal(`${r.action} ${r.entity}`, `<dl class="kv"><dt>When</dt><dd>${esc(r.ts)}</dd><dt>Who</dt><dd>${esc(r.username)}</dd></dl><pre style="white-space:pre-wrap;overflow-wrap:anywhere;background:#fff;border:1px solid var(--line);border-radius:10px;padding:.8rem;font-size:.85rem">${esc(d || '(no details)')}</pre>`);
    };
  },
};
