// CardForge tooltips: replaces the browser's slow, plain `title` pop-ups with one styled tip that shows sooner.
// Nothing else needs editing: any element with a title="" attribute (also ones added or changed later) is picked up
// the first time the mouse or the keyboard reaches it. The title is moved to data-tip so the browser's own tip stays
// away; an element with no text of its own (an icon button) gets it as aria-label so its name is kept.
// Mouse only: a tap or touch never shows a tip (so nothing sticks on an iPhone or iPad). Keyboard focus shows one too.
// The tip ignores the pointer (pointer-events:none), so it can't get in the way of a drag.
(() => {
  const DELAY = 200;      // ms the mouse rests on something before its tip shows
  const WARM = 500;       // ms after a tip closes during which the next one shows at once (moving along a row of buttons)
  const GAP = 8, EDGE = 8;
  let tip, cur = null, timer = 0, lastHide = 0, keyboard = false, px = 0, py = 0, focusAt = 0;

  const text = el => el.getAttribute('data-tip') || '';
  // move title -> data-tip for el (and keep an accessible name when the element has none)
  const adopt = el => {
    const t = el.getAttribute('title');
    if (t === null) return;
    el.removeAttribute('title');
    if (!t.trim()) return;
    el.setAttribute('data-tip', t);
    if (!el.hasAttribute('aria-label') && !el.hasAttribute('aria-labelledby') && !(el.textContent || '').trim()
        && !el.querySelector('img[alt]:not([alt=""])')) el.setAttribute('aria-label', t);
  };
  const find = node => {
    const el = node && node.closest ? node.closest('[title],[data-tip]') : null;
    if (!el) return null;
    adopt(el);
    return text(el) ? el : null;
  };

  const make = () => {
    if (tip) return tip;
    tip = document.createElement('div');
    tip.className = 'tip';
    tip.setAttribute('role', 'tooltip');
    tip.id = 'cf-tip';
    document.body.append(tip);
    return tip;
  };

  // Measuring: on a very wide screen the page is zoomed (html zoom, see style.css), and browsers differ on whether
  // rectangles come back in zoomed or plain pixels. So: the window's size is read from an invisible full-window box,
  // and k (rectangle pixels per CSS pixel of the tip) is measured from the tip itself.
  let probe;
  const place = (el, byPointer) => {
    if (!probe) { probe = document.createElement('div'); probe.style.cssText = 'position:fixed;inset:0;pointer-events:none;visibility:hidden'; document.body.append(probe); }
    const V = probe.getBoundingClientRect();
    const r = el.getBoundingClientRect();
    // big things (a poster, a drag handle, a long heading): point at the mouse, not the middle of the box
    const useP = byPointer && (r.height > 120 || r.width > 420);
    const a = useP ? {left: px, top: py - 4, bottom: py + 12, width: 0} : r;
    const tr0 = tip.getBoundingClientRect(), k = tr0.width / (tip.offsetWidth || 1) || 1;
    tip.style.maxWidth = Math.max(80, Math.min(320, V.width / k - EDGE * 2)) + 'px';
    const tr = tip.getBoundingClientRect(), w = tr.width, h = tr.height;
    const E = EDGE * k, G = GAP * k;
    let left = a.left + a.width / 2 - w / 2;
    left = Math.max(E, Math.min(left, V.width - w - E));
    let below = a.bottom + G + h <= V.height - E;
    if (!below && a.top - G - h < E) below = a.bottom < V.height / 2;   // no room either way: the roomier side
    let top = below ? a.bottom + G : a.top - G - h;
    top = Math.max(E, Math.min(top, V.height - h - E));
    tip.style.left = Math.round(left / k * 10) / 10 + 'px';
    tip.style.top = Math.round(top / k * 10) / 10 + 'px';
    tip.dataset.side = below ? 'below' : 'above';
  };

  const show = (el, byPointer) => {
    if (!el.isConnected || !text(el)) return;
    make();
    tip.textContent = text(el);
    tip.classList.add('on');
    tip.style.left = '0px'; tip.style.top = '0px';
    place(el, byPointer);
    cur = el;
    el.setAttribute('aria-describedby', 'cf-tip');
  };
  const hide = () => {
    clearTimeout(timer); timer = 0;
    if (cur) {
      cur.removeAttribute('aria-describedby');
      cur = null; lastHide = performance.now();
    }
    if (tip) tip.classList.remove('on');
  };
  const arm = (el, byPointer, instant) => {
    clearTimeout(timer);
    if (cur === el) return;
    if (cur) hide();
    const go = () => { timer = 0; show(el, byPointer); };
    if (instant || performance.now() - lastHide < WARM) go(); else timer = setTimeout(go, DELAY);
  };

  // mouse
  document.addEventListener('pointerover', e => {
    px = e.clientX; py = e.clientY;
    if (e.pointerType !== 'mouse') { hide(); return; }
    if (e.buttons) return;                       // dragging or pressing: no tips
    const el = find(e.target);
    if (!el) { if (cur || timer) hide(); return; }
    arm(el, true);
  }, true);
  document.addEventListener('pointermove', e => {
    px = e.clientX; py = e.clientY;
    if (e.pointerType === 'mouse' && e.buttons && (cur || timer)) hide();
  }, true);
  document.addEventListener('pointerout', e => {
    if (e.pointerType !== 'mouse') return;
    const el = cur || null;
    if (el && !el.contains(e.relatedTarget)) hide();
    else if (!cur && timer && !(e.relatedTarget && e.relatedTarget.closest && e.relatedTarget.closest('[data-tip]'))) hide();
  }, true);
  document.addEventListener('pointerdown', hide, true);
  document.addEventListener('click', hide, true);
  document.addEventListener('dragstart', hide, true);
  // a scroll closes the tip, except the one the browser makes to bring a just-focused control into view: that one only moves the tip
  window.addEventListener('scroll', () => { if (cur && performance.now() - focusAt < 500) { place(cur, false); return; } hide(); }, true);
  window.addEventListener('wheel', hide, {passive: true, capture: true});
  window.addEventListener('blur', hide);
  window.addEventListener('resize', hide);
  document.addEventListener('visibilitychange', hide);

  // keyboard: Tab to a control shows its tip; Escape closes it
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') { hide(); return; }
    if (e.key === 'Shift' || e.key === 'Control' || e.key === 'Alt' || e.key === 'Meta') return;
    keyboard = true;
  }, true);
  document.addEventListener('pointerdown', () => { keyboard = false; }, true);
  document.addEventListener('focusin', e => {
    if (!keyboard) return;
    const el = find(e.target);
    if (el) { focusAt = performance.now(); arm(el, false, true); }
  });
  document.addEventListener('focusout', hide);

  // a title set or changed later (e.g. a colour swatch's hex), and a tip whose element was removed
  new MutationObserver(list => {
    for (const m of list) {
      if (m.type === 'attributes' && m.attributeName === 'title') {
        const el = m.target, was = el === cur;
        adopt(el);
        if (was && text(el)) { tip.textContent = text(el); place(el, true); }
        else if (was) hide();
      }
    }
    if (cur && !cur.isConnected) hide();
  }).observe(document.documentElement, {subtree: true, childList: true, attributes: true, attributeFilter: ['title']});
})();
