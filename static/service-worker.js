'use strict';

const CACHE_NAME = 'site-manager-shell-v3';
const APP_SHELL = [
  '/',
  '/static/manifest.webmanifest',
  '/static/mobile-config.js',
  '/static/offline.js',
  '/static/style.css',
  '/static/core.js',
  '/static/people.js',
  '/static/ops.js',
  '/static/boot.js',
  '/static/icons/icon-192.png',
  '/static/icons/icon-512.png'
];

function cacheSuccessfulResponse(key, response) {
  if (!response.ok) return response;
  caches.open(CACHE_NAME)
    .then(cache => cache.put(key, response.clone()))
    .catch(error => console.error('Unable to cache app shell resource:', error));
  return response;
}

self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(cache => cache.addAll(APP_SHELL))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys()
      .then(names => Promise.all(names
        .filter(name => name.startsWith('site-manager-shell-') && name !== CACHE_NAME)
        .map(name => caches.delete(name))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin || url.pathname.startsWith('/api/')) return;

  if (request.mode === 'navigate') {
    event.respondWith(
      fetch(request)
        .then(response => cacheSuccessfulResponse('/', response))
        .catch(() => caches.match('/'))
    );
    return;
  }

  if (url.pathname.startsWith('/static/')) {
    event.respondWith(
      fetch(request)
        .then(response => cacheSuccessfulResponse(request, response))
        .catch(() => caches.match(request))
    );
  }
});
