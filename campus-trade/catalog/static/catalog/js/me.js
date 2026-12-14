(() => {
  const root = document.getElementById('personal');
  const modal = document.getElementById('listing-confirm');
  const accept = document.getElementById('accept');
  const cancel = document.getElementById('keep');
  const notice = document.getElementById('my-notice');
  const reduce = matchMedia('(prefers-reduced-motion: reduce)');
  let form, timer, pending, saving = false;
  function enable() {
    root.querySelectorAll('.record-action button').forEach(b => { b.disabled = false; });
  }
  enable();
  function tell(text) {
    clearTimeout(timer);
    notice.textContent = text;
    timer = setTimeout(() => { notice.textContent = ''; }, 3200);
  }
  window.addEventListener('pageshow', event => {
    if (event.persisted) location.reload();
  });

  async function navigate(url, push = false, page = false, changed = null) {
    pending?.abort();
    const controller = new AbortController();
    pending = controller;
    root.setAttribute('aria-busy','true');
    try {
      const res = await fetch(url, {signal:controller.signal, mode:'same-origin',cache:'no-store'});
      if (!res.ok || res.redirected) throw new Error('Reload');
      const parsed = new DOMParser().parseFromString(await res.text(), 'text/html');
      const next = parsed.querySelector('#personal');
      if (controller.signal.aborted) return;
      if (!next || next.dataset.owner !== root.dataset.owner) throw new Error('Reload');
      const oldTab = root.querySelector('.my-tabs [aria-current]').getBoundingClientRect();
      if (push) history.pushState(null,'',url);
      root.replaceChildren(...next.childNodes);
      enable();
      const tab = root.querySelector('.my-tabs [aria-current]');
      if (page) root.querySelector('.my-tabs').scrollIntoView({block:'start'});
      if (push) {
        const focus = page ? tab : root.querySelector('a[data-local][aria-current][href="'+new URL(url).search+'"]');
        (focus || tab).focus({preventScroll:true});
      }
      if (!reduce.matches && tab.animate) {
        const current = tab.getBoundingClientRect();
        if (current.left !== oldTab.left) {
          tab.animate([{transform:'translateX('+(oldTab.left-current.left)+'px)'},{transform:'none'}],
            {duration:220,easing:'cubic-bezier(.23,1,.32,1)',pseudoElement:'::after'});
        }
      }
      if (changed) {
        const row = root.querySelector('[data-row="'+changed+'"]');
        const focus = row?.querySelector('button') || root.querySelector('.filters [aria-current]');
        focus.focus({preventScroll:true});
        if (row && row.animate && !reduce.matches) {
          row.animate([{backgroundColor:'#fff0ed'},{backgroundColor:'transparent'}],{duration:700});
        }
      }
    } catch {
      if (!controller.signal.aborted) location.assign(url);
    } finally {
      if (pending === controller) root.removeAttribute('aria-busy');
    }
  }
  root.addEventListener('click', event => {
    const link = event.target.closest('a[data-local]');
    if (!link || event.ctrlKey || event.shiftKey || event.altKey || event.metaKey || event.button) return;
    event.preventDefault();
    if (!saving) navigate(link.href, true, !!link.closest('.pager'));
  });
  window.addEventListener('popstate', () => {
    if (modal.open && !saving) modal.close();
    navigate(location.href);
  });
  root.addEventListener('submit',event => {
    event.preventDefault();
    if (saving || root.hasAttribute('aria-busy')) return;
    form = event.target;
    const withdrawal = form.dataset.action === 'withdraw';
    modal.dataset.action = form.dataset.action;
    document.getElementById('question').textContent = withdrawal ? '撤销发布？' : '重新发布？';
    document.getElementById('chosen').textContent = form.closest('.record').querySelector('strong').textContent;
    document.getElementById('consequence').textContent = withdrawal ?
      '商品将从集市下架，发布记录会保留。之后可以在“已撤回”中重新发布。' :
      '商品将按原来的价格重新上架，其他人可以查看和下单。';
    accept.textContent = withdrawal ? '确认撤回' : '确认发布';
    modal.showModal();
  });
  cancel.addEventListener('click', () => modal.close());
  modal.addEventListener('cancel', e => { if (saving) e.preventDefault(); });
  modal.addEventListener('click', e => {
    if (saving || e.target !== modal) return;
    const r = modal.getBoundingClientRect();
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) modal.close();
  });
  accept.addEventListener('click', async () => {
    if (saving) return;
    saving = accept.disabled = cancel.disabled = true;
    const id = form.closest('.record').dataset.row;
    accept.textContent = '处理中…';
    try {
      const response = await fetch(form.action,{method:'POST',mode:'same-origin',body:new FormData(form),
        headers:{Accept:'application/json'}});
      if (response.redirected) { location.reload(); return; }
      const data = response.headers.get('content-type')?.includes('application/json') ? await response.json() : {};
      modal.close();
      tell(data.detail || '操作未完成，请刷新后重试。');
      await navigate(location.href,false,false,response.ok ? id : null);
    } catch {
      modal.close();
      tell('网络异常，请刷新确认商品状态。');
    } finally {
      saving = accept.disabled = cancel.disabled = false;
    }
  });
})();
