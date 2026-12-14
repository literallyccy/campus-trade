(() => {
  'use strict';
  const header = document.getElementById('site-header');
  if (header) {
    const onScroll = () => header.classList.toggle('is-scrolled', window.scrollY > 8);
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
  }

  const bar = document.getElementById('categories');
  const results = document.getElementById('market-results');
  if (!bar || !results) return;
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const key = 'campus-trade.goods-view';
  let mode = 'grid';
  function paintView() {
    results.querySelector('.ledger')?.classList.toggle('photo-grid', mode === 'grid');
    const toggle = results.querySelector('.view-switch');
    if (!toggle) return;
    toggle.hidden = false;
    toggle.querySelectorAll('button').forEach(button => {
      button.setAttribute('aria-pressed', String(button.dataset.mode === mode));
    });
  }
  function restoreView() {
    try { mode = localStorage.getItem(key) === 'list' ? 'list' : 'grid'; }
    catch { /* 浏览器禁用存储时沿用当前选择 */ }
    paintView();
  }
  restoreView();
  window.addEventListener('pageshow', event => { if (event.persisted) restoreView(); });

  // 使用事件委托，替换内容后原生链接和切换按钮仍可用。
  results.addEventListener('click', event => {
    const button = event.target.closest('button[data-mode]');
    if (button) {
      mode = button.dataset.mode;
      paintView();
      try { localStorage.setItem(key, mode); } catch { /* 仅在本页生效 */ }
      return;
    }
    const row = event.target.closest('[data-href]');
    if (!row || event.target.closest('a,button,input,select,textarea,label')) return;
    if (window.getSelection()?.toString()) return;
    window.location.assign(row.dataset.href);
  });

  const links = Array.from(bar.querySelectorAll('a[data-category]'));
  const marker = bar.querySelector('.aisle-marker');
  const active = () => bar.querySelector('[aria-current]');
  function position(link, animate) {
    const left = link.offsetLeft;
    const width = link.offsetWidth;
    const instant = !animate || reduced.matches;
    bar.classList.toggle('instant', instant);
    marker.style.transform = 'translateX(' + left + 'px)';
    if (left < bar.scrollLeft || left + width > bar.scrollLeft + bar.clientWidth) {
      bar.scrollTo({left: left + (width - bar.clientWidth) / 2, behavior: instant ? 'instant' : 'smooth'});
    }
  }
  position(active(), false);
  marker.hidden = false;
  bar.classList.add('enhanced');
  window.addEventListener('resize', () => position(active(), false));

  // 不支持局部导航时保留普通链接和服务端筛选。
  if (!window.fetch || !window.AbortController || !history.pushState) return;
  const form = document.querySelector('.hero .search');
  const search = form.querySelector('input[name=q]');
  let pending;
  let displayed = location.pathname + location.search;
  function select(link, animate) {
    position(link, animate);
    active()?.removeAttribute('aria-current');
    link.setAttribute('aria-current', 'page');
  }
  async function navigate(url, push, animate) {
    const category = url.searchParams.get('category') || '';
    const target = links.find(link => link.dataset.category === category) || links[0];
    const address = url.pathname + url.search;
    pending?.abort();
    select(target, animate);
    if (address === displayed) {
      results.removeAttribute('aria-busy');
      return;
    }
    const request = new AbortController();
    pending = request;
    results.setAttribute('aria-busy', 'true');
    try {
      const response = await fetch(address, { signal: request.signal, mode: 'same-origin' });
      if (!response.ok || response.redirected) throw new Error('Navigation failed');
      const page = new DOMParser().parseFromString(await response.text(), 'text/html');
      const next = page.querySelector('#market-results');
      if (!next || !page.querySelector('.hero .search')) throw new Error('Invalid page');
      if (request.signal.aborted) return;
      if (push) history.pushState(null, '', address);
      displayed = address;
      // 搜索栏保持焦点和未提交的输入，只同步分类和清除链接。
      form.querySelector('input[name=category]')?.remove();
      const categoryInput = page.querySelector('.hero input[name=category]');
      if (categoryInput) form.insertBefore(categoryInput, search);
      const clear = form.querySelector('.clear');
      if (clear) clear.href = page.querySelector('.hero .clear').href;
      results.replaceChildren(...next.childNodes);
      paintView();
      if (animate && !reduced.matches && results.animate) {
        results.animate([{opacity: .65, transform: 'translateY(4px)'}, {opacity: 1, transform: 'none'}],
          {duration: 170, easing: 'cubic-bezier(.23,1,.32,1)'});
      }
    } catch {
      if (!request.signal.aborted) location.assign(address);
    } finally {
      if (pending === request) results.removeAttribute('aria-busy');
    }
  }
  bar.addEventListener('click', event => {
    const link = event.target.closest('a[data-category]');
    if (!link || event.defaultPrevented || event.button || event.metaKey || event.ctrlKey ||
        event.altKey || event.shiftKey) return;
    event.preventDefault();
    const url = new URL(link.href);
    if (!link.dataset.category) url.searchParams.delete('category');
    navigate(url, true, event.detail !== 0);
  });
  window.addEventListener('popstate', () => navigate(new URL(location.href), false, false));
})();
