/* 管理画面（店舗）：注文ページの専用URLを、いま開いているサイトのアドレス付きで表示し、ボタンでコピーする */
document.addEventListener("DOMContentLoaded", function () {
  "use strict";
  Array.prototype.forEach.call(document.querySelectorAll("[data-order-url]"), function (input) {
    if (input.value.charAt(0) === "/") { input.value = window.location.origin + input.value; }
    input.addEventListener("focus", function () { input.select(); });
  });
  Array.prototype.forEach.call(document.querySelectorAll("[data-copy-order-url]"), function (button) {
    button.addEventListener("click", function () {
      var input = button.previousElementSibling;
      var done = function () { button.textContent = "コピーしました"; };
      input.select();
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(input.value).then(done, function () { document.execCommand("copy"); done(); });
      } else {
        document.execCommand("copy");
        done();
      }
    });
  });
});
