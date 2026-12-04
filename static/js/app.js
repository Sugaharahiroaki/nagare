/* NAGARE 共通スクリプト */
(function () {
  "use strict";

  function icons() {
    if (window.lucide) { window.lucide.createIcons(); }
  }
  window.nagareIcons = icons;

  function escapeHtml(text) {
    return String(text == null ? "" : text).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  window.nagareEscape = escapeHtml;

  /* 表の行全体をクリックできるようにする */
  document.addEventListener("click", function (event) {
    var row = event.target.closest("tr[data-href]");
    if (row && !event.target.closest("a, button, input, select, form")) {
      window.location.href = row.dataset.href;
    }
  });

  /* 取り消せない操作の前に確認する */
  document.addEventListener("submit", function (event) {
    var message = event.target.dataset.confirm;
    if (message && !window.confirm(message)) { event.preventDefault(); }
  });

  /* 二重送信の防止 */
  document.addEventListener("submit", function (event) {
    if (event.defaultPrevented) { return; }
    var form = event.target;
    if (form.dataset.submitted) { event.preventDefault(); return; }
    form.dataset.submitted = "1";
    form.querySelectorAll("button[type=submit]").forEach(function (button) {
      button.classList.add("disabled");
    });
  });
  window.addEventListener("pageshow", function () {
    document.querySelectorAll("form[data-submitted]").forEach(function (form) {
      delete form.dataset.submitted;
      form.querySelectorAll("button.disabled").forEach(function (b) { b.classList.remove("disabled"); });
    });
  });

  /* 候補から選ぶ入力（法人・店舗）
     <div data-picker data-source="#json-id" data-input="[name=store]"> の形で使う */
  function initPicker(root) {
    var items = JSON.parse(document.querySelector(root.dataset.source).textContent);
    var hidden = document.querySelector(root.dataset.input);
    var search = root.querySelector("[data-picker-search]");
    var list = root.querySelector("[data-picker-list]");
    var picked = root.querySelector("[data-picker-picked]");
    var chooser = root.querySelector("[data-picker-chooser]");

    function render() {
      var words = search.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
      var hits = items.filter(function (item) {
        var text = (item.label + " " + item.sub + " " + (item.keywords || "")).toLowerCase();
        return words.every(function (word) { return text.indexOf(word) !== -1; });
      });
      var html = hits.slice(0, 30).map(function (item) {
        return '<li><button type="button" data-id="' + item.id + '"><span class="l">' + escapeHtml(item.label) +
          '</span><span class="s">' + escapeHtml(item.sub) + "</span></button></li>";
      }).join("");
      if (!hits.length) { html = '<li class="none">当てはまる候補がありません。文字を変えて探してください。</li>'; }
      if (hits.length > 30) { html += '<li class="none">ほか ' + (hits.length - 30) + " 件。文字を入力して絞り込んでください。</li>"; }
      list.innerHTML = html;
    }

    function select(id, silent) {
      var item = items.find(function (i) { return String(i.id) === String(id); });
      if (!item) { return; }
      hidden.value = item.id;
      picked.querySelector(".l").textContent = item.label;
      picked.querySelector(".s").textContent = item.sub;
      picked.hidden = false;
      chooser.hidden = true;
      if (!silent) { root.dispatchEvent(new CustomEvent("picker:change", { detail: item })); }
    }

    function clear() {
      hidden.value = "";
      picked.hidden = true;
      chooser.hidden = false;
      search.value = "";
      render();
      search.focus();
      root.dispatchEvent(new CustomEvent("picker:change", { detail: null }));
    }

    search.addEventListener("input", render);
    search.addEventListener("keydown", function (event) { if (event.key === "Enter") { event.preventDefault(); } });
    list.addEventListener("click", function (event) {
      var button = event.target.closest("button[data-id]");
      if (button) { select(button.dataset.id); }
    });
    root.querySelector("[data-picker-clear]").addEventListener("click", clear);
    root.nagarePicker = { select: select, clear: clear };
    render();
    if (hidden.value) { select(hidden.value, true); }
  }

  /* 処理結果を1行ずつ順番に表示する（控えめな演出） */
  function reveal() {
    var items = document.querySelectorAll(".reveal .run-steps li, .reveal .result-list li");
    items.forEach(function (item, index) {
      window.setTimeout(function () { item.classList.add("show"); }, 180 + index * 220);
    });
  }

  /* タブ：URL の #tab-xxx に合わせて開く */
  function initTabs() {
    var hash = window.location.hash;
    if (hash && hash.indexOf("#tab-") === 0) {
      var trigger = document.querySelector('[data-bs-target="' + hash + '"]');
      if (trigger && window.bootstrap) { window.bootstrap.Tab.getOrCreateInstance(trigger).show(); }
    }
    document.querySelectorAll('[data-bs-toggle="tab"]').forEach(function (trigger) {
      trigger.addEventListener("shown.bs.tab", function () {
        history.replaceState(null, "", trigger.dataset.bsTarget);
      });
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-picker]").forEach(initPicker);
    icons();
    reveal();
    initTabs();
  });
})();
