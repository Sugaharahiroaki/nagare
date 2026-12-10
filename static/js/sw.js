/* NAGARE のプッシュ通知を受け取るプログラム（サービスワーカー）。
   アプリを開いていなくても、ブラウザがこれを起こして通知を表示する。 */
self.addEventListener('install', function () { self.skipWaiting(); });
self.addEventListener('activate', function (event) { event.waitUntil(self.clients.claim()); });

self.addEventListener('push', function (event) {
  var data = {};
  try { data = event.data ? event.data.json() : {}; } catch (e) { data = { body: event.data ? event.data.text() : '' }; }
  event.waitUntil(self.registration.showNotification(data.title || 'NAGARE', {
    body: data.body || '',
    icon: data.icon || undefined,
    tag: data.tag || undefined,
    data: { url: data.url || '/' }
  }));
});

/* 通知を押したら、その注文の画面を開く（すでに開いている画面があれば、それを使う）。 */
self.addEventListener('notificationclick', function (event) {
  event.notification.close();
  var url = new URL((event.notification.data && event.notification.data.url) || '/', self.location.origin).href;
  event.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (list) {
    for (var i = 0; i < list.length; i++) {
      if ('focus' in list[i]) {
        if ('navigate' in list[i]) { list[i].navigate(url); }
        return list[i].focus();
      }
    }
    return self.clients.openWindow(url);
  }));
});
