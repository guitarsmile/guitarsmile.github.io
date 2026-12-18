'use strict';

const page = document.documentElement;
const en = page.lang === 'en';
const theme = document.querySelector('#theme');
theme.hidden = false;
theme.setAttribute('aria-pressed', String(page.dataset.theme === 'light'));
theme.addEventListener('click', () => {
  const light = page.dataset.theme !== 'light';
  page.dataset.theme = light ? 'light' : 'dark';
  theme.setAttribute('aria-pressed', String(light));
  try {
    localStorage.setItem('theme', page.dataset.theme);
  } catch {
    // O tema continua funcional quando o navegador bloqueia o armazenamento.
  }
});

if (navigator.clipboard?.writeText) {
  for (const button of document.querySelectorAll('.copy-btn')) {
    const label = button.textContent;
    let reset;
    button.hidden = false;
    button.addEventListener('click', async () => {
      const code = button.closest('.code-wrap').querySelector('pre code');
      try {
        await navigator.clipboard.writeText(code.textContent);
        button.textContent = en ? 'Copied' : 'Copiado';
      } catch {
        button.textContent = en ? 'Select and copy manually' : 'Selecione e copie manualmente';
      }
      clearTimeout(reset);
      reset = setTimeout(() => { button.textContent = label; }, 2400);
    });
  }
}

// A largura útil também muda com a fonte carregada e a orientação da tela.
for (const region of document.querySelectorAll('.table-wrap')) {
  const hint = region.previousElementSibling;
  const firstColumn = region.querySelector('th');
  function updateTable() {
    hint.hidden = region.scrollWidth <= region.clientWidth;
    if (hint.hidden) region.removeAttribute('aria-describedby');
    else region.setAttribute('aria-describedby', hint.id);
    // Preserve espaço para ler os valores ao lado do nome de cada linha.
    region.classList.toggle('pin-labels', !hint.hidden && firstColumn.offsetWidth <= region.clientWidth * .45);
  }
  updateTable();
  if ('ResizeObserver' in window) {
    const observer = new ResizeObserver(updateTable);
    observer.observe(region);
    observer.observe(region.querySelector('table'));
    observer.observe(firstColumn);
  }
}

const dialog = document.querySelector('#figure');
if (dialog?.showModal) {
  const canvas = dialog.querySelector('.canvas');
  const image = canvas.querySelector('img');
  const zoom = dialog.querySelector('#zoom');
  function setZoom(large) {
    canvas.classList.toggle('large', large);
    zoom.setAttribute('aria-pressed', String(large));
    zoom.textContent = large ? (en ? 'Fit to width' : 'Ajustar à largura') : (en ? 'Zoom in' : 'Aumentar');
    canvas.scrollTo(0, 0);
  }
  zoom.addEventListener('click', () => setZoom(!canvas.classList.contains('large')));
  for (const link of document.querySelectorAll('.zoom')) {
    link.addEventListener('click', event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
      event.preventDefault();
      image.src = link.href;
      image.alt = link.querySelector('img').alt;
      dialog.showModal();
      setZoom(canvas.clientWidth < 800);
    });
  }
  dialog.addEventListener('click', event => {
    if (event.target === dialog) dialog.close();
  });
}
