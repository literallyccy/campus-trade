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
    const checkout = document.getElementById("checkout-dialog");
    const confirmOrder = document.getElementById("confirm-order");
    const refreshListing = document.getElementById("refresh-listing");
    document.getElementById("checkout-back").addEventListener("click", () => checkout.close());
    orderButton.addEventListener("click", function () {
      orderError.textContent = "";
      checkout.showModal();
    });
    confirmOrder.addEventListener("click", function () {
      if (orderButton.disabled || !checkout.open) return;
      checkout.close();
      orderButton.disabled = true;
      request("/api/orders/", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken()
        },
        body: JSON.stringify({
          product_id: orderButton.dataset.productId,
          listing_version: orderButton.dataset.listingVersion
        })
      })
        .then(function (result) {
          if (result.status === 201 && UUID_PATTERN.test(result.data.id)) {
            window.location.assign("/orders/" + result.data.id + "/");
            return;
          }
          if (result.status === 401) {
            goToLogin();
            return;
          }
          if (result.status === 409 && result.data.error === "listing_changed") {
            orderButton.hidden = true;
            orderError.textContent = "商品信息有变化，现价 ¥" + result.data.current_price +
              "。本次未下单，余额未冻结。";
            refreshListing.hidden = false;
            refreshListing.focus();
            return;
          }
          if (result.status === 403 && result.data.error !== "own_product") {
            orderButton.hidden = true;
            orderError.textContent = "页面已过期或没有权限，请刷新后重试。";
            refreshListing.hidden = false;
            return;
          }
          orderError.textContent = describe(result.data, "下单失败，请稍后重试。");
          if (result.data.error === 'insufficient_balance') {
            const wallet = document.createElement('a');
            wallet.href = '/me/wallet/';
            wallet.className = 'u-under';
            wallet.textContent = '查看余额与充值 ↗';
            orderError.append('　', wallet);
          }
          orderButton.disabled = false;
        })
        .catch(function () {
          orderError.textContent = "未收到下单结果，请先在购买记录中核对。";
          orderButton.disabled = false;
        });
    });
  }

  // 订单详情只根据服务端返回的可用操作显示控件。状态变更后再读订单，不推断资金结果。
  const byId = id => document.getElementById(id);
  const section = byId('order-detail');
  if (!section) return;
  const data = byId('order-data');
  const loading = byId('order-loading');
  const message = byId('order-message');
  const feedback = byId('order-feedback');
  const refresh = byId('order-refresh');
  const dialog = byId('action-dialog');
  const form = byId('action-form');
  const submit = byId('action-submit');
  const back = byId('action-back');
  const actions = section.querySelectorAll('[data-action]');
  const text = (id, value) => { byId(id).textContent = value; };
  const dateFormat = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', year:'numeric', month:'2-digit', day:'2-digit',
    hour:'2-digit', minute:'2-digit', second:'2-digit', hourCycle:'h23'
  });
  const formatTime = value => value ? dateFormat.format(new Date(value)) : '';
  const reviewLabels = {open:'待复核', manual:'待人工处理', resolved:'已裁决'};
  let trigger;

  function guidance(order) {
    const buyer = order.viewer_role === 'buyer';
    if (['paid', 'shipped'].includes(order.status) && !order.actions.length) {
      return '当前身份仅可查看订单。';
    }
    switch (order.status) {
      case 'pending_payment':
        if (order.payment_expired) return '已超过支付期限，等待系统取消订单并解冻货款。';
        if (!buyer) return '买家支付后即可发货。';
        if (!order.actions.length) return '当前身份仅可查看订单。';
        if (!order.actions.includes('pay')) return '货款已冻结，等待支付网关确认。超时未支付将解冻货款。';
        return '货款已冻结。请在截止时间前支付，确认收货后再向卖家放款。';
      case 'paid':
        return buyer ? '货款由平台托管，等待卖家发货。' : '买家已支付。发货后请填写物流单号。';
      case 'shipped':
        return buyer ? '请先核对实物。确认收货后，货款将转给卖家。' : '商品已发出，等待买家确认收货。';
      case 'disputed': return '争议处理中，货款继续冻结，暂停自动收货。';
      case 'completed': return '交易完成，货款已转给卖家。';
      case 'refunded': return '仲裁决定退款，货款已退回买家可用余额。';
      case 'cancelled': return '订单已取消，冻结的货款已解冻。';
      default: return '';
    }
  }

  function progress(order) {
    const stages = ['pending_payment', 'paid'];
    if (order.status === 'cancelled') {
      stages.splice(1, 1, 'cancelled');
    } else if (order.dispute) {
      if (order.shipped_at) stages.push('shipped');
      stages.push('disputed');
      if (order.dispute === 'resolved') stages.push(order.status);
    } else {
      stages.push('shipped', 'completed');
    }
    const index = stages.indexOf(order.status);
    byId('order-progress').replaceChildren(...stages.map((key, i) => {
      const step = document.createElement('li');
      step.textContent = key === 'disputed' && i < index ? '争议复核' : STATUS_LABELS[key];
      if (i < index) step.className = 'passed';
      if (i === index) step.setAttribute('aria-current','step');
      return step;
    }));
  }

  function detail(id, value) {
    text(id, value);
    byId(id).parentElement.hidden = !value;
  }

  function render(order) {
    const buyer = order.viewer_role === 'buyer';
    const link = byId('order-back');
    link.search = buyer ? '?tab=purchases' : '?tab=sales';
    link.textContent = buyer ? '← 购买记录' : '← 卖出记录';
    text('order-role', buyer ? '购买订单' : '卖出订单');
    text('order-id', order.id);
    text('order-status', STATUS_LABELS[order.status] || order.status);
    text('order-amount', order.amount);
    text('order-buyer', order.buyer);
    text('order-seller', order.seller);
    text('order-created', formatTime(order.created_at));
    text('order-product', order.product_title || '历史订单');
    text('order-guidance', guidance(order));
    const photo = byId('order-photo');
    photo.hidden = !order.product_photo;
    photo.onerror = () => { photo.hidden = true; };
    if (order.product_photo) photo.src = order.product_photo;
    const snapshot = order.snapshot;
    byId('order-snapshot').hidden = !snapshot;
    if (snapshot) {
      text('snapshot-facts', [snapshot.category, snapshot.condition, snapshot.campus].filter(Boolean).join(' · '));
      text('snapshot-description', snapshot.description || '卖家未填写商品描述');
      byId('snapshot-gallery').replaceChildren(...snapshot.photos.map((url, index) => {
        const link = document.createElement('a');
        link.href = url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        const img = document.createElement('img');
        img.alt = '查看商品原图 ' + (index + 1);
        img.loading = 'lazy';
        img.src = url;
        link.append(img);
        return link;
      }));
    }
    detail('order-tracking', order.tracking_number);
    detail('order-shipped', formatTime(order.shipped_at));
    detail('order-due', formatTime(order.payment_deadline));
    detail('order-receipt', formatTime(order.receipt_deadline));
    progress(order);
    byId('order-review').hidden = !order.dispute;
    if (order.dispute) {
      text('review-state', '第 ' + order.review_round + ' 轮 · ' + reviewLabels[order.dispute]);
      const when = order.resolved_at ? '裁决时间 ' + formatTime(order.resolved_at)
        : order.dispute === 'manual' ? '等待管理员重新安排复核。'
        : '复核截止 ' + formatTime(order.review_deadline);
      text('review-when', when);
      text('review-reason', order.dispute_reason);
    }
    actions.forEach(btn => { btn.hidden = !order.actions.includes(btn.dataset.action); });
    data.hidden = false;
  }

  async function request(url, options) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    try {
      return await readJson(await fetch(url, {
        mode:'same-origin', cache:'no-store', signal:controller.signal, ...options
      }));
    } finally {
      clearTimeout(timer);
    }
  }

  async function load(info = '') {
    if (refresh.disabled || dialog.open) return;
    message.hidden = true;
    refresh.disabled = true;
    actions.forEach(btn => { btn.disabled = true; });
    feedback.textContent = info;
    try {
      const result = await request(section.dataset.apiUrl);
      if (result.status === 401) {
        data.hidden = true;
        return goToLogin();
      }
      if (result.status === 403) {
        data.hidden = true;
        message.textContent = '订单不存在或您没有权限查看。';
        message.hidden = false;
        return;
      }
      if (result.status !== 200 || !UUID_PATTERN.test(result.data.id)) throw new Error();
      render(result.data);
      actions.forEach(btn => { btn.disabled = false; });
      if (info) byId('order-status').focus({preventScroll:true});
    } catch {
      data.hidden = true;
      message.textContent = '无法读取最新订单，请刷新状态。';
      message.hidden = false;
    } finally {
      loading.hidden = true;
      refresh.disabled = false;
    }
  }

  const prompts = {
    pay: ['模拟支付', '模拟支付仅确认订单状态，货款仍由平台托管。', '确认支付', '支付成功。'],
    cancel: ['取消订单', '取消后将解冻货款，商品恢复在售。', '确认取消', '订单已取消。'],
    ship: ['填写物流单号', '提交后，买家可以查看物流单号。', '确认发货', '发货信息已提交。', 'tracking_number'],
    confirm: ['确认收货', '确认后将向卖家放款，无法撤回。请核对商品后操作。', '确认放款', '已确认收货。'],
    dispute: ['发起争议', '交易双方和仲裁员均可查看说明。提交后暂停放款。', '提交争议', '争议已提交。', 'reason']
  };
  actions.forEach(btn => btn.addEventListener('click', () => {
    trigger = btn;
    const [title, description, label, , field] = prompts[btn.dataset.action];
    form.reset();
    text('action-title', title);
    text('action-description', '订单金额 ¥' + byId('order-amount').textContent + '。' + description);
    text('action-error', '');
    text('action-submit', label);
    submit.classList.toggle('problem', btn.dataset.action === 'cancel');
    form.querySelectorAll('[name]').forEach(input => {
      input.disabled = input.name !== field;
      input.closest('label').hidden = input.disabled;
    });
    dialog.showModal();
    if (field) form.elements.namedItem(field).focus();
  }));

  back.addEventListener('click', () => dialog.close());
  dialog.addEventListener('cancel', event => { if (submit.disabled) event.preventDefault(); });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (submit.disabled || !trigger) return;
    const [, , label, success, field] = prompts[trigger.dataset.action];
    const payload = {};
    if (field) {
      const input = form.elements.namedItem(field);
      if (!input.value.trim()) {
        text('action-error', '请填写有效内容。');
        input.focus();
        return;
      }
      payload[field] = input.value.trim();
    }
    back.disabled = submit.disabled = true;
    text('action-submit', '提交中…');
    text('action-error', '');
    let info;
    try {
      const result = await request(trigger.dataset.url, {
        method:'POST', headers:{'Content-Type':'application/json','X-CSRFToken':csrfToken()},
        body:JSON.stringify(payload)
      });
      if (result.status === 401) return goToLogin();
      if (result.status === 400 && field) {
        text('action-error', field === 'reason' ? '请检查争议说明。' : '请检查物流单号，不能包含控制字符。');
        return;
      }
      if ([200,201].includes(result.status) && result.data.status) info = success;
      else if (result.status === 409) info = '操作未完成，请核对最新订单状态。';
      else if (result.status === 403) info = '暂无操作权限或页面已过期，请重新加载页面。';
      else info = '提交结果未知，请先核对订单状态。';
    } catch {
      info = '网络异常，请先核对订单状态。';
    } finally {
      back.disabled = submit.disabled = false;
      text('action-submit', label);
    }
    dialog.close();
    await load(info);
  });

  refresh.addEventListener('click', () => load());
  window.addEventListener('pageshow', event => {
    if (event.persisted) location.reload();
  });
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) load();
  });
  load();
})();
