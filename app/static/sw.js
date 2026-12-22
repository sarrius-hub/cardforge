// CardForge's background worker: shows push notifications and opens the right page when one is tapped.
// It doesn't cache anything; the site always loads fresh from the NAS.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));

self.addEventListener('push', e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch { d = {body: e.data ? e.data.text() : ''}; }
  // always show something: iPhones stop delivering to apps that receive a push and show nothing
  e.waitUntil(self.registration.showNotification(d.title || 'CardForge', {
    body: d.body || '', icon: '/icon-180.png', badge: '/icon-180.png',
    tag: d.tag || undefined, renotify: !!d.tag, data: {url: d.url || '/'},
  }));
});

self.addEventListener('notificationclick', e => {
  e.notification.close();
  const url = new URL((e.notification.data && e.notification.data.url) || '/', self.location.origin).href;
  e.waitUntil((async () => {
    const open = await self.clients.matchAll({type: 'window', includeUncontrolled: true});
    const c = open.find(w => w.url.startsWith(self.location.origin));
    if (c) { await c.focus(); c.postMessage({open: url}); return; }  // CardForge already open: go to the page
    await self.clients.openWindow(url);
  })());
});
