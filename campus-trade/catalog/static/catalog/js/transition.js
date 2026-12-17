(() => {
  const root = document.documentElement;
  const reduce = matchMedia('(prefers-reduced-motion: reduce)');
  const key = 'campus-trade.market-entry';
  const atHome = () => location.pathname === '/' && !location.search;
  let entering = false;
  let returning = false;
  // 在第一帧前区分主动点回集市和浏览器后退。后退仍沿用商品照片转场。
  try {
    const stamp = Number(sessionStorage.getItem(key));
    sessionStorage.removeItem(key);
    entering = atHome() && Date.now() - stamp < 6000 && !reduce.matches &&
      performance.getEntriesByType('navigation')[0]?.type !== 'back_forward';
  } catch { /* 无存储时使用浏览器默认转场 */ }
  if (entering) {
    root.classList.add('market-entry');
    window.addEventListener('pageshow', () => {
      setTimeout(() => root.classList.remove('market-entry'), 480);
    }, {once:true});
  }
  document.addEventListener('click', event => {
    if (event.defaultPrevented || event.button || event.metaKey || event.ctrlKey ||
        event.altKey || event.shiftKey) return;
    const link = event.target.closest('a[href]');
    if (!link || link.origin !== location.origin || link.pathname !== '/' ||
        link.search || link.hash || link.target || link.hasAttribute('download')) return;
    const motion = !reduce.matches && event.detail > 0;
    // 在首页再次点导航时保留当前内容，滚回页首，避免重复加载整页。
    if (atHome() && link.closest('#site-header') && document.querySelector('#market-results')) {
      event.preventDefault();
      window.scrollTo({top:0, behavior:motion ? 'smooth' : 'instant'});
      if (motion && Element.prototype.animate) {
        document.querySelectorAll('.exchange-print path:nth-child(-n+2)').forEach((arrow,i) => {
          arrow.getAnimations().forEach(a => a.cancel());
          arrow.animate([{transform:'none'}, {transform:'translateX('+(i ? 9 : -9)+'px)'}, {transform:'none'}],
                        {duration:270,easing:'cubic-bezier(.32,0,.25,1)'});
        });
      }
      return;
    }
    if (!motion || !link.matches('#site-header a, .market-back, .back, .browse, .none-yet a, .empty a')) return;
    returning = true;
    try { sessionStorage.setItem(key, String(Date.now())); } catch {}
  });
  window.addEventListener('pageshow', () => { returning = false; });
  if (!('onpageswap' in window) || !('onpagereveal' in window)) return;

  function match(transition, otherUrl, useRelated) {
    if (!transition || !otherUrl) return;
    const path = new URL(otherUrl).pathname;
    const gallery = document.querySelector('.ledger');
    const detail = document.querySelector('.listing-shot');
    const thumb = gallery
      ? Array.from(gallery.querySelectorAll('[data-href]')).find(row => row.dataset.href === path)
          ?.querySelector('.row-thumb')
      : null;
    const related = Array.from(document.querySelectorAll('.related')).find(a => a.pathname === path);
    const pair = (useRelated && related?.querySelector('.related-image')) || thumb || detail;
    if (pair) {
      const rect = pair.getBoundingClientRect();
      if (rect.bottom <= 0 || rect.top >= window.innerHeight) return;
    }
    if (!pair?.querySelector('img')) return;
    pair.classList.add('moving-shot');
    transition.finished.finally(() => pair.classList.remove('moving-shot'));
  }

  window.addEventListener('pageswap', event => {
    const destination = event.activation?.entry;
    if (!event.viewTransition || !destination?.url) return;
    const next = new URL(destination.url);
    if (returning && next.pathname === '/') return;
    if (!document.querySelector('.ledger, .listing-shot') ||
        !(next.pathname === '/' || /^\/products\/\d+\/$/.test(next.pathname))) {
      event.viewTransition.skipTransition();
      return;
    }
    const backwards = event.activation?.navigationType === 'traverse'
      && destination?.index < window.navigation?.currentEntry?.index;
    match(event.viewTransition, destination?.url, !backwards);
  });
  window.addEventListener('pagereveal', event => {
    if (entering && root.classList.contains('market-entry')) return;
    const from = window.navigation?.activation?.from;
    match(event.viewTransition, from?.url || document.referrer, from?.index > window.navigation?.currentEntry?.index);
  });
})();
