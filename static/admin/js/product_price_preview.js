/* Real-time Admin Commission & Total Price Preview Widget for Jazzmin Product Form */
(function () {
  "use strict";

  function initPreview() {
    var box = document.getElementById("bm-price-preview-box");
    if (!box) return;

    var previewUrl = box.getAttribute("data-preview-url");
    var meltEl = document.getElementById("bm-preview-melt");
    var commEl = document.getElementById("bm-preview-commission");
    var totalEl = document.getElementById("bm-preview-total");
    var metaEl = document.getElementById("bm-preview-meta");
    var errEl = document.getElementById("bm-preview-error");

    var fieldIds = [
      "id_weight",
      "id_weight_unit",
      "id_purity",
      "id_pricing_mode",
      "id_premium_fixed",
      "id_premium_percent",
      "id_manual_price",
      "id_category",
    ];

    function val(id) {
      var el = document.getElementById(id);
      return el ? el.value : "";
    }

    function getCsrfToken() {
      var input = document.querySelector('input[name="csrfmiddlewaretoken"]');
      return input ? input.value : "";
    }

    var timer = null;
    function scheduleFetch() {
      if (timer) clearTimeout(timer);
      timer = setTimeout(fetchPreview, 200);
    }

    function fetchPreview() {
      var weight = val("id_weight");
      if (!weight) return;

      var body = {
        weight: weight,
        weight_unit: val("id_weight_unit"),
        purity: val("id_purity"),
        pricing_mode: val("id_pricing_mode"),
        premium_fixed: val("id_premium_fixed"),
        premium_percent: val("id_premium_percent"),
        manual_price: val("id_manual_price"),
        category_id: val("id_category"),
      };

      fetch(previewUrl, {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrfToken(),
        },
        body: JSON.stringify(body),
      })
        .then(function (res) {
          return res.json().then(function (data) {
            return { ok: res.ok, data: data };
          });
        })
        .then(function (result) {
          if (!result.ok) {
            errEl.style.display = "block";
            errEl.textContent = result.data.error || "Unable to compute live preview.";
            meltEl.textContent = "—";
            commEl.textContent = "—";
            totalEl.textContent = "—";
            return;
          }
          errEl.style.display = "none";
          meltEl.textContent = "$" + result.data.meltValue;
          commEl.textContent = "$" + result.data.commissionApplied;
          totalEl.textContent = "$" + result.data.unitPrice;
          metaEl.textContent =
            "Spot: $" +
            result.data.spotUsdOz +
            "/oz · Mode: " +
            result.data.pricingMode +
            " · Eff. Commission: $" +
            result.data.effectiveFixedCommission +
            " + " +
            result.data.effectivePercentCommission +
            "% · Global Markup: " +
            result.data.globalMarkupPercent +
            "%";
        })
        .catch(function () {
          errEl.style.display = "block";
          errEl.textContent = "Network error while requesting live pricing preview.";
        });
    }

    fieldIds.forEach(function (id) {
      var el = document.getElementById(id);
      if (el) {
        el.addEventListener("input", scheduleFetch);
        el.addEventListener("change", scheduleFetch);
      }
    });

    // Support Django Select2 / autocomplete change events on category if jQuery is present
    if (window.django && window.django.jQuery) {
      window.django.jQuery("#id_category").on("change select2:select", scheduleFetch);
    }

    fetchPreview();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initPreview);
  } else {
    initPreview();
  }
})();