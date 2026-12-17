(() => {
  const reduce = matchMedia('(prefers-reduced-motion: reduce)');
  const back = document.querySelector('.market-back');
  // Use the browser's own history for a direct return to the same scroll position.
  const nav = window.navigation;
  const trail = nav?.entries().slice(0, nav.currentEntry.index).reverse() || [];
  const previous = trail.find(entry => !entry.url || !/^\/products\/\d+\/$/.test(new URL(entry.url).pathname));
  const source = previous?.url || document.referrer;
  if (source) {
    const origin = new URL(source);
    if (origin.origin === location.origin && origin.pathname === back.pathname) {
      back.href = origin.href;
      if (previous) back.addEventListener('click', event => {
        if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        history.go(previous.index - nav.currentEntry.index);
      });
    }
  }
  const copy = document.getElementById('copy-link');
  if (navigator.clipboard?.writeText) {
    copy.hidden = false;
    let timer;
    copy.addEventListener('click', async () => {
      const label = copy.querySelector('span');
      try {
        await navigator.clipboard.writeText(location.origin + location.pathname);
        label.textContent = '已复制';
      } catch {
        label.textContent = '请从地址栏复制';
      }
      clearTimeout(timer);
      timer = setTimeout(() => { label.textContent = '复制链接'; }, 1800);
    });
  }

  const viewer = document.getElementById('viewer');
  if (!viewer) return;
  const opener = document.querySelector('.listing-shot');
  const zoom = viewer.querySelector('.zoom-shot');
  const image = zoom.querySelector('img');
  let closing = false;
  function magnify(on) {
    zoom.setAttribute('aria-pressed', String(on));
    zoom.setAttribute('aria-label', on ? '还原照片' : '放大照片');
  }
  function setOrigin(event) {
    const box = zoom.getBoundingClientRect();
    const x = (event.clientX - box.left) * 100 / box.width;
    const y = (event.clientY - box.top) * 100 / box.height;
    image.style.transformOrigin = x + '% ' + y + '%';
  }
  zoom.addEventListener('click', event => {
    if (event.detail) setOrigin(event);
    else image.style.transformOrigin = 'center';
    magnify(zoom.getAttribute('aria-pressed') !== 'true');
  });
  zoom.addEventListener('pointermove', event => {
    if (zoom.getAttribute('aria-pressed') === 'true') setOrigin(event);
  });
  const thumbs = Array.from(document.querySelectorAll('.thumbs button'));
  if (thumbs.length) {
    const main = opener.querySelector('img');
    const counter = document.querySelector('.thumbs span');
    let current = 0;
    let lastRequest = 0;
    async function display(index, animate) {
      const request = ++lastRequest;
      index = (index + thumbs.length) % thumbs.length;
      const preview = thumbs[index].querySelector('img');
      try { await preview.decode(); } catch { return; }
      if (request !== lastRequest) return;
      current = index;
      magnify(false);
      main.src = image.src = opener.href = preview.src;
      thumbs.forEach((button, i) => button.setAttribute('aria-pressed', String(i === index)));
      counter.textContent = (index + 1) + ' / ' + thumbs.length;
      const target = viewer.open ? image : main;
      if (animate && !reduce.matches && target.animate) {
        target.animate([{opacity:.45}, {opacity:1}], {duration:180, easing:'ease-out'});
      }
    }
    thumbs.forEach((button, i) => button.addEventListener('click', e => display(i, e.detail > 0)));
    viewer.querySelector('.previous').addEventListener('click', e => display(current - 1, e.detail > 0));
    viewer.querySelector('.next').addEventListener('click', e => display(current + 1, e.detail > 0));
    document.addEventListener('keydown', e => {
      if (e.metaKey || e.altKey || e.ctrlKey || (!viewer.open && !e.target.closest('.listing-media'))) return;
      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        e.preventDefault();
        display(current + (e.key === 'ArrowRight' ? 1 : -1), false);
      }
    });
    for (const surface of [opener, zoom]) {
      let start;
      surface.addEventListener('touchstart', e => {
        start = e.touches.length === 1 && zoom.getAttribute('aria-pressed') !== 'true' ? e.touches[0] : null;
      }, {passive:true});
      surface.addEventListener('touchend', e => {
        if (!start) return;
        const dx = e.changedTouches[0].clientX - start.clientX;
        const dy = e.changedTouches[0].clientY - start.clientY;
        start = null;
        if (Math.abs(dx) > 44 && Math.abs(dx) > 1.5 * Math.abs(dy)) {
          if (e.cancelable) e.preventDefault();
          display(current + (dx < 0 ? 1 : -1), true);
        }
      }, {passive:false});
    }
  }
  if (!viewer.showModal) return;
  opener.addEventListener('click', event => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    viewer.showModal();
  });
  async function close() {
    if (closing) return;
    closing = true;
    if (!reduce.matches && viewer.animate) {
      await viewer.animate([{opacity: 1}, {opacity: 0}], {duration: 130}).finished.catch(() => {});
    }
    viewer.close();
    magnify(false);
    closing = false;
  }
  viewer.addEventListener('cancel', event => { event.preventDefault(); close(); });
  viewer.addEventListener('click', event => {
    if (event.target === viewer || event.target.closest('.close-view')) close();
  });
})();
