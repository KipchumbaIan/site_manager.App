'use strict';
/* Starts the app once every page module has registered itself. */
if (!window.SITE_MANAGER_NATIVE && 'serviceWorker' in navigator && window.isSecureContext) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/service-worker.js').catch(error => {
      console.error('Unable to register the offline app shell:', error);
    });
  });
}

(async () => {
  const resetToken = new URLSearchParams(location.hash.slice(1)).get('reset_token');
  if (resetToken) {
    store.del('token');
    history.replaceState(null, '', location.pathname);
    return renderPasswordReset(resetToken);
  }
  App.token = store.get('token');
  if (!App.token) return renderLogin();
  try {
    await start();
  } catch (ex) {
    // an invalid token already sent the user to the login screen; otherwise show why we could not start
    if (App.token) {
      $('#app').innerHTML = `<p class="boot">${esc(ex.message)}</p><p class="boot"><button class="btn" id="reload">Try again</button></p>`;
      $('#reload').addEventListener('click', () => location.reload());
    }
  }
})();
