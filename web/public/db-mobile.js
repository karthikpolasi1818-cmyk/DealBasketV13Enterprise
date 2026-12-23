/* Installable shell only. Never caches or generates stock, prices, payments or GPS. */
(() => {
  'use strict';
  const script = document.currentScript || Array.from(document.scripts).find(s => s.src.endsWith('/db-mobile.js'));
  const role = script?.dataset.portal || 'customer';
  const installName = role === 'merchant' ? 'Merchant' : role === 'rider' ? 'Rider' : 'DealBasket';
  document.documentElement.classList.add('db-mobile-page');
  document.documentElement.dataset.dbPortal = role;
  const standalone = () => window.matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  let pendingPrompt = null, button, helper;
  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault(); pendingPrompt = event;
    if (button && !standalone()) button.hidden = false;
  });
  window.addEventListener('appinstalled', () => {
    pendingPrompt = null;
    if (button) button.hidden = true;
    if (helper) helper.hidden = true;
  });
  function setup() {
    if (document.getElementById('db-mobile-bar')) return;
    const bar = document.createElement('div');
    bar.id = 'db-mobile-bar'; bar.className = 'db-mobile-actions';
    button = document.createElement('button');
    button.type = 'button'; button.textContent = 'Install ' + installName;
    button.hidden = standalone();
    button.setAttribute('aria-expanded','false');
    button.setAttribute('aria-controls','db-mobile-install-help');
    helper = document.createElement('div');
    helper.id = 'db-mobile-install-help'; helper.className = 'db-mobile-help'; helper.hidden = true;
    helper.setAttribute('role','status');
    button.addEventListener('click', async () => {
      if (pendingPrompt) {
        const prompt = pendingPrompt; pendingPrompt = null;
        try {
          await prompt.prompt();
          const choice = await prompt.userChoice;
          if (choice && choice.outcome === 'accepted') {
            button.hidden = true; helper.hidden = true;
          }
          return;
        } catch (_) { /* fall back to browser instructions */ }
      }
      if (!helper.hidden) {
        helper.hidden = true; button.setAttribute('aria-expanded','false'); return;
      }
      const iOS = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
      helper.textContent = !window.isSecureContext
        ? 'Open the secure HTTPS address first; installation and location permission may be unavailable over HTTP.'
        : iOS ? 'In Safari, tap Share, then Add to Home Screen. Open the installed app from your Home Screen.'
        : 'Choose Install app or Add to Home screen in your browser menu, if supported. You can also keep shopping in this browser.';
      helper.hidden = false; button.setAttribute('aria-expanded','true');
    });
    bar.append(button);
    if (!button.hidden && role !== 'aux') document.body.prepend(bar,helper);
    // Registration never replaces an existing different root service worker.
    if (role !== 'aux' && window.isSecureContext && 'serviceWorker' in navigator) {
      navigator.serviceWorker.getRegistration('/').then(reg => {
        const current = reg && (reg.active || reg.waiting || reg.installing);
        if (current && !current.scriptURL.endsWith('/db-mobile-sw.js')) return;
        return navigator.serviceWorker.register('/db-mobile-sw.js',{scope:'/'});
      }).catch(() => { /* The browser remains usable without installation. */ });
    }
    // Only operations pages need wide tables. Wrapping keeps scrolling local to the table.
    if (role !== 'customer') {
      document.querySelectorAll('table').forEach(table => {
        if (!table.parentElement || table.parentElement.classList.contains('db-mobile-table-scroll')) return;
        const parent = table.parentElement;
        if (getComputedStyle(parent).overflowX === 'auto' || getComputedStyle(parent).overflowX === 'scroll') return;
        const wrapper = document.createElement('div');
        wrapper.className = 'db-mobile-table-scroll'; wrapper.tabIndex = 0;
        wrapper.setAttribute('role','region'); wrapper.setAttribute('aria-label','Scrollable table');
        parent.insertBefore(wrapper,table); wrapper.append(table);
      });
    }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded',setup,{once:true}); else setup();
})();
