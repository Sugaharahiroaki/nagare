/* 注文ページ：LINE（LIFF）から開いたときの処理
   - 入口（mode=entry）：LIFF を初期化し、IDトークンをサーバーに送って本人確認する
   - 完了（mode=done） ：お客様本人のトークから「注文しました（注文番号：…）」を送る
     → そのメッセージが webhook に届き、サーバーがリプライで受付内容を返す（通数に数えられない） */
(function () {
  "use strict";

  var data = document.getElementById("liff-data");
  if (!data) { return; }
  var mode = data.dataset.mode;

  var fail = function (message) {
    var loading = document.getElementById("liff-loading");
    var error = document.getElementById("liff-error");
    if (loading) { loading.hidden = true; }
    if (error) {
      if (message) { error.querySelector("[data-message]").textContent = message; }
      error.hidden = false;
    }
  };

  if (!window.liff) {
    // LIFF の部品を読み込めなかった。完了画面はそのまま表示しておく
    if (mode === "entry") { fail(); }
    return;
  }

  if (mode === "entry") {
    var RETRY = "nagare-liff-retry";
    window.liff.init({ liffId: data.dataset.liffId }).then(function () {
      if (!window.liff.isLoggedIn()) {
        // LINE アプリの外（ふつうのブラウザ）で開いたとき
        window.liff.login({ redirectUri: window.location.href });
        return null;
      }
      return window.fetch(data.dataset.verifyUrl, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": data.dataset.csrf },
        // ユーザーIDは送らない。サーバーが IDトークンを LINE に確かめて取り出す
        body: JSON.stringify({ id_token: window.liff.getIDToken() })
      }).then(function (response) {
        return response.json().then(function (body) { return { ok: response.ok, body: body }; });
      }).then(function (result) {
        if (result.ok && result.body.next) {
          window.sessionStorage.removeItem(RETRY);
          window.location.replace(result.body.next);
          return;
        }
        // IDトークンの期限切れ：ブラウザならログインし直す（繰り返さないよう1回だけ）
        if (result.body.expired && !window.liff.isInClient() && !window.sessionStorage.getItem(RETRY)) {
          window.sessionStorage.setItem(RETRY, "1");
          window.liff.logout();
          window.liff.login({ redirectUri: window.location.href });
          return;
        }
        fail(result.body.message);
      });
    }).catch(function () { fail(); });
    return;
  }

  if (mode === "done") {
    var closeButton = document.getElementById("liff-close");
    var sentNote = document.getElementById("liff-sent");
    window.liff.init({ liffId: data.dataset.liffId }).then(function () {
      if (!window.liff.isInClient()) { return null; } // ブラウザで開いたときは、完了画面の表示だけ
      if (closeButton) {
        closeButton.hidden = false;
        closeButton.addEventListener("click", function () { window.liff.closeWindow(); });
      }
      var message = data.dataset.message;
      var flag = "nagare-order-notified:" + data.dataset.number;
      var context = window.liff.getContext();
      // 1対1のトーク（公式アカウントとのトーク）から開いたときだけ送る。1つの注文につき1回
      if (!message || !context || context.type !== "utou" || window.localStorage.getItem(flag)) { return null; }
      window.localStorage.setItem(flag, "1");
      return window.liff.sendMessages([{ type: "text", text: message }]).then(function () {
        if (sentNote) { sentNote.hidden = false; }
      }).catch(function () {
        window.localStorage.removeItem(flag); // 送れなかったときは、開き直したときにもう一度試す
      });
    }).catch(function () { /* 送れなくても、注文は保存済み。完了画面はそのまま */ });
  }
})();
