// ============================================================== templates
// Design: Card templates, Poster templates and Fonts as three links (so a switch goes through hashchange and its unsaved-changes
// question, and Back steps through them). The open one is drawn as soon as its own data arrives; the Fonts "N missing" warning fills in later,
// since /api/fonts is the slow one (the NAS) and is only asked for when it is open or its "N missing" count is wanted
const DESIGN_TABS = [['cards', 'Card'], ['posters', 'Poster'], ['fonts', 'Fonts']];
// a slow action must not draw over a page he has since left: it redraws only while Design is still open
const redrawDesign = () => { if (location.hash.startsWith('#/design')) return route(); };
function fontsAreChecked() { try { return localStorage.getItem('cf.fontsChecked') === '1'; } catch { return false; } }
// the small dot on Design in both nav bars: fonts still missing (only once Find missing fonts has run on this device).
// It goes by what the last fonts reading found, so no extra request is made; any redraw that finds none clears it
function designNavDot(n = S.fontsMissing) {
  S.fontsMissing = n || 0;
  $$('[data-nav="design"]').forEach(a => {
    a.querySelector('.navdot')?.remove();
    if (S.fontsMissing) { a.append(h('span', {class: 'navdot s-warn', 'aria-hidden': 'true'})); a.setAttribute('aria-label', 'Design, fonts missing'); }
    else a.removeAttribute('aria-label'); });
}
// A font picker's option text: the font's name (file name without .ttf/.otf/.ttc), then " — " and the show it is tied to: the first card
// template known to use it (/api/fonts `show`, the same one Design → Fonts draws its preview with). No show known: the name alone.
function fontWithShow(fonts, name) {
  const f = (fonts.files || []).find(x => x.replace(/\.(ttf|otf|ttc)$/i, '') === name);
  const show = f && fonts.show?.[f];
  return show ? name + ' — ' + show : name;
}

// what a reading of /api/fonts means for the "N missing" count and the nav dot. "Missing" shows only after Find missing fonts has run on
// this device, and the flag is dropped once none are missing. Returns whether the count is shown
function noteFontsMissing(f) {
  let checked = fontsAreChecked();
  if (checked && !f.missing.length) { checked = false; try { localStorage.removeItem('cf.fontsChecked'); } catch {} }
  (S.designCounts || (S.designCounts = {})).fonts = checked ? f.missing.length : 0; designNavDot(checked ? f.missing.length : 0); return checked;
}
async function designPage(which = 'cards') {
  const v = $('#view'), hash = location.hash;
  const seq = S.designSeq = (S.designSeq || 0) + 1;
  // a redraw of the segment that is already open (after Rename, Delete...) keeps the old body on screen until the new data is here
  const old = S.designFrom === which ? v.querySelector(':scope > .designbody') : null, y = window.scrollY;
  const live = () => seq === S.designSeq && (tabs.isConnected || !!old?.isConnected);
  const counts = S.designCounts || (S.designCounts = {}), subs = {};
  const allTabs = [...DESIGN_TABS, ...CFPlugins.designTabs().map(t => [t.key, t.title, t.plugin])];
  const tabs = h('div', {class: 'chips ptabs', style: '--tabs:' + allTabs.length}, allTabs.map(([k, l, plug]) => { subs[k] = h('span', {class: 'tabcount'});
    return h('a', {class: 'chip' + (k === which ? ' on' : ''), href: '#/design/' + k, 'aria-current': k === which ? 'page' : null}, h('span', {}, l, plug ? pluginTag(plug) : null), subs[k]); }));
  const setCount = (k, text, warn) => { subs[k].textContent = text || ''; subs[k].classList.toggle('warntext', !!warn); };
  if (counts.fonts && fontsAreChecked()) setCount('fonts', counts.fonts + ' missing', true);
  const body = h('div', {class: 'designbody dz'}, pageSpinner());
  const acts = h('div', {class: 'dzacts'});  // the open list's buttons (New Template, Import, Upload fonts...), beside the switch
  const put = el => { acts.replaceChildren(...(el.acts || [])); body.replaceChildren(el); };
  const frame = [h('div', {class: 'pagehead dz'}, h('h1', {}, 'Design')), h('div', {class: 'toolbar dz'}, tabs, acts), body];
  if (!old) v.replaceChildren(...frame);
  const show = () => { if (old) { v.replaceChildren(...frame); window.scrollTo(0, y); } };
  // the Fonts "N missing" warning arrives on its own; a failure just leaves it off
  const got = {};
  const fetch_ = (k, url, fallback) => got[k] || (got[k] = api(url).catch(e => fallback === undefined ? Promise.reject(e) : fallback));
  const noteFonts = f => { if (!f) return;
    // a slow reading from an earlier call must not overwrite the count or the dot of a newer one
    if (seq !== S.designSeq) return fontsAreChecked();
    const checked = noteFontsMissing(f);
    if (live()) setCount('fonts', counts.fonts ? counts.fonts + ' missing' : '', !!counts.fonts); return checked; };
  if (which !== 'fonts' && fontsAreChecked()) fetch_('fonts', '/api/fonts', null).then(noteFonts);
  if (which === 'cards') {
    const list = await fetch_('cards', '/api/recipes'); if (!live()) return;
    put(cardTemplatesPanel(list)); show();
  } else if (which === 'posters') {
    const plist = await fetch_('posters', '/api/poster-templates', []); if (!live()) return;
    put(posterTemplatesPanel(plist)); show();
  } else if (which.startsWith('x_')) {  // a tab a plugin added (plugins.js)
    const t = CFPlugins.designTabs().find(x => x.key === which);
    const el = t ? await t.render() : h('p', {class: 'muted'}, 'This tab is not available. Its plugin may be switched off.'); if (!live()) return;
    put(el); show();
  } else {
    const fonts = await fetch_('fonts', '/api/fonts'); if (!live()) return; const checked = noteFonts(fonts);
    put(fontsPanel(fonts, checked)); show();
  }
  if (hash === location.hash && S.designFrom !== which) window.scrollTo(0, 0);
  S.designFrom = which;
}
// Design → Templates: a small picture and a "Used by" line for each template. The pictures are drawn by the server one at a time
// on a slow NAS. Every picture is fetched once into PICS (kept for the life of the page: a redraw, another tab or a scroll never asks
// again), in list order two at a time with the rows on screen first, whether or not they have been scrolled to, so nothing waits to be
// scrolled into view. A row shows the picture it already has at once; when the key says the template changed, the old one stays
// dimmed until the new one is here. kind is 'cards' or 'posters' (Design -> Fonts uses the same for its 'fonts' previews).
const PICS = new Map();  // 'kind\nname' -> {key, blob, url}: key '' = shown but fetched again next time (the server said no-store)
const picId = (kind, name) => kind + '\n' + name;
const picUrl = {cards: n => `/api/recipes/${encodeURIComponent(n)}/thumb.jpg`, posters: n => `/api/poster-templates/${encodeURIComponent(n)}/thumb.jpg`,
  fonts: n => `/api/fonts/preview.png?font=${encodeURIComponent(n)}`};  // Design -> Fonts: the sample title drawn in each font
const picAddr = (urlFor, name, key) => urlFor(name) + (urlFor(name).includes('?') ? '&' : '?') + 'v=' + encodeURIComponent(key);
async function picFetch(url) {  // -> {blob, keep} or null when there is no picture
  try { const r = await fetch(url); if (!r.ok) return null; const blob = await r.blob(); return blob.size ? {blob, keep: !/no-store/.test(r.headers.get('Cache-Control') || '')} : null; }
  catch { return null; }
}
const PICLATEST = new Map(), picSeq = {n: 0};  // 'kind\nname' -> {key, seq}: the newest key known; a slower, older fetch is not kept
const picNewest = (kind, name, key, seq) => { const id = picId(kind, name), l = PICLATEST.get(id); if (!l || (seq ?? Infinity) >= l.seq) PICLATEST.set(id, {key, seq: seq ?? ++picSeq.n}); };
function picStore(kind, name, key, res) {  // keeps a fetched picture (null when a newer key is known); the one it replaces is let go a little later (a row may still show it)
  const id = picId(kind, name), old = PICS.get(id), l = PICLATEST.get(id);
  if (l && l.key !== key) return null;
  const e = {key: res.keep ? key : '', blob: res.blob, url: URL.createObjectURL(res.blob)};
  PICS.set(id, e); if (old) setTimeout(() => URL.revokeObjectURL(old.url), 3000);
  return e;
}
const picDrop = (kind, name) => { PICLATEST.delete(picId(kind, name)); const e = PICS.get(picId(kind, name)); if (e) { PICS.delete(picId(kind, name)); setTimeout(() => URL.revokeObjectURL(e.url), 3000); } };
const picMove = (kind, from, to) => { PICLATEST.delete(picId(kind, from)); PICLATEST.delete(picId(kind, to)); const e = PICS.get(picId(kind, from)); if (!e) return; picDrop(kind, to); PICS.set(picId(kind, to), e); PICS.delete(picId(kind, from)); };
const picCopy = (kind, from, to) => { PICLATEST.delete(picId(kind, to)); const e = PICS.get(picId(kind, from)); if (!e) return; picDrop(kind, to); PICS.set(picId(kind, to), {key: e.key, blob: e.blob, url: URL.createObjectURL(e.blob)}); };
// A template was saved: its new key is asked for and its new picture fetched, and a row of the open list swaps to it (the old one
// stays dimmed until then). Without an open list (the poster editor is its own page) the picture is just kept for when it opens
async function picRefresh(kind, name) {
  let key; try { key = (await api('/api/templates/thumbkeys'))[kind]?.[name]; } catch { return; }
  if (!key) return;
  const have = PICS.get(picId(kind, name)), ses = S.tplThumbs, rows = ses && !ses.dead && ses.kind === kind ? [...ses.rows.values()].filter(r => r.name === name) : [];
  PICLATEST.set(picId(kind, name), {key, seq: ++picSeq.n});
  if (have && have.key === key) return;
  if (ses && !ses.dead) ses.pending = ses.pending.filter(r => r.name !== name || ses.kind !== kind);  // a queued older fetch of it is not needed
  for (const r of rows) r.img?.classList.add('stale');
  const res = await picFetch(picAddr(picUrl[kind], name, key));
  if (!res) { for (const r of rows) r.img?.classList.remove('stale'); return; }
  const e = picStore(kind, name, key, res);
  if (!e) return;  // a newer save came in while this one was loading: that one shows
  for (const r of rows) { r.key = key; if (r.box.isConnected) picShow(r, e.url); }
}
function picShow(r, url, instant) {  // r: a row {box, img}
  if (!r.img) { r.img = h('img', {alt: '', decoding: 'async'}); r.box.append(r.img); if (instant) r.img.classList.add('in'); }
  r.img.classList.remove('stale');
  if (r.img.getAttribute('src') !== url) {
    r.img.onload = () => { r.img.onload = null; requestAnimationFrame(() => r.img?.classList.add('in')); };
    r.img.src = url;
  }
}
// the pictures of one list: urlFor(name) is a picture's address and keysP a promise of {name: key}. Returns the session, whose
// row(name, onfail) makes a box
function picLoader(kind, urlFor, keysP) {
  S.tplThumbs?.stop();
  const seq = S.designSeq, t0 = ++picSeq.n, ses = {kind, rows: new Map(), vis: new Set(), pending: [], active: 0, keys: null, shown: false, dead: false};
  S.tplThumbs = ses;
  ses.stop = () => { ses.dead = true; ses.pending.length = 0; ses.obs?.disconnect(); if (S.tplThumbs === ses) S.tplThumbs = null; };
  const live = () => !ses.dead && seq === S.designSeq;
  const pump = () => {
    const first = ses.rows.keys().next().value;  // the list was taken off the page (another tab or page): stop
    if (!live() || (ses.shown && first && !first.isConnected)) return ses.stop();
    if (!ses.keys || !ses.shown) return;
    while (ses.active < 2 && ses.pending.length) {
      let i = ses.pending.findIndex(r => ses.vis.has(r.box));  // the rows on screen first, then the list in order
      const r = ses.pending.splice(i < 0 ? 0 : i, 1)[0];
      if (!r.box.isConnected) continue;
      ses.active++;
      picFetch(picAddr(urlFor, r.name, r.key)).then(res => {
        ses.active--;
        if (res) { const e = picStore(kind, r.name, r.key, res); if (e) { r.failed = false; if (r.box.isConnected) picShow(r, e.url); } }
        else { r.img?.classList.remove('stale'); r.failed = true; r.onfail?.(r); }
        pump(); });
    }
  };
  if ('IntersectionObserver' in window) ses.obs = new IntersectionObserver(es => {
    ses.shown = true;
    for (const e of es) { if (e.isIntersecting) ses.vis.add(e.target); else ses.vis.delete(e.target); }
    pump(); }, {rootMargin: '200px'});
  else setTimeout(() => { ses.shown = true; pump(); }, 0);
  // keys first; nothing is fetched before they are here. a failure leaves the pictures as they were
  Promise.resolve(keysP).then(k => k || {}, () => ({})).then(k => {
    if (!live()) return;
    ses.keys = k;
    for (const id of [...PICS.keys()]) if (id.startsWith(kind + '\n') && Object.keys(k).length && !(id.slice(kind.length + 1) in k)) { const e = PICS.get(id); PICS.delete(id); setTimeout(() => URL.revokeObjectURL(e.url), 3000); }  // a template that no longer exists
    const newer = name => { const l = PICLATEST.get(picId(kind, name)); return l && l.seq > t0 ? l.key : k[name]; };  // a save since the keys were asked for
    for (const name of Object.keys(k)) { const key = newer(name); if (key) picNewest(kind, name, key, t0); }
    const rows = [...ses.rows.values()].sort((a, b) => a.box.compareDocumentPosition(b.box) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1);
    for (const r of rows) {
      r.key = newer(r.name); if (!r.key) continue;  // no key: its file can't be read, so the placeholder stays
      const have = PICS.get(picId(kind, r.name));
      if (have && have.key === r.key) continue;  // already here and current: nothing to ask
      r.img?.classList.add('stale'); ses.pending.push(r);
    }
    pump(); });
  // for one template: its picture box. A picture already held is on the row before the page is first drawn
  ses.row = (name, onfail) => {
    const r = {name, box: h('span', {class: 'tplpic ' + kind}), img: null, key: null, onfail};
    ses.rows.set(r.box, r);
    const have = PICS.get(picId(kind, name)); if (have) picShow(r, have.url, true);
    if (ses.obs) ses.obs.observe(r.box);
    return r;
  };
  return ses;
}
function tplThumbs(kind) {
  const ses = picLoader(kind, picUrl[kind], api('/api/templates/thumbkeys').then(k => k[kind] || {}, () => ({})));
  const word = kind === 'cards' ? 'show' : 'poster';
  const usage = api('/api/templates/usage').then(u => u[kind] || {}, () => null);
  const row = ses.row;
  const needs = CFPlugins.templateUse(true);
  ses.row = name => {  // the picture box and the "Used by" line (empty until the counts come, with its height kept), then "Uses the <name> plugin" for a template a plugin draws
    const box = row(name).box, used = h('span', {class: 'tplused muted small'}), plug = h('span', {class: 'tplplug small'});
    usage.then(u => { if (!u || ses.dead || !used.isConnected) return;
      const n = u[name]; used.textContent = n ? `Used by ${plural(n, word)}` : 'Not used'; });
    needs.then(u => { const b = CFPlugins.badge((u[kind] || {})[name], false); if (b) plug.replaceChildren(b); });
    return [box, used, plug];
  };
  return ses;
}
// a template whose plugin is off or not installed: the row's menu gets a way to Settings -> Plugins (a list row is one button, so the badge in it has no link)
const plugFix = (kind, name) => { const u = CFPlugins.useNow(kind, name); return u && u.state !== 'on' ? ['Open Settings → Plugins', () => { location.hash = '#/settings/plugins'; }] : null; };
function cardTemplatesPanel(list) {
  const importBtn = h('button', {class: 'primary', onclick: async () => {
    const f = await pickPsdOrZip(); if (!f) return;
    let name = '';  // a PSD is named here; a template zip has its own name (the server asks for another only when it is taken)
    if (!isZipFile(f)) { name = await askText('Name for this template:', f.name.replace(/\.psd$/i, ''), {ok: 'Import'}); if (!name) return; }
    const on = await askPsdLayers(f); if (on === null) return;  // the layers a PSD has switched off: which to import
    const done = busy(importBtn, 'Importing…');
    try { const r = await postTemplateImport('/api/recipes/import', f, name, 'template', on); if (!r) { done(); return; }
      if (r.bundle) { toastOk(bundleSummary(r.bundle, 'card template'), 12000); await redrawDesign(); return; }
      toastOk(`Imported “${r.name}”\n` + r.notes.join('\n'), 8000); await redrawDesign(); await offerFontUpload(r.missing_fonts); offerTemplateResave(r.name); }
    catch (e) { toastError(e.message); done(); }
  }}, icon('upload'), 'Import');
  const exportBtn = h('button', {onclick: () => exportAllTemplates('/api/recipes/export-all', 'card templates')}, icon('download'), 'Export all');
  const newBtn = h('button', {onclick: async () => { const r = await newFromDefault(''); if (r) { await redrawDesign(); adjust(r.name, redrawDesign); } }}, icon('plus'), 'New Template');
  const thumbs = tplThumbs('cards');
  const itemsFor = n => [
        ['Adjust', () => adjust(n)],
        plugFix('cards', n),
        ['Download template', () => downloadTemplate(`/api/recipes/${encodeURIComponent(n)}/download`)],
        ['Duplicate', async () => { const nn = await askText('Name for the copy:', n + ' copy', {ok: 'Duplicate'}); if (!nn) return;
          try { await api(`/api/recipes/${encodeURIComponent(n)}/copy`, {method: 'POST', json: {name: nn}}); picCopy('cards', n, nn); toastOk(`Duplicated as “${nn}”`); redrawDesign(); } catch (e) { toastError(e.message); } }],
        n === 'Default' ? null : ['Rename', async () => { const nn = await askText('New name:', n, {ok: 'Rename'}); if (!nn || nn === n) return;
          try { await api(`/api/recipes/${encodeURIComponent(n)}/rename`, {method: 'POST', json: {name: nn}}); picMove('cards', n, nn); redrawDesign(); } catch (e) { toastError(e.message); } }],
        n === 'Default' ? null : ['Delete', async () => { if (!await ask(`Delete template “${n}”?`, {ok: 'Delete', danger: true})) return; await api('/api/recipes/' + encodeURIComponent(n), {method: 'DELETE'}); picDrop('cards', n); redrawDesign(); }, 'danger'],
  ].filter(Boolean);
  return tplSection({kind: 'cards', title: 'Title Card Templates', count: list.length, actions: [newBtn, importBtn, ...(list.some(n => n !== 'Default') ? [exportBtn] : [])],
      intro: 'Card designs made from PSDs or imported from a template zip. Pick one on each show’s page, or import one there.', names: list,
      pin: 'Default',
      rows: list.map(n => { const [pic, used, plug] = thumbs.row(n); return h('li', {},
      h('button', {class: 'grow name', title: 'Adjust', onclick: () => tapRow('cards', n, () => adjust(n))}, pic, h('span', {class: 'tplmeta'}, h('span', {class: 'tplnm'}, n), used, plug)),
      h('button', {class: 'ghost more', 'aria-label': `Options for ${n}`, onclick: e => popMenu(e.currentTarget, n, itemsFor(n))}, icon('dots'))); }), items: itemsFor, thumbs});
}

// Download template (both kinds): asks first whether the zip should carry the font files too (they may be licensed fonts)
async function downloadTemplate(url) {
  const pick = await askChoice('Include the fonts?\nSome fonts are licensed commercial fonts. If you include them, you are responsible for sharing them only where their licence allows.', [
    {value: 'none', label: 'Template only', hint: 'The template, its pictures and a list of the fonts it needs.'},
    {value: 'fonts', label: 'Include fonts', hint: 'Also puts the font files in a fonts folder in the zip.'}], {ok: 'Download'});
  if (pick) downloadFile(url + (pick === 'fonts' ? '?fonts=1' : ''));
}

// Export all (card templates, poster templates): one zip with a template zip for each; Import takes it back. Asks about fonts like Download template
async function exportAllTemplates(url, what) {
  const pick = await askChoice(`Export all ${what}?\nYou get one zip with a template zip for each. Import it on Design to add them again; a template whose name is already used is left as it is.\nSome fonts are licensed commercial fonts. If you include them, you are responsible for sharing them only where their licence allows.`, [
    {value: 'none', label: 'Templates only', hint: 'Each template, its pictures and a list of the fonts it needs.'},
    {value: 'fonts', label: 'Include fonts', hint: 'Also puts the font files in each template’s zip.'}], {ok: 'Export'});
  if (pick) downloadFile(url + (pick === 'fonts' ? '?fonts=1' : ''));
}
// what an Import of an Export all zip did (the server answers `bundle`)
function bundleSummary(b, what) {
  const lines = [];
  if (b.imported.length) lines.push(`Imported ${plural(b.imported.length, what)}: ${b.imported.join(', ')}`);
  if (b.skipped.length) lines.push(`Left as they are (name already used): ${b.skipped.join(', ')}`);
  if (b.failed.length) lines.push(`Not imported:\n${b.failed.join('\n')}`);
  return lines.join('\n') || 'Nothing in that zip.';
}

// more than 10 rows: sorted A to Z (ignoring case) under small letter headings; names that don't start with a letter go under #.
// pin is a name (the Default card template) that goes first of all, above the headings and with none of its own
function groupAZ(rows, names, pin) {
  let top = []; const many = rows.length > 10;
  if (pin && names && names.length === rows.length) {
    const i = names.indexOf(pin);
    if (i >= 0) { top = [rows[i]]; rows = rows.filter((_, j) => j !== i); names = names.filter((_, j) => j !== i); }
  }
  if (many && names && names.length === rows.length) {
    // one cleaned-up name (trimmed, accents taken off) is used for both the sorting and the heading, so they always agree
    const plain = n => String(n).trim().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
    const order = rows.map((el, i) => ({el, name: plain(names[i])}));
    order.sort((a, b) => a.name.localeCompare(b.name, undefined, {sensitivity: 'base'}));
    const grouped = []; let last = null, lastTag = null;
    for (const {el, name} of order) {
      const c = name.charAt(0).toUpperCase(), g = /^[A-Z]$/.test(c) ? c : '#';
      if (g !== last) { grouped.push(h('li', {class: 'tplgroup', role: 'presentation'}, h('div', {class: 'sec'}, g))); last = g; }
      if (g !== lastTag) { el.dataset.letter = g; lastTag = g; }  // the gallery shows this as a small tag instead of the heading row
      grouped.push(el);
    }
    rows = grouped;
  }
  return top.concat(rows);
}
// one list on the Design page (title cards, posters): a heading, its buttons on the right, a line about it, and the list. Each
// is the only list on its page, so it doesn't fold (the earlier saved fold, cf.templates and cf.postertemplates, is ignored)
function tplSection({title, count, actions, intro, rows, names, pin, kind, items, thumbs}) {
  rows = groupAZ(rows, names, pin);
  // iPad width (700 to 1279px): two panes. The list is on the left and the selected template's preview and buttons on the right.
  // Elsewhere the pane is hidden by the CSS (a phone keeps the list, a desktop gets the gallery of the same rows)
  const word = kind === 'cards' ? 'show' : 'poster';
  const sel = S.tplSel || (S.tplSel = {});
  const detail = h('aside', {class: 'tpldetail', 'aria-label': 'Selected template'});
  const lis = rows.filter(r => !r.classList.contains('tplgroup'));
  const pick = name => {
    if (!names.includes(name)) name = pin && names.includes(pin) ? pin : names[0];
    sel[kind] = name;
    lis.forEach((li, i) => { const on = li.querySelector('.tplnm')?.textContent === name; li.classList.toggle('sel', on); li.querySelector('button.name')?.setAttribute('aria-pressed', on ? 'true' : 'false'); });
    if (!name) { detail.replaceChildren(); return; }
    const pic = h('span', {class: 'tplpic big ' + kind});
    const show = (tries = 0) => { const e = PICS.get(picId(kind, name));
      if (e) { picShow({box: pic, img: pic.firstChild}, e.url, true); } else if (tries < 40 && detail.isConnected) setTimeout(() => sel[kind] === name && show(tries + 1), 600); };
    show();
    const used = h('div', {class: 'muted small'}, '');
    api('/api/templates/usage').then(u => { const n = (u[kind] || {})[name]; used.textContent = n ? `Used by ${plural(n, word)}` : 'Not used'; }, () => {});
    const it = lab => (items(name) || []).find(x => x[0] === lab);
    const btn = (lab, text, cls) => { const x = it(lab); return x ? h('button', {class: cls || '', onclick: () => x[1]()}, text) : null; };
    const plugRow = h('div', {class: 'tplplug small'});
    CFPlugins.templateUse().then(u => { const b = CFPlugins.badge((u[kind] || {})[name]); if (b) plugRow.replaceChildren(b); });
    detail.replaceChildren(pic, h('div', {class: 'tpldname'}, name), used, plugRow,
      h('div', {class: 'row wrap tplacts2'}, btn('Adjust', 'Adjust', 'primary'), btn('Duplicate', 'Duplicate', ''), btn('Download template', 'Download', ''), btn('Delete', 'Delete', 'danger')));
  };
  S.tplPick = (k, n) => { if (k === kind) pick(n); };
  if (TPL_PANES.matches) Promise.resolve().then(() => pick(sel[kind]));
  // no heading row: the Card / Poster / Fonts switch already names the list; its buttons are shown beside the switch (designPage)
  return Object.assign(h('div', {class: 'panel'},
    h('div', {class: 'tplpanes'}, h('ul', {class: 'list tpl tplgrid ' + kind}, rows), detail)), {acts: actions});
}
// a row of Design's Card / Poster list tapped: on an iPad-width screen it picks the template for the preview pane, elsewhere it opens it
const TPL_PANES = matchMedia('(min-width:700px) and (max-width:1279px)');
function tapRow(kind, name, open) { if (TPL_PANES.matches && S.tplPick) S.tplPick(kind, name); else open(); }

// a poster template whose Photoshop fonts CardForge doesn't have: pick an installed font to use in its place (searchable),
// or upload the font. The list of missing fonts is checked again each time, so one uploaded later clears itself
async function fixTemplateFonts(t, redraw) {
  const fonts = await api('/api/fonts');
  let missing = [...t.missing_fonts], want = missing[0], q = '';
  const chips = h('div', {class: 'row wrap'}), list = h('div', {class: 'mxlist fontpick'});
  const search = h('input', {placeholder: 'Search installed fonts', autocapitalize: 'none', spellcheck: 'false', 'aria-label': 'Search installed fonts', oninput: e => { q = e.target.value.trim().toLowerCase(); draw(); }});
  const use = async file => {
    try { const r = await api(`/api/poster-templates/${encodeURIComponent(t.name)}/font`, {method: 'POST', json: {from: want, to: file}});
      toast(`“${t.name}” now uses ${fonts.names?.[file] || file} for ${want}`); missing = r.missing_fonts;
      if (!missing.length) { closeModal(); redraw(); return; }
      want = missing[0]; draw(); } catch (e) { toastError(e.message); } };
  const draw = () => {
    chips.replaceChildren(...missing.map(m => h('button', {class: m === want ? 'primary small' : 'ghost small', onclick: () => { want = m; draw(); }}, m)));
    const hits = fonts.files.filter(f => !q || (fonts.names?.[f] || f).toLowerCase().includes(q) || f.toLowerCase().includes(q)).slice(0, 80);
    list.replaceChildren(...(hits.length ? hits.map(f => h('button', {class: 'ghost', onclick: () => use(f)}, fonts.names?.[f] || f, h('span', {class: 'muted small'}, '  ' + f)))
      : [h('p', {class: 'muted small'}, 'No installed font matches. Upload the font, then search again.')])); };
  draw();
  modal(h('div', {class: 'stack'}, h('div', {class: 'sec'}, `Fonts for “${t.name}”`),
    h('p', {class: 'muted small'}, 'The Photoshop file used a font CardForge doesn’t have. Choose which one to replace, then pick an installed font to use instead, or upload the font itself.'),
    chips, clearable(search), list,
    h('div', {class: 'row wrap sheetfoot'}, h('button', {onclick: async () => { closeModal(); await uploadFonts(); }}, icon('upload'), 'Upload fonts'), h('button', {class: 'ghost', onclick: closeModal}, 'Close'))));
  search.focus();
}
// poster templates: made from Photoshop poster PSDs (pictures such as a gradient or colour band, corner logos, the
// title's and label's styles); picked in the poster editor (its Template tab)
// Create missing posters / Make season posters automatically: for a complete design (a plugin's), which needs no picture on each poster (autoposters.py).
// Only the design is made: it shows on the Posters page and is saved there with Save poster.
async function createMissingPosters(name) {
  if (!await ask(`Make the posters “${name}” is missing? Each show that uses it gets its own poster and a poster for every season Sonarr lists, where none exists yet. Nothing is saved to your folders: open Posters and press Save poster.`, {ok: 'Make posters'})) return;
  toast('Making posters…', 3000);
  try { const r = await api(`/api/poster-templates/${encodeURIComponent(name)}/create-missing`, {method: 'POST'});
    toast(r.created ? `Made ${plural(r.created, 'poster')} for ${plural(r.shows.length, 'show')}.` : r.skipped.length ? 'No posters made.' : 'No posters are missing.', r.skipped.length ? 9000 : 5000);
    if (r.skipped.length) toastError(`Skipped ${r.skipped.length}:\n` + r.skipped.join('\n'));
  } catch (e) { toastError(e.message); } }
async function toggleAutoPosters(t) {
  const on = !t.auto_posters;
  if (on && !await ask(`Make season posters automatically with “${t.name}”? When Sonarr lists a new season for a show that uses it, that season’s poster is made here, and any poster missing now is made too. Only the design is made: nothing is saved until you press Save poster.`, {ok: 'Turn on'})) return;
  try { await api(`/api/poster-templates/${encodeURIComponent(t.name)}/auto-posters`, {method: 'POST', json: {on}});
    toast(on ? 'On: new seasons get their poster made.' : 'Off: posters are only made when you press Create missing posters.'); redrawDesign(); } catch (e) { toastError(e.message); } }
// Update posters using this template: an explicit button, since posters keep their own copy of the look until it is pressed
async function updateTemplatePosters(name, btn) {
  if (!await ask(`Apply “${name}” again to every poster that uses it? Each poster keeps its own picture and wording; its pictures, title and label look, gradient and background are replaced by the template’s.`, {ok: 'Update posters'})) return;
  const done = btn ? busy(btn, 'Updating…') : () => {};
  try { const r = await api(`/api/poster-templates/${encodeURIComponent(name)}/update-posters`, {method: 'POST'}); done();
    toast(r.updated || r.skipped.length ? `Updated ${plural(r.updated, 'poster')}.` + (r.skipped.length ? `\nSkipped ${r.skipped.length}:\n` + r.skipped.join('\n') : '') : 'No posters use this template.', r.skipped.length ? 9000 : 5000);
  } catch (e) { done(); toastError(e.message); } }

function posterTemplatesPanel(plist) {
  const imp = h('button', {class: 'primary', onclick: async () => {
    const f = await pickPsdOrZip(); if (!f) return;
    let name = '';  // a PSD is named here; a template zip has its own name (the server asks for another only when it is taken)
    if (!isZipFile(f)) {
      name = await askText('Name for this poster template:', f.name.replace(/\.psd$/i, ''), {ok: 'Import'}); if (!name) return;
      if (plist.some(t => t.name.toLowerCase() === name.trim().toLowerCase()) && !await ask(`Replace the poster template “${name}”?`, {ok: 'Replace'})) return;
    }
    const done = busy(imp, 'Importing…');
    try {
      const r = await postTemplateImport('/api/poster-templates', f, name, 'poster template');
      if (!r) { done(); return; }
      if (r.bundle) { toastOk(bundleSummary(r.bundle, 'poster template'), 12000); redrawDesign(); return; }
      const got = [r.overlays && plural(r.overlays, 'picture'), r.logos && plural(r.logos, 'network logo'), r.title && 'a title style', r.label && 'a label style'].filter(Boolean);
      toastOk(`Imported “${r.name}”${got.length ? '' : ': nothing it could use'}.` + (r.missing_fonts.length ? `\nFonts to add (Design → Fonts): ${r.missing_fonts.join(', ')}` : '') + (r.notes.length ? '\n' + r.notes.join('\n') : ''), 9000);
      redrawDesign();
      await offerFontUpload(r.missing_fonts);
    } catch (e) { done(); toastError(e.message); }
  }}, icon('upload'), 'Import');
  const newPoster = h('button', {onclick: async () => {
    const name = await askText('Name for the new poster template:', '', {ok: 'Create'}); if (!name?.trim()) return;
    try { const r = await api('/api/poster-templates/new', {method: 'POST', json: {name}}); location.hash = '#/templates/poster/' + r.key.slice(4); }
    catch (e) { toastError(e.message); } }}, icon('plus'), 'New Template');
  // a poster template opens in the poster editor on a sample poster
  const tplKey = n => btoa(String.fromCharCode(...new TextEncoder().encode(n))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  const adjustPoster = t => (location.hash = '#/templates/poster/' + tplKey(t.name));
  const thumbs = tplThumbs('posters');
  const itemsFor = t => [
        ['Adjust', () => adjustPoster(t)],
        plugFix('posters', t.name),
        ['Edit JSON', () => { S.tplTab = 'json'; adjustPoster(t); }],
        t.missing_fonts.length ? ['Choose font', () => fixTemplateFonts(t, redrawDesign)] : null,
        ['Duplicate', async () => {
          const name = await askText('Name for the copy:', t.name + ' copy', {ok: 'Duplicate'}); if (!name?.trim()) return;
          try { await api(`/api/poster-templates/${encodeURIComponent(t.name)}/duplicate`, {method: 'POST', json: {name}}); picCopy('posters', t.name, name.trim()); toast(`Made “${name.trim()}”.`); redrawDesign(); } catch (e) { toastError(e.message); } }],
        ['Rename', async () => {
          const name = await askText('New name:', t.name, {ok: 'Rename'}); if (!name?.trim() || name.trim() === t.name) return;
          try { const r = await api(`/api/poster-templates/${encodeURIComponent(t.name)}/rename`, {method: 'POST', json: {name}});
            picMove('posters', t.name, r.name); toast(`Renamed to “${r.name}”.` + (r.posters ? ` ${plural(r.posters, 'poster')} using it follow.` : '')); redrawDesign(); } catch (e) { toastError(e.message); } }],
        ['Update posters using this template', () => updateTemplatePosters(t.name)],
        t.can_create ? ['Create missing posters', () => createMissingPosters(t.name)] : null,
        t.can_create ? [t.auto_posters ? 'Stop making season posters automatically' : 'Make season posters automatically', () => toggleAutoPosters(t)] : null,
        ['Download template', () => downloadTemplate(`/api/poster-templates/${encodeURIComponent(t.name)}/download`)],
        ['Delete', async () => {
          if (!await ask(`Delete the poster template “${t.name}”? Posters that used it lose its pictures (gradient, band, network logo).`, {ok: 'Delete', danger: true})) return;
          try { await api('/api/poster-templates/' + encodeURIComponent(t.name), {method: 'DELETE'}); picDrop('posters', t.name); redrawDesign(); } catch (e) { toastError(e.message); } }, 'danger'],
  ].filter(Boolean);
  const byName = Object.fromEntries(plist.map(t => [t.name, t]));
  return tplSection({kind: 'posters', title: 'Poster Templates', count: plist.length, actions: [newPoster, imp, ...(plist.length ? [h('button', {onclick: () => exportAllTemplates('/api/poster-templates/export-all', 'poster templates')}, icon('download'), 'Export all')] : [])],
    intro: 'Made from a Photoshop poster template. Apply one in the poster editor’s Template tab.', names: plist.map(t => t.name),
    rows: plist.map(t => { const [pic, used, plug] = thumbs.row(t.name); return h('li', {},
      h('button', {class: 'grow name', title: 'Adjust', onclick: () => tapRow('posters', t.name, () => adjustPoster(t))}, pic, h('span', {class: 'tplmeta'}, h('span', {class: 'tplnm'}, t.name), used, plug,
        t.missing_fonts.length ? h('span', {class: 'small warntext'}, `Fonts to add: ${t.missing_fonts.join(', ')}`) : null)),
      h('button', {class: 'ghost more', 'aria-label': `Options for ${t.name}`, onclick: e => popMenu(e.currentTarget, t.name, itemsFor(t))}, icon('dots'))); }), items: n => itemsFor(byName[n]), thumbs});
}

// Design → Fonts:
// the fonts CardForge has, which templates use them, and the ones still missing
// fontsChecked: Find missing fonts has run on this device, so the missing box shows (the same rule as before)
// the lines under a font: what uses it. A saved poster with no title of its own is named by its code (tv-301-s10); those lines are left out
// here (the data keeps them, so Unused fonts and the Remove warning still count them)
function fontUseNames(used) {
  const named = (used || []).filter(t => !/^Poster: (tv-\d+(-s\d+)?|(movie|collection)-\d+)$/.test(t));
  return named.length || !used?.length ? named : ['saved posters'];
}
function fontUseLines(used) {
  return used?.length ? fontUseNames(used).map(t => h('div', {}, t === 'saved posters' ? 'Used by saved posters' : t)) : [h('div', {}, 'Not used by any template')];
}
function fontsPanel(fonts, fontsChecked) {
  const userFonts = fonts.files.filter(f => !fonts.builtin.includes(f));
  const missingBox = fontsChecked ? h('div', {class: 'missingfonts'},
    h('div', {class: 'sec'}, `Missing fonts · ${fonts.missing.length}`),
    h('div', {class: 'mxlist'}, fonts.missing.map(m => h('div', {class: 'mxrow'},
      h('span', {}, h('b', {}, m.font), h('span', {class: 'muted'}, ' · used by ' + m.templates.join(', ')))))),
    h('p', {class: 'muted small'}, 'Cards using these fonts get a stand-in font and aren’t saved. Upload each one, or put it in the show’s Template folder and select Find missing fonts.')) : null;
  const pics = picLoader('fonts', picUrl.fonts, fonts.preview);
  const row = f => {
    const title = fonts.names?.[f] || f;
    // a picture of a sample title in this font (drawn by the server, not the font file); if it can't be drawn the name is shown as text
    const pr = pics.row(f, r => { r.box.classList.add('nopic'); r.box.replaceChildren(h('span', {}, title)); });
    const li = h('li', {},
      h('div', {class: 'grow'}, h('div', {class: 'fonttitle'}, title), pr.box, h('div', {class: 'fontfile'}, f),
        h('div', {class: 'fontuses small muted'}, fontUseLines(fonts.used[f]))),
      h('button', {class: 'ghost iconbtn', title: `Rename ${title}`, 'aria-label': `Rename the font ${title}`,
        onclick: async () => { const stem = f.replace(/\.(ttf|otf|ttc)$/i, ''), curTitle = fonts.names?.[f] || stem;
          const v = await dialog({message: 'Rename this font', ok: 'Save', fields: [{label: 'Title', value: curTitle}, {label: 'File name', value: stem}]}); if (!v) return;
          const [tt, nn] = v.map(x => x.trim()), json = {};
          if (!nn) { toast('Give the font a file name.', 6000); return; }
          if (nn !== stem) json.name = nn;
          if (tt !== curTitle) json.title = tt;
          if (!Object.keys(json).length) return;
          try { const r = await api('/api/fonts/' + encodeURIComponent(f) + '/rename', {method: 'POST', json});
            const what = json.name && 'title' in json ? 'Title changed and renamed.' : json.name ? 'Renamed.' : 'Title changed.';
            toast(r.updated ? `${what} Updated ${plural(r.updated, 'template')}.` : what); redrawDesign(); } catch (e) { toastError(e.message); } }}, icon('pencil')),
      h('button', {class: 'ghost iconbtn trashbtn', title: `Remove ${title}`, 'aria-label': `Remove the font ${title}`,
        onclick: async () => { if (!await ask(`Remove the font ${title} (${f})?` + (fonts.used[f]?.length ? `\nIt is used by ${fontUseNames(fonts.used[f]).join(', ')}.` : ''), {ok: 'Remove', danger: true})) return; await api('/api/fonts/' + encodeURIComponent(f), {method: 'DELETE'}); redrawDesign(); }}, icon('trash')));
    return li;
  };
  // Unused fonts: lists only the uploaded fonts no card template, poster template or saved poster uses (the list's `used`). It is off by
  // itself when there are none (also after the last one is removed), and its button is then disabled
  const unusedFonts = userFonts.filter(f => !fonts.used[f]?.length);
  if (!unusedFonts.length) S.fontsUnused = false;
  const shown = S.fontsUnused ? unusedFonts : userFonts;
  const list = h('ul', {class: 'list fontlist'}, shown.length ? groupAZ(shown.map(row), shown.map(f => fonts.names?.[f] || f)) : h('li', {class: 'muted'}, 'No fonts uploaded.'));
  const unusedBtn = h('button', {class: 'unusedbtn' + (S.fontsUnused ? ' on' : ''), 'aria-pressed': S.fontsUnused ? 'true' : 'false', disabled: !unusedFonts.length,
    title: unusedFonts.length ? 'Show only the fonts no template or poster uses' : 'Every font is used', onclick: () => { S.fontsUnused = !S.fontsUnused; redrawDesign(); }}, `Unused fonts · ${unusedFonts.length}`);
  const acts = [h('button', {onclick: async e => {
      const done = busy(e.currentTarget, 'Searching…');
      try { const r = await api('/api/fonts/find-missing', {method: 'POST'});
        try { localStorage.setItem('cf.fontsChecked', '1'); } catch {}
        toast(!r.added.length && !r.missing.length ? 'Every template has its fonts.' :
          (r.added.length ? `Added: ${r.added.join(', ')}` : 'No new fonts found.') + (r.missing.length ? `\nStill missing: ${r.missing.join(', ')}` : '') +
          (r.shared_folder === false ? '\nThe shared fonts folder is not mounted; see the README.' : ''), 10000);
        redrawDesign();
      } catch (er) { toastError(er.message); done(); } }}, icon('search'), 'Find missing fonts'), h('button', {onclick: uploadFonts}, icon('upload'), 'Upload fonts'),
      ...(userFonts.length ? [h('button', {onclick: () => downloadFile('/api/fonts/export-all')}, icon('download'), 'Export all'), unusedBtn] : [])];
  return Object.assign(h('div', {class: 'panel'},
    missingBox,
    list), {acts});
}

// Sonarr shows whose folder isn't in TV Shows: suggest the closest folder, each one confirmed by hand
async function matchTvFolders(btn) {
  const done = busy(btn, 'Checking TV Shows…');
  let r;
  try { r = await api('/api/tv-folders/unmatched'); } catch (e) { done(); return toastError(e.message); }
  done();
  const row = x => {
    const sel = h('select', {'aria-label': `TV Shows folder for ${x.title}`}, h('option', {value: ''}, '— choose a folder —'),
      r.folders.map(f => h('option', {value: f, selected: f === x.suggestion}, f)));
    const state = h('span', {class: 'muted small'}, x.suggestion ? (x.exact ? 'suggested (same name)' : 'suggested (closest name)') : 'no close match found');
    const ok = h('button', {class: 'primary', onclick: async () => {
      if (!sel.value) return toast('Choose a folder first.');
      try { await api(`/api/show/${x.sid}/tv-folder`, {method: 'POST', json: {folder: sel.value}}); }
      catch (e) { return toastError(e.message); }
      state.textContent = '✓ matched'; ok.disabled = sel.disabled = true;
      // a folder can only belong to one show
      document.querySelectorAll('.tvmatch select:not(:disabled)').forEach(o => { const opt = [...o.options].find(p => p.value === sel.value); if (opt) { if (o.value === sel.value) o.value = ''; opt.remove(); } });
    }}, 'Confirm');
    return h('div', {class: 'psdshow tvmatch'},
      h('div', {class: 'row'}, h('strong', {class: 'grow'}, x.title + (x.year ? ` (${x.year})` : '')), state),
      h('div', {class: 'muted small'}, `Sonarr folder “${x.sonarr_folder}” isn't in TV Shows`),
      h('div', {class: 'row'}, sel, ok));
  };
  modal(h('h2', {class: 'tvmatchhead'}, 'Match shows to TV folders'),
    h('p', {class: 'muted small'}, `${r.matched} of ${r.total} Sonarr shows with episodes are matched to a folder in TV Shows.` +
      (r.shows.length ? ` ${r.shows.length} aren’t. Check each suggestion and press Confirm.` : ' Nothing to fix.')),
    h('div', {class: 'psdlist'}, r.shows.map(row)),
    h('div', {class: 'row sheetfoot'}, h('span', {class: 'grow'}), h('button', {class: 'ghost', onclick: closeModal}, 'Close')));
}

const SAMPLE_TITLE = 'Sample Episode|Title Second Line';  // the template editor's stand-in title (always two lines)

// small pop-up menu under a button (… menus)
function popMenu(anchor, title, items, align = 'right') {
  // its button tapped while its menu is open: just close it (a menu item opening another menu from the same button does open)
  const again = [...document.querySelectorAll('.ctxmenu')].some(m => m._bloom?.btn === anchor && (!m._closing || m._byButton));
  closeMenus(true);
  if (again) return;  // its button tapped again: just close it
  const z = pageZoom(), b = anchor.getBoundingClientRect(), W = innerWidth / z, H = innerHeight / z;
  const r = {left: b.left / z, right: b.right / z, top: b.top / z, bottom: b.bottom / z};
  const menu = h('div', {class: 'ctxmenu', role: 'menu'}, h('div', {class: 'ctxin'}, title ? h('div', {class: 'hd'}, title) : null,
    items.map(([label, fn, cls]) => h('button', {class: cls || '', role: 'menuitem', onclick: () => { bloomClose(menu); menu._off?.(); fn(); }}, label))));
  document.body.append(menu);
  // a list longer than the screen (every installed font, say) is cut to the screen and scrolls inside the menu
  if (menu.offsetHeight > H - 16) menu.style.maxHeight = (H - 16) + 'px';
  const mw = menu.offsetWidth, mh = menu.offsetHeight;
  menu.style.left = Math.max(8, Math.min(align === 'left' ? r.left : r.right - mw, W - mw - 8)) + 'px';
  menu.style.top = (r.bottom + 6 + mh > H - 80 ? Math.max(8, r.top - mh - 6) : r.bottom + 6) + 'px';
  bloomOpen(menu, anchor);
  menuDismiss(menu);
}

// simple adjuster: move text (drag, snap), change font / size / colour
async function adjust(name, onSaved, sid) {  // sid: the show it was opened from, so the sample says Series for a UK show
  let [r, fonts] = await Promise.all([api('/api/recipes/' + encodeURIComponent(name)), api('/api/fonts')]);
  const W = r.width || 1280, H = r.height || 720;
  // a card layout a plugin draws: the editor says so under its name, and leaves out what the layout ignores (see plugins.js, cardEditor)
  const plugBadge = h('div', {class: 'plugbadgerow'});
  const plugWarn = h('div', {class: 'warn plugwarn hidden', role: 'status'});  // the plain plugin warnings of the preview (a plugin's layout that isn't running), nothing else
  let plug = null;  // {id, name, state, layers, font_check} from the server, once it answers
  CFPlugins.templateUse(true).then(u => { plug = u.cards[name] || null; const b = CFPlugins.badge(plug); if (b) plugBadge.replaceChildren(b); if (plug) { drawPanel(); refresh(0); } });
  const noLayers = () => !!plug && plug.state === 'on' && (plug.layers === false || !!CFPlugins.spec(plug.id)?.cardEditor?.(r)?.noLayers);
  const img = h('img', {alt: ''}), stage = h('div', {class: 'stage holddrag'}, img), gridC = h('canvas', {class: 'gridlines'});
  stage.append(gridC); stageWait(stage, W + ' / ' + H);
  const panel = h('div');
  let boxes = [], sel = r.title ? 'title' : (r.texts?.length ? 'text0' : 'ov0'), pt;
  const hint = h('span', {class: 'muted small'}, 'Drag text or pictures on the card to move them.');
  r.overlays = r.overlays || [];
  const start = r.overlays.map(o => [o.x || 0, o.y || 0]);  // where each picture was when the editor opened
  const isOv = id => id.startsWith('ov');
  const spec = id => id === 'title' ? r.title : isOv(id) ? r.overlays[+id.slice(2)] : r.texts[+id.slice(4)];
  const label = id => id === 'title' ? 'Title' : isOv(id) ? 'Picture: ' + (spec(id)?.label || spec(id)?.image || 'gradient') : (spec(id)?.label || spec(id)?.text || id);
  // previews come from the server; only the newest request is shown, so slow answers never jump backwards
  let reqNo = 0;
  const ps = previewStream('tpl', () => refresh(0), stage), psPart = previewStream('tpl-part'), psBack = previewStream('tpl-back'),
    psWPart = previewStream('tpl-warm-part'), psWBack = previewStream('tpl-warm-back');  // the warm-up's own, so it never cancels a drag's pictures
  const preview = async (recipe, keepBoxes) => {
    const my = ++reqNo;
    // the sample title is always two lines, so both lines' positions are visible while things are moved
    const res = await ps.ask('/api/template-preview', {recipe, title: SAMPLE_TITLE, sid, ...(ps.small() ? {w: smallerWidth(W)} : {})});
    if (!res || my !== reqNo) return false;
    const blob = await res.blob();
    if (!keepBoxes) boxes = JSON.parse(res.headers.get('X-Boxes') || '[]');
    const pw = JSON.parse(res.headers.get('X-Warnings') || '[]').filter(x => /^(This template needs the |A plugin that draws special card layouts is not running)/.test(x));
    plugWarn.textContent = pw.join(' '); plugWarn.classList.toggle('hidden', !pw.length);
    showBlob(img, blob);
    await img.decode().catch(() => {});
    return true;
  };
  const pT = previewTimer(ps);
  const refresh = (d = 100) => { ps.input(); clearTimeout(histT); histT = setTimeout(commitHist, 500); pT(async () => { if (await preview(r)) drawHandles(); }, d); };
  // ---- Undo / Redo: the template (and where each picture started) after each change, changes close together counting as one
  const snapNow = () => JSON.stringify([r, start]);
  const hist = [snapNow()], first = hist[0]; let hpos = 0, histT;
  const undoBtn = h('button', {class: 'ghost small', disabled: true, 'aria-label': 'Undo', title: 'Undo', onclick: () => stepHist(-1)}, icon('undo'), 'Undo'),
    redoBtn = h('button', {class: 'ghost small', disabled: true, 'aria-label': 'Redo', title: 'Redo', onclick: () => stepHist(1)}, icon('redo'), 'Redo');
  const adjNote = h('span', {class: 'savebar-t warntext hidden', role: 'status'}, 'Unsaved changes');
  const syncHist = () => { undoBtn.disabled = hpos <= 0; redoBtn.disabled = hpos >= hist.length - 1; adjNote.classList.toggle('hidden', hist[hpos] === first); };
  function commitHist() { clearTimeout(histT); const s = snapNow(); if (s === hist[hpos]) return syncHist();
    hist.length = hpos + 1; hist.push(s); if (hist.length > 60) hist.shift(); hpos = hist.length - 1; syncHist(); }
  const stepHist = n => { commitHist(); const to = hpos + n; if (to < 0 || to >= hist.length || drag) return;
    hpos = to; const [snap, st] = JSON.parse(hist[hpos]);
    for (const k of Object.keys(r)) delete r[k]; Object.assign(r, snap); start.length = 0; start.push(...st);
    if (!spec(sel)) sel = ids()[0];
    syncHist(); drawPanel(); refresh(0); };
  document.addEventListener('keydown', e => { if (!(e.ctrlKey || e.metaKey) || e.altKey || e.key.toLowerCase() !== 'z' || !document.body.contains(stage)) return;
    if (e.target.closest?.('input, textarea, select, [contenteditable]') || document.querySelector('.dialog')) return;
    e.preventDefault(); stepHist(e.shiftKey ? 1 : -1); });
  const drawGrid = () => drawGridLines(gridC, W, H);
  const drawHandles = () => { $$('.handle', stage).forEach(x => x.remove());
    hint.textContent = boxes.length ? (matchMedia('(pointer: coarse)').matches ? 'Tap something on the card (or pick it from the list) to select it, then touch and hold the card for a moment and drag to move it. A swipe scrolls the page.' : 'Click something on the card (or pick it from the list) to select it, then drag on the card to move it.') : plug?.state === 'on' ? `The ${plug.name} layout (plugin) places its own text, so there’s nothing to drag.` : 'This card has no text to drag.';
    // pictures first so text handles sit on top of them. A full-card picture (a gradient) has no handle to tap (it would
    // cover the others): it's selected from the list, and then shows an outline that taps go through, except its grips
    const big = boxes.find(b => b.id === sel && b.big);
    for (const b of [...(big ? [big] : []), ...boxes.filter(b => isOv(b.id) && !b.big), ...boxes.filter(b => !isOv(b.id))]) { const [x0, y0, x1, y1] = b.bbox;
      const hd = h('div', {class: 'handle' + (isOv(b.id) ? ' pic' : ' txt') + (b.id === sel ? ' sel' : '') + (b.big ? ' big' : '') + (b.big || (isOv(b.id) && !spec(b.id)?.image) ? ' inset' : ''), 'data-id': b.id},
        b.id === sel ? [h('span', {}, label(b.id)), ...gripsFor(b.id)] : null);
      place(hd, [x0, y0, x1 - x0, y1 - y0], 4); stage.append(hd); }
    drawGrid(); warm(); };
  // the grips of the selected one: a picture has eight; a drawn gradient (no file) a top and a bottom edge only, since it always
  // spans the card; text has its four corners
  const gripsFor = id => isOv(id) ? (spec(id)?.image ? gripEls() : gripList(['nw', 'n', 'ne', 'sw', 's', 'se'])) : gripList(['nw', 'ne', 'se', 'sw']);
  const snap = (v, extra = []) => { if (!S.snap) return Math.round(v * 10) / 10; for (const e of extra) if (Math.abs(v - e) < 8) return e; return Math.round(v / S.grid) * S.grid; };
  // dragging: the element is lifted off the card as a snapshot and follows the pointer at full speed;
  // the card underneath is redrawn once without it, and once more (with it) when it's dropped
  let drag = null;
  // only the selected element moves: tapping another one selects it (without moving it); dragging anywhere else on the
  // card moves the selected one (how a full-card picture is moved)
  // With a finger, a swipe on the card scrolls the page: a drag starts only after a short hold without moving, and a quick
  // tap selects. With a mouse or pen, pressing starts the drag straight away (holdDrag)
  const select = hd => { sel = hd.dataset.id; drawPanel(); drawHandles(); };
  holdDrag(stage, {busy: () => !!drag, instant: e => !!e.target.closest('.grip'),
    canHold: hd => !hd || hd.dataset.id === sel,  // only the selected element can be moved; a tap selects another
    begin: (hd, e) => { begin(e); return true; },
    mouse: (hd, e) => { e.preventDefault(); if (hd && hd.dataset.id !== sel) select(hd); else begin(e); },
    tap: hd => { if (hd && hd.dataset.id !== sel) select(hd); }});
  const begin = e => {
    const sp = spec(sel), box = boxes.find(b => b.id === sel);
    if (!sp || !box) return;  // nothing selected that's on the card (e.g. a hidden text)
    try { stage.setPointerCapture(e.pointerId); } catch {}
    const [bx0, by0, bx1, by1] = box.bbox, g = e.target?.closest?.('.grip')?.dataset.g || null;
    drag = isOv(sel) ? {x: e.clientX, y: e.clientY, sx: sp.x || 0, b: sp.y || 0, b2: null, g, sc: sp.scale || 1, box0: [bx0, by0, bx1 - bx0, by1 - by0]}
      : {x: e.clientX, y: e.clientY, sx: sp.x ?? W / 2, b: sel === 'title' ? sp.one_line.baseline : sp.baseline, b2: sel === 'title' ? sp.two_lines?.baseline : null, g, o0: JSON.parse(JSON.stringify(sp)), box0: [bx0, by0, bx1 - bx0, by1 - by0]};
    if (isOv(sel) && !sp.image) {  // a drawn gradient: always the card's full width; it moves up and down, and its top or bottom edge is dragged
      drag.para = true; drag.py = Math.round(sp.y || 0); drag.ph = sp.height ?? Math.trunc(H - (sp.y || 0)); }  // an unset height is only written once the pointer moves (render draws int(H - y))
    const mine = drag, start = JSON.parse(JSON.stringify(r)), pre = warmed?.key === warmKey() && !warmed.failed ? warmed : null; clearTimeout(warmT);
    drag.lift = true; pT.clear(); reqNo++; ps.cancel();  // a preview on its way would put the element back
    // the element by itself (see-through) and the card without it arrive together, so the card never shows it twice
    const t = sel === 'title' ? null : isOv(sel) ? start.overlays[+sel.slice(2)] : start.texts[+sel.slice(4)];
    if (t) t.hidden = true; else start.title = null;
    Promise.all([pre?.snap || fetchPart(r, sel), pre?.back || fetchCard(start)]).then(async ([part, back]) => {
      const c = await dragSnapshot(part, W, H);
      if (drag !== mine) return URL.revokeObjectURL(c.src);  // already dropped
      c.style.transform = mine.t || '';
      stage.append(c); mine.snap = c; followSprite(mine); showBlob(img, back);
    }).catch(() => {});
  };
  // see-through picture of one element, and the card drawn without it: as answered, kept ready for dragSnapshot / showBlob
  // (a newer ask of the same kind replaces an older one: that one is rejected, which the callers already treat as "not available")
  const replaced = r => { if (!r) throw new Error('replaced'); return r; };
  const fetchPart = (rr, id, st = psPart) => st.ask('/api/template-preview', {recipe: rr, only: id, title: SAMPLE_TITLE, sid}).then(replaced);
  const fetchCard = (rr, st = psBack) => st.ask('/api/template-preview', {recipe: rr, title: SAMPLE_TITLE, sid}).then(replaced).then(res => res.blob());
  // ahead of time: once a picture has been selected and left alone for a moment, its see-through picture is fetched (quick: it
  // comes straight from the file), then the card without it, one after the other so the NAS never gets two at once. Pressing
  // the picture then starts a drag with no wait. Kept only while nothing has changed; pressing sooner just fetches as usual
  let warmed = null, warmT;
  const warmKey = () => sel + '|' + JSON.stringify(r);
  const warm = () => { clearTimeout(warmT); if (!isOv(sel) || !boxes.some(b => b.id === sel)) return;
    warmT = setTimeout(() => { const key = warmKey(); if (drag || warmed?.key === key) return;
      const start = JSON.parse(JSON.stringify(r)); start.overlays[+sel.slice(2)].hidden = true;
      const w = warmed = {key}, fail = () => { w.failed = true; };
      w.snap = fetchPart(r, sel, psWPart); w.snap.catch(fail);
      w.back = w.snap.then(() => { if (warmed !== w) throw new Error('replaced'); return fetchCard(start, psWBack); }); w.back.catch(fail); }, 300); };
  // a picture's box on the card (left, top, width, height in card pixels) goes to an element's left / top / width in %; pad: extra border
  // (a handle across the whole card (a big picture, a drawn gradient) is cut to the card, so its grips, drawn inside it, stay on the screen)
  const place = (el, bx, pad) => { let [x, y, w, hh] = bx;
    if (el.classList.contains('inset')) { const x1 = Math.min(W, x + w), y1 = Math.min(H, y + hh); x = Math.max(0, x); y = Math.max(0, y); w = Math.max(0, x1 - x); hh = Math.max(0, y1 - y); pad = 0; }
    Object.assign(el.style, {left: (x - pad) / W * 100 + '%', top: (y - pad) / H * 100 + '%', width: (w + 2 * pad) / W * 100 + '%', height: (hh + 2 * pad) / H * 100 + '%'}); };
  // the lifted picture of what is being resized follows it: scaled about the point that stays put (a drawn gradient: stretched between its new top and bottom)
  const followSprite = d => { const c = d.snap; if (!c || !c.dataset.box) return; const [sx0, sy0, , sy1] = JSON.parse(c.dataset.box), kx = stage.clientWidth / W, ky = stage.clientHeight / H;
    if (d.band) { const m = v => d.band.ny + (v - d.band.y) / d.band.h * d.band.nh; c.style.top = m(sy0) / H * 100 + '%'; c.style.height = (m(sy1) - m(sy0)) / H * 100 + '%'; return; }
    if (!d.rs) return;
    c.style.transformOrigin = `${(d.rs.ax - sx0) * kx}px ${(d.rs.ay - sy0) * ky}px`; c.style.transform = `scale(${d.rs.f})`; };
  // a text as it was (o0) made f times bigger about the point (ax, ay): the size, its place, and everything measured in pixels (the title's
  // line spacing and longest line, outline width, shadows, glows, the layers under the title). Letter and word spacing are in thousandths
  // of the size, so they follow the size by themselves
  const scaleText = (sp, o0, f, ax, ay, title) => { const rd = v => Math.round(v * 100) / 100, at = (v, a) => rd(a + (v - a) * f);
    sp.size = rd(o0.size * f); sp.x = at(o0.x ?? W / 2, ax);
    if (title) { sp.one_line.baseline = at(o0.one_line.baseline, ay);
      if (o0.two_lines) { if (o0.two_lines.baseline != null) sp.two_lines.baseline = at(o0.two_lines.baseline, ay); sp.two_lines.leading = rd((o0.two_lines.leading ?? o0.size * 1.07) * f); }
      sp.max_width = Math.min(W, Math.round((o0.max_width ?? W * 0.85) * f));
      if (o0.under) sp.under.forEach((u, i) => { for (const key of ['dx', 'dy']) if (o0.under[i][key]) u[key] = rd(o0.under[i][key] * f);
        if (o0.under[i].stroke) u.stroke.width = rd((o0.under[i].stroke.width ?? 2) * f); }); }
    else sp.baseline = at(o0.baseline ?? H * 0.9, ay);
    if (o0.stroke) sp.stroke.width = rd((o0.stroke.width ?? 2) * f);  // no width = render's default, 2
    if (o0.bevel) for (const key of ['size', 'soften']) if (o0.bevel[key]) sp.bevel[key] = rd(o0.bevel[key] * f);  // the bevel's slope is measured in pixels too
    (o0.shadows || []).forEach((sh, i) => { for (const key of ['dx', 'dy', 'blur']) if (sh[key]) sp.shadows[i][key] = rd(sh[key] * f); }); };
  stage.addEventListener('pointermove', e => { if (!drag) return; const k = W / stage.getBoundingClientRect().width, sp = spec(sel);
    if (isOv(sel)) {  // a picture: guides on the card's edges and middle and the other pictures; a grip resizes it, keeping its shape
      const dx = drag.para ? 0 : (e.clientX - drag.x) * k, dy = (e.clientY - drag.y) * k, [x0, y0, w0, h0] = drag.box0;
      const others = boxes.filter(o => o.id !== sel && !o.big).map(o => [o.bbox[0], o.bbox[1], o.bbox[2] - o.bbox[0], o.bbox[3] - o.bbox[1]]);
      const gd = !S.snap ? null : guideSet(W, H, others, 6 * k);
      let nb;
      if (drag.para && drag.g) {  // a drawn gradient: the top edge (the top grips) or the bottom edge (the bottom grips) moves; the other stays and so does its full width
        const bot = drag.py + drag.ph, top = drag.g.includes('n');
        const hit = v => { let t = null; if (gd) for (const l of gd.ys) if (Math.abs(l - v) <= gd.thr && (t == null || Math.abs(l - v) < Math.abs(t - v))) t = l; return t; };
        let v = (top ? drag.py : bot) + dy; const gl = hit(v); v = gl ?? (S.snap ? Math.round(v / S.grid) * S.grid : Math.round(v));
        // an edge already off the card stays where it is until it is dragged back on (no jump on the first move)
        if (top) { v = Math.max(Math.min(0, drag.py), Math.min(bot - 10, v)); sp.y = v; sp.height = bot - v; } else { v = Math.max(drag.py + 10, Math.min(Math.max(H, bot), v)); sp.height = v - drag.py; }
        const ty = Math.max(0, sp.y), by = Math.min(H, sp.y + sp.height); nb = [x0, ty, w0, by - ty];
        drag.band = {y: drag.py, h: drag.ph, ny: sp.y, nh: sp.height}; showGuides(stage, W, H, null, gl); }
      else if (drag.g) { const rz = resizeBox(drag.box0, drag.g, dx, dy, gd);
        sp.scale = Math.round(drag.sc * rz.f * 10000) / 10000; sp.x = Math.round(rz.ax + (drag.sx - rz.ax) * rz.f); sp.y = Math.round(rz.ay + (drag.b - rz.ay) * rz.f);
        nb = rz.box; drag.rs = {f: rz.f, ax: rz.ax, ay: rz.ay}; showGuides(stage, W, H, rz.gx, rz.gy); }
      else { const sn = snapMove([x0 + dx, y0 + dy, w0, h0], gd);
        if (drag.para) { if (sp.height == null) sp.height = drag.ph; } else sp.x = sn.hitX ? Math.round(drag.sx + sn.box[0] - x0) : snap(drag.sx + dx, []);
        sp.y = sn.hitY ? Math.round(drag.b + sn.box[1] - y0) : snap(drag.b + dy);
        nb = [x0 + sp.x - drag.sx, y0 + sp.y - drag.b, w0, h0]; showGuides(stage, W, H, sn.gx, sn.gy); }
      drag.pbox = nb; showGaps(stage, W, H, nb, others); const dr = drag;
      if (!dr.g) dr.t = `translate(${(nb[0] - x0) / W * stage.clientWidth}px, ${(nb[1] - y0) / H * stage.clientHeight}px)`;
      nextFrame(() => { if (drag !== dr) return; const hd = $(`.handle[data-id="${sel}"]`, stage);  // the picture follows on the next frame, so a fast pointer never queues repaints
        if (dr.g) { followSprite(dr); if (hd) place(hd, nb, 4); }
        else { if (dr.snap) dr.snap.style.transform = dr.t; if (hd) hd.style.transform = dr.t; } });
      if (!drag.lift) refresh(60); return; }
    if (drag.g) {  // text: a corner grip resizes it, keeping its shape and the opposite corner where it is
      const dx = (e.clientX - drag.x) * k, dy = (e.clientY - drag.y) * k, [x0, y0, w0, h0] = drag.box0, o0 = drag.o0, title = sel === 'title';
      const others = boxes.filter(o => o.id !== sel && !o.big).map(o => [o.bbox[0], o.bbox[1], o.bbox[2] - o.bbox[0], o.bbox[3] - o.bbox[1]]);
      const rz = resizeBox(drag.box0, drag.g, dx, dy, !S.snap ? null : guideSet(W, H, others, 6 * k)), ax = rz.ax, ay = rz.ay;
      // never smaller than size 8, never bigger than size 400, and not off the card
      const room = (a, lo, hi, size) => Math.max(1, Math.min(lo < a ? a / (a - lo) : Infinity, hi > a ? (size - a) / (hi - a) : Infinity));
      let fmax = Math.min(400 / o0.size, room(ax, x0, x0 + w0, W), room(ay, y0, y0 + h0, H)); const fmin = Math.min(8 / o0.size, 1);
      if (title) {  // the title is also kept inside the room the card leaves it (a margin each side, and from its anchor to the near edge: layout_title in render.py), so it never grows past what is drawn
        const al = o0.align || 'center', fit = f => { const x = ax + ((o0.x ?? W / 2) - ax) * f; return Math.max((al === 'left' ? W - x : al === 'right' ? x : 2 * Math.min(x, W - x)) - W * 0.04, W * 0.2); };
        if (w0 > fit(1) + 2) fmax = 1; else while (fmax > 1 && w0 * fmax > fit(fmax)) fmax -= 0.005; fmax = Math.max(1, fmax); }
      const f = Math.max(fmin, Math.min(fmax, rz.f)), cl = f !== rz.f;
      scaleText(sp, o0, f, ax, ay, title);
      const nb = [ax + (x0 - ax) * f, ay + (y0 - ay) * f, w0 * f, h0 * f];
      showGuides(stage, W, H, cl ? null : rz.gx, cl ? null : rz.gy); showGaps(stage, W, H, nb, others);
      drag.rs = {f, ax, ay}; drag.pbox = nb; const dr = drag;
      nextFrame(() => { if (drag !== dr) return; const hd = $(`.handle[data-id="${sel}"]`, stage); followSprite(dr); if (hd) place(hd, nb, 4); });
      return; }
    // text clicks to the card's edges and middle and to the other elements' edges and middles, like a picture; else to the grid
    const dx = (e.clientX - drag.x) * k, dy = (e.clientY - drag.y) * k, [x0, y0, w0, h0] = drag.box0;
    const others = boxes.filter(o => o.id !== sel && !o.big).map(o => [o.bbox[0], o.bbox[1], o.bbox[2] - o.bbox[0], o.bbox[3] - o.bbox[1]]);
    const gd = !S.snap ? null : guideSet(W, H, others, 6 * k);
    const sn = snapMove([x0 + dx, y0 + dy, w0, h0], gd);
    sp.x = sn.hitX ? Math.round(drag.sx + sn.box[0] - x0) : snap(drag.sx + dx, [W / 2]);
    const nb = sn.hitY ? Math.round(drag.b + sn.box[1] - y0) : snap(drag.b + dy);
    showGuides(stage, W, H, sn.gx, sn.gy); showGaps(stage, W, H, [x0 + sp.x - drag.sx, y0 + nb - drag.b, w0, h0], others);
    if (sel === 'title') { sp.one_line.baseline = nb; if (drag.b2 != null) sp.two_lines.baseline = Math.round((drag.b2 + nb - drag.b) * 10) / 10; } else sp.baseline = nb;
    const t = `translate(${(sp.x - drag.sx) / W * stage.clientWidth}px, ${(nb - drag.b) / H * stage.clientHeight}px)`;
    drag.t = t;
    if (drag.snap) drag.snap.style.transform = t;
    const hd = $(`.handle[data-id="${sel}"]`, stage); if (hd) hd.style.transform = t;
    if (!drag.lift) refresh(60); });
  const drop = () => { if (!drag) return; const d = drag; drag = null; showGuides(stage, W, H); showGaps(stage); drawPanel(); commitHist();
    preview(r).then(ok => { if (d.snap) { URL.revokeObjectURL(d.snap.src); d.snap.remove(); } if (ok) drawHandles(); }); };
  stage.addEventListener('pointerup', drop);
  stage.addEventListener('pointercancel', drop);
  const fontOpts = () => [...new Set([spec(sel).font, ...fonts.files.map(f => f.replace(/\.(ttf|otf|ttc)$/i, ''))].filter(Boolean))];
  const ids = () => [...(r.title ? ['title'] : []), ...(r.texts || []).map((_, i) => 'text' + i), ...r.overlays.map((_, i) => 'ov' + i)];
  const picker = () => h('div', {class: 'row wrap'}, h('select', {onchange: e => { sel = e.target.value; drawPanel(); drawHandles(); }},
    ids().map(id => h('option', {value: id, selected: id === sel}, label(id)))),
    sel !== 'title' ? h('button', {class: 'ghost small', title: 'Give this layer a name of your own', onclick: renameLayer}, icon('pencil'), 'Rename') : null,
    h('button', {class: 'ghost small', title: 'Add an overlay, gradient or texture picture to the card', onclick: addPicture}, icon('plus'), 'Add picture'),
    (r.texts || []).some(t => t.subline) ? null : h('button', {class: 'ghost small', title: 'Add a smaller line of text under the season and episode', onclick: addSubline}, icon('plus'), 'Add sub-line'));
  // ---- Layers: the card's pictures, the one drawn last (on top) first. Text is always drawn above every picture, so pictures can only be ordered among themselves
  const picName = o => o.label || o.image || 'gradient';
  const laySwatch = o => { const [cr, cg, cb] = hexRgb(o.color || '#000000'), c = a => `rgba(${cr},${cg},${cb},${Math.max(0, Math.min(1, a))})`;  // a picture with no file: a gradient made from its own colour
    return h('span', {class: 'laythumb'}, h('span', {class: 'layswatch', style: {background: `linear-gradient(to bottom, ${c(o.alpha_top ?? 0)}, ${c(o.alpha_bottom ?? 1)})`}})); };
  const layThumb = o => !o.image ? laySwatch(o)
    : h('img', {class: 'laythumb', src: '/api/asset-thumb?w=96&name=' + encodeURIComponent(o.image), alt: '', loading: 'lazy', onerror: e => e.target.replaceWith(h('span', {class: 'laythumb'}))});  // no file found: a plain square
  const layRow = i => { const o = r.overlays[i], id = 'ov' + i, name = picName(o), many = r.overlays.length > 1;
    const btn = (title, ic, fn, extra = {}) => h('button', {class: 'ghost small iconbtn', title, 'aria-label': `${title}: ${name}`, onclick: e => { e.stopPropagation(); fn(); }, ...extra}, icon(ic));
    return h('div', {class: 'layrow' + (id === sel ? ' sel' : '') + (o.hidden ? ' off' : ''), 'data-i': i, onclick: () => { sel = id; drawPanel(); drawHandles(); }},
      many ? gripBtn(name) : null, layThumb(o), h('span', {class: 'grow layname'}, name),
      btn(o.hidden ? 'Show' : 'Hide', o.hidden ? 'eyeoff' : 'eye', () => { o.hidden = !o.hidden; drawPanel(); refresh(); }, {'aria-pressed': String(!o.hidden)}),
      btn('Remove', 'trash', async () => { if (!await ask(`Remove “${name}” from the template? Undo brings it back.`, {ok: 'Remove', danger: true})) return;
        const at = r.overlays.indexOf(o); if (at < 0) return;
        reorderOverlays(r.overlays.map((_, j) => j).filter(j => j !== at)); }));  // the same way as dropping a row: the rest keep their picture selected
  };
  // the pictures put in a new order (newOld[j] = the old index of the picture now at j, bottom first; with fewer entries, the rest are removed):
  // pictures, their start places, the selection and the preview's boxes all move together
  const reorderOverlays = newOld => {
    const oldO = r.overlays.slice(), oldS = start.slice(), toNew = new Map(newOld.map((o, j) => [o, j])), selOld = isOv(sel) ? +sel.slice(2) : -1;
    r.overlays.splice(0, oldO.length, ...newOld.map(j => oldO[j])); start.splice(0, oldS.length, ...newOld.map(j => oldS[j] ?? null));
    if (selOld >= 0) sel = toNew.has(selOld) ? 'ov' + toNew.get(selOld) : (r.title ? 'title' : ids()[0]);
    boxes = boxes.filter(b => !isOv(b.id) || toNew.has(+b.id.slice(2))).map(b => isOv(b.id) ? {...b, id: 'ov' + toNew.get(+b.id.slice(2))} : b);  // until the new preview's boxes arrive
    drawPanel(); refresh(0); drawHandles(); };
  const layersDrop = (rows, list) => {
    if (!list.isConnected || rows.length !== r.overlays.length || drag) return;  // the list was redrawn (an Undo) or the card is being dragged: leave it
    const newOld = rows.map(x => +x.dataset.i).reverse();  // the list shows the top picture first
    if (newOld.every((o, j) => o === j)) return;  // nothing moved (a tap on the grip)
    reorderOverlays(newOld); };
  let layBox = null;
  const layersGroup = () => { layBox = null; if (!r.overlays.length) return [];
    if (noLayers()) return [h('div', {class: 'plugna'}, h('div', {class: 'flabel'}, 'Layers'), CFPlugins.unavailable(plug.id))];  // the layout ignores a template's pictures
    layBox = adjBox('Layers', sortable(h('div', {class: 'laylist'}, r.overlays.map((_, i) => r.overlays.length - 1 - i).map(layRow)), layersDrop, () => !drag),
      h('p', {class: 'muted small', style: {margin: 0}}, 'Text always sits above pictures.'));
    layBox.classList.add('adjlayers'); return [layBox]; };
  const redrawLayers = () => { if (layBox?.isConnected) { const old = layBox, [nb] = layersGroup(); nb ? old.replaceWith(nb) : old.remove(); } };
  async function renameLayer() { const sp = spec(sel); if (!sp || sel === 'title') return;
    const v = await askText('Name for this layer (leave blank for the standard name):', sp.label || '', {ok: 'Rename'}); if (v === null) return;
    const n = v.trim().slice(0, 80); if (n) sp.label = n; else delete sp.label; drawPanel(); refresh(0); }
  // a sub-line: one more text layer ("subline": true) under the season / episode row, drawn like the Season text to start with (the user may restyle it).
  // Its text is the template's own; an episode can replace it (the card editor's Sub-line)
  function addSubline() {
    r.texts = r.texts || [];
    const base = r.texts.find(t => !t.subline && /\{season2?\}/.test(t.text || '') && !/\{episode2?\}/.test(t.text || '')) || r.texts.find(t => !t.subline && /\{(season|episode)2?\}/.test(t.text || ''));
    const size = base?.size || 24, bl = base?.baseline ?? H * 0.9;
    const t = base ? JSON.parse(JSON.stringify(base)) : {font: r.title?.font, color: r.title?.color || '#CFCFCF', caps: true};
    delete t.hidden; delete t.name;
    Object.assign(t, {text: 'Sub-line', label: 'Sub-line', subline: true, align: 'center', x: Math.round((r.title?.x ?? W / 2) * 100) / 100, size,
      baseline: Math.round((bl + 1.4 * size) * 100) / 100});
    r.texts.push(t);
    sel = 'text' + (r.texts.length - 1); drawPanel(); drawHandles(); refresh(0);
  }
  // a new picture layer (overlay, gradient, texture): starts covering the card, drawn under the text
  async function addPicture() {
    const [f] = await pickFile('.png,.jpg,.jpeg,.webp'); if (!f) return;
    let bmp;
    try { bmp = await createImageBitmap(f); } catch { return toast('That file isn’t a picture CardForge can read.'); }
    const fd = new FormData(); fd.append('file', f);
    try { await api('/api/assets', {method: 'POST', body: fd}); } catch (e) { return toastError(e.message); }
    const sc = Math.max(W / bmp.width, H / bmp.height);
    r.overlays.push({image: f.name, label: f.name.replace(/\.[^.]+$/, ''), w: bmp.width, h: bmp.height, scale: Math.round(sc * 10000) / 10000,
      x: Math.round((W - bmp.width * sc) / 2), y: Math.round((H - bmp.height * sc) / 2), blend: 'normal', opacity: 1});
    start.push(null);
    sel = 'ov' + (r.overlays.length - 1); drawPanel(); refresh(0);
  }
  // letter / word spacing: a slider with 0 (the font's own spacing) in the middle; values near 0 snap to it
  const spacingSlider = (sp, key, name) => {
    // word spacing not set yet = twice the letter spacing (Photoshop's spacing); it's fixed at that value the first
    // time either slider moves, so letter spacing never changes the word gaps
    const cur = () => key === 'word_spacing' ? (sp.word_spacing ?? 2 * (sp.tracking || 0)) : (sp[key] || 0);
    const lim = Math.max(500, Math.ceil(Math.abs(cur()) / 100) * 100);  // never cuts off a PSD's own value
    const input = h('input', {type: 'range', min: -lim, max: lim, step: 1, value: cur(), 'aria-label': name,
      oninput: e => { let v = +e.target.value;
        if (Math.abs(v) <= 10 && !e.target.typed) { v = 0; e.target.value = 0; }  // dragged near 0: snaps to it (a typed 5 stays 5)
        if (sp.word_spacing == null) sp.word_spacing = 2 * (sp.tracking || 0);
        sp[key] = v; refresh(); }});
    return numBox(input);
  };
  // a picture inside the letters (e.g. Krapopolis' stone), repeated across the card at the chosen size
  // a box of related settings in the panel below the card, with its heading
  const adjBox = (title, ...kids) => h('section', {class: 'adjbox'}, h('div', {class: 'sec'}, title), ...kids);
  const textureControls = sp => h('div', {class: 'row wrap', style: {margin: 0}},
    h('button', {class: 'ghost small', onclick: async () => {
      const [f] = await pickFile('.png,.jpg,.jpeg,.webp'); if (!f) return;
      const fd = new FormData(); fd.append('file', f);
      try { await api('/api/assets', {method: 'POST', body: fd}); } catch (e) { return toastError(e.message); }
      sp.texture = {scale: 0.25, x: 0, y: 0, center: true, blend: 'normal', opacity: 1, ...(sp.texture || {}), image: f.name};
      drawPanel(); refresh(0); }}, icon('upload'), sp.texture ? 'Change' : 'Choose image'),
    sp.texture ? [
      h('button', {class: 'ghost small', onclick: () => { delete sp.texture; drawPanel(); refresh(0); }}, 'Remove'),
      (r => numBox(r, '%'))(h('input', {type: 'range', min: 5, max: 200, value: Math.round((sp.texture.scale || 1) * 100), title: 'Texture size', 'aria-label': 'Texture size',
        oninput: e => { sp.texture.scale = +e.target.value / 100; refresh(); }})),
      h('label', {class: 'check'}, h('input', {type: 'checkbox', role: 'switch', checked: !!sp.texture.center, 'aria-label': 'Centre on text',
        onchange: e => { if (e.target.checked) sp.texture.center = true; else delete sp.texture.center; refresh(); }}), 'Centre on text'),
      // tint: the texture coloured towards one colour (its light and dark kept), by Strength
      h('span', {class: 'muted small texlabel'}, 'Tint'),
      colourIn(sp.texture.tint || '#FFFFFF', v => { sp.texture.tint = v; if (!sp.texture.tint_strength) { sp.texture.tint_strength = 1; drawPanel(); } refresh(); }, 'Texture tint'),
      (r => numBox(r, '%'))(h('input', {type: 'range', min: 0, max: 100, value: Math.round((sp.texture.tint_strength || 0) * 100), 'aria-label': 'Tint strength', title: 'Tint strength',
        oninput: e => { sp.texture.tint_strength = +e.target.value / 100; if (!sp.texture.tint) sp.texture.tint = '#FFFFFF'; refresh(); }}))] : null);
  // a slider with a box for the exact value, for the boxes below
  const rng = (label, min, max, step, value, onInput, unit = '') => { const r = h('input', {type: 'range', min, max, step, value, 'aria-label': label, oninput: e => onInput(+e.target.value)});
    return numBox(r, unit); };
  // the text colour, and a Lighter / darker slider that shades it while dragged (back to the middle on letting go)
  const shade = (hx, v) => { const [r0, g0, b0] = hexRgb(hx), t = Math.abs(v) / 100, to = v > 0 ? 255 : 0;
    return rgbHex(r0 + (to - r0) * t, g0 + (to - g0) * t, b0 + (to - b0) * t); };
  const textColour = sp => {
    const sw = colourIn(sp.color || '#FFFFFF', v => { sp.color = v; base = v; refresh(); }, 'Text colour');
    let base = sw.value;
    // text with a gradient overlay (templates from a PSD) is drawn from the gradient's stops, not the colour, so those are shaded too
    const stops = () => (sp.gradient?.stops || []).map(s => s[1]);
    let baseStops = stops();
    const r = h('input', {type: 'range', min: -100, max: 100, step: 1, value: 0, 'aria-label': 'Lighter or darker', class: 'shadebar',
      oninput: e => { const v = +e.target.value; sp.color = shade(base, v); sw.setValue(sp.color);
        (sp.gradient?.stops || []).forEach((s, i) => { s[1] = shade(baseStops[i] ?? s[1], v); }); refresh(); },
      onchange: e => { base = sp.color; baseStops = stops(); e.target.value = 0; }});
    return h('div', {class: 'textcol'}, sw, numBox(r, '', 'Shade', v => v > 0 ? `${v} lighter` : v < 0 ? `${-v} darker` : '0'));
  };
  // the drop shadow (Photoshop's: angle is where the light comes from, 90° = above, so the shadow falls below): the
  // first plain shadow of the text; glows and burns brought in from a PSD are left as they are
  const plainShadow = sp => (sp.shadows || []).findIndex(x => !x.spread && x.blend !== 'screen' && x.blend !== 'color_burn');
  const shadowBox = sp => {
    const i = plainShadow(sp), sh = i >= 0 ? sp.shadows[i] : null;
    const on = h('input', {type: 'checkbox', role: 'switch', checked: !!sh, 'aria-label': 'Drop shadow', onchange: e => {
      sp.shadows = sp.shadows || [];
      if (e.target.checked) sp.shadows.push({dx: 0, dy: Math.round((sp.size || 60) * 0.05 * 10) / 10, color: '#000000', opacity: 0.75, blur: Math.round((sp.size || 60) * 0.08 * 10) / 10});
      else sp.shadows.splice(plainShadow(sp), 1);
      drawPanel(); refresh(0); }});
    const head = h('label', {class: 'swrow plain'}, h('span', {class: 'ticktext'}, 'Drop shadow'), on);
    if (!sh) return adjBox('Drop shadow', head);
    const dist = Math.round(Math.hypot(sh.dx || 0, sh.dy || 0) * 10) / 10, ang = Math.round((Math.atan2(sh.dy || 0, -(sh.dx || 0)) * 180 / Math.PI + 360) % 360);
    const place = (d, a) => { sh.dx = Math.round(-Math.cos(a * Math.PI / 180) * d * 100) / 100; sh.dy = Math.round(Math.sin(a * Math.PI / 180) * d * 100) / 100; refresh(); };
    let d0 = dist, a0 = ang;
    return adjBox('Drop shadow', head, h('div', {class: 'form tight sl'},
      h('label', {}, 'Colour', colourIn(sh.color || '#000000', v => { sh.color = v; refresh(); }, 'Shadow colour')),
      rng('Opacity', 0, 100, 1, Math.round((sh.opacity ?? 1) * 100), v => { sh.opacity = v / 100; refresh(); }, '%'),
      rng('Blur', 0, 60, .5, sh.blur || 0, v => { sh.blur = v; refresh(); }, 'px'),
      rng('Distance', 0, 60, .5, dist, v => { d0 = v; place(d0, a0); }, 'px'),
      rng('Angle', 0, 359, 1, ang, v => { a0 = v; place(d0, a0); }, '°')));
  };
  // an on/off box (Outline, Glow): the switch in its heading, and its controls only while it is on
  const switchBox = (title, aria, on, set, body) => adjBox(title,
    h('label', {class: 'swrow plain'}, h('span', {class: 'ticktext'}, title), h('input', {type: 'checkbox', role: 'switch', checked: on, 'aria-label': aria, onchange: e => { set(e.target.checked); drawPanel(); refresh(0); }})),
    on ? h('div', {class: 'form tight sl'}, ...body()) : null);
  // the outline round the letters: width, colour, opacity, and whether it sits outside, on the edge of or inside the letters
  const outlineBox = sp => { const st = sp.stroke;
    return switchBox('Outline', 'Outline', !!st, v => { if (v) sp.stroke = {width: Math.max(2, Math.round((sp.size || 60) * 0.06)), color: '#000000', opacity: 1, position: 'outside'}; else delete sp.stroke; },
      () => [h('label', {}, 'Colour', colourIn(st.color || '#000000', v => { st.color = v; refresh(); }, 'Outline colour')),
        rng('Width', 1, 40, .5, st.width ?? 2, v => { st.width = v; refresh(); }, 'px'),
        rng('Opacity', 0, 100, 1, Math.round((st.opacity ?? 1) * 100), v => { st.opacity = v / 100; refresh(); }, '%'),
        h('div', {class: 'flabel'}, 'Position', h('div', {class: 'row wrap', style: {margin: 0}},
          [['outside', 'Outside'], ['center', 'Centre'], ['inside', 'Inside']].map(([v, l]) => h('button', {class: 'chip' + ((st.position || 'outside') === v ? ' on' : ''), 'aria-pressed': String((st.position || 'outside') === v),
            onclick: () => { st.position = v; drawPanel(); refresh(0); }}, l))))]); };
  // the glow round the letters (a shadow with Spread, as Photoshop draws one; ones from a PSD are edited here too)
  const glowAt = sp => (sp.shadows || []).findIndex(x => x.blend !== 'color_burn' && (x.spread || x.blend === 'screen'));
  const glowBox = sp => { const i = glowAt(sp), g = i >= 0 ? sp.shadows[i] : null;
    return switchBox('Glow', 'Glow', !!g, v => { sp.shadows = sp.shadows || [];
        if (v) sp.shadows.push({dx: 0, dy: 0, color: '#000000', opacity: 0.8, blur: Math.round((sp.size || 60) * 0.2), spread: 0.2}); else sp.shadows.splice(glowAt(sp), 1); },
      () => [h('label', {}, 'Colour', colourIn(g.color || '#000000', v => { g.color = v; refresh(); }, 'Glow colour')),
        rng('Size', 0, 150, 1, g.blur || 0, v => { g.blur = v; refresh(); }, 'px'),
        rng('Spread', 0, 100, 1, Math.round((g.spread || 0) * 100), v => { g.spread = v / 100; refresh(); }, '%'),
        rng('Opacity', 0, 100, 1, Math.round((g.opacity ?? 1) * 100), v => { g.opacity = v / 100; refresh(); }, '%')]); };
  // the bevel on the letters (Photoshop's Bevel & Emboss, inner bevel): the lit edges lighten and the others darken, as a light at Angle / Altitude would
  const bevelBox = sp => { const bv = sp.bevel;
    const chips = (label, key, opts, dflt) => h('div', {class: 'flabel'}, label, h('div', {class: 'row wrap', role: 'radiogroup', 'aria-label': label, style: {margin: 0}},
      opts.map(([v, l]) => { const on = (bv[key] || dflt) === v;
        return h('button', {class: 'chip' + (on ? ' on' : ''), role: 'radio', 'aria-checked': String(on), onclick: () => { bv[key] = v; drawPanel(); refresh(0); }}, l); })));
    const side = (key, label, dcol, dblend) => { const d = bv[key] = bv[key] || {color: dcol, blend: dblend, opacity: 0.75};
      return [h('label', {}, label + ' colour', colourIn(d.color || dcol, v => { d.color = v; refresh(); }, label + ' colour')),
        rng(label, 0, 100, 1, Math.round((d.opacity ?? 0.75) * 100), v => { d.opacity = v / 100; refresh(); }, '%')]; };
    return switchBox('Bevel', 'Bevel', !!bv, v => { if (v) sp.bevel = {style: 'inner', technique: 'smooth', depth: 100, direction: 'up', size: Math.max(2, Math.round((sp.size || 60) * 0.05)), soften: 0, angle: 120, altitude: 30,
          highlight: {color: '#FFFFFF', blend: 'screen', opacity: 0.75}, shadow: {color: '#000000', blend: 'multiply', opacity: 0.75}}; else delete sp.bevel; },
      () => [chips('Technique', 'technique', [['smooth', 'Smooth'], ['chisel_hard', 'Chisel hard'], ['chisel_soft', 'Chisel soft']], 'smooth'),
        chips('Direction', 'direction', [['up', 'Up'], ['down', 'Down']], 'up'),
        rng('Depth', 1, 1000, 1, bv.depth ?? 100, v => { bv.depth = v; refresh(); }, '%'),
        rng('Size', 1, 250, .5, bv.size ?? 4, v => { bv.size = v; refresh(); }, 'px'),
        rng('Soften', 0, 16, .5, bv.soften || 0, v => { bv.soften = v; refresh(); }, 'px'),
        rng('Angle', 0, 359, 1, Math.round((((bv.angle ?? 120) % 360) + 360) % 360), v => { bv.angle = v; refresh(); }, '°'),
        rng('Altitude', 0, 90, 1, bv.altitude ?? 30, v => { bv.altitude = v; refresh(); }, '°'),
        ...side('highlight', 'Highlight', '#FFFFFF', 'screen'), ...side('shadow', 'Shadow', '#000000', 'multiply')]); };
  // where the text sits from its anchor point: left / centre / right; the anchor moves to that edge of the text so it stays where it is
  const alignBox = sp => { const cur = sp.align || 'center', title = sel === 'title', tl = title ? (sp.two_lines || {}) : {};
    const setAlign = v => { const bb = boxes.find(b => b.id === sel)?.bbox; sp.align = v;
      if (bb) sp.x = v === 'left' ? bb[0] : v === 'right' ? bb[2] : Math.round((bb[0] + bb[2]) / 2); drawPanel(); refresh(0); };
    return adjBox('Alignment and lines', h('div', {class: 'form tight one'},
      h('div', {class: 'flabel'}, 'Alignment', h('div', {class: 'row wrap', style: {margin: 0}},
        [['left', 'Left'], ['center', 'Centre'], ['right', 'Right']].map(([v, l]) => h('button', {class: 'chip' + (cur === v ? ' on' : ''), 'aria-pressed': String(cur === v),
          title: 'Text lines up on its ' + (v === 'center' ? 'middle' : v + ' edge'), onclick: () => setAlign(v)}, l)))),
      title ? rng('Line spacing', 20, 200, .5, Math.round((tl.leading ?? (sp.size || 60) * 1.07) * 2) / 2, v => { const t = sp.two_lines = sp.two_lines || {}, oldLead = t.leading ?? (sp.size || 60) * 1.07, first = t.baseline ?? H * 0.75;
        // the bottom line stays put: the top line moves (render puts the bottom line at baseline + leading).
        // A title that hangs downward from its first line (one-line and two-line baselines equal) keeps that first line instead
        const hangs = Math.abs((sp.one_line?.baseline ?? H * 0.84) - first) <= 1;
        t.leading = v; if (!hangs) t.baseline = Math.round((first + oldLead - v) * 100) / 100; refresh(); }, 'px') : null,
      title ? rng('Longest line', 100, W, 5, Math.round(sp.max_width ?? W * 0.85), v => { sp.max_width = v; refresh(); }, 'px') : null)); };
  const drawPanel = () => { const sp = spec(sel); if (!sp) return;
    if (isOv(sel)) {  // a picture layer: position, size, blend, opacity, visibility
      const back = start[+sel.slice(2)];
      // grouped in boxes: where it is and how big; how it looks; then removing it, on its own
      return panel.replaceChildren(picker(), ...layersGroup(), h('div', {class: 'adjgroups'},
        adjBox('Position and size', h('div', {class: 'form tight'},
          sp.image ? h('label', {}, 'Size %', h('input', {type: 'number', step: 1, min: 1, max: 1000, value: Math.round((sp.scale || 1) * 1000) / 10,
            oninput: e => { if (!(+e.target.value > 0)) return; sp.scale = Math.max(0.01, +e.target.value / 100); refresh(); }})) : null),
          h('div', {class: 'row wrap'},
            sp.w && sp.h ? h('button', {class: 'ghost small', title: 'Size and centre the picture so it covers the whole card', onclick: () => {
              sp.scale = Math.max(W / sp.w, H / sp.h); sp.x = Math.round((W - sp.w * sp.scale) / 2); sp.y = Math.round((H - sp.h * sp.scale) / 2);
              drawPanel(); refresh(0); }}, 'Fill card') : null,
            sp.image ? h('button', {class: 'ghost small', title: 'Centre the picture on the card, keeping its size', onclick: async () => {
              if (!(sp.w && sp.h)) {  // pictures from a PSD don't record their size
                try { const d = await api('/api/asset-size?name=' + encodeURIComponent(sp.image)); sp.w = d.w; sp.h = d.h; }
                catch (e) { return toastError(e.message); } }
              const sc = sp.scale || 1;
              sp.x = Math.round((W - sp.w * sc) / 2); sp.y = Math.round((H - sp.h * sc) / 2);
              drawPanel(); refresh(0); }}, 'Centre') : null,
            back ? h('button', {class: 'ghost small', title: 'Back to where it was when the editor opened', onclick: () => { [sp.x, sp.y] = back; drawPanel(); refresh(0); }}, 'Reset position') : null)),
        adjBox('Look', h('div', {class: 'form tight sl'},
          h('label', {}, 'Blend', h('select', {onchange: e => { sp.blend = e.target.value; refresh(0); }},
            [['normal', 'Normal'], ['multiply', 'Multiply'], ['screen', 'Screen'], ['overlay', 'Overlay'], ['hard_light', 'Hard light'], ['linear_light', 'Linear light']]
              .map(([v, l]) => h('option', {value: v, selected: v === (sp.blend || 'normal')}, l)))),
          (r => numBox(r, '%'))(h('input', {type: 'range', min: 0, max: 100, value: Math.round((sp.opacity ?? 1) * 100), 'aria-label': 'Opacity',
            oninput: e => { sp.opacity = +e.target.value / 100; refresh(); }}))),
          h('div', {class: 'adjchecks'},
            h('label', {class: 'check'}, h('input', {type: 'checkbox', role: 'switch', checked: !sp.hidden, onchange: e => { sp.hidden = !e.target.checked; redrawLayers(); refresh(); }}), 'Show'),
            sp.image ? h('label', {class: 'check', title: 'For a picture on a black background (broken glass, sparks): the black disappears and the rest stays'},
              h('input', {type: 'checkbox', role: 'switch', checked: !!sp.black_clear, onchange: e => { if (e.target.checked) sp.black_clear = true; else delete sp.black_clear; refresh(0); }}),
              'Make black see-through') : null))),
        h('div', {class: 'row wrap'}, h('button', {class: 'ghost small danger', onclick: async () => { if (!await ask(`Remove “${label(sel)}” from the template? Undo brings it back.`, {ok: 'Remove', danger: true})) return; r.overlays.splice(+sel.slice(2), 1); start.splice(+sel.slice(2), 1);
          sel = r.title ? 'title' : ids()[0]; drawPanel(); refresh(0); }}, 'Remove picture')));
    }
    const fs = h('select', {onchange: e => { sp.font = e.target.value; refresh(); }}, fontOpts().map(o => h('option', {value: o}, fontWithShow(fonts, o)))); fs.value = sp.font || '';
    if (sp.font && !fonts.known.includes(sp.font.toLowerCase())) fs.classList.add('bad');
    // grouped in boxes: the font and letters, size and spacing, and how the letters look
    panel.replaceChildren(
      picker(), ...layersGroup(),
      h('div', {class: 'adjgroups'},
        sp.subline ? adjBox('Text', h('div', {class: 'form tight one'},
          h('label', {}, 'Text', h('input', {type: 'text', value: sp.text || '', maxlength: 200, 'aria-label': 'Sub-line text', placeholder: 'For example “LEVIATHAN WAKES”',
            oninput: e => { sp.text = e.target.value; refresh(); }})),
          h('p', {class: 'muted small', style: {margin: 0}}, 'Used on every card from this template. An episode can replace it.'))) : null,
        adjBox('Font and letters', h('div', {class: 'form tight one'},
            h('label', {}, 'Font', fs, h('div', {class: 'row wrap', style: {margin: '4px 0 0'}},
              h('button', {class: 'ghost small', onclick: async () => { const files = await pickFile('.ttf,.otf,.ttc,.zip', true); if (!files.length) return; const added = [];
                for (const f of files) { const fd = new FormData(); fd.append('file', f); added.push(...(await api('/api/fonts', {method: 'POST', body: fd})).added); }
                fonts = await api('/api/fonts'); noteFontsMissing(fonts); sp.font = added[0]; drawPanel(); refresh(0); toastOk('Font uploaded'); }}, icon('upload'), 'Upload font'),
              h('button', {class: 'ghost small', onclick: () => findFont({template: name, name, onAdded: async added => { fonts = await api('/api/fonts'); noteFontsMissing(fonts); sp.font = added[0]; drawPanel(); refresh(0); }})}, icon('search'), 'Find font'),
              plug?.state === 'on' && plug.font_check === false ? h('span', {class: 'muted small plugna'}, 'Check font: not available with the ' + plug.name + ' layout (plugin)')
                : h('button', {class: 'ghost small', title: 'Look for characters in the episode titles that the fonts can’t draw', onclick: () => checkFont({name, recipe: r, onChange: () => refresh(0)})}, icon('check'), 'Check font'),
              sel === 'title' ? h('button', {class: 'ghost small', title: 'Use this font for the season/episode text too', onclick: () => { r.texts.forEach(t => t.font = sp.font); refresh(0); toastOk('Font used for all text'); }}, 'Use for all text') : null)),
            h('label', {}, 'Letters', h('select', {onchange: e => { sp.case = e.target.value || null; sp.caps = e.target.value === 'upper'; refresh(0); }},
              [['', 'As written (Upper and lower)'], ['upper', 'ALL UPPERCASE'], ['lower', 'all lowercase']].map(([v, l]) =>
                h('option', {value: v, selected: v === (sp.case || (sp.caps ? 'upper' : ''))}, l)))))),
        adjBox('Size and spacing', h('div', {class: 'form tight two'},
            h('div', {class: 'wide', title: 'Type size in points. On the 1280 × 720 card (72 ppi) 1 pt is 1 pixel'},
              rng('Size', 8, Math.max(300, Math.ceil((sp.size || 0) / 100) * 100), .5, sp.size, v => { sp.size = v; refresh(); }, 'pt')),  // the top of the dial never cuts off a PSD's own size
            h('div', {class: 'wide', title: 'Horizontal scale of the letters, as in Photoshop (100 = the font’s own width)'},
              rng('Width %', 10, 400, 1, Math.round((sp.width || 100) * 10) / 10, v => { sp.width = v || 100; refresh(); }, '%')),
            h('div', {class: 'wide', title: 'Space between letters, as in Photoshop (thousandths of the size; 0 = the font’s own). Word gaps aren’t changed.'}, spacingSlider(sp, 'tracking', 'Letter spacing')),
            h('div', {class: 'wide', title: 'Extra width of the spaces between words (thousandths of the size; 0 = the font’s own space)'}, spacingSlider(sp, 'word_spacing', 'Word spacing')),
            // Kerning: spec.kerning is absent (the font's own pair spacing), "optical" (adds Photoshop's shape-based spacing; a PSD import sets it too) or "off" (no pair spacing)
            h('div', {class: 'wide flabel'}, h('span', {class: 'row', style: {margin: 0, gap: '6px'}}, 'Kerning',
                infoBtn('Font’s own uses the pair spacing built into the font. Optical spaces letters by their shapes, like Photoshop’s Optical kerning. Off uses no pair spacing: every letter keeps its plain width, so pairs like AV sit apart.', 'About kerning')),
              h('div', {class: 'row wrap', role: 'radiogroup', 'aria-label': 'Kerning', style: {margin: 0}},
                [['', 'Font’s own'], ['optical', 'Optical'], ['off', 'Off']].map(([v, l]) => { const on = (sp.kerning === 'optical' || sp.kerning === 'off' ? sp.kerning : '') === v;
                  return h('button', {class: 'chip' + (on ? ' on' : ''), role: 'radio', 'aria-checked': String(on), onclick: () => { if (on) return; if (v) sp.kerning = v; else delete sp.kerning; drawPanel(); refresh(0); }}, l); }))))),
        alignBox(sp),
        adjBox('Look', h('div', {class: 'form tight one'},
            // not <label>s: a tap anywhere in a label would also open its first control (the colour swatch)
            h('div', {class: 'flabel'}, 'Text colour', textColour(sp)),
            h('div', {class: 'flabel'}, 'Texture', textureControls(sp))),
          sel !== 'title' ? h('div', {class: 'adjchecks'}, h('label', {class: 'check'}, h('input', {type: 'checkbox', role: 'switch', checked: !sp.hidden, onchange: e => { sp.hidden = !e.target.checked; refresh(); }}), 'Show')) : null),
        h('div', {class: 'adjswitches'}, outlineBox(sp), shadowBox(sp), glowBox(sp), bevelBox(sp))),
      sp.subline ? h('div', {class: 'row wrap'}, h('button', {class: 'ghost small danger', onclick: async () => {
        if (!await ask('Remove the sub-line from the template? Undo brings it back.', {ok: 'Remove', danger: true})) return;
        r.texts.splice(+sel.slice(4), 1); sel = r.title ? 'title' : ids()[0]; drawPanel(); drawHandles(); refresh(0); }}, 'Remove sub-line')) : null); };
  // the preview stays in view while the settings scroll (pinned on top; on a wide screen, on the left beside them)
  modal(h('div', {class: 'gridhead'}, h('h2', {}, 'Adjust “' + name + '”'), plugBadge, plugWarn),
    h('div', {class: 'adjlayout'},
      h('div', {class: 'adjview'}, stage, h('div', {class: 'ed-steps adjgrid'}, gridMenu(drawGrid))),  // Grid options under the picture, as in the card editor
      h('div', {class: 'adjside'},
        h('div', {class: 'row wrap'}, undoBtn, redoBtn,
          h('label', {class: 'check small', title: 'Soft glow behind text when it’s hard to read against the picture'},
            h('input', {type: 'checkbox', role: 'switch', checked: r.boost_contrast !== false, onchange: e => { r.boost_contrast = e.target.checked; refresh(); }}), 'Boost text contrast on bright images'),
          hint),
        panel)),
      // pinned to the bottom of the sheet (see .modal.adjusting .savebar)
      h('div', {class: 'savebar'}, adjNote, h('div', {class: 'savebar-act'}, h('button', {onclick: closeIfOk}, 'Cancel'),
        h('button', {class: 'primary', onclick: async () => {
          if (name === 'Default') {  // never saved over: the changes go into a new template for the show
            const made = await offerNewTemplateForDefault(r, sid); if (!made) return;
            closeModal(); if (S.tplThumbs?.kind === 'cards') picRefresh('cards', made); await onSaved?.(); offerTemplateResave(made); return; }
          try { await api('/api/recipes/' + encodeURIComponent(name), {method: 'PUT', json: r}); } catch (e) { toastError(e.message); return; }  // a template that needs a plugin that is off is refused: the window stays open
          toastOk('Template saved'); closeModal(); if (S.tplThumbs?.kind === 'cards') picRefresh('cards', name); await onSaved?.(); offerTemplateResave(name); }}, 'Save template'))));
  $('#modal').classList.add('adjusting'); $('#modal .sheet').scrollTop = 0;
  S.confirmClose = async () => snapNow() === first || await ask(`Discard your changes to “${name}”?`, {ok: 'Discard', cancel: 'Keep editing', danger: true});
  drawPanel(); refresh(0);
}
