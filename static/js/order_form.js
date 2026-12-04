/* 注文登録画面：お客様を選ぶと、配送先・取引条件・販売単価を自動で反映する */
(function () {
  "use strict";
  var form = document.getElementById("order-form");
  if (!form) { return; }

  var state = JSON.parse(document.getElementById("order-state").textContent);
  var picker = document.getElementById("store-picker");
  var linesBox = document.getElementById("lines");
  var template = document.getElementById("line-template");
  var addButton = document.getElementById("add-line");
  var info = document.getElementById("store-info");
  var warning = document.getElementById("store-warning");
  var hint = document.getElementById("lines-hint");
  var addressInput = document.getElementById("id_delivery_address");
  var addressWarning = document.getElementById("address-warning");
  var prices = [];
  var restoring = false;

  function yen(value) { return Math.round(value).toLocaleString("ja-JP") + "円"; }
  function roundHalfUp(value) { return Math.floor(value + 0.5); }

  function priceOf(id) {
    return prices.find(function (p) { return String(p.id) === String(id); });
  }

  function recalc() {
    var byRate = {}, subtotal = 0;
    linesBox.querySelectorAll(".line-row").forEach(function (row) {
      var product = priceOf(row.querySelector("[name=product]").value);
      var quantity = parseInt(row.querySelector("[name=quantity]").value, 10) || 0;
      var unit = parseInt(row.querySelector("[name=unit_price]").value, 10) || 0;
      var amount = product ? quantity * unit : 0;
      row.querySelector(".line-amount").textContent = yen(amount);
      if (product) {
        byRate[product.tax_rate] = (byRate[product.tax_rate] || 0) + amount;
        subtotal += amount;
      }
    });
    var tax = 0;
    Object.keys(byRate).forEach(function (rate) { tax += roundHalfUp(byRate[rate] * parseFloat(rate) / 100); });
    document.getElementById("t-subtotal").textContent = yen(subtotal);
    document.getElementById("t-tax").textContent = yen(tax);
    document.getElementById("t-total").textContent = yen(subtotal + tax);
    document.getElementById("t-total-2").textContent = yen(subtotal + tax);
  }

  function applyPrice(row) {
    var product = priceOf(row.querySelector("[name=product]").value);
    var kind = row.querySelector(".price-kind");
    if (product) {
      row.querySelector("[name=unit_price]").value = product.price;
      kind.textContent = product.price_kind === "標準価格" ? "標準価格を自動入力" : product.price_kind + "を自動入力";
    } else {
      row.querySelector("[name=unit_price]").value = "";
      kind.textContent = "";
    }
    recalc();
  }

  function addLine(preset) {
    var row = template.content.firstElementChild.cloneNode(true);
    var select = row.querySelector("[name=product]");
    var options = '<option value="">商品を選んでください</option>';
    prices.forEach(function (p) {
      options += '<option value="' + p.id + '">' + window.nagareEscape(p.name) + "（" + p.price.toLocaleString("ja-JP") + "円／" + window.nagareEscape(p.unit) + "）</option>";
    });
    select.innerHTML = options;
    linesBox.appendChild(row);
    if (preset) {
      select.value = preset.product || "";
      row.querySelector("[name=quantity]").value = preset.quantity || 1;
      applyPrice(row);
      if (preset.unit_price !== undefined && preset.unit_price !== "") {
        row.querySelector("[name=unit_price]").value = preset.unit_price;
      }
    }
    select.addEventListener("change", function () { applyPrice(row); });
    row.querySelectorAll("input").forEach(function (input) { input.addEventListener("input", recalc); });
    row.querySelector("[data-remove]").addEventListener("click", function () {
      row.remove();
      if (!linesBox.children.length) { addLine(); }
      recalc();
    });
    window.nagareIcons();
    recalc();
  }

  function checkAddress() {
    addressWarning.hidden = !form.store.value || addressInput.value.trim() !== "";
  }

  function setDelivery(delivery) {
    document.getElementById("id_delivery_postal_code").value = delivery.postal_code || "";
    addressInput.value = delivery.address || "";
    document.getElementById("id_delivery_contact").value = delivery.contact || "";
    document.getElementById("id_delivery_phone").value = delivery.phone || "";
  }

  function reset() {
    prices = [];
    linesBox.innerHTML = "";
    info.hidden = true;
    hint.hidden = false;
    addButton.disabled = true;
    setDelivery({});
    checkAddress();
    recalc();
  }

  function loadStore(id) {
    fetch(form.dataset.infoUrl.replace("/0/", "/" + id + "/"), { headers: { "Accept": "application/json" }, credentials: "same-origin" })
      .then(function (response) {
        if (!response.ok) { throw new Error("load failed"); }
        return response.json();
      })
      .then(function (data) {
        prices = data.prices;
        info.hidden = false;
        hint.hidden = true;
        addButton.disabled = false;
        Object.keys(data.terms).forEach(function (key) {
          var el = info.querySelector('[data-term="' + key + '"]');
          if (el) { el.textContent = data.terms[key]; }
        });
        if (data.missing.length) {
          warning.hidden = false;
          warning.querySelector("div").textContent = "このお客様は「" + data.missing.join("、") + "」が未登録です。注文は登録できますが、自動処理は「確認待ち」になります。";
        } else {
          warning.hidden = true;
        }
        linesBox.innerHTML = "";
        if (restoring) {
          (state.lines.length ? state.lines : [null]).forEach(function (line) { addLine(line); });
          restoring = false;
        } else {
          setDelivery(data.delivery);
          addLine();
        }
        checkAddress();
      })
      .catch(function () {
        alert("お客様の情報を読み込めませんでした。もう一度選び直してください。");
      });
  }

  picker.addEventListener("picker:change", function (event) {
    if (event.detail) { loadStore(event.detail.id); } else { reset(); }
  });
  addButton.addEventListener("click", function () { addLine(); });
  addressInput.addEventListener("input", checkAddress);

  form.addEventListener("submit", function (event) {
    var message = "";
    var chosen = Array.prototype.some.call(linesBox.querySelectorAll("[name=product]"), function (s) { return s.value; });
    if (!form.store.value) { message = "お客様（店舗）を選んでください。"; }
    else if (!chosen) { message = "商品を1つ以上選んでください。"; }
    if (message) {
      event.preventDefault();
      event.stopImmediatePropagation();
      alert(message);
    }
  }, true);

  // 初期表示：お客様があらかじめ選ばれている場合（お客様画面からの移動・入力エラー後）
  if (state.store_id) {
    restoring = state.lines.length > 0 || !!state.delivery;
    if (!state.delivery) { restoring = false; }
    loadStore(state.store_id);
  } else {
    recalc();
  }
})();
