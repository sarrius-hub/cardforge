// CardForge front end: plain JS, hash routing, no build step.
for (const fn of ['replaceChildren', 'append']) {   // ignore null/false children
  const orig = Element.prototype[fn];
  Element.prototype[fn] = function (...k) { return orig.apply(this, k.flat().filter(x => x !== null && x !== undefined && x !== false)); };
}
// Page zoom for big screens: 1 up to 2560 CSS px wide, then growing with the width to 1.5 at 3840 px, so every element scales together.
// `--z` is the same number, which the window-based sizes in style.css divide by; pageZoom() (shows.js) reads it back.
function fitZoom() {
  const z = Math.round(Math.min(1.5, Math.max(1, innerWidth / 2560)) * 100) / 100, r = document.documentElement;
  r.style.zoom = z === 1 ? '' : z; r.style.setProperty('--z', z);
}
fitZoom(); addEventListener('resize', fitZoom);
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
function h(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'style' && typeof v === 'object') Object.assign(e.style, v);
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'checked' || k === 'value') e[k] = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  e.append(...kids);
  return e;
}
// line icons: one set, drawn in the text colour
const ICONS = {
  alert: '<path d="M12 9v4"/><path d="M12 17h.01"/><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>',
  refresh: '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/>',
  upload: '<path d="M12 15V4"/><path d="m7 9 5-5 5 5"/><path d="M5 20h14"/>',
  download: '<path d="M12 4v11"/><path d="m7 10 5 5 5-5"/><path d="M5 20h14"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  pencil: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>',
  grip: '<path d="M9 6h.01M15 6h.01M9 12h.01M15 12h.01M9 18h.01M15 18h.01" stroke-width="3"/>',
  sliders: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
  top: '<path d="M12 19V5"/><path d="m6 11 6-6 6 6"/>',
  back: '<path d="M19 12H5"/><path d="m11 18-6-6 6-6"/>',
  forward: '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>',
  external: '<path d="M8 16 16 8"/><path d="M9 8h7v7"/>',
  check: '<path d="m5 12.5 4.5 4.5L19 7"/>',
  eye: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  lock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  unlock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 7.5-2"/>',
  eyeoff: '<path d="M3 3l18 18"/><path d="M10.6 6.1A9.7 9.7 0 0 1 12 6c6.4 0 10 6 10 6a17 17 0 0 1-3.2 3.9M6.6 6.7C3.9 8.4 2 12 2 12s3.6 7 10 7c1.5 0 2.8-.3 4-.8"/>',
  trash: '<path d="M4 7h16"/><path d="M9 7V4.5h6V7"/><path d="M6.5 7l1 12.5h9l1-12.5"/><path d="M10 11v5.5M14 11v5.5"/>',
  bell: '<path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z"/><path d="M10 20.5a2 2 0 0 0 4 0"/>',
  undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>',
  redo: '<path d="m15 14 5-5-5-5"/><path d="M20 9H9.5a5.5 5.5 0 0 0 0 11H13"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  chevron: '<path d="m7 10 5 5 5-5"/>',
  next: '<path d="m10 6 6 6-6 6"/>',
  bolt: '<path d="M13 3 5 13.5h6L10 21l8-10.5h-6z"/>',
  folder: '<path d="M3.5 7A1.5 1.5 0 0 1 5 5.5h4l2 2.5h8a1.5 1.5 0 0 1 1.5 1.5V17a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 17z"/>',
  type: '<path d="M5 7.5V5h14v2.5"/><path d="M12 5v14"/><path d="M9 19h6"/>',
  books: '<path d="M5 4.5v15M9.5 4.5v15"/><path d="m13.5 5.2 5 14"/>',
  disk: '<ellipse cx="12" cy="6" rx="7" ry="2.5"/><path d="M5 6v12c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5V6"/><path d="M5 12c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5"/>',
  image: '<rect x="5" y="3.5" width="14" height="17" rx="1.5"/><path d="m5 16 4-4 3 3 2-2 5 5"/><circle cx="14.5" cy="8.5" r="1.5"/>',
  save: '<path d="M5 4h11l3 3v13H5z"/><path d="M8 4v5h7V4"/><path d="M8 20v-6h8v6"/>',
  info: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5.5"/><path d="M12 7.6v.1"/>',
  dropper: '<path d="m14.5 5.5 4 4"/><path d="M16 4a2.1 2.1 0 0 1 3 0l1 1a2.1 2.1 0 0 1 0 3l-3 3-4-4z"/><path d="m13 9-8.5 8.5V20H7l8.5-8.5"/>',
  log: '<path d="M8 6.5h11M8 12h11M8 17.5h11"/><path d="M4.5 6.5h.01M4.5 12h.01M4.5 17.5h.01" stroke-width="3"/>',
  plug: '<path d="M9 3.5V8M15 3.5V8"/><path d="M6.5 8h11v3.5a5.5 5.5 0 0 1-11 0z"/><path d="M12 17v3.5"/>',
  puzzle: '<path d="M10 4.5a2 2 0 0 1 4 0V7h4.5v4.5H21a2 2 0 0 1 0 4h-2.5V20H14v-2.5a2 2 0 0 0-4 0V20H5.5v-4.5H8a2 2 0 0 0 0-4H5.5V7H10z"/>',
  code: '<path d="m8 8-4.5 4L8 16"/><path d="m16 8 4.5 4-4.5 4"/><path d="m13.5 5-3 14"/>',
  tv: '<rect x="3.5" y="5" width="17" height="11.5" rx="2"/><path d="M9 20h6M12 16.5V20"/>',
  dots: '<path d="M5.5 12h.01M12 12h.01M18.5 12h.01" stroke-width="3.4"/>',
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M15 9V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h3"/>',
};
function icon(name) {
  const e = document.createElement('span');
  e.className = 'ic';
  e.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`;
  return e;
}

// a search box with a small circled cancel button at its right-hand end, one for every search field. Shown only while the
// field has text; pressing it empties the field, fires the field's own "input" event (so the page's filter/refresh runs
// exactly as when typing), calls onClear if given, and keeps the cursor in the field. Returns the wrapper to place on the
// page; keep using the input itself for its value. (The browser's own clear mark is hidden in style.css so it's the same everywhere.)
function clearable(input, onClear) {
  const btn = h('button', {type: 'button', class: 'sclear', 'aria-label': 'Clear search', title: 'Clear',
    onpointerdown: e => e.preventDefault(),  // keep focus (and the phone keyboard) in the field
    onclick: () => { input.value = ''; input.dispatchEvent(new Event('input', {bubbles: true})); if (onClear) onClear(); if (document.activeElement === input || !matchMedia('(pointer:coarse)').matches) input.focus(); }}, icon('x'));  // on a phone, don't pop the keyboard up if the field wasn't in use
  const sync = () => { btn.hidden = !input.value; };
  input.addEventListener('input', sync); sync();
  return h('div', {class: 'sbox'}, input, btn);
}

// a colour box with CardForge's own picker (the browser's opens Windows' dialog in Firefox, which only reports the colour
// on OK): a swatch that opens a small panel (saturation/brightness square, hue bar, hex box) and calls onInput(hex)
// as the colour changes, so the card redraws while you choose. Closes on Escape, Done or a tap outside.
const hexRgb = hx => { const m = /^#?([0-9a-f]{6})$/i.exec(hx || ''); const n = m ? parseInt(m[1], 16) : 0xffffff; return [n >> 16 & 255, n >> 8 & 255, n & 255]; };
const rgbHex = (r, g, b) => '#' + [r, g, b].map(v => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0')).join('').toUpperCase();
function rgbHsv(r, g, b) { r /= 255; g /= 255; b /= 255; const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
  let hue = 0; if (d) hue = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [(hue * 60 + 360) % 360, mx ? d / mx : 0, mx]; }
function hsvRgb(hue, sat, val) { const c = val * sat, x = c * (1 - Math.abs((hue / 60) % 2 - 1)), m = val - c;
  const [r, g, b] = hue < 60 ? [c, x, 0] : hue < 120 ? [x, c, 0] : hue < 180 ? [0, c, x] : hue < 240 ? [0, x, c] : hue < 300 ? [x, 0, c] : [c, 0, x];
  return [(r + m) * 255, (g + m) * 255, (b + m) * 255]; }
function colourIn(value, onInput, label = 'Colour') {
  let hex = (value || '#FFFFFF').toUpperCase();
  const sw = h('button', {type: 'button', class: 'cswatch', 'aria-label': `${label}: ${hex}`, title: hex, style: {background: hex}});
  sw.value = hex;
  const set = (nx, from) => { hex = nx.toUpperCase(); sw.value = hex; sw.style.background = hex; sw.title = hex; sw.setAttribute('aria-label', `${label}: ${hex}`);
    onInput(hex, from); };
  sw.onclick = () => {
    if ($('.cpick')) { $('.cpick').close?.(); }
    let [hue, sat, val] = rgbHsv(...hexRgb(hex));
    const sq = h('div', {class: 'cpsq', role: 'slider', 'aria-label': 'Saturation and brightness', tabindex: 0}), dot = h('span', {class: 'cpdot'});
    sq.append(dot);
    const bar = h('input', {type: 'range', min: 0, max: 359, value: Math.round(hue), class: 'cphue', 'aria-label': 'Hue'});
    const box = h('input', {class: 'cphex', value: hex, maxlength: 7, 'aria-label': 'Hex colour', spellcheck: false, autocomplete: 'off'});
    const now = h('span', {class: 'cpnow'});
    const show = () => { now.style.background = rgbHex(...hsvRgb(hue, sat, val)); sq.style.background = `linear-gradient(to top,#000,transparent),linear-gradient(to right,#fff,${rgbHex(...hsvRgb(hue, 1, 1))})`;
      dot.style.left = sat * 100 + '%'; dot.style.top = (1 - val) * 100 + '%'; };
    const apply = () => { const nx = rgbHex(...hsvRgb(hue, sat, val)); box.value = nx; show(); set(nx, 'picker'); };
    const at = e => { const r = sq.getBoundingClientRect(); sat = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)); val = 1 - Math.max(0, Math.min(1, (e.clientY - r.top) / r.height)); apply(); };
    sq.addEventListener('pointerdown', e => { e.preventDefault(); sq.setPointerCapture(e.pointerId); at(e); sq.onpointermove = at; });
    sq.addEventListener('pointerup', () => { sq.onpointermove = null; });
    sq.addEventListener('keydown', e => { const k = {ArrowLeft: [-.02, 0], ArrowRight: [.02, 0], ArrowUp: [0, .02], ArrowDown: [0, -.02]}[e.key]; if (!k) return;
      e.preventDefault(); sat = Math.max(0, Math.min(1, sat + k[0])); val = Math.max(0, Math.min(1, val + k[1])); apply(); });
    bar.addEventListener('input', () => { hue = +bar.value; apply(); });
    box.addEventListener('input', () => { const v = box.value.trim().replace(/^([^#])/, '#$1'); if (/^#[0-9a-f]{6}$/i.test(v)) { [hue, sat, val] = rgbHsv(...hexRgb(v)); bar.value = Math.round(hue); show(); set(v, 'hex'); } });
    // dropper: Chrome and Edge have the EyeDropper API (picks from anywhere on screen); Firefox and Safari don't, so there
    // the next tap on the preview picture is read instead (the preview is drawn from a same-origin blob, so its pixels can be read)
    let picking = false, stopPick = null;
    const take = v => { [hue, sat, val] = rgbHsv(...hexRgb(v)); bar.value = Math.round(hue); box.value = v.toUpperCase(); show(); set(v, 'dropper'); };
    const drop = h('button', {type: 'button', class: 'ghost small cpdrop', title: 'Pick a colour from the preview', 'aria-label': 'Dropper: pick a colour from the preview', onclick: async () => {
      if (window.EyeDropper) { picking = true; try { take((await new EyeDropper().open()).sRGBHex); } catch (e) { /* cancelled */ } picking = false; return; }
      const img = $('.stage img:not(.dragsnap)');
      if (!img || !img.naturalWidth) { toast('There is no preview to pick from yet.'); return; }
      picking = true; pop.style.display = 'none'; document.body.classList.add('picking');
      toast('Select the preview to pick a colour. Esc cancels.', 4000);
      const stop = stopPick = () => { stopPick = null; document.removeEventListener('pointerdown', down, true); document.removeEventListener('keydown', key, true); document.body.classList.remove('picking'); pop.style.display = ''; setTimeout(() => { picking = false; }, 0); };
      const key = e => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); stop(); } };
      const down = e => {
        const r = img.getBoundingClientRect(), k = Math.min(r.width / img.naturalWidth, r.height / img.naturalHeight);
        if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) { stop(); return; }  // a tap anywhere else cancels the pick and does its own job
        e.preventDefault(); e.stopPropagation();
        const x = Math.floor((e.clientX - r.left - (r.width - img.naturalWidth * k) / 2) / k), y = Math.floor((e.clientY - r.top - (r.height - img.naturalHeight * k) / 2) / k);
        if (x < 0 || y < 0 || x >= img.naturalWidth || y >= img.naturalHeight) { toast('Select a point on the picture.'); return; }
        try { const c = document.createElement('canvas'); c.width = c.height = 1; const g = c.getContext('2d', {willReadFrequently: true});
          g.drawImage(img, x, y, 1, 1, 0, 0, 1, 1); const [pr, pg, pb] = g.getImageData(0, 0, 1, 1).data; stop(); take(rgbHex(pr, pg, pb)); }
        catch (err) { stop(); toast('Couldn’t read that colour from the preview.'); } };
      document.addEventListener('pointerdown', down, true); document.addEventListener('keydown', key, true);
    }}, icon('dropper'));
    const pop = h('div', {class: 'cpick', role: 'dialog', 'aria-label': label}, sq, h('div', {class: 'row', style: {margin: 0, gap: '8px', alignItems: 'center', flexWrap: 'nowrap'}}, drop, bar),
      h('div', {class: 'row', style: {margin: 0}}, now, box, h('button', {class: 'ghost small', onclick: () => close()}, 'Done')));
    const close = () => { stopPick?.(); pop.remove(); document.removeEventListener('pointerdown', outside, true); document.removeEventListener('keydown', esc, true); sw.focus(); };
    const outside = e => { if (!picking && !pop.contains(e.target) && e.target !== sw) close(); };
    const esc = e => { if (!picking && e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); } };
    pop.close = close;
    document.body.append(pop); show();
    const z = pageZoom(), r = sw.getBoundingClientRect(), pw = pop.offsetWidth, ph = pop.offsetHeight;  // the page may be zoomed on a big screen
    pop.style.left = Math.max(8, Math.min(innerWidth / z - pw - 8, r.left / z)) + 'px';
    pop.style.top = (r.bottom / z + ph + 8 < innerHeight / z ? r.bottom / z + 6 : Math.max(8, r.top / z - ph - 6)) + 'px';
    setTimeout(() => { document.addEventListener('pointerdown', outside, true); document.addEventListener('keydown', esc, true); }, 0);
    sq.focus();
  };
  sw.setValue = v => { hex = (v || hex).toUpperCase(); sw.value = hex; sw.style.background = hex; sw.title = hex; };
  return sw;
}
// ------------------------------------------------------------------ sliders (after DialKit by Josh Puckett)
// Every slider is a DialKit-style bar (MIT, github.com/joshpuckett/dialkit; credited in Settings → Credits): its name
// on the left and its value on the right inside the bar. Drag anywhere (it stretches a little past the ends); a tap
// jumps there (to the nearest tenth when close) on a spring; arrow keys nudge (Shift: 10 steps); tap the value (with
// a mouse: rest on it, then click), or press Enter, to type one. A slider running both ways from 0 fills from the middle.
// The page's own <input type=range> stays underneath as the value (hidden): the bar sets it and fires its input and
// change events, and code that sets range.value moves the bar, so each slider's own handlers work as before.
const _rangeValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
// a spring run frame by frame: from → to, calling each(x) (Motion's stiffness / damping / mass); returns a stop
function springRun(from, to, {k = 300, c = 25, m = 0.8} = {}, each, done) {
  let x = from, v = 0, last = performance.now(), id = 0, live = true;
  const step = now => { if (!live) return;
    let dt = Math.min(0.064, (now - last) / 1000); last = now;
    while (dt > 0) { const h1 = Math.min(dt, 1 / 240); v += ((-k * (x - to) - c * v) / m) * h1; x += v * h1; dt -= h1; }
    if (Math.abs(x - to) < Math.abs(to - from) * 0.002 + 1e-4 && Math.abs(v) < 0.05) { each(to); live = false; done?.(); return; }
    each(x); id = requestAnimationFrame(step); };
  if (reduceMotion()) { each(to); done?.(); return () => {}; }
  id = requestAnimationFrame(step);
  return () => { live = false; cancelAnimationFrame(id); };
}
function dial(range, opt = {}) {
  const label = opt.label ?? range.getAttribute('aria-label') ?? range.title ?? '', unit = opt.unit || '';
  const step0 = range.getAttribute('step');
  const lim = () => ({min: range.min === '' ? 0 : +range.min, max: range.max === '' ? 100 : +range.max, step: +step0 || 1});
  const dec = (() => { const s = String(+step0 || 1); return s.includes('.') ? s.split('.')[1].length : 0; })();
  const show = v => String(+(+v).toFixed(dec)), text = opt.format || (v => show(v) + unit);
  range.classList.add('dk-src'); range.tabIndex = -1;
  const fill = h('div', {class: 'dk-fill'}), handle = h('div', {class: 'dk-handle'}), marks = h('div', {class: 'dk-marks'});
  const name = h('span', {class: 'dk-label'}, label), val = h('span', {class: 'dk-value'});
  const box = h('input', {type: 'text', class: 'dk-input', inputmode: 'decimal', enterkeyhint: 'done', 'aria-label': label + ' (exact)', hidden: true});
  const track = h('div', {class: 'dk-track', role: 'slider', tabindex: 0, 'aria-label': label}, marks, fill, handle, name, val, box);
  const wrap = h('div', {class: 'dk' + (opt.class ? ' ' + opt.class : '')}, track);
  const get = () => +_rangeValue.get.call(range);
  const pct = v => { const {min, max} = lim(); return max > min ? Math.max(0, Math.min(100, (v - min) / (max - min) * 100)) : 0; };
  const zero = () => { const {min, max} = lim(); return min < 0 && max > 0 ? pct(0) : 0; };
  let shown = 0, stopSpring = null, dragging = false, active = false, editing = false, stretch = 0, stopStretch = null;
  const setFill = p => { shown = p; const z = zero();
    fill.style.left = Math.min(z, p) + '%'; fill.style.width = Math.abs(p - z) + '%';
    handle.style.left = p >= z ? `max(5px, calc(${p}% - 9px))` : `min(calc(100% - 8px), calc(${p}% + 6px))`; };
  const render = () => {
    const v = get(), {min, max, step} = lim();
    if (!dragging && !stopSpring) setFill(pct(v));
    val.textContent = text(v);
    track.setAttribute('aria-valuemin', min); track.setAttribute('aria-valuemax', max); track.setAttribute('aria-valuenow', v);
    track.setAttribute('aria-valuetext', show(v) + (unit ? ' ' + unit : ''));
    const on = active || dragging, w = track.offsetWidth;
    const dodge = w > 0 && (shown < (18 + name.offsetWidth) / w * 100 || shown > (w - 20 - val.offsetWidth) / w * 100);
    handle.style.opacity = on ? String(dodge ? 0.1 : dragging ? 0.9 : 0.5) : '0';
    handle.style.transform = `translateY(-50%) scale(${on ? 1 : 0.25}, ${on && dodge ? 0.75 : 1})`;
    track.classList.toggle('on', on);
    const sig = `${min}:${max}:${step}`;
    if (marks.dataset.sig !== sig) { marks.dataset.sig = sig; const n = (max - min) / step;
      marks.replaceChildren(...Array.from({length: Math.max(0, Math.ceil(n <= 10 ? n : 10) - 1)}, (_, i) =>
        h('i', {style: {left: (n <= 10 ? (i + 1) / n * 100 : (i + 1) * 10) + '%'}}))); }
  };
  // code that sets range.value moves the bar
  Object.defineProperty(range, 'value', {configurable: true, get() { return _rangeValue.get.call(this); },
    set(v) { _rangeValue.set.call(this, v); stopSpring?.(); stopSpring = null; render(); }});
  const fire = (v, change, typed = false) => {
    const {min, max} = lim(); v = Math.max(min, Math.min(max, v));
    if (!typed) { if (step0 == null) range.removeAttribute('step'); else range.step = step0; }
    _rangeValue.set.call(range, v); range.typed = typed;
    range.dispatchEvent(new Event('input', {bubbles: true}));
    if (change) range.dispatchEvent(new Event('change', {bubbles: true}));
    range.typed = false; render(); };
  const snap = v => { const {min, max, step} = lim(); const c = Math.max(min, Math.min(max, v));
    if (c === min || c === max) return c; return Math.max(min, Math.min(max, +(min + Math.round((c - min) / step) * step).toPrecision(14))); };
  // typing a value: kept exactly (to the slider's decimals), even between its steps
  const edit = () => { editing = true; box.hidden = false; val.hidden = true; box.value = show(get()); track.tabIndex = -1; box.focus(); box.select(); };
  const endEdit = cancel => { if (!editing) return; editing = false;
    const v = parseFloat(box.value);
    box.hidden = true; val.hidden = false; track.tabIndex = 0; val.classList.remove('edit');
    if (!cancel && Number.isFinite(v)) { const t2 = +v.toFixed(dec), {min, step} = lim();
      if (Math.abs((t2 - min) / step - Math.round((t2 - min) / step)) > 1e-6) range.step = 'any';
      fire(t2, true, true); } };
  box.addEventListener('keydown', e => { e.stopPropagation(); if (e.key === 'Enter' || e.key === 'Escape') { e.preventDefault(); endEdit(e.key === 'Escape'); track.focus({preventScroll: true}); } });
  box.addEventListener('blur', () => endEdit(false));
  box.addEventListener('pointerdown', e => e.stopPropagation());
  // the value: a tap (touch) types; a mouse rests on it for 0.8 s first, as in DialKit, so a click near the end still slides
  let rest = 0;
  val.addEventListener('pointerenter', e => { if (e.pointerType === 'mouse') rest = setTimeout(() => val.classList.add('edit'), 800); });
  val.addEventListener('pointerleave', () => { clearTimeout(rest); val.classList.remove('edit'); });
  val.addEventListener('pointerdown', e => { if (e.pointerType !== 'mouse' || val.classList.contains('edit')) { e.stopPropagation(); e.preventDefault(); edit(); } });
  track.addEventListener('keydown', e => {
    if (e.target !== track || e.altKey || e.metaKey || e.ctrlKey) return;
    const {min, max, step} = lim(), big = e.shiftKey ? 10 : 1, v = get();
    const to = {ArrowRight: v + step * big, ArrowUp: v + step * big, ArrowLeft: v - step * big, ArrowDown: v - step * big,
      PageUp: v + step * 10, PageDown: v - step * 10, Home: min, End: max}[e.key];
    if (e.key === 'Enter') { e.preventDefault(); return edit(); }
    if (to === undefined) return;
    e.preventDefault(); fire(snap(to), true); });
  track.addEventListener('pointerenter', e => { if (e.pointerType === 'mouse') { active = true; render(); } });
  track.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse' && !dragging) { active = false; render(); } });
  const stretchTo = px => { stretch = px; track.style.width = px ? `calc(100% + ${Math.abs(px)}px)` : ''; track.style.transform = px < 0 ? `translateX(${px}px)` : ''; };
  track.addEventListener('pointerdown', e => {
    if (editing || e.button > 0) return;
    const r0 = wrap.getBoundingClientRect(), x0 = e.clientX, y0 = e.clientY, start = get();
    const at = cx => { const {min, max} = lim(); return min + Math.max(0, Math.min(1, (cx - r0.left) / (r0.width || 1))) * (max - min); };
    let click = true, last = e;
    try { track.setPointerCapture(e.pointerId); } catch {}
    if (e.pointerType === 'mouse') { e.preventDefault(); track.focus({preventScroll: true}); }
    active = true; stopStretch?.(); render();
    const move = ev => { last = ev;
      if (click && Math.hypot(ev.clientX - x0, ev.clientY - y0) > 3) {
        if (ev.pointerType !== 'mouse' && Math.abs(ev.clientY - y0) > Math.abs(ev.clientX - x0)) return end(ev, true);  // a phone scrolling the page
        click = false; dragging = true; stopSpring?.(); stopSpring = null; }
      if (click) return;
      const past = ev.clientX < r0.left ? r0.left - ev.clientX : ev.clientX > r0.right ? ev.clientX - r0.right : 0;
      stretchTo((ev.clientX < r0.left ? -1 : 1) * 8 * Math.sqrt(Math.min(Math.max(0, past - 32) / 200, 1)) * (past ? 1 : 0));
      const raw = at(ev.clientX); setFill(pct(raw)); fire(snap(raw), false); };
    const end = (ev, cancelled) => {
      track.removeEventListener('pointermove', move); track.removeEventListener('pointerup', up); track.removeEventListener('pointercancel', cancel);
      if (cancelled) { if (!click) fire(start, true); }
      else if (click) {
        const {min, max, step} = lim(), raw = at(last.clientX), n = (max - min) / step;
        let to = n <= 10 ? raw : (() => { const k = (raw - min) / (max - min), near = Math.round(k * 10) / 10; return Math.abs(k - near) <= 0.03125 ? min + near * (max - min) : raw; })();
        to = snap(to);
        const from = shown; stopSpring?.(); stopSpring = null;
        _rangeValue.set.call(range, to); range.dispatchEvent(new Event('input', {bubbles: true})); range.dispatchEvent(new Event('change', {bubbles: true}));
        // the fill springs to where the value ended up (a slider's own handler may have changed it, e.g. snapping to 0)
        let ended = false; const s = springRun(from, pct(get()), {}, setFill, () => { ended = true; stopSpring = null; });
        if (!ended) stopSpring = s;
        render();
      } else range.dispatchEvent(new Event('change', {bubbles: true}));
      if (stretch) { const f = stretch; stretchTo(0); stopStretch = springRun(f, 0, {k: 322, c: 30.5, m: 1}, stretchTo); }
      dragging = false; active = ev.pointerType === 'mouse' && track.matches(':hover'); render(); };
    const up = ev => end(ev, false), cancel = ev => end(ev, true);
    track.addEventListener('pointermove', move); track.addEventListener('pointerup', up); track.addEventListener('pointercancel', cancel);
  });
  track.addEventListener('focus', () => { active = true; render(); });
  track.addEventListener('blur', () => { active = false; render(); });
  wrap.sync = render; wrap.range = range;
  requestAnimationFrame(render); render();
  return wrap;
}
// the earlier name: a slider with its exact value, now one DialKit bar (the range stays inside, hidden)
// the media server choice (Plex, Jellyfin or Emby, one at a time): radio rows, shared by the setup wizard and Settings → Connections
const MEDIA_KINDS = [{k: 'plex', name: 'Plex', hint: 'Address and token'}, {k: 'jellyfin', name: 'Jellyfin', hint: 'Address and API key'}, {k: 'emby', name: 'Emby', hint: 'Address and API key'}];
const mediaChoice = (kind, onPick) => h('div', {class: 'dlgchoices', role: 'radiogroup', 'aria-label': 'Media server'}, MEDIA_KINDS.map(x => h('label', {class: 'dlgchoice'},
  h('input', {type: 'radio', name: 'mediaserver', value: x.k, checked: x.k === kind, onchange: () => onPick(x.k)}), h('span', {}, x.name, h('small', {class: 'muted'}, x.hint)))));
const numBox = (range, unit = '', label, format) => { const d = dial(range, {unit, label, format}); d.prepend(range); return d; };

// snap to grid, shared by the image editors: Snap, Grid (show the lines) and the grid's size in the picture's pixels
// (S.snap, S.showGrid, S.grid: one setting for all three editors, changed from the Grid options dropdown, gridMenu())
// the grid options dropdown, used by all three image editors (the same S.snap / S.showGrid / S.grid): Snap to Grid and Show Grid
// switch on and off, Grid size asks for the number of pixels
function gridMenu(redraw) {
  return h('button', {class: 'ghost menubtn gridmenu', 'aria-haspopup': 'menu', onclick: e => popMenu(e.currentTarget, '', [
    [`Snap to Grid: ${S.snap ? 'on' : 'off'}`, () => { S.snap = !S.snap; }],
    [`Show Grid: ${S.showGrid ? 'on' : 'off'}`, () => { S.showGrid = !S.showGrid; redraw(); }],
    [`Grid size: every ${S.grid} px…`, async () => { const v = Math.round(+await askText('Grid size in pixels (2 to 400)', String(S.grid)));
      if (v >= 2 && v <= 400) { S.grid = v; redraw(); } }]], 'left')}, 'Grid options', icon('chevron'));
}
// grid lines over a picture of w x h pixels, with the centre line in the accent colour
function drawGridLines(canvas, w, h) {
  canvas.classList.toggle('hidden', !S.showGrid); if (!S.showGrid) return;
  canvas.width = w; canvas.height = h;
  const g = canvas.getContext('2d'); g.strokeStyle = '#fff'; g.globalAlpha = .25;
  for (let x = 0; x <= w; x += S.grid) { g.beginPath(); g.moveTo(x + .5, 0); g.lineTo(x + .5, h); g.stroke(); }
  for (let y = 0; y <= h; y += S.grid) { g.beginPath(); g.moveTo(0, y + .5); g.lineTo(w, y + .5); g.stroke(); }
  g.globalAlpha = 1; g.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim() || '#5b8cff'; g.beginPath(); g.moveTo(w / 2, 0); g.lineTo(w / 2, h); g.stroke();
}

// a picture the server drew (a preview), shown in an <img>; the address of the one it replaces is let go
const showBlob = (img, blob) => { const u = URL.createObjectURL(blob), o = img.src; img.src = u; if (o.startsWith('blob:')) URL.revokeObjectURL(o); stageReady(img.parentElement); };
// an editor's picture box holds its shape (the card's 16:9, or the template's own) with a spinner until the first picture arrives, instead of not being there at all
// The episode thumbnails on the show page load one after another, top first (a picture's address is in data-src; nothing is asked for until its turn),
// so the NAS draws one card at a time in the order they are seen. A picture in view goes before one below it; a failed one doesn't stop the rest.
// How many pixels wide a card thumbnail needs to be on this screen: its box's width × the screen's pixel density × the page zoom, rounded up to one of the
// widths the server draws (640, 960, 1280: showroutes.THUMB_WIDTHS). The size last asked for is kept so the show page's warm-up draws the same one.
function thumbWidth(img) {
  const css = img?.clientWidth || 0, need = css * (devicePixelRatio || 1) * (parseFloat(getComputedStyle(document.documentElement).zoom) || 1);
  const w = !css ? +localStorage.getItem('cf_thumb_w') || 640 : need <= 640 ? 640 : need <= 960 ? 960 : 1280;
  try { if (css) localStorage.setItem('cf_thumb_w', w); } catch {}
  return w;
}
const thumbSrc = i => i.dataset.src.includes('/card.jpg?') && thumbWidth(i) > 640 ? i.dataset.src + '&w=' + thumbWidth(i) : i.dataset.src;  // card pictures ask for the width this screen needs
let THUMB_RUN = 0;
const THUMB_SEEN = new Set();  // addresses already loaded once: the browser has them, so they are shown at once when a list is drawn again
function loadThumbsInOrder(root) {
  const run = ++THUMB_RUN;
  const todo = [...root.querySelectorAll('img[data-src]')].filter(i => THUMB_SEEN.has(i.dataset.src) ? (i.src = thumbSrc(i), false) : true);
  const inView = i => { const r = i.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight + 150; };
  const next = () => {
    if (run !== THUMB_RUN || !root.isConnected) return;
    let k = todo.findIndex(inView);
    if (k < 0) k = 0;
    const i = todo.splice(k, 1)[0];
    if (!i) return;
    let done = false;
    const go = () => { if (done) return; done = true; clearTimeout(t); next(); };
    i.addEventListener('load', () => THUMB_SEEN.add(i.dataset.src), {once: true});
    const t = setTimeout(go, 20000);
    i.addEventListener('load', go, {once: true});
    i.addEventListener('error', go, {once: true});
    i.src = thumbSrc(i);
  };
  next();
}

const stageWait = (stage, ratio = '16 / 9') => { stage.classList.add('waiting'); stage.style.aspectRatio = ratio; stage.append(h('span', {class: 'spin big stagespin', role: 'status', 'aria-label': 'Loading'}));
  setTimeout(() => stageReady(stage), 20000); };  // never left spinning if the picture never comes
const stageReady = stage => { if (!stage?.classList?.contains('waiting')) return; stage.classList.remove('waiting'); stage.style.aspectRatio = ''; stage.querySelector(':scope>.stagespin')?.remove(); };

// the element lifted off a card or poster while it's dragged: the server's see-through picture of just that element (its
// X-Box header says where it sits), as an <img> sized in % of the picture (W x H). Not on the page yet; the caller sets
// its transform and appends it
async function dragSnapshot(res, W, H) {
  const box = res.headers.get('X-Box'), [x0, y0, x1] = JSON.parse(box), c = h('img', {class: 'dragsnap', src: URL.createObjectURL(await res.blob()), alt: ''});
  c.dataset.box = box;  // where it sits (card pixels), for scaling it about a point while it is resized
  Object.assign(c.style, {left: x0 / W * 100 + '%', top: y0 / H * 100 + '%', width: (x1 - x0) / W * 100 + '%'});
  return c;
}

// pressing on a card or poster (the template editors): with a mouse or pen, a drag starts at once; with a finger, a swipe
// scrolls the page, so a drag starts only after a short hold (HOLD_MS) without moving, and a quick tap just selects.
// o.mouse(hd, e): a mouse press (hd: the .handle under it, if any); o.begin(hd, e): start a drag (true: it started);
// o.busy(): a drag is under way; optional: o.ignore(e) (not mine), o.canHold(hd), o.held(hold) / o.released(hold) (the
// hold took / ended: styling), o.tap(hd) (a tap with a finger), o.sel (what counts as a handle, default '.handle'),
// o.instant(e) (a finger on this starts a drag at once, with no hold: a resize grip)
const HOLD_MS = 350, SLOP = 10;  // the hold, and how far a finger may wander during it (CSS pixels)
function holdDrag(stage, o) {
  let hold = null;
  stage.addEventListener('pointerdown', e => { if (o.ignore?.(e)) return;
    const hd = e.target.closest(o.sel || '.handle');
    if (e.pointerType !== 'touch' || o.instant?.(e)) return o.mouse(hd, e);
    clearTimeout(hold?.t);
    hold = {id: e.pointerId, x: e.clientX, y: e.clientY, hd, t: setTimeout(() => {
      const h0 = hold; if (!h0 || h0.moved) return;
      if (o.canHold && !o.canHold(h0.hd)) return;
      if (!o.begin(h0.hd, {clientX: h0.x, clientY: h0.y, pointerId: h0.id})) return;
      h0.fired = true; navigator.vibrate?.(10); stage.classList.add('held'); o.held?.(h0);
    }, HOLD_MS)}; });
  // the finger moved before the hold was up: it's a swipe (the page scrolls), not a drag
  stage.addEventListener('pointermove', e => { if (hold && !hold.fired && e.pointerId === hold.id && Math.hypot(e.clientX - hold.x, e.clientY - hold.y) > SLOP) { hold.moved = true; clearTimeout(hold.t); } });
  // once a drag has started, the page stays still under the finger (needs a listener that isn't passive)
  stage.addEventListener('touchmove', e => { if (o.busy()) e.preventDefault(); }, {passive: false});
  const end = e => { const h0 = hold; if (!h0 || e.pointerId !== h0.id) return; clearTimeout(h0.t); hold = null; stage.classList.remove('held'); o.released?.(h0);
    if (e.type === 'pointerup' && !h0.fired && !h0.moved) o.tap?.(h0.hd); };
  stage.addEventListener('pointerup', end); stage.addEventListener('pointercancel', end);
}

// run fn on the next frame; calls before then are folded into the last one, so a fast pointer never queues up repaints
const nextFrame = (() => { let f = null, pending = false; return fn => { f = fn; if (pending) return; pending = true; requestAnimationFrame(() => { pending = false; const g = f; f = null; g?.(); }); }; })();

// ---- pictures in the template editors: corner grips, resizing that keeps the picture's shape, and snap guides
// The eight grips of a selected picture: four corners and four edges (each has a 44 px touch area, see .grip in style.css)
const gripList = names => names.map(c => h('i', {class: 'grip ' + c, 'data-g': c, title: c === 'rot' ? 'Drag to turn (Shift: 15° steps). Double-click to straighten.' : null}));
const gripEls = (rot = false) => gripList([...(rot ? ['rot'] : []), 'nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']);
// Dragging grip g (a corner: 'nw' 'ne' 'sw' 'se', or an edge: 'n' 's' 'e' 'w') of box b = [x, y, w, h] by (dx, dy): the shape never
// changes. A corner keeps the opposite corner put; an edge keeps the opposite edge put (and the middle of its own sides).
// gd (from guideSet) lets the moving corner or edge snap to a guide. Answers {f: size factor, ax, ay: the point that stays
// put, box, gx, gy: the guides hit}
function resizeBox(b, g, dx, dy, gd) {
  const [x, y, w, hh] = b, E = g.includes('e'), Wd = g.includes('w'), S = g.includes('s'), N = g.includes('n'), horiz = E || Wd, vert = S || N;
  const ax = E ? x : Wd ? x + w : x + w / 2, ay = S ? y : N ? y + hh : y + hh / 2;
  let f = Math.max(horiz ? (w + (E ? dx : -dx)) / w : 0, vert ? (hh + (S ? dy : -dy)) / hh : 0, 10 / w, 10 / hh), gx = null, gy = null;
  if (gd) { let best = gd.thr;  // a line only counts on the side the grip is moving towards
    if (horiz) for (const t of gd.xs) { const f2 = (E ? t - ax : ax - t) / w, d = Math.abs(f2 - f) * w; if (f2 * w >= 10 && d < best) { best = d; f = f2; gx = t; gy = null; } }
    if (vert) for (const t of gd.ys) { const f2 = (S ? t - ay : ay - t) / hh, d = Math.abs(f2 - f) * hh; if (f2 * hh >= 10 && d < best) { best = d; f = f2; gy = t; gx = null; } } }
  const nw = w * f, nh = hh * f;
  return {f, ax, ay, box: [E ? ax : Wd ? ax - nw : ax - nw / 2, S ? ay : N ? ay - nh : ay - nh / 2, nw, nh], gx, gy};
}
// Where a moved box (its left, middle and right; top, middle and bottom) clicks to: the lines in gd.xs / gd.ys, when one is
// within gd.thr. Answers the box moved onto them and the lines hit
function snapMove(b, gd) {
  if (!gd) return {box: [...b], gx: null, gy: null, hitX: false, hitY: false};  // Snap is off: no guides
  const pick = (lo, size, ts) => { let best = null;
    for (const off of [0, size / 2, size]) for (const t of ts) { const d = t - (lo + off); if (Math.abs(d) <= gd.thr && (!best || Math.abs(d) < Math.abs(best.d))) best = {d, t}; }
    return best; };
  const px = pick(b[0], b[2], gd.xs), py = pick(b[1], b[3], gd.ys);
  return {box: [b[0] + (px?.d || 0), b[1] + (py?.d || 0), b[2], b[3]], gx: px?.t ?? null, gy: py?.t ?? null, hitX: !!px, hitY: !!py};
}
// The lines a picture snaps to: the picture's edges and middle, and those of the other pictures (boxes: [[x, y, w, h]]).
// thr: how close counts, in picture pixels (6 screen pixels)
const guideSet = (W, H, others, thr) => ({thr, xs: [0, W / 2, W, ...others.flatMap(o => [o[0], o[0] + o[2] / 2, o[0] + o[2]])],
  ys: [0, H / 2, H, ...others.flatMap(o => [o[1], o[1] + o[3] / 2, o[1] + o[3]])]});
// A picture turned clockwise by angle (degrees) about the middle of its box [x, y, w, h]: the box that just holds it
const turnedBox = (b, angle) => { if (!angle) return b; const r = angle * Math.PI / 180, c = Math.abs(Math.cos(r)), s = Math.abs(Math.sin(r)),
  w = b[2] * c + b[3] * s, hh = b[2] * s + b[3] * c; return [b[0] + b[2] / 2 - w / 2, b[1] + b[3] / 2 - hh / 2, w, hh]; };
// the turn as a CSS transform ('' for none)
const turnCss = o => o.angle ? `rotate(${o.angle}deg)` : '';
// the guide lines on the stage: gx / gy in picture pixels (null: none); no arguments clears them
function showGuides(stage, W, H, gx = null, gy = null) {
  for (const [k, v] of [['v', gx], ['h', gy]]) { let el = stage.querySelector('.guide.' + k);
    if (v == null) { el?.remove(); continue; }
    if (!el) stage.append(el = h('div', {class: 'guide ' + k}));
    el.style[k === 'v' ? 'left' : 'top'] = v / (k === 'v' ? W : H) * 100 + '%'; }
}

// the gaps from a box being moved to what lies next to it (the readout under a drag): the nearest other box in each direction that
// shares some of its height or width, else the edge of the card or poster. b: [x, y, w, h] and others: [[x, y, w, h]] in picture
// pixels, answered as a line and a number of pixels each. No b clears them. (Shown with the guide lines, so Snap off hides both.)
function showGaps(stage, W, H, b = null, others = []) {
  stage.querySelector('.gaps')?.remove(); if (!b || !S.snap) return;
  const [x, y, w, hh] = b, box = h('div', {class: 'gaps'}), pct = (v, T) => v / T * 100 + '%';
  const near = (dir) => { const horiz = dir === 'l' || dir === 'r', lo = horiz ? y : x, hi = lo + (horiz ? hh : w); let best = null;
    for (const o of others) { const [ox, oy, ow, oh] = o, a0 = horiz ? oy : ox, a1 = a0 + (horiz ? oh : ow);
      const sh0 = Math.max(lo, a0), sh1 = Math.min(hi, a1); if (sh1 <= sh0) continue;  // no height (or width) in common
      const gap = dir === 'l' ? x - (ox + ow) : dir === 'r' ? ox - (x + w) : dir === 't' ? y - (oy + oh) : oy - (y + hh);
      if (gap >= 1 && (!best || gap < best.gap)) best = {gap, at: (sh0 + sh1) / 2}; }
    if (!best) { const edge = dir === 'l' ? x : dir === 'r' ? W - (x + w) : dir === 't' ? y : H - (y + hh); if (edge >= 1) best = {gap: edge, at: (lo + hi) / 2}; }
    return best; };
  for (const dir of ['l', 'r', 't', 'b']) { const n = near(dir); if (!n) continue;
    const horiz = dir === 'l' || dir === 'r', from = dir === 'l' ? x - n.gap : dir === 'r' ? x + w : dir === 't' ? y - n.gap : y + hh, len = n.gap;
    const line = h('div', {class: 'gline ' + (horiz ? 'hz' : 'vt')}), num = h('div', {class: 'gnum'}, String(Math.round(len)));
    if (horiz) Object.assign(line.style, {left: pct(from, W), top: pct(n.at, H), width: pct(len, W)}); else Object.assign(line.style, {left: pct(n.at, W), top: pct(from, H), height: pct(len, H)});
    Object.assign(num.style, horiz ? {left: pct(from + len / 2, W), top: pct(n.at, H)} : {left: pct(n.at, W), top: pct(from + len / 2, H)});
    box.append(line, num); }
  stage.append(box);
}

// the setup code typed on the setup page, kept for this browser tab only
const setupCode = () => { try { return sessionStorage.getItem('cf.setupCode') || ''; } catch { return ''; } };
async function api(path, opts = {}) {
  const o = {...opts};
  if (o.json !== undefined) { o.body = JSON.stringify(o.json); o.headers = {'Content-Type': 'application/json'}; delete o.json; }
  const code = setupCode(); if (code) o.headers = {...(o.headers || {}), 'X-Setup-Code': code};
  // a custom header that another site's page cannot send without the browser asking first: the server refuses every change without it
  if ((o.method || 'GET').toUpperCase() !== 'GET') o.headers = {...(o.headers || {}), 'X-CardForge': '1'};  // first-run setup: see setupPage()
  const r = await fetch(path, o);
  // an error: CardForge's own message, else whatever answered (e.g. the NAS's proxy: the title of its page), else the
  // status. Safari over HTTP/2 has no status text, so without this the message could be blank
  if (!r.ok) { const t = await r.text().catch(() => ''); let own = '', other = '', data = null;
    try { const j = JSON.parse(t); data = j; own = j.error || ''; other = typeof j.detail === 'string' ? j.detail : '';
      if (j.setup_code_required && !location.hash.startsWith('#/setup')) { S.setup = {complete: false}; location.hash = '#/setup'; }
      if (j.login_required && location.hash !== '#/login') { S.auth = {enabled: true, logged_in: false}; S.returnTo = location.hash; location.hash = '#/login'; } }
    catch { other = (t.match(/<title>([^<]*)<\/title>/i)?.[1] || t.replace(/<[^>]+>/g, ' ')).replace(/\s+/g, ' ').trim().slice(0, 160); }
    throw Object.assign(new Error(own || (other ? (other.includes(String(r.status)) ? other : `${other} (${r.status})`)
      : `The server answered ${r.status}${r.statusText ? ' ' + r.statusText : ''}.`)), {data, status: r.status}); }  // data: the answer's JSON, when it was one (an import says which name is taken)
  return (r.headers.get('content-type') || '').includes('json') ? r.json() : r;
}
// Import (a PSD, or the zip that Download template made): sends the file to `url`. `name` goes with a PSD ('' for a zip: the server uses the
// template's own name). A zip whose name is taken answers 409 with `exists`: ask for another name and send it again; null = he gave up.
// `kind` is 'template' or 'poster template' (for the question). Everything else, including other errors, is thrown for the caller.
const isZipFile = f => /\.zip$/i.test(f.name);
async function postTemplateImport(url, f, name, kind = 'template', on = []) {
  for (;;) {
    const fd = new FormData(); fd.append('file', f); if (name) fd.append('name', name); if (on.length) fd.append('on', JSON.stringify(on));
    try { return await api(url, {method: 'POST', body: fd}); }
    catch (e) {
      if (!e.data?.exists) throw e;
      name = await askText(`A ${kind} called “${e.data.exists}” already exists. Name for the imported one:`, e.data.exists + ' copy', {ok: 'Import'});
      if (!name?.trim()) return null;
    }
  }
}
// One editor preview picture's requests (the card editor's, the poster editor's, ...). Only the newest is wanted: asking again
// cancels the one on its way (the browser stops waiting) and tells the server, which has a counter per stream, not to draw
// an older one that it hasn't started on. Streams don't affect each other (give each picture, and each editor, its own name).
// ask(path, json) answers {headers, blob()} of the newest, or null when a newer ask (or cancel) has replaced this one: show nothing.
// While a finger or mouse is down (dragging a slider or the picture), small() says a smaller preview will do (about half the width,
// never under 320 px, never stretched: the editor asks the server for that width); 250 ms after the last change, or when the pointer
// is let go, onSettle() runs once and the next preview is full size, so the last picture to arrive is always the full one.
const POINTER = {down: false, settlers: new Set()};
addEventListener('pointerdown', () => { POINTER.down = true; }, true);
for (const t of ['pointerup', 'pointercancel']) addEventListener(t, () => { POINTER.down = false; [...POINTER.settlers].forEach(f => f()); }, true);
addEventListener('change', e => { if (e.target?.type === 'range') [...POINTER.settlers].forEach(f => f()); }, true);
addEventListener('blur', () => { POINTER.down = false; });
const smallerWidth = full => Math.min(full, Math.max(320, Math.round(full / 2)));
// when a preview is asked for while something is being changed: waits for the editor's pause (d ms), but never longer than `max` ms from the first change, so
// a drag keeps showing the picture as it goes instead of only once it stops; and while a drag is on and a picture is still being drawn it waits for that one
// rather than cancelling it (a slow server would otherwise never finish one). Call it like setTimeout(fn, d); .clear() cancels the waiting one.
function previewTimer(ps, max = 150) {
  let t = 0, first = 0;
  const run = fn => { t = 0; first = 0; if (POINTER.down && ps.flying()) { t = setTimeout(() => run(fn), 50); return; } fn(); };
  const set = (fn, d) => { clearTimeout(t); const now = Date.now(); first = first || now; t = setTimeout(() => run(fn), d === 0 ? 0 : Math.max(0, Math.min(d, first + max - now))); };
  set.clear = () => { clearTimeout(t); t = 0; first = 0; };
  return set;
}
function previewStream(name, onSettle, stage) {  // stage: the picture's element, which says aria-busy while a preview takes over 150 ms
  const id = name + '-' + Math.random().toString(36).slice(2, 8);
  let gen = 0, ctl = null, smallShown = false, full = false, settling = false, idleT = 0, busyT = 0;
  const busy = on => { clearTimeout(busyT); if (!stage) return; if (on) busyT = setTimeout(() => stage.setAttribute('aria-busy', 'true'), 150); else stage.removeAttribute('aria-busy'); };
  const settle = () => { clearTimeout(idleT); POINTER.settlers.delete(settle); if (!smallShown) return;
    if (stage && !stage.isConnected) { smallShown = false; return; }  // the editor has been closed: nothing to ask for
    smallShown = false; full = true; settling = true; try { onSettle?.(); } finally { settling = false; } };
  return {
    input() { if (settling) return; full = false; clearTimeout(idleT); if (POINTER.down) idleT = setTimeout(settle, 250); },  // a change was made (call it from the editor's refresh)
    small() { if (!POINTER.down || full) return false; smallShown = true; POINTER.settlers.add(settle); return true; },  // true: ask for the smaller picture
    async ask(path, json) {
      ctl?.abort();
      const c = ctl = new AbortController(), my = ++gen;
      busy(true);
      try {
        const r = await api(path, {method: 'POST', json: {...json, stream: id, gen: my}, signal: c.signal});
        if (r.status === 204) return null;  // the server dropped it: a newer one was asked for
        const bl = await r.blob();
        return my === gen ? {headers: r.headers, blob: async () => bl} : null;
      } catch (e) { if (c.signal.aborted || my !== gen) return null; throw e; }
      finally { if (ctl === c) ctl = null; if (my === gen) busy(false); }  // the newest one has landed or failed (an older one's end changes nothing)
    },
    flying() { return !!ctl; },  // a preview is being drawn right now
    cancel() { ctl?.abort(); ctl = null; busy(false); smallShown = false; clearTimeout(idleT); POINTER.settlers.delete(settle); }  // nothing is wanted any more (a drag has lifted the element off the picture)
  };
}
// a short message: every one clears after 5 seconds, whatever its length; a tap on it, or its ✕, closes it early. ms 0 is
// only for a running job's progress message: it stays up until replaced or closed.
// A success (toastOk) is green with a tick. An error (toastError, or kind 'error') is red with a warning sign.
function toast(msg, ms = 4000, kind = '') {
  const t = $('#toast'), hide = () => { clearTimeout(t._h); t.classList.add('hidden'); };
  const bad = kind === 'error', good = kind === 'ok';
  delete t.dataset.job;
  t.classList.toggle('error', bad); t.classList.toggle('success', good); t.setAttribute('role', bad ? 'alert' : 'status'); t.setAttribute('aria-live', bad ? 'assertive' : 'polite');
  t.replaceChildren(bad ? icon('alert') : good ? icon('check') : null, h('span', {class: 'toast-msg'}, msg), h('button', {class: 'ghost closebtn toast-x', 'aria-label': 'Dismiss', onclick: e => { e.stopPropagation(); hide(); }}, icon('x')));
  t.onclick = hide;
  t.classList.remove('hidden'); clearTimeout(t._h); if (ms) t._h = setTimeout(hide, 5000);
}
const toastError = msg => toast(msg, 5000, 'error');
const toastOk = (msg, ms = 4000) => toast(msg, ms, 'ok');
function modal(...c) { $('#modalBody').replaceChildren(...c); $('#modal').classList.remove('hidden', 'adjusting'); }
// CardForge's own confirm() and prompt(): the browser's boxes can't be styled and show the page's address. Both answer
// a Promise: ask → true / false; askText → the text typed, or null if cancelled. Esc or a tap outside cancels; Enter
// confirms. `danger` makes the button red and puts focus on Cancel, so a stray Enter doesn't delete anything.
function dialog({message, ok = 'OK', cancel = 'Cancel', danger = false, text = null, fields = null, choices = null, choice = null, switches = null, hint = '', alt = null, none = false}) {
  // alt: a label for a middle button; pressing it answers 'alt' (OK still answers true, Cancel false). Enter never presses it unless it has focus.
  // fields: [{label, value}] several labelled text boxes; answers their texts in order, or null if cancelled
  // switches: [{key, label, hint, on, off}] one on/off switch each (`hint`: a line under the label; `off`: why it can't be used, so it shows disabled and off); `message` may then be a
  // function of the keys switched on, and OK stays disabled, with `hint` shown, while none is. Answers the keys that are on, or null.
  const msgOf = typeof message === 'function' ? message : () => message;
  return new Promise(resolve => {
    const back = document.activeElement;
    const field = text === null ? null : h('input', {class: 'dlgfield', value: text, autocapitalize: 'off', spellcheck: 'false', 'aria-label': msgOf(switches?.filter(x => x.on && !x.off).map(x => x.key) || []).split('\n')[0]});
    const multi = fields ? fields.map(f => ({...f, input: h('input', {class: 'dlgfield', value: f.value, autocapitalize: 'off', spellcheck: 'false', 'aria-label': f.label})})) : null;
    const multiEls = multi ? multi.map(f => h('label', {class: 'dlglabel'}, h('span', {class: 'muted small'}, f.label), f.input)) : [];
    const done = v => { window.removeEventListener('keydown', key, true); layer.remove(); back?.focus?.({preventScroll: true}); resolve(v); };
    let sel = choice ?? choices?.[0]?.value;  // `none: true` (with switches): OK stays enabled with every switch off  // choices: [{value, label, hint}] shown as a list to pick one from
    const list = choices ? h('div', {class: 'dlgchoices', role: 'radiogroup', 'aria-label': message.split('\n')[0]}, choices.map(c => h('label', {class: 'dlgchoice'},
      h('input', {type: 'radio', name: 'dlgchoice', value: c.value, checked: c.value === sel, onchange: () => { sel = c.value; }}),
      h('span', {}, c.label, c.hint ? h('small', {class: 'muted'}, c.hint) : null)))) : null;
    const sw = switches?.map(x => ({...x, box: h('input', {type: 'checkbox', role: 'switch', checked: !!x.on && !x.off, disabled: !!x.off, 'aria-label': x.label, onchange: () => sync()})}));
    const swKeys = () => sw.filter(x => x.box.checked).map(x => x.key);
    const swList = sw ? h('div', {class: 'swlist dlgsw'}, sw.map(x => h('label', {class: 'swrow' + (x.off ? ' off' : '')},
      h('span', {class: 'ticktext'}, x.label, x.hint ? h('small', {class: 'muted'}, x.hint) : null, x.off ? h('small', {class: 'muted'}, x.off) : null), x.box))) : null;
    const msgEl = h('p', {class: 'dlgmsg'}, msgOf(sw ? swKeys() : []));
    const hintEl = sw ? h('p', {class: 'dlghint muted small hidden'}, hint) : null;
    function sync() { const k = swKeys(); msgEl.textContent = msgOf(k); okBtn.disabled = !none && !k.length; hintEl.classList.toggle('hidden', none || !!k.length); }
    const no = () => done(field || multi || list || sw ? null : false), yes = () => done(multi ? multi.map(f => f.input.value) : field ? field.value : list ? sel : sw ? swKeys() : true);
    const cancelBtn = h('button', {class: 'dlgcancel', onclick: no}, cancel);
    const okBtn = h('button', {class: 'primary' + (danger ? ' danger' : ''), onclick: yes}, ok);
    const altBtn = alt ? h('button', {class: 'dlgalt', onclick: () => done('alt')}, alt) : null;
    const layer = h('div', {class: 'dialog', role: 'dialog', 'aria-modal': 'true', 'aria-label': msgOf(sw ? swKeys() : []).split('\n')[0], onclick: e => { if (e.target === layer) no(); }},
      h('div', {class: 'dlgbox'}, h('div', {class: 'dlgbody'}, msgEl, field, ...multiEls, list, swList, hintEl), h('div', {class: 'dlgbtns' + (alt ? ' dlgbtns3' : '')}, cancelBtn, altBtn, okBtn)));
    if (sw) sync();
    function key(e) {  // captured first, so Esc here doesn't also close the pop-up behind
      if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); no(); }
      else if (e.key === 'Enter' && e.target !== cancelBtn && e.target !== altBtn && !okBtn.disabled) { e.preventDefault(); e.stopImmediatePropagation(); yes(); }
      else if (e.key === 'Tab') { const f = [field, ...(multi || []).map(x => x.input), list?.querySelector('input:checked'), ...(sw || []).filter(x => !x.off).map(x => x.box), cancelBtn, altBtn, okBtn].filter(Boolean), i = f.indexOf(document.activeElement);  // keep Tab inside
        e.preventDefault(); f[(i + (e.shiftKey ? f.length - 1 : 1)) % f.length].focus(); } }
    window.addEventListener('keydown', key, true);
    document.body.append(layer);
    (field || multi?.[0].input || list?.querySelector('input:checked') || (danger ? cancelBtn : okBtn)).focus();
    (field || multi?.[0].input)?.select();
  });
}
const ask = (message, o = {}) => dialog({message, ...o});
const askText = (message, text = '', o = {}) => dialog({message, text, ...o});
const askChoice = (message, choices, o = {}) => dialog({message, choices, ...o});  // the chosen value, or null if cancelled
// a brief highlight on a button, so a quick tap is seen (iPhone shows :active only for an instant)
function flash(btn) { btn.classList.add('pressed'); clearTimeout(btn._fl); btn._fl = setTimeout(() => btn.classList.remove('pressed'), 220); }
// iPhone Safari only shows :active (pressed) styles once the page listens for touches
document.addEventListener('touchstart', () => {}, {passive: true});
// a file from the server saved by the browser (the server names it)
function downloadFile(url) { const a = h('a', {href: url, download: ''}); document.body.append(a); a.click(); a.remove(); }
function closeModal() { $('#modal').classList.add('hidden'); $('#modal').classList.remove('editing', 'adjusting'); S.confirmClose = null;
  if (S.onClose) { const f = S.onClose; S.onClose = null; f(); } }
// a tap outside the sheet or Esc may be an accident: S.confirmClose (set by the card editor) can ask first
const closeIfOk = async () => { if (!S.confirmClose || await S.confirmClose()) closeModal(); };
$('#modal .x').onclick = closeIfOk;
$('#modal').onclick = e => { if (e.target.id === 'modal') closeIfOk(); };
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#modal').classList.contains('hidden')) { e.preventDefault(); closeIfOk(); } });
const thumb = (p, w = 480, v = '') => '/api/thumb?w=' + w + '&path=' + encodeURIComponent(p) + (v ? '&v=' + v : '');
const gripBtn = name => h('button', {class: 'laygrip', title: 'Drag to change the order', 'aria-label': `Drag to reorder ${name}`, tabindex: '-1', onclick: e => e.stopPropagation()}, icon('grip'));
// drag a row by its grip up or down a list; the row stays where it is and follows the pointer, and a line shows where it will land
// (moving it in the page would drop the pointer). onDrop(rows, list) gets the rows in their new order (unchanged on a cancelled drag).
// canStart (optional) is asked when a grip is pressed: false = nothing happens.
const sortable = (list, onDrop, canStart) => { list.addEventListener('pointerdown', e => { const grip = e.target.closest('.laygrip'); if (!grip || (canStart && !canStart())) return;
    const row = grip.parentElement, y0 = e.clientY, home = row.getBoundingClientRect(), others = [...list.children].filter(r => r !== row), mids = others.map(r => { const b = r.getBoundingClientRect(); return b.top + b.height / 2; });
    let to = others.findIndex((_, i) => mids[i] > home.top + home.height / 2); if (to < 0) to = others.length;
    e.preventDefault(); grip.setPointerCapture(e.pointerId); row.classList.add('dragging'); list.classList.add('sorting');
    const mark = () => others.forEach((r, i) => { r.classList.toggle('dropbefore', i === to && to < others.length); r.classList.toggle('dropafter', i === others.length - 1 && to === others.length); });
    mark();
    const move = ev => { const dy = ev.clientY - y0; row.style.transform = `translateY(${dy}px)`; const c = home.top + home.height / 2 + dy;
      to = mids.filter(m => m < c).length; mark(); };
    const end = ev => { grip.removeEventListener('pointermove', move); grip.removeEventListener('pointerup', end); grip.removeEventListener('pointercancel', end);
      row.style.transform = ''; row.classList.remove('dragging'); list.classList.remove('sorting'); others.forEach(r => r.classList.remove('dropbefore', 'dropafter'));
      onDrop(ev.type === 'pointercancel' ? [...list.children] : [...others.slice(0, to), row, ...others.slice(to)], list); };
    grip.addEventListener('pointermove', move); grip.addEventListener('pointerup', end); grip.addEventListener('pointercancel', end); });
  return list; };
const rimg = u => u ? '/api/img?u=' + encodeURIComponent(u) : '';
const fileUrl = p => '/api/file?path=' + encodeURIComponent(p);
const spinner = t => h('div', {class: 'muted'}, h('span', {class: 'spin'}), ' ', t || 'Loading…');
// a whole page loading: a big spinner in the middle of the page, nothing else on screen
const pageSpinner = () => h('div', {class: 'pageload', role: 'status', 'aria-label': 'Loading'}, h('span', {class: 'spin big'}));
const pct = (a, b) => b ? Math.round(a / b * 100) : 0;
const busy = (btn, text) => { btn.disabled = true; btn._old = [...btn.childNodes]; btn.replaceChildren(h('span', {class: 'spin'}), ' ' + text); return () => { btn.disabled = false; btn.replaceChildren(...btn._old); }; };
// a file chooser: the input is put on the page (hidden) while it's open, and listened to with addEventListener, as
// iPhone Safari may never report the chosen file from one that isn't on the page; removed once a file is chosen
const pickFile = (accept, multiple = false) => new Promise(res => {
  $('#filepick')?.remove();
  const i = h('input', {type: 'file', accept, multiple, id: 'filepick', 'aria-hidden': 'true', tabindex: '-1',
    style: {position: 'fixed', left: '-9999px', top: '0', width: '1px', height: '1px', opacity: '0'}});
  i.addEventListener('change', () => { const files = [...i.files]; i.remove(); res(files); }, {once: true});
  document.body.append(i); i.click(); });

// A Photoshop file or a template zip (the Import buttons). iPhone and iPad Safari don't know what ".psd" is, so a picker told "accept .psd,.zip"
// offers only the zips; there the picker is left open to every file and the name is checked here (the server checks it again).
const IOS_PICKER = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
// Import of a PSD (card templates): layers the PSD has switched off are not imported, so ask which to switch on. Answers the layer numbers to
// switch on ([] when there is nothing to choose), or null when cancelled. A zip, and a PSD with nothing a person can switch on, ask nothing.
async function askPsdLayers(f) {
  if (isZipFile(f)) return [];
  let off = [];
  try { const fd = new FormData(); fd.append('file', f); off = (await api('/api/recipes/psd-layers', {method: 'POST', body: fd})).off || []; } catch { return []; }  // Import itself reports a bad file
  if (!off.some(x => !x.off)) return [];
  const on = await dialog({message: 'Some layers are switched off in this PSD\nSwitched-off layers are not imported: their pictures, text and effects will not be in the template. Switch on the ones you want.',
    ok: 'Import', none: true, switches: off.map((x, i) => ({key: i, label: x.label, hint: x.hint, off: x.off, on: false}))});
  return on === null ? null : on.flatMap(i => off[i].ids);
}
async function pickPsdOrZip() {
  const [f] = await pickFile(IOS_PICKER ? '' : '.psd,.zip'); if (!f) return null;
  if (!/\.(psd|zip)$/i.test(f.name)) { toastError('Choose a Photoshop file (.psd) or a template zip.'); return null; }
  return f;
}

// The show page's season list on a wide desktop screen (min-width 1280px): it scrolls on its own, opens with the open season in
// view, fades where there is more above or below, and a small blue "↓ N more" pill sits at its bottom edge (or the window's, when
// the list runs below the fold). The page itself is never scrolled. Below 1280px none of this shows (the CSS doesn't draw it).
function seasonScroller(panel) {
  S.pageOff?.(); S.pageOff = null;
  if (!panel) return;
  const wide = matchMedia('(min-width:1280px)');
  const pill = h('div', {class: 'seasonmore', 'aria-hidden': 'true'});
  document.body.append(pill);
  const place = () => {
    if (!wide.matches || !panel.isConnected || !panel.getClientRects().length) { pill.classList.remove('on'); panel.classList.remove('more-above', 'more-below'); return; }
    const r = panel.getBoundingClientRect(), row = (panel.querySelector('.seasons button')?.offsetHeight || 60) + 8;
    const lastBtn = [...panel.querySelectorAll('.seasons button')].pop();  // what is hidden: from the window's (or the list's) bottom edge down to the last season
    const below = lastBtn ? Math.max(0, lastBtn.getBoundingClientRect().bottom - (Math.min(r.bottom, innerHeight) - 14)) : 0;
    panel.classList.toggle('more-above', panel.scrollTop > 4);
    panel.classList.toggle('more-below', panel.scrollTop + panel.clientHeight < panel.scrollHeight - 4);
    pill.textContent = `↓ ${Math.max(1, Math.round(below / row))} more`;
    pill.style.left = (r.left + r.width / 2) + 'px';
    pill.style.top = (Math.min(r.bottom, innerHeight) - 14) + 'px';
    pill.classList.toggle('on', below > 4);
  };
  const ro = window.ResizeObserver ? new ResizeObserver(place) : null;
  ro?.observe(panel);
  panel.addEventListener('scroll', place, {passive: true});
  addEventListener('scroll', place, {passive: true}); addEventListener('resize', place); wide.addEventListener('change', place);
  S.pageOff = () => { ro?.disconnect(); removeEventListener('scroll', place); removeEventListener('resize', place); wide.removeEventListener('change', place); pill.remove(); };
  if (wide.matches) {  // the list's own scroll (not the page's): the open season in the middle of what's shown
    const on = panel.querySelector('.seasons button.on');
    if (on) panel.scrollTop = on.getBoundingClientRect().top - panel.getBoundingClientRect().top + panel.scrollTop - (panel.clientHeight - on.offsetHeight) / 2;
  }
  place();
}

const S = {show: null, season: null, eps: [], filter: 'all', q: '', snap: true, grid: 10};
