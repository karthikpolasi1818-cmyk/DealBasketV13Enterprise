// Navigation is network-only. API, stock, prices, geolocation and payment data
// are intentionally never cached by this service worker.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', event => {
  const req = event.request;
  if (req.method !== 'GET' || req.mode !== 'navigate' || new URL(req.url).origin !== self.location.origin || new URL(req.url).pathname.startsWith('/api/')) return;
  event.respondWith(fetch(req,{cache:'no-store'}).catch(() => new Response(
    '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>DealBasket — offline</title><body style="font:16px system-ui;padding:24px;background:#f7f8f4;color:#143b31"><h1>You’re offline</h1><p>Reconnect to see verified local stock, current prices and order updates. No offline orders will be submitted.</p><p><a href="">Try again</a></p></body></html>',
    {status:503,headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'}}
  )));
});
