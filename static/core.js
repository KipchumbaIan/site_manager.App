'use strict';
/* Core: helpers, API client, modals, toasts, app shell and router. Pages register themselves in App.pages. */
const App = { token: null, user: null, sites: [], deps: [], settings: {}, today: '', pages: {}, dirty: null };

/* ---------- small helpers ---------- */
const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const kes = (n) => 'KES ' + Number(n || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const num = (n, d = 2) => Number(n || 0).toLocaleString('en-US', { minimumFractionDigits: 0, maximumFractionDigits: d });
const addDays = (iso, n) => { const d = new Date(iso + 'T00:00:00Z'); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
const fmtDate = (iso) => new Date(iso + 'T00:00:00Z').toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
const fmtShort = (iso) => new Date(iso + 'T00:00:00Z').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
const todayInNairobi = () => {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Africa/Nairobi', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(new Date()).map((part) => [part.type, part.value]));
  return `${parts.year}-${parts.month}-${parts.day}`;
};
const rangeLabel = (a, b) => (a === b ? fmtShort(a) : `${fmtShort(a)} to ${fmtShort(b)}`);
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode: stay signed in for this tab only */ } },
  del(k) { try { localStorage.removeItem(k); } catch { /* ignore */ } },
};
const isAdmin = () => App.user && App.user.role === 'admin';
const ROLE = { admin: 'Admin', site_manager: 'Site Manager' };
const STATUS = { present: 'Present', half_day: 'Half-day', absent: 'Absent' };
const loading = () => '<p class="empty">Loading…</p>';

/* ---------- API ---------- */
function niceField(name) {
  const s = String(name).replace(/_/g, ' ');
  return s.charAt(0).toUpperCase() + s.slice(1);
}
function errorText(detail) {
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => {
      const field = (d.loc || []).filter((x) => x !== 'body' && x !== 'query' && typeof x === 'string').pop();
      const msg = String(d.msg || 'is not valid').replace(/^Value error, /, '');
      return field ? `${niceField(field)}: ${msg}` : msg;
    }).join('. ');
  }
  return 'Something went wrong';
}
async function api(path, { method = 'GET', body, raw = false } = {}) {
  const headers = {};
  if (App.token) headers.Authorization = 'Bearer ' + App.token;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const operationId = OfflineStore.supportsMutation(method, path) ? OfflineStore.newOperationId() : null;
  if (operationId) headers['Idempotency-Key'] = operationId;
  if (!navigator.onLine && operationId) return OfflineStore.enqueue(operationId, method, path, body);
  let res;
  try {
    if (!navigator.onLine && method === 'GET') throw new TypeError('Offline');
    if (method === 'GET' && App.user) await OfflineStore.sync();
    res = await fetch((window.SITE_MANAGER_API_BASE || '') + '/api' + path, {
      method, headers, body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (error) {
    if (method === 'GET') {
      const cached = await OfflineStore.getCached(path);
      if (cached.found) return cached.value;
      throw new Error(cached.error || 'No connection. Check your internet and try again.');
    }
    if (operationId) return OfflineStore.enqueue(operationId, method, path, body);
    throw new Error('No connection. Check your internet and try again.');
  }
  if (res.status === 401 && !path.startsWith('/auth/login')) {
    signOut(true);
    throw new Error('Please sign in again');
  }
  if (!res.ok) {
    let msg = 'Something went wrong (' + res.status + ')';
    try { msg = errorText((await res.json()).detail); } catch { /* keep default */ }
    throw new Error(msg);
  }
  if (raw) return res;
  const result = await res.json();
  if (method === 'GET') {
    const savedAt = await OfflineStore.cacheResponse(path, result);
    return OfflineStore.applyPending(path, result, savedAt);
  }
  return result;
}
async function download(path) {
  const res = await api(path, { raw: true });
  const blob = await res.blob();
  const m = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') || '');
  const filename = m ? m[1] : 'download';
  if (window.SITE_MANAGER_NATIVE) {
    if (!window.NativeFileDownloads) throw new Error('File sharing is unavailable. Please update the app and try again.');
    await window.NativeFileDownloads.save(blob, filename);
    return;
  }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 15000);
}
const qs = (o) => Object.entries(o).filter(([, v]) => v !== '' && v != null && v !== false).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&');

/* ---------- toasts, modals ---------- */
function toast(msg, kind = '') {
  const t = document.createElement('div');
  t.className = 'toast ' + kind;
  t.setAttribute('role', kind === 'err' ? 'alert' : 'status');
  t.textContent = msg;
  $('#toasts').appendChild(t);
  setTimeout(() => t.remove(), kind === 'err' ? 6000 : 3200);
}
function modal(title, bodyHtml) {
  const prevFocus = document.activeElement;
  const ov = document.createElement('div');
  ov.className = 'overlay';
  ov.innerHTML = `<div class="sheet" role="dialog" aria-modal="true" aria-label="${esc(title)}">
    <header><h2>${esc(title)}</h2><button class="icon-btn" data-close aria-label="Close">&times;</button></header>
    <div class="sheet-body">${bodyHtml}</div></div>`;
  const close = () => { ov.remove(); document.removeEventListener('keydown', onKey); if (prevFocus && prevFocus.focus) prevFocus.focus(); };
  const onKey = (e) => { if (e.key === 'Escape') close(); };
  ov.addEventListener('click', (e) => { if (e.target === ov || e.target.closest('[data-close]')) close(); });
  document.addEventListener('keydown', onKey);
  document.body.appendChild(ov);
  const first = $('input:not([type=hidden]), select, textarea', ov);
  if (first && !('ontouchstart' in window)) first.focus();
  return { el: ov, body: $('.sheet-body', ov), close };
}
function confirmBox(message, { ok = 'Yes', danger = false } = {}) {
  return new Promise((resolve) => {
    const m = modal('Please confirm', `<p>${esc(message)}</p><div class="btn-row">
      <button class="btn ${danger ? 'danger solid' : 'primary'}" data-ok>${esc(ok)}</button><button class="btn" data-no>Cancel</button></div>`);
    let done = false;
    const finish = (v) => { if (!done) { done = true; m.close(); resolve(v); } };
    $('[data-ok]', m.el).onclick = () => finish(true);
    $('[data-no]', m.el).onclick = () => finish(false);
    m.el.addEventListener('click', (e) => { if (e.target === m.el || e.target.closest('[data-close]')) finish(false); });
  });
}

/* ---------- form builders ---------- */
const fld = (label, inner, hint = '') => `<label class="fld"><span>${esc(label)}</span>${inner}${hint ? `<small>${esc(hint)}</small>` : ''}</label>`;
const input = (name, o = {}) => `<input name="${name}" type="${o.type || 'text'}" value="${esc(o.value ?? '')}" ${o.required ? 'required' : ''} ${o.attrs || ''}>`;
const select = (name, opts, value, attrs = '') => `<select name="${name}" ${attrs}>${opts.map(([v, l]) => `<option value="${esc(v)}" ${String(v) === String(value) ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
const isSiteActive = (site) => !!site && site.is_active !== false && site.is_active !== 0;
const siteOpts = (all = false, activeOnly = false) => {
  const sites = activeOnly ? App.sites.filter(isSiteActive) : App.sites;
  return (all && sites.length > 1 ? [['', 'All sites']] : []).concat(sites.map((s) =>
    [s.id, s.name + (!isSiteActive(s) ? ' (deactivated)' : s.status === 'completed' ? ' (completed)' : '')]));
};
const deptOpts = (siteId, placeholder = '') => (placeholder ? [['', placeholder]] : []).concat(App.deps.filter((d) => String(d.site_id) === String(siteId)).map((d) => [d.id, d.name]));
function linkSiteDept(form, siteName = 'site_id', deptName = 'department_id', placeholder = '') {
  const s = form.elements[siteName], d = form.elements[deptName];
  if (!s || !d) return;
  s.addEventListener('change', () => {
    d.innerHTML = deptOpts(s.value, placeholder).map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join('');
  });
}

/** Open a form in a sheet. onSubmit(values) may throw; its message is shown and the sheet stays open. */
function formModal(title, fieldsHtml, submitLabel, onSubmit, { onMount, danger } = {}) {
  const m = modal(title, `<form novalidate>${fieldsHtml}<div class="form-error" hidden role="alert"></div>
    <div class="btn-row"><button class="btn ${danger ? 'danger solid' : 'primary'}" type="submit">${esc(submitLabel)}</button>
    <button class="btn" type="button" data-close>Cancel</button></div></form>`);
  const form = $('form', m.el);
  linkSiteDept(form);
  if (onMount) onMount(form, m);
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!form.reportValidity()) return;
    const btn = $('[type=submit]', form), err = $('.form-error', form);
    btn.disabled = true; err.hidden = true;
    try {
      await onSubmit(Object.fromEntries(new FormData(form)), form);
      m.close();
    } catch (ex) {
      err.textContent = ex.message; err.hidden = false; btn.disabled = false;
      err.scrollIntoView({ block: 'nearest' });
    }
  });
  return m;
}

/* ---------- shell ---------- */
const ICON = {
  dashboard: '<path d="M3.5 3.5h7v7h-7zM13.5 3.5h7v4h-7zM13.5 10.5h7v10h-7zM3.5 13.5h7v7h-7z"/>',
  employees: '<circle cx="9" cy="8" r="3.4"/><path d="M2.8 20c0-3.5 2.8-5.8 6.2-5.8s6.2 2.3 6.2 5.8"/><path d="M16 4.7a3.4 3.4 0 010 6.6M18.2 14.6c1.9.6 3.2 2.3 3.2 5.4"/>',
  attendance: '<rect x="3.5" y="3.5" width="17" height="17" rx="2.5"/><path d="M8 12.4l3 3 5-6"/>',
  reports: '<path d="M5.5 3.5h9l4 4v13h-13z"/><path d="M8.5 16.5v-3M12 16.5v-6M15.5 16.5v-4"/>',
  materials: '<path d="M3.5 7.5L12 3.5l8.5 4v9L12 20.5l-8.5-4z"/><path d="M3.5 7.5L12 11.5l8.5-4M12 11.5v9"/>',
  expenses: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 9h18M7 15h4M15 15h2"/>',
  admin: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
};
const NAV = [['dashboard', 'Dashboard'], ['employees', 'Workers'], ['attendance', 'Attendance'], ['reports', 'Payroll'], ['materials', 'Materials'], ['expenses', 'Expenses'], ['admin', 'Admin']];
const LOGO = '<svg class="logo" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="7" fill="#1c2b36"/><path d="M6 22h20M9 22v-6h14v6M12 16v-4h8v4" fill="none" stroke="#f2a900" stroke-width="2.4" stroke-linejoin="round"/></svg>';

function renderShell() {
  const items = NAV.filter(([k]) => k !== 'admin' || isAdmin());
  $('#app').innerHTML = `
    <div class="topbar"><div class="brand">${LOGO}<span>Site Manager</span></div><span class="spacer"></span>
      <button class="userbtn" id="userbtn" aria-label="Account menu">${esc(App.user.full_name)}</button></div>
    <div class="sync-banner" id="sync-status" role="status" aria-live="polite" hidden>
      <span id="sync-message"></span><button class="btn small" id="sync-now">Sync now</button></div>
    <nav class="nav" aria-label="Main">${items.map(([k, label]) => `<a href="#/${k}" data-nav="${k}"><svg viewBox="0 0 24 24" aria-hidden="true">${ICON[k]}</svg><span>${label}</span></a>`).join('')}</nav>
    <main id="view" tabindex="-1"></main>`;
  $('#userbtn').onclick = accountSheet;
  OfflineStore.renderStatus();
}

function accountSheet() {
  const m = modal('Account', `<dl class="kv"><dt>Name</dt><dd>${esc(App.user.full_name)}</dd><dt>Login</dt><dd>${esc(App.user.username)}</dd>
    <dt>Role</dt><dd>${ROLE[App.user.role]}</dd></dl>
    <div class="btn-row" style="margin-bottom:1rem"><button class="btn primary" type="button" id="offline-download">Prepare offline data</button>
      <button class="btn" type="button" id="offline-queue">Offline changes</button></div>
    <form novalidate><h3>Change password</h3><p class="hint">At least 8 characters.</p>
    ${fld('Current password', input('current_password', { type: 'password', required: true, attrs: 'autocomplete="current-password"' }))}
    ${fld('New password', input('new_password', { type: 'password', required: true, attrs: 'minlength="8" autocomplete="new-password"' }))}
    <div class="form-error" hidden role="alert"></div>
    <div class="btn-row"><button class="btn primary" type="submit">Change password</button><button class="btn danger" type="button" id="signout">Sign out</button></div></form>`);
  $('#signout', m.el).onclick = () => { m.close(); signOut(); };
  $('#offline-queue', m.el).onclick = () => OfflineStore.showQueue();
  $('#offline-download', m.el).onclick = async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const siteCount = await OfflineStore.prefetchForOffline();
      toast(`Offline data prepared for ${siteCount} site${siteCount === 1 ? '' : 's'}.`, 'ok');
    } catch (error) {
      toast(error.message, 'err');
    } finally {
      button.disabled = false;
    }
  };
  const form = $('form', m.el);
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!form.reportValidity()) return;
    try { await api('/auth/change-password', { method: 'POST', body: Object.fromEntries(new FormData(form)) }); m.close(); toast('Password changed', 'ok'); }
    catch (ex) { const er = $('.form-error', form); er.textContent = ex.message; er.hidden = false; }
  });
}

/* ---------- login ---------- */
function renderLocalSetup() {
  $('#app').innerHTML = `<div class="login"><form class="box" id="local-setup-form" novalidate>${LOGO}
    <h1>Set up Site Manager</h1><p>This standalone app keeps its data on this PC. Create the first Admin account to begin.</p>
    ${fld('Admin full name', input('full_name', { required: true, attrs: 'maxlength="100" autocomplete="name"' }))}
    ${fld('Admin username', input('username', { required: true, attrs: 'minlength="3" maxlength="40" pattern="[A-Za-z0-9._-]+"' }))}
    ${fld('Password', input('password', { type: 'password', required: true, attrs: 'minlength="12" maxlength="200" autocomplete="new-password"' }))}
    ${fld('Confirm password', input('confirm_password', { type: 'password', required: true, attrs: 'minlength="12" maxlength="200" autocomplete="new-password"' }))}
    <div class="form-error" role="alert" hidden></div>
    <button class="btn primary block" type="submit">Create Admin account</button></form></div>`;
  const form = $('#local-setup-form');
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!form.reportValidity()) return;
    const values = Object.fromEntries(new FormData(form));
    const button = $('[type=submit]', form), error = $('.form-error', form);
    if (values.password !== values.confirm_password) {
      error.textContent = 'Passwords do not match.';
      error.hidden = false;
      return;
    }
    button.disabled = true; error.hidden = true;
    try {
      const { token } = await api('/auth/setup', { method: 'POST', body: {
        username: values.username, full_name: values.full_name, password: values.password,
      } });
      App.token = token; store.set('token', token);
      await start();
    } catch (ex) {
      error.textContent = ex.message;
      error.hidden = false;
      button.disabled = false;
    }
  });
  $('input[name=full_name]', form).focus();
}

function renderLogin(message = '', success = false) {
  $('#app').innerHTML = `<div class="login"><form class="box" novalidate>${LOGO}<h1>Site Manager</h1><p>Sign in to continue</p>
    ${fld('Username', input('username', { required: true, attrs: 'autocomplete="username" autocapitalize="none" autocorrect="off"' }))}
    <div class="fld"><label for="login-password"><span>Password</span></label>
      <div class="password-field">${input('password', { type: 'password', required: true, attrs: 'id="login-password" autocomplete="current-password"' })}
        <button class="password-toggle" type="button" aria-controls="login-password" aria-label="Show password">Show</button></div>
    </div>
    <div class="${success ? 'form-success' : 'form-error'}" role="${success ? 'status' : 'alert'}" ${message ? '' : 'hidden'}>${esc(message)}</div>
    <button class="btn primary block" type="submit">Sign in</button>
    <button class="forgot-link" id="forgot-password" type="button">Forgot password?</button></form></div>`;
  const form = $('form');
  const password = $('#login-password', form), toggle = $('.password-toggle', form);
  toggle.addEventListener('click', () => {
    const show = password.type === 'password';
    password.type = show ? 'text' : 'password';
    toggle.textContent = show ? 'Hide' : 'Show';
    toggle.setAttribute('aria-label', `${show ? 'Hide' : 'Show'} password`);
  });
  $('#forgot-password', form).addEventListener('click', renderForgotPassword);
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!form.reportValidity()) return;
    const btn = $('[type=submit]', form), err = $('.form-error', form);
    btn.disabled = true; err.hidden = true;
    try {
      const { token } = await api('/auth/login', { method: 'POST', body: Object.fromEntries(new FormData(form)) });
      App.token = token; store.set('token', token);
      await start();
    } catch (ex) { err.textContent = ex.message; err.hidden = false; btn.disabled = false; }
  });
  const u = $('input[name=username]'); if (u) u.focus();
}

function renderForgotPassword() {
  $('#app').innerHTML = `<div class="login"><form class="box" id="forgot-password-form" novalidate>${LOGO}
    <h1>Reset password</h1><p>Enter the administrator email address to receive a reset link.</p>
    ${fld('Email address', input('email', { type: 'email', required: true, attrs: 'autocomplete="email"' }))}
    <div class="form-error" role="alert" hidden></div>
    <div class="form-success" role="status" hidden></div>
    <button class="btn primary block" type="submit">Send reset link</button>
    <button class="forgot-link" id="back-to-login" type="button">Back to sign in</button></form></div>`;
  const form = $('#forgot-password-form');
  $('#back-to-login', form).addEventListener('click', () => renderLogin());
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!form.reportValidity()) return;
    const button = $('[type=submit]', form), error = $('.form-error', form), success = $('.form-success', form);
    button.disabled = true; error.hidden = true; success.hidden = true;
    try {
      const result = await api('/auth/forgot-password', {
        method: 'POST', body: Object.fromEntries(new FormData(form)),
      });
      success.textContent = result.message;
      success.hidden = false;
    } catch (ex) {
      error.textContent = ex.message;
      error.hidden = false;
      button.disabled = false;
    }
  });
  $('input[name=email]', form).focus();
}

function renderPasswordReset(token) {
  $('#app').innerHTML = `<div class="login"><form class="box" id="reset-password-form" novalidate>${LOGO}
    <h1>Choose a new password</h1><p>Use at least 12 characters.</p>
    ${fld('New password', input('new_password', { type: 'password', required: true, attrs: 'minlength="12" autocomplete="new-password"' }))}
    ${fld('Confirm new password', input('confirm_password', { type: 'password', required: true, attrs: 'minlength="12" autocomplete="new-password"' }))}
    <div class="form-error" role="alert" hidden></div>
    <button class="btn primary block" type="submit">Reset password</button>
    <button class="forgot-link" id="back-to-login" type="button">Back to sign in</button>
  </form></div>`;
  const form = $('#reset-password-form');
  $('#back-to-login', form).addEventListener('click', () => {
    history.replaceState(null, '', location.pathname);
    renderLogin();
  });
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!form.reportValidity()) return;
    const values = Object.fromEntries(new FormData(form));
    const button = $('[type=submit]', form), error = $('.form-error', form);
    if (values.new_password !== values.confirm_password) {
      error.textContent = 'Passwords do not match.';
      error.hidden = false;
      return;
    }
    button.disabled = true; error.hidden = true;
    try {
      await api('/auth/reset-password', { method: 'POST', body: { token, new_password: values.new_password } });
      history.replaceState(null, '', location.pathname);
      renderLogin('Password reset. Sign in with your new password.', true);
    } catch (ex) {
      error.textContent = ex.message;
      error.hidden = false;
      button.disabled = false;
    }
  });
}

async function signOut(expired = false) {
  if (!expired && App.token) { try { await api('/auth/logout', { method: 'POST' }); } catch { /* already invalid */ } }
  await OfflineStore.clearCache(App.user?.id, App.token);
  App.token = null; App.user = null; App.dirty = null;
  store.del('token');
  location.hash = '';
  renderLogin(expired ? 'Your session ended. Please sign in again.' : '');
}

/* ---------- router ---------- */
function parseHash() {
  const [path, query = ''] = location.hash.replace(/^#\/?/, '').split('?');
  return { page: path || 'dashboard', params: Object.fromEntries(new URLSearchParams(query)) };
}
let routeSeq = 0;
async function route() {
  if (!App.user) return;
  const { page, params } = parseHash();
  const name = App.pages[page] && (page !== 'admin' || isAdmin()) ? page : 'dashboard';
  $$('.nav a').forEach((a) => (a.getAttribute('data-nav') === name ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')));
  // A fresh element each time drops the previous page's event listeners.
  const old = $('#view');
  const view = old.cloneNode(false);
  old.replaceWith(view);
  const mine = ++routeSeq;
  view.innerHTML = loading();
  try {
    await App.pages[name](view, params, () => mine === routeSeq);
  } catch (ex) {
    if (mine !== routeSeq) return;
    view.innerHTML = `<div class="card"><h3>Could not load this page</h3><p>${esc(ex.message)}</p><button class="btn" id="retry">Try again</button></div>`;
    $('#retry').onclick = route;
  }
  window.scrollTo(0, 0);
}
window.addEventListener('hashchange', async (e) => {
  if (App.dirty && !(await confirmBox('You have unsaved changes. Leave without saving?', { ok: 'Leave', danger: true }))) {
    const i = e.oldURL.indexOf('#');
    history.replaceState(null, '', i < 0 ? '#/dashboard' : e.oldURL.slice(i));
    return;
  }
  App.dirty = null;
  route();
});

async function loadRefs() {
  const [sites, deps, settings] = await Promise.all([api('/sites'), api('/departments'), api('/settings')]);
  App.sites = sites; App.deps = deps; App.settings = settings;
}
async function start() {
  const me = await api('/auth/me');
  App.user = me;
  App.today = (!navigator.onLine || OfflineStore.usingCachedData())
    ? todayInNairobi()
    : me.today;
  await loadRefs();
  renderShell();
  await route();
}
window.addEventListener('beforeunload', (e) => { if (App.dirty) { e.preventDefault(); e.returnValue = ''; } });
