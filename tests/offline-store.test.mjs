import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createContext, runInContext } from 'node:vm';
import { test } from 'node:test';

const source = await readFile(new URL('../static/offline.js', import.meta.url), 'utf8');

function createHarness() {
  const data = new Map();
  let nextId = 1;
  const db = {
    createObjectStore(name, options) {
      data.set(name, { keyPath: options.keyPath, records: new Map() });
    },
    transaction(name) {
      const tx = {};
      const store = data.get(name);
      tx.objectStore = () => {
          return {
            get(key) {
              const request = {};
              setTimeout(() => {
                request.result = store.records.get(key);
                request.onsuccess?.();
              }, 0);
              return request;
            },
            getAll() {
              const request = {};
              setTimeout(() => {
                request.result = [...store.records.values()];
                request.onsuccess?.();
              }, 0);
              return request;
            },
            put(value) {
              store.records.set(value[store.keyPath], value);
              setTimeout(() => tx.oncomplete?.(), 0);
            },
            delete(key) {
              store.records.delete(key);
              setTimeout(() => tx.oncomplete?.(), 0);
            },
          };
      };
      return tx;
    },
  };
  const context = {
    App: { user: { id: 5, full_name: 'Test Admin' }, token: 'test-token', sites: [{ id: 1, name: 'Site One' }] },
    store: { get: () => 'test-token' },
    api: async () => ({ start: '2026-03-01', end: '2026-03-10' }),
    indexedDB: {
      open() {
        const request = {};
        setTimeout(() => {
          request.result = db;
          request.onupgradeneeded?.();
          request.onsuccess?.();
        }, 0);
        return request;
      },
    },
    crypto: { randomUUID: () => `00000000-0000-4000-8000-${String(nextId++).padStart(12, '0')}` },
    navigator: { onLine: false },
    window: { addEventListener() {}, dispatchEvent() {} },
    CustomEvent: class {},
    URLSearchParams,
    console,
    setTimeout,
  };
  context.globalThis = context;
  const sandbox = createContext(context);
  runInContext(`${source}\nglobalThis.offline = OfflineStore;`, sandbox);
  return sandbox;
}

test('queued expenses appear in cached lists and recompute totals', async () => {
  const sandbox = createHarness();
  const offline = sandbox.offline;
  const path = '/expenses?site_id=1&start=2026-01-01&end=2026-12-31';
  await offline.cacheResponse(path, { expenses: [], total: '0.00' });

  const result = await offline.enqueue('00000000-0000-4000-8000-000000000001', 'POST', '/expenses', {
    site_id: 1,
    expense_date: '2026-03-10',
    category: 'Fuel',
    amount: 125.5,
    payment_method: 'cash',
  });
  const cached = await offline.getCached(path);

  assert.equal(result.queued, true);
  assert.equal(cached.value.expenses.length, 1);
  assert.equal(cached.value.expenses[0]._offlinePending, true);
  assert.equal(cached.value.total, '125.50');
});

test('queued attendance updates the cached sheet and wage estimate', async () => {
  const sandbox = createHarness();
  const offline = sandbox.offline;
  const path = '/attendance/sheet?site_id=1&date=2026-03-10';
  await offline.cacheResponse(path, {
    site_id: 1,
    date: '2026-03-10',
    overtime_multiplier: 1.5,
    marked: 0,
    employees: [{ employee_id: 9, daily_wage: 1000, status: null, overtime_hours: 0, notes: '', pay: 0 }],
  });

  await offline.enqueue('00000000-0000-4000-8000-000000000002', 'PUT', '/attendance/sheet', {
    site_id: 1,
    date: '2026-03-10',
    entries: [{ employee_id: 9, status: 'present', overtime_hours: 2, notes: 'Late shift' }],
  });
  const cached = await offline.getCached(path);

  assert.equal(cached.value.marked, 1);
  assert.equal(cached.value.employees[0].pay, '1375.00');
  assert.equal(cached.value.employees[0]._offlinePending, true);
});

test('new material and stock movement sync in order and retain a local view', async () => {
  const sandbox = createHarness();
  const offline = sandbox.offline;
  const listPath = '/materials?site_id=1';
  await offline.cacheResponse(listPath, []);
  const created = await offline.enqueue('00000000-0000-4000-8000-000000000003', 'POST', '/materials', {
    site_id: 1,
    name: 'Cement',
    unit: 'bags',
    reorder_level: 2,
    initial_quantity: 5,
    unit_cost: 600,
  });
  await offline.enqueue('00000000-0000-4000-8000-000000000004', 'POST',
    `/materials/${created.id}/transactions`, {
      type: 'received',
      quantity: 3,
      txn_date: '2026-03-10',
      department_id: null,
      person: 'Supplier',
      notes: null,
    });

  const local = await offline.getCached(listPath);
  assert.equal(local.value[0].quantity_in_stock, 8);

  sandbox.navigator.onLine = true;
  const sent = [];
  sandbox.fetch = async (url, options) => {
    sent.push({ url, options });
    return {
      ok: true,
      status: 201,
      json: async () => sent.length === 1 ? { id: 21 } : { id: 33 },
    };
  };
  await offline.sync();

  assert.equal(sent.length, 2);
  assert.match(sent[1].url, /\/api\/materials\/21\/transactions$/);
  assert.equal(sent[0].options.headers['Idempotency-Key'], '00000000-0000-4000-8000-000000000003');
  const syncedView = await offline.getCached(listPath);
  assert.equal(syncedView.value[0].id, 21);
  assert.equal(syncedView.value[0].quantity_in_stock, 8);
});

test('offline preparation downloads the operational data for each site', async () => {
  const sandbox = createHarness();
  sandbox.App.today = '2026-03-10';
  sandbox.navigator.onLine = true;
  const requested = [];
  sandbox.api = async (path) => {
    requested.push(path);
    if (path.startsWith('/reports/payroll')) return { start: '2026-03-01', end: '2026-03-10' };
    return {};
  };

  const sites = await sandbox.offline.prefetchForOffline();

  assert.equal(sites, 1);
  assert.ok(requested.includes('/employees?status=active'));
  assert.ok(requested.includes('/materials'));
  assert.ok(requested.includes('/expenses?start=2026-03-01&end=2026-03-10'));
  assert.ok(requested.includes('/attendance/sheet?site_id=1&date=2026-03-10'));
  assert.ok(requested.includes('/materials?site_id=1'));
  assert.ok(requested.includes('/expenses?site_id=1&start=2026-03-01&end=2026-03-10'));
  assert.ok(requested.includes('/payments?start=2026-03-01&end=2026-03-10&site_id=1'));
});
