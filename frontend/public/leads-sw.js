// Background script for the Leads page, used only to show pop-ups on phones (Chrome on Android shows
// notifications only through a service worker). It caches nothing and never reads lead data itself.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const id = e.notification.data && e.notification.data.leadId;
  e.waitUntil((async () => {
    const tabs = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const tab = tabs[0];
    if (tab) {
      await tab.focus();
      if (id) tab.postMessage({ openLead: id });
    } else {
      await self.clients.openWindow("/");
    }
  })());
});
