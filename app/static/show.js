// ============================================================== 2. show
// A download or save keeps running when another season (or page) is opened. These update whatever is on
// screen now: the tile, if that show and season are open, and the season counters.
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
// Show settings → Seasons are called "Series" (UK shows) or "Miniseries" (series_word is false, true or 'mini'): the one place the app
// picks the word. sw(on) 'Season' / 'Series' / 'Miniseries', sw(on, true) lower case, swp(on) the plural ('seasons' / 'series' /
// 'miniseries'), seasonsOf(on, n) '3 seasons' / '3 series' / '3 miniseries', swn(on, n) one season's name: 'Season 2', 'Series 2',
// 'Miniseries' (never a number), 'Specials' for 0
const sw = (series, lower) => { const w = series === 'mini' ? 'Miniseries' : series ? 'Series' : 'Season'; return lower ? w.toLowerCase() : w; };
const swp = series => series === 'mini' ? 'miniseries' : series ? 'series' : 'seasons';
const seasonsOf = (series, n) => series ? `${n} ${swp(series)}` : plural(n, 'season');
const swn = (series, n) => n === 0 ? 'Specials' : series === 'mini' ? 'Miniseries' : `${sw(series)} ${n}`;

// a font choice's text: the font's own name from /api/fonts (else its file name without .ttf), then " — " and the show it is tied to; the stored value stays the file name
function fontChoiceLabel(fonts, file) { const n = fonts.names?.[file] || file.replace(/\.(ttf|otf|ttc)$/i, ''), sh = fonts.show?.[file]; return sh ? n + ' — ' + sh : n; }
// The selected-cards menu's "Title font…": a dialog with a search box and one two-line row per installed font (name, then the show
// it is tied to, the same /api/fonts `show` data fontChoiceLabel uses). pick('') = the season's font / the template's own.
function pickTitleFont(fonts, own, now, pick) {
  const back = document.activeElement;
  const nice = f => fonts.names?.[f] || f.replace(/\.(ttf|otf|ttc)$/i, '');
  const rows = [{file: '', name: 'Season’s font', sub: own ? nice(own) : 'Template’s own'},
    ...(fonts.files || []).map(f => ({file: f, name: nice(f), sub: fonts.show?.[f] ? 'Used by ' + fonts.show[f] : ''}))];
  const box = h('input', {type: 'search', class: 'dlgfield tfq', placeholder: 'Search fonts', autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', 'aria-label': 'Search fonts', oninput: () => draw()});
  const list = h('div', {class: 'tflist', role: 'listbox', 'aria-label': 'Fonts'});
  const done = () => { window.removeEventListener('keydown', key, true); removeEventListener('hashchange', done); layer.remove(); back?.focus?.({preventScroll: true}); };
  const choose = r => { done(); pick(r.file); };
  const draw = () => {
    const q = box.value.trim().toLowerCase();
    const shown = rows.filter(r => !q || r.name.toLowerCase().includes(q) || (r.file && (fonts.show?.[r.file] || '').toLowerCase().includes(q)));
    list.replaceChildren(...shown.map(r => h('button', {type: 'button', class: 'tfrow' + (now !== null && r.file === now ? ' on' : ''), role: 'option', 'aria-selected': String(now !== null && r.file === now), onclick: () => choose(r)},
      h('span', {class: 'fn'}, r.name), r.sub ? h('span', {class: 'fs'}, r.sub) : null)));
    if (!shown.length) list.replaceChildren(h('p', {class: 'muted tfnone'}, 'No fonts match.'));
  };
  function key(e) { if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); done(); } }
  const layer = h('div', {class: 'dialog tfpick', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Title font for these cards', onclick: e => { if (e.target === layer) done(); }},
    h('div', {class: 'dlgbox'},
      h('div', {class: 'tfhead'}, h('h3', {}, 'Title font for these cards'),
        h('button', {type: 'button', class: 'ghost closebtn', 'aria-label': 'Close', title: 'Close', onclick: done}, icon('x'))),
      box, list));
  window.addEventListener('keydown', key, true); addEventListener('hashchange', done);
  document.body.append(layer);
  draw(); box.focus({preventScroll: true});
}

// The save preview: what saving would do, before it does it. One request per season (POST /api/show/{id}/save-plan, nothing is
// written), filled in season by season. The chips (the same Backup / TV Shows / Mediux Upload choice as before, kept in cf.saveOff)
// work on what the server answered, so changing them is instant. Answers {items: [{sn, code, places, expect}], refresh} for the
// ticked cards, or null when cancelled; the caller runs the save. `only`: just these episodes (a selection), or null for the season(s).
function saveDialog({sid, seasons, only = null, word = 'Season', series = false, title}) {
  return new Promise(resolve => {
    const ctl = new AbortController(), back = document.activeElement, off = savedOff();
    const chips = Object.fromEntries(SAVE_PLACES.map(([k]) => [k, !off.includes(k) && !savePlaceOff(k)]));
    const plans = new Map(), on = new Map();  // season -> the server's plan or {error}; 'season|code' -> ticked
    let media = {name: '', on: false}, refreshOn = true, again = !!only, detailed = !!only, closed = false;  // a selection: what was picked is saved again, even if it is up to date
    let multi = seasons.length > 1; const lc = word.toLowerCase();
    const key = (sn, r) => sn + '|' + r.code;
    const reloading = new Set();  // seasons being asked again with detail ("Save all again"): their earlier answer stays, ticks and counts included, until the new one arrives
    const rowsOf = sn => plans.get(sn)?.episodes || [];
    const avail = r => SAVE_PLACES.map(([k]) => k).filter(k => chips[k] && r.places?.[k] && r.places[k].action !== 'off');
    const catOf = r => {  // what this card is under the chosen places: new, replace, skip, bad (can't be saved), noimage
      if (r.state === 'bad' || r.state === 'noimage') return r.state;
      if (!avail(r).length) return 'bad';
      if (r.state === 'skip') return 'skip';
      return avail(r).some(k => r.places[k].action === 'replace') ? 'replace' : 'new';
    };
    const doable = (sn, r) => { const c = catOf(r); return c === 'new' || c === 'replace' || (c === 'skip' && again); };
    const isOn = (sn, r) => doable(sn, r) && !!on.get(key(sn, r));
    const whyOf = r => {
      if (r.state !== 'bad' && catOf(r) === 'bad') {
        const why = SAVE_PLACES.filter(([k]) => chips[k] && r.places?.[k]?.note).map(([k, n]) => `${n}: ${r.places[k].note}`);
        return why.length ? why.join(' ') : 'Choose a place to save to.';
      }
      return r.reason;
    };
    const closeWith = v => { if (closed) return; closed = true; ctl.abort(); window.removeEventListener('keydown', key_, true); layer.remove(); back?.focus?.({preventScroll: true}); resolve(v); };

    const status = h('p', {class: 'svstatus', 'aria-hidden': 'true'});
    // the four count boxes are filters: one pressed shows only the cards in that group (pressed again, all of them)
    let filter = null;
    const filterNames = {new: 'New', replace: 'Replace', skip: 'Already saved', bad: 'Can’t save'};
    const pill = (cls, label, cat) => {
      const n = h('div', {class: 'n'}, '0');
      const b = h('button', {type: 'button', class: 'svpill ' + cls, 'aria-pressed': 'false', title: `Show only ${label}`, onclick: () => {
        filter = filter === cat ? null : cat;
        paintAll();
        if (filter) for (const sn of seasons) { const e = seasonEls.get(sn); if (e) e.d.open = rowsOf(sn).some(r => catOf(r) === filter); }  // open the seasons that have some
      }}, n, h('div', {class: 'l'}, label));
      return [b, n];
    };
    const [pNew, nNew] = pill('p-ok', 'New', 'new'), [pRep, nRep] = pill('p-warn', 'Replace', 'replace'), [pSkip, nSkip] = pill('', 'Already saved', 'skip'), [pBad, nBad] = pill('p-bad', 'Can’t save', 'bad');
    const chipEls = SAVE_PLACES.map(([k, label]) => {
      const why = savePlaceOff(k);
      return h('button', {type: 'button', class: 'svchip', 'aria-pressed': String(chips[k]), disabled: !!why, title: why, onclick: e => {
        chips[k] = !chips[k]; e.currentTarget.setAttribute('aria-pressed', String(chips[k]));  // remembered (cf.saveOff) only when Save is pressed
        paintAll(); }}, label);
    });
    const refreshChip = h('button', {type: 'button', class: 'svchip hidden', 'aria-pressed': 'true', onclick: e => { refreshOn = !refreshOn; paintTotals(); }}, '');
    const count = h('span', {class: 'grow'}), tools = h('div', {class: 'svtools hidden'}, count);
    const openAll = h('button', {type: 'button', class: 'svchip sm', onclick: () => list.querySelectorAll('details').forEach(d => { d.open = true; })}, 'Open all');
    const closeAll = h('button', {type: 'button', class: 'svchip sm', onclick: () => list.querySelectorAll('details').forEach(d => { d.open = false; })}, 'Close all');
    const againChip = h('button', {type: 'button', class: 'svchip sm hidden', 'aria-pressed': 'false', onclick: () => {
      again = !again;
      if (again && !detailed) {  // the cards that are up to date weren't looked at closely: ask again, with the detail, for the seasons that have some (the rest keep their answer and their ticks)
        detailed = true;
        const redo = seasons.filter(sn => rowsOf(sn).some(r => r.state === 'skip'));
        for (const sn of redo) { reloading.add(sn); paintSeason(sn); }
        paintTotals(); load(redo, true); return;
      }
      for (const sn of seasons) for (const r of rowsOf(sn)) if (r.state === 'skip') on.set(key(sn, r), again);
      paintAll(); }}, 'Save all again');
    tools.append(openAll, closeAll, againChip);
    const notes = h('div', {class: 'svnotes'});
    const list = h('div', {class: 'svlist', tabindex: '-1'});
    const what = h('div', {class: 'svwhat', 'aria-live': 'polite', 'aria-atomic': 'true'});
    const cancelBtn = h('button', {type: 'button', class: 'svbtn', onclick: () => closeWith(null)}, 'Cancel');
    const goBtn = h('button', {type: 'button', class: 'primary svbtn', disabled: true, onclick: () => {
      try { localStorage.setItem('cf.saveOff', JSON.stringify(SAVE_PLACES.map(([x]) => x).filter(x => !chips[x] && !savePlaceOff(x)))); } catch {}
      const items = [];
      for (const sn of seasons) for (const r of rowsOf(sn)) if (isOn(sn, r)) {
        const places = avail(r);
        items.push({sn, code: r.code, places, expect: Object.fromEntries(places.filter(k => r.expect?.[k]).map(k => [k, r.expect[k]]))});
      }
      closeWith({items, refresh: refreshOn && media.on && items.some(i => i.places.includes('tv'))});
    }}, 'Save cards');
    const layer = h('div', {class: 'svd', onclick: e => { if (e.target === layer) closeWith(null); }},
      h('div', {class: 'svbox', role: 'dialog', 'aria-modal': 'true', 'aria-label': title},
        h('div', {class: 'svhead'}, h('h2', {}, title), status),
        h('div', {class: 'svsum'}, pNew, pRep, pSkip, pBad),
        h('div', {class: 'svdest', role: 'group', 'aria-label': 'Where to save'}, ...chipEls, refreshChip),
        tools,
        notes, list,
        h('div', {class: 'svfoot'}, what, h('div', {class: 'svbtns'}, cancelBtn, goBtn))));

    // one season's block: a heading with its own tick (a third state when some are ticked) and the episodes under it
    const seasonEls = new Map(), rowBoxes = new Map();  // rows are not redrawn when a box is ticked (focus and scroll stay)
    function seasonEl(sn) {
      let el = seasonEls.get(sn);
      if (el) return el;
      const box = h('input', {type: 'checkbox', class: 'tickbox', 'aria-label': `Include ${swn(series, sn).toLowerCase()}`, disabled: true, onchange: () => {
        for (const r of rowsOf(sn)) if (doable(sn, r) && (!filter || catOf(r) === filter)) { on.set(key(sn, r), box.checked); const b = rowBoxes.get(key(sn, r)); if (b) b.checked = box.checked; }
        paintTotals(); }});
      const name = h('div', {class: 'sn'}, swn(series, sn)), sc = h('div', {class: 'sc'}, 'Waiting…');
      const d = h('details', {class: 'svseason'}, h('summary', {}, h('span', {class: 'svtick', onclick: e => { if (e.target === box) return e.stopPropagation(); e.preventDefault(); e.stopPropagation(); box.click(); }}, box), h('div', {style: {minWidth: '0'}}, name, sc), h('span', {class: 'svchev', 'aria-hidden': 'true'})));
      el = {d, box, sc, first: true};
      seasonEls.set(sn, el); list.append(d);
      return el;
    }
    const placeNames = (r, kind) => SAVE_PLACES.filter(([k]) => avail(r).includes(k) && r.places[k].action === kind).map(([, n]) => n);
    function rowEl(sn, r) {
      const c = catOf(r), can = doable(sn, r), k = key(sn, r);
      const box = h('input', {type: 'checkbox', class: 'tickbox', checked: isOn(sn, r), disabled: !can, 'aria-label': `${r.code} ${r.title}`, onchange: () => { on.set(k, box.checked); syncSeasonBox(sn); paintTotals(); }});
      rowBoxes.set(k, box);
      const reps = placeNames(r, 'replace'), news = placeNames(r, 'new'), lines = [];
      const why = whyOf(r);
      if (why) lines.push(h('div', {class: 'why' + (c === 'bad' ? ' bad' : /outside/.test(why) ? ' warn' : '')}, why));
      if (can && (reps.length || news.length)) lines.push(h('div', {class: 'why'}, [reps.length ? `Replaces: ${andList(reps)}.` : '', news.length ? `New in: ${andList(news)}.` : ''].filter(Boolean).join(' ')));
      if (can && chips.backup && r.still?.remove?.length) lines.push(h('div', {class: 'why warn'}, `Removes the older ${r.still.remove.length === 1 ? 'still' : 'stills'} ${andList(r.still.remove)} from Backup’s Stills.`));
      const label = c === 'skip' ? 'Saved' : c === 'bad' ? 'Can’t save' : c === 'replace' ? 'Replace' : 'New';
      return h('label', {class: 'svrow' + (can ? '' : ' off')}, h('span', {class: 'svtick'}, box), h('span', {class: 'svbadge ' + c}, label),
        h('div', {class: 'svtxt'}, h('div', {class: 'c'}, r.code), h('div', {class: 't'}, r.title), ...lines));
    }
    function syncSeasonBox(sn) {  // the season's own tick: all, none, or some
      const el = seasonEl(sn), act = rowsOf(sn).filter(r => doable(sn, r) && (!filter || catOf(r) === filter)), k = act.filter(r => isOn(sn, r)).length;
      el.box.disabled = !act.length; el.box.checked = !!act.length && k === act.length; el.box.indeterminate = k > 0 && k < act.length;
    }
    function paintSeason(sn) {
      const el = seasonEl(sn), plan = plans.get(sn);
      el.d.querySelectorAll(':scope > .svrow, :scope > .svmore').forEach(x => x.remove());
      if (!plan) { el.sc.textContent = 'Waiting…'; el.box.disabled = true; return; }
      if (plan.error) {
        el.sc.textContent = 'Couldn’t check'; el.box.disabled = true;
        el.d.append(h('div', {class: 'svmore err'}, plan.error, h('button', {type: 'button', class: 'ghost', onclick: () => { plans.delete(sn); paintSeason(sn); load([sn]); }}, 'Try again')));
        el.d.open = true; return;
      }
      const rows = rowsOf(sn), cats = rows.map(catOf), n = c => cats.filter(x => x === c).length;
      const hidden = rows.filter(r => r.state === 'skip' && !again).length, shown = filter ? rows.filter((r, i) => cats[i] === filter) : rows.filter(r => !(r.state === 'skip' && !again) && r.state !== 'noimage' );
      el.d.classList.toggle('hidden', !!filter && !shown.length);  // a filter leaves out the seasons with none of that group
      const bits = [];
      if (n('new')) bits.push(`<b class="g">${n('new')} new</b>`);
      if (n('replace')) bits.push(`<b class="w">${n('replace')} replace</b>`);
      if (n('bad')) bits.push(`<b class="r">${n('bad')} can’t save</b>`);
      if (n('skip')) bits.push(`${n('skip')} already saved`);
      if (n('noimage')) bits.push(`${n('noimage')} no image yet`);
      el.sc.innerHTML = (bits.join(' · ') || 'Nothing to save') + (reloading.has(sn) ? ' · checking…' : '');
      for (const r of shown) el.d.append(rowEl(sn, r));
      if (!filter && (hidden || n('noimage'))) el.d.append(h('div', {class: 'svmore'}, [hidden ? `${plural(hidden, 'episode')} already saved and up to date: not listed.` : '', n('noimage') ? `${plural(n('noimage'), 'episode')} with no image yet: not listed.` : ''].filter(Boolean).join(' ')));
      syncSeasonBox(sn);
      if (el.first && !filter) { el.first = false; el.d.open = !multi || n('replace') + n('bad') > 0; }  // a long list opens only where something needs a look
    }
    function paintTotals() {
      let c = {new: 0, replace: 0, skip: 0, bad: 0}, noimg = 0, files = 0, kept = 0, repl = 0, rem = 0;
      const places = new Set(), hit = new Set();
      for (const sn of seasons) for (const r of rowsOf(sn)) {
        const cat = catOf(r);
        if (cat === 'noimage') noimg++; else c[cat]++;  // each box counts every card of its group, ticked or not, so a box and its filtered list agree
        if (isOn(sn, r)) {
          const a = avail(r); files += a.length; a.forEach(k => places.add(k)); hit.add(sn);
          if (chips.backup && r.still) { if (r.still.action === 'new') kept++; else if (r.still.action === 'replace') { repl++; rem += r.still.remove.length; } }
        }
      }
      const total = [...hit].reduce((a, sn) => a + rowsOf(sn).filter(r => isOn(sn, r)).length, 0), ready = seasons.every(sn => plans.has(sn) && !reloading.has(sn));
      nNew.textContent = c.new; nRep.textContent = c.replace; nSkip.textContent = c.skip; nBad.textContent = c.bad;
      for (const [b, cat] of [[pNew, 'new'], [pRep, 'replace'], [pSkip, 'skip'], [pBad, 'bad']]) { b.setAttribute('aria-pressed', String(filter === cat)); b.disabled = !c[cat] && filter !== cat; }
      const anyChip = SAVE_PLACES.some(([k]) => chips[k]);
      const names = savePlaceNames([...places]);
      what.textContent = !anyChip ? 'Choose at least one place to save to.' : total ? `Writes ${plural(files, 'file')}: ${plural(total, 'card')} to ${names}, in ${seasonsOf(series, hit.size)}.` + (refreshOn && media.on && places.has('tv') ? ` Then asks ${media.name} to refresh.` : '') + (ready ? '' : ` Still checking: only the cards ticked now are saved.`) : ready ? 'Nothing is ticked.' : 'Still checking. Tick cards as they appear.';
      goBtn.disabled = !total || !anyChip;  // (cards can be saved while the other seasons are still being checked: only what is ticked is saved)
      goBtn.textContent = total ? `Save ${plural(total, 'card')}` : 'Save cards';
      refreshChip.classList.toggle('hidden', !media.on); refreshChip.disabled = !chips.tv; refreshChip.textContent = `Refresh ${media.name}`;
      refreshChip.setAttribute('aria-pressed', String(refreshOn && !!chips.tv && media.on));
      const lines = [];
      if (chips.backup && (kept || repl)) lines.push(h('p', {}, `Backup’s Stills: ${[kept ? `${kept} kept` : '', repl ? `${repl} replaced` : '', rem ? `${plural(rem, 'older file')} removed` : ''].filter(Boolean).join(', ')}.`));
      const made = [...plans.values()].map(p => p.backup_new).find(Boolean);
      if (made && chips.backup) lines.push(h('p', {class: 'w'}, `Backup folder will be created: ${made}`));
      for (const n of new Set([...plans.values()].flatMap(p => p.notes || []))) if (/^Not saved to (Backup|Mediux)/.test(n) && chips[/Backup/.test(n) ? 'backup' : 'mediux']) lines.push(h('p', {class: 'w'}, n));
      const ni = seasons.reduce((a, sn) => a + rowsOf(sn).filter(r => r.state === 'noimage').length, 0);
      if (ni) lines.push(h('p', {}, `${plural(ni, 'episode')} with no image yet.`));
      if (filter) lines.unshift(h('p', {}, `Showing only ${filterNames[filter]}. Press it again to show all. Ticked cards that aren’t shown are still saved.`));
      notes.replaceChildren(...lines);
      const hasSkip = seasons.some(sn => rowsOf(sn).some(r => r.state === 'skip'));
      const needs = seasons.some(sn => rowsOf(sn).some(r => (r.state === 'new' || r.state === 'replace') && catOf(r) !== 'bad'));
      againChip.classList.toggle('hidden', !!only || !(again || (ready && hasSkip && !needs)));
      againChip.setAttribute('aria-pressed', String(again));
      for (const b of [openAll, closeAll]) b.classList.toggle('hidden', !multi);
      tools.classList.toggle('hidden', !multi && againChip.classList.contains('hidden'));
      count.textContent = multi ? `${seasons.length} ${swp(series)}` + (ready ? ` · ${hit.size} with cards ticked` : '') : '';
    }
    function paintAll() { for (const sn of seasons) if (plans.has(sn)) paintSeason(sn); paintTotals(); }

    // two seasons are asked at a time (each is a lot of looking at files on the NAS); a season arrives, is drawn, and can be ticked at once.
    // again: the cards that were up to date are being looked at closely because "Save all again" was turned on, so they start ticked
    async function load(which, again_ = false) {
      let next = 0, finished = 0;
      const one = async sn => {
        try {
          const plan = await api(`/api/show/${sid}/save-plan`, {method: 'POST', json: {season: sn, ...(detailed ? {detail: true} : {})}, signal: ctl.signal});
          if (closed) return;
          if (only) plan.episodes = plan.episodes.filter(r => only.has(r.code));
          for (const r of plan.episodes) {
            if (only && r.state === 'skip') r.reason = 'Selected, so saved again';
            if (again_ && r.state === 'skip') on.set(key(sn, r), true);
            else if (!on.has(key(sn, r))) on.set(key(sn, r), (!!r.ticked && (!!only || sn === seasons[0])) || (again && r.state === 'skip'));  // every season is listed; only the open one starts ticked
          }
          if (plan.media?.name) media = plan.media;
          plans.set(sn, plan);
        } catch (e) { if (closed || e.name === 'AbortError') return; plans.set(sn, {error: e.message}); }
        reloading.delete(sn);
        paintSeason(sn); paintTotals();
      };
      const worker = async () => {
        while (next < which.length && !closed) {
          const sn = which[next++];
          status.textContent = which.length > 1 ? `Checking ${lc} ${Math.min(finished + 1, which.length)} of ${which.length}…` : `Checking ${swn(series, sn).toLowerCase()}…`;
          status.removeAttribute('aria-hidden');
          await one(sn);
          finished++;
        }
      };
      await Promise.all([worker(), worker()]);
      if (closed) return;
      status.textContent = 'Nothing has been written yet. Check what will happen.';
      paintAll();
      if (document.activeElement === cancelBtn && !goBtn.disabled && !seasons.some(sn => rowsOf(sn).some(r => catOf(r) === 'replace' && isOn(sn, r)))) goBtn.focus();  // nothing will be replaced: Enter can save
    }
    // own keys (not dialog()'s Enter-means-OK: a long list is Tab and Space): Esc cancels, Tab stays inside
    function key_(e) {
      if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); closeWith(null); }
      else if (e.key === 'Tab') {
        const f = [...layer.querySelectorAll('button, input, summary')].filter(x => !x.disabled && !x.closest('.hidden') && x.offsetParent !== null);
        if (!f.length) return;
        const i = f.indexOf(document.activeElement);
        e.preventDefault(); f[(i + (e.shiftKey ? f.length - 1 : 1)) % f.length].focus();
      }
    }
    window.addEventListener('keydown', key_, true);
    document.body.append(layer);
    for (const sn of seasons) seasonEl(sn);
    paintTotals();
    cancelBtn.focus();  // a save may replace files: Cancel is where focus starts, so a stray Enter saves nothing
    load(seasons);
  });
}

// a template was edited (or its PSD imported again): offer to save the cards already saved with it, in every show. Only the places
// chosen in the Save pop-up (remembered in cf.saveOff) are written. A card whose saved file was changed outside CardForge, or is gone,
// is left alone and counted; for the others the file as it is now is sent (`expect`), so one that changes before it is reached is
// left alone too.
async function offerTemplateResave(name) {
  let all;
  try { all = await api(`/api/recipes/${encodeURIComponent(name)}/saved-cards`); } catch { return; }
  if (!all.length) return;
  const left = all.filter(c => c.file_check === 'changed' || c.file_check === 'missing'), list = all.filter(c => !left.includes(c));
  const off = savedOff(), places = SAVE_PLACES.map(([k]) => k).filter(k => !off.includes(k) && !savePlaceOff(k));
  const shows = [...new Set(all.map(c => c.title))];
  const named = shows.length <= 4 ? shows.join(', ') : `${shows.slice(0, 3).join(', ')} and ${shows.length - 3} more`;
  const leftText = left.length ? `${plural(left.length, 'card')} will be left alone: ${left.length === 1 ? 'its' : 'their'} saved file was changed outside CardForge or is gone. ` : '';
  if (!list.length) return toast(`${plural(all.length, 'saved card')} use “${name}” (${named}). ${leftText}Nothing was saved again.`, 10000);
  if (!places.length) return toast('Choose a place to save to first (Save → Save cards).');
  if (!await ask(`${plural(all.length, 'saved card')} use “${name}” (${named}). ${leftText}Save ${left.length ? `the other ${list.length}` : 'them'} again with the updated template, to ${savePlaceNames(places)}?`, {ok: 'Save again', cancel: 'Not now'})) return;
  const items = list.map(c => ({sid: c.sid, sn: c.season, code: c.code, places, expect: c.expect || {}}));
  const label = `Saving cards · “${name}”`;
  let job;
  try { job = (await api('/api/save-job', {method: 'POST', json: {items, refresh: places.includes('tv'), label}})).job; }
  catch (e) { return toastError(e.message); }
  const {results, stopped, id, plex} = await followPull(job, label);
  toast(saveSummary(results, plex, list.length, stopped, left.length ? ` ${plural(left.length, 'card')} left alone because ${left.length === 1 ? 'its' : 'their'} file was changed outside CardForge or is gone.` : ''), 10000);
  api(`/api/pull/${id}`, {method: 'DELETE'}).catch(() => {});
  if (S.sid) refreshCounts(S.sid);
}
// before downloading: if some of these episodes already have a saved image in Stills, ask whether
// to use them (the rest are downloaded) or download every image online. true / false, or null to cancel.
function askSavedStills(eps) {
  const n = eps.filter(e => e?.z_still).length;
  if (!n) return Promise.resolve(true);
  return new Promise(resolve => {
    const pick = v => { S.onClose = null; closeModal(); resolve(v); };
    S.onClose = () => resolve(null);
    modal(h('h2', {style: {marginTop: 0}}, 'Saved stills found'),
      h('p', {}, `${n === eps.length ? (n === 1 ? 'This episode has' : `All ${n} episodes have`) : `${n} of ${plural(eps.length, 'episode')} have`} a saved image in Stills.`),
      h('div', {class: 'row wrap end sheetfoot'},
        h('button', {class: 'ghost', onclick: () => pick(null)}, 'Cancel'),
        h('button', {onclick: () => pick(false)}, 'Download all online'),
        h('button', {class: 'primary', onclick: () => pick(true)}, n === eps.length ? 'Use saved stills' : 'Use saved stills, download the rest')));
  });
}
const liveUpdate = (sid, sn, code) => S.sid === sid && S.season === sn ? S.updateOne?.(code) : null;
// counts are re-read after every saved card; on the slow NAS an older answer can arrive after a newer one,
// so only the answer to the latest request is shown
let countsAsked = 0;
async function refreshCounts(sid) {
  const mine = ++countsAsked;
  try {
    const p = (await api('/api/progress')).find(x => x.id === sid)?.seasons || {};
    if (S.sid !== sid || mine !== countsAsked) return;
    document.querySelectorAll('.seasons small[data-sn]').forEach(el => { const q = p[el.dataset.sn]; el.textContent = q ? `${q.cards}/${q.episodes}` : ''; });
    document.querySelectorAll('.seasons i[data-sbar]').forEach(el => { const q = p[el.dataset.sbar]; el.style.width = q && q.episodes ? pct(q.cards, q.episodes) + '%' : '0%'; });
    const bar = $('[data-showprog]'); if (bar) fillShowProg(bar, p);  // the line in the show's header follows the same counts
  } catch {}
}
// the thin progress line in the show page's header: green for cards made, amber for those still missing (the shared status
// colours), with "X of Y cards" beside it; from the per-season counts the seasons list already has
function fillShowProg(el, p) {
  const rows = Object.values(p || {}), n = rows.reduce((a, q) => a + q.episodes, 0), c = Math.min(n, rows.reduce((a, q) => a + q.cards, 0));
  el.replaceChildren(h('div', {class: 'bar2', 'aria-hidden': 'true'}, h('i', {class: 's-ok', style: {width: pct(c, n) + '%'}}), h('i', {class: 's-warn', style: {width: (n ? 100 - pct(c, n) : 0) + '%'}})),
    h('span', {class: 'small'}, `${c} of ${n} cards`));
}
// the tabs on the show page: Cards (the seasons, Download / Save and the episodes), Settings (template and show settings, with the Auto Create switch)
const SHOW_TABS = [['cards', 'Cards'], ['settings', 'Settings']];

async function showPage(sid, sn, openCode) {
  sid = +sid;
  const v = $('#view');
  v.replaceChildren(pageSpinner());
  const [show, templates, prog] = await Promise.all([api('/api/show/' + sid), api('/api/recipes'), api('/api/progress?id=' + sid)]);
  S.show = show;
  const s = show.series;
  // every season Sonarr lists episodes for, downloaded or not (Specials last)
  const hasEps = n => (s.season_files[n] || 0) > 0 || (s.season_total?.[n] || 0) > 0;
  const seasons = s.seasons.filter(n => n > 0 && hasEps(n));
  if (hasEps(0)) seasons.push(0);
  // the open tab goes back to Cards for another show, a link to an episode, or another season; showPage(sid, S.season) calls
  // (after Save settings, Reset, the template editor) keep it. S.season still holds the previous season here.
  if (S.tabSid !== sid || openCode || (sn !== undefined && +sn !== S.season) || !SHOW_TABS.some(t => t[0] === S.tab)) S.tab = 'cards';
  S.tabSid = sid;
  S.sid = sid;
  S.season = sn !== undefined ? +sn : (seasons.find(n => { const p = prog.find(x => x.id === sid)?.seasons?.[n]; return p && p.cards < p.episodes; }) ?? seasons.find(n => s.season_files[n]) ?? seasons[0]);
  const sp = prog.find(x => x.id === sid)?.seasons || {};
  // Templates: the main one (every card, unless its season or the episode has its own), the show's other templates, and a template per season
  const tsel = h('select', {'aria-label': 'Main template', onchange: async e => { const name = e.target.value;
    try { await api('/api/show/' + sid, {method: 'PUT', json: {recipe: name}}); } catch (err) { e.target.value = show.recipe; return toastError(err.message); }
    show.recipe = name; toastOk('Main template set'); await reloadTemplates(); await loadEps(); refreshCards(); offerResave(name); }},
    templates.map(t => h('option', {value: t}, t)));
  tsel.value = show.recipe;
  const others = () => show.templates.filter(t => t !== show.recipe);
  const seasonLabel = n => n === 0 ? 'Specials' : swn(show.series_word, n);
  // the show's lists as the server has them now (a template taken off the show is no season's template any more)
  const reloadTemplates = async () => { try { const f = await api('/api/show/' + sid); show.templates = f.templates; show.season_templates = f.season_templates || {}; } catch {} drawExtras(); };
  const putTemplates = async list => { await api('/api/show/' + sid, {method: 'PUT', json: {templates: list}}); await reloadTemplates(); };
  // other templates for this show (e.g. Treehouse of Horror): a season's template below, or an episode's own in its editor
  const extras = h('div', {class: 'chips tplextras'});
  const seasonSels = h('div', {class: 'tplseasons'}), seasonBlk = h('div', {class: 'tplblk'}, h('b', {}, `${sw(show.series_word)} templates`), seasonSels);
  const drawExtras = () => {
    const list = others();
    extras.replaceChildren(...list.map(t => h('span', {class: 'chip on'}, t, ' ',
      h('button', {class: 'closebtn sm', title: 'Remove from this show', 'aria-label': `Remove ${t} from this show`, onclick: async () => {
        try { await putTemplates(show.templates.filter(x => x !== t)); await loadEps(); refreshCards(); } catch (e) { toastError(e.message); } }}, icon('x')))), addBtn);
    // a template per season: only once the show has another template to choose
    seasonBlk.classList.toggle('hidden', !list.length);
    const st = show.season_templates || {};
    seasonSels.replaceChildren(...seasons.map(n => {
      const sel = h('select', {onchange: async e => {
        const name = e.target.value, next = {...(show.season_templates || {})};
        if (name) next[n] = name; else delete next[n];
        try { await api('/api/show/' + sid, {method: 'PUT', json: {season_templates: next}}); }
        catch (err) { toastError(err.message); return drawExtras(); }
        show.season_templates = next; toastOk(`Template set for ${seasonLabel(n)}`); await loadEps(); refreshCards(); offerResave(name || show.recipe, n);
      }}, h('option', {value: ''}, 'Main template'), list.map(t => h('option', {value: t}, t)));
      sel.value = list.includes(st[n]) ? st[n] : '';
      return h('label', {}, seasonLabel(n), sel);
    }));
  };
  const fontWarn = h('div');
  const importTpl = async () => {
    const f = await pickPsdOrZip(); if (!f) return;
    const on = await askPsdLayers(f); if (on === null) return;  // the layers a PSD has switched off: which to import
    const done = busy(addBtn, 'Importing…');
    try {
      const r = await postTemplateImport(`/api/show/${sid}/template`, f, '', 'template', on);
      if (!r) { done(); return; }
      if (![...tsel.options].some(o => o.value === r.name)) tsel.append(h('option', {value: r.name}, r.name));
      if (!show.templates.includes(r.name)) show.templates.push(r.name);
      tsel.value = show.recipe = r.default;
      showFontWarn(r.missing_fonts); drawExtras();
      toast(r.default === r.name ? `Imported “${r.name}” as this show’s main template` : `Imported “${r.name}”. It’s under Other templates.`, 6000); await loadEps(); refreshCards(); await offerFontUpload(r.missing_fonts); offerTemplateResave(r.name);
    } catch (e) { toastError(e.message); }
    done();
  };
  // a template already in Design, added to this show
  const addFromDesign = async () => {
    let all;
    try { all = await api('/api/recipes'); } catch (e) { return toastError(e.message); }
    const list = all.filter(t => !show.templates.includes(t));
    if (!list.length) return toast('Every template in Design is already on this show.');
    popMenu(addBtn, 'Templates from Design', list.map(t => [t, async () => {
      try { await putTemplates([...show.templates, t]); toastOk(`Added “${t}”. It’s under Other templates.`); } catch (e) { toastError(e.message); } }]));
  };
  const newTpl = async () => { const r = await newFromDefault(s.title, sid); if (!r) return; adjust(r.name, () => showPage(sid, S.season), sid); };
  const addBtn = h('button', {class: 'menubtn', 'aria-haspopup': 'menu', onclick: e => popMenu(e.currentTarget, 'Add template', [
    ['From Design', addFromDesign], ['Import a PSD or zip', importTpl], ['New, starting from Default', newTpl]])}, icon('plus'), 'Add template');
  drawExtras();
  const showFontWarn = missing => fontWarn.replaceChildren(missing?.length ? h('div', {class: 'warn fontwarn'},
    `Missing fonts: ${missing.join(', ')} `, h('button', {onclick: uploadFonts}, 'Upload fonts')) : null);

  const grid = h('div', {class: 'eps'});
  // Download: episodes with no card and no image yet. If there are none, offer to download every episode again.
  // every episode Sonarr lists, with or without a video file yet (a video frame is the only source that needs one)
  // an episode marked Done is left out, unless "Download again" is ticked (a ticked season is then downloaded in full)
  const canPull = (e, again = false) => again || !e.skip;
  const toPull = e => !e.skip && !e.z_card && !e.still;
  // every season's episodes, for the "all seasons" actions
  async function allSeasons(btn) {
    const done = busy(btn, 'Checking seasons…'), eps = [];
    try { for (const n of seasons) for (const e of await api(`/api/show/${sid}/season/${n}`)) eps.push({...e, sn: n}); }
    finally { done(); }
    return eps;
  }
  // Download images is a job on the server (pulljob.py): it carries on while this page is hidden (another app in front on a phone).
  // Here we only start it, follow its progress and say the result; the same follow-up runs when the page is opened mid-job.
  async function finishPull(job, label, multi, resumed = false) {
    lock(true);
    try {
      const {results, stopped, id} = await followPull(job, label, resumed);
      const lines = results, missed = lines.filter(x => /nothing|failed|:.*error/i.test(x));
      toast(`Found images for ${lines.length - missed.length} of ${plural(lines.length, 'episode')}${stopped ? ' (stopped)' : ''}.` + (missed.length ? '\n' + (multi ? missed.slice(0, 12).join('\n') + (missed.length > 12 ? `\n…and ${missed.length - 12} more` : '') : missed.join('\n')) : ''), multi ? 10000 : 8000);
      api(`/api/pull/${id}`, {method: 'DELETE'}).catch(() => {});
    } finally { lock(false); }
  }
  async function startPull(items, localFirst, label, multi) {
    lock(true);
    let job;
    try { job = (await api(`/api/show/${sid}/pull`, {method: 'POST', json: {items, local_first: localFirst, label}})).job; }
    catch (e) { lock(false); toastError(e.message); return; }
    await finishPull(job, label, multi);
  }
  const pullAcross = (list, localFirst) => startPull(list.map(e => ({sn: e.sn, code: e.code})), localFirst, `Downloading images · ${seasonsOf(show.series_word, new Set(list.map(e => e.sn)).size)}`, true);
  async function pullCodes(codes) {
    const localFirst = await askSavedStills(codes.map(c => S.eps.find(e => e.code === c)));
    if (localFirst === null) return;
    const sn = S.season;  // the season this run is for, even if another season is opened while it runs
    await startPull(codes.map(code => ({sn, code})), localFirst, 'Downloading images', false);
  }
  // One run for a list of cards: items = [{sn, code, places, expect}], one request each (the places and, from the save preview, what each
  // card file looked like then, so one that changed since is left alone). Then one media server refresh per season that got cards.
  async function saveItems(items, {refresh = true, label = 'Saving cards'} = {}) {
    lock(true);
    try {
      const seasonsN = new Set(items.map(i => i.sn)).size, lbl = seasonsN > 1 ? `${label} · ${seasonsOf(show.series_word, seasonsN)}` : label;
      let job;
      try { job = (await api('/api/save-job', {method: 'POST', json: {items: items.map(i => ({sid, sn: i.sn, code: i.code, ...(i.places ? {places: i.places} : {}), ...(i.expect ? {expect: i.expect} : {})})), refresh, label: lbl}})).job; }
      catch (e) { toastError(e.message); return; }
      await finishSave(job, lbl, items.length);
    } finally { lock(false); }
  }
  async function finishSave(job, label, total, resumed = false) {
    const {results, stopped, id, plex} = await followPull(job, label, resumed);
    toast(saveSummary(results, plex, total, stopped), 10000);
    api(`/api/pull/${id}`, {method: 'DELETE'}).catch(() => {});
    await refreshCounts(sid);
  }
  // the save preview, then the save of what was ticked: season(s) to look at, `only` = just these episodes
  async function previewSave(seasonList, {only = null, title, onGo} = {}) {
    const r = await saveDialog({sid, seasons: seasonList, only, word: sw(show.series_word), series: show.series_word, title});
    if (r && r.items.length) { onGo?.(); await saveItems(r.items, {refresh: r.refresh}); }
  }
  async function updateOne(code) {  // refresh just this episode's tile
    const sn = S.season;
    const fresh = (await api(`/api/show/${sid}/season/${sn}?code=${encodeURIComponent(code)}`)).find(e => e.code === code);  // only this episode, not the whole season
    const i = S.eps.findIndex(e => e.code === code);
    if (!fresh || i < 0 || S.season !== sn) return;
    // an episode that has just got its first image: its picture turns over (top to bottom) and the image is on the other side.
    // The image is loaded first, so the back is never empty; if it doesn't load (or the page is set to reduced motion) the tile just updates.
    const tileOf = () => grid.querySelector(`.ep[data-code="${CSS.escape(code)}"]`), area = tileOf()?.querySelector('.img');
    let flip = false;
    if (area && !S.eps[i].still && !S.eps[i].z_card && fresh.still && !matchMedia('(prefers-reduced-motion:reduce)').matches) {
      const src = `/api/show/${sid}/ep/${sn}/${code}/card.jpg?k=${fresh.card_key}`;
      const fake = {dataset: {src}, clientWidth: area.clientWidth};
      flip = await new Promise(ok => { const im = new Image(), t = setTimeout(() => ok(false), 8000); im.onload = () => { clearTimeout(t); THUMB_SEEN.add(src); ok(true); }; im.onerror = () => { clearTimeout(t); ok(false); }; im.src = thumbSrc(fake); });
      if (flip && S.season === sn && tileOf()?.querySelector('.img') === area)
        await area.animate([{transform: 'perspective(900px) rotateX(0deg)'}, {transform: 'perspective(900px) rotateX(90deg)'}], {duration: 260, easing: 'ease-in'}).finished.catch(() => {});
      else flip = false;
    }
    if (S.season !== sn) return;
    S.eps[i] = fresh; refreshCards();
    if (flip) tileOf()?.querySelector('.img')?.animate([{transform: 'perspective(900px) rotateX(-90deg)'}, {transform: 'perspective(900px) rotateX(0deg)'}], {duration: 260, easing: 'ease-out'});
  }
  S.pullCodes = pullCodes; S.updateOne = updateOne;
  S.previewSave = previewSave;
  // a new default template: saved cards that use it are now out of date, so offer to save them again
  // only: one season, after its own template changed; else the main template changed (seasons with their own template don't follow it)
  async function offerResave(name, only) {
    let eps;
    try { eps = await allSeasons(svBtn); } catch { return; }
    const own = show.season_templates || {};
    const list = eps.filter(e => e.still && e.done && !e.recipe && (only !== undefined ? e.sn === only : !others().includes(own[e.sn])));
    if (!list.length) return;
    // the pop-up is the question (Cancel is "Not now"), so the cards aren't asked about twice
    await previewSave([...new Set(list.map(e => e.sn))], {only: new Set(list.map(e => e.code)), title: `Template changed to “${name}”: save ${plural(list.length, 'saved card')} again?`});
  }
  const seasonName = () => S.season === 0 ? 'Specials' : S.season ? swn(show.series_word, S.season) : sw(show.series_word);  // the open season, for the menus
  const lock = on => { dlBtn.disabled = svBtn.disabled = on; };  // one download or save at a time
  // which seasons to download images for: a popup like the save preview, one tickable row per season (the open one ticked)
  const seasonsFirst = () => [S.season, ...seasons.filter(n => n !== S.season)];
  function downloadDialog() {
    return new Promise(resolve => {
      const order = seasonsFirst(), data = new Map(), on = new Map(), rows = new Map();
      let again = false, local = true, closed = false;
      const finish = v => { if (closed) return; closed = true; S.onClose = null; closeModal(); resolve(v); };
      S.onClose = () => { closed = true; resolve(null); };
      const goBtn = h('button', {class: 'primary', disabled: true, onclick: () => {
        const list = [];
        for (const n of order) if (on.get(n)) for (const e of data.get(n) || []) if (again ? canPull(e, true) : toPull(e)) list.push({...e, sn: n});
        if (!list.length) return toast(again ? 'No episodes to download images for.' : 'Nothing to download: every ticked episode already has a card or an image.');
        finish({list, localFirst: local});
      }}, 'Download images');
      const allBtn = h('button', {type: 'button', class: 'ghost sm dlall', onclick: () => {  // Select all / Select none for every season in the list
        const to = ![...on.values()].every(Boolean);
        for (const n of order) { on.set(n, to); const r = rows.get(n); if (r && !r.box.disabled) r.box.checked = to; }
        sync();
      }});
      const sync = () => { goBtn.disabled = ![...on.values()].some(Boolean); allBtn.textContent = [...on.values()].every(Boolean) ? 'Select none' : 'Select all'; };
      const paint = n => {
        const r = rows.get(n), eps = data.get(n);
        if (!eps) return;
        const need = eps.filter(toPull).length, have = eps.filter(e => canPull(e, again)).length - need;
        r.sub.textContent = [need ? `${need} ${need === 1 ? 'needs' : 'need'} images` : 'No images needed', have ? `${have} already have a card or image` : ''].filter(Boolean).join(' · ');
        r.box.disabled = false; r.box.checked = !!on.get(n);
      };
      for (const n of order) {
        const box = h('input', {type: 'checkbox', class: 'tickbox', disabled: true, 'aria-label': `Download ${swn(show.series_word, n)}`, onchange: () => { on.set(n, box.checked); sync(); }});
        const sub = h('div', {class: 'sc'}, 'Checking…');
        rows.set(n, {box, sub});
        on.set(n, n === S.season);
      }
      sync();
      const againBox = h('input', {type: 'checkbox', class: 'tickbox', onchange: () => { again = againBox.checked; localBox.checked = local = !again; for (const n of order) paint(n); }});  // downloading again means from the online sources: saved stills off (tick it back to use them)
      const localBox = h('input', {type: 'checkbox', class: 'tickbox', checked: true, onchange: () => { local = localBox.checked; }});
      modal(h('h2', {style: {marginTop: 0}}, 'Download images'),
        h('div', {class: 'dlhead'}, h('p', {class: 'muted'}, `Choose which ${swp(show.series_word)} to download images for.`), order.length > 1 ? allBtn : null),
        h('div', {class: 'dlseasons'}, ...order.map(n => h('label', {class: 'dlrow'}, rows.get(n).box,
          h('div', {style: {minWidth: '0'}}, h('div', {class: 'sn'}, swn(show.series_word, n)), rows.get(n).sub)))),
        h('label', {class: 'dlrow dlagain'}, againBox, h('div', {}, h('div', {}, 'Download and replace'),
          h('div', {class: 'sc'}, 'Each image is replaced and its framing reset. Text changes stay. Episodes marked Done are included.'))),
        h('label', {class: 'dlrow dlagain'}, localBox, h('div', {}, h('div', {}, 'Use saved images from Stills first'),
          h('div', {class: 'sc'}, 'Where an episode has one. Untick to download every image online.'))),
        h('div', {class: 'row wrap end sheetfoot'}, h('button', {class: 'ghost', onclick: () => finish(null)}, 'Cancel'), goBtn));
      (async () => {  // each season's episodes, one after another (the NAS is slow)
        for (const n of order) {
          if (closed) return;
          try { data.set(n, S.season === n && S.eps?.length ? S.eps.map(e => ({...e})) : await api(`/api/show/${sid}/season/${n}`)); paint(n); }
          catch (e) { rows.get(n).sub.textContent = 'Couldn’t check'; }
        }
        sync();
      })();
    });
  }
  const doPullDialog = async () => { const r = await downloadDialog(); if (r) await pullAcross(r.list, r.localFirst); };
  const dlBtn = h('button', {class: 'menubtn', 'aria-haspopup': 'dialog', onclick: doPullDialog}, icon('download'), 'Download images');
  // opened while a download for this show is running (or just ended without its result being shown): pick it up
  (async () => {
    let job; try { job = (await api('/api/pull')).job; } catch { return; }
    if (!job || !job.sids.includes(sid) || S.sid !== sid || PULL_FOLLOWED) return;
    lock(true);
    try {
      if (job.kind === 'save') await finishSave(job, job.label, job.total, true);
      else await finishPull(job, job.label, job.seasons.length > 1, true);
    } finally { lock(false); }
    await loadEps(); refreshCards(); refreshCounts(sid);  // what finished while the page was away
  })();
  // Save: straight to the save preview, which lists every season with its own tick (the open season is checked first)
  const doSaveDialog = () => previewSave(seasonsFirst(), {title: 'Save cards'});
  const svLabel = h('span', {}, 'Save cards');  // "Save cards (3)" while 3 cards wait to be saved (refreshCards)
  const svBtn = h('button', {class: 'primary menubtn', 'aria-haspopup': 'dialog', onclick: doSaveDialog}, icon('save'), svLabel);

  const settings = showSettings(show);
  settings.classList.remove('hidden');  // shown by its tab, not by a button
  const tplPanel = h('div', {class: 'panel tplbar'}, h('div', {class: 'sec'}, 'Templates'),
    h('div', {class: 'tplblk'}, h('b', {}, 'Main template'), tsel, h('div', {class: 'muted small'}, `Every card uses this unless its ${sw(show.series_word).toLowerCase()} or episode has its own.`)),
    h('div', {class: 'tplblk'}, h('b', {}, 'Other templates'), extras), seasonBlk);
  const seasonPanel = h('div', {class: 'panel seasonpanel'}, h('div', {class: 'sec'}, sw(show.series_word)),
    h('div', {class: 'seasons'}, seasons.map(n => h('button', {class: n === S.season ? 'on' : '', onclick: e => { S.seasonStrip = {sid, left: e.currentTarget.parentNode.scrollLeft}; location.hash = `#/show/${sid}/s/${n}`; }},  // the page is rebuilt for the new season: the row of seasons keeps its place (below)
      // the season's poster: from its Posters folder, else TMDB, else the show's (made on the NAS, see posters.py)
      s.season_thumbs?.[n] ? h('img', {class: 'sposter', src: s.season_thumbs[n], alt: '', loading: 'lazy', onerror: e => e.target.replaceWith(h('div', {class: 'sposter'}))}) : null,
      h('span', {class: 'sname'}, n ? [h('span', {class: 'sn-s'}, show.series_word === 'mini' ? 'M' : `S${n}`), h('span', {class: 'sn-l'}, swn(show.series_word, n))] : 'Specials'),  // the short name on phones and iPads, the long one on a wide desktop screen
       h('small', {'data-sn': n}, sp[n] ? `${sp[n].cards}/${sp[n].episodes}` : ''),
       h('span', {class: 'sbar', 'aria-hidden': 'true'}, h('i', {'data-sbar': n, style: {width: sp[n] ? pct(sp[n].cards, sp[n].episodes) + '%' : '0%'}}))))));
  // tab bodies: all built here once, so switching never reloads anything; the hidden class (not the hidden attribute) hides them
  // draw this template's editor preview once in the background (a moment after the page opens, once per template per visit), so Adjust opens with it ready
  S.warmed = S.warmed || new Set();
  { const wn = show.recipe || 'Default', wk = sid + '|' + wn;
    if (!S.warmed.has(wk)) { S.warmed.add(wk); setTimeout(() => { if (!document.hidden) api('/api/template-warm', {method: 'POST', json: {name: wn, sid}}).catch(() => { S.warmed.delete(wk); }); }, 300); } }
  const editTemplate = () => adjust(show.recipe || 'Default', () => showPage(sid, S.season), sid);  // the show's default template, in the template editor (back here when it's saved)
  // Download and Save: pinned above the tab bar on phones and iPads, in the left panel on a wide desktop screen (style.css, "Show page layout")
  const actionsBar = h('div', {class: 'actions pinbar'}, dlBtn, svBtn);
  const seasonsBox = h('div', {class: 'steps'}, seasonPanel);
  setTitle(s.title, sn !== undefined || openCode ? seasonName() : '');  // the tab's title: the show, and its season when the address names one
  const seasonHead = h('div', {class: 'seasonhead'}, h('h2', {}, seasonName()), h('span', {class: 'muted small', 'data-seasonhead': ''}));
  const bodies = {
    cards: h('div', {}, seasonHead, grid),
    settings: h('div', {}, h('div', {class: 'steps'}, tplPanel), settings),
  };
  const tabBtns = {};
  const setTab = (k, focus) => {
    S.tab = k;
    if (wrap) wrap.dataset.tab = k;  // phones and iPads hide the seasons and the pinned bar on Settings
    for (const [t] of SHOW_TABS) { bodies[t].classList.toggle('hidden', t !== k); tabBtns[t].setAttribute('aria-selected', String(t === k)); tabBtns[t].tabIndex = t === k ? 0 : -1; }
    if (focus) tabBtns[k].focus();
    drawBulk();  // the selection bar belongs to Cards: gone on the other tabs (it also closes its open menus), back from S.picked
  };
  const tabs = h('div', {class: 'pilltabs showtabs', role: 'tablist', 'aria-label': 'Show page', onkeydown: e => {
    const i = SHOW_TABS.findIndex(t => t[0] === S.tab), to = e.key === 'ArrowRight' ? i + 1 : e.key === 'ArrowLeft' ? i - 1 : e.key === 'Home' ? 0 : e.key === 'End' ? SHOW_TABS.length - 1 : null;
    if (to === null) return;
    e.preventDefault(); setTab(SHOW_TABS[(to + SHOW_TABS.length) % SHOW_TABS.length][0], true); }},
    SHOW_TABS.map(([k, l]) => tabBtns[k] = h('button', {type: 'button', class: 'tab', role: 'tab', id: 'showtab-' + k, 'aria-controls': 'showpanel-' + k, onclick: () => setTab(k)}, l)),
    // wide desktop only (style.css): Template and Posters beside Cards / Settings; they open the editor / the posters page rather than a tab
    h('button', {type: 'button', class: 'tab xtab', title: 'Edit this show’s template', onclick: editTemplate}, 'Template'),
    h('button', {type: 'button', class: 'tab xtab', onclick: () => { location.hash = '#/posters/tv-' + sid; }}, 'Posters'));
  for (const [k] of SHOW_TABS) { bodies[k].id = 'showpanel-' + k; bodies[k].setAttribute('role', 'tabpanel'); bodies[k].setAttribute('aria-labelledby', 'showtab-' + k); }
  const heroProg = Object.keys(sp).length ? h('div', {class: 'showprog', 'data-showprog': ''}) : null;
  if (heroProg) fillShowProg(heroProg, sp);
  const heroEl = h('div', {class: 'hero'}, h('div', {class: 'bg', style: {backgroundImage: s.fanart ? `url("${rimg(s.fanart)}")` : 'none'}}),
      h('div', {class: 'in'}, s.poster ? h('img', {class: 'p', src: s.thumb || rimg(s.poster), alt: ''}) : null,
        h('div', {class: 'grow'}, h('a', {class: 'back', href: '#/'}, icon('back'), 'Shows'),
          h('div', {class: 'herotitle'}, h('h1', {}, s.title),
            null),
          h('div', {class: 'pills'}, (show.network_used || show.network) ? h('span', {class: 'pill net'}, show.network_used || show.network) : null, s.year ? h('span', {class: 'pill'}, s.year) : null, statusPill(s.status),
            show.links.map(l => h('a', {class: 'pill link', href: l.url, target: '_blank', rel: 'noopener'}, l.label, icon('external')))),
          heroProg,
          show.tmdb_note ? h('div', {class: 'small tmdbnote'}, show.tmdb_note) : null)));
  let wrap, wrapKids;
  v.replaceChildren(pageBack('#/', 'Shows'),
    // one grid on a wide desktop screen (style.css, min-width 1280px); on smaller screens the wrapper is a plain block
    h('div', {class: 'showwrap'}, fontWarn, wrapKids = h('div', {class: 'showside'}, heroEl, actionsBar, seasonsBox), h('div', {class: 'showmain'}, h('div', {class: 'ptbtns'}, h('button', {class: 'ghost', title: 'Edit this show’s template', onclick: editTemplate}, icon('type'), 'Template'), h('a', {class: 'btn ghost', href: '#/posters/tv-' + sid}, icon('image'), 'Posters')), tabs, bodies.cards, bodies.settings)));
  wrap = wrapKids.parentNode;
  setTab(S.tab);
  seasonScroller(seasonPanel);
  if (S.seasonStrip && S.seasonStrip.sid === sid) { const row = seasonPanel.querySelector('.seasons'); if (row) row.scrollLeft = S.seasonStrip.left; }  // a phone's one-line row of seasons stays where it was scrolled
  S.seasonStrip = null;
  await loadEps();
  refreshCards();
  // draw the other seasons' card previews in the background (a show at most every 2 minutes)
  if (S.season !== undefined && Date.now() - ((S.warmAt ||= {})[sid] || 0) > 120000) {
    S.warmAt = {[sid]: Date.now()};  // only the latest show: a warm-up for another show replaces this one
    api(`/api/show/${sid}/warm?season=${S.season}&w=${+localStorage.getItem('cf_thumb_w') || 640}`, {method: 'POST'}).catch(() => {});
  }
  checkFonts();
  if (openCode) {  // opened from a notification: straight to that episode's card
    const e = S.eps.find(x => x.code === openCode);
    if (e) { setTab('cards'); history.replaceState(null, '', `#/show/${sid}/s/${S.season}`); openCard(e); }
  }

  async function loadEps() {  // a show with nothing downloaded yet has no season to open
    S.eps = S.season === undefined ? [] : await api(`/api/show/${sid}/season/${S.season}`); }
  async function checkFonts() {
    try { const [r, f] = await Promise.all([api('/api/recipes/' + encodeURIComponent(show.recipe)), api('/api/fonts')]);
      const need = [r.title?.font, ...(r.texts || []).filter(t => !t.hidden).map(t => t.font)].filter(Boolean);
      showFontWarn([...new Set(need.filter(n => !f.known.includes(n.toLowerCase())))]); } catch {}
  }
  function refreshCards() {
    const t = Date.now();
    S.picked = new Set([...(S.picked || [])].filter(c => S.eps.some(e => e.code === c)));
    grid.replaceChildren(...S.eps.map(e => {
      const img = e.still ? `/api/show/${sid}/ep/${S.season}/${e.code}/card.jpg?k=${e.card_key}` : e.z_card ? thumb(e.z_card_path, 480, e.z_card_mtime) : null;
      const [cls, label] = e.skip ? ['ok', 'Done'] : e.still ? (e.done ? (e.changed ? ['warn', 'Changed'] : ['ok', 'Saved']) : ['warn', 'New']) : e.z_card ? ['ok', 'Saved'] : ['off', 'No image'];
      const box = h('input', {type: 'checkbox', class: 'pick', 'aria-label': `Select ${e.code}`, checked: S.picked.has(e.code), onclick: ev => { ev.stopPropagation();
        ev.target.checked ? S.picked.add(e.code) : S.picked.delete(e.code); tile.classList.toggle('picked', ev.target.checked); drawBulk(); }});
      const tile = h('div', {class: 'ep' + (S.picked.has(e.code) ? ' picked' : '') + (BUSY_CODES.has(e.code) ? ' busy' : ''), 'data-code': e.code, onclick: () => S.picked.size ? box.click() : openCard(e)},
        h('div', {class: 'img'}, img ? h('img', {'data-src': img, alt: ''}) : h('span', {}, 'No image yet')),
        box, stPill(label, cls, {class: 'glass'}),
        h('div', {class: 'm'}, h('div', {class: 'code'}, e.code, e.video ? null : h('span', {class: 'novid'}, ' · ' + (e.aired || 'no air date'))), h('div', {class: 't', title: e.title}, e.title),
          // the saved card file was replaced or edited outside CardForge (not the same as Changed: that is the design changing here)
          e.file_check === 'changed' ? h('div', {class: 'fchg', title: 'The saved card file is not the one CardForge wrote. Save the card again to replace it.'}, 'File changed outside CardForge')
            : e.file_check === 'missing' ? h('div', {class: 'fchg', title: 'The saved card file is no longer where CardForge put it.'}, 'Card file not found') : null));
      return tile;
    }));
    loadThumbsInOrder(grid);  // one at a time, top first
    if (!S.eps.length) grid.replaceChildren(h('p', {class: 'muted'}, S.season === undefined
      ? 'Nothing downloaded yet. Episodes appear here once Sonarr has them.' : `No episodes listed for this ${sw(show.series_word, 1)}.`));
    const waiting = S.eps.filter(e => e.still && !e.skip && (!e.done || e.changed)).length;  // the New and Changed cards
    svLabel.textContent = waiting ? `Save cards (${waiting})` : 'Save cards';
    seasonHead.querySelector('[data-seasonhead]').textContent = S.eps.length ? plural(S.eps.length, 'episode') : '';
    drawBulk();
  }
  S.refreshCards = async () => { await loadEps(); refreshCards(); };

  // shown while cards are selected: one pill (✕ · "N selected" · Save); "N selected" opens a Bloom menu with the
  // other actions
  function drawBulk() {
    const old = $('.bulkbar');
    if (old) { document.querySelectorAll('.ctxmenu').forEach(m => { if (old.contains(m._bloom?.btn)) bloomClose(m, true); }); old.remove(); }
    if (!S.picked?.size || S.tab !== 'cards' || !location.hash.startsWith('#/show/')) return;
    const codes = [...S.picked];
    const run = async (btn, text, fn) => { const done = busy(btn, text); try { await fn(); } catch (e) { toastError(e.message); } done(); await loadEps(); refreshCards(); };
    const bulk = (set, msg) => api(`/api/show/${sid}/season/${S.season}/bulk`, {method: 'POST', json: {codes, set}}).then(() => toast(msg.replace('#', codes.length)));
    // Mark as Complete is one toggle: when every selected card is already marked, it takes the mark off instead
    const allMarked = () => S.eps.filter(x => S.picked.has(x.code)).every(x => x.skip);
    const count = h('button', {class: 'menubtn bulkcount', 'aria-haspopup': 'menu', onclick: e => popMenu(e.currentTarget, `${plural(codes.length, 'card')} selected`, [
      [codes.length > 1 ? 'Download Images' : 'Download Image', () => { S.picked.clear(); drawBulk(); S.pullCodes(codes); }],
      allMarked() ? ['Mark as Incomplete', () => run(count, '…', () => bulk({skip: false}, 'Marked # as not complete'))]
        : ['Mark as Complete', () => run(count, '…', () => bulk({skip: true}, 'Marked # as Complete'))],
      ...(show.templates.length > 1 ? [['Template…', () => popMenu(count, 'Template for these cards', show.templates.map(t =>
        [t === show.recipe ? `${t} (main)` : t, () => run(count, '…', () => bulk({recipe: t}, `Template “${t}” set for # card(s)`))]))]] : []),
      ['Title font…', async () => { let fonts; try { fonts = await api('/api/fonts'); } catch (e) { return toastError(e.message); }
        const own = show.season_title_fonts_on ? (show.season_title_fonts || {})[String(S.season)] : '';  // the season's font only counts while the show's switch is on
        const set = S.eps.filter(x => S.picked.has(x.code)).map(x => x.title_font || '');
        const now = set.length && set.every(f => f === set[0]) ? set[0] : null;  // the font every selected card has (''= none), or null when they differ
        pickTitleFont(fonts, own, now, f => run(count, '…', () => f ? bulk({title_font: f}, 'Title font set for # card(s)') : bulk({title_font: null}, 'Title font cleared for # card(s)'))); }],
      ['Sub-line…', async () => { const set = S.eps.filter(x => S.picked.has(x.code)).map(x => x.subline || ''), now = set.length && set.every(t => t === set[0]) ? set[0] : '';
        const v = await askText('Sub-line under the season and episode for these cards (leave blank to use the template’s):', now, {ok: 'Set'}); if (v === null) return;
        run(count, '…', () => v.trim() ? bulk({subline: v.trim()}, 'Sub-line set for # card(s)') : bulk({subline: null}, 'Sub-line cleared for # card(s)')); }],
      ...(S.season === 0 ? [[`${sw(show.series_word)} title…`, async () => { const v = await askText(`${sw(show.series_word)} title for these specials (leave blank for “Special”):`, '', {ok: 'Set'}); if (v === null) return;
        run(count, '…', () => bulk({season_label: v.trim()}, `${sw(show.series_word)} title set for # special(s)`)); }]] : []),
      ['Clear…', async () => { if (!await ask(`Clear ${codes.length} card(s)? This removes their image, framing and text changes. Saved card files stay.`, {ok: 'Clear', danger: true})) return;
        run(count, '…', () => api(`/api/show/${sid}/season/${S.season}/bulk`, {method: 'POST', json: {codes, clear: true}}).then(() => { S.picked.clear(); toastOk(`Cleared ${codes.length} card(s)`); })).then(drawBulk); }, 'danger'],
    ], 'left')}, `${codes.length} selected`, icon('chevron'));
    document.body.append(h('div', {class: 'bulkbar', role: 'toolbar', 'aria-label': 'Selected cards'},
      h('button', {class: 'ghost closebtn', 'aria-label': 'Clear the selection', title: 'Clear the selection', onclick: () => { S.picked.clear(); refreshCards(); }}, icon('x')),
      count,
      // with every card selected it becomes Select none
      (all => h('button', {class: 'ghost', onclick: () => { if (all) S.picked.clear(); else S.eps.forEach(x => S.picked.add(x.code)); refreshCards(); }}, all ? 'Select none' : 'Select all'))(S.eps.every(x => S.picked.has(x.code))),
      h('button', {class: 'primary', onclick: async () => { const ready = S.eps.filter(x => S.picked.has(x.code) && x.still).map(x => x.code);
        if (!ready.length) return toast('None of the selected cards has an image yet.');
        S.previewSave([S.season], {only: new Set(ready), title: `Save ${plural(ready.length, 'selected card')}`, onGo: () => { S.picked.clear(); drawBulk(); }}); }}, icon('save'), 'Save')));
  }
}

// Sonarr's status for a show: still airing or finished
const STATUS = {continuing: 'Continuing', ended: 'Ended', upcoming: 'Upcoming'};
const statusPill = st => STATUS[st] ? h('span', {class: 'pill st ' + st, title: 'Status in Sonarr'}, STATUS[st]) : null;

function showSettings(show) {
  const sid = show.series.id, f = {};
  // the Auto Create switch (Settings tab, This show): saves at once
  show.autoBoxes = [];
  show.setAuto = async on => {
    try { await api('/api/show/' + sid, {method: 'PUT', json: {auto: on ? true : null}}); show.auto = on; toast(on ? 'Auto Create on' : 'Auto Create off'); }
    catch (e) { toast(`Couldn’t change Auto Create: ${e.message}`); }
    show.autoBoxes.forEach(b => { b.checked = !!show.auto; });
  };
  // streaming pages: paste (or type) the show's page on one of the sites the image-source plugins read (each plugin's url_field from
  // /api/plugins/sources: label, address patterns, example, whether it takes several pages, the network names the hint points at it for);
  // the service is worked out from the address, which must be a show's page in the form the plugin reads. Saved with Save settings.
  // The list is read on demand: what is known now is used at once, and when /api/plugins/sources is slower than the page the panel fills in
  // as soon as it answers (setProviders below), never depending on how long the page start waited.
  let providers = [], siteList = '';
  const links = {};
  const joinOr = a => a.length > 1 ? a.slice(0, -1).join(', ') + ' or ' + a[a.length - 1] : a[0] || '';
  const setProviders = () => {
    providers = [];
    for (const d of CFPlugins.sources().filter(x => x.url_field)) {
      try { const u = d.url_field; providers.push({k: 'p_' + d.id, key: u.key, many: !!u.many, label: u.label, host: new RegExp(u.host), ok: new RegExp(u.ok, 'i'), eg: u.example, site: u.site, nets: u.nets || d.networks || [],
        row: u.row ?? 1000 + d.order, list: u.list ?? 1000 + d.order, plugin: d.plugin_name}); }
      catch { /* a plugin's address pattern that isn't valid is left out */ }
    }
    providers.sort((a, b) => a.row - b.row);  // the order saved links are listed in
    siteList = joinOr([...providers].sort((a, b) => a.list - b.list).map(p => p.label));
    for (const p of providers) if (!(p.k in links)) links[p.k] = show[p.key] || '';  // a link pasted before the list arrived stays
  };
  setProviders();
  // the line above the link box: where the show airs, and which site's page to paste. A name in a provider's nets is a part of the network's
  // name; "=name" is the whole name. The first provider that fits (in the order of the saved links) is the one.
  const joinNames = a => a.length > 1 ? a.slice(0, -1).join(', ') + ' and ' + a[a.length - 1] : a[0] || '';
  const siteFor = n => { n = (n || '').toLowerCase();
    return n ? providers.find(p => p.nets.some(m => m && (m[0] === '=' ? n === m.slice(1).toLowerCase() : n.includes(m.toLowerCase())))) : null; };
  let siteListKnown = CFPlugins.sourcesLoaded();
  const streamNote = () => {
    if (!siteListKnown) return 'Looking up the sites CardForge can read…';
    if (!providers.length) return 'No streaming site plugin is on, so there is no page to paste. Turn one on in Settings → Plugins.';
    const title = show.series.title, nets = show.network_list || [], used = (f.net && f.net.value) || show.network_used || show.network || '', site = siteFor(used);
    const sites = siteList;
    if (!nets.length) return `To pull more episode images for ${title}, besides TMDB, paste the link to its page on ${sites}.`;
    const airs = `${title} airs on ${joinNames(nets)}.`;
    if (!site) return `${airs} CardForge can read show pages from ${sites}: paste the link to the ${title} page to pull more episode images, besides TMDB.`;
    return `${airs} To pull images for this show from ${used} paste the link to the ${title} page from ${site.site}.`; };
  const streamTxt = h('div', {class: 'muted small'});
  const streams = h('div', {class: 'streams'});
  const linkIn = h('input', {type: 'url', inputmode: 'url', placeholder: 'Paste a link to the show’s page', 'aria-label': 'Streaming page link', autocomplete: 'off'});
  const linkMsg = h('div', {class: 'muted small'});
  const addLink = () => {
    const raw = linkIn.value.trim(); if (!raw) return;
    let u; try { u = new URL(/^https?:\/\//i.test(raw) ? raw : 'https://' + raw); } catch { linkMsg.textContent = 'That isn’t a web address.'; return; }
    const p = providers.find(x => x.host.test(u.hostname.toLowerCase()));
    if (!p) { linkMsg.textContent = `CardForge can read show pages from ${siteList}, not ${u.hostname}.`; return; }
    if (!p.ok.test(u.pathname)) { linkMsg.textContent = `That ${p.label} link isn’t a show’s page. It should look like ${p.eg}`; return; }
    const had = links[p.k]; linkIn.value = '';
    if (p.many) {  // a site that lists a few seasons per page (Disney+ does): paste the page of each season you need
      const all = had.split('\n').filter(Boolean); if (!all.includes(u.href)) all.push(u.href); links[p.k] = all.join('\n');
      linkMsg.textContent = `Added a ${p.label} page. Paste more for other seasons. Select Save settings to keep them.`; drawStreams(); return;
    }
    links[p.k] = u.href;
    linkMsg.textContent = `${had ? 'Replaced the' : 'Added the'} ${p.label} page. Select Save settings to keep it.`; drawStreams();
  };
  linkIn.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); addLink(); } });
  linkIn.addEventListener('paste', () => setTimeout(addLink, 0));  // a pasted link is added straight away
  const drawStreams = () => streams.replaceChildren(
    ...providers.filter(p => links[p.k]).flatMap(p => (p.many ? links[p.k].split('\n').filter(Boolean) : [links[p.k]]).map(url => h('div', {class: 'streamrow'},
      h('span', {class: 'streamname'}, p.label, p.plugin ? pluginTag(p.plugin) : null),
      h('a', {class: 'streamurl muted small', href: url, target: '_blank', rel: 'noopener', title: url}, p.many ? (url.match(/season=([0-9a-f]{4})/) ? 'Season page ' + url.match(/season=([0-9a-f]{4})/)[1] + '…' : 'Show page') : url.replace(/^https?:\/\/(www\.)?/, '')),
      h('button', {class: 'ghost closebtn', title: `Remove this ${p.label} page`, 'aria-label': `Remove this ${p.label} page`, onclick: () => { links[p.k] = p.many ? links[p.k].split('\n').filter(x => x && x !== url).join('\n') : ''; linkMsg.textContent = `Removed the ${p.label} page. Select Save settings to keep the change.`; drawStreams(); }}, icon('x'))))),
    h('div', {class: 'row copyrow'}, linkIn, h('button', {onclick: addLink}, icon('plus'), 'Add')), linkMsg);
  drawStreams();
  if (!CFPlugins.sourcesLoaded()) CFPlugins.loadSources().then(() => { siteListKnown = true; setProviders(); drawStreams(); streamTxt.textContent = streamNote(); });
  const val = k => links[k] || '';
  const tick = (key, on, title, note, onchange) => h('label', {class: 'swrow'},
    h('span', {class: 'ticktext'}, title, h('small', {class: 'muted'}, note)),
    f[key] = h('input', {type: 'checkbox', class: 'switch', role: 'switch', checked: on, onchange}));
  const group = (title, ...kids) => h('div', {class: 'setgroup'}, h('div', {class: 'sec'}, title), ...kids);
  // Automation (Settings → Automation) decides what this row shows. The Auto Create switch is only shown in "manual" and is only sent then
  // (saving the form never changes the stored flag under the other choices); the element stays in the form either way.
  const autoRow = () => {
    const sc = show.auto_scope || 'manual';
    const sw = tick('auto', show.auto, 'Auto Create', 'New episodes get their image and card made for you (how they’re handled: Settings → Automation)', e => show.setAuto(e.target.checked));
    if (sc === 'manual') return sw;
    sw.style.setProperty('display', 'none', 'important');  // .swrow's own display is !important, so .hidden can't hide it
    const note = t => h('div', {class: 'swnote muted small'}, t);
    return [sw, sc === 'off' ? note('Automation is off (Settings → Automation).')
      : show.auto_by_scope ? h('div', {class: 'swrow'}, h('span', {class: 'ticktext'}, 'Automated', h('small', {class: 'muted'}, 'All continuing shows'), h('small', {class: 'muted'}, 'Set in Settings → Automation.')))
      : note(`Not automated: ${show.auto_why || 'it doesn’t qualify'}. (Settings → Automation)`)];
  };
  streamTxt.textContent = streamNote();
  // Title font per season: one row for each season the show has (Specials too), the same list the show page's season tabs use
  const ser = show.series, tfSel = {}; let fontsLoaded = false, tfGroup = null;  // season fonts are sent only after /api/fonts answered (else they would be wiped)
  const titleFonts = [...ser.seasons.filter(n => n > 0 && ((ser.season_files[n] || 0) > 0 || (ser.season_total?.[n] || 0) > 0)),
    ...((ser.season_files[0] || 0) > 0 || (ser.season_total?.[0] || 0) > 0 ? [0] : [])];
  const box = h('div', {class: 'panel hidden showset'}, h('div', {class: 'setgroups'},
    group('Library',
      h('div', {class: 'form'},
        // this show's folder in Backup: only when a Backup folder is set (Settings → Folders)
        backupOn() ? h('label', {}, 'Backup folder', f.z = h('select', {}, h('option', {value: ''}, '(none)'))) : (f.z = h('select', {}), null),
        h('label', {}, 'TV Shows folder', f.tv = h('select', {},
          h('option', {value: ''}, show.tv_found || show.tv_folder ? `Automatic: ${show.tv_auto}` : 'Automatic (not found)'))),
        h('label', {}, 'TMDB id', f.tmdb = h('input', {value: show.tmdb_id || '', inputmode: 'numeric'})),
        h('label', {}, 'Seasons are called', f.sword = h('select', {}, h('option', {value: ''}, 'Automatic'), h('option', {value: 'season'}, 'Season (Season 1)'), h('option', {value: 'series'}, 'Series (Series 1)'), h('option', {value: 'mini'}, 'Miniseries (no season number)')))),
      !show.tv_found && !show.tv_folder ? h('div', {class: 'warn', style: {marginTop: 0}}, `Sonarr’s folder “${show.tv_auto}” isn’t in TV Shows: pick the show’s folder above.`) : null),
    group('Streaming pages',
      // which network the show airs on (Sonarr's, then TMDB's); with several, the preferred one picks the image sources
      (show.network_list || []).length ? h('div', {class: 'form netrow'}, h('label', {}, (show.network_list.length > 1 ? 'Preferred network' : 'Network'),
        (f.net = h('select', {onchange: () => { streamTxt.textContent = streamNote(); }}, ...show.network_list.map(n => h('option', {value: n, selected: n === show.network_used}, n)),
          h('option', {value: 'none', selected: !show.network_used}, 'None'))))) : null,  // None: no network's sources or links
      streamTxt, streams,
      // Download images and Automatic cards try this source first; Automatic = the order the network's row gives
      h('div', {class: 'form netrow'}, h('label', {}, 'Default Image Source',
        f.imgsrc = h('select', {}, h('option', {value: ''}, 'Automatic'), ...(show.image_choices || []).map(c => h('option', {value: c.id}, c.name))),
        h('small', {class: 'muted'}, 'Automatic uses the network’s usual order. If the default has no picture, the others are tried.'))) ),
    group('Card text', h('div', {class: 'swlist'},
      tick('notitles', show.no_titles, 'No titles', 'Cards are the image only'),
      tick('threelines', show.three_lines, 'Allow 3 lines of title', 'A title too long for 2 lines, even at the smallest size, is split into 3'),
      titleFonts.length ? tick('tfon', show.season_title_fonts_on, 'Title font per season', 'Draw the title in a different font for each season you choose', e => { tfGroup.classList.toggle('hidden', !e.target.checked); }) : null,
      [1554, 312415].includes(+show.tmdb_id)  /* TMDB: QI, QI XL */ ? tick('letters', show.season_letters, 'Name series with letters', 'Series 1 reads Series A, 24 reads Series X (cards only)') : null)),
    titleFonts.length ? (tfGroup = group('Title font per season',
      h('div', {class: 'muted small'}, 'Draws the title in another font for a season. The template stays as it is, and only the title changes. New episodes and Automatic cards follow this list.'),
      h('div', {class: 'form'}, titleFonts.map(n => h('label', {}, swn(show.series_word, n), tfSel[n] = h('select', {}, h('option', {value: ''}, 'Template’s own font'))))),
      h('div', {class: 'muted small'}, 'A card with its own title font keeps that one.'),
      h('div', {class: 'muted small'}, 'Turning the switch off hides these and draws every title in the template’s own font; your choices are kept for when it’s turned on again.'))) : null,
    group('This show', h('div', {class: 'swlist'},
      autoRow(),
      tick('fin', show.finished, 'Mark as Complete', 'Every card for this show is done')))),
    h('div', {class: 'setfoot'}, h('button', {class: 'primary', onclick: async () => {
      if (f.tv.value !== (show.tv_folder || '')) await api(`/api/show/${sid}/tv-folder`, {method: 'POST', json: {folder: f.tv.value || null}});
      await api('/api/show/' + sid, {method: 'PUT', json: {...(backupOn() ? {z_folder: f.z.value} : {}), tmdb_id: +f.tmdb.value || null, finished: f.fin.checked ? true : null, no_titles: f.notitles.checked ? true : null, ...(f.tfon ? {season_title_fonts_on: f.tfon.checked} : {}), three_lines: f.threelines.checked ? true : null, ...(f.letters ? {season_letters: f.letters.checked ? true : null} : {}), series_word: f.sword.value === 'series' ? true : f.sword.value === 'season' ? false : f.sword.value === 'mini' ? 'mini' : null, ...(show.auto_scope === 'manual' ? {auto: f.auto.checked ? true : null} : {}), preferred_network: f.net && f.net.value !== show.network ? f.net.value : null, image_source: f.imgsrc.value || null, ...(fontsLoaded ? {season_title_fonts: {...Object.fromEntries(Object.entries(show.season_title_fonts || {}).filter(([n]) => !titleFonts.includes(+n))), ...Object.fromEntries(titleFonts.filter(n => tfSel[n].value).map(n => [String(n), tfSel[n].value]))}} : {}), ...Object.fromEntries(providers.map(p => [p.key, val(p.k)]))}});
      toastOk('Saved'); showPage(sid, S.season);
    }}, 'Save settings'), h('span', {class: 'grow'}), h('button', {class: 'ghost', onclick: () => resetShow(sid, show.series.title)}, icon('undo'), 'Reset show…')));
  if (tfGroup) tfGroup.classList.toggle('hidden', !show.season_title_fonts_on);
  f.imgsrc.value = show.image_source || ''; f.sword.value = show.series_word_choice || '';
  if (titleFonts.length) api('/api/fonts').then(fonts => { for (const n of titleFonts) {
    const have = show.season_title_fonts?.[String(n)] || '';
    tfSel[n].append(...(fonts.files || []).map(x => h('option', {value: x}, fontChoiceLabel(fonts, x))));
    tfSel[n].value = have;
    if (have && tfSel[n].value !== have) { tfSel[n].append(h('option', {value: have}, have.replace(/\.(ttf|otf|ttc)$/i, '') + ' (not installed)')); tfSel[n].value = have; } } fontsLoaded = true; }).catch(() => {});
  if (backupOn()) api('/api/zfolders').then(list => { f.z.append(...list.map(x => h('option', {value: x}, x))); f.z.value = show.z_folder || ''; });
  api('/api/tvfolders').then(list => { f.tv.append(...list.map(x => h('option', {value: x}, x))); f.tv.value = show.tv_folder || ''; });
  show.autoBoxes.push(f.auto);
  return box;
}

// ---- start a show over: card files stay on disk, but cards made before now count as not made
function resetShow(sid, title) {
  // asked each time: keep each episode's downloaded image (and its framing), so they needn't be downloaded again
  const keep = h('input', {type: 'checkbox', role: 'switch', checked: true});
  const go = async mode => {
    if (mode === 'all' && !await ask(`Delete every saved ${title} card (${andList([backupOn() && 'in Backup', 'beside the videos', mediuxOn() && 'in Mediux Upload'].filter(Boolean))})? This can't be undone.`, {ok: 'Delete', danger: true})) return;
    let r;
    try { r = await api(`/api/show/${sid}/reset`, {method: 'POST', json: {mode, keep_images: keep.checked}}); }
    catch (e) { return toastError(e.message); }
    closeModal();
    toast(`${title} reset` + (keep.checked ? ' (downloaded images kept)' : '') + (mode === 'all' ? `. ${r.deleted} card file(s) deleted.` : '') + (r.errors?.length ? '\n' + r.errors.join('\n') : ''), 8000);
    showPage(sid, S.season);
  };
  modal(h('h2', {}, `Reset ${title}?`),
    h('p', {class: 'muted small'}, 'Both keep the show settings and the downloaded images in Stills.'),
    h('label', {class: 'check'}, keep, h('span', {}, 'Keep downloaded images ', h('span', {class: 'muted small'}, '(each episode’s image and its framing)'))),
    h('div', {class: 'form'},
      h('button', {class: 'primary', onclick: () => go('fresh')}, 'Start fresh'),
      h('div', {class: 'muted small'}, 'Forgets each episode’s text changes and saved mark (and its image, unless kept). Card files stay but count as not made.'),
      h('button', {class: 'danger', onclick: () => go('all')}, 'Clear everything'),
      h('div', {class: 'muted small'}, 'Same, and deletes the card files too: Cards, the card beside each video, and Mediux.'),
      ),
      h('div', {class: 'sheetfoot'}, h('button', {class: 'ghost', onclick: closeModal}, 'Cancel')));
}

// ---- Remove logo (Settings → Optional tools has the download): mark a logo or watermark on the episode's image, preview the
// fill, and use it. The filled picture is a new image for the episode (like an upload); the downloaded original isn't
// touched. A show can remember where its logo sits. `apply(token)` makes the previewed fill the episode's image.
async function openLogoRemover({sid, season, ep, apply}) {
  let rects = [], spots = [], token = null, showOrig = false, working = false, resultUrl = null, drag = null;
  let tool = 'mark', zoom = 'fit', hist = [], W0 = 0, H0 = 0;  // hist: earlier sets of boxes, for Undo
  api(`/api/show/${sid}/logo-spots`).then(r => { spots = r.spots || []; if (!rects.length && spots.length) { rects = spots.map(x => [...x]); } drawBoxes(); drawBars(); }).catch(() => {});
  api('/api/logo/warm', {method: 'POST'}).catch(() => {});  // load the model while the logo is being marked
  const orig = fileUrl(ep.still.path);  // the full picture, so a zoom stays sharp
  const img = h('img', {alt: 'The episode’s image', draggable: 'false', src: orig});
  const wrap = h('div', {class: 'lgowrap', role: 'group', 'aria-label': 'Drag a box over the logo'}, img);
  const scroller = h('div', {class: 'refscroll lgoscroll'}, wrap);
  const viewbar = h('div', {class: 'refbar'});
  const bars = h('div', {class: 'lgobars'});
  // the three hints sit on top of each other in one grid cell, so the hint's slot is always as tall as the longest and the picture
  // area below it is the same size on every step
  const HINTS = {mark: 'Drag a box over the logo (cover its edges and any glow). Drag a box to move it, drag its corners to resize. Pinch or use the zoom buttons for fine edges; two fingers pan.',
    move: 'Drag to move around the picture. Switch back to Mark to draw boxes.',
    check: 'Check the filled area: zoom in and flip between Result and Original. Use it if it looks right, or go back and mark it again.'};
  const hintSpans = Object.fromEntries(Object.entries(HINTS).map(([k, t]) => [k, h('span', {}, t)]));
  const hint = h('p', {class: 'muted small refhint lgohint'}, ...Object.values(hintSpans));
  const setHint = k => Object.entries(hintSpans).forEach(([n, el]) => el.classList.toggle('off', n !== k));
  const layer = h('div', {class: 'refine lgo', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Remove logo'});
  const remember = h('input', {type: 'checkbox', role: 'switch', checked: true});
  const close = () => { fitWatch.disconnect(); window.removeEventListener('keydown', key, true); window.removeEventListener('resize', resize); if (resultUrl) URL.revokeObjectURL(resultUrl); layer.remove(); };
  function key(e) { if (e.key === 'Escape' && !document.querySelector('.dialog')) { e.preventDefault(); e.stopImmediatePropagation(); close(); } }
  const clamp01 = v => Math.max(0, Math.min(1, v));
  const MAXZ = 8;
  // At Fit the picture area is only as tall as the picture (plus PAD all round, room for the box buttons and corner handles that stick out),
  // so a wide picture on a phone has no big empty bands; the room it leaves is the most it could take (measured with no cap).
  const PAD = 22;
  const fitScale = () => { if (!W0) return 1; scroller.style.maxHeight = '';
    return Math.max(.01, Math.min((scroller.clientWidth - 2 * PAD - 2) / W0, (scroller.clientHeight - 2 * PAD - 2) / H0, 2)); };
  const scale = () => zoom === 'fit' ? fitScale() : zoom;
  const capArea = k => { scroller.style.maxHeight = zoom === 'fit' && W0 ? Math.ceil(H0 * k + 2 * PAD + 2) + 'px' : ''; };
  // sizes the picture for the zoom; keeps the spot at (fx, fy) of the picture under the screen point (cx, cy) (default: the middle of the view)
  const resize = (fx, fy, cx, cy) => {
    if (!W0 && !measure()) return;
    const sr = scroller.getBoundingClientRect(), vr = wrap.getBoundingClientRect();
    if (fx === undefined) { fx = vr.width ? clamp01((sr.left + sr.width / 2 - vr.left) / vr.width) : .5; fy = vr.height ? clamp01((sr.top + sr.height / 2 - vr.top) / vr.height) : .5; cx = sr.left + sr.width / 2; cy = sr.top + sr.height / 2; }
    const k = scale(); wrap.style.width = W0 * k + 'px'; wrap.style.height = H0 * k + 'px'; capArea(k);
    const v2 = wrap.getBoundingClientRect(); scroller.scrollLeft += v2.left + fx * v2.width - cx; scroller.scrollTop += v2.top + fy * v2.height - cy;
    drawView(); };
  // the window's other rows change height (the buttons after a fill, a wrapped hint): at Fit, size the picture again so it never needs scrolling
  const fitWatch = new ResizeObserver(() => { if (zoom === 'fit' && measure()) { resize(); scroller.scrollLeft = 0; scroller.scrollTop = 0; } });
  fitWatch.observe(scroller);
  const setZoom = z => {  // zooming in lands on the marked box (the last one), else the middle
    zoom = z; const r = rects[rects.length - 1], sr = scroller.getBoundingClientRect();
    if (r && z !== 'fit') resize((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, sr.left + sr.width / 2, sr.top + sr.height / 2); else resize(); };
  const drawBoxes = () => {
    wrap.querySelectorAll('.lgobox').forEach(b => b.remove());
    if (token) return;  // a result is showing: no boxes over it
    rects.forEach((r, i) => wrap.append(h('div', {class: 'lgobox' + (drag && drag.i === i ? ' active' : ''), style: {left: r[0] * 100 + '%', top: r[1] * 100 + '%', width: (r[2] - r[0]) * 100 + '%', height: (r[3] - r[1]) * 100 + '%'}},
      h('button', {class: 'lgox' + (r[3] > .84 ? ' above' : ''), 'aria-label': 'Remove this box', title: 'Remove this box', onpointerdown: e => e.stopPropagation(), onclick: () => { hist.push(rects.map(x => [...x])); rects.splice(i, 1); drawBoxes(); drawBars(); }}, icon('x')),
      ...['tl', 'tr', 'bl', 'br'].map(c => h('span', {class: 'lgoh ' + c, 'data-c': c})))));
  };
  const touches = new Map();  // every finger (or the mouse) that is down, by pointer id
  let gest = null;
  const panning = () => tool === 'move' || token;
  const point = (cx, cy) => { const b = wrap.getBoundingClientRect(); return [clamp01((cx - b.left) / b.width), clamp01((cy - b.top) / b.height)]; };
  const undoDrag = () => { if (drag && hist.length) rects = hist.pop(); drag = null; };
  const tvals = () => [...touches.values()];
  const startGesture = () => {  // two fingers: pinch to zoom, drag to pan
    const [a, b] = tvals(), cx = (a[0] + b[0]) / 2, cy = (a[1] + b[1]) / 2, r = wrap.getBoundingClientRect();
    gest = {d: Math.hypot(a[0] - b[0], a[1] - b[1]) || 1, k: scale(), fx: clamp01((cx - r.left) / r.width), fy: clamp01((cy - r.top) / r.height)}; };
  const startPan = () => { const v = tvals(); if (!v.length) return; drag = {mode: 'pan', x: v.reduce((s, q) => s + q[0], 0) / v.length, y: v.reduce((s, q) => s + q[1], 0) / v.length, l: scroller.scrollLeft, t: scroller.scrollTop}; };
  wrap.addEventListener('pointerdown', e => {
    if (working || e.button > 0) return;
    touches.set(e.pointerId, [e.clientX, e.clientY]);
    try { wrap.setPointerCapture(e.pointerId); } catch {}
    e.preventDefault();
    if (touches.size > 1) { undoDrag(); drawBoxes(); drawBars(); return startGesture(); }
    if (panning()) return startPan();
    const [x, y] = point(e.clientX, e.clientY), box = e.target.closest('.lgobox'), hd = e.target.closest('.lgoh');
    hist.push(rects.map(q => [...q]));
    if (box) { const i = [...wrap.querySelectorAll('.lgobox')].indexOf(box); drag = hd ? {mode: 'size', c: hd.dataset.c, i, x: point(e.clientX, e.clientY)[0], y: point(e.clientX, e.clientY)[1], r: [...rects[i]]} : {mode: 'move', i, x: point(e.clientX, e.clientY)[0], y: point(e.clientX, e.clientY)[1], r: [...rects[i]]}; }
    else { rects.push([x, y, x, y]); drag = {mode: 'new', i: rects.length - 1, x, y}; }
    drawBoxes(); });
  wrap.addEventListener('pointermove', e => {
    if (touches.has(e.pointerId)) touches.set(e.pointerId, [e.clientX, e.clientY]);
    if (gest && touches.size > 1) { const [a, b] = tvals(), cx = (a[0] + b[0]) / 2, cy = (a[1] + b[1]) / 2;
      zoom = Math.max(Math.min(fitScale(), .05), Math.min(MAXZ, gest.k * Math.hypot(a[0] - b[0], a[1] - b[1]) / gest.d)); resize(gest.fx, gest.fy, cx, cy); return; }
    if (!drag) return;
    if (drag.mode === 'pan') { const v = tvals(), x = v.reduce((s, q) => s + q[0], 0) / v.length, y = v.reduce((s, q) => s + q[1], 0) / v.length; scroller.scrollLeft = drag.l - (x - drag.x); scroller.scrollTop = drag.t - (y - drag.y); return; }
    if (drag.mode === 'new') { const [x, y] = point(e.clientX, e.clientY); rects[drag.i] = [Math.min(drag.x, x), Math.min(drag.y, y), Math.max(drag.x, x), Math.max(drag.y, y)]; }
    else { const [x, y] = point(e.clientX, e.clientY), [l, t, r, b] = drag.r;
      if (drag.mode === 'move') { const dx = Math.max(-l, Math.min(1 - r, x - drag.x)), dy = Math.max(-t, Math.min(1 - b, y - drag.y)); rects[drag.i] = [l + dx, t + dy, r + dx, b + dy]; }
      else { const L = drag.c[1] === 'l', T = drag.c[0] === 't', ax = clamp01((L ? l : r) + x - drag.x), ay = clamp01((T ? t : b) + y - drag.y), fx = L ? r : l, fy = T ? b : t;
        rects[drag.i] = [Math.min(ax, fx), Math.min(ay, fy), Math.max(ax, fx), Math.max(ay, fy)]; } }
    drawBoxes(); });
  const endDrag = e => {
    touches.delete(e.pointerId);
    if (gest) { if (touches.size < 2) { gest = null; if (touches.size && !token) { /* one finger left after a pinch: wait for all fingers up */ } drag = null; if (touches.size && panning()) startPan(); } drawView(); return; }
    if (!drag) return;
    if (drag.mode === 'pan') { drag = null; if (touches.size) startPan(); return; }
    const r = rects[drag.i];
    if (drag.mode === 'new' && r && (r[2] - r[0] < .01 || r[3] - r[1] < .01)) { rects.splice(drag.i, 1); hist.pop(); }  // a tap, not a box
    else if (drag.mode === 'size' && r && (r[2] - r[0] < .01 || r[3] - r[1] < .01)) { rects[drag.i] = drag.r; hist.pop(); }
    else if (drag.mode !== 'new' && JSON.stringify(r) === JSON.stringify(drag.r)) hist.pop();  // nothing moved
    if (hist.length > 30) hist.shift();
    drag = null; drawBoxes(); drawBars(); };
  wrap.addEventListener('pointerup', endDrag); wrap.addEventListener('pointercancel', endDrag);
  scroller.addEventListener('wheel', e => { if (!(e.ctrlKey || e.metaKey) || !W0) return; e.preventDefault();  // Ctrl + wheel zooms at the pointer
    const r = wrap.getBoundingClientRect(); zoom = Math.max(Math.min(fitScale(), .05), Math.min(MAXZ, scale() * Math.exp(-e.deltaY / 300)));
    resize(clamp01((e.clientX - r.left) / r.width), clamp01((e.clientY - r.top) / r.height), e.clientX, e.clientY); }, {passive: false});
  // Size the picture from its own dimensions. Safari can miss the load event (or report 0 x 0 at that moment), which left W0 at 0:
  // the picture then drew at its natural size, cropped to the top-left, and Fit / 100% / 200% / 400% did nothing. So ask again
  // whenever something needs the size (load, decode, the window opening, a zoom button, the resize watcher).
  const measure = () => { if (!W0 && img.naturalWidth && img.naturalHeight) { W0 = img.naturalWidth; H0 = img.naturalHeight; resize(); } return !!W0; };
  img.addEventListener('load', measure);
  if (img.decode) img.decode().then(measure, () => {});

  // the model is downloaded on request: ask, then wait for it with the progress shown on the button
  const ensureModel = async btn => {
    let st = (await api('/api/tools')).tools.find(t => t.key === 'lama')?.status;
    if (st?.ready) return true;
    if (!await ask('Removing a logo needs a one-time download of the model (about 200 MB). It is kept in CardForge’s data folder and the picture never leaves your computer. You can remove it again under Settings → Optional tools. Download it now?', {ok: 'Download'})) return false;
    const stop = busy(btn, 'Downloading model…');
    try { st = await api('/api/tools/lama/download', {method: 'POST'});
      while (st.state === 'downloading') { await new Promise(r => setTimeout(r, 1000)); st = (await api('/api/tools')).tools.find(t => t.key === 'lama').status;
        if (st.total) btn.lastChild.textContent = ` Downloading model… ${Math.round(st.done / st.total * 100)}%`; } }
    finally { stop(); }
    if (!st.ready) throw new Error(st.error || 'The model didn’t download.');
    return true; };
  const fill = async btn => {
    try {
      if (!await ensureModel(btn)) return;
      working = true; const stop = busy(btn, 'Filling it in…');
      const prog = h('div', {class: 'lgoprog', role: 'status'}, h('div', {class: 'box'}, h('strong', {}, 'Filling in the logo…'),
        h('span', {}, `${rects.length} ${rects.length === 1 ? 'box' : 'boxes'}. This can take a few seconds.`), h('div', {class: 'bar'}, h('i'))));
      wrap.append(prog);
      try { const r = await api(`/api/show/${sid}/ep/${season}/${ep.code}/logo/preview`, {method: 'POST', json: {rects}});
        token = r.headers.get('X-Token'); const blob = await r.blob();
        if (resultUrl) URL.revokeObjectURL(resultUrl); resultUrl = URL.createObjectURL(blob); showOrig = false; img.src = resultUrl; }
      finally { working = false; prog.remove(); stop(); }
      drawBoxes(); drawBars(); drawView();
    } catch (e) { toastError(e.message); } };
  const use = async btn => {
    const stop = busy(btn, 'Saving…');
    try { await apply(token);
      if (remember.checked) await api(`/api/show/${sid}/logo-spots`, {method: 'PUT', json: {spots: rects}}).catch(() => {});
      close(); toast('Logo removed. Original kept.', 5000);
    } catch (e) { stop(); toastError(e.message); } };
  const chip = (label, on, fn) => h('button', {class: 'chip' + (on ? ' on' : ''), 'aria-pressed': String(on), onclick: fn}, label);
  const nearly = (a, b) => Math.abs(a - b) < .005;
  const drawView = () => {  // the tool and zoom row: stays the same whether you're marking or checking the result
    viewbar.replaceChildren(
      ...(token ? [chip('Result', !showOrig, () => { showOrig = false; img.src = resultUrl; drawView(); }), chip('Original', showOrig, () => { showOrig = true; img.src = orig; drawView(); })]
        : [chip('Mark', tool === 'mark', () => { tool = 'mark'; drawView(); drawBars(); }), chip('Move', tool === 'move', () => { tool = 'move'; drawView(); drawBars(); })]),
      h('span', {class: 'grow'}),
      ...[['fit', 'Fit'], [1, '100%'], [2, '200%'], [4, '400%']].map(([z, l]) => chip(l, z === 'fit' ? zoom === 'fit' : (zoom !== 'fit' && nearly(zoom, z)), () => setZoom(z))));
    wrap.classList.toggle('pan', !!panning()); };
  const drawBars = () => {  // two rows on every step: the smaller controls, then the one main button at the right
    if (token) {  // a result: use it, or go back to marking
      setHint('check');
      bars.replaceChildren(
        h('div', {class: 'refbar'}, h('button', {class: 'ghost small', onclick: () => { token = null; showOrig = false; img.src = orig; drawBoxes(); drawBars(); drawView(); }}, icon('back'), 'Mark again'),
          h('span', {class: 'grow'}),
          h('label', {class: 'check small'}, remember, h('span', {}, 'Remember the spot for this show'))),
        h('div', {class: 'refbar'}, h('span', {class: 'grow'}), h('button', {class: 'primary', onclick: e => use(e.currentTarget)}, icon('check'), 'Use this picture')));
      return; }
    setHint(tool === 'move' ? 'move' : 'mark');
    bars.replaceChildren(h('div', {class: 'refbar'},
      h('button', {class: 'ghost small', disabled: !hist.length, onclick: () => { if (hist.length) { rects = hist.pop(); drawBoxes(); drawBars(); } }}, icon('undo'), 'Undo'),
      spots.length ? h('button', {class: 'ghost small', onclick: () => { hist.push(rects.map(x => [...x])); rects = spots.map(x => [...x]); drawBoxes(); drawBars(); }}, 'Use this show’s saved spot') : null,
      h('button', {class: 'ghost small', disabled: !rects.length, onclick: () => { hist.push(rects.map(x => [...x])); rects = []; drawBoxes(); drawBars(); }}, 'Clear'),
      h('span', {class: 'grow'}),
      h('span', {class: 'muted small'}, rects.length ? `${rects.length} ${rects.length === 1 ? 'box' : 'boxes'}` : 'No box yet')),
      h('div', {class: 'refbar'}, h('span', {class: 'grow'}), h('button', {class: 'primary', disabled: !rects.length, onclick: e => fill(e.currentTarget)}, icon('bolt'), 'Fill it in')));
  };
  layer.append(h('div', {class: 'refhead'}, h('h2', {}, `Remove logo · ${ep.code}`), h('button', {class: 'ghost small', onclick: close}, 'Cancel')),
    hint, viewbar, scroller, bars);
  document.body.append(layer); window.addEventListener('keydown', key, true); window.addEventListener('resize', resize);
  drawBoxes(); drawBars(); drawView(); measure();
}

// ---- one card: change image, title, framing, save
function openCard(ep) {
  const sid = S.show.series.id, season = S.season;
  const img = h('img', {alt: ''}), gridC = h('canvas', {class: 'gridlines hidden'});
  const stage = h('div', {class: 'stage holddrag'}, img, gridC); stageWait(stage);
  const drawGrid = () => drawGridLines(gridC, 1280, 720);
  const warn = h('div', {class: 'warn hidden'});
  const autoNote = h('div', {class: 'autonote hidden'}), autoSave = h('span', {});  // filled in for automatic cards
  let crop = {...(ep.crop || {})};
  // text side: for templates whose text sits to one side, this card can have it on the other side or in the middle (pictures follow)
  let natural;  // the template's own side ("left" / "right"; "" when centred), learnt from the first preview
  const sideRow = h('div', {class: 'row hidden'});
  const drawSide = () => {
    sideRow.classList.toggle('hidden', !natural);
    if (!natural) return;
    const cur = ep.side || natural;
    sideRow.replaceChildren(h('label', {class: 'small muted'}, 'Text side'), h('div', {class: 'chips'},
      [['left', 'Left'], ['center', 'Centre'], ['right', 'Right']].map(([v, l]) => h('button', {class: 'chip' + (cur === v ? ' on' : ''), 'aria-pressed': String(cur === v),
        onclick: () => { ep.side = v === natural ? null : v; drawSide(); drawGrad(); refresh(0); persist(); }}, l))));
  };
  // gradient side: apart from the text, this card's gradient can be on the left, on the right or off. Unless set, it follows the text
  let natGrad = '';  // the template's own gradient side ("left" / "right"; "" when it has none)
  const gradRow = h('div', {class: 'row hidden'});
  const gradDefault = () => {
    const cur = ep.side || natural;
    if (!natural || cur === natural) return natGrad;
    return cur === 'center' ? 'none' : (natGrad === 'left' ? 'right' : 'left');
  };
  const drawGrad = () => {
    gradRow.classList.toggle('hidden', !natGrad);
    if (!natGrad) return;
    const cur = ep.gradient || gradDefault();
    gradRow.replaceChildren(h('label', {class: 'small muted'}, 'Gradient'), h('div', {class: 'chips'},
      [['left', 'Left'], ['right', 'Right'], ['none', 'None']].map(([v, l]) => h('button', {class: 'chip' + (cur === v ? ' on' : ''), 'aria-pressed': String(cur === v),
        onclick: () => { ep.gradient = v === gradDefault() ? null : v; drawGrad(); refresh(0); persist(); }}, l))));
  };
  let pt, reqNo = 0, pluginLayout = false;  // pluginLayout: the last preview came from a plugin's card layout (X-Plugin-Layout), which may place the still in a box of another shape
  const ps = previewStream('card', () => refresh(0), stage);
  // each change asks for a new preview; only the newest one is shown (an older, slower one can arrive last)
  const pT = previewTimer(ps);
  const refresh = (d = 120) => { ps.input(); pT(async () => {
    const my = ++reqNo;
    if (!ep.still) { img.removeAttribute('src'); stage.classList.add('empty'); stageReady(stage); return; }
    stage.classList.remove('empty');
    try { const r = await ps.ask('/api/preview', {sid, season, code: ep.code, title: ep.title, crop, episode_label: ep.episode_label || null, season_label: ep.season_label || null, subline: ep.subline || null, no_text: !!ep.no_text, side: ep.side || null, gradient: ep.gradient || null, want_side: natural === undefined, ...(ps.small() ? {scale: .5} : {})});
      if (!r || my !== reqNo) return;  // a newer preview has been asked for
      const blob = await r.blob();
      pluginLayout = r.headers.get('X-Plugin-Layout') === '1';
      if (natural === undefined) { natural = r.headers.get('X-Text-Side') || ''; natGrad = r.headers.get('X-Gradient-Side') || ''; drawSide(); drawGrad(); }
      const w = JSON.parse(r.headers.get('X-Warnings') || '[]').filter(x => !x.startsWith('No still') && !x.startsWith('Font not found'));
      warn.textContent = w.join('\n'); warn.classList.toggle('hidden', !w.length);
      showBlob(img, blob);
    } catch (e) { if (my === reqNo) { warn.textContent = e.message; warn.classList.remove('hidden'); if (!img.src.startsWith('blob:')) img.removeAttribute('src'); } } }, d); };  // a failed first preview doesn't leave the tile's picture looking like the edit
  // edits are stored as you go (so previews and other pages see them); closing without "Save changes" puts the
  // episode back as it was when the editor opened
  const raw = `/api/show/${sid}/ep/${season}/${ep.code}/raw`;
  let original, saved = false, dirty = false;
  const unsavedNote = h('span', {class: 'warntext hidden', role: 'status'}, 'Unsaved changes');
  const mark = () => { dirty = true; unsavedNote.classList.toggle('hidden', !unsaved()); };
  api(raw).then(r => { original = r.episode ?? null; }).catch(() => {});
  const pending = new Set();
  const track = p => { mark(); pending.add(p); p.catch(() => {}).finally(() => pending.delete(p)); return p; };
  let saveT; const persist = () => { mark(); clearTimeout(saveT); saveT = setTimeout(() => track(api(`/api/show/${sid}/ep/${season}/${ep.code}`, {method: 'PUT', json: {title: ep.title, crop, episode_label: ep.episode_label || null, subline: ep.subline || null, no_text: !!ep.no_text, side: ep.side || null, gradient: ep.gradient || null}})), 400); };
  // pan / zoom
  let drag = null;
  // a mouse drags at once; a finger scrolls the page on a swipe and pans the picture after a short hold (holdDrag)
  const startPan = e => { drag = {x: e.clientX, y: e.clientY, cx: crop.x || 0, cy: crop.y || 0}; try { stage.setPointerCapture(e.pointerId); } catch {} return true; };
  holdDrag(stage, {busy: () => !!drag, begin: (hd, e) => startPan(e), mouse: (hd, e) => { startPan(e); }});
  stage.addEventListener('pointermove', e => { if (!drag) return; const r = stage.getBoundingClientRect();
    let x = Math.max(-1, Math.min(1, drag.cx - (e.clientX - drag.x) / r.width * 2)), y = Math.max(-1, Math.min(1, drag.cy - (e.clientY - drag.y) / r.height * 2));
    if (S.snap) { if (Math.abs(x) < .04) x = 0; if (Math.abs(y) < .04) y = 0; }  // Snap: the picture clicks to the centre
    // panning only moves the picture on an axis where it is bigger or smaller than the card (as render.cover works it
    // out; units: still height 1, so the still is `a` wide and the card `c` wide and 1 high); an axis with no room
    // keeps its value, and a drag that changes nothing doesn't redraw or mark the card as edited (not with a plugin's card layout:
    // its box for the still need not be the card's shape, so every pan goes through as before)
    const sw = ep.still && ep.still.width, sh = ep.still && ep.still.height;
    if (!pluginLayout && sw && sh && img.naturalWidth && img.naturalHeight) {
      const a = sw / sh, c = img.naturalWidth / img.naturalHeight, s = Math.max(c / a, 1) * (crop.zoom || 1), tiny = c / 1280;
      if (Math.abs(a * s - c) < tiny) x = crop.x || 0;
      if (Math.abs(s - 1) < tiny) y = crop.y || 0;
      if (x === (crop.x || 0) && y === (crop.y || 0)) return;
    }
    crop = {...crop, x, y}; refresh(50); persist(); });
  stage.addEventListener('pointerup', () => drag = null); stage.addEventListener('pointercancel', () => drag = null);
  stage.addEventListener('wheel', e => { e.preventDefault(); crop = {...crop, zoom: Math.max(.1, Math.min(3, (crop.zoom || 1) - e.deltaY / 800))}; zoom.value = Math.round(crop.zoom * 100); refresh(50); persist(); }, {passive: false});
  // zoom in percent: 100% covers the card, more zooms in, less shows the whole picture smaller (the space around it in
  // the picture's most common colour)
  const zoom = h('input', {type: 'range', min: 10, max: 300, step: 1, value: Math.round((crop.zoom || 1) * 100), 'aria-label': 'Zoom',
    oninput: e => { crop = {...crop, zoom: +e.target.value / 100}; refresh(40); persist(); }});
  const zoomBox = numBox(zoom, '%');
  // move the picture sideways (card pixels), past the edge if need be, to keep faces clear of the title
  const W0 = 1280;
  const setShift = v => { v = Math.max(-W0 / 2, Math.min(W0 / 2, Math.round(v)));
    crop = {...crop, shift: v}; if (!v) delete crop.shift;
    moveSl.value = v; refresh(40); persist(); };
  const moveSl = h('input', {type: 'range', min: -W0 / 2, max: W0 / 2, step: 1, value: crop.shift || 0, 'aria-label': 'Move the picture left or right',
    oninput: e => setShift(+e.target.value)});
  const moveBox = numBox(moveSl, 'px', 'Move');
  const moveRow = h('div', {class: 'row move'},
    h('button', {class: 'ghost small nudge', 'aria-label': 'Move left 5 pixels', onclick: e => { flash(e.currentTarget); setShift((crop.shift || 0) - 5); }}, '‹'),
    moveBox,
    h('button', {class: 'ghost small nudge', 'aria-label': 'Move right 5 pixels', onclick: e => { flash(e.currentTarget); setShift((crop.shift || 0) + 5); }}, '›'),
    h('button', {class: 'ghost small', onclick: () => setShift(0)}, 'Centre'));

  const cands = h('div', {class: 'cands'});
  const candCap = c => {
    const src = c.source.toUpperCase();
    if (c.source === 'z') return `LOCAL · ${String(c.ref || '').split(/[\\/]/).pop()}`;
    if (c.source === 'frame' || c.frame === true) {  // a plugin's video frame (frame: true) shows hundredths, as its frames lie close together
      const t = typeof c.t === 'number' ? c.t : parseFloat(c.ref);
      const hs = Math.round(t * 100), plain = c.source === 'frame';  // hundredths of a second, rounded once so 59.996 can't read 0:60.00
      const secs = plain ? String(Math.floor(t % 60)).padStart(2, '0') : ((hs % 6000) / 100).toFixed(2).padStart(5, '0');
      let s = isFinite(t) ? `${src} · ${plain ? Math.floor(t / 60) : Math.floor(hs / 6000)}:${secs}` : `${src} · ${(c.label || '').split(' ')[0]}`;
      if (c.best) s += ' · ★ best';
      if (c.bad?.length) s += ` · ${c.bad[0]}`;
      return s;
    }
    let s = c.width > 0 && c.height > 0 ? `${src} · ${c.width}×${c.height}` : src;
    if (c.note) s += ` · ${c.note}`;
    return s;
  };
  const candEl = c => h('div', {class: 'cand', title: `${c.source.toUpperCase()} · ${c.label || ''}`, onclick: () => choose(c)},
    h('img', {src: c.thumb || (c.thumb_path ? fileUrl(c.thumb_path) : (['z', 'upload'].includes(c.source) ? thumb(c.ref, 300) : c.ref)), loading: 'lazy', alt: ''}),
    h('div', {}, c.source === 'z' && c.alt ? h('b', {class: 'altmark'}, 'ALT') : null, c.source === 'z' && c.alt ? ' ' : null, candCap(c), CFPlugins.sourceTag(c.source)));
  // every list call has its own number: an older answer (a second Find images, another episode, a closed dialog) is dropped
  let listSeq = 0;
  const stale = n => n !== listSeq || !cands.isConnected;
  const showList = (items, r, pending, slowErr) => {
    cands.replaceChildren(...items.map(candEl));
    if (pending) cands.append(h('div', {class: 'note muted small stillfind'}, h('span', {class: 'spin'}), ' Still looking for video frames…'));
    else if (!items.length) cands.append(h('div', {class: 'note muted'}, 'Nothing found. Try video frames, or paste an image address.'));
    const errs = [...(r.errors || []), ...(slowErr ? [slowErr] : [])];
    if (errs.length) cands.append(h('div', {class: 'note muted small'}, errs.join(' · ')));
    if (r.notes?.length) cands.append(h('div', {class: 'note muted small'}, r.notes.join(' · ')));
  };
  const list = async (url, msg) => { const mine = ++listSeq; cands.replaceChildren(h('div', {class: 'note'}, spinner(msg)));
    try { const [r] = await Promise.all([api(url), CFPlugins.loadSources()]); if (stale(mine)) return; showList(Array.isArray(r) ? r : r.candidates, Array.isArray(r) ? {} : r, false); }
    catch (e) { if (!stale(mine)) cands.replaceChildren(h('div', {class: 'note'}, e.message)); } };
  // Find images: the pictures that come quickly are shown at once; a source that reads the video (the plugin says slow) is asked for in
  // parallel and added at the end when it is ready, under a "Still looking" line. With no slow source it is one plain request.
  const findImages = async () => {
    const mine = ++listSeq, base = `/api/show/${sid}/ep/${season}/${ep.code}/candidates`;
    cands.replaceChildren(h('div', {class: 'note'}, spinner('Looking…')));
    try {
      await CFPlugins.loadSources();
      if (stale(mine)) return;
      if (!CFPlugins.sources().some(x => x.slow)) { const r = await api(base); if (!stale(mine)) showList(r.candidates, r, false); return; }
      const slowAsk = api(base + '?part=slow').then(r => ({r}), e => ({e}));  // started now, in parallel
      const fast = await api(base + '?part=fast');
      if (stale(mine)) return;
      if (!fast.slow?.length) { showList(fast.candidates, fast, false); return; }  // this show uses no slow source: nothing to wait for
      showList(fast.candidates, fast, true);
      const got = await slowAsk;
      if (stale(mine)) return;
      const r = got.r || {}, err = got.e ? `${fast.slow.join(', ')}: ${got.e.message}` : '';
      showList([...fast.candidates, ...(r.candidates || [])], {errors: [...(fast.errors || []), ...(r.errors || [])], notes: fast.notes}, false, err);
    } catch (e) { if (!stale(mine)) cands.replaceChildren(h('div', {class: 'note'}, e.message)); }
  };
  // Video frames (ffmpeg) and Remove logo need an optional download. The buttons say so: a download icon, a tooltip, and a
  // note under the row with a link to Settings → Optional tools. Video frames stays off until ffmpeg is there.
  const noFF = 'Needs ffmpeg: Settings → Optional tools → Download it', noLogo = 'Needs a one-time download: Settings → Optional tools';
  const framesBtn = h('button', {disabled: true, title: noFF, onclick: () => list(`/api/show/${sid}/ep/${season}/${ep.code}/frames?count=24`, 'Grabbing frames from the video…')}, 'Video frames');
  const logoTip = ep.still ? 'Mark a network logo or watermark on this image and fill it in' : 'Choose an image first';
  const logoBtn = h('button', {disabled: !ep.still, title: logoTip, onclick: () => openLogoRemover({sid, season, ep,
    apply: async token => { const r = await track(api(`/api/show/${sid}/ep/${season}/${ep.code}/logo/apply`, {method: 'POST', json: {token}})); ep.still = r; syncUndo(); refresh(0); }})}, 'Remove logo');
  // a network logo is removed by itself from a video frame he picks (Settings → Optional tools); this puts the untouched frame back
  const undoBtn = h('button', {class: 'hidden', title: 'The network logo was removed automatically from this video frame. Put the frame back as it was.', onclick: async e => {
    const done = busy(e.currentTarget, 'Putting back…');
    try { ep.still = await track(api(`/api/show/${sid}/ep/${season}/${ep.code}/logo/undo`, {method: 'POST'})); syncUndo(); refresh(0); toast('Original put back'); }
    catch (er) { toastError(er.message); } finally { done(); } }}, 'Put back the original');
  const syncUndo = () => undoBtn.classList.toggle('hidden', !ep.still?.logo_auto);
  syncUndo();
  const dlNote = h('p', {class: 'muted small hidden'});
  api('/api/tools').then(r => {
    const ready = k => !!r.tools.find(t => t.key === k)?.status?.ready, ff = ready('ffmpeg'), lg = ready('lama'), need = [];
    framesBtn.disabled = !ff; framesBtn.title = ff ? '' : noFF;
    if (!ff) { framesBtn.prepend(icon('download')); need.push('Video frames'); }
    if (!lg) { logoBtn.prepend(icon('download')); logoBtn.title = (ep.still ? '' : 'Choose an image first. ') + noLogo; need.push('Remove logo'); }
    if (need.length) { dlNote.replaceChildren(`${need.join(' and ')} ${need.length > 1 ? 'need' : 'needs'} a one-time download. Get ${need.length > 1 ? 'them' : 'it'} in `, h('a', {href: '#/settings/tools', onclick: () => closeModal()}, 'Settings → Optional tools'), '.'); dlNote.classList.remove('hidden'); }
  }).catch(() => {});
  const choose = async c => {
    toast('Getting the full-size image…', 1500);
    try { const {logo_note, ...still} = await track(api(`/api/show/${sid}/ep/${season}/${ep.code}/choose`, {method: 'POST', json: c})); ep.still = still; syncUndo(); crop = {}; zoom.value = 100; moveSl.value = 0; refresh(0); if (logo_note) toast(logo_note, 4000); }
    catch (e) { toastError(e.message); } };
  const url = h('input', {placeholder: 'or paste an image address', class: 'grow'});
  const title = h('input', {value: ep.title, class: 'grow', oninput: e => { ep.title = e.target.value; refresh(); persist(); }});
  const autoNum = ep.episodes.join(' & ');
  const epNum = h('input', {value: ep.episode_label || autoNum, class: 'epnum', title: 'e.g. 1 & 2 for a double episode',
    oninput: e => { const v = e.target.value.trim(); ep.episode_label = v && v !== autoNum ? v : null; refresh(); persist(); }});
  const subIn = h('input', {class: 'grow', value: ep.subline || '', maxlength: 200, placeholder: 'Uses the template’s', 'aria-label': 'Sub-line',
    title: 'A smaller line under the season and episode. Leave blank to use the template’s own.',
    oninput: e => { ep.subline = e.target.value; refresh(); persist(); }});
  const tpls = S.show.templates || [S.show.recipe];
  // what this card gets with no choice of its own: its season's template (Show page → Templates), else the main one
  const seasonTpl = (S.show.season_templates || {})[season], inherited = seasonTpl && tpls.includes(seasonTpl) ? seasonTpl : S.show.recipe;
  const tplSel = tpls.length > 1 ? h('select', {onchange: async e => {
      ep.recipe = e.target.value === inherited ? null : e.target.value;
      await track(api(`/api/show/${sid}/ep/${season}/${ep.code}`, {method: 'PUT', json: {recipe: ep.recipe}})); refresh(0); }},
    tpls.map(t => h('option', {value: t}, t === S.show.recipe ? `${t} (main)` : t === inherited ? `${t} (this ${sw(S.show.series_word).toLowerCase()})` : t))) : null;
  if (tplSel) tplSel.value = ep.recipe && tpls.includes(ep.recipe) ? ep.recipe : inherited;
  const saveEdits = async () => {
    clearTimeout(saveT); clearTimeout(ep._slT);
    await api(`/api/show/${sid}/ep/${season}/${ep.code}`, {method: 'PUT', json: {title: ep.title, crop, episode_label: ep.episode_label || null,
      season_label: (ep.season_label || '').trim() || null, subline: (ep.subline || '').trim() || null, no_text: !!ep.no_text, side: ep.side || null, gradient: ep.gradient || null}});
    saved = true; unsavedNote.classList.add('hidden');
  };
  const unsaved = () => dirty && !saved;
  S.confirmClose = async () => !unsaved() || await ask(`Discard your changes to ${ep.code}?`, {ok: 'Discard', cancel: 'Keep editing', danger: true});
  // previous / next episode in this season; unsaved edits are kept only if you say so
  const eps = S.eps || [], at = eps.findIndex(x => x.code === ep.code);
  const go = async (to, btn) => {
    if (!to) return;
    if (unsaved()) {
      const pick = await ask(`You have unsaved changes to ${ep.code}.`, {ok: `Save and open ${to.code}`, alt: 'Open without saving', cancel: 'Cancel'});
      if (!pick) return;
      if (pick === true) {  // saved like Save changes, then opened
        const done = busy(btn, '');
        try { await saveEdits(); } catch (e) { done(); return toastError(e.message); }
      }  // 'alt': closeModal() below discards the edits, as closing the editor without saving does (S.onClose)
    }
    closeModal(); openCard(to);
  };
  const stepBtn = (d, label, ic) => { const to = at < 0 ? null : eps[at + d];
    return h('button', {class: 'ghost iconbtn', disabled: !to, title: to ? `${label}: ${to.code}` : `No ${label.toLowerCase()}`,
      'aria-label': to ? `${label}: ${to.code} ${to.title || ''}` : `No ${label.toLowerCase()}`, onclick: e => go(to, e.currentTarget)}, icon(ic)); };
  const saveBtn = h('button', {class: 'ghost', onclick: async ev => {
    const done = busy(ev.currentTarget, 'Saving…');
    try { await saveEdits(); toastOk(`${ep.code}: changes saved`, 2500); closeModal(); }
    catch (e) { toastError(e.message); }
    done(); }}, 'Save changes');
  S.onClose = async () => {
    if (!saved && dirty && original !== undefined) {  // closed without saving: discard
      clearTimeout(saveT); clearTimeout(ep._slT);
      await Promise.allSettled([...pending]);
      try { await api(raw, {method: 'PUT', json: {episode: original}}); toast(`${ep.code}: changes discarded`, 2500); }
      catch (e) { toastError(e.message); }
    }
    S.updateOne ? S.updateOne(ep.code) : S.refreshCards?.();  // fetch the tile's details (and preview)
  };
  // Text | Image tabs (shown only below 1100px; see .edpane in style.css). Same keys as the show page tabs
  const ED_TABS = [['text', 'Text'], ['image', 'Image']], edBtns = {}, edPanes = {};  // this editor's own buttons and panes, never looked up on the page
  const setEdTab = (k, focus) => {
    for (const [t] of ED_TABS) { edBtns[t].setAttribute('aria-selected', String(t === k)); edBtns[t].tabIndex = t === k ? 0 : -1; edPanes[t].classList.toggle('on', t === k); }
    if (focus) edBtns[k].focus(); };
  const edTabs = h('div', {class: 'pilltabs edtabs', role: 'tablist', 'aria-label': 'Card editor', onkeydown: e => {
    const i = ED_TABS.findIndex(t => edBtns[t[0]].getAttribute('aria-selected') === 'true'), to = e.key === 'ArrowRight' ? i + 1 : e.key === 'ArrowLeft' ? i - 1 : e.key === 'Home' ? 0 : e.key === 'End' ? ED_TABS.length - 1 : null;
    if (to === null) return;
    e.preventDefault(); setEdTab(ED_TABS[(to + ED_TABS.length) % ED_TABS.length][0], true); }},
    ED_TABS.map(([k, l]) => edBtns[k] = h('button', {type: 'button', class: 'tab', role: 'tab', id: 'edtab-' + k, 'aria-controls': 'edpane-' + k, onclick: () => setEdTab(k)}, l)));
  const FOOT = 'Closing without Save changes discards your edits. Save changes keeps them; ';
  const edFoot = h('p', {class: 'muted small ed-foot'}, FOOT + 'the card file itself is written by Save on the season page.');
  modal(
    h('div', {class: 'ed-head'},
      h('h2', {title: `${ep.code} · ${ep.sonarr_title}`}, `${ep.code} · ${ep.sonarr_title}`),
      h('div', {class: 'ed-saves'}, unsavedNote, autoSave, saveBtn),
      h('button', {class: 'ghost closebtn ed-x', title: 'Close', 'aria-label': 'Close the editor', onclick: closeIfOk}, icon('x'))),
    // on a wide screen the preview sits on the left and the controls scroll on the right (like the template editor); narrower, they stack
    h('div', {class: 'edlayout'},
    h('div', {class: 'edview'}, stage,
    // previous / next episode, under the preview at its left and right edges
    h('div', {class: 'ed-steps'}, at >= 0 ? stepBtn(-1, 'Previous episode', 'back') : h('span'), gridMenu(drawGrid), at >= 0 ? stepBtn(1, 'Next episode', 'forward') : h('span')),  // Grid options sit between them, level with the arrows
    warn, autoNote),
    h('div', {class: 'edside'}, edTabs,
    // below 1100px the groups are two tabs (Text | Image); wider, they all show
    // text: what the card says and where
    edPanes.text = h('div', {class: 'edpane', id: 'edpane-text'}, h('div', {class: 'edgroup'}, h('div', {class: 'sec'}, 'Text'),
      h('div', {class: 'row titleep'}, h('label', {class: 'small muted'}, 'Title'), title, ...(season === 0 ? [] : [h('span', {class: 'rowbreak'}), h('label', {class: 'small muted'}, 'Episode'), epNum])),  // a Special has no episode number on its card
      season === 0 ? h('div', {class: 'row'}, h('label', {class: 'small muted'}, `${sw(S.show?.series_word)} title`),
      h('input', {class: 'grow', value: ep.season_label || '', placeholder: 'Special', oninput: e => { ep.season_label = e.target.value; refresh(); clearTimeout(ep._slT);
        mark(); ep._slT = setTimeout(() => track(api(`/api/show/${sid}/ep/${season}/${ep.code}`, {method: 'PUT', json: {season_label: ep.season_label.trim() || null}})), 400); }})) : null,
      h('div', {class: 'muted small'}, '| splits the title over two lines.' + (season === 0 ? '' : ' Episode “1 & 2” shows as “Episodes 1 & 2”.')),
      h('div', {class: 'row'}, h('label', {class: 'small muted'}, 'Sub-line'), subIn),
      h('div', {class: 'muted small'}, 'Shown only if the template has a sub-line (Design → Card templates).'),
      tplSel ? h('div', {class: 'row'}, h('label', {class: 'small muted'}, 'Template'), tplSel) : null,
      sideRow, gradRow,
      h('label', {class: 'check', title: 'Off: the image only, no text or template pictures'},
        h('input', {type: 'checkbox', role: 'switch', checked: !ep.no_text, onchange: e => { ep.no_text = !e.target.checked; refresh(0); persist(); }}), 'Show text'))),
    // framing: where the picture sits
    edPanes.image = h('div', {class: 'edpane', id: 'edpane-image'}, h('div', {class: 'edgroup'}, h('div', {class: 'sec'}, 'Framing'),
      moveRow,
      zoomBox,
      h('div', {class: 'muted small'}, 'You can also drag the picture on the card, and scroll to zoom.')),
    // the picture itself
    h('div', {class: 'edgroup'}, h('div', {class: 'sec'}, 'Change image'),
      h('div', {class: 'row wrap'},
        h('button', {onclick: findImages}, 'Find images'),
        framesBtn,
        logoBtn,
        undoBtn,
        h('button', {onclick: async () => { const [f] = await pickFile('image/*'); if (!f) return; const fd = new FormData(); fd.append('file', f);
        try { ep.still = await track(api(`/api/show/${sid}/ep/${season}/${ep.code}/upload`, {method: 'POST', body: fd})); syncUndo(); crop = {}; zoom.value = 100; moveSl.value = 0; refresh(0); } catch (e) { toastError(e.message); } }}, 'Upload'),),
      dlNote,
      h('div', {class: 'row'}, url, h('button', {onclick: () => url.value.trim() && choose({source: 'url', ref: url.value.trim()})}, 'Use')),
      cands)),
    edFoot)));
  $('#modal').classList.add('editing'); $('#modal .sheet').scrollTop = 0;
  for (const [k] of ED_TABS) { const p = edPanes[k]; p.setAttribute('role', 'tabpanel'); p.setAttribute('aria-labelledby', 'edtab-' + k); }
  setEdTab(ep.still ? 'text' : 'image');  // no image yet: the editor is already looking for one
  drawGrid();  // the grid stays on from one editor to the next
  // until the first full preview arrives (showBlob then replaces it), show the picture the episode's tile already has loaded
  const tilePic = ep.still ? document.querySelector(`.ep[data-code="${CSS.escape(ep.code)}"] .img img`) : null;
  if (tilePic && tilePic.complete && tilePic.naturalWidth > 0 && tilePic.src && !tilePic.src.startsWith('blob:')) img.src = tilePic.src;
  refresh(0);
  if (!ep.still) findImages();
  // made by automatic cards: say so, and save it (or try again) from here
  api('/api/auto').then(a => {
    const j = a.jobs.find(x => x.sid === sid && x.code === ep.code);
    if (!j || !['review', 'needs'].includes(j.step)) return;
    if (j.step === 'review') {
      autoNote.replaceChildren(icon('check'), h('span', {}, `Built automatically (image: ${j.source || 'the show’s sources'}). Review it, then select Save card above.`));
      edFoot.textContent = FOOT + 'Save card writes the card file.';
      autoSave.replaceChildren(h('button', {class: 'primary', onclick: async ev => {
        const done = busy(ev.currentTarget, 'Saving…');
        try {
          await saveEdits();
          await Promise.allSettled([...pending]);
          const r = await api(`/api/show/${sid}/ep/${season}/${ep.code}/save`, {method: 'POST'});
          saved = true; toastOk(`${ep.code} saved.${r.plex ? ' ' + r.plex : ''}`, 5000); closeModal();
          refreshCounts(sid);
        } catch (e) { done(); toastError(e.message); } }}, icon('save'), 'Save card'));
    } else {
      autoNote.classList.add('warn');
      autoNote.replaceChildren(h('span', {}, `Automatic card stopped: ${j.note}. Correct it here (choose an image or edit the title), select Save changes, then Try again.`),
        h('button', {class: 'ghost small', onclick: async () => { await api('/api/auto/retry', {method: 'POST', json: {sid, code: ep.code}}); toast('Trying again'); }}, 'Try again'));
    }
    autoNote.classList.remove('hidden');
  }).catch(() => {});
}

async function newFromDefault(suggest, sid) {
  const name = await askText('Name for the new template (a copy of Default):', suggest || '', {ok: 'Create'});
  if (!name) return null;
  try {
    const r = await api('/api/recipes/Default/copy', {method: 'POST', json: {name, sid: sid || null}});
    toastOk(`Created “${r.name}”. Pick its font, then Save template.`, 5000);
    return r;
  } catch (e) { toastError(e.message); return null; }
}

// The Default template is never changed through the card editor: its Save offers a new template for the show instead, which starts as
// Default and gets the changes made in the editor. Answers true when the new template was made (the editor then closes).
async function offerNewTemplateForDefault(r, sid) {
  if (!await ask('The Default template can’t be changed.\nCreate a new template' + (sid ? ' for this show' : '') + ' with your changes instead?', {ok: 'Create template', cancel: 'Keep editing'})) return null;
  let title = '';
  if (sid) { try { title = (await api('/api/show/' + sid)).series?.title || ''; } catch {} }
  const name = await askText('Name for the new template:', title, {ok: 'Create'});
  if (!name) return null;
  let made;
  try {
    made = await api('/api/recipes/Default/copy', {method: 'POST', json: {name, sid: sid || null}});
    await api('/api/recipes/' + encodeURIComponent(made.name), {method: 'PUT', json: r});
  } catch (e) { toastError(e.message); return null; }
  toastOk(`Created “${made.name}”`);
  return made.name;
}
