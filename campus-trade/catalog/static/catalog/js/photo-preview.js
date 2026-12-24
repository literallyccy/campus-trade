(() => {
  const form = document.getElementById('sell-editor');
  const slots = [...form.querySelectorAll('.photo-slot')];
  const {title,price,category,description} = form.elements;
  const money = new Intl.NumberFormat('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
  function summary() {
    const condition = form.querySelector('input[name=condition]:checked');
    const status = condition?.nextElementSibling.textContent;
    const amount = price.valueAsNumber;
    const hasPrice = Number.isFinite(amount) && amount > 0 && price.validity.valid;
    const name = title.value.trim();
    const type = category.selectedOptions[0]?.textContent;
    document.querySelector('.preview-line').hidden = !name && !status && !hasPrice && !slots.some(slot => slot.querySelector("input[type=file]").files.length) && category.value === 'other';
    document.getElementById('preview-title').textContent = name || type;
    document.getElementById('preview-category').textContent = [name && type,status].filter(Boolean).join(' · ');
    document.getElementById('preview-price').textContent = hasPrice ? '¥ ' + money.format(amount) : '';
    document.getElementById('description-count').textContent = description.value.length + ' / ' + description.maxLength;
  }
  form.addEventListener('input',summary);
  form.addEventListener('change',summary);
  title.addEventListener('input', () => title.setCustomValidity(title.value && !title.value.trim() ? '请填写商品名称。' : ''));
  const controls = slots.map(slot => {
    const photo = slot.querySelector('input[type=file]');
    const remove = slot.querySelector('input[type=hidden]');
    const zone = slot.querySelector('.drop-zone');
    const saved = slot.querySelector('.saved-photo');
    const prompt = slot.querySelector('.slot-prompt');
    const canvas = slot.querySelector('canvas');
    const replace = slot.querySelector('.slot-replace');
    const clear = slot.querySelector('button');
    const feedback = slot.querySelector('[role=status]');
    function error(message) {
      feedback.textContent = message;
      feedback.classList.add('invalid');
      photo.setCustomValidity(message);
    }
    let revision = 0;
    async function preview() {
      const ticket = ++revision;
      const file = photo.files[0];
      if (file) remove.value = '0';
      const hasOriginal = saved && remove.value !== '1';
      if (saved) saved.hidden = !hasOriginal || !!file;
      clear.hidden = !file && !saved;
      clear.textContent = !file && saved && !hasOriginal ? '撤销移除' : '移除照片';
      prompt.hidden = false;
      canvas.hidden = replace.hidden = true;
      feedback.textContent = '';
      feedback.classList.remove('invalid');
      photo.setCustomValidity('');
      summary();
      if (!file) {
        prompt.hidden = !!hasOriginal;
        replace.hidden = !hasOriginal;
        return;
      }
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
      if (!photo.files.length && saved) remove.value = remove.value === '1' ? '0' : '1';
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
    window.addEventListener('pageshow',preview);
    preview();
    return {choose, empty: () => !photo.files.length && (!saved || remove.value === '1')};
  });
  document.addEventListener('paste',event => {
    const file = event.clipboardData?.files[0];
    const target = controls.find(control => control.empty());
    if (!target || !file?.type.startsWith('image/') || event.clipboardData.getData('text/plain')) return;
    event.preventDefault();
    target.choose(file);
  });
  summary();
})();
