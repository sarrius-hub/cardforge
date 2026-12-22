// ============================================================== routing
const routes = [];  // filled in boot.js, the last file loaded: the pages are in the files after this one
// old links keep working: Templates is Design → Card templates, Settings → Fonts is Design → Fonts. The address is replaced (not
// added to), so Back doesn't land on the old one and bounce forward again; replaceState fires no hashchange, so route() goes on
// with the new address itself
const OLD_LINKS = {'#/templates': '#/design/cards', '#/settings/fonts': '#/design/fonts'};
// the browser tab's title: the page first, then CardForge (plain text only; set by route(), and by the show page once it knows the show)
const setTitle = (...parts) => { document.title = [...parts.filter(Boolean).map(x => String(x).trim()).filter(Boolean), 'CardForge'].join(' · '); };
const PAGE_NAMES = {shows: 'Shows', posters: 'Posters', design: 'Design', settings: 'Settings'};
async function route() {
  if (OLD_LINKS[location.hash]) history.replaceState(history.state, '', OLD_LINKS[location.hash]);
  const hash = location.hash || '#/';
  S.tplThumbs?.stop();  // Design → Templates pictures still waiting: not wanted on another page
  S.pageOff?.(); S.pageOff = null;  // a page's own window listeners (the show page's season list) end with the page
  S.sid = null;  // set again by the show page; a download or save still running then knows which page is open
  if (!S.setup) { try { S.setup = await fetch('/api/setup/status').then(r => r.json()); } catch { S.setup = {complete: true}; } }
  if (!S.setup.complete && !hash.startsWith('#/setup')) { location.hash = '#/setup'; return; }  // first-run setup comes first
  if (S.setup.complete && !S.auth) { try { S.auth = await fetch('/api/auth/status').then(r => r.json()); } catch { S.auth = {enabled: false, logged_in: true}; } }
  if (S.setup.complete && S.auth?.enabled && !S.auth.logged_in && hash !== '#/login') { S.returnTo = hash; location.hash = '#/login'; return; }  // a password is set: log in first
  if (hash === '#/login' && (!S.auth?.enabled || S.auth.logged_in)) { location.hash = '#/'; return; }
  document.body.classList.toggle('setup-mode', hash === '#/login' || (hash.startsWith('#/setup') && !S.setup.complete));
  for (const [re, fn] of routes) {
    const m = hash.match(re);
    if (!m) continue;
    const nav = hash.startsWith('#/posters') ? 'posters' : hash.startsWith('#/design') || hash.startsWith('#/templates') ? 'design' : hash.startsWith('#/settings') ? 'settings' : 'shows';
    $$('[data-nav]').forEach(a => a.classList.toggle('on', a.dataset.nav === nav));
    setTitle(hash === '#/login' ? 'Log in' : hash.startsWith('#/setup') ? 'Setup' : hash.startsWith('#/show/') ? 'Show' : PAGE_NAMES[nav]);  // a show's own name replaces "Show" once it has loaded
    designNavDot();
    S.slowEnd?.(); const loaded = S.slowEnd = window.CFSlow?.begin();  // one load at a time: a newer page ends the older page's  // a page still loading after a few seconds shows the slow-load message (index.html)
    try { await fn(...m.slice(1)); } catch (e) { $('#view').replaceChildren(h('div', {class: 'panel'}, h('h2', {}, 'Something went wrong'), h('p', {}, e.message))); }
    finally { loaded?.(); window.CFSlowBoot?.(); }
    return;
  }
  location.hash = '#/';
}
window.addEventListener('hashchange', async e => {
  if (S.unsaved?.() && !S.leaving) {  // a poster template with changes that haven't been saved: stay put until he says
    const to = location.hash, back = new URL(e.oldURL).hash || '#/'; S.leaving = true; location.hash = back; await new Promise(r => setTimeout(r, 0));
    const leave = await ask(S.unsavedText || 'This template has changes you haven’t saved. Leave without saving them?', {ok: 'Leave', danger: true});
    S.leaving = false; if (!leave) return; S.unsaved = null; S.unsavedText = null; location.hash = to; return; }
  if (S.leaving) return;
  $('#modal').classList.add('hidden'); $('.bulkbar')?.remove(); if (S.picked) S.picked.clear();
  S.prevHash = new URL(e.oldURL).hash;  // where he came from (the poster editor's Back button uses it)
  S.tab = 'cards'; S.tabSid = null;  // a show page opened by address starts on Cards; showPage() calls from inside the page keep the tab
  route(); });
window.addEventListener('beforeunload', e => { if (S.unsaved?.()) { e.preventDefault(); e.returnValue = ''; } });

// ============================================================== posters only load near the screen
// A list of hundreds of posters would otherwise keep every picture it has shown in memory (iPhone Safari then drops the page).
// Only the posters within two screens above and below the one you're on keep their picture; the rest swap it for a 1-pixel
// blank. A tile keeps its size either way (the picture's box is a fixed 2:3), so the page height and the scroll bar
// don't change; the picture comes back from the browser's cache as the tile nears the screen again.
const BLANK_IMG = 'data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==';
const IMG_WINDOW = 'IntersectionObserver' in window ? new IntersectionObserver(entries => {
  for (const {target: im, isIntersecting} of entries) {
    if (isIntersecting) { if (im.dataset.src && im.src === BLANK_IMG) im.src = im.dataset.src; delete im.dataset.src; }
    else if (im.getAttribute('src') && !im.src.startsWith('data:')) { im.dataset.src = im.src; im.src = BLANK_IMG; }
  }
}, {rootMargin: '200% 0px'}) : null;
if (IMG_WINDOW) {
  const tileImgs = n => n.nodeType === 1 ? (n.matches?.('.grid > .poster > img') ? [n] : [...n.querySelectorAll('.grid > .poster > img')]) : [];
  new MutationObserver(ms => { for (const m of ms) { m.removedNodes.forEach(n => tileImgs(n).forEach(i => IMG_WINDOW.unobserve(i))); m.addedNodes.forEach(n => tileImgs(n).forEach(i => IMG_WINDOW.observe(i))); } })
    .observe(document.getElementById('view'), {childList: true, subtree: true});
}

// ============================================================== 1. shows
// The Shows list's filter chip and search text last only while the page is open (Back from a show finds them; a reload or a new visit starts with
// an empty search and All; Tristan, Dec 2026: don't save them on the device). Its scroll position is kept on the history entry itself, so Back
// (or a reload that restores the scroll) returns to the same place while a link to Shows (menu, logo) is a new entry and starts at the top.
// Scroll is not saved while the list is not drawn (the spinner makes the page short, and the browser would write ~0).
try { localStorage.removeItem('cf.showsView'); } catch {}  // what an earlier build saved: gone from this device
let showsScrollT = 0, showsDrawn = false;
const onShows = () => /^#?\/?$/.test(location.hash || '#/');
function saveShowsY() { clearTimeout(showsScrollT); if (!onShows() || !showsDrawn) return; try { history.replaceState({...(history.state || {}), showsY: Math.round(scrollY)}, ''); } catch {} }
const onShowsScroll = () => { if (onShows()) { clearTimeout(showsScrollT); showsScrollT = setTimeout(saveShowsY, 150); } };
document.addEventListener('click', () => { if (onShows()) saveShowsY(); }, true);  // a press on a show: kept now, before the page changes
// A line under the page title when Sonarr or Radarr (whichever is set up) doesn't answer, so the page says why instead of seeming stuck.
// It asks /api/arr-status, which looks for 5 seconds at most and never fails, and shows nothing while both answer.
function arrNote() {
  const box = h('div', {});
  api('/api/arr-status').then(st => {
    const bad = ['sonarr', 'radarr'].map(k => st[k]).filter(x => x && x.configured && !x.ok);
    if (bad.length) box.replaceChildren(...bad.map(x => h('div', {class: 'warn', role: 'status'}, x.message)));
  }).catch(() => {});
  return box;
}

async function showsPage() {
  const v = $('#view');
  const y = history.state?.showsY;  // set only on an entry he scrolled before leaving: Back or Forward lands on it (read before the spinner)
  showsDrawn = false; clearTimeout(showsScrollT);
  v.replaceChildren(arrNote(), pageSpinner());  // the note is there while the list loads, so a Sonarr that doesn't answer is named at once
  let prog;
  const pre = S.pre; S.pre = null;  // the list may already be on its way (started at page load, alongside the folders)
  const autoReq = pre ? pre.auto : api('/api/auto').catch(() => ({jobs: []}));  // may wait on Sonarr: the list doesn't
  prog = await (pre ? pre.prog : api('/api/progress'));
  S.auto = S.auto || {jobs: []};
  const grid = h('div', {class: 'grid'});
  let searchT = 0;
  const search = h('input', {type: 'search', placeholder: 'Find a show…', value: S.q, oninput: e => { S.q = e.target.value; clearTimeout(searchT); searchT = setTimeout(() => { if ($('#view .grid') === grid) draw(); }, e.target.value ? 150 : 0); }});  // typing redraws once the keys pause (rebuilding every card per keystroke made a phone lag); clearing at once
  const chips = h('div', {class: 'chips'});
  const ready = h('section', {class: 'ready'});
  S.readyOpen = new Set();  // every summary starts collapsed
  const draw = () => {
    drawReady(ready, prog, !S.q && (S.filter === 'all' || S.filter === 'progress'));
    const c = {all: 0, progress: 0, todo: 0, done: 0};
    prog.forEach(p => { if (p.state in c) c[p.state]++; c.all++; });
    chips.replaceChildren(...[['all', 'All'], ['progress', 'In progress'], ['todo', 'Not started'], ['done', 'Complete']].map(([k, l]) =>
      h('button', {class: 'chip' + (S.filter === k ? ' on' : ''), onclick: () => { S.filter = k; draw(); }}, `${l} ${c[k]}`)));
    const q = S.q.toLowerCase();
    const list = prog
      .filter(p => S.filter === 'all' || p.state === S.filter).filter(p => !q || p.title.toLowerCase().includes(q))
      .sort((a, b) => a.title.localeCompare(b.title));
    grid.replaceChildren(...list.map(p => h('a', {class: 'poster' + (p.state === 'done' ? ' complete' : ''), href: '#/show/' + p.id, oncontextmenu: e => { e.preventDefault(); showMenu(e.clientX, e.clientY, p, prog, draw); }, ...longPress(p, prog, () => draw())},
      p.poster ? h('img', {src: p.thumb || rimg(p.poster), loading: 'lazy', alt: ''}) : h('div', {class: 'noposter'}, p.title),
      p.state === 'done' ? h('span', {class: 'badge done'}, '✓') : null,
      (([txt, tone]) => stPill(txt, tone, {class: 'cstate', title: `${p.cards}/${p.episodes} cards`}))(cardState(p)),  // sits over the bottom of the picture
      h('div', {class: 'meta'}, h('div', {class: 't', title: p.title}, p.title),
        STATUS[p.status] ? h('div', {class: 'muted small'}, h('span', {class: 'st ' + p.status}, STATUS[p.status])) : null,
        h('div', {class: 'muted small'}, `${p.cards}/${p.episodes} cards`),
        h('div', {class: 'bar'}, h('i', {style: {width: pct(p.cards, p.episodes) + '%'}}))))));
    if (!list.length) grid.replaceChildren(prog.length ? h('p', {class: 'muted'}, 'No shows match.')
      : h('div', {class: 'stack', style: {gridColumn: '1 / -1'}}, h('p', {class: 'muted'}, 'No shows yet. CardForge reads them from Sonarr, and scans again every night.'),
        h('div', {class: 'row wrap'}, h('button', {class: 'primary', onclick: e => { const stop = busy(e.currentTarget, 'Scanning…'); scanSonarr().finally(stop); }}, icon('refresh'), 'Scan Sonarr now'))));
  };
  v.replaceChildren(h('div', {class: 'pagehead'}, h('h1', {}, 'Shows')), arrNote(), h('div', {class: 'toolbar'}, clearable(search), chips), ready, grid);
  draw();
  autoReq.then(a => { if (onShows() && $('#view .grid') === grid) { S.auto = a; draw(); } });
  if (Number.isFinite(y) && y > 0) scrollTo(0, y);
  requestAnimationFrame(() => { if (onShows() && $('#view .grid')) showsDrawn = true; });
  removeEventListener('scroll', onShowsScroll); addEventListener('scroll', onShowsScroll, {passive: true});
}

// ============================================================== jump to a show: press "/"
// A keyboard shortcut only (nothing on a phone). Opens a small box that filters the show list; Up/Down choose, Enter opens the show, Esc closes.
const jumpBlocked = () => document.body.classList.contains('setup-mode') || !$('#modal').classList.contains('hidden') ||
  !!document.querySelector('.dialog, .refine, .svd, .picview, .modal.ffind, .jump, .ctxmenu, :popover-open');
async function jumpToShow() {
  const back = document.activeElement;
  let prog, failed = false;
  try { prog = await api('/api/progress'); } catch { prog = null; }
  if (jumpBlocked()) return;
  if (!Array.isArray(prog)) { prog = []; failed = true; }
  prog = prog.filter(p => p && p.title).sort((a, b) => a.title.localeCompare(b.title));
  let at = 0, shown = [];
  const box = h('input', {type: 'search', class: 'dlgfield jumpq', placeholder: 'Jump to a show…', autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', role: 'combobox', 'aria-expanded': 'true', 'aria-controls': 'jumplist', 'aria-label': 'Jump to a show', oninput: () => { at = 0; draw(); }});
  const list = h('div', {class: 'jumplist', id: 'jumplist', role: 'listbox', 'aria-label': 'Shows'});
  const done = () => { window.removeEventListener('keydown', key, true); removeEventListener('hashchange', done); layer.remove(); back?.focus?.({preventScroll: true}); };
  const open = p => { done(); location.hash = '#/show/' + p.id; };
  const mark = () => { [...list.querySelectorAll('.jumprow')].forEach((r, i) => { r.classList.toggle('on', i === at); r.setAttribute('aria-selected', String(i === at)); });
    const r = list.querySelectorAll('.jumprow')[at]; if (r) { box.setAttribute('aria-activedescendant', r.id); r.scrollIntoView({block: 'nearest'}); } else box.removeAttribute('aria-activedescendant'); };
  const draw = () => {
    const q = box.value.trim().toLowerCase();
    shown = prog.filter(p => !q || p.title.toLowerCase().includes(q)).slice(0, 60);
    list.replaceChildren(...shown.map((p, i) => h('div', {class: 'jumprow', role: 'option', id: 'jump-' + i, onclick: () => open(p), onmousemove: () => { if (at !== i) { at = i; mark(); } }},
      p.poster ? h('img', {src: p.thumb || rimg(p.poster), loading: 'lazy', alt: ''}) : h('span', {class: 'noimg'}),
      h('span', {class: 'jt'}, p.title),
      h('span', {class: 'muted small'}, `${p.cards} of ${p.episodes} cards`))));
    if (!shown.length) list.replaceChildren(h('p', {class: 'muted jumpnone'}, failed ? "Couldn't load your shows. Close this and try again in a moment." : prog.length ? 'No shows match.' : 'No shows yet.'));
    else if (!q && prog.length > shown.length) list.append(h('p', {class: 'muted small jumpnone'}, 'Type to narrow the list.'));
    mark();
  };
  function key(e) {  // captured first, as the other dialogs do
    if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); done(); }
    else if (e.key === 'Enter') { e.preventDefault(); e.stopImmediatePropagation(); if (shown[at]) open(shown[at]); }
    else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (shown.length) { at = (at + (e.key === 'ArrowDown' ? 1 : shown.length - 1)) % shown.length; mark(); } }
    else if (e.key === 'Tab') { e.preventDefault(); box.focus(); } }
  const layer = h('div', {class: 'dialog jump', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Jump to a show', onclick: e => { if (e.target === layer) done(); }},
    h('div', {class: 'dlgbox'}, box, list));
  window.addEventListener('keydown', key, true); addEventListener('hashchange', done);
  document.body.append(layer);
  draw(); box.focus();
}
document.addEventListener('keydown', e => {
  if (e.key !== '/' || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented || e.isComposing) return;
  if (e.target.closest?.('input, textarea, select, [contenteditable]') || jumpBlocked()) return;
  e.preventDefault();  // the "/" is not typed into the box
  jumpToShow();
});

// "Ready for cards": episodes downloaded after a show's newest card that have no card yet,
// plus episodes that aired in the last 2 days but aren't downloaded yet (Sonarr's calendar)
// a show with more than 3 episodes waiting shows one summary line; the toggle lists them
// automatic cards: where each Ready for cards episode is up to
const AUTO_STEP = {title: 'automatic: awaiting title', image: 'automatic: awaiting episode image', review: 'card built: review and save',
  saved: 'saved automatically', needs: 'automatic card needs attention'};
// the same steps as the short pills on a Ready for cards line: [words, tone]
const AUTO_PILL = {title: ['Awaiting title', 'run'], image: ['Awaiting image', 'run'], review: ['Review and save', 'run'],
  saved: ['Saved', 'ok'], needs: ['Needs attention', 'warn']};
const NOT_DOWNLOADED = ['Not downloaded', 'run'];
const autoJob = (sid, code) => (S.auto?.jobs || []).find(j => j.sid === sid && j.code === code);
const autoLine = (p, d, line) => { const j = autoJob(p.id, d.code);
  return line(d, (d.tba ? 'tba' : '') + (j ? ' auto-' + j.step : ''), j ? AUTO_PILL[j.step] : null); };
function dueLines(p, line) {
  const due = p.due || [];
  if (due.length <= 3) return due.map(d => autoLine(p, d, line));
  const open = S.readyOpen.has(p.id);
  const toggle = h('button', {class: 'ready-more', 'aria-expanded': String(open), onclick: e => {
    e.preventDefault(); e.stopPropagation();
    open ? S.readyOpen.delete(p.id) : S.readyOpen.add(p.id);
    const rows = e.currentTarget.closest('.ready-eps');
    rows.replaceChildren(...[dueLines(p, line), ...(p.aired || []).map(d => line(d, 'waiting' + (d.tba ? ' tba' : ''), NOT_DOWNLOADED))].flat());
  }}, open ? 'Hide list' : 'Show list');
  const summary = h('span', {class: 'ready-ep ready-sum'}, h('b', {}, plural(due.length, 'episode')), ' need cards ', toggle);
  return open ? [summary, ...due.map(d => autoLine(p, d, line))] : [summary];
}
// A bar pinned above the bottom of a Settings section that shows only while one of its boxes differs from what was saved:
// "Discard" puts the boxes back, "Save changes" calls save(button), which does its own busy/toast/redraw (the section draws
// again after a save, so the bar goes with it). While it shows, leaving the page asks first (S.unsaved, see the hashchange handler).
function saveBar(inputs, save, what) {
  const start = new Map(inputs.map(i => [i, i.value.trim()]));
  const dirty = () => inputs.some(i => !i.disabled && i.value.trim() !== start.get(i));
  const bar = h('div', {class: 'savebar', hidden: true, role: 'region', 'aria-label': 'Unsaved changes'},
    h('span', {class: 'savebar-t'}, 'Unsaved changes'),
    h('div', {class: 'savebar-act'},
      h('button', {class: 'ghost', onclick: () => { for (const i of inputs) if (i.value.trim() !== start.get(i)) { i.value = start.get(i); i.dispatchEvent(new Event('input')); } update(); }}, 'Discard'),
      h('button', {class: 'primary', onclick: e => save(e.currentTarget)}, 'Save changes')));
  const mine = () => bar.isConnected && dirty();
  function update() {
    const d = dirty(); bar.hidden = !d;
    if (d) { S.unsaved = mine; S.unsavedText = `You have changes in ${what} that you haven’t saved. Leave without saving them?`; }
    else if (S.unsaved === mine) { S.unsaved = null; S.unsavedText = null; }
  }
  for (const i of inputs) i.addEventListener('input', update);
  return bar;
}
// the shared status language (style.css: .stp pill, .sdot dot; tones ok, warn, run, bad, off) and the shared panel header:
// title on the left, an optional count and status, buttons on the right. `title` is text or an element (a fold button)
const stPill = (text, tone, attrs = {}) => h('span', {...attrs, class: ('stp s-' + tone + ' ' + (attrs.class || '')).trim()}, text);
const stDot = (tone, label) => h('span', {class: 's-' + tone + ' sdot', ...(label ? {title: label, role: 'img', 'aria-label': label} : {'aria-hidden': 'true'})});
function panelHead({title, count, status, info, actions = []}) {
  return h('div', {class: 'phd pagehead'},
    typeof title === 'string' ? h('div', {class: 'sec'}, title) : title,
    count != null ? h('span', {class: 'phd-count'}, h('span', {class: 'n'}, String(count))) : null,
    info ? infoBtn(info, typeof title === 'string' ? `About ${title}` : undefined) : null,
    status ? stPill(status.text, status.tone) : null,
    actions.length ? h('div', {class: 'phd-act'}, ...actions) : null);
}
// the "i" icon (circle with an i), drawn in the current text colour so it follows the theme
const INFO_ICON = '<svg class="i" viewBox="-0.5 0 25 25" fill="none" aria-hidden="true" focusable="false">' +
  '<path d="M12 21.5C17.1086 21.5 21.25 17.3586 21.25 12.25C21.25 7.14137 17.1086 3 12 3C6.89137 3 2.75 7.14137 2.75 12.25C2.75 17.3586 6.89137 21.5 12 21.5Z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>' +
  '<path d="M12.9309 8.15005C12.9256 8.39231 12.825 8.62272 12.6509 8.79123C12.4767 8.95974 12.2431 9.05271 12.0008 9.05002C11.8242 9.04413 11.6533 8.98641 11.5093 8.884C11.3652 8.7816 11.2546 8.63903 11.1911 8.47415C11.1275 8.30927 11.1139 8.12932 11.152 7.95675C11.19 7.78419 11.278 7.6267 11.405 7.50381C11.532 7.38093 11.6923 7.29814 11.866 7.26578C12.0397 7.23341 12.2192 7.25289 12.3819 7.32181C12.5446 7.39072 12.6834 7.506 12.781 7.65329C12.8787 7.80057 12.9308 7.97335 12.9309 8.15005ZM11.2909 16.5301V11.1501C11.2882 11.0556 11.3046 10.9615 11.3392 10.8736C11.3738 10.7857 11.4258 10.7057 11.4922 10.6385C11.5585 10.5712 11.6378 10.518 11.7252 10.4822C11.8126 10.4464 11.9064 10.4286 12.0008 10.43C12.094 10.4299 12.1863 10.4487 12.272 10.4853C12.3577 10.5218 12.4352 10.5753 12.4997 10.6426C12.5642 10.7099 12.6143 10.7895 12.6472 10.8767C12.6801 10.9639 12.6949 11.0569 12.6908 11.1501V16.5301C12.6908 16.622 12.6727 16.713 12.6376 16.7979C12.6024 16.8828 12.5508 16.96 12.4858 17.025C12.4208 17.09 12.3437 17.1415 12.2588 17.1767C12.1738 17.2119 12.0828 17.23 11.9909 17.23C11.899 17.23 11.8079 17.2119 11.723 17.1767C11.6381 17.1415 11.5609 17.09 11.4959 17.025C11.4309 16.96 11.3793 16.8828 11.3442 16.7979C11.309 16.713 11.2909 16.622 11.2909 16.5301Z" fill="currentColor"/></svg>';
// a small round "i" button that opens a short explanation in a card. Uses the browser's own popover (tap or click opens it;
// a tap outside, Esc or the button again closes it). Without popover support it falls back to a fixed card closed by an
// outside click or Esc. Placed under the button (above when there is no room), kept 8px inside the screen like popMenu()
let infoSeq = 0;
function infoBtn(text, label = 'More information') {
  const native = typeof HTMLElement.prototype.showPopover === 'function';
  const id = 'info-' + (++infoSeq);
  const pop = h('div', {class: 'infopop' + (native ? '' : ' fb'), id, role: 'note'}, text);
  if (native) pop.setAttribute('popover', 'auto');
  const btn = h('button', {type: 'button', class: 'infobtn', 'aria-label': label, 'aria-expanded': 'false', 'aria-controls': id});
  btn.insertAdjacentHTML('beforeend', INFO_ICON);
  const isOpen = () => native ? pop.matches(':popover-open') : pop.classList.contains('open');
  let wasOpen = false, off = null;  // wasOpen: the press that is ending started while it was open (light dismiss has already closed it)
  const place = () => {
    const z = pageZoom(), b = btn.getBoundingClientRect(), W = innerWidth / z, H = innerHeight / z;
    const r = {left: b.left / z, right: b.right / z, top: b.top / z, bottom: b.bottom / z};
    const pw = pop.offsetWidth, ph = pop.offsetHeight;
    pop.style.left = Math.max(8, Math.min((r.left + r.right) / 2 - pw / 2, W - pw - 8)) + 'px';
    pop.style.top = (r.bottom + 6 + ph > H - 80 && r.top - ph - 6 >= 8 ? r.top - ph - 6 : Math.max(8, r.bottom + 6)) + 'px';
  };
  const closed = () => { btn.setAttribute('aria-expanded', 'false'); off?.(); off = null; };
  const opened = () => {
    btn.setAttribute('aria-expanded', 'true');
    const shut = () => close();
    const onScroll = e => { if (!pop.contains(e.target)) close(); };
    const onKey = e => { if (e.key === 'Escape') { close(); btn.focus(); } };
    const onDown = e => { if (!native && !pop.contains(e.target) && !btn.contains(e.target)) close(); };
    addEventListener('resize', shut); addEventListener('scroll', onScroll, true);
    if (!native) { document.addEventListener('pointerdown', onDown, true); document.addEventListener('keydown', onKey); }
    off = () => { removeEventListener('resize', shut); removeEventListener('scroll', onScroll, true);
      document.removeEventListener('pointerdown', onDown, true); document.removeEventListener('keydown', onKey); };
  };
  function close() {
    if (native) { if (pop.matches(':popover-open')) pop.hidePopover(); }
    else { pop.classList.remove('open'); closed(); }
  }
  function open() {
    if (native) { pop.showPopover(); place(); } else { pop.classList.add('open'); place(); opened(); }
  }
  if (native) pop.addEventListener('toggle', e => e.newState === 'open' ? opened() : closed());
  btn.addEventListener('pointerdown', () => { wasOpen = native && isOpen(); });  // (the fallback ignores presses on the button itself, so it toggles on click)
  btn.addEventListener('click', () => {
    if (wasOpen) { wasOpen = false; return; }  // the press itself closed it
    isOpen() ? close() : open();
  });
  return h('span', {class: 'infowrap'}, btn, pop);
}
// a show tile's card state, from its counts: Complete / N missing / Not started
function cardState(p) {
  const missing = Math.max(0, (p.episodes || 0) - (p.cards || 0));
  return p.state === 'done' ? ['Complete', 'ok'] : !p.cards ? ['Not started', 'off'] : missing ? [`${missing} missing`, 'warn'] : ['In progress', 'run'];
}
function drawReady(box, prog, show) {
  const latest = (p, k, pick) => (p[k] || []).reduce((m, d) => pick(m, d), '');
  const rows = prog.filter(p => p.due?.length || p.aired?.length).map(p => ({p,
    added: latest(p, 'due', (m, d) => d.added > m ? d.added : m),
    air: latest(p, 'aired', (m, d) => d.air > m ? d.air : m)}))
    // shows with something to make first (newest download first), then the rest (most recently aired first)
    .sort((a, b) => (!!b.added - !!a.added) || b.added.localeCompare(a.added) || b.air.localeCompare(a.air));
  const n = prog.reduce((t, p) => t + (p.due?.length || 0), 0);
  const waiting = prog.reduce((t, p) => t + (p.aired?.length || 0), 0);
  box.classList.toggle('hidden', !show || !rows.length);
  if (!show || !rows.length) return;
  const line = (d, cls, rest) => h('span', {class: 'ready-ep ' + cls, title: d.tba ? 'Sonarr has no title yet: wait for the real one' : d.title},
    h('span', {class: 'rt'}, h('b', {}, d.code), ' ', d.tba ? 'title not out yet' : d.title),
    rest ? stPill(rest[0], rest[1], {title: rest[2] || null}) : null);
  // a phone shows one row that opens in place (S.readyFold lasts for the session); wider screens always show the list
  S.readyFold ??= true;
  const phone = matchMedia('(max-width:699px)').matches, folded = phone && S.readyFold;
  box.classList.toggle('folded', folded);
  const fold = h('button', {type: 'button', class: 'ready-fold', 'aria-expanded': phone ? String(!folded) : null, onclick: () => {
    if (!matchMedia('(max-width:699px)').matches) return;
    S.readyFold = !S.readyFold; drawReady(box, prog, show); }}, h('span', {class: 'sec'}, 'Ready for cards'), icon('chevron'));
  box.replaceChildren(panelHead({title: fold, count: n, status: waiting ? {text: `${waiting} waiting for download`, tone: 'run'} : null}),
    h('div', {class: 'ready-list'}, rows.map(({p}) => {
      const season = (p.due?.[0] || p.aired[0]).season;
      return h('a', {class: 'ready-row' + (p.due?.length ? '' : ' later'), href: `#/show/${p.id}/s/${season}`},
        p.poster ? h('img', {src: p.thumb || rimg(p.poster), loading: 'lazy', alt: ''}) : h('div', {class: 'ready-noposter'}),
        h('div', {class: 'ready-body'}, h('div', {class: 'ready-show'}, p.title),
          h('div', {class: 'ready-eps'},
            dueLines(p, line),
            (p.aired || []).map(d => line(d, 'waiting' + (d.tba ? ' tba' : ''), NOT_DOWNLOADED)))));
    })));
}

// ------------------------------------------------------------------ menus that bloom out of their button
// The motion follows Bloom by Josh Puckett (MIT, github.com/joshpuckett/bloom; credited in Settings → Credits):
// the menu grows out of the button that opened it on a spring (0.25 s, bounce 0.2) while the button's face blurs
// away, and its items blur in 0.08 s later (spring 0.3 s); closing shrinks it back into the button. With reduced
// motion it just fades.
const reduceMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
const _springs = {};
function spring(visual, bounce) {  // Motion's {visualDuration, bounce} spring as a CSS linear() easing and its length
  const key = visual + ':' + bounce; if (_springs[key]) return _springs[key];
  const root = 2 * Math.PI / (visual * 1.2), stiff = root * root, damp = 2 * Math.min(1, Math.max(0.05, 1 - bounce)) * root;
  let x = 0, v = 0, tt = 0, still = 0; const dt = 1 / 240, pts = [];
  while (tt < 2) { v += (-stiff * (x - 1) - damp * v) * dt; x += v * dt; tt += dt; pts.push(x);
    if (Math.abs(x - 1) < 0.001 && Math.abs(v) < 0.01) { if ((still += dt) > 0.02) break; } else still = 0; }
  const n = 48, s = Array.from({length: n + 1}, (_, i) => i === 0 ? 0 : i === n ? 1 : +pts[Math.round(i / n * (pts.length - 1))].toFixed(4));
  const ease = window.CSS?.supports?.('transition-timing-function', 'linear(0, 1)') ? `linear(${s.join(', ')})` : 'cubic-bezier(.3,1.25,.5,1)';
  return _springs[key] = {ease, ms: Math.round(tt * 1000)};
}
// a menu (.ctxmenu holding .ctxin), already placed at its final spot, opens out of `from`: the button that opened it
// (which stays in view, marked open) or {x, y} for a menu opened at the pointer. The box is revealed with a clip
// (paint only, so Safari keeps the items' blur running): from a strip the button's width at the button's edge, or
// from the pointer, out to the whole menu
function bloomOpen(menu, from) {
  const z = pageZoom(), inner = menu.firstChild, W = menu.offsetWidth, H = menu.offsetHeight;
  const L = parseFloat(menu.style.left), T = parseFloat(menu.style.top);
  let shut, btn = null, dy;
  if (from instanceof Element) {
    btn = from; const b = from.getBoundingClientRect(), x0 = b.left / z - L, x1 = b.right / z - L;
    const below = T >= b.bottom / z - 1;  // the menu opened under the button (else above it)
    const l = Math.max(0, Math.min(W - 24, x0)), r = Math.max(0, Math.min(W - 24, W - x1));
    shut = below ? `inset(0px ${r}px ${H}px ${l}px round 12px)` : `inset(${H}px ${r}px 0px ${l}px round 12px)`;
    dy = below ? -8 : 8;  // items start a little toward the button
    btn.classList.add('menu-open'); btn.setAttribute('aria-expanded', 'true');
  } else {
    const px = Math.max(0, Math.min(W, from.x / z - L)), py = Math.max(0, Math.min(H, from.y / z - T));
    shut = `inset(${py}px ${W - px}px ${H - py}px ${px}px round 12px)`; dy = -8;
  }
  const open = 'inset(0px 0px 0px 0px round 12px)';
  menu._bloom = {shut, open, btn, dy};
  if (reduceMotion()) { menu.animate({opacity: [0, 1]}, {duration: 120}); return; }
  const sp = spring(0.25, 0.2), sc = spring(0.3, 0.2);
  menu.animate({clipPath: [shut, open]}, {duration: sp.ms, easing: sp.ease});
  inner.animate([{opacity: 0, transform: `translateY(${dy}px) scale(.95)`, filter: 'blur(8px)'}, {opacity: 1, transform: 'none', filter: 'blur(0px)'}],
    {duration: sc.ms, easing: sc.ease, delay: 80, fill: 'backwards'});
}
// close a menu: it folds back into its button's edge (instantly with `now`, e.g. when another menu opens)
function bloomClose(menu, now = false) {
  if (!menu || menu._closing) return; menu._closing = true;
  const b = menu._bloom || {}, done = () => { menu.remove();
    if (b.btn && ![...document.querySelectorAll('.ctxmenu')].some(m => m !== menu && m._bloom?.btn === b.btn)) {
      b.btn.classList.remove('menu-open'); b.btn.setAttribute('aria-expanded', 'false'); } };
  if (now || !b.shut) return done();
  menu.style.pointerEvents = 'none';
  if (reduceMotion()) { menu.animate({opacity: [1, 0]}, {duration: 120, fill: 'forwards'}).onfinish = done; return; }
  const sp = spring(0.25, 0.2);
  menu.firstChild.animate([{opacity: 1, transform: 'none', filter: 'blur(0px)'}, {opacity: 0, transform: `translateY(${b.dy * 3.75}px) scale(.9)`, filter: 'blur(8px)'}],
    {duration: 200, easing: 'cubic-bezier(.4,0,1,1)', fill: 'forwards'});
  const a = menu.animate({clipPath: [b.open, b.shut]}, {duration: sp.ms, easing: sp.ease, fill: 'forwards'});
  a.onfinish = done; setTimeout(done, sp.ms + 300);  // in case the animation never reports finishing
}
const closeMenus = (now = false) => document.querySelectorAll('.ctxmenu').forEach(m => bloomClose(m, now));
// closing a menu: a tap outside it, or Escape
function menuDismiss(menu) {
  const close = e => { if (e.type === 'keydown' ? e.key === 'Escape' : !menu.contains(e.target)) {
    menu._byButton = e.type !== 'keydown' && !!menu._bloom?.btn?.contains(e.target);  // its own button tapped: that tap only closes it
    bloomClose(menu); off(); } };
  const off = () => { document.removeEventListener('click', close, true); document.removeEventListener('keydown', close, true); };
  setTimeout(() => { document.addEventListener('click', close, true); document.addEventListener('keydown', close, true); }, 0);
  menu._off = off;
}

// right-click (or long-press on a phone) a show: mark complete / incomplete
// the page's zoom on very wide screens (style.css): a menu placed at the pointer is placed in zoomed pixels
const pageZoom = () => parseFloat(getComputedStyle(document.documentElement).zoom) || 1;
// the places cards and posters are saved (Settings → Folders: TV Shows always, Backup and Mediux Upload when set).
// S.loc is read once at start, and again whenever Settings or Folders loads or saves; before then, all three
const andList = names => names.length < 2 ? (names[0] || '') : names.slice(0, -1).join(', ') + ' and ' + names.at(-1);
const backupOn = () => !S.loc || !!S.loc.backup?.set;
const mediuxOn = () => !S.loc || !!S.loc.mediux?.set;
const SAVE_PLACES = [['backup', 'Backup'], ['tv', 'TV Shows'], ['mediux', 'Mediux Upload']];  // keys as the server's `places` (save_places_arg in main.py)
const savePlaceNames = keys => andList(SAVE_PLACES.filter(([k]) => keys.includes(k)).map(([, n]) => n));
// why a place can't be saved to right now (Settings → Folders), or '' when it can; before the folders are known, all can
const savePlaceOff = k => { const l = S.loc?.[k]; return !l ? '' : !l.set ? 'Not set in Settings → Folders' : !l.exists ? 'The folder isn’t reachable' : ''; };
// the switches are remembered in this browser (just the ones turned off, so a place added later starts on)
const savedOff = () => { try { return JSON.parse(localStorage.getItem('cf.saveOff') || '[]'); } catch { return []; } };
function showMenu(x, y, p, prog, redraw) {
  const z = pageZoom(); x /= z; y /= z;
  closeMenus(true);
  const set = async (body, state) => {
    bloomClose(menu); menu._off?.();
    try { await api('/api/show/' + p.id, {method: 'PUT', json: body});
      const fresh = (await api('/api/progress')).find(q => q.id === p.id);
      const i = prog.findIndex(q => q.id === p.id); if (i >= 0 && fresh) prog[i] = fresh; else if (i >= 0) prog[i].state = state;
      redraw(); toast(`${p.title}: ${({done: 'marked as complete', progress: 'no longer marked complete', todo: 'no longer marked complete'})[prog[i]?.state] || 'updated'}`);
    } catch (e) { toastError(e.message); } };
  const done = p.state === 'done';
  const menu = h('div', {class: 'ctxmenu', role: 'menu', style: {left: Math.min(x, innerWidth / z - 220) + 'px', top: Math.min(y, innerHeight / z - 170) + 'px'}}, h('div', {class: 'ctxin'},
    h('div', {class: 'hd'}, p.title),
    h('button', {onclick: () => set({finished: !done}, done ? 'progress' : 'done')}, done ? icon('undo') : icon('check'), done ? 'Mark as Incomplete' : 'Mark as Complete'),
    h('button', {onclick: () => { bloomClose(menu, true); menu._off?.(); location.hash = '#/show/' + p.id; }}, 'Open')));
  document.body.append(menu);
  bloomOpen(menu, {x: x * z, y: y * z});
  // on a phone the finger lifting after a long-press fires a click: ignore clicks for a moment
  menu.addEventListener('click', e => e.stopPropagation());
  const close = e => { if (e.type === 'keydown' ? e.key === 'Escape' : !menu.contains(e.target)) { bloomClose(menu); menu._off(); } };
  menu._off = () => { document.removeEventListener('click', close, true); document.removeEventListener('keydown', close, true); };
  setTimeout(() => { if (!menu._closing) { document.addEventListener('click', close, true); document.addEventListener('keydown', close, true); } }, 400);
}
function longPress(p, prog) {
  let t, moved;
  return {
    ontouchstart: e => { moved = false; const tt = e.touches[0]; t = setTimeout(() => { if (!moved) { p._lp = true; navigator.vibrate?.(10); showMenu(tt.clientX, tt.clientY, p, prog, () => route()); } }, 550); },
    ontouchmove: () => { moved = true; clearTimeout(t); }, ontouchend: () => clearTimeout(t),
    onclick: e => { if (p._lp) { e.preventDefault(); p._lp = false; } }};
}

// work through episodes one at a time, with a progress panel; each card updates as it finishes
// name: how each item reads on the bar and in errors (the item itself unless given, e.g. "S01E02")
// (after: the tile refresh for a finished item runs alongside the next item rather than holding it up; all of them are awaited before returning)
const BUSY_CODES = new Set();  // the cards being worked on now: a tile redrawn meanwhile keeps its pulse
// the progress panel itself (label, "3 of 9 · S01E03", a bar and Stop): shared by eachWithProgress and a download that runs on the server
function progressPanel(label, onStop) {
  const bar = h('i'), txt = h('span'), cancel = h('button', {class: 'ghost'}, 'Stop');
  cancel.onclick = () => { cancel.disabled = true; cancel.textContent = 'Stopping…'; onStop(); };
  const panel = h('div', {class: 'progress'}, h('div', {class: 'row'}, h('strong', {class: 'grow'}, label), txt, cancel), h('div', {class: 'bar'}, bar));
  $('.progress')?.remove(); document.body.append(panel);
  // the Settings save bar (style.css .savebar) sits above this card while both show: it reads --prog-h
  const lift = () => document.documentElement.style.setProperty('--prog-h', panel.isConnected ? panel.offsetHeight + 8 + 'px' : '0px');
  lift(); const lifter = new ResizeObserver(lift); lifter.observe(panel);
  return {txt, bar, cancel, end() {
    bar.style.width = '100%';
    setTimeout(() => { panel.remove(); lifter.disconnect(); if (!$('.progress')) document.documentElement.style.setProperty('--prog-h', '0px'); }, 600);
  }};
}
async function eachWithProgress(codes, label, step, after, name = k => k) {
  let stop = false;
  const {txt, bar, end} = progressPanel(label, () => { stop = true; });
  const results = [], pending = [];
  for (let i = 0; i < codes.length && !stop; i++) {
    txt.textContent = `${i + 1} of ${codes.length} · ${name(codes[i])}`;
    bar.style.width = (i / codes.length * 100) + '%';
    const tileOf = () => document.querySelector(`.ep[data-code="${CSS.escape(codes[i])}"]`);  // the card being worked on pulses
    BUSY_CODES.add(codes[i]); tileOf()?.classList.add('busy');
    try { results.push(await step(codes[i])); } catch (e) { results.push({error: `${name(codes[i])}: ${e.message}`}); }
    BUSY_CODES.delete(codes[i]); tileOf()?.classList.remove('busy');
    // the tile and counts catch up while the next card is already being worked on; a failed refresh never stops the run
    if (after) pending.push(Promise.resolve().then(() => after(codes[i])).catch(() => {}));
  }
  await Promise.all(pending);
  end();
  return {results, stopped: stop};
}
// Download images and Save cards run on the server (pulljob.py), so it carries on while the page is hidden. Follow a job: show its progress, refresh each
// finished episode's tile, and when it ends return {results, stopped}. Works the same for a job just started and one found when the page opens.
let PULL_FOLLOWED = false;  // a page is already showing the server's download (opening another season builds a new page: it must not show it twice)
async function followPull(job, label, resumed = false) {
  PULL_FOLLOWED = true;
  const {txt, bar, end} = progressPanel(label || job.label, () => { api('/api/pull/stop', {method: 'POST'}).catch(() => {}); });
  let seen = resumed ? job.count : 0, st = job, wake = null;  // resumed: what finished while the page was away is reloaded once by the caller
  const poke = () => wake?.();
  document.addEventListener('visibilitychange', poke);  // back in front: ask now rather than wait for the timer
  // The server finishes many episodes between two polls (a picture already on disk takes no time), so the finished ones are queued and shown one
  // at a time, each with its own count, name and tile update: the bar moves smoothly and no episode is skipped.
  const queue = []; let shown = resumed ? job.count : 0, ticking = false;
  let busyCode = null;  // the episode being worked on has the pulsing border (.ep.busy); a redrawn tile keeps it through BUSY_CODES
  const setBusy = code => {
    if (code === busyCode) return;
    if (busyCode) { BUSY_CODES.delete(busyCode); document.querySelector(`.ep[data-code="${CSS.escape(busyCode)}"]`)?.classList.remove('busy'); }
    busyCode = code;
    if (code) { BUSY_CODES.add(code); document.querySelector(`.ep[data-code="${CSS.escape(code)}"]`)?.classList.add('busy'); }
  };
  const paint = (code) => {
    setBusy(queue.length ? queue[0][2] : st.running ? st.current : null);
    txt.textContent = code ? `${shown} of ${st.total} · ${code}` : st.running && st.current && shown < st.total ? `${shown + 1} of ${st.total} · ${st.current}` : `${shown} of ${st.total}`;
    bar.style.width = (shown / st.total * 100) + '%';
  };
  const drain = async () => {
    if (ticking) return;
    ticking = true;
    while (queue.length) {
      const [jsid, sn, code] = queue.shift();
      shown++; liveUpdate(jsid, sn, code); refreshCounts(jsid); paint(code);
      await new Promise(r => setTimeout(r, Math.max(30, Math.min(200, 1500 / (queue.length + 1)))));  // a long backlog still clears in about 1.5 s
    }
    ticking = false; paint();
  };
  const apply = () => { for (const it of st.done || []) { seen++; queue.push(it); } drain(); if (!queue.length && !ticking) paint(); };
  if (resumed) paint(); else apply();
  while (st.running) {
    await new Promise(r => { wake = r; setTimeout(r, 1000); });
    wake = null;
    try { const r = (await api(`/api/pull?since=${seen}`)).job; if (r) { st = r; apply(); } else break; } catch {}  // no answer (a phone waking up): ask again
  }
  while (queue.length || ticking) await new Promise(r => setTimeout(r, 50));  // let the last finished episodes be shown before the result
  document.removeEventListener('visibilitychange', poke);
  setBusy(null);
  PULL_FOLLOWED = false;
  end();
  return {results: st.results || [], stopped: !!st.stopped, id: st.id, plex: st.plex || []};
}
// the toast after a save job: from the results of the cards it got to (a card left alone, nothing reachable or changed since the preview, isn't a saved card)
function saveSummary(results, plex, total, stopped, extra = '') {
  const wrote = r => (r.saved || []).some(x => x.places > 0), errs = [];
  results.forEach(r => errs.push(...(r.error ? [r.error] : r.errors || [])));
  return `Saved ${results.filter(wrote).length} of ${plural(total, 'card')}${stopped ? ' (stopped)' : ''}.${extra} ${[...new Set(errs)].slice(0, 12).join(' ')}\n${[...new Set(plex)].join('\n')}`;
}
