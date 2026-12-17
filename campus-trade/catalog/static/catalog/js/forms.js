(() => {
  const form = document.querySelector('.entry-form');
  const submit = form.querySelector('.commit');
  const label = submit.querySelector('span');
  const action = label.textContent;
  form.addEventListener('submit', event => {
    if (event.defaultPrevented) return;
    if (submit.disabled) {
      event.preventDefault();
      return;
    }
    submit.disabled = true;
    label.textContent = form.dataset.busy;
    form.setAttribute('aria-busy','true');
  });
  window.addEventListener('pageshow', () => {
    submit.disabled = false;
    label.textContent = action;
    form.removeAttribute('aria-busy');
  });

  const toggle = document.getElementById('reveal');
  if (!toggle) return;
  const password = document.getElementById(toggle.getAttribute('aria-controls'));
  const caps = document.getElementById('caps');
  const username = form.elements.username;
  username.autocomplete = 'username';
  username.placeholder = ' ';
  password.placeholder = ' ';
  password.autocomplete = 'current-password';
  toggle.hidden = false;
  function reveal(visible) {
    password.type = visible ? 'text' : 'password';
    toggle.setAttribute('aria-pressed',String(visible));
    toggle.setAttribute('aria-label',visible ? '隐藏密码' : '显示密码');
  }
  toggle.addEventListener('mousedown', event => event.preventDefault());
  toggle.addEventListener('click', () => reveal(password.type === 'password'));
  for (const type of ['keydown','keyup']) {
    password.addEventListener(type, e => { caps.hidden = !e.getModifierState?.('CapsLock'); });
  }
  password.addEventListener('blur', () => { caps.hidden = true; });
  form.addEventListener('submit', () => reveal(false));
  window.addEventListener('pagehide', () => reveal(false));
})();
