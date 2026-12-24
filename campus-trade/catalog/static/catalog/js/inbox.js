(() => {
  const badge = document.getElementById('inbox-badge');
  if (!badge) return;
  let pending = false;
  async function refresh() {
    if (pending || document.hidden) return;
    pending = true;
    try {
      const response = await fetch(badge.dataset.countUrl, {cache: 'no-store', mode: 'same-origin'});
      if (response.status === 401) {
        badge.hidden = true;
        return;
      }
      if (!response.ok) return;
      const {unread} = await response.json();
      if (!Number.isSafeInteger(unread) || unread < 0) return;
      badge.hidden = !unread;
      badge.textContent = unread > 99 ? '99+' : String(unread);
      badge.setAttribute('aria-label', unread + ' 条未读');
    } catch {
      // 切换网络时保留上一次计数。
    } finally {
      pending = false;
    }
  }
  document.addEventListener('visibilitychange', refresh);
  window.addEventListener('pageshow', event => { if (event.persisted) refresh(); });
  window.setInterval(refresh, 30000);
})();
