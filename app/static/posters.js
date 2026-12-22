// ============================================================== posters (show, season, movie, collection)
// The poster is drawn on the server, like the cards, so the preview is exactly what's saved (1000 × 1500).
const POSTER_LISTS = [['', 'TV shows'], ['movies', 'Movies'], ['collections', 'Collections']];
async function postersPage(which = '') {
  const v = $('#view');
  v.replaceChildren(pageSpinner());
  // the TV list's own request starts at the same time as the other two, not after them
  const seriesReq = which ? null : api('/api/series').catch(e => e);
  const [done, marks] = await Promise.all([api('/api/posters').catch(() => []), api('/api/poster-sets').catch(() => ({}))]);
  const complete = key => (marks[key] || []).includes('poster');  // a movie or collection marked complete
  // All / Incomplete / Complete (poster sets marked complete by hand, in the poster editor)
  const setChips = (items, isDone, fkey, redraw) => { const f = S[fkey] || 'all', n = items.filter(isDone).length;
    return h('div', {class: 'chips setchips'}, [['all', 'All', items.length], ['todo', 'Incomplete', items.length - n], ['done', 'Complete', n]].map(([k, l, c]) =>
      h('button', {class: 'chip' + (f === k ? ' on' : ''), 'aria-pressed': String(f === k), onclick: () => { S[fkey] = k; redraw(); }}, `${l} ${c}`))); };
  const keep = (fkey, isDone) => x => { const f = S[fkey] || 'all'; return f === 'all' || (f === 'done') === !!isDone(x); };
  const tabs = h('div', {class: 'chips ptabs'}, POSTER_LISTS.map(([k, l]) => h('a', {class: 'chip' + (k === which ? ' on' : ''), href: '#/posters' + (k ? '/' + k : ''), 'aria-current': k === which ? 'page' : null}, l)));
  const grid = h('div', {class: 'grid'});
  const tile = (key, title, sub, poster, saved) => h('a', {class: 'poster' + (saved ? ' complete' : ''), href: '#/posters/' + key},
    poster ? h('img', {src: poster, loading: 'lazy', alt: ''}) : h('div', {class: 'noposter'}, title),
    saved ? h('span', {class: 'badge done', title: 'Poster set complete'}, '✓') : null,
    h('div', {class: 'meta'}, h('div', {class: 't', title}, title), sub ? h('div', {class: 'muted small'}, sub) : null));
  if (!which) {  // TV: the shows Sonarr knows
    const got = await seriesReq, shows = got instanceof Error ? [] : got;
    if (got instanceof Error) grid.replaceChildren(h('p', {class: 'muted'}, got.message));
    const q = h('input', {type: 'search', placeholder: 'Find a show…', value: S.pq || '', oninput: e => { S.pq = e.target.value; draw(); }});
    const chips = h('div', {class: 'setwrap'}), isDone = s => s.poster_set?.complete;
    const draw = () => { const t = (S.pq || '').toLowerCase();
      chips.replaceChildren(setChips(shows, isDone, 'pftv', draw));
      const list = shows.filter(s => !t || s.title.toLowerCase().includes(t)).filter(keep('pftv', isDone));
      grid.replaceChildren(...list.map(s => tile('tv-' + s.id, s.title, [s.year, s.poster_set && !s.poster_set.complete && s.poster_set.done ? `${s.poster_set.done} of ${s.poster_set.total} done` : null].filter(Boolean).join(' · '),
        s.poster ? s.thumb || rimg(s.poster) : null, isDone(s))));
      if (shows.length && !list.length) grid.replaceChildren(h('p', {class: 'muted'}, t ? 'No shows match.' : S.pftv === 'done' ? 'No poster set is marked complete yet.' : 'Every show’s poster set is complete.')) };
    v.replaceChildren(h('div', {class: 'pagehead'}, h('h1', {}, 'Posters')), arrNote(), h('div', {class: 'toolbar'}, tabs, clearable(q), chips), grid);
    return draw();
  }
  // movies and collections: Radarr's (when it's connected), with whether each poster is saved yet;
  // TMDB search for anything Radarr doesn't have
  const kind = which === 'movies' ? 'movie' : 'collection', word = kind === 'movie' ? 'movie' : 'collection';
  v.replaceChildren(h('div', {class: 'pagehead'}, h('h1', {}, 'Posters')), h('div', {class: 'toolbar'}, tabs), spinner(kind === 'movie' ? 'Asking Radarr…' : 'Loading…'));
  let lib = {radarr: false, items: []}, libErr = '';
  try { lib = await api('/api/poster-library?kind=' + kind); } catch (e) { libErr = e.message; }
  const recent = done.filter(p => p.key.startsWith(kind + '-'));
  const filterKey = 'pf' + kind;
  const q = h('input', {type: 'search', placeholder: lib.radarr ? `Find a ${word}…` : (kind === 'movie' ? 'Movie title…' : 'Collection name…'), value: S['pq' + kind] || '', enterkeyhint: 'search'});
  const chips = h('div', {class: 'setwrap'});
  const note = h('div');
  const drawLib = () => { const t = (S['pq' + kind] = q.value).trim().toLowerCase(), f = S[filterKey] || 'all', isDone = x => x.done;
    chips.replaceChildren(setChips(lib.items, isDone, filterKey, drawLib));
    const list = lib.items.filter(keep(filterKey, isDone)).filter(x => !t || x.title.toLowerCase().includes(t));
    grid.replaceChildren(...list.map(x => tile(x.key, x.title, kind === 'movie' ? x.year : plural(x.movies, 'movie'), /^(\/api\/|https:\/\/)/.test(x.poster || '') ? x.poster : rimg(x.poster), x.done)));
    if (!list.length) grid.replaceChildren(h('p', {class: 'muted'}, t ? ['Not in Radarr. ', h('button', {class: 'ghost small', onclick: searchTmdb}, icon('search'), 'Search TMDB for “' + q.value.trim() + '”')]
      : f === 'todo' ? `Every ${word} is marked complete.` : f === 'done' ? `No ${word} is marked complete yet.` : `Radarr has no ${word}s.`)) };
  const searchTmdb = async () => { const t = q.value.trim(); if (!t) return;
    grid.replaceChildren(spinner('Searching TMDB…'));
    try { const r = await api(`/api/poster-search?kind=${kind}&q=${encodeURIComponent(t)}`);
      grid.replaceChildren(...r.map(x => tile(x.key, x.title, x.year, x.poster, complete(x.key))));
      if (!r.length) grid.replaceChildren(h('p', {class: 'muted'}, 'TMDB found nothing by that name.'));
    } catch (e) { grid.replaceChildren(h('p', {class: 'muted'}, e.message)); } };
  const showRecent = () => grid.replaceChildren(...(recent.length ? recent.map(p => tile(p.key, p.title || p.key, p.saved_at ? 'Saved ' + p.saved_at : 'Not saved yet', p.thumb, complete(p.key)))
    : [h('p', {class: 'muted'}, `Search TMDB for a ${word} to make its poster.`)]));
  if (lib.radarr) {
    q.addEventListener('input', drawLib);
    q.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); drawLib(); } });
    if (lib.backup_set && !lib.backup_ok) note.replaceChildren(h('div', {class: 'warn'}, `${kind === 'movie' ? 'Movies backup' : 'Collections backup'} isn’t connected to CardForge, so its copies can’t be found or saved. Check the folder in Settings → Folders.`));
    v.replaceChildren(h('div', {class: 'pagehead'}, h('h1', {}, 'Posters')), h('div', {class: 'toolbar'}, tabs, clearable(q), chips), note, grid);
    return drawLib();
  }
  // no Radarr (or it didn't answer): TMDB search, with the ones worked on before listed first
  note.replaceChildren(h('div', {class: 'infonote'}, libErr ? `Radarr: ${libErr} Searching TMDB instead.`
    : ['Connect Radarr to list your ' + word + 's here: ', h('a', {href: '#/settings/connections'}, 'Settings → Connections'), '.']));
  q.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); q.value.trim() ? searchTmdb() : showRecent(); } });
  v.replaceChildren(h('div', {class: 'pagehead'}, h('h1', {}, 'Posters')),
    h('div', {class: 'toolbar'}, tabs, h('form', {class: 'psearch', onsubmit: e => { e.preventDefault(); S['pq' + kind] = q.value; q.value.trim() ? searchTmdb() : showRecent(); }}, clearable(q, () => { S['pq' + kind] = ''; showRecent(); }), h('button', {type: 'submit'}, icon('search'), 'Search TMDB'))), note, grid);
  q.value ? searchTmdb() : showRecent();
}

async function posterEditor(key) {
  const v = $('#view');
  v.replaceChildren(pageSpinner());
  let [p, fonts] = await Promise.all([api('/api/poster/' + key), api('/api/fonts').catch(() => ({files: []}))]);
  const d = p.design, isFilm = p.kind === 'movie' || p.kind === 'collection', isTpl = p.kind === 'template';  // isTpl: a poster template, on a sample poster
  const fontNames = () => [...new Set([d.logo.font, d.label.font, ...fonts.files.map(f => f.replace(/\.(ttf|otf|ttc)$/i, ''))].filter(Boolean))];
  const heading = isTpl ? p.name : p.title + (p.label ? ' · ' + p.label : '');
  // ---- preview: drawn by the server; only the newest answer is shown
  const img = h('img', {alt: `Poster for ${heading}`}), gridC = h('canvas', {class: 'gridlines hidden'}), stage = h('div', {class: 'stage pstage holddrag loading'}, img, gridC, h('span', {class: 'spin big stagespin', role: 'status', 'aria-label': 'Loading'}));  // no frame or text until the first poster is drawn
  const loaded = () => { stage.classList.remove('loading'); stage.querySelector('.stagespin')?.remove(); };
  const drawGrid = () => drawGridLines(gridC, p.width, p.height);
  // a position in % of the poster's width or height: with Snap on, to the grid (and the centre within 8 pixels);
  // off, to a tenth of a percent (the title still clicks to the middle across)
  const snapPct = (v, size) => { if (!S.snap) return Math.round(v * 10) / 10;
    const px = v * size / 100; if (Math.abs(px - size / 2) < 8) return 50;
    return Math.round(Math.round(px / S.grid) * S.grid / size * 1000) / 10; };
  const warn = h('div', {class: 'warn hidden'});
  const ps = previewStream('poster', () => refresh(0), stage), psPart = previewStream('poster-part');
  let boxes = {}, pt, reqNo = 0, landing = [];  // landing: dragged elements' pictures, until the redrawn poster arrives (a new drag can start first, so several can wait)
  const pT = previewTimer(ps);
  const refresh = (ms = 120) => { ps.input(); pT(async () => {
    const my = ++reqNo;
    try {
      const wFull = Math.min(1000, Math.round((stage.clientWidth || 500) * Math.min(2, devicePixelRatio || 1)));
      const w = ps.small() ? smallerWidth(wFull) : wFull;
      const r = await ps.ask('/api/poster/preview', {design: d, w});
      if (!r || my !== reqNo) return;
      const blob = await r.blob();
      boxes = JSON.parse(r.headers.get('X-Boxes') || '{}');
      if (d.logo.align && boxes.logo) { const x = Math.round((boxes.logo[0] + boxes.logo[2]) / 2 / p.width * 1000) / 10;  // where the aligned logo's centre landed
        if (x !== d.logo.x) { d.logo.x = x; if (!isTpl) persist(); if ((tab === 'title' || tab === 'design') && !drag) drawTab(); } }
      const ws = JSON.parse(r.headers.get('X-Warnings') || '[]');
      warn.textContent = ws.join('\n'); warn.classList.toggle('hidden', !ws.length);
      showBlob(img, blob); loaded();
      if (landing.length && !drag && !pd) { const gone = landing; landing = []; img.decode().catch(() => {}).then(() => gone.forEach(s => { URL.revokeObjectURL(s.src); s.remove(); })); }
      stage.classList.toggle('empty', !d.art && !d.fixed);  // a complete design (a plugin's kind) draws its own picture: no art to choose
      drawHandles();
    } catch (e) { if (my === reqNo) { loaded(); warn.textContent = e.message; warn.classList.remove('hidden'); } } }, ms); };
  // ---- the design is kept as you go; the poster file is only written by Save poster
  // a poster template is only written when he presses Save (unsaved); a poster's design is kept as you go
  let st, saving = Promise.resolve(), unsaved = false;
  S.unsaved = isTpl ? () => unsaved : null; S.unsavedText = null;
  const persist = () => { clearTimeout(histT); histT = setTimeout(() => commitHist?.(), 500);
    if (isTpl) { unsaved = true; syncSave(); return; } clearTimeout(st); st = setTimeout(flush, 500); };
  const saveBtn0 = h('button', {class: 'primary small', disabled: true, onclick: e => saveTpl(e.currentTarget)}, icon('save'), 'Save template'), saveNote = h('span', {class: 'savebar-t warntext', role: 'status', title: 'Save the template before updating the posters that use it'}, '');
  const updBtn = h('button', {class: 'small', title: 'Apply this template again to every poster that uses it', onclick: e => updateTemplatePosters(p.name, e.currentTarget)}, icon('refresh'), 'Update posters using this template');
  const syncSave = () => { saveBtn0.disabled = !unsaved; updBtn.disabled = unsaved; saveNote.textContent = unsaved ? 'Unsaved changes' : ''; };
  const saveTpl = async btn => { const done = busy(btn, 'Saving…');
    try { const r = await api('/api/poster/' + key, {method: 'PUT', json: {design: d, title: heading, thumb: d.art?.thumb || null}}); unsaved = false; done(); syncSave(); if (isTpl) picRefresh('posters', p.name);
      const lost = r?.missing || [];
      toast(lost.length ? `Template saved. ${lost.length === 1 ? 'A picture file is' : lost.length + ' picture files are'} missing and kept in the template: ${lost.join(', ')}.` : 'Template saved.', lost.length ? 9000 : undefined); }
    catch (e) { done(); toastError(e.message); } };
  const flush = () => { clearTimeout(st); saving = api('/api/poster/' + key, {method: 'PUT', json: {design: d, title: heading, thumb: d.art?.thumb || null}}).catch(e => toastError(e.message)); return saving; };
  const changed = (ms) => { refresh(ms); persist(); };
  // ---- a plugin's complete design (d.fixed._plugin: the plugin that draws this poster; see plugins.js). The plugin brings its Design panel, a
  // piece of the Template tab and the parts of the poster that can be dragged; everything else here is the core's
  const plugSpec = () => d.fixed?._plugin ? CFPlugins.spec(d.fixed._plugin) : null;
  const plugHandle = id => (id && plugSpec()?.posterHandles?.[id]) || null;
  const plugCtx = () => ({d, changed, drawTab, colourIn, slider, get fonts() { return fonts; }, fontWithShow, toast, h, api, isTpl, key, poster: p, fontSel, colour, tick, choice, textIn});
  const plugName = () => d.fixed?._plugin ? CFPlugins.name(d.fixed._plugin) : (d.fixed?._name || d.fixed?._kind || '');
  const plugOff = () => d.fixed && !plugSpec();  // a complete design whose plugin is off, missing or failed: drawn as a grey placeholder
  // ---- Undo / Redo: the design as it was after each change (changes made close together count as one), kept while the editor is open
  const hist = [JSON.stringify(d)]; let hpos = 0, histT;
  const undoBtn = h('button', {class: 'ghost small', disabled: true, 'aria-label': 'Undo', title: 'Undo', onclick: () => stepHist(-1)}, icon('undo'), 'Undo'),
    redoBtn = h('button', {class: 'ghost small', disabled: true, 'aria-label': 'Redo', title: 'Redo', onclick: () => stepHist(1)}, icon('redo'), 'Redo');
  const syncHist = () => { undoBtn.disabled = hpos <= 0; redoBtn.disabled = hpos >= hist.length - 1; };
  const commitHist = () => { clearTimeout(histT); const s = JSON.stringify(d); if (s === hist[hpos]) return syncHist();
    hist.length = hpos + 1; hist.push(s); if (hist.length > 60) hist.shift(); hpos = hist.length - 1; syncHist(); };
  const stepHist = n => { commitHist(); const to = hpos + n; if (to < 0 || to >= hist.length || drag || pd) return;
    hpos = to; const snap = JSON.parse(hist[hpos]);
    for (const k of Object.keys(d)) delete d[k]; Object.assign(d, snap);
    if (selPic && !d[selPic.k]?.[selPic.i]) selPic = null;
    syncHist(); refresh(0); persist(); drawTab(); drawPicHandles(); };
  const histKey = e => { if (!(e.ctrlKey || e.metaKey) || e.altKey || e.key.toLowerCase() !== 'z' || !document.body.contains(stage)) return;
    if (e.target.closest?.('input, textarea, select, [contenteditable]') || document.querySelector('.dialog, .refine')) return;
    e.preventDefault(); stepHist(e.shiftKey ? 1 : -1); };
  document.addEventListener('keydown', histKey);

  // ---- dragging: the title and the label move; elsewhere on the poster, the picture pans (Fill)
  // the selected one (click it, or start dragging it) has a grip on each corner: drag one to resize it. The text, its letter spacing and the
  // width it may take grow and shrink together (the title logo: its width), so its shape never changes.
  let selTxt = null;
  const textGrips = () => ['nw', 'ne', 'se', 'sw'].map(c => h('i', {class: 'grip ' + c, 'data-g': c, title: 'Drag to resize'}));
  const selectTxt = (hd, id) => { if (selTxt === id && hd.classList.contains('sel')) return; selTxt = id;
    $$('.handle.sel', stage).forEach(x => { x.classList.remove('sel'); $$('.grip', x).forEach(g => g.remove()); });
    hd.classList.add('sel'); if (!plugHandle(id)) hd.append(...textGrips()); };  // changed in place: a finger's touch events stop reaching a removed element
  const drawHandles = () => { $$('.handle', stage).forEach(x => x.remove()); drawPicHandles();
    for (const [id, b] of Object.entries(boxes)) { const [x0, y0, x1, y1] = b, sel = id === selTxt;
      stage.append(h('div', {class: 'handle txt' + (sel ? ' sel' : ''), 'data-id': id, title: id === 'logo' ? 'Drag to move the title' : plugHandle(id) ? plugHandle(id).title || 'Drag to move this' : id.startsWith('text') ? 'Drag to move this text' : 'Drag to move the label',
        style: {left: (x0 - 6) / p.width * 100 + '%', top: (y0 - 6) / p.height * 100 + '%', width: (x1 - x0 + 12) / p.width * 100 + '%', height: (y1 - y0 + 12) / p.height * 100 + '%'}}, sel && !plugHandle(id) ? textGrips() : null)); } };
  let drag = null;
  // ---- a poster template's pictures (template editor): select one in the poster or the Layers list, drag it to move it,
  // drag a corner or edge to resize it (its shape never changes). While it moves, only its own picture follows the pointer; the poster is drawn once on letting go
  let selPic = null, pd = null;  // selPic: {k: 'overlays' | 'logos', i}
  const pctBox = b => ({left: b[0] / p.width * 100 + '%', top: b[1] / p.height * 100 + '%', width: b[2] / p.width * 100 + '%', height: b[3] / p.height * 100 + '%'});
  // the pictures drawn on the poster: of the logos, only the one on the poster
  const shownPics = () => [...(d.overlays || []).map((o, i) => ({k: 'overlays', i, o})), ...(d.logos || []).map((o, i) => ({k: 'logos', i, o}))]
    .filter(x => !x.o.hidden && (x.k === 'overlays' ? !(d.sample?.kind && x.o.kinds && !x.o.kinds.includes(d.sample.kind)) : x.o.image === d.corner?.image));
  const drawPicHandles = () => { $$('.phandle', stage).forEach(x => x.remove()); if (!isTpl && tab !== 'layers') return;  // a poster's own pictures can be moved while its Layers tab is open
    for (const {k, i, o} of shownPics()) { const sel = selPic?.k === k && selPic.i === i, big = o.box[2] * o.box[3] > .5 * p.width * p.height;
      const hd = h('div', {class: 'phandle' + (sel ? ' sel' : '') + (big && !sel ? ' big' : ''), 'data-k': k, 'data-i': i, title: (o.name || 'Picture') + (o.locked ? ': locked' : sel ? '' : ': click to select'), style: {...pctBox(o.box), transform: turnCss(o)}},
        sel && !o.locked ? gripEls(true) : null);
      if (sel && !o.locked) { const sc = (stage.clientHeight || 1) / p.height, th = (o.angle || 0) * Math.PI / 180, mx = matchMedia('(pointer:coarse)').matches ? 52 : 44,  // is the turn grip still on the poster? If not, it goes below the picture
          at = up => { const v = up * (o.box[3] / 2 * sc + mx); return [(o.box[0] + o.box[2] / 2) * sc - v * Math.sin(th), (o.box[1] + o.box[3] / 2) * sc + v * Math.cos(th)]; },
          [gx, gy] = at(-1); if (gy < 12 || gx < 12 || gx > p.width * sc - 12) hd.querySelector('.grip.rot')?.classList.add('below'); }
      stage.append(hd); } };
  const liftPic = mine => {
    const w = Math.min(1000, Math.round((stage.clientWidth || 500) * Math.min(2, devicePixelRatio || 1)));
    const without = JSON.parse(JSON.stringify(d));
    if (mine.k === 'overlays') without.overlays[mine.i].hidden = true; else without.corner = null;
    const c = h('img', {class: 'dragsnap picsnap', src: fileUrl(mine.o.image), alt: ''});
    Object.assign(c.style, pctBox(mine.box0), {transform: turnCss(mine.o)}); c.dataset.pic = mine.k + mine.i;
    landing = landing.filter(s => { const same = s.dataset.pic === c.dataset.pic; if (same) s.remove(); return !same; });  // this picture's last drag is still waiting for its redraw: it's being dragged again now
    stage.append(c); mine.snap = c;
    pT.clear(); reqNo++; ps.cancel();  // a preview on its way would put the picture back
    ps.ask('/api/poster/preview', {design: without, w}).then(r => r?.blob()).then(b => {
      if (pd !== mine || !b) return; showBlob(img, b); }).catch(() => {});
  };
  // pressing a picture: with a mouse, it's selected and a drag starts at once; with a finger, a tap selects it and the
  // selected picture moves after a short hold (a swipe still scrolls the page). A grip resizes straight away, either way
  let lastTurnPress = 0;
  const startPic = (hd, e) => {
    const k = hd.dataset.k, i = +hd.dataset.i, o = d[k][i], g = e.target?.closest?.('.grip')?.dataset.g || 'move';
    const same = selPic?.k === k && selPic.i === i;  // already selected: the handle under the finger is left alone (a finger's touch events stop reaching the page if its element is removed, and then the page scrolls)
    selPic = {k, i};
    if (g === 'rot') { const now = Date.now(), twice = now - lastTurnPress < 400; lastTurnPress = twice ? 0 : now;  // pressing the turn grip twice quickly: straight again
      if (twice) { if (o.angle) { delete o.angle; if (k === 'logos') syncCorner(); persist(); refresh(0); drawPicHandles(); if (tab === 'layers') drawTab(); } return false; } }
    if (o.locked) { if (!same) { drawPicHandles(); if (tab === 'layers') drawTab(); } return false; }  // locked: it can be selected, but not moved, resized or turned
    try { stage.setPointerCapture(e.pointerId); } catch {}
    pd = {k, i, o, g, x: e.clientX, y: e.clientY, box0: [...o.box], angle0: o.angle || 0};
    if (g === 'rot') { const r = stage.getBoundingClientRect(); pd.a0 = pointAngle(pd, e, r) - pd.angle0; }
    if (!same) { drawPicHandles(); if (tab === 'layers') drawTab(); }
    pd.hd = stage.querySelector('.phandle.sel'); liftPic(pd); return true; };
  holdDrag(stage, {sel: '.phandle', busy: () => !!pd, ignore: e => !e.target.closest('.phandle'), instant: e => !!e.target.closest('.grip'),
    canHold: hd => !!hd && selPic?.k === hd.dataset.k && selPic.i === +hd.dataset.i,
    begin: (hd, e) => hd ? startPic(hd, e) : false,
    mouse: (hd, e) => { if (startPic(hd, e)) e.preventDefault(); },
    held: h0 => h0.hd?.classList.add('grab'), released: h0 => h0.hd?.classList.remove('grab'),
    tap: hd => { if (hd) selectPic(hd.dataset.k, +hd.dataset.i); }});
  // the direction from a picture's middle to the pointer, in degrees clockwise from straight up (where the turn grip sits)
  const pointAngle = (m, e, r) => { const cx = (m.box0[0] + m.box0[2] / 2) / p.width * r.width + r.left, cy = (m.box0[1] + m.box0[3] / 2) / p.height * r.height + r.top;
    return Math.atan2(e.clientY - cy, e.clientX - cx) * 180 / Math.PI + 90; };
  const showTurn = (m, a) => { let t = stage.querySelector('.turnread'); if (a == null) { t?.remove(); return; }
    if (!t) stage.append(t = h('div', {class: 'turnread'}));
    t.textContent = Math.round(a * 10) / 10 + '°'; Object.assign(t.style, {left: (m.box0[0] + m.box0[2] / 2) / p.width * 100 + '%', top: (m.box0[1] + m.box0[3] / 2) / p.height * 100 + '%'}); };
  stage.addEventListener('pointermove', e => { if (!pd) return;
    const r = stage.getBoundingClientRect(), kx = p.width / r.width, dx = (e.clientX - pd.x) * kx, dy = (e.clientY - pd.y) * p.height / r.height;
    if (pd.g === 'rot') {  // turn about the middle: Shift in 15° steps, else (Snap on) it clicks to straight and square within 3°
      let a = ((pointAngle(pd, e, r) - pd.a0 + 540) % 360) - 180;
      if (e.shiftKey) a = Math.round(a / 15) * 15; else if (S.snap) { const q = Math.round(a / 90) * 90; if (Math.abs(a - q) < 3) a = q; }
      a = Math.round(a * 10) / 10; if (a === 180) a = -180;
      pd.angle = a; showTurn(pd, a); const mine = pd;
      nextFrame(() => { if (pd === mine) for (const el of [mine.snap, mine.hd]) if (el) el.style.transform = turnCss({angle: a}); }); return; }
    const ang = pd.angle0, rad = ang * Math.PI / 180, cs = Math.cos(rad), sn0 = Math.sin(rad);
    const others = shownPics().filter(x => x.o !== pd.o).map(x => turnedBox(x.o.box, x.o.angle || 0));
    if (pd.g === 'move') { const [x, y, w, hh] = pd.box0, bb = turnedBox(pd.box0, ang),
        gd = !S.snap ? null : guideSet(p.width, p.height, others, 6 * kx),
        sn = snapMove([bb[0] + dx, bb[1] + dy, bb[2], bb[3]], gd), b = [x + sn.box[0] - bb[0], y + sn.box[1] - bb[1], w, hh];
      if (S.snap) { if (!sn.hitX) b[0] = Math.round(b[0] / S.grid) * S.grid; if (!sn.hitY) b[1] = Math.round(b[1] / S.grid) * S.grid; }
      pd.box = b; showGuides(stage, p.width, p.height, sn.gx, sn.gy); }
    else {  // a turned picture: the pointer's move is taken along the picture's own sides, and the corner or edge opposite the one held stays where it is on screen
      const ldx = dx * cs + dy * sn0, ldy = -dx * sn0 + dy * cs, gd = !S.snap || ang % 180 ? null : guideSet(p.width, p.height, others, 6 * kx),
        rz = resizeBox(pd.box0, pd.g, ldx, ldy, gd);
      if (ang) { const [x, y, w, hh] = pd.box0, ax = rz.ax - (x + w / 2), ay = rz.ay - (y + hh / 2), k1 = 1 - rz.f,
          cx = x + w / 2 + (ax * cs - ay * sn0) * k1, cy = y + hh / 2 + (ax * sn0 + ay * cs) * k1;
        pd.box = [cx - w * rz.f / 2, cy - hh * rz.f / 2, w * rz.f, hh * rz.f]; showGuides(stage, p.width, p.height); }
      else { pd.box = rz.box; showGuides(stage, p.width, p.height, rz.gx, rz.gy); } }
    showGaps(stage, p.width, p.height, turnedBox(pd.box, ang), others);
    const mine = pd, bx = pd.box; nextFrame(() => { if (pd === mine) for (const el of [mine.snap, mine.hd]) if (el) Object.assign(el.style, pctBox(bx)); }); });
  const dropPic = () => { if (!pd) return; const was = pd; pd = null; showGuides(stage, p.width, p.height); showGaps(stage); showTurn(was, null);
    if (was.box) was.o.box = was.box.map(v => Math.round(v * 10) / 10);
    if (was.angle != null) { if (was.angle) was.o.angle = was.angle; else delete was.o.angle; }
    if (was.k === 'logos') syncCorner();
    persist(); if (was.snap) landing.push(was.snap); refresh(0); drawPicHandles(); if (tab === 'layers') drawTab(); };
  stage.addEventListener('pointerup', dropPic); stage.addEventListener('pointercancel', dropPic);
  // the title or label is lifted off the poster while it's dragged: the poster without it, and the element by itself
  // (see-through, from the server) following the pointer at full speed; the real poster is drawn once on letting go
  const lift = mine => {
    const w = Math.min(1000, Math.round((stage.clientWidth || 500) * Math.min(2, devicePixelRatio || 1)));
    const design = JSON.parse(JSON.stringify(d)), without = JSON.parse(JSON.stringify(d));
    if (mine.id === 'logo') without.logo.style = 'none'; else if (mine.id.startsWith('text')) without.texts[+mine.id.slice(4)].hidden = true; else without.label.on = false;
    psPart.ask('/api/poster/preview-part', {design, w, only: mine.id}).then(async res => {
      if (!res) return;  // replaced by a newer one
      const c = await dragSnapshot(res, p.width, p.height);
      if (drag !== mine) return URL.revokeObjectURL(c.src);  // already let go
      c.style.transform = mine.t || '';
      stage.append(c); mine.snap = c;
      ps.ask('/api/poster/preview', {design: without, w}).then(r => r?.blob()).then(b => {  // the poster without it, underneath
        if (drag !== mine || !b) return; showBlob(img, b); }).catch(() => {});
    }).catch(() => {});  // can't be lifted: the border moves and the poster redraws, as before
  };
  // resizing the title, label or an extra text from a corner grip: it grows or shrinks about its middle by how far the pointer is from the
  // middle now, against when the grip was pressed. Like a drag, the element is lifted off the poster and scaled on screen; the poster is drawn once on letting go
  const startResize = (hd, id, e) => {
    const el = id === 'logo' ? d.logo : id.startsWith('text') ? d.texts?.[+id.slice(4)] : d.label, bb = boxes[id]; if (!el || !bb) return false;
    try { stage.setPointerCapture(e.pointerId); } catch {}
    const r = stage.getBoundingClientRect(), cx = (bb[0] + bb[2]) / 2, cy = (bb[1] + bb[3]) / 2, bbw = bb[2] - bb[0],
      isImg = id === 'logo' && el.style === 'image', hasW = id !== 'label', width0 = hasW ? +(el.width ?? (id === 'logo' ? 72 : 80)) : null,
      [sMin, sMax] = id === 'logo' ? [30, 320] : id === 'label' ? [12, 140] : [8, 300];
    const dist0 = Math.max(10, Math.hypot((e.clientX - r.left) * p.width / r.width - cx, (e.clientY - r.top) * p.height / r.height - cy));
    drag = {id, hd, bb: [...bb], lifted: true, rz: {el, cx, cy, dist0, bbw, isImg, hasW, width0, size0: isImg ? null : +(el.size ?? 100), spacing0: +(el.spacing || 0), sMin, sMax,
      wMin: id === 'logo' ? 20 : 10, limited: hasW && !isImg && bbw >= .96 * width0 / 100 * p.width}};  // limited: the text is being held to its width (drawn smaller than its Size)
    pT.clear(); reqNo++; ps.cancel(); lift(drag);
    return true; };
  const resizeMove = e => { const z = drag.rz, r = stage.getBoundingClientRect(), W = p.width;
    let f = Math.hypot((e.clientX - r.left) * W / r.width - z.cx, (e.clientY - r.top) * p.height / r.height - z.cy) / z.dist0;
    const lo = [.05], hi = [20];
    if (z.size0 != null) { lo.push(z.sMin / z.size0); hi.push(z.sMax / z.size0); }
    if (z.isImg) { lo.push(20 / z.width0); hi.push(100 / z.width0); }
    else if (z.hasW) { hi.push(W / z.bbw); if (z.limited) lo.push(z.wMin / 100 * W / z.bbw); }  // never wider than the poster
    const fmin = Math.max(...lo), fmax = Math.min(...hi); f = fmin > fmax ? 1 : Math.max(fmin, Math.min(fmax, f));
    if (z.size0 != null) z.el.size = Math.round(z.size0 * f);
    if (z.spacing0) z.el.spacing = Math.min(60, Math.round(z.spacing0 * f));
    if (z.hasW) z.el.width = Math.round(z.isImg ? z.width0 * f : z.limited ? z.bbw * f / W * 100 : Math.max(z.width0, z.bbw * f / W * 100));
    const [x0, y0, x1, y1] = drag.bb, sx = v => z.cx + (v - z.cx) * f, sy = v => z.cy + (v - z.cy) * f;
    Object.assign(drag.hd.style, {left: (sx(x0) - 6) / W * 100 + '%', top: (sy(y0) - 6) / p.height * 100 + '%', width: (sx(x1) - sx(x0) + 12) / W * 100 + '%', height: (sy(y1) - sy(y0) + 12) / p.height * 100 + '%'});
    drag.t = `scale(${f})`;
    const c = drag.snap; if (c) { if (!c.dataset.o && c.naturalWidth) { const L = parseFloat(c.style.left) / 100 * W, T = parseFloat(c.style.top) / 100 * p.height, w = parseFloat(c.style.width) / 100 * W, hh = w * c.naturalHeight / c.naturalWidth;
        c.style.transformOrigin = `${(z.cx - L) / w * 100}% ${(z.cy - T) / hh * 100}%`; c.dataset.o = 1; }
      c.style.transform = drag.t; } };
  // pressing the title or label drags it; pressing elsewhere (art in Fill mode) pans the picture. With a finger, a swipe
  // scrolls the page: a drag starts only after a short hold without moving (as in the template editor)
  const begin = (hd, e) => {
    const id = hd?.dataset.id;
    if (!hd && (isTpl || d.fixed || !d.art || d.fit.mode !== 'fill')) return false;
    const ph = plugHandle(id);
    if (id && !ph && e.target?.closest?.('.grip')) return startResize(hd, id, e);
    if (id) selectTxt(hd, id);
    try { stage.setPointerCapture(e.pointerId); } catch {}
    const tx0 = id?.startsWith('text') ? d.texts?.[+id.slice(4)] : null;
    drag = {id, hd, x: e.clientX, y: e.clientY, ox: id === 'logo' ? d.logo.x : tx0 ? tx0.x : d.fit.x || 0, oy: id === 'logo' ? d.logo.y : id === 'label' ? d.label.y : tx0 ? tx0.y : d.fit.y || 0, bb: id && boxes[id] ? [...boxes[id]] : null};
    if (ph) { const [ox, oy] = ph.start(plugCtx()); drag.ox = ox; drag.oy = oy; drag.pl = ph; }  // a plugin's part: moved in poster pixels, redrawn as it goes
    else if (id) { drag.lifted = true; pT.clear(); reqNo++; ps.cancel(); lift(drag); }  // a preview on its way would put the element back
    return true; };
  holdDrag(stage, {busy: () => !!drag, ignore: e => e.target.closest('.phandle'),  // a template picture has its own handler
    instant: e => !!e.target.closest('.handle .grip'), tap: hd => { if (hd?.dataset.id) selectTxt(hd, hd.dataset.id); },
    begin,
    mouse: (hd, e) => { if (begin(hd, e)) e.preventDefault(); },
    held: h0 => { h0.hd?.classList.add('grab'); stage.classList.toggle('pan', !h0.hd); },
    released: h0 => { h0.hd?.classList.remove('grab'); stage.classList.remove('pan'); }});
  stage.addEventListener('pointermove', e => { if (!drag) return; if (drag.rz) return resizeMove(e);
    const r = stage.getBoundingClientRect(), dx = (e.clientX - drag.x) / r.width, dy = (e.clientY - drag.y) / r.height;
    const clamp = (v, a, b) => Math.max(a, Math.min(b, v)), r1 = v => Math.round(v * 10) / 10;
    // the title and label also click to the poster's edges and middle and to the pictures' and each other's edges and middles
    let gs = null;
    if (drag.id && !drag.pl && drag.bb && S.snap) { const bb = drag.bb, free = (drag.id === 'logo' && !d.logo.align) || drag.id.startsWith('text'), sx = free ? dx * p.width : 0,
        others = [...shownPics().map(x => turnedBox(x.o.box, x.o.angle || 0)), ...Object.entries(boxes).filter(([id, b]) => id !== drag.id && b).map(([, b]) => [b[0], b[1], b[2] - b[0], b[3] - b[1]])];
      gs = snapMove([bb[0] + sx, bb[1] + dy * p.height, bb[2] - bb[0], bb[3] - bb[1]], guideSet(p.width, p.height, others, 6 * p.width / r.width));
      if (!free) gs.gx = null; showGuides(stage, p.width, p.height, gs.gx, gs.gy);
      showGaps(stage, p.width, p.height, gs.box, others); }
    const hitY = gs?.hitY ? r1((drag.oy + (gs.box[1] - drag.bb[1]) / p.height * 100)) : null;
    if (drag.id === 'logo') { let x = gs?.hitX && !d.logo.align ? r1(drag.ox + (gs.box[0] - drag.bb[0]) / p.width * 100) : snapPct(clamp(drag.ox + dx * 100, 0, 100), p.width); if (!S.snap && Math.abs(x - 50) < 1.5) x = 50;  // clicks to the middle
      if (d.logo.align && Math.abs(e.clientX - drag.x) > 3) d.logo.align = null;  // moved sideways: no longer aligned
      if (!d.logo.align) d.logo.x = x;
      d.logo.y = hitY ?? snapPct(clamp(drag.oy + dy * 100, 0, 100), p.height); }
    else if (drag.pl) drag.pl.move(plugCtx(), Math.round(clamp(drag.ox + dx * p.width, 0, p.width)), Math.round(clamp(drag.oy + dy * p.height, 0, p.height)));
    else if (drag.id === 'label') d.label.y = hitY ?? snapPct(clamp(drag.oy + dy * 100, 0, 100), p.height);
    else if (drag.id?.startsWith('text')) { const tx = d.texts[+drag.id.slice(4)];  // an extra text moves freely, across as well as down
      let x = gs?.hitX ? r1(drag.ox + (gs.box[0] - drag.bb[0]) / p.width * 100) : snapPct(clamp(drag.ox + dx * 100, 0, 100), p.width); if (!S.snap && Math.abs(x - 50) < 1.5) x = 50;
      tx.x = x; tx.y = hitY ?? snapPct(clamp(drag.oy + dy * 100, 0, 100), p.height); }
    else d.fit = {...d.fit, x: clamp(drag.ox - dx * 2, -1, 1), y: clamp(drag.oy - dy * 2, -1, 1)};
    if (drag.id && !drag.pl) {  // the element (and its border) moves to where it will land, grid snapping included
      const dt = drag.id.startsWith('text') ? d.texts[+drag.id.slice(4)] : null;
      const tx = drag.id === 'logo' && !d.logo.align ? (d.logo.x - drag.ox) / 100 * r.width : dt ? (dt.x - drag.ox) / 100 * r.width : 0;
      const ty = ((drag.id === 'logo' ? d.logo.y : dt ? dt.y : d.label.y) - drag.oy) / 100 * r.height;
      drag.t = `translate(${tx}px, ${ty}px)`;
      if (drag.hd) drag.hd.style.transform = drag.t;
      if (drag.snap) drag.snap.style.transform = drag.t;
    }
    if (!drag.lifted) refresh(80); });
  const drop = () => { if (!drag) return; const was = drag; drag = null; showGuides(stage, p.width, p.height); showGaps(stage); persist(); drawTab();
    if (was.lifted) { if (was.snap) landing.push(was.snap); refresh(0); } };  // the lifted element stays until the redrawn poster is in
  stage.addEventListener('pointerup', drop); stage.addEventListener('pointercancel', drop);
  stage.addEventListener('wheel', e => { if (isTpl || !d.art || d.fit.mode !== 'fill') return; e.preventDefault();
    d.fit = {...d.fit, zoom: Math.max(.1, Math.min(3, (d.fit.zoom || 1) - e.deltaY / 800))}; changed(60); drawTab(); }, {passive: false});

  // ---- Layers (template editor): the template's pictures, the one drawn last (on top) first; show or hide, order, remove, add
  const picItem = () => selPic ? d[selPic.k]?.[selPic.i] : null;
  const syncCorner = () => { const lg = (d.logos || []).find(x => !x.hidden); d.corner = lg ? {name: lg.name, image: lg.image, box: lg.box, ...(lg.angle ? {angle: lg.angle} : {}), ...(lg.opacity != null ? {opacity: lg.opacity} : {}), ...(lg.blend ? {blend: lg.blend} : {}), ...(lg.shadow ? {shadow: lg.shadow} : {})} : null; };
  const selectPic = (k, i) => { selPic = {k, i}; drawTab(); drawPicHandles(); };
  const addPicture = async () => {
    const [f] = await pickFile('.png,.jpg,.jpeg,.webp'); if (!f) return;
    const fd = new FormData(); fd.append('file', f);
    try { const o = await api(`/api/poster-templates/${encodeURIComponent(p.name)}/picture`, {method: 'POST', body: fd});
      (d.overlays ||= []).push(o); selPic = {k: 'overlays', i: d.overlays.length - 1}; changed(0); drawTab(); drawPicHandles(); toast(`Added “${o.name}”`);
    } catch (e) { toastError(e.message); } };
  // ---- drag a picture (or the gradient line) up or down the list to change the order
  const commitOrder = (list, rows) => {  // rows: the list's rows in their new order, top first
    const ov = d.overlays || [], isPic = r => r.dataset.kind === 'pic';
    const gi = rows.findIndex(r => r.dataset.kind === 'grad'), picked = selPic?.k === 'overlays' ? ov[selPic.i] : null;
    const top = rows.filter(isPic).map(r => ov[+r.dataset.i]), next = top.slice().reverse();  // the list shows the top picture first
    const at = gi < 0 ? null : rows.slice(gi + 1).filter(isPic).length;
    if (next.every((o, i) => o === ov[i]) && (at === null || at === gradAt())) return drawTab();
    d.overlays = next;
    if (at !== null) { if (at === next.length && d.gradient.at == null) delete d.gradient.at; else d.gradient.at = at; }
    if (picked) selPic = {k: 'overlays', i: next.indexOf(picked)};
    changed(0); drawTab(); drawPicHandles(); };
  const gradOn = () => !!d.gradient?.on, gradAt = () => { const n = (d.overlays || []).length; return d.gradient?.at == null ? n : Math.max(0, Math.min(n, d.gradient.at)); };
  const gradRow = () =>
    h('div', {class: 'laygrad', 'data-kind': 'grad', role: 'separator', 'aria-label': 'The gradient sits here: pictures above it are drawn over it, pictures below it under it'},
      gripBtn('the gradient line'), h('span', {class: 'gline'}), h('span', {class: 'glabel'}, 'Gradient'), h('span', {class: 'gline'}));
  const picRow = (k, i) => { const o = d[k][i], sel = selPic?.k === k && selPic.i === i, name = o.name || 'Picture ' + (i + 1);
    const touch = () => { if (k === 'logos') syncCorner(); changed(0); drawTab(); drawPicHandles(); };
    const btn = (title, ic, fn, extra = {}) => h('button', {class: 'ghost small iconbtn', title, 'aria-label': `${title}: ${name}`, onclick: e => { e.stopPropagation(); fn(); }, ...extra}, icon(ic));
    return h('div', {class: 'layrow' + (sel ? ' sel' : '') + (o.hidden ? ' off' : ''), 'data-kind': k === 'overlays' ? 'pic' : null, 'data-i': i, onclick: () => selectPic(k, i)},
      k === 'overlays' ? gripBtn(name) : null,
      btn(o.hidden ? 'Show' : 'Hide', o.hidden ? 'eyeoff' : 'eye', () => { o.hidden = !o.hidden; touch(); }, {'aria-pressed': String(!o.hidden)}),
      h('img', {class: 'laythumb', src: thumb(o.image, 96) + '&alpha=true', alt: '', loading: 'lazy'}),
      h('span', {class: 'grow layname'}, name, o.mask ? h('small', {class: 'muted'}, ' · cut out') : null, o.kinds ? h('small', {class: 'muted'}, ' · ' + o.kinds.join(', ')) : null),
      btn(o.locked ? 'Unlock' : 'Lock', o.locked ? 'lock' : 'unlock', () => { if (o.locked) delete o.locked; else o.locked = true; touch(); }, {'aria-pressed': String(!!o.locked), class: 'ghost small iconbtn' + (o.locked ? ' lockon' : '')}),
      btn('Rename', 'pencil', async () => {
        const v = await askText(k === 'logos' ? 'Name for this network logo:' : 'Name for this picture (leave blank for the standard name):', o.name || '', {ok: 'Rename'});
        if (v === null) return; const n = v.trim().slice(0, 80);
        if (!n && k === 'logos') return toast('A network logo needs a name: it is matched to the show’s network.', 5000);
        if (n) o.name = n; else delete o.name;
        if (k === 'logos') syncCorner(); changed(0); drawTab(); }),
      btn('Remove', 'trash', async () => {
        if (!await ask(`Remove “${name}” from the template? Its picture file stays in the template’s folder.`, {ok: 'Remove', danger: true})) return;
        if (k === 'overlays' && d.gradient?.at != null && i < d.gradient.at) d.gradient.at--;  // the gradient keeps its place among the rest
        d[k].splice(i, 1); selPic = null; touch(); })); };
  const boxFields = () => { const o = picItem();
    if (!o) return h('p', {class: 'muted small'}, 'Select a picture here or on the poster to move or resize it: drag it, drag a corner or edge to resize it, drag the round grip above it to turn it, or type its place below. On a touch screen, tap it, then touch and hold to move it.');
    const f = (label, idx) => h('label', {class: 'fld'}, label, h('input', {type: 'number', step: '1', inputmode: 'decimal', value: Math.round(o.box[idx] * 10) / 10, 'aria-label': `${o.name || 'Picture'} ${label}`,
      onchange: e => { const v = parseFloat(e.target.value); if (isNaN(v)) return;
        if (idx > 1) { const [,, w0, h0] = o.box, f = Math.max(v, 1) / o.box[idx], min = Math.max(1 / w0, 1 / h0);  // Width and Height scale the picture together: its shape never changes
          const k = Math.max(f, min); o.box[2] = w0 * k; o.box[3] = h0 * k; for (const j of [2, 3]) o.box[j] = Math.round(o.box[j] * 100) / 100; }
        else o.box[idx] = v;
        if (selPic.k === 'logos') syncCorner(); changed(0); drawTab(); drawPicHandles(); }}));
    const turn = h('label', {class: 'fld'}, 'Turn (°)', h('input', {type: 'number', step: '1', inputmode: 'decimal', value: o.angle || 0, 'aria-label': `${o.name || 'Picture'} turn in degrees`,
      onchange: e => { const v = parseFloat(e.target.value); if (isNaN(v)) return; const a = Math.round((((v + 180) % 360 + 360) % 360 - 180) * 10) / 10; if (a) o.angle = a; else delete o.angle;
        e.target.value = a; if (selPic.k === 'logos') syncCorner(); changed(0); drawPicHandles(); }}));
    // how it blends with what is under it, and how see-through it is (stored only when not the plain look)
    const blend = h('label', {class: 'fld'}, 'Blend', h('select', {'aria-label': `${o.name || 'Picture'} blend`,
      onchange: e => { if (e.target.value === 'normal') delete o.blend; else o.blend = e.target.value; if (selPic.k === 'logos') syncCorner(); changed(0); }},
      [['normal', 'Normal'], ['multiply', 'Multiply'], ['screen', 'Screen'], ['overlay', 'Overlay'], ['hard_light', 'Hard light']]
        .map(([v, l]) => h('option', {value: v, selected: v === (o.blend || 'normal')}, l))));
    const opac = h('div', {class: 'fld'}, (r => numBox(r, '%', 'Opacity'))(h('input', {type: 'range', min: 0, max: 100, step: 1, value: Math.round((o.opacity ?? 1) * 100), 'aria-label': `${o.name || 'Picture'} opacity`,
      oninput: e => { const v = +e.target.value / 100; if (v >= 1) delete o.opacity; else o.opacity = v; if (selPic.k === 'logos') syncCorner(); changed(80); }})));
    // the kinds of poster it shows on (none picked = all); not for a complete design, which draws its own pictures
    const KINDS = [['show', 'Show'], ['season', 'Season'], ['specials', 'Specials'], ['movie', 'Movie'], ['collection', 'Collection']];
    const kindChips = d.fixed || selPic.k !== 'overlays' ? null : h('div', {class: 'fld'}, h('label', {}, 'Shows on'), h('div', {class: 'chips', role: 'group', 'aria-label': `${o.name || 'Picture'} shows on`},
      KINDS.map(([k, l]) => { const on = !o.kinds || o.kinds.includes(k);
        return h('button', {class: 'chip' + (on ? ' on' : ''), 'aria-pressed': String(on), onclick: () => { const cur = o.kinds ? [...o.kinds] : KINDS.map(x => x[0]); const at = cur.indexOf(k);
          if (at >= 0) { if (cur.length === 1) return toast('A picture needs at least one kind of poster.'); cur.splice(at, 1); } else cur.push(k);
          if (cur.length === KINDS.length) delete o.kinds; else o.kinds = KINDS.map(x => x[0]).filter(x => cur.includes(x)); changed(0); drawTab(); drawPicHandles(); }}, l); })));
    // a drop shadow in the picture's own shape (stored only when on)
    const shOn = h('label', {class: 'swrow plain'}, h('span', {class: 'ticktext'}, 'Drop shadow'), h('input', {type: 'checkbox', role: 'switch', checked: !!o.shadow, 'aria-label': `${o.name || 'Picture'} drop shadow`,
      onchange: e => { if (e.target.checked) o.shadow = {color: '#000000', opacity: 60, blur: 20, distance: 10, angle: 90}; else delete o.shadow; if (selPic.k === 'logos') syncCorner(); changed(0); drawTab(); }}));
    const shBody = o.shadow ? h('div', {}, colour('Colour', o.shadow, 'color'), slider('Opacity', o.shadow, 'opacity', 0, 100, 1, '%'), slider('Blur', o.shadow, 'blur', 0, 80, 1, 'px'),
      slider('Distance', o.shadow, 'distance', 0, 80, 1, 'px'), slider('Angle', o.shadow, 'angle', 0, 360, 1, '°')) : null;
    // Fill poster / Centre: both keep the picture's shape
    const place = fn => { const [x, y, w, hh] = o.box, r = fn(w, hh); o.box = r.map(v => Math.round(v * 10) / 10); delete o.angle; if (selPic.k === 'logos') syncCorner(); changed(0); drawTab(); drawPicHandles(); };
    const fill = h('button', {class: 'ghost small', title: 'Size and centre the picture so it covers the whole poster', onclick: () => place((w, hh) => { const k = Math.max(p.width / w, p.height / hh); return [(p.width - w * k) / 2, (p.height - hh * k) / 2, w * k, hh * k]; })}, 'Fill poster'),
      centre = h('button', {class: 'ghost small', title: 'Centre the picture on the poster, keeping its size', onclick: () => place((w, hh) => [(p.width - w) / 2, (p.height - hh) / 2, w, hh])}, 'Centre');
    return h('div', {}, h('div', {class: 'boxfields'}, f('Left', 0), f('Top', 1), f('Width', 2), f('Height', 3), turn), h('div', {class: 'row wrap'}, fill, centre), h('div', {class: 'stack'}, blend, opac), kindChips, shOn, shBody); };
  // ---- Remove background (template editor): an AI cut-out that runs on the NAS (the model is downloaded once), then a
  // Restore / Erase brush to touch it up by hand
  const removeBg = async btn => {
    const o = picItem(); if (!o) return;
    try {
      let st = await api('/api/cutout/status');
      if (!st.ready) {
        if (!await ask('Removing a background needs a one-time download of the model (about 170 MB). It is kept in CardForge’s data folder and the picture never leaves your computer. Download it now?', {ok: 'Download'})) return;
        const stop = busy(btn, 'Downloading model…');
        try { st = await api('/api/cutout/prepare', {method: 'POST'});
          while (st.state === 'downloading') { await new Promise(r => setTimeout(r, 1000)); st = await api('/api/cutout/status');
            if (st.total) btn.lastChild.textContent = ` Downloading model… ${Math.round(st.done / st.total * 100)}%`; } }
        finally { stop(); }
        if (!st.ready) throw new Error(st.error || 'The model didn’t download.');
      }
      const stop = busy(btn, 'Removing background…');
      try { const r = await api(`/api/poster-templates/${encodeURIComponent(p.name)}/cutout`, {method: 'POST', json: {image: o.original || o.image}});
        Object.assign(o, {image: r.image, original: r.original, mask: r.mask}); if (selPic?.k === 'logos') syncCorner(); changed(0); drawTab(); drawPicHandles();
        toast('Background removed. Use Refine to touch it up by hand.', 5000); }
      finally { stop(); }
    } catch (e) { toastError(e.message); } };
  const restoreOriginal = () => { const o = picItem(); if (!o?.original) return;
    o.image = o.original; delete o.original; delete o.mask; if (selPic?.k === 'logos') syncCorner(); changed(0); drawTab(); drawPicHandles(); toast('The original picture is back.'); };
  const refineCutout = async () => {
    const o = picItem(); if (!o?.mask || !o.original) return;
    const load = src => new Promise((res, rej) => { const im = new Image(); im.onload = () => res(im); im.onerror = () => rej(new Error('Couldn’t load the picture.')); im.src = src; });
    let orig, maskIm; try { [orig, maskIm] = await Promise.all([load(fileUrl(o.original)), load(fileUrl(o.mask))]); } catch (e) { return toastError(e.message); }
    const W0 = orig.naturalWidth, H0 = orig.naturalHeight;
    const maskCv = document.createElement('canvas'); maskCv.width = W0; maskCv.height = H0;
    const mctx = maskCv.getContext('2d', {willReadFrequently: true});
    mctx.drawImage(maskIm, 0, 0, W0, H0);
    { const id = mctx.getImageData(0, 0, W0, H0), a = id.data; for (let q = 0; q < a.length; q += 4) { a[q + 3] = a[q]; a[q] = a[q + 1] = a[q + 2] = 255; } mctx.putImageData(id, 0, 0); }  // the grey mask becomes opacity
    const view = h('canvas', {class: 'refcv'}); view.width = W0; view.height = H0;
    const vctx = view.getContext('2d');
    const paint = (x, y, w, hh) => { x = Math.max(0, Math.floor(x)); y = Math.max(0, Math.floor(y)); w = Math.min(W0 - x, Math.ceil(w)); hh = Math.min(H0 - y, Math.ceil(hh));
      vctx.save(); vctx.beginPath(); vctx.rect(x, y, w, hh); vctx.clip(); vctx.clearRect(x, y, w, hh);
      vctx.drawImage(orig, 0, 0); vctx.globalCompositeOperation = 'destination-in'; vctx.drawImage(maskCv, 0, 0); vctx.restore(); };
    paint(0, 0, W0, H0);
    let tool = 'restore', size = Math.max(8, Math.round(Math.min(W0, H0) / 25)), soft = 30, zoom = 'fit', undo = [], edited = false, back = 0;
    const scroller = h('div', {class: 'refscroll back0'}, view), ring = h('div', {class: 'refring hidden'});
    const fitScale = () => Math.min((scroller.clientWidth - 4) / W0, (scroller.clientHeight - 4) / H0, 1);
    const scale = () => zoom === 'fit' ? fitScale() : zoom;
    const resize = () => {  // keeps the middle of what you're looking at in the middle when the zoom (or the window) changes
      const sr = scroller.getBoundingClientRect(), vr = view.getBoundingClientRect(), cl = v => Math.min(1, Math.max(0, v));
      const fx = vr.width ? cl((sr.left + sr.width / 2 - vr.left) / vr.width) : .5, fy = vr.height ? cl((sr.top + sr.height / 2 - vr.top) / vr.height) : .5, k = scale();
      view.style.width = W0 * k + 'px'; view.style.height = H0 * k + 'px';
      const v2 = view.getBoundingClientRect(); scroller.scrollLeft += v2.left + fx * v2.width - (sr.left + sr.width / 2); scroller.scrollTop += v2.top + fy * v2.height - (sr.top + sr.height / 2); };
    const stamp = (x, y) => { const r = size / 2, g = mctx.createRadialGradient(x, y, r * (1 - Math.max(.05, soft / 100)), x, y, r);
      g.addColorStop(0, 'rgba(255,255,255,1)'); g.addColorStop(1, 'rgba(255,255,255,0)');
      mctx.globalCompositeOperation = tool === 'restore' ? 'source-over' : 'destination-out'; mctx.fillStyle = g; mctx.beginPath(); mctx.arc(x, y, r, 0, 7); mctx.fill(); };
    const OFF = 72;  // on a touch screen the reticle floats this far above the finger, so the finger never hides what is being edited
    const aim = e => [e.clientX, e.clientY - (e.pointerType === 'touch' ? OFF : 0)];
    const at = e => { const [cx, cy] = aim(e), r = view.getBoundingClientRect(); return [(cx - r.left) / r.width * W0, (cy - r.top) / r.height * H0]; };
    let last = null, pan = null; const touches = new Map();  // every finger (or the mouse) that is down, by pointer id
    const stroke = (x, y) => { const [px, py] = last || [x, y], dist = Math.hypot(x - px, y - py), step = Math.max(1, size / 6), n = Math.max(1, Math.ceil(dist / step));
      for (let q = 1; q <= n; q++) stamp(px + (x - px) * q / n, py + (y - py) * q / n);
      const m = size / 2 + 2; paint(Math.min(px, x) - m, Math.min(py, y) - m, Math.abs(x - px) + 2 * m, Math.abs(y - py) + 2 * m); last = [x, y]; };
    const moveRing = e => { if (tool === 'move' || touches.size > 1) return ring.classList.add('hidden');
      const [cx, cy] = aim(e), d2 = size * scale(); Object.assign(ring.style, {left: cx + 'px', top: cy + 'px', width: d2 + 'px', height: d2 + 'px'}); ring.classList.remove('hidden'); };
    const centre = () => { const v = [...touches.values()]; return [v.reduce((a, q) => a + q[0], 0) / v.length, v.reduce((a, q) => a + q[1], 0) / v.length]; };
    const startPan = () => { const [x, y] = centre(); pan = {x, y, l: scroller.scrollLeft, t: scroller.scrollTop}; ring.classList.add('hidden'); };
    view.addEventListener('pointerdown', e => { view.setPointerCapture(e.pointerId); e.preventDefault(); touches.set(e.pointerId, [e.clientX, e.clientY]);
      if (touches.size > 1) { if (last) { const u = undo.pop(); if (u) { mctx.globalCompositeOperation = 'source-over'; mctx.putImageData(u, 0, 0); paint(0, 0, W0, H0); draw(); } last = null; }  // a second finger: that wasn't a stroke, it's a pan
        return startPan(); }
      if (tool === 'move') return startPan();
      undo.push(mctx.getImageData(0, 0, W0, H0)); if (undo.length > 8) undo.shift(); edited = true; last = null; moveRing(e); stroke(...at(e)); draw(); });
    view.addEventListener('pointermove', e => { if (touches.has(e.pointerId)) touches.set(e.pointerId, [e.clientX, e.clientY]);
      if (pan) { const [x, y] = centre(); scroller.scrollLeft = pan.l - (x - pan.x); scroller.scrollTop = pan.t - (y - pan.y); return; }
      moveRing(e); if (last) stroke(...at(e)); });
    const lift = e => { touches.delete(e.pointerId); last = null;
      if (touches.size && (tool === 'move' || touches.size > 1)) startPan(); else pan = null;
      if (e.pointerType === 'touch') ring.classList.add('hidden'); };
    view.addEventListener('pointerup', lift); view.addEventListener('pointercancel', lift); view.addEventListener('pointerleave', () => ring.classList.add('hidden'));
    const chip = (label, on, fn) => h('button', {class: 'chip' + (on ? ' on' : ''), 'aria-pressed': String(on), onclick: fn}, label);
    const bar = h('div', {class: 'refbar'}), bar2 = h('div', {class: 'refbar'});
    const draw = () => {
      bar.replaceChildren(chip('Restore', tool === 'restore', () => { tool = 'restore'; draw(); }), chip('Erase', tool === 'erase', () => { tool = 'erase'; draw(); }), chip('Move', tool === 'move', () => { tool = 'move'; draw(); }),
        h('button', {class: 'ghost small', disabled: !undo.length, onclick: () => { const u = undo.pop(); if (u) { mctx.globalCompositeOperation = 'source-over'; mctx.putImageData(u, 0, 0); paint(0, 0, W0, H0); draw(); } }}, icon('undo'), 'Undo'));
      const rng = (label, min, max, val, fn) => h('label', {class: 'refrange'}, label, h('input', {type: 'range', min, max, value: val, oninput: e => fn(+e.target.value)}));
      bar2.replaceChildren(rng('Size', 4, Math.max(60, Math.round(Math.max(W0, H0) / 6)), size, v => { size = v; }), rng('Soft edge', 5, 100, soft, v => { soft = v; }),
        ...[['fit', 'Fit'], [1, '100%'], [2, '200%'], [4, '400%']].map(([z, l]) => chip(l, zoom === z, () => { zoom = z; resize(); draw(); })),
        h('button', {class: 'ghost small', title: 'Change what shows behind the picture', onclick: () => { back = (back + 1) % 4; scroller.className = 'refscroll back' + back; }}, 'Backdrop')); };
    const layer = h('div', {class: 'refine', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Refine cut-out'});
    const close = () => { window.removeEventListener('keydown', key, true); window.removeEventListener('resize', resize); layer.remove(); };
    const cancel = async () => { if (edited && !await ask('Leave without saving your changes to the cut-out?', {ok: 'Leave', danger: true})) return; close(); };
    function key(e) { if (e.key === 'Escape' && !document.querySelector('.dialog')) { e.preventDefault(); e.stopImmediatePropagation(); cancel(); } }
    const save = async btn => { const stop = busy(btn, 'Saving…');
      try { const blob = await new Promise(res => maskCv.toBlob(res, 'image/png')); const fd = new FormData(); fd.append('file', blob, 'mask.png'); fd.append('original', o.original);
        const r = await api(`/api/poster-templates/${encodeURIComponent(p.name)}/cutout/mask`, {method: 'POST', body: fd});
        Object.assign(o, {image: r.image, mask: r.mask}); if (selPic?.k === 'logos') syncCorner(); close(); changed(0); drawTab(); drawPicHandles(); toast('Cut-out saved.');
      } catch (e) { stop(); toastError(e.message); } };
    layer.append(h('div', {class: 'refhead'}, h('h2', {}, `Refine “${o.name || 'picture'}”`), h('button', {class: 'ghost small', onclick: cancel}, 'Cancel'),
        h('button', {class: 'primary', onclick: e => save(e.currentTarget)}, icon('save'), 'Save cut-out')),
      h('p', {class: 'muted small refhint'}, 'Restore paints the picture back; Erase paints it away. On a touch screen the crosshair floats above your finger and paints where it points. Zoom in for fine edges, and drag with two fingers (or use Move) to pan.'),
      bar, bar2, scroller, ring);
    document.body.append(layer); window.addEventListener('keydown', key, true); window.addEventListener('resize', resize); draw(); resize(); };
  const bgPanel = () => { const o = picItem();
    if (!o) return h('p', {class: 'muted small'}, 'Select a picture to remove its background.');
    return h('div', {class: 'stack'}, h('p', {class: 'muted small'}, o.mask ? 'The background is removed. Refine to touch it up by hand, or put the original back.' : 'Cuts the picture out of its background with a model that runs on your own computer: nothing is sent anywhere.'),
      h('div', {class: 'row wrap'}, h('button', {class: o.mask ? '' : 'primary', onclick: e => removeBg(e.currentTarget)}, o.mask ? 'Remove again' : 'Remove background'),
        o.mask ? h('button', {onclick: refineCutout}, icon('sliders'), 'Refine') : null,
        o.mask ? h('button', {class: 'ghost', onclick: restoreOriginal}, icon('undo'), 'Restore original') : null)); };
  const layersBody = () => {
    const ov = d.overlays || [], lg = d.logos || [];
    return [group('Pictures', isTpl ? h('button', {class: 'small', onclick: addPicture}, icon('plus'), 'Add picture') : null,
        !isTpl ? h('p', {class: 'muted small'}, 'This poster’s own copy of its template’s pictures: changes here are kept for this poster only, and adding the template again replaces them.') : null,
        ov.length || gradOn() ? sortable(h('div', {class: 'laylist'}, [...ov.map((_, i) => ov.length - 1 - i).flatMap(i => gradOn() && gradAt() === i + 1 ? [gradRow(), picRow('overlays', i)] : [picRow('overlays', i)]), ...(gradOn() && gradAt() === 0 ? [gradRow()] : [])]), (rows, list) => commitOrder(list, rows))
          : h('p', {class: 'muted small'}, isTpl ? 'No pictures yet. A PSD’s pictures appear here when it’s imported, or add your own.' : 'This poster has no template pictures. Choose a poster template on the Template tab.')),
      lg.length && isTpl ? group('Network logos', null, h('p', {class: 'muted small'}, 'One is chosen for each show by its network; the poster shows the first one that isn’t hidden.'),
        h('div', {class: 'laylist'}, lg.map((_, i) => picRow('logos', i)))) : null,
      group('Place', null, boxFields()), isTpl ? group('Remove background', null, bgPanel()) : null]; };
  // ---- JSON (template editor): the template's own file, edited by hand and checked before it's saved
  const jsonPanel = () => {
    const ta = h('textarea', {class: 'jsonbox', spellcheck: 'false', autocapitalize: 'none', autocomplete: 'off', wrap: 'off', 'aria-label': 'Template JSON'});
    const err = h('div', {class: 'small bad jsonerr'});
    const enc = encodeURIComponent(p.name);
    const load = async () => { err.textContent = ''; ta.disabled = true;
      try { ta.value = JSON.stringify(await api(`/api/poster-templates/${enc}/json`), null, 2); } catch (e) { err.textContent = e.message; }
      ta.disabled = false; };
    const save = async btn => { err.textContent = '';
      if (unsaved && !await ask('Saving the JSON replaces the template’s file, so changes on the other tabs that you haven’t saved are lost. Save the JSON anyway?', {ok: 'Save JSON', danger: true})) return;
      const done = busy(btn, 'Saving…'); unsaved = false;
      try { const r = await api(`/api/poster-templates/${enc}/json`, {method: 'PUT', json: {text: ta.value}}); done();
        toast('Template JSON saved' + (r.missing_fonts.length ? `\nFonts to add: ${r.missing_fonts.join(', ')}` : ''), 5000);
        picRefresh('posters', p.name); S.tplTab = 'json'; await posterEditor(key);  // the sample poster is drawn again from the saved template
      } catch (e) { done(); err.textContent = e.message; } };
    const format = () => { try { ta.value = JSON.stringify(JSON.parse(ta.value), null, 2); err.textContent = ''; } catch (e) { err.textContent = 'That isn’t valid JSON yet: ' + e.message; } };
    load();
    return h('div', {class: 'stack'},
      h('p', {class: 'muted small'}, 'The template’s own file. Move a style between “title” and “label”, change a picture’s “box” or “hidden”, rename a logo… It’s checked first, so a mistake isn’t saved. “name” stays as it is; pictures are files inside the poster templates folder.'),
      ta, err,
      h('div', {class: 'row wrap'}, h('button', {class: 'primary', onclick: e => save(e.currentTarget)}, icon('save'), 'Save JSON'),
        h('button', {onclick: format}, 'Format'), h('button', {class: 'ghost', onclick: load}, 'Revert')),
      h('p', {class: 'muted small'}, 'This shows the saved template. Changes on the other tabs aren’t part of it until you press Save at the top; Save JSON replaces the file with what’s above.')); };
  // ---- small controls (each change redraws the preview and is kept)
  const slider = (label, obj, k, min, max, step = 1, unit = '', also) => {
    const r = h('input', {type: 'range', min, max, step, value: obj[k], 'aria-label': label, oninput: e => { obj[k] = +e.target.value; also?.(); changed(); }});
    return h('div', {class: 'fld'}, numBox(r, unit)); };
  // the picture's zoom in percent (stored as 1 = 100%): below 100% it's smaller than the poster, and the space
  // around it takes the picture's most common colour
  const zoomPct = () => { const r = h('input', {type: 'range', min: 10, max: 300, step: 1, value: Math.round((d.fit.zoom || 1) * 100), 'aria-label': 'Zoom',
    oninput: e => { d.fit = {...d.fit, zoom: +e.target.value / 100}; changed(); }});
    return h('div', {class: 'fld'}, numBox(r, '%')); };
  const colour = (label, obj, k) => h('div', {class: 'fld'}, h('label', {}, label),
    colourIn(obj[k] || '#000000', v => { obj[k] = v; changed(); }, label));
  const tick = (label, obj, k, redraw) => h('label', {class: 'check'}, h('input', {type: 'checkbox', role: 'switch', checked: !!obj[k], onchange: e => { obj[k] = e.target.checked; changed(0); if (redraw) drawTab(); }}), label);
  const choice = (obj, k, opts, label) => h('div', {class: 'chips', role: 'group', 'aria-label': label}, opts.map(([val, l]) => h('button', {class: 'chip' + (obj[k] === val ? ' on' : ''), 'aria-pressed': String(obj[k] === val),
    onclick: () => { obj[k] = val; changed(0); drawTab(); }}, l)));
  // the font list, with Upload font and Find font beside it (as in the card editor); a font added here is used straight away
  const fontSel = obj => { const useAdded = async added => { fonts = await api('/api/fonts').catch(() => fonts); if (fonts.missing) noteFontsMissing(fonts); if (added?.[0]) obj.font = added[0]; changed(0); drawTab(); };
    return h('div', {class: 'fld'}, h('label', {}, 'Font'), h('select', {onchange: e => { obj.font = e.target.value; changed(0); }},
      fontNames().map(f => h('option', {value: f, selected: f === obj.font}, fontWithShow(fonts, f)))),
      h('div', {class: 'row wrap', style: {margin: '4px 0 0'}},
        h('button', {class: 'ghost small', onclick: async () => { const files = await pickFile('.ttf,.otf,.ttc,.zip', true); if (!files.length) return; const added = [];
          try { for (const f of files) { const fd = new FormData(); fd.append('file', f); added.push(...(await api('/api/fonts', {method: 'POST', body: fd})).added); }
            await useAdded(added); toast('Font uploaded'); } catch (e) { toastError(e.message); } }}, icon('upload'), 'Upload font'),
        h('button', {class: 'ghost small', onclick: () => findFont({template: isTpl ? p.name : '', name: isTpl ? p.name : '', onAdded: useAdded})}, icon('search'), 'Find font'))); };
  const textIn = (label, obj, k, hint) => h('div', {class: 'fld'}, h('label', {}, label), h('input', {value: obj[k] || '', placeholder: hint || '', oninput: e => { obj[k] = e.target.value; changed(); }}));
  const group = (title, on, ...body) => h('div', {class: 'grp'}, h('div', {class: 'hd'}, title, on), ...body);

  // ---- pictures to choose from (fetched once, kept while the editor is open)
  const lists = {};
  const fetchList = (what) => lists[what] ||= api(`/api/poster/${key}/${what}`);
  const pickFrom = async (what, c) => {
    toast('Getting the full-size picture…', 1500);
    try { const r = await api(`/api/poster/${key}/choose`, {method: 'POST', json: {url: c.url, source: c.source === 'fanart.tv' ? 'fanart' : 'tmdb'}});
      if (what === 'art') { d.art = {path: r.path, source: 'tmdb', thumb: c.thumb, url: c.url}; d.fit = {mode: d.fit.mode, zoom: 1, x: 0, y: 0}; }
      else { d.logo.image = r.path; d.logo.image_url = c.url; d.logo.style = 'image'; }
      changed(0); drawTab();
    } catch (e) { toastError(e.message); } };
  const upload = async what => { const [f] = await pickFile(what === 'art' ? 'image/*' : '.png,image/png,image/webp'); if (!f) return;
    const fd = new FormData(); fd.append('file', f);
    try { const r = await api(`/api/poster/${key}/upload`, {method: 'POST', body: fd});
      if (what === 'art') { d.art = {path: r.path, source: 'upload'}; d.fit = {mode: d.fit.mode, zoom: 1, x: 0, y: 0}; } else { d.logo.image = r.path; d.logo.image_url = null; d.logo.style = 'image'; }
      changed(0); drawTab(); } catch (e) { toastError(e.message); } };
  const candGrid = (what, cur) => { const box = h('div', {class: 'cands pcands' + (what === 'logos' ? ' logos' : '')}, h('div', {class: 'note'}, spinner(what === 'logos' ? 'Looking for logos…' : 'Looking on TMDB…')));
    const cand = c => h('button', {class: 'cand' + (c.url === cur ? ' cur' : ''), title: c.label, 'aria-label': c.label, onclick: () => pickFrom(what === 'art' ? 'art' : 'logo', c)},
      h('img', {src: c.thumb, loading: 'lazy', alt: '', style: c.w && c.h ? {aspectRatio: `${c.w} / ${c.h}`} : null}), h('div', {}, c.label));
    let fanHead = null;
    const tmdbDone = fetchList(what).then(items => { const FIRST = 18;  // the rest on request: a big show has a hundred pictures
      box.replaceChildren(...items.slice(0, FIRST).map(cand));
      if (items.length > FIRST) box.append(h('button', {class: 'note ghost', onclick: e => { e.currentTarget.remove(); const rest = items.slice(FIRST).map(cand); fanHead ? fanHead.before(...rest) : box.append(...rest); }}, `Show all ${items.length}`));  // (before fanart.tv's heading, if it's there)
      if (!items.length) box.replaceChildren(h('div', {class: 'note muted small'}, what === 'logos' ? 'TMDB has no logo (PNG) for this. Upload one, or use text.' : 'TMDB has no pictures for this. Upload one.')); })
      .catch(e => { delete lists[what]; box.replaceChildren(h('div', {class: 'note muted small'}, e.message)); });
    // a TV show's logo from fanart.tv too (only when he has a key there and it has one): after TMDB's, labelled, never picked for him
    if (what === 'logos' && (p.kind === 'show' || p.kind === 'season')) tmdbDone.then(() => fetchList('logos/fanart')).then(items => { if (!items.length) return;
      box.append(fanHead = h('div', {class: 'note muted small'}, 'From fanart.tv'), ...items.map(cand)); }).catch(() => { delete lists['logos/fanart']; });
    return box; };

  // ---- the tabs. A poster template editor always has the same three, in this order: Design (what is particular to that kind
  // of template: its text styles, or the settings of a complete design), Layers (pictures, network logos, place, cut-out,
  // background colour, snap and grid) and JSON. A poster's own editor has Art, Title, Gradient & label and Template.
  // A kind of template adds itself to `designs` (see below): it brings its Design body and its note, nothing else.
  const designs = [];
  const TABS = isTpl ? [['design', 'Design'], ['layers', 'Layers'], ['json', 'JSON']] : [['art', 'Art'], ['title', 'Title'], ['polish', 'Gradient & label'], ['layers', 'Layers'], ['template', 'Template']];
  let tab = isTpl ? (S.tplTab || 'design') : 'art'; S.tplTab = null;  // Edit JSON in the Design → Poster templates menu opens the JSON tab
  const tabBar = h('div', {class: 'tabs', role: 'tablist'}), body = h('div', {class: 'tabbody'});
  // poster templates (Design → Poster templates): the list, and the open one's corner logos, read once
  let ptpls = null, ptLogos = {};
  api('/api/poster-templates').then(l => { ptpls = l; if (tab === 'template') drawTab(); }).catch(() => { ptpls = []; });
  const logosOf = async name => ptLogos[name] ||= (await api('/api/poster-templates/' + encodeURIComponent(name))).logos;
  // choosing a template for a TV show or season asks which posters get it: each keeps its own picture and wording
  const tvKey = n => n == null ? `tv-${p.sid}` : `tv-${p.sid}-s${n}`;
  const applyTemplate = async (name, sel) => {
    sel.disabled = true;
    try {
      let also = [], self = true;
      if (name && (p.kind === 'show' || p.kind === 'season')) {
        const seasons = (p.seasons || []).filter(n => n != null), mine = p.kind === 'show' ? 'show' : 'season';
        const opts = [{value: 'show', label: 'Show poster'},
          ...(p.kind === 'season' ? [{value: 'season', label: `Selected ${sw(p.series, 1)} (${p.label || swn(p.series, p.season)})`}] : []),
          ...(seasons.length ? [{value: 'seasons', label: `All ${swp(p.series)}`, hint: plural(seasons.length, sw(p.series, 1) + ' poster') + (seasons.includes(0) ? ', Specials too' : '')}] : []),
          ...(seasons.length ? [{value: 'all', label: 'All posters for the show', hint: `The show poster and every ${sw(p.series, 1)}`}] : [])];
        const pick = await askChoice(`Add “${name}” to which posters? Each keeps its own picture and wording.`, opts, {choice: mine, ok: 'Add template'});
        if (pick === null) { sel.disabled = false; drawTab(); return; }
        const keys = pick === 'show' ? [tvKey(null)] : pick === 'season' ? [key] : pick === 'seasons' ? seasons.map(tvKey) : [tvKey(null), ...seasons.map(tvKey)];
        self = keys.includes(key); also = keys.filter(k => k !== key);
      }
      const r = await api(`/api/poster/${key}/template`, {method: 'POST', json: {name, design: d, also, self}});
      if (r.design) { for (const k of Object.keys(d)) delete d[k]; Object.assign(d, r.design); refresh(0); }
      const more = also.length ? ` and ${plural(also.length, 'other poster')}` : '';
      toast(name ? `Template “${name}” applied` + (r.design ? (d.corner ? ` (network logo: ${d.corner.name})` : '') + more : ` to ${plural(also.length, 'poster')}`)
        : 'Template taken off: its pictures are gone, its text styles stay', 5000);
    } catch (e) { toastError(e.message); }
    drawTab();
  };
  const templateGroup = () => {
    if (!ptpls) return h('div', {class: 'muted small'}, 'Loading poster templates…');
    const sel = h('select', {'aria-label': 'Poster template', onchange: e => applyTemplate(e.target.value, e.target)},
      h('option', {value: ''}, ptpls.length ? 'None' : 'None (import one under Templates)'), ptpls.map(t => h('option', {value: t.name}, t.name)));
    sel.value = d.template && ptpls.some(t => t.name === d.template) ? d.template : '';
    const corner = h('div');
    const t = ptpls.find(x => x.name === d.template);
    // a complete design (a plugin's kind of template): the plugin brings its own piece of this tab, and the network logo and "Save this layout" don't apply
    if (d.fixed && t) {
      const pn = plugName(), extra = plugSpec()?.posterTemplateTab;
      let mine = null;
      if (plugOff()) mine = h('div', {class: 'warn'}, `This poster template needs the ${pn} plugin. Add it in `, h('a', {href: '#/settings/plugins'}, 'Settings → Plugins'), ', switch it on and restart CardForge.');
      else if (extra) { try { mine = [].concat(extra(plugCtx()) || []); } catch (e) { mine = h('p', {class: 'warntext'}, `${pn} could not show its Template tab: ${e.message || e}`); } mine = CFPlugins.tagHeadings(d.fixed._plugin, mine); }
      return h('div', {}, h('div', {class: 'fld'}, h('label', {}, 'Template'), sel), h('div', {class: 'sec'}, 'Complete design', pluginTag(pn)), ...[].concat(mine || []),
        h('div', {class: 'muted small'}, 'A complete design: the whole poster comes from the template. Art, Title and Gradient & label don’t change it.'));
    }
    // the network logo: always at the template's place (it can't be dragged); a switch shows or hides it, and the list
    // picks another (CardForge starts with the one matching the show's network)
    if (t && t.logos.length) logosOf(t.name).then(logos => {
      const sw = h('input', {type: 'checkbox', role: 'switch', checked: !!d.corner && !d.corner.hidden, disabled: !d.corner, 'aria-label': 'Show the network logo',
        onchange: e => { if (d.corner) { d.corner.hidden = !e.target.checked; changed(0); } }});
      const cs = h('select', {'aria-label': 'Network logo', onchange: e => { const l = logos.find(x => x.name === e.target.value);
        d.corner = l ? {name: l.name, image: l.image, box: l.box, hidden: false} : null; sw.checked = !!l; sw.disabled = !l; changed(0); }},
        h('option', {value: ''}, 'Choose a logo…'), logos.map(l => h('option', {value: l.name}, l.name)));
      cs.value = d.corner?.name || '';
      corner.replaceChildren(h('label', {class: 'swrow plain'}, h('span', {class: 'ticktext'}, 'Network logo',
          h('small', {class: 'muted'}, d.corner ? 'Stays where the template puts it' : 'No logo matches this show’s network: choose one')), sw),
        h('div', {class: 'fld'}, h('label', {}, 'Logo'), cs));
    }).catch(() => {});
    return h('div', {}, h('div', {class: 'fld'}, h('label', {}, 'Template'), sel), corner,
      h('div', {class: 'muted small'}, 'Sets the template’s pictures (gradient, band, network logo) and its title and label styles. The picture and wording stay this poster’s.'),
      h('div', {class: 'sec'}, 'Save this layout'),
      h('div', {class: 'muted small'}, 'Keeps how this poster looks as a new template: its title, label and texts as sized and placed here, its pictures and gradient. The poster’s own picture and wording are not kept.'),
      h('div', {class: 'row wrap'}, h('button', {onclick: e => saveAsTemplate(e.currentTarget)}, icon('save'), 'Save as template…')));
  };
  const saveAsTemplate = async btn => {
    const name = await askText('Name for the new poster template:', '', {ok: 'Save template'});
    if (name === null) return;
    if (!name.trim()) return toast('Give the template a name.');
    const done = busy(btn, 'Saving…');
    try { clearTimeout(st); const r = await api(`/api/poster/${key}/save-as-template`, {method: 'POST', json: {name: name.trim(), design: d}});
      for (const k of Object.keys(d)) delete d[k]; Object.assign(d, r.design); ptLogos = {};
      ptpls = await api('/api/poster-templates').catch(() => ptpls);
      commitHist(); refresh(0); done(); drawTab();
      toast(`Template “${r.name}” saved and added to this poster.` + (r.notes.length ? ' ' + r.notes.join(' ') : ''), r.notes.length ? 10000 : 5000);
    } catch (e) { done(); toastError(e.message); } };
  // the title's controls (a poster's Title tab; in a template, part of Design)
  const titleBody = () => {
    const lg = d.logo;
    return [
        h('div', {class: 'sec'}, 'Title'),
        choice(lg, 'style', [['image', 'Logo'], ['text', 'Text'], ['none', 'None']], 'Title style'),
        lg.style === 'image' ? h('div', {},
          h('div', {class: 'row wrap'}, h('button', {onclick: () => upload('logo')}, icon('upload'), 'Upload logo'),
            h('span', {class: 'muted small'}, 'A PNG with a see-through background.')),
          h('div', {class: 'fld'}, h('label', {}, 'Colour'), h('div', {class: 'row', style: {margin: 0}},
            h('div', {class: 'chips'}, [[false, 'Its own'], [true, 'One colour']].map(([one, l]) => h('button', {class: 'chip' + (!!lg.tint === one ? ' on' : ''), 'aria-pressed': String(!!lg.tint === one),
              onclick: () => { lg.tint = one ? (lg.tint || '#FFFFFF') : null; changed(0); drawTab(); }}, l))),
            lg.tint ? colourIn(lg.tint, v => { lg.tint = v; changed(); }, 'Logo colour') : null)),
          candGrid('logos', lg.image_url)) : null,
        lg.style === 'text' ? h('div', {},
          textIn('Text', lg, 'text', 'Title'), h('div', {class: 'muted small'}, '| splits the title over two lines.'),
          fontSel(lg), slider('Size', lg, 'size', 30, 320, 1, 'pt'), slider('Line spacing', lg, 'line', 60, 140, 1, '%'),
          slider('Letter spacing', lg, 'spacing', 0, 60, 1, 'px'), colour('Colour', lg, 'color'), tick('Capitals', lg, 'upper')) : null,
        lg.style !== 'none' ? h('div', {},
          h('div', {class: 'sec'}, 'Size and place'),
          slider(lg.style === 'text' ? 'Most width' : 'Width', lg, 'width', 20, 100, 1, '%'),
          lg.style === 'image' ? h('div', {class: 'fld'}, h('label', {}, 'Align'), h('div', {class: 'chips', role: 'group', 'aria-label': 'Align the logo'},
            [['left', 'Left'], ['centre', 'Centre'], ['right', 'Right']].map(([v, l]) => h('button', {class: 'chip' + (lg.align === v ? ' on' : ''), 'aria-pressed': String(lg.align === v), 'data-align': v,
              title: v === 'centre' ? 'Centred across the poster' : `Its ${v} edge 6% in from the poster’s ${v} side`, onclick: () => { lg.align = lg.align === v ? null : v; changed(0); drawTab(); }}, l)))) : null,
          h('div', {class: 'muted small'}, 'You can also drag the title on the poster.'),
          group('Drop shadow', tick('On', d.shadow, 'on', true), d.shadow.on ? h('div', {}, colour('Colour', d.shadow, 'color'), slider('Opacity', d.shadow, 'opacity', 0, 100, 1, '%'),
            slider('Blur', d.shadow, 'blur', 0, 80, 1, 'px'), slider('Distance', d.shadow, 'distance', 0, 60, 1, 'px'), slider('Angle', d.shadow, 'angle', 0, 360, 1, '°')) : null),
          group('Glow', tick('On', d.glow, 'on', true), d.glow.on ? h('div', {}, colour('Colour', d.glow, 'color'), slider('Size', d.glow, 'size', 0, 100, 1, 'px'),
            slider('Strength', d.glow, 'intensity', 0, 100, 1, '%')) : null)) : null];
  };
  // gradient and label (a poster's Gradient & label tab; in a template, part of Design)
  // extra texts (a tagline, a network line ...): any number, each with its own wording, font, colour, place and shadow; drag them on the poster
  const textsBody = () => {
    const list = d.texts ||= [];
    const add = () => { list.push({text: 'TEXT', font: d.label?.font || 'Montserrat SemiBold', size: 44, spacing: 6, color: '#FFFFFF', upper: true, x: 50, y: 50, width: 80, align: null, shadow: false, hidden: false}); changed(0); drawTab(); };
    const item = (t, i) => group(`Text ${i + 1}`, h('label', {class: 'check'}, h('input', {type: 'checkbox', role: 'switch', checked: !t.hidden, 'aria-label': `Show text ${i + 1}`, onchange: e => { t.hidden = !e.target.checked; changed(0); }}), 'Show'),
      textIn('Text', t, 'text', 'Words on the poster'), h('div', {class: 'muted small'}, '| splits the text over two lines.'),
      fontSel(t), slider('Size', t, 'size', 8, 300, 1, 'pt'), slider('Letter spacing', t, 'spacing', 0, 60, 1, 'px'), slider('Most width', t, 'width', 10, 100, 1, '%'),
      colour('Colour', t, 'color'), tick('Capitals', t, 'upper'),
      h('div', {class: 'fld'}, h('label', {}, 'Align'), h('div', {class: 'chips', role: 'group', 'aria-label': `Align text ${i + 1}`},
        [['left', 'Left'], [null, 'Centre'], ['right', 'Right']].map(([v, l]) => h('button', {class: 'chip' + ((t.align || null) === v ? ' on' : ''), 'aria-pressed': String((t.align || null) === v),
          title: 'Across is its ' + (v || 'centre') + (v ? ' edge' : ''), onclick: () => { t.align = v; changed(0); drawTab(); }}, l)))),
      h('label', {class: 'check'}, h('input', {type: 'checkbox', role: 'switch', checked: !!t.shadow, onchange: e => { t.shadow = e.target.checked; if (t.shadow && !t.shadow_set) t.shadow_set = {color: '#000000', opacity: 80, blur: 12, distance: 2, angle: 90}; changed(0); drawTab(); }}), 'Shadow'),
      t.shadow && t.shadow_set ? h('div', {}, colour('Shadow colour', t.shadow_set, 'color'), slider('Shadow opacity', t.shadow_set, 'opacity', 0, 100, 1, '%'), slider('Shadow blur', t.shadow_set, 'blur', 0, 60, 1, 'px'),
        slider('Shadow distance', t.shadow_set, 'distance', 0, 40, 1, 'px'), slider('Shadow angle', t.shadow_set, 'angle', 0, 360, 1, '°')) : null,
      h('div', {class: 'row wrap'}, h('button', {class: 'ghost small danger', onclick: async () => { if (!await ask(`Remove text ${i + 1} (“${(t.text || '').slice(0, 30)}”)?`, {ok: 'Remove', danger: true})) return; list.splice(i, 1); changed(0); drawTab(); }}, icon('trash'), 'Remove')));
    return [h('div', {class: 'sec'}, 'Extra text'), ...list.map(item), h('div', {class: 'row wrap'}, h('button', {class: 'small', onclick: add}, icon('plus'), 'Add text')),
      isTpl ? h('div', {class: 'muted small'}, 'A template’s extra texts are added to the posters it is applied to, in place of any they have.') : null];
  };
  // Label colour suggestions: the poster picture's most prominent colours, made readable where the label sits (kept until the picture changes)
  let sugg = null, suggBusy = false;
  const suggest = async () => { suggBusy = true; drawTab();
    try { const r = await api('/api/poster/colours', {method: 'POST', json: {design: d}}); sugg = {art: d.art?.path || '', list: r.colours || []}; }
    catch (e) { toastError(e.message); } suggBusy = false; drawTab(); };
  const suggestRow = lb => { const cur = sugg && sugg.art === (d.art?.path || '') ? sugg.list : null;
    return [h('div', {class: 'fld'}, h('label', {}, 'Suggested colours'),
      h('div', {class: 'row wrap swrow', style: {margin: 0, alignItems: 'center'}},
        ...(cur || []).map(c => h('button', {type: 'button', class: 'cswatch sugg' + ((lb.color || '').toUpperCase() === c.hex ? ' on' : ''), style: {background: c.hex}, title: c.hex + (c.tweaked ? ' (adjusted to read on the poster)' : ''),
          'aria-label': 'Use ' + c.hex + ' for the label', onclick: () => { lb.color = c.hex; changed(0); drawTab(); }})),
        h('button', {class: 'ghost small', disabled: suggBusy || !d.art, onclick: suggest}, icon('bolt'), suggBusy ? 'Looking…' : cur ? 'Suggest again' : 'Suggest colours'))),
    cur && !cur.length ? h('div', {class: 'muted small'}, 'No readable colours found in the picture.') : h('div', {class: 'muted small'}, d.art ? 'From the title logo’s and the picture’s main colours, adjusted to read where the label is. Tap one to use it.' : 'Choose a poster picture first.')]; };
  const polishBody = () => {
    const g = d.gradient, lb = d.label;
    // sliders for values a gradient may not have written yet: they show what it draws, and write only when moved
    const ga = {get v() { return g.angle ?? ({bottom: 0, top: 180, left: 90, right: 270})[g.from || 'bottom'] ?? 0; }, set v(x) { g.angle = Math.round(x); }},
      ge = {get v() { return g.opacity_end ?? 0; }, set v(x) { g.opacity_end = x; }};
    return [
        group('Gradient', tick('On', g, 'on', true), g.on ? h('div', {},
          h('div', {class: 'fld'}, h('label', {}, 'From'), h('div', {class: 'chips', role: 'group', 'aria-label': 'Gradient starts from'},
            [['bottom', 'Bottom'], ['top', 'Top'], ['left', 'Left'], ['right', 'Right']].map(([v, l]) => h('button', {class: 'chip' + (g.angle == null && (g.from || 'bottom') === v ? ' on' : ''), 'aria-pressed': String(g.angle == null && (g.from || 'bottom') === v),
              onclick: () => { g.from = v; delete g.angle; changed(0); drawTab(); }}, l)))),
          slider('Angle', ga, 'v', 0, 359, 1, '°', () => $$('[aria-label="Gradient starts from"] .chip', body).forEach(c => { c.classList.remove('on'); c.setAttribute('aria-pressed', 'false'); })),
          h('div', {class: 'muted small'}, 'Angle turns it any way: 0° runs up from the bottom, 90° across from the left. The From buttons set it straight.'),
          colour('Colour', g, 'color'), slider('Opacity', g, 'opacity', 0, 100, 1, '%'), slider('Height', g, 'height', 5, 100, 1, '%'),
          h('div', {class: 'sec'}, 'Far end'),
          h('div', {class: 'fld'}, h('label', {}, 'Colour'), h('div', {class: 'row', style: {margin: 0}},
            colourIn(g.color_end || g.color || '#000000', v => { g.color_end = v; changed(); }, 'Far end colour'),
            g.color_end ? h('button', {class: 'ghost small', onclick: () => { delete g.color_end; changed(0); drawTab(); }}, 'Same as start') : h('span', {class: 'muted small'}, 'Same as the start'))),
          slider('Far end opacity', ge, 'v', 0, 100, 1, '%')) : null),
        group('Label', tick('On', lb, 'on', true), lb.on ? h('div', {},
          textIn('Text', lb, 'text', p.label ? p.label.toUpperCase() : 'e.g. THE COMPLETE SERIES'), fontSel(lb),
          slider('Size', lb, 'size', 12, 140, 1, 'pt'), slider('Letter spacing', lb, 'spacing', 0, 60, 1, 'px'),
          colour('Colour', lb, 'color'), ...suggestRow(lb),
          h('div', {class: 'fld'}, h('label', {}, 'Align'), h('div', {class: 'chips', role: 'group', 'aria-label': 'Align the label'},
            [['left', 'Left'], ['centre', 'Centre'], ['right', 'Right']].map(([v, l]) => h('button', {class: 'chip' + ((lb.align || 'centre') === v ? ' on' : ''), 'aria-pressed': String((lb.align || 'centre') === v),
              title: v === 'centre' ? 'Centred across the poster' : `Its ${v} edge 6% in from the poster’s ${v} side`, onclick: () => { lb.align = v === 'centre' ? null : v; changed(0); drawTab(); }}, l)))),
          h('label', {class: 'check'}, h('input', {type: 'checkbox', role: 'switch', checked: !!lb.shadow, onchange: e => { lb.shadow = e.target.checked; if (lb.shadow && !lb.shadow_set) lb.shadow_set = {color: '#000000', opacity: 80, blur: 12, distance: 2, angle: 90}; changed(0); drawTab(); }}), 'Shadow'),
          lb.shadow && lb.shadow_set ? h('div', {}, colour('Shadow colour', lb.shadow_set, 'color'), slider('Shadow opacity', lb.shadow_set, 'opacity', 0, 100, 1, '%'), slider('Shadow blur', lb.shadow_set, 'blur', 0, 60, 1, 'px'),
            slider('Shadow distance', lb.shadow_set, 'distance', 0, 40, 1, 'px'), slider('Shadow angle', lb.shadow_set, 'angle', 0, 360, 1, '°')) : null,
          h('div', {class: 'muted small'}, 'You can also drag the label up or down on the poster.')) : null)];
  };
  // the template's background colour (Layers): shows where a poster's picture doesn't reach the edges (a picture set to Fit)
  const curDesign = () => designs.find(x => x.when());
  const bgGroup = () => group('Background colour', null, colour('Colour', d, 'canvas'), h('div', {class: 'muted small'}, 'Shows where a poster’s picture doesn’t reach the edges (a picture set to Fit). Posters get it when the template is added to them.'));
  // Design of an ordinary (style) template: its title, then the gradient and the label
  // the sample poster itself (not saved in the template): what it is for (a season, a show or a movie: a season label shows only on a
  // season) and its picture
  const sampleGroup = () => { const sm = d.sample, upl = async () => { const [f] = await pickFile('image/*'); if (!f) return;
      const fd = new FormData(); fd.append('file', f);
      try { const r = await api(`/api/poster/${key}/upload`, {method: 'POST', body: fd}); d.art = {path: r.path, source: 'sample'}; changed(0); drawTab(); } catch (e) { toastError(e.message); } };
    const kind = k => { sm.kind = k; const raw = sm.label_raw || '', seasonish = /\bseason/i.test(raw);
      if (sm.has_label) { d.label.on = seasonish ? k === 'season' || k === 'specials' : true; d.label.text = seasonish ? (k === 'season' ? 'SEASON ONE' : k === 'specials' ? 'SPECIALS' : '') : raw.toUpperCase(); }
      if (['Sample Show', 'Sample Movie', 'Sample Collection'].includes(d.logo.text)) d.logo.text = k === 'movie' ? 'Sample Movie' : k === 'collection' ? 'Sample Collection' : 'Sample Show';
      changed(0); drawTab(); };
    return group('Sample poster', null, h('div', {class: 'fld'}, h('label', {}, 'Preview as'), h('div', {class: 'chips', role: 'group', 'aria-label': 'Preview the template as'},
        [['season', 'Season'], ['specials', 'Specials'], ['show', 'Show'], ['movie', 'Movie'], ['collection', 'Collection']].map(([k, l]) => h('button', {class: 'chip' + (sm.kind === k ? ' on' : ''), 'aria-pressed': String(sm.kind === k), onclick: () => kind(k)}, l)))),
      h('div', {class: 'row wrap'}, h('button', {class: 'ghost small', onclick: upl}, icon('upload'), 'Sample picture'),
        d.art?.source === 'sample' && d.art.path !== sm.plain ? h('button', {class: 'ghost small', onclick: () => { d.art = {path: sm.plain, source: 'sample'}; changed(0); drawTab(); }}, 'Plain') : null),
      h('div', {class: 'muted small'}, 'Only for looking: the sample’s picture, title and kind are not saved. A season label shows on a season or Specials only, and a picture shows only on the kinds it is set for (Layers).'));
  };
  designs.push({when: () => true,
    note: 'A sample poster: changes to the title, label, gradient, shadow and pictures are written to the template when you press Save. Posters already using it keep their look until the template is added to them again.',
    body: () => [...(d.sample ? [sampleGroup()] : []), ...titleBody(), h('div', {class: 'sec'}, 'Gradient and label'), ...polishBody(), ...textsBody()]});
  // a complete design (a plugin's kind of poster template) brings its Design body and note; Layers and JSON are the standard ones. Without the
  // plugin (off, missing or failed) it says so instead
  designs.unshift({when: () => !!d.fixed, background: false,
    note: 'A sample poster: what the plugin lets you change is written to the template when you press Save. Posters already using it keep their look until you apply it again.',
    body: () => {
      const pn = plugName(), pid = d.fixed._plugin, panel = plugSpec()?.posterDesign;
      if (plugOff()) return [h('div', {class: 'sec'}, 'Complete design', pluginTag(pn)), h('div', {class: 'warn'}, `This poster template needs the ${pn} plugin. Add it in `, h('a', {href: '#/settings/plugins'}, 'Settings → Plugins'), ', switch it on and restart CardForge. Its pictures (Layers) and JSON can still be edited.')];
      let made;
      try { made = panel ? panel(plugCtx()) : null; } catch (e) { return [h('p', {class: 'warntext'}, `${pn} could not show its Design tab: ${e.message || e}`)]; }
      if (!made || (made.when && !made.when())) return [h('div', {class: 'sec'}, 'Complete design', pluginTag(pn)), h('p', {class: 'muted small'}, 'This plugin has nothing to change here.')];
      let kids; try { kids = [].concat(made.body() || []).filter(Boolean); } catch (e) { return [h('p', {class: 'warntext'}, `${pn} could not show its Design tab: ${e.message || e}`)]; }
      return [h('div', {class: 'sec'}, 'Complete design', pluginTag(pn)), ...CFPlugins.tagHeadings(pid, kids)];
    }});
  function drawTab() {
    tabBar.replaceChildren(...TABS.map(([k, l]) => h('button', {class: k === tab ? 'on' : '', role: 'tab', 'aria-selected': String(k === tab), onclick: () => { tab = k; drawTab(); drawPicHandles(); }}, l)));
    const scroll = body.scrollTop;
    body.dataset.tab = tab;
    if (d.fixed && !isTpl && ['art', 'title', 'polish'].includes(tab)) {  // the plugin draws the whole poster: these have no effect on it
      body.replaceChildren(h('div', {class: 'sec'}, TABS.find(x => x[0] === tab)[1]), d.fixed._plugin ? CFPlugins.unavailable(d.fixed._plugin) : h('p', {class: 'muted small plugna'}, 'Not available with the ' + plugName() + ' layout (plugin)'));
    } else if (tab === 'art') {
      const url = h('input', {class: 'grow', placeholder: 'or paste an image address'});
      body.replaceChildren(
        h('div', {class: 'sec'}, 'Framing'),
        choice(d.fit, 'mode', [['fill', 'Fill'], ['fit', 'Fit'], ['stretch', 'Stretch']], 'How the picture fits'),
        h('p', {class: 'muted small'}, {fill: 'Covers the poster at 100%. Drag the picture to move it; scroll or use Zoom to zoom. Below 100% the whole picture shows smaller, on its most common colour.', fit: 'The whole picture, with the background colour above and below (or at the sides).', stretch: 'Squeezed to the poster’s shape.'}[d.fit.mode]),
        d.fit.mode === 'fill' ? h('div', {}, zoomPct(),
          h('div', {class: 'row'}, h('button', {class: 'ghost small', onclick: () => { d.fit = {mode: 'fill', zoom: 1, x: 0, y: 0}; changed(0); drawTab(); }}, 'Centre'))) : null,
        d.fit.mode === 'fit' ? colour('Background', d, 'canvas') : null,
        h('div', {class: 'sec'}, 'Picture'),
        h('div', {class: 'row wrap'}, h('button', {onclick: () => upload('art')}, icon('upload'), 'Upload')),
        h('form', {class: 'row', onsubmit: e => { e.preventDefault(); const u = url.value.trim(); if (u) pickFrom('art', {url: u}); }}, url, h('button', {type: 'submit'}, 'Use')),
        h('div', {class: 'muted small'}, 'From TMDB, pictures without text first:'),
        candGrid('art', d.art?.url));
    } else if (tab === 'title') {
      body.replaceChildren(...titleBody());
    } else if (tab === 'json') {
      body.replaceChildren(jsonPanel());
    } else if (tab === 'layers') {
      body.replaceChildren(...layersBody().filter(Boolean), ...(!isTpl || curDesign().background === false ? [] : [bgGroup()]));
    } else if (tab === 'template') {
      // a poster template
      body.replaceChildren(...(isTpl ? [] : [group('Poster template', null, templateGroup())]));
    } else if (tab === 'design') {
      body.replaceChildren(...curDesign().body().filter(Boolean));
    } else {
      body.replaceChildren(...polishBody(), ...textsBody());
    }
    body.scrollTop = scroll;
  }

  // ---- Save poster: one button that saves it (Backup, beside the videos, Mediux Upload: the ones that are set) and then sends it to
  // the media server (Plex, Jellyfin or Emby: p.media); each draws the full-size poster at JPEG quality 95
  const media = p.media || 'Plex';
  const status = h('div', {class: 'muted small pstatus'});
  const drawStatus = () => status.replaceChildren(...[p.saved_at ? `Saved ${p.saved_at} to ${[p.saved_to, p.saved_beside, p.saved_mediux].filter(Boolean).join(', ')}.` : 'Not saved yet.', p.plex_at ? ` Sent to ${media} ${p.plex_at}.` : ''].filter(Boolean));
  drawStatus();
  const needArt = () => { if (d.art) return false; toast('Choose a picture for the poster first (Art).'); tab = 'art'; drawTab(); return true; };
  const writeTo = async (btn, folder, replace) => {
    const done = busy(btn, 'Saving…');
    let r;
    try { r = await api(`/api/poster/${key}/save`, {method: 'POST', json: {folder: folder || null, replace}}); }
    catch (e) { done();  // a poster already there is only replaced when you say so
      if (/already a poster/.test(e.message)) { if (await ask(e.message + '\nReplace it?', {ok: 'Replace'})) return writeTo(btn, folder, true); }
      else toastError(e.message);
      return; }
    p.saved_at = new Date().toLocaleString('sv').slice(0, 16); p.saved_to = r.written; { const ti = tileImg[key]; if (ti) ti.src = `/api/poster-thumb/${key}?v=${Date.now()}`; else if (seasonBar) { const a = seasonBar.querySelector('.on .psposter'); if (a) a.replaceChildren(h('img', {class: 'psimg', src: `/api/poster-thumb/${key}?v=${Date.now()}`, alt: ''})); } } p.saved_beside = r.beside; p.saved_mediux = r.mediux; drawStatus(); closeModal();
    const where = r.beside_label || 'beside the movie';  // a movie: beside it; a show or season: in the TV Shows folder
    const lines = [r.written ? `Poster saved: ${r.written}` : 'Poster saved', r.beside ? `And ${where}: ${r.beside}` : '', r.beside_note ? `Not saved ${where}: ${r.beside_note}` : '',
      r.mediux ? `And for Mediux: ${r.mediux}` : '', ...(r.warnings || []).filter(w => /Mediux/.test(w)),
      r.z_created ? `Created the TV Shows backup folder “${r.z_created}”.` : ''];
    // then the media server: a poster saved but not sent says so (Save poster again sends it)
    done(); const sent = busy(saveBtn, `Sending to ${media}…`);  // on the page's button (a movie's folder box has closed)
    try { const x = await api(`/api/poster/${key}/plex`, {method: 'POST'}); p.plex_at = new Date().toLocaleString('sv').slice(0, 16); drawStatus(); lines.push(x.plex, ...(x.warnings || [])); }
    catch (er) { lines.push(`Not sent to ${media}: ${er.message}`); r.beside_note = r.beside_note || er.message; }
    sent();
    toast(lines.filter(Boolean).join('\n'), r.beside_note ? 9000 : 6000);
  };
  const saveBtn = h('button', {class: 'primary', onclick: async e => {
    if (needArt()) return; const btn = e.currentTarget; await flush();
    let t; try { t = await api(`/api/poster/${key}/target`); } catch (er) { return toastError(er.message); }
    if (!isFilm) return writeTo(btn, null, false);
    // movies and collections: the folder in Movies backup / Collections backup can be checked (and renamed) before saving
    const bname = p.kind === 'movie' ? 'Movies backup' : 'Collections backup';
    const folder = h('input', {class: 'grow', value: t.folder, 'aria-label': 'Folder name'});
    const where = h('div', {class: 'muted small'});
    const check = async () => { try { const x = await api(`/api/poster/${key}/target?folder=${encodeURIComponent(folder.value.trim())}`);
      where.textContent = x.shown + (x.exists ? ' (a poster is already there)' : ''); } catch (er) { where.textContent = er.message; } };
    folder.addEventListener('input', () => { clearTimeout(folder._t); folder._t = setTimeout(check, 300); });
    const go = h('button', {class: 'primary', onclick: ev => writeTo(ev.currentTarget, folder.value.trim(), false)}, icon('save'), 'Save poster');
    modal(h('h2', {}, 'Save poster'),
      t.off ? h('p', {class: 'small muted'}, `${bname} isn’t set (Settings → Folders), so no copy is kept there.`) : [
        h('p', {class: 'small'}, t.existing_folder ? `Its folder is already in ${bname}:` : `No folder for it in ${bname}\\${t.letter} yet. It will be made with this name${t.from_radarr ? ' (Radarr’s)' : ''}:`),
        h('div', {class: 'row'}, folder), where,
        t.reachable ? null : h('div', {class: 'warn'}, `${bname} isn’t connected to CardForge (check the folder in Settings → Folders), so it can’t be saved there yet.`)],
      p.kind === 'movie' ? h('p', {class: 'small'}, t.beside ? (t.beside.reachable ? ['Also beside the movie, for your media server:', h('div', {class: 'muted small'}, t.beside.shown + (t.beside.exists ? ' (a poster is already there)' : ''))]
        : h('span', {class: 'muted'}, `Not beside the movie this time: ${t.beside.note}`)) : h('span', {class: 'muted'}, 'Not beside the movie: Radarr doesn’t have this movie (or isn’t set up).')) : null,
      h('div', {class: 'row end sheetfoot'}, h('button', {class: 'ghost', onclick: closeModal}, 'Cancel'), go));
    if (!t.off) check();
  }}, icon('save'), 'Save poster');

  // ---- page
  // a poster set's parts are ticked by Save poster (posters.tick_saved), not by hand
  // one tile per poster (Show, each season, Specials): its poster picture with the name below, in one scrolling row. The picture is the one
  // the server keeps for it (a poster saved in the show's Posters folder, else TMDB's, else the show's: p.tiles); a poster saved here replaces it
  const tileImg = {};  // key -> its <img>, so Save poster can swap in the new picture
  const seasonBar = p.sid !== undefined ? h('div', {class: 'pseasons', role: 'group', 'aria-label': 'Poster for'},
    [null, ...p.seasons.filter(n => n > 0), ...(p.seasons.includes(0) ? [0] : [])].map(n => { const k = 'tv-' + p.sid + (n === null ? '' : '-s' + n), nm = n === null ? 'Show' : swn(p.series, n);
      const im = (p.tiles || {})[k] ? h('img', {class: 'psimg', src: (p.tiles || {})[k], alt: '', loading: 'lazy', onerror: e => e.target.remove()}) : null; tileImg[k] = im;
      return h('a', {class: 'pseason' + (k === key ? ' on' : ''), href: '#/posters/' + k, title: nm, 'aria-label': nm, 'aria-current': k === key ? 'page' : null},
        h('span', {class: 'psposter'}, im),
        h('span', {class: 'pslabel'}, n === null || n === 0 ? nm : [h('span', {class: 'sn-s'}, 'S' + n), h('span', {class: 'sn-l'}, nm)])); })) : null;
  // a phone shows the seasons in one scrolling row, with the open one in view
  if (seasonBar) requestAnimationFrame(() => { const on = seasonBar.querySelector('.on'); if (on && seasonBar.scrollWidth > seasonBar.clientWidth) seasonBar.scrollLeft = on.offsetLeft - (seasonBar.clientWidth - on.offsetWidth) / 2; });
  // Back goes to where he came from: the show's page if he opened Posters from there, otherwise the Posters list. Moving between a
  // show's own posters (Show, season tiles) keeps the earlier answer; a page opened by address has no earlier page, so it's the list
  if (p.sid !== undefined && !isTpl) {
    const prev = S.prevHash || '';
    if (/^#\/show\//.test(prev)) S.pBack = {href: '#/show/' + p.sid, label: p.title};
    else if (/^#\/posters(\/(movies|collections))?$/.test(prev)) S.pBack = {href: prev, label: 'Posters'};
    else if (!/^#\/posters\/tv-/.test(prev) || !S.pBack) S.pBack = {href: '#/posters', label: 'Posters'};
  }
  // a template that needs a plugin says so under its name: "Uses the <name> plugin", or a warning when it is off or not installed
  const plugBadge = h('div', {class: 'plugbadgerow'});
  if (isTpl) CFPlugins.templateUse(true).then(u => { const b = CFPlugins.badge(u.posters[p.name]); if (b) plugBadge.replaceChildren(b); });
  const back = isTpl ? h('a', {class: 'back', href: '#/design/posters'}, icon('back'), 'Poster templates')
    : p.sid !== undefined ? h('a', {class: 'back', href: S.pBack.href}, icon('back'), S.pBack.label)
    : h('a', {class: 'back', href: '#/posters/' + (p.kind === 'movie' ? 'movies' : 'collections')}, icon('back'), p.kind === 'movie' ? 'Movies' : 'Collections');
  v.replaceChildren(pageBack(back.getAttribute('href'), back.textContent),
    h('div', {class: 'phead'}, back, h('h1', {}, heading, isTpl ? h('span', {class: 'muted'}, ' · poster template') : null, p.year && isFilm ? h('span', {class: 'muted'}, ` (${p.year})`) : null), isTpl ? plugBadge : null, isTpl ? null : seasonBar),
    h('div', {class: 'editor peditor'},
      h('div', {class: 'pleft'}, h('div', {class: 'gridhead'}, gridMenu(drawGrid)), stage, h('div', {class: 'row undobar'}, undoBtn, redoBtn), isTpl ? h('div', {class: 'savebar'}, saveNote, h('div', {class: 'savebar-act'}, saveBtn0, updBtn)) : null, warn,
        isTpl ? null : h('div', {class: 'actions pactions'}, saveBtn),  // where it was saved and sent: in Save poster's message
        h('p', {class: 'muted small'}, isTpl ? curDesign().note
          : 'Changes are kept as you go. The poster file is only written by Save poster (1000 × 1500, JPEG quality 95).')),
      h('div', {class: 'side'}, tabBar, body)));
  drawTab();
  drawGrid();
  refresh(0);
  // a new poster starts from TMDB's first textless picture (a season's own poster before the show's) and the show's logo
  if (p.new && !d.art) {
    try {
      const [arts, logos] = await Promise.all([fetchList('art'), fetchList('logos').catch(() => [])]);
      if (arts[0]) { const r = await api(`/api/poster/${key}/choose`, {method: 'POST', json: {url: arts[0].url, source: 'tmdb'}}); d.art = {path: r.path, source: 'tmdb', thumb: arts[0].thumb, url: arts[0].url}; }
      if (logos[0]) { const r = await api(`/api/poster/${key}/choose`, {method: 'POST', json: {url: logos[0].url, source: 'tmdb'}}); d.logo = {...d.logo, style: 'image', image: r.path, image_url: logos[0].url}; }
      else d.logo.style = 'text';
      if (d.art) { toast('Started from TMDB’s ' + (arts[0].kind || 'poster').toLowerCase() + (logos[0] ? ' and logo' : '') + '. Change them under Art and Title.', 4000); changed(0); drawTab(); }
    } catch (e) { /* nothing on TMDB (or no key): start blank */ }
  }
}
