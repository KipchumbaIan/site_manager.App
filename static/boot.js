'use strict';
/* Starts the app once every page module has registered itself. */
(async () => {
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
