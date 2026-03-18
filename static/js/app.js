/* ── Upload drag-and-drop ──────────────────────────────────── */
const zone = document.getElementById('upload-zone');
const inp  = document.getElementById('file-input');
const form = document.getElementById('upload-form');

if (zone && inp) {
  zone.addEventListener('click', () => inp.click());
  zone.addEventListener('dragover',  e => { e.preventDefault(); zone.classList.add('drag-over'); });
  zone.addEventListener('dragleave', () => zone.classList.remove('drag-over'));
  zone.addEventListener('drop', e => {
    e.preventDefault();
    zone.classList.remove('drag-over');
    if (e.dataTransfer.files.length) {
      inp.files = e.dataTransfer.files;
      updateZoneLabel(e.dataTransfer.files[0].name);
      if (form) form.submit();
    }
  });
  inp.addEventListener('change', () => {
    if (inp.files.length) {
      updateZoneLabel(inp.files[0].name);
      if (form) form.submit();
    }
  });
}

function updateZoneLabel(name) {
  const p = zone ? zone.querySelector('p') : null;
  if (p) p.textContent = `Selected: ${name} — uploading...`;
}

/* ── JSON syntax highlighting ──────────────────────────────── */
function highlightJSON(raw) {
  const escaped = raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');

  return escaped.replace(
    /("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+\-]?\d+)?)/g,
    match => {
      if (/^".*":$/.test(match))         return `<span class="jk">${match}</span>`;
      if (/"PASS"/.test(match))          return `<span class="jp">${match}</span>`;
      if (/"FAIL"/.test(match))          return `<span class="jf">${match}</span>`;
      if (/^"/.test(match))              return `<span class="js">${match}</span>`;
      if (/true|false|null/.test(match)) return `<span class="jb">${match}</span>`;
      return `<span class="jn">${match}</span>`;
    }
  );
}

const codeEl = document.getElementById('json-code');
if (codeEl) {
  const raw = codeEl.textContent;
  codeEl.innerHTML = highlightJSON(raw);
}

/* ── Copy JSON ─────────────────────────────────────────────── */
const copyBtn = document.getElementById('copy-json');
if (copyBtn && codeEl) {
  copyBtn.addEventListener('click', () => {
    navigator.clipboard.writeText(codeEl.textContent.replace(/\n$/, ''))
      .then(() => {
        copyBtn.textContent = 'Copied!';
        setTimeout(() => copyBtn.textContent = 'Copy', 2000);
      });
  });
}

/* ── Auto-dismiss flash messages ───────────────────────────── */
const flash = document.getElementById('flash-msg');
if (flash) {
  setTimeout(() => {
    flash.style.transition = 'opacity .5s';
    flash.style.opacity    = '0';
    setTimeout(() => flash.remove(), 500);
  }, 4000);
}

/* ── Confirm destructive actions ───────────────────────────── */
document.querySelectorAll('[data-confirm]').forEach(el => {
  el.addEventListener('click', e => {
    if (!confirm(el.dataset.confirm)) e.preventDefault();
  });
});

/* ── Stat counter animation ────────────────────────────────── */
document.querySelectorAll('.stat-card .val[data-count]').forEach(el => {
  const target = parseInt(el.dataset.count, 10);
  let current  = 0;
  const step   = Math.ceil(target / 20);
  const timer  = setInterval(() => {
    current = Math.min(current + step, target);
    el.textContent = current;
    if (current >= target) clearInterval(timer);
  }, 40);
});
