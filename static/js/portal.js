/* 注文ページ：数量の ＋− ボタン、合計の表示、送信ボタンの二度押し防止 */
(function () {
  "use strict";

  var form = document.getElementById("order-form");
  if (form) {
    var max = parseInt(form.dataset.maxQuantity, 10) || 9999;
    var submit = document.getElementById("go-confirm");
    var countEl = document.getElementById("sum-count");
    var amountEl = document.getElementById("sum-amount");
    var items = Array.prototype.slice.call(form.querySelectorAll(".p-item"));

    var read = function (input) {
      var n = parseInt(String(input.value).replace(/[^0-9]/g, ""), 10);
      return isNaN(n) ? 0 : Math.min(n, max);
    };

    var refresh = function () {
      var count = 0;
      var amount = 0;
      items.forEach(function (item) {
        var input = item.querySelector(".p-qty");
        var quantity = read(input);
        count += quantity;
        amount += quantity * (parseInt(item.dataset.price, 10) || 0);
        item.classList.toggle("is-selected", quantity > 0);
        item.querySelector('[data-step="-1"]').disabled = quantity <= 0;
        item.querySelector('[data-step="1"]').disabled = quantity >= max;
      });
      countEl.textContent = count.toLocaleString("ja-JP");
      amountEl.textContent = amount.toLocaleString("ja-JP");
      // すべて 0 のままでは先へ進めない
      submit.disabled = count === 0 || form.dataset.sent === "1";
    };

    items.forEach(function (item) {
      var input = item.querySelector(".p-qty");
      item.addEventListener("click", function (event) {
        var button = event.target.closest(".p-step");
        if (!button) { return; }
        input.value = Math.max(0, Math.min(max, read(input) + parseInt(button.dataset.step, 10)));
        refresh();
      });
      input.addEventListener("input", refresh);
      // 入力しやすいよう、0 のときは押した時点で全選択する
      input.addEventListener("focus", function () { input.select(); });
      input.addEventListener("blur", function () { input.value = read(input); refresh(); });
    });
    refresh();
  }

  /* 送信ボタンは、押したら無効にする（二重送信の防止）。サーバー側でも同じキーの注文は1件しか作らない */
  Array.prototype.forEach.call(document.querySelectorAll("form[data-once]"), function (target) {
    target.addEventListener("submit", function (event) {
      if (target.dataset.sent === "1") { event.preventDefault(); return; }
      target.dataset.sent = "1";
      // 送信の内容が決まったあとで無効にする（先に無効にすると、押したボタンの送り先が使われない）
      window.setTimeout(function () {
        Array.prototype.forEach.call(target.querySelectorAll("button"), function (button) { button.disabled = true; });
      }, 0);
    });
  });

  /* 「戻る」で前の画面が復元されたときは、ボタンを押せる状態に戻す */
  window.addEventListener("pageshow", function (event) {
    if (!event.persisted) { return; }
    Array.prototype.forEach.call(document.querySelectorAll("form[data-once]"), function (target) {
      delete target.dataset.sent;
      Array.prototype.forEach.call(target.querySelectorAll("button"), function (button) { button.disabled = false; });
    });
    if (form) { form.querySelector(".p-qty").dispatchEvent(new Event("input")); }
  });
})();
