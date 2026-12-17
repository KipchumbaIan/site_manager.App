'use strict';

const OfflineStore = (() => {
  const DB_NAME = 'site-manager-offline';
  const DB_VERSION = 1;
  const OFFLINE_SESSION_MAX_AGE = 7 * 24 * 60 * 60 * 1000;
  const MUTATIONS = [
    ['PUT', /^\/attendance\/sheet$/],
    ['POST', /^\/expenses$/],
    ['PATCH', /^\/expenses\/[^/]+$/],
    ['DELETE', /^\/expenses\/[^/]+$/],
    ['POST', /^\/materials$/],
    ['PATCH', /^\/materials\/[^/]+$/],
    ['POST', /^\/materials\/[^/]+\/transactions$/],
  ];
  let opening;
  let syncing = false;
  let usedCache = false;

  function database() {
    if (!opening) {
      opening = new Promise((resolve, reject) => {
        const request = indexedDB.open(DB_NAME, DB_VERSION);
        request.onupgradeneeded = () => {
          const db = request.result;
          db.createObjectStore('responses', { keyPath: 'key' });
          db.createObjectStore('outbox', { keyPath: 'id' });
          db.createObjectStore('mappings', { keyPath: 'tempId' });
        };
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
      });
    }
    return opening;
  }

  async function read(storeName, key) {
    const db = await database();
    return new Promise((resolve, reject) => {
      const request = db.transaction(storeName).objectStore(storeName).get(key);
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
  }

  async function write(storeName, value) {
    const db = await database();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(storeName, 'readwrite');
      tx.objectStore(storeName).put(value);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error);
    });
  }

  async function remove(storeName, key) {
    const db = await database();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(storeName, 'readwrite');
      tx.objectStore(storeName).delete(key);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error);
    });
  }

  async function all(storeName) {
    const db = await database();
    return new Promise((resolve, reject) => {
      const request = db.transaction(storeName).objectStore(storeName).getAll();
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
  }

  function userId() {
    return App.user?.id == null ? null : String(App.user.id);
  }

  function cacheKey(path) {
    const owner = userId() || `token:${store.get('token') || 'anonymous'}`;
    return `${owner}\n${path}`;
  }

  function supportsMutation(method, path) {
    return MUTATIONS.some(([verb, pattern]) => verb === method && pattern.test(path));
  }

  function newOperationId() {
    return crypto.randomUUID();
  }

  async function cacheResponse(path, value) {
    usedCache = false;
    const savedAt = Date.now();
    try {
      await write('responses', { key: cacheKey(path), path, owner: userId(), value, savedAt });
    } catch (error) {
      console.error('Unable to save offline data:', error);
    }
    return savedAt;
  }

  async function getCached(path) {
    try {
      const cached = await read('responses', cacheKey(path));
      if (!cached) {
        return { found: false, error: 'This data has not been synced to this device. Connect to the internet and try again.' };
      }
      if (path === '/auth/me' && Date.now() - cached.savedAt > OFFLINE_SESSION_MAX_AGE) {
        return { found: false, error: 'Your saved offline sign-in has expired. Connect to the internet and sign in again.' };
      }
      usedCache = true;
      return { found: true, value: await applyPending(path, cached.value, cached.savedAt), savedAt: cached.savedAt };
    } catch (error) {
      console.error('Unable to read offline data:', error);
      return { found: false, error: 'Offline data could not be opened on this device.' };
    }
  }

  async function queueForCurrentUser() {
    const owner = userId();
    if (!owner) return [];
    return (await all('outbox')).filter((item) => item.owner === owner && item.state !== 'discarded');
  }

  async function resolvePath(path) {
    const mappings = await all('mappings');
    let resolved = path;
    for (const mapping of mappings) {
      resolved = resolved.split(mapping.tempId).join(String(mapping.remoteId));
    }
    return resolved;
  }

  async function enqueue(operationId, method, path, body) {
    const owner = userId();
    if (!owner) throw new Error('Sign in while connected before recording offline changes.');

    const pathMatch = /^\/(expenses|materials)\/(local:[^/]+)$/.exec(path);
    if (pathMatch && (method === 'PATCH' || method === 'DELETE')) {
      const create = (await queueForCurrentUser()).find((item) =>
        item.method === 'POST' && item.path === `/${pathMatch[1]}` && item.localId === pathMatch[2] && item.state === 'pending');
      if (create) {
        if (method === 'DELETE') {
          const related = (await queueForCurrentUser()).filter((item) =>
            item.id === create.id || item.path.includes(pathMatch[2]));
          await Promise.all(related.map((item) => remove('outbox', item.id)));
          await notify();
          return { ok: true, queued: true };
        }
        create.body = { ...create.body, ...body };
        await write('outbox', create);
        await notify();
        return { ok: true, queued: true };
      }
    }

    if (method === 'PUT' && path === '/attendance/sheet') {
      const sameSheet = (await queueForCurrentUser()).find((item) =>
        item.method === method && item.path === path && item.body.site_id === body.site_id &&
        item.body.date === body.date && item.state === 'pending');
      if (sameSheet) await remove('outbox', sameSheet.id);
    }

    const localResourceId = method === 'POST' && (path === '/expenses' || path === '/materials')
      ? `local:${operationId}` : null;
    const item = {
      id: operationId,
      owner,
      method,
      path,
      body: body === undefined ? null : body,
      createdAt: Date.now(),
      state: 'pending',
      localId: localResourceId,
      error: '',
    };
    const queuedResponse = await responseForQueued(item);
    await write('outbox', item);
    await notify();
    return queuedResponse;
  }

  async function responseForQueued(item) {
    if (item.method === 'POST' && item.path === '/expenses') return { id: item.localId, queued: true };
    if (item.method === 'POST' && item.path === '/materials') return { id: item.localId, queued: true };
    if (item.path === '/attendance/sheet') {
      const count = item.body.entries.length;
      return { created: count, updated: 0, unchanged: 0, queued: true };
    }
    if (item.method === 'POST' && /\/transactions$/.test(item.path)) {
      const id = item.path.split('/')[2];
      const materials = await cachedMaterials(item.id, id);
      const material = materials.find((row) => String(row.id) === id);
      if (!material) throw new Error('Sync site materials while connected before recording a stock movement offline.');
      const sign = item.body.type === 'issued' ? -1 : 1;
      const quantity = Math.round((Number(material.quantity_in_stock) + sign * item.body.quantity) * 1000) / 1000;
      if (quantity < 0) throw new Error(`Not enough stock: only ${material.quantity_in_stock} ${material.unit} in stock.`);
      return { id: `local:${item.id}`, quantity_in_stock: quantity, low_stock: quantity < material.reorder_level, queued: true };
    }
    return { ok: true, queued: true };
  }

  async function cachedMaterials(excludeId, materialId) {
    const prefix = `${userId()}\n/materials?`;
    const caches = (await all('responses')).filter((item) => item.key.startsWith(prefix));
    for (const cached of caches) {
      const result = await applyPending(cached.path, cached.value, cached.savedAt, excludeId);
      if (result.some((row) => String(row.id) === materialId)) return result;
    }
    return [];
  }

  function activeAfter(item, savedAt) {
    return item.state !== 'complete' || item.completedAt > savedAt;
  }

  function matchesExpense(expense, params) {
    if (params.get('site_id') && String(expense.site_id) !== params.get('site_id')) return false;
    const date = expense.expense_date || expense.date;
    if (params.get('start') && date < params.get('start')) return false;
    if (params.get('end') && date > params.get('end')) return false;
    if (params.get('q')) {
      const text = `${expense.category} ${expense.description || ''} ${expense.reference || ''}`.toLowerCase();
      if (!text.includes(params.get('q').toLowerCase())) return false;
    }
    if (params.get('category') && expense.category.toLowerCase() !== params.get('category').toLowerCase()) return false;
    return true;
  }

  async function pendingOperations(path, savedAt, excludeId) {
    const ops = (await queueForCurrentUser()).filter((item) => activeAfter(item, savedAt))
      .sort((a, b) => a.createdAt - b.createdAt);
    const mappings = await all('mappings');
    return ops.map((item) => {
      let resolvedPath = item.path;
      for (const mapping of mappings) resolvedPath = resolvedPath.split(mapping.tempId).join(String(mapping.remoteId));
      const localMapping = mappings.find((mapping) => mapping.tempId === item.localId);
      return { ...item, resolvedPath, resolvedLocalId: localMapping?.remoteId };
    }).filter((item) => {
      if (item.id === excludeId) return false;
      if (path.startsWith('/attendance/sheet?')) {
        const params = new URLSearchParams(path.split('?')[1]);
        return item.method === 'PUT' && item.path === '/attendance/sheet' &&
          item.body.site_id === Number(params.get('site_id')) && item.body.date === params.get('date');
      }
      if (path.startsWith('/expenses?')) return item.path.startsWith('/expenses');
      if (path.startsWith('/materials?')) return item.path.startsWith('/materials');
      return item.resolvedPath === path;
    });
  }

  async function applyPending(path, original, savedAt = 0, excludeId = null) {
    const ops = await pendingOperations(path, savedAt, excludeId);
    if (!ops.length) return original;
    const value = JSON.parse(JSON.stringify(original));

    if (path.startsWith('/expenses?') && value && Array.isArray(value.expenses)) {
      const params = new URLSearchParams(path.split('?')[1]);
      for (const op of ops) {
        const expenseId = op.resolvedPath.split('/')[2];
        if (op.method === 'POST' && op.path === '/expenses') {
          const body = op.body;
          const expense = {
            ...body, id: op.resolvedLocalId || op.localId || op.id, expense_date: body.expense_date, date: body.expense_date,
            site_name: App.sites.find((site) => String(site.id) === String(body.site_id))?.name || '',
            created_by_name: App.user?.full_name || '', paid_by_name: '', paid_on: null, _offlinePending: true,
          };
          if (matchesExpense(expense, params) && !value.expenses.some((row) => String(row.id) === String(expense.id))) {
            value.expenses.unshift(expense);
          }
        } else if (op.method === 'PATCH') {
          value.expenses = value.expenses.map((row) => String(row.id) === expenseId
            ? { ...row, ...op.body, expense_date: op.body.expense_date || row.expense_date, date: op.body.expense_date || row.expense_date, _offlinePending: true }
            : row);
        } else if (op.method === 'DELETE') {
          value.expenses = value.expenses.filter((row) => String(row.id) !== expenseId);
        }
      }
      value.expenses = value.expenses.filter((row) => matchesExpense(row, params));
      value.total = value.expenses.reduce((total, row) => total + Number(row.amount || 0), 0).toFixed(2);
      return value;
    }

    if (path.startsWith('/materials?') && Array.isArray(value)) {
      const params = new URLSearchParams(path.split('?')[1]);
      for (const op of ops) {
        if (op.method === 'POST' && op.path === '/materials') {
          const body = op.body;
          const row = {
            id: op.resolvedLocalId || op.localId || op.id, site_id: body.site_id, site_name: App.sites.find((site) => String(site.id) === String(body.site_id))?.name || '',
            name: body.name, unit: body.unit, quantity_in_stock: body.initial_quantity,
            initial_quantity: body.initial_quantity, reorder_level: body.reorder_level, unit_cost: body.unit_cost,
            low_stock: body.initial_quantity < body.reorder_level, stock_value: body.unit_cost == null ? null : String(body.initial_quantity * body.unit_cost),
            _offlinePending: true,
          };
          if (!value.some((material) => String(material.id) === String(row.id))) value.push(row);
        } else {
          const id = op.resolvedPath.split('/')[2];
          const row = value.find((material) => String(material.id) === id);
          if (!row) continue;
          if (op.method === 'PATCH') {
            Object.assign(row, op.body, { _offlinePending: true });
            row.low_stock = Number(row.quantity_in_stock) < Number(row.reorder_level);
            row.stock_value = row.unit_cost == null ? null : String(row.quantity_in_stock * row.unit_cost);
          }
          if (op.method === 'POST' && /\/transactions$/.test(op.path)) {
            const change = op.body.type === 'issued' ? -1 : 1;
            row.quantity_in_stock = Math.round((Number(row.quantity_in_stock) + change * op.body.quantity) * 1000) / 1000;
            row.low_stock = row.quantity_in_stock < row.reorder_level;
            row.stock_value = row.unit_cost == null ? null : String(row.quantity_in_stock * row.unit_cost);
            row._offlinePending = true;
          }
        }
      }
      return value.filter((row) => (!params.get('site_id') || String(row.site_id) === params.get('site_id')) &&
        (!params.get('q') || row.name.toLowerCase().includes(params.get('q').toLowerCase())) &&
        (params.get('low_only') !== 'true' || row.low_stock));
    }

    if (path.startsWith('/attendance/sheet?') && value && Array.isArray(value.employees)) {
      for (const op of ops) {
        for (const entry of op.body.entries) {
          const row = value.employees.find((employee) => Number(employee.employee_id) === entry.employee_id);
          if (!row) continue;
          row.status = entry.status;
          row.overtime_hours = entry.overtime_hours;
          row.notes = entry.notes || '';
          const base = entry.status === 'present' ? Number(row.daily_wage)
            : entry.status === 'half_day' ? Number(row.daily_wage) / 2 : 0;
          row.pay = (base + (entry.status === 'absent' ? 0 : Number(row.daily_wage) / 8 *
            Number(value.overtime_multiplier || 1.5) * Number(entry.overtime_hours || 0))).toFixed(2);
          row._offlinePending = true;
        }
      }
      value.marked = value.employees.filter((employee) => employee.status).length;
    }
    return value;
  }

  async function notify() {
    window.dispatchEvent(new CustomEvent('site-manager-offline-change'));
  }

  async function clearCache(owner, token) {
    try {
      const responses = await all('responses');
      const owned = new Set([owner == null ? null : String(owner)]);
      await Promise.all(responses.filter((item) =>
        owned.has(item.owner) || token && item.key.startsWith(`token:${token}\n`))
        .map((item) => remove('responses', item.key)));
    } catch (error) {
      console.error('Unable to clear cached user data:', error);
    }
  }

  async function sync() {
    if (syncing || !navigator.onLine || !App.token || !userId()) return;
    syncing = true;
    try {
      const ops = (await queueForCurrentUser()).sort((a, b) => a.createdAt - b.createdAt);
      for (const item of ops) {
        if (item.state === 'complete' || item.state === 'discarded') continue;
        if (item.state === 'blocked') break;
        const path = await resolvePath(item.path);
        const headers = { Authorization: 'Bearer ' + App.token, 'Idempotency-Key': item.id };
        if (item.body !== null) headers['Content-Type'] = 'application/json';
        let response;
        try {
          response = await fetch((window.SITE_MANAGER_API_BASE || '') + '/api' + path, {
            method: item.method, headers, body: item.body === null ? undefined : JSON.stringify(item.body),
          });
        } catch {
          break;
        }
        if (!response.ok) {
          let message = `Sync failed (${response.status})`;
          try { message = errorText((await response.json()).detail); } catch { /* use the status text */ }
          item.state = 'blocked';
          item.error = message;
          await write('outbox', item);
          break;
        }
        let result = {};
        if (response.status !== 204) {
          try { result = await response.json(); } catch { result = {}; }
        }
        if (item.localId && result.id != null) {
          await write('mappings', { tempId: item.localId, remoteId: result.id });
        }
        item.state = 'complete';
        item.completedAt = Date.now();
        item.error = '';
        await write('outbox', item);
      }
    } finally {
      syncing = false;
      await notify();
    }
  }

  async function retry(id) {
    const item = await read('outbox', id);
    if (!item || item.owner !== userId()) return;
    item.state = 'pending';
    item.error = '';
    await write('outbox', item);
    await sync();
  }

  async function prefetchForOffline() {
    if (!navigator.onLine) throw new Error('Connect to the internet before preparing offline data.');
    const today = App.today;
    const start = `${today.slice(0, 7)}-01`;
    const allSitesReport = await api(`/reports/payroll?period=monthly&date=${today}`);
    const paths = [
      '/auth/me', '/sites', '/departments', '/settings', '/dashboard',
      '/employees?status=active',
      '/materials',
      `/expenses?start=${start}&end=${today}`,
      `/materials/report/summary?start=${start}&end=${today}`,
      `/payments?start=${allSitesReport.start}&end=${allSitesReport.end}`,
    ];
    for (const site of App.sites) {
      const siteId = site.id;
      paths.push(
        `/employees?site_id=${siteId}&status=active`,
        `/attendance/sheet?site_id=${siteId}&date=${today}`,
        `/materials?site_id=${siteId}`,
        `/expenses?site_id=${siteId}&start=${start}&end=${today}`,
        `/materials/report/summary?start=${start}&end=${today}&site_id=${siteId}`,
      );
      const report = await api(`/reports/payroll?period=monthly&date=${today}&site_id=${siteId}`);
      paths.push(`/payments?start=${report.start}&end=${report.end}&site_id=${siteId}`);
    }
    for (const path of paths) await api(path);
    return App.sites.length;
  }

  async function discard(id) {
    const item = await read('outbox', id);
    if (!item || item.owner !== userId()) return;
    item.state = 'discarded';
    await write('outbox', item);
    await notify();
  }

  async function renderStatus() {
    const banner = $('#sync-status');
    if (!banner) return;
    let items;
    try {
      items = await queueForCurrentUser();
    } catch (error) {
      console.error('Unable to read offline changes:', error);
      banner.hidden = false;
      $('#sync-message', banner).textContent = 'Offline storage is unavailable on this device.';
      $('#sync-now', banner).hidden = true;
      return;
    }
    $('#sync-now', banner).hidden = false;
    const active = items.filter((item) => item.state !== 'complete');
    const blocked = active.some((item) => item.state === 'blocked');
    const offline = !navigator.onLine;
    banner.hidden = !offline && active.length === 0;
    if (banner.hidden) return;
    $('#sync-message', banner).textContent = blocked
      ? `${active.length} change${active.length === 1 ? '' : 's'} need attention before syncing.`
      : offline
        ? `Offline${active.length ? ` · ${active.length} change${active.length === 1 ? '' : 's'} saved on this device` : ' · showing previously synced data'}.`
        : `${active.length} change${active.length === 1 ? '' : 's'} waiting to sync.`;
    $('#sync-now', banner).textContent = blocked ? 'Review' : 'Sync now';
    $('#sync-now', banner).onclick = async () => {
      if (!blocked && navigator.onLine) await sync();
      await showQueue();
    };
  }

  async function showQueue() {
    const items = (await queueForCurrentUser()).sort((a, b) => a.createdAt - b.createdAt);
    const body = items.length ? items.map((item) => `
      <article class="card">
        <b>${esc(item.path.includes('/attendance') ? 'Attendance' : item.path.includes('/expenses') ? 'Expense' : 'Materials')}</b>
        <small>${new Date(item.createdAt).toLocaleString()}</small>
        <p>${item.state === 'blocked' ? esc(item.error) : item.state === 'complete' ? 'Synced' : 'Waiting for internet'}</p>
        ${item.state === 'blocked' ? `<div class="btn-row"><button class="btn small primary" data-retry="${esc(item.id)}">Retry</button><button class="btn small danger" data-discard="${esc(item.id)}">Discard</button></div>` : ''}
      </article>`).join('') : '<p class="empty">No changes waiting to sync.</p>';
    const box = modal('Offline changes', body);
    box.el.addEventListener('click', async (event) => {
      const retryButton = event.target.closest('[data-retry]');
      const discardButton = event.target.closest('[data-discard]');
      if (retryButton) {
        await retry(retryButton.dataset.retry);
        box.close();
        await showQueue();
      } else if (discardButton) {
        if (await confirmBox('Discard this change saved on the device?', { ok: 'Discard', danger: true })) {
          await discard(discardButton.dataset.discard);
          box.close();
          await showQueue();
        }
      }
    });
  }

  window.addEventListener('online', sync);
  window.addEventListener('online', renderStatus);
  window.addEventListener('offline', renderStatus);
  window.addEventListener('site-manager-offline-change', renderStatus);
  return {
    supportsMutation, newOperationId, cacheResponse, getCached, enqueue, applyPending,
    sync, clearCache, showQueue, renderStatus, prefetchForOffline, usingCachedData: () => usedCache,
  };
})();
