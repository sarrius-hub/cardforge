// Guided tour: offered once, right after Finish setup (setup.js), and started again from Settings → Guided tour. It opens the main pages
// one by one, dims the rest and outlines one section with a short caption (Next / Back / Exit tour, Escape leaves). It changes nothing:
// the only things it does are open pages and, on a show's page, switch between its Cards and Settings tabs. Page scrolling is off while it runs.
// A step that needs a show uses the first show on the Shows page; with no shows yet those steps are left out, and so is Ready for cards when
// that list is empty.
const TOUR_STEPS = [
  {hash: '#/', wait: '.grid .poster', target: '.grid .poster', title: 'Your shows',
   text: 'Each tile is a show from Sonarr, with how many of its cards are made. Search or filter above the tiles, then select a show to open it.', needs: 'shows'},
  {hash: '#/', wait: '.ready:not(.hidden)', target: '.ready', title: 'Ready for cards',
   text: 'Episodes that have downloaded but don’t have a card yet. Select one to open its season.', needs: 'ready'},
  {hash: '#/show', wait: '.actions', target: '.actions', tab: 'cards', title: 'Download and save',
   text: 'Download images finds a picture for each episode and draws the cards. Save cards shows a preview first, then saves them where your media server reads them.', needs: 'shows'},
  {hash: '#/show', wait: '.eps .ep', target: '.eps .ep', tab: 'cards', title: 'The cards',
   text: 'Each episode gets a card. Select one to change its picture, fix its title or move the picture around.', needs: 'shows'},
  {hash: '#/show', wait: '.tplbar', target: '.tplbar', tab: 'settings', title: 'Templates',
   text: 'Each show has a main template. Add template brings in more, from Design, a Photoshop file (PSD) or a template zip, for a season or for single episodes.', needs: 'shows'},
  {hash: '#/posters', wait: '.ptabs', target: '.toolbar', title: 'Posters',
   text: 'Show, season, movie and collection posters. Pick a show, choose the art and title, then Save poster to save it and send it to your media server.'},
  {hash: '#/design', wait: '.toolbar.dz', target: '.toolbar.dz', title: 'Design',
   text: 'Your templates for cards and posters, and the fonts they use. Start from the Default template or import your own.'},
  {hash: '#/settings', wait: '.setnav', target: '.setnav', fallback: '.setnav-list', title: 'Settings',
   text: 'Connections, folders and the rest of setup live here, along with Automation, Notifications and Plugins. You can change any of it at any time. To see this tour again, open Settings → Guided tour.'},
];
let TOUR = null;

function tourWait(sel, ms = 6000) {
  return new Promise(res => { const t0 = Date.now(); const tick = () => { const e = sel && document.querySelector(sel); if (!sel || e) return res(e); if (Date.now() - t0 > ms) return res(null); setTimeout(tick, 80); }; tick(); });
}
// the question after Finish setup
async function tourOffer() {
  await tourWait('#view .grid, #view .pagehead', 8000);
  modal(h('h2', {style: {marginTop: 0}}, 'Setup finished'),
    h('p', {}, 'Want a quick look around? The tour opens each main page and points out what it is for. It takes about a minute. You can run it again later from Settings → Guided tour.'),
    h('div', {class: 'row wrap sheetfoot'}, h('button', {class: 'ghost', onclick: closeModal}, 'Skip'), h('span', {class: 'grow'}),
      h('button', {class: 'primary', onclick: () => { closeModal(); tourStart(); }}, 'Take the tour', icon('next'))));
}
async function tourStart() {
  if (TOUR) return;
  if (document.body.classList.contains('setup-mode')) return;
  if (!/^#?\/?$/.test(location.hash)) { location.hash = '#/'; }
  await tourWait('#view .grid .poster, #view .grid p, #view .grid .stack', 8000);
  const first = document.querySelector('#view .grid a.poster');
  const have = {shows: !!first, ready: !!document.querySelector('#view .ready:not(.hidden)')};
  const steps = TOUR_STEPS.filter(s => !s.needs || have[s.needs]).map(s => ({...s, hash: s.hash === '#/show' ? first.getAttribute('href') : s.hash}));
  const ring = h('div', {class: 'tour-ring off'}), pop = h('div', {class: 'tour-pop', role: 'dialog', 'aria-label': 'Guided tour', 'aria-live': 'polite'}), block = h('div', {class: 'tour-block'});
  document.body.append(block, ring, pop);
  const T = TOUR = {i: 0, steps, ring, pop, block};
  // no page scrolling while the tour runs: touch, wheel and keys are stopped everywhere (the caption too: it can't scroll, so a drag on it
  // would scroll the page under it), and if the page is moved anyway (iOS Safari, its toolbars) it is put back at once
  T.stop = e => { if (e.cancelable) e.preventDefault(); };
  T.hold = () => { if (!T.busy && Math.abs(scrollY - T.y) > 1) scrollTo({top: T.y, behavior: 'instant'}); else tourPlace(); };
  T.keys = e => { if ([' ', 'PageDown', 'PageUp', 'Home', 'End', 'ArrowUp', 'ArrowDown'].includes(e.key)) e.preventDefault(); else if (e.key === 'Escape') tourStop(); else if (e.key === 'ArrowRight') tourGo(1); else if (e.key === 'ArrowLeft') tourGo(-1); };
  addEventListener('wheel', T.stop, {passive: false}); addEventListener('touchmove', T.stop, {passive: false}); addEventListener('keydown', T.keys);
  T.y = scrollY;
  addEventListener('resize', tourPlace); addEventListener('scroll', T.hold, true);
  T.ro = new ResizeObserver(() => { if (TOUR === T && !T.busy) tourPlace(); }); T.ro.observe(document.body);  // the page changing size under the outline (pictures arriving): the outline follows
  document.documentElement.classList.add('touring'); document.body.classList.add('touring');
  await tourShow(0);
}
function tourStop() {
  const T = TOUR; if (!T) return; TOUR = null;
  removeEventListener('wheel', T.stop); removeEventListener('touchmove', T.stop); removeEventListener('keydown', T.keys);
  removeEventListener('resize', tourPlace); removeEventListener('scroll', T.hold, true); T.ro.disconnect();
  T.ring.remove(); T.pop.remove(); T.block.remove(); document.documentElement.classList.remove('touring'); document.body.classList.remove('touring');
  location.hash = '#/';
}
function tourGo(d) { const T = TOUR; if (!T || T.busy) return; const n = T.i + d; if (n < 0) return; if (n >= T.steps.length) return tourStop(); tourShow(n); }
async function tourShow(i) {
  const T = TOUR; T.busy = true; T.i = i; const s = T.steps[i];
  T.ring.classList.add('off');
  if (location.hash !== s.hash) { location.hash = s.hash; await new Promise(r => setTimeout(r, 60)); }
  await tourWait(s.wait);
  if (s.tab) { const b = document.getElementById('showtab-' + s.tab); if (b && b.getAttribute('aria-selected') !== 'true') b.click(); await new Promise(r => setTimeout(r, 50)); }
  if (TOUR !== T) return;
  const bar = document.querySelector('.topbar'), nav = document.querySelector('.bottomnav');
  const navH = nav && getComputedStyle(nav).display !== 'none' ? nav.offsetHeight : 0, topH = bar ? bar.offsetHeight : 0;
  let sel = s.target, el = document.querySelector(sel);
  if (el && s.fallback && el.getBoundingClientRect().height > innerHeight - navH - topH - 40) { sel = s.fallback; el = document.querySelector(sel); }  // too tall to show whole: the part that fits
  if (el) { scrollTo({top: Math.max(0, el.getBoundingClientRect().top + scrollY - topH - 24), behavior: 'instant'}); await new Promise(r => setTimeout(r, 60)); }
  T.y = scrollY;
  const last = i === T.steps.length - 1;
  const back = h('button', {class: 'ghost', onclick: () => tourGo(-1)}, 'Back'); back.disabled = i === 0;
  const next = h('button', {class: 'primary', onclick: () => tourGo(1)}, last ? 'Done' : 'Next');
  const dots = h('div', {class: 'tour-dots', 'aria-hidden': 'true'}, T.steps.map((_, k) => h('i', {class: k === i ? 'on' : k < i ? 'seen' : ''})));
  T.pop.replaceChildren(h('div', {class: 'tour-count'}, `Step ${i + 1} of ${T.steps.length}`), dots, h('h3', {}, s.title), h('p', {}, s.text),
    h('div', {class: 'tour-btns'}, h('button', {class: 'ghost', onclick: () => tourStop()}, 'Exit tour'), h('span', {class: 'grow'}), back, next));
  T.sel = sel; T.busy = false; tourPlace(); next.focus({preventScroll: true});
}
// the outline is the item's own box (and corner radius) plus a small margin; the caption sits below it, above it, beside it, or over the page when there is no room
function tourPlace() {
  const T = TOUR; if (!T) return; const el = document.querySelector(T.sel), pop = T.pop, ring = T.ring;
  const pad = 6, vw = innerWidth, nav = document.querySelector('.bottomnav'), navH = nav && getComputedStyle(nav).display !== 'none' ? nav.offsetHeight : 0, vh = innerHeight - navH;
  const phone = vw < 700; pop.style.width = phone ? Math.min(vw - 16, 400) + 'px' : '340px';
  const ph = pop.offsetHeight, pw = pop.offsetWidth;
  if (!el) { ring.classList.add('off'); pop.style.left = (vw - pw) / 2 + 'px'; pop.style.top = Math.max(8, (vh - ph) / 2) + 'px'; return; }
  const r = el.getBoundingClientRect(), x = r.left - pad, y = r.top - pad, w = r.width + pad * 2, hh = r.height + pad * 2;
  const rad = parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0;
  Object.assign(ring.style, {left: x + 'px', top: y + 'px', width: w + 'px', height: hh + 'px', borderRadius: (rad + pad) + 'px'}); ring.classList.remove('off');
  const below = vh - (y + hh), above = y;
  let left = phone ? (vw - pw) / 2 : Math.min(Math.max(12, x), vw - pw - 12), top;
  if (below >= ph + 16) top = y + hh + 12; else if (above >= ph + 16) top = y - ph - 12;
  else if (!phone && vw - (x + w) >= pw + 16) { left = x + w + 12; top = Math.min(Math.max(12, y), vh - ph - 12); }
  else if (!phone && x >= pw + 16) { left = x - pw - 12; top = Math.min(Math.max(12, y), vh - ph - 12); }
  else top = phone ? (above > below ? 8 : vh - ph - 8) : vh - ph - 16;
  pop.style.left = left + 'px'; pop.style.top = Math.max(8, top) + 'px';
}
