(() => {
  const form = document.getElementById('sell-editor');
  const photo = form.elements.photo;
  const zone = photo.closest('.drop-zone');
  const canvas = document.getElementById('photo-preview');
  const feedback = document.getElementById('photo-feedback');
  const clear = document.getElementById('clear-photo');
  const prompt = document.getElementById('photo-prompt');
  const replace = document.getElementById('replace-photo');
  const {title,price,category,description} = form.elements;
  const money = new Intl.NumberFormat('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
  function summary() {
    const condition = form.querySelector('input[name=condition]:checked');
    const status = condition?.nextElementSibling.textContent;
    const amount = price.valueAsNumber;
    const hasPrice = Number.isFinite(amount) && amount > 0 && price.validity.valid;
    const name = title.value.trim();
    const type = category.selectedOptions[0]?.textContent;
    document.querySelector('.preview-line').hidden = !name && !status && !hasPrice && !photo.files.length && category.value === 'other';
    document.getElementById('preview-title').textContent = name || type;
    document.getElementById('preview-category').textContent = [name && type,status].filter(Boolean).join(' · ');
    document.getElementById('preview-price').textContent = hasPrice ? '¥ ' + money.format(amount) : '';
    document.getElementById('description-count').textContent = description.value.length + ' / ' + description.maxLength;
  }
  form.addEventListener('input',summary);
  form.addEventListener('change',summary);
  title.addEventListener('input', () => title.setCustomValidity(title.value && !title.value.trim() ? '请填写商品名称。' : ''));
  function error(message) {
    feedback.textContent = message;
    feedback.classList.add('invalid');
    photo.setCustomValidity(message);
  }
  let revision = 0;
  async function preview() {
    const ticket = ++revision;
    const file = photo.files[0];
    clear.hidden = !file;
    prompt.hidden = false;
    canvas.hidden = replace.hidden = true;
    feedback.textContent = '';
    feedback.classList.remove('invalid');
    photo.setCustomValidity('');
    summary();
    if (!file) return;
    if (file.size > 5*1024*1024) return error('照片超过 5 MB，请压缩或更换。');
    if (file.type && !['image/jpeg','image/png','image/webp'].includes(file.type)) {
      return error('请选择 JPG、PNG 或 WebP 格式的照片。');
    }
    if (!window.createImageBitmap) {
      feedback.textContent = file.name;
      return;
    }
    feedback.textContent = '正在读取照片…';
    let bitmap;
    try {
      bitmap = await createImageBitmap(file);
      if (revision !== ticket) return;
      if (bitmap.width * bitmap.height > 24000000) return error('照片分辨率过高，请缩小后重新选择。');
      const scale = Math.min(1,1200/Math.max(bitmap.width,bitmap.height));
      canvas.width = Math.max(1, Math.round(bitmap.width * scale));
      canvas.height = Math.max(1, Math.round(bitmap.height * scale));
      canvas.getContext('2d').drawImage(bitmap,0,0,canvas.width,canvas.height);
      canvas.hidden = replace.hidden = false;
      prompt.hidden = true;
      feedback.textContent = file.name;
    } catch {
      if (revision === ticket) error('无法读取照片，请更换文件。');
    } finally {
      bitmap?.close();
    }
  }
  photo.addEventListener('change',preview);
  clear.addEventListener('click', () => {
    photo.value = '';
    preview();
    photo.focus();
  });
  function choose(file) {
    const transfer = new DataTransfer();
    transfer.items.add(file);
    photo.files = transfer.files;
    preview();
  }
  zone.addEventListener('dragover',event => {
    event.preventDefault();
    zone.classList.add('dragging');
  });
  zone.addEventListener('dragleave',() => zone.classList.remove('dragging'));
  zone.addEventListener('drop',event => {
    event.preventDefault();
    zone.classList.remove('dragging');
    if (event.dataTransfer.files.length) choose(event.dataTransfer.files[0]);
  });
  document.addEventListener('paste',event => {
    const file = event.clipboardData?.files[0];
    if (!file?.type.startsWith('image/') || photo.files.length || event.clipboardData.getData('text/plain')) return;
    event.preventDefault();
    choose(file);
  });
  window.addEventListener('pageshow',preview);
  summary();
})();
