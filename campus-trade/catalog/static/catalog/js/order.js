/* 交易页面脚本：商品详情页的"下单"按钮与订单详情页的数据渲染。
 *
 * 安全约定：
 *   - 只用 textContent 写入页面，不拼接 HTML，接口返回的内容一律按文本显示；
 *   - 本文件为外部脚本，页面中不出现内联脚本，便于启用 CSP（SR-15）；
 *   - 下单请求携带 X-CSRFToken 请求头，令牌来自 <meta name="csrf-token">；
 *   - 订单数据与权限判定全部来自 orders 应用的接口，本脚本不做任何权限假设（SR-03）。
 */
(function () {
  "use strict";

  var STATUS_LABELS = {
    pending_payment: "待支付",
    paid: "已支付",
    shipped: "已发货",
    completed: "已完成",
    disputed: "争议中",
    refunded: "已退款",
    cancelled: "已取消"
  };
  var UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

  function csrfToken() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") : "";
  }

  function goToLogin() {
    window.location.assign("/login/?next=" + encodeURIComponent(window.location.pathname));
  }

  // 读取 JSON 响应；非 JSON 响应（如 500 页面）按空对象处理，避免把页面源码当数据显示。
  function readJson(response) {
    return response.text().then(function (text) {
      var data = {};
      try {
        data = JSON.parse(text);
      } catch (error) {
        data = {};
      }
      return { status: response.status, data: data };
    });
  }

  function describe(data, fallback) {
    return (data && (data.detail || data.error)) || fallback;
  }

  // ---- 商品详情页：下单 ----
  var orderButton = document.getElementById("place-order");
  if (orderButton) {
    var orderError = document.getElementById("order-error");
    orderButton.addEventListener("click", function () {
      orderButton.disabled = true;
      orderError.textContent = "";
      fetch("/api/orders/", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken()
        },
        body: JSON.stringify({ product_id: orderButton.getAttribute("data-product-id") })
      })
        .then(readJson)
        .then(function (result) {
          if (result.status === 201 && UUID_PATTERN.test(result.data.id)) {
            window.location.assign("/orders/" + result.data.id + "/");
            return;
          }
          if (result.status === 401) {
            goToLogin();
            return;
          }
          if (result.status === 403 && result.data.error !== "own_product") {
            orderError.textContent = "页面已过期或没有权限，请刷新后重试。";
            return;
          }
          orderError.textContent = describe(result.data, "下单失败，请稍后重试。");
          orderButton.disabled = false;
        })
        .catch(function () {
          orderError.textContent = "网络错误，请稍后重试。";
          orderButton.disabled = false;
        });
    });
  }

  // ---- 订单详情页：读取并渲染 ----
  var orderSection = document.getElementById("order-detail");
  if (orderSection) {
    fetch(orderSection.getAttribute("data-api-url"), { credentials: "same-origin" })
      .then(readJson)
      .then(function (result) {
        document.getElementById("order-loading").hidden = true;
        if (result.status === 401) {
          goToLogin();
          return;
        }
        if (result.status !== 200) {
          var message = document.getElementById("order-message");
          message.textContent = "订单不存在或您没有权限查看。";
          message.hidden = false;
          return;
        }
        var order = result.data;
        document.getElementById("order-id").textContent = order.id;
        document.getElementById("order-status").textContent = STATUS_LABELS[order.status] || order.status;
        document.getElementById("order-amount").textContent = order.amount;
        document.getElementById("order-buyer").textContent = order.buyer;
        document.getElementById("order-seller").textContent = order.seller;
        document.getElementById("order-created").textContent = order.created_at;
        document.getElementById("order-data").hidden = false;
      })
      .catch(function () {
        document.getElementById("order-loading").hidden = true;
        var message = document.getElementById("order-message");
        message.textContent = "网络错误，请稍后重试。";
        message.hidden = false;
      });
  }
})();
