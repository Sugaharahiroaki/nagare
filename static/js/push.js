/* 設定画面の「スマホへの通知」：この端末で通知を受け取る／止める／テストする。 */
(function () {
  var box = document.getElementById('push-device');
  if (!box) { return; }

  var statusEl = box.querySelector('[data-push-status]');
  var onBtn = box.querySelector('[data-push-on]');
  var offBtn = box.querySelector('[data-push-off]');
  var testBtn = box.querySelector('[data-push-test]');
  var hintEl = box.querySelector('[data-push-hint]');
  var csrf = box.dataset.csrf;
  var registration = null;

  function show(state, text, hint) {
    statusEl.textContent = text;
    statusEl.className = 'status ' + (state === 'on' ? 'status-success' : state === 'error' ? 'status-danger' : 'status-muted');
    onBtn.hidden = state !== 'off';
    offBtn.hidden = state !== 'on';
    testBtn.hidden = state !== 'on';
    hintEl.textContent = hint || '';
    hintEl.hidden = !hint;
  }

  function post(url, body) {
    return fetch(url, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
      body: JSON.stringify(body)
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok || !data.ok) { throw new Error(data.message || '通信に失敗しました。もう一度お試しください。'); }
        return data;
      });
    });
  }

  function keyBytes(text) {
    var padded = (text + '===='.slice(text.length % 4 || 4)).replace(/-/g, '+').replace(/_/g, '/');
    var raw = atob(padded);
    var bytes = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i++) { bytes[i] = raw.charCodeAt(i); }
    return bytes;
  }

  var isIos = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  var standalone = window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true;

  function refresh() {
    if (!box.dataset.key) {
      return show('error', '準備中', '通知を送るための設定がサーバーにまだありません。');
    }
    if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) {
      if (isIos && !standalone) {
        return show('none', 'この開き方では使えません',
          'iPhone・iPad では、まず共有ボタンから「ホーム画面に追加」を行い、ホーム画面にできたアイコンから開き直してください。そのあと、この画面でもう一度お試しください。');
      }
      return show('none', 'このブラウザでは使えません', 'Chrome・Edge・Safari の新しい版でお試しください。');
    }
    if (Notification.permission === 'denied') {
      return show('error', '通知が止められています',
        'この端末の設定で、このサイトの通知が「許可しない」になっています。ブラウザ（または端末）の設定で通知を許可してから、この画面を開き直してください。');
    }
    navigator.serviceWorker.register(box.dataset.sw, { scope: '/' }).then(function (reg) {
      registration = reg;
      return reg.pushManager.getSubscription();
    }).then(function (subscription) {
      if (!subscription) { return show('off', 'この端末では受け取っていません'); }
      // サーバー側の登録が消えていても元に戻るよう、開くたびに登録し直す
      return post(box.dataset.subscribe, subscription.toJSON()).then(function () {
        show('on', 'この端末で受け取っています');
      });
    }).catch(function (error) {
      show('error', '確認できませんでした', error.message);
    });
  }

  onBtn.addEventListener('click', function () {
    onBtn.disabled = true;
    Notification.requestPermission().then(function (permission) {
      if (permission !== 'granted') { throw new Error('通知が許可されませんでした。表示された確認で「許可」を選んでください。'); }
      return navigator.serviceWorker.ready;
    }).then(function (reg) {
      registration = reg;
      return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(box.dataset.key) });
    }).then(function (subscription) {
      return post(box.dataset.subscribe, subscription.toJSON());
    }).then(function () {
      window.location.reload();
    }).catch(function (error) {
      onBtn.disabled = false;
      if (Notification.permission === 'denied') { return refresh(); }
      // ブラウザが出す英語のエラーは、そのまま見せない
      var known = error instanceof Error && !(window.DOMException && error instanceof DOMException);
      show('off', 'この端末では受け取っていません', known ? error.message :
        '通知の登録ができませんでした。シークレット（プライベート）ウィンドウでは使えません。通常の画面で開いて、もう一度お試しください。');
    });
  });

  offBtn.addEventListener('click', function () {
    offBtn.disabled = true;
    registration.pushManager.getSubscription().then(function (subscription) {
      if (!subscription) { return null; }
      var endpoint = subscription.endpoint;
      return subscription.unsubscribe().then(function () { return post(box.dataset.unsubscribe, { endpoint: endpoint }); });
    }).then(function () {
      window.location.reload();
    }).catch(function (error) {
      offBtn.disabled = false;
      show('on', 'この端末で受け取っています', error.message);
    });
  });

  testBtn.addEventListener('click', function () {
    testBtn.disabled = true;
    registration.pushManager.getSubscription().then(function (subscription) {
      return post(box.dataset.test, { endpoint: subscription ? subscription.endpoint : '' });
    }).then(function () {
      show('on', 'この端末で受け取っています', 'テストの通知を送りました。数秒で届きます。届かないときは、端末の「おやすみモード」や通知の設定をご確認ください。');
    }).catch(function (error) {
      show('on', 'この端末で受け取っています', error.message);
    }).then(function () { testBtn.disabled = false; });
  });

  refresh();
})();
