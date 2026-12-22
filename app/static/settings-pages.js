// ------------------------------------------------------------------ Settings → Folders
// The three places cards and posters are saved: TV Shows (required), Backup and Mediux Upload (optional). Each is a folder
// as CardForge sees it (docker-compose.yml mounts them); Choose… lists the folders the container has mounted
async function chooseFolder(start, onPick) {
  let cur = '';
  const crumb = h('div', {class: 'muted small foldercrumb'}), list = h('div', {class: 'folderlist'});
  const use = h('button', {class: 'primary', disabled: true, onclick: () => { onPick(cur); closeModal(); }}, 'Use this folder');
  const draw = r => {
    cur = r.path; use.disabled = !r.path;
    crumb.textContent = r.path || 'Folders CardForge can see';
    list.replaceChildren(
      r.path ? h('button', {class: 'ghost folderpick', onclick: () => go(r.parent)}, icon('back'), r.parent ? 'Up one folder' : 'All folders') : null,
      ...(r.folders.length ? r.folders.map(f => h('button', {class: 'ghost folderpick', onclick: () => go(f.path)}, icon('folder'), r.path ? f.name : f.path))
        : [h('p', {class: 'muted small'}, r.path ? 'No folders inside this one.' : 'CardForge can’t see any mounted folders. Type the path instead.')])); };
  const go = async path => {
    try { draw(await api('/api/locations/browse?path=' + encodeURIComponent(path))); }
    catch (e) { if (path) return go(''); toastError(e.message); } };  // a path that can't be listed: back to the list of mounted folders
  modal(h('h2', {style: {marginTop: 0}}, 'Choose a folder'), crumb, list,
    h('div', {class: 'row end sheetfoot'}, h('button', {onclick: closeModal}, 'Cancel'), use));
  go(start && start.startsWith('/') ? start : '');
}
// Settings → File names: how cards and posters are named (after Aura's Images → File Names). Empty = the standard name;
// the same names are used in TV Shows, Backup and Mediux Upload. A box checks itself and a preview shows the real paths
async function namesPanel(nm, o) {
  const shows = await api('/api/series').catch(() => []);
  const boxes = {}, whys = {};
  const insert = (input, text) => {
    const a = input.selectionStart ?? input.value.length, b = input.selectionEnd ?? a;
    input.value = input.value.slice(0, a) + text + input.value.slice(b); input.focus();
    input.setSelectionRange(a + text.length, a + text.length); input.dispatchEvent(new Event('input')); };
  const pv = h('div', {class: 'namepv stack'}), pick = h('select', {'aria-label': 'Show to try the names on'}, shows.map(x => h('option', {value: x.id}, x.title)));
  let timer = 0, reqNo = 0;
  const values = () => Object.fromEntries(Object.keys(boxes).map(k => [k, boxes[k].value.trim()]));
  const check = async () => {
    const my = ++reqNo;
    let r; try { r = await api('/api/names/preview', {method: 'POST', json: {show: pick.value || null, templates: values()}}); } catch (e) { return; }
    if (my !== reqNo) return;
    for (const k in whys) { const pr = r.names[k]?.problem; whys[k].textContent = pr ? `${pr}, so the standard name is used.` : ''; }
    const line = (label, text) => text ? h('div', {class: 'small'}, h('span', {class: 'muted'}, label + ' '), h('span', {class: 'folderpath'}, text)) : null;
    pv.replaceChildren(...(shows.length ? Object.entries(r.places || {}).map(([k, p]) => h('div', {class: 'namepvrow'}, h('div', {class: 'foldername'}, nm.labels[k]),
      line('TV Shows:', p.tv), line('Backup:', p.backup), line('Mediux Upload:', p.mediux))) : [h('p', {class: 'muted small'}, 'Add a show to Sonarr to see a preview.')])); };
  const soon = () => { clearTimeout(timer); timer = setTimeout(check, 250); };
  pick.addEventListener('change', check);
  const row = (kind, label, hint) => {
    const input = h('input', {class: 'locinput', value: nm.values[kind] || '', placeholder: nm.standard[kind], autocapitalize: 'none', spellcheck: 'false', 'aria-label': label});
    boxes[kind] = input; whys[kind] = h('div', {class: 'small bad'});
    input.addEventListener('input', soon);
    const add = h('button', {class: 'ghost small iconbtn', title: 'Add a part of the name', 'aria-label': `Add a part to the ${label} name`,
      onclick: e => popMenu(e.currentTarget, 'Add to the name', nm.allowed[kind].map(t => ['{{' + t + '}}', () => insert(input, '{{' + t + '}}')]), 'left')}, icon('plus'));
    const clear = h('button', {class: 'ghost small', onclick: () => { input.value = ''; input.dispatchEvent(new Event('input')); }}, 'Use standard');
    return h('div', {class: 'locbox'}, h('label', {class: 'small muted'}, label), h('div', {class: 'row locrow'}, input, add, clear), whys[kind], hint ? h('p', {class: 'muted small'}, hint) : null);
  };
  const save = async btn => {
    const done = busy(btn, 'Saving…');
    try { await api('/api/names', {method: 'PUT', json: values()}); done(); toast('File names saved'); S.unsavedText = null; o.redraw(); } catch (er) { done(); toastError(er.message); } };
  const out = h('div', {class: 'stack'},
    h('div', {class: 'panel'}, h('div', {class: 'sec'}, 'File names'),
      h('p', {class: 'muted small'}, 'Empty boxes use the standard name (shown in grey). One set of names covers TV Shows, Backup and Mediux Upload. Add parts with +, for example {{Title}} ({{Year}}). A / makes a folder; a leading / goes to the top of Backup or Mediux Upload (TV Shows ignores it).'),
      h('div', {class: 'setgroups'},
        h('div', {class: 'setgroup'}, h('div', {class: 'sec'}, 'Pictures'),
          row('titlecard', 'Title card', 'Used in all three places. The standard name in TV Shows is the video’s own name, which is how your media server finds it; a different name may not show there. The name must hold {{EpisodeFileName}} or both the season and episode numbers.'),
          row('poster', 'Poster'), row('season_poster', 'Season poster'), row('specials_poster', 'Specials season poster')),
        h('div', {class: 'setgroup'}, h('div', {class: 'sec'}, 'Folders in Backup and Mediux Upload'),
          row('folder_backup', 'Show folder in Backup', 'Only for a show that has no folder yet; a folder it already has is kept.'),
          row('folder_mediux', 'Show folder in Mediux Upload', 'A show with a folder there already, or one set in its settings, keeps it.'),
          row('folder_season', 'Season folder', 'Cards and stills already in a “Season 03” folder still count.')),
      ),
      // the preview sits below the boxes, across the panel, so a long file name stays on one line on a wide screen
      h('div', {class: 'setgroup namepreview'}, h('div', {class: 'sec'}, 'Preview'),
        h('label', {class: 'small muted'}, 'Try the names on', pick), pv)),
    h('p', {class: 'muted small'}, 'Cards and posters already saved are never renamed or moved; a card saved under another name shows Changed.'),
    saveBar(Object.values(boxes), save, 'File names'));
  check();
  return out;
}

// Which folders Settings → Folders shows: the ones for what is connected. TV Shows and TV Shows backup need Sonarr, Movies, Movies
// backup and Collections backup need Radarr, Mediux Upload always shows. The panel, the
// sidebar note and the Radarr folder list all ask here.
function folderRowsShown(s) {
  const tv = !!s.sonarr_on, mv = !!s.radarr_on;
  return {tv, backup: tv, movies: mv, movies_backup: mv, collections_backup: mv, mediux: true, none: !tv && !mv};
}

// Scan Radarr's toast: a movies or collections backup folder that is set but can't be reached
function lostBackups(r) {
  const lost = [r.movies_backup_set && !r.movies_backup_ok && 'Movies backup', r.collections_backup_set && !r.collections_backup_ok && 'Collections backup'].filter(Boolean);
  return lost.length ? `\n${lost.join(' and ')} ${lost.length > 1 ? 'aren’t' : 'isn’t'} connected (Settings → Folders), so posters in ${lost.length > 1 ? 'them' : 'it'} don’t show as saved.` : '';
}

function foldersPanel(s, o) {
  const L = s.locations || {}, rows = {}, shown = o.shown;
  const names = {tv: 'TV Shows', backup: 'TV Shows backup', mediux: 'Mediux Upload', movies_backup: 'Movies backup', collections_backup: 'Collections backup', movies: 'Movies'};
  const notSet = {tv: 'Not set. Cards and posters can’t be saved beside the videos.', movies: 'Not set. Movie posters can’t be saved beside the movies.',
    backup: 'Not set. No TV copies are kept.', movies_backup: 'Not set. No movie copies are kept.',
    collections_backup: 'Not set. No collection copies are kept.', mediux: 'Not set. No Mediux copies are made.'};
  const about = {tv: 'The folder with your shows. Cards and posters are saved beside each video, so your media server finds them.',
    movies: 'Your movie folders. Each movie poster is saved beside its movie, so your media server finds it.',
    backup: 'A copy of every card and poster, in one folder per show.',
    movies_backup: 'A copy of every movie poster, in one folder per movie, grouped by first letter.',
    collections_backup: 'A copy of every collection poster, in one folder per collection, grouped by first letter.',
    mediux: 'Copies of cards and posters, ready to upload to Mediux.'};
  const required = id => id === 'tv' || id === 'movies';
  // one folder: its title and Required / Optional, what it's for, any extra (the path Sonarr or Radarr uses), the path box with
  // Choose…, and whether CardForge finds it. Only a folder that is shown gets a row, so Save only ever reads rows that exist.
  const group = (id, extra = [], after = []) => {
    const info = L[id] || {}, title = names[id], optional = !required(id);
    const input = h('input', {class: 'locinput', value: info.path || '', placeholder: 'Choose a folder…', autocapitalize: 'none', spellcheck: 'false', 'aria-label': `${title} folder`});
    const state = h('span', {class: 'small'});
    const clear = h('button', {class: 'ghost small', title: `Don’t use ${title}`, onclick: () => { input.value = ''; refresh(); }}, 'Clear');
    const refresh = () => {
      const v = input.value.trim(), changed = v !== (info.path || '');
      const [cls, text] = changed ? ['muted', v ? 'Not saved yet' : optional ? 'Will be turned off' : 'Required']
        : !info.set ? ['muted', notSet[id]] : !info.exists ? ['bad', '✗ Not found'] : !info.writable ? ['bad', '✓ Found, but CardForge can’t write to it'] : ['ok', '✓ Connected'];
      state.className = 'small ' + cls; state.textContent = text; clear.hidden = !optional || !v; };
    refresh(); input.addEventListener('input', refresh);
    rows[id] = {input};
    return h('div', {class: 'setgroup' + (extra.length || after.length ? '' : ' locbottom')},
      h('div', {class: 'sec'}, title + ' ', h('span', {class: 'pill soon'}, optional ? 'Optional' : 'Required')),
      h('p', {class: 'muted small'}, about[id]), ...extra,
      h('div', {class: 'row locrow'}, input, h('button', {class: 'small', onclick: () => chooseFolder(input.value.trim(), p => { input.value = p; refresh(); })}, icon('folder'), 'Choose…')),
      h('div', {class: 'row locstate'}, state, h('span', {class: 'grow'}), clear), ...after);
  };
  const pathBox = value => h('input', {value, autocapitalize: 'none', spellcheck: 'false'});
  const sonarr = shown.tv ? pathBox(o.sonarrFrom) : null, radarr = shown.movies ? pathBox(o.radarrFrom) : null;
  if (sonarr) sonarr.placeholder = 'Path used by Sonarr';
  if (radarr) radarr.placeholder = 'Path used by Radarr';
  const save = h('button', {class: 'primary', onclick: async e => {
    // the body holds only the rows that are on the page
    const body = {};
    for (const id in rows) body[id] = rows[id].input.value.trim();
    for (const id of ['tv', 'movies']) if (rows[id] && !body[id]) return toast(`${names[id]} is required: choose its folder.`, 5000);
    if (sonarr) body.sonarr = sonarr.value.trim();
    if (radarr) body.radarr = radarr.value.trim();
    const done = busy(e.currentTarget, 'Saving…');
    try { S.loc = await api('/api/locations', {method: 'PUT', json: body});
      toastOk('Folders saved'); o.redraw(); } catch (er) { done(); toastError(er.message); } }}, 'Save folders');
  const part = (title, ...all) => { const groups = all.filter(Boolean); return groups.length ? [h('div', {class: 'sec setsub'}, title), h('div', {class: 'setgroups'}, groups)] : []; };
  return h('div', {class: 'panel'}, h('div', {class: 'sec'}, 'Folders'),
    h('p', {class: 'muted small'}, 'Choose each folder as CardForge sees it (docker-compose.yml mounts them). Optional folders can stay empty. Movies backup and Collections backup can share one folder.'),
    shown.none ? h('p', {class: 'muted small'}, 'Connect Sonarr or Radarr in Connections to set their folders. ', h('a', {href: '#/settings/connections', class: 'textlink'}, 'Open Connections')) : null,
    ...part('Library',
      shown.tv ? group('tv', [h('div', {class: 'form'}, h('label', {class: 'small muted'}, 'Same folder as Sonarr sees it', sonarr))],
        [o.sonarrBox, h('div', {class: 'row wrap'}, h('button', {class: 'small', onclick: e => matchTvFolders(e.currentTarget)}, icon('link'), 'Match shows to TV folders'))]) : null,
      shown.movies ? group('movies', [h('div', {class: 'form'}, h('label', {class: 'small muted'}, 'Same folder as Radarr sees it', radarr))], [o.radarrBox]) : null),
    ...part('Backup', shown.backup ? group('backup') : null, shown.movies_backup ? group('movies_backup') : null,
      shown.collections_backup ? group('collections_backup') : null),
    ...part('Upload', shown.mediux ? group('mediux') : null),
    h('div', {class: 'row wrap setsave'}, save));
}

// One log entry. On a wide screen (1280px and up) it is one line (time, tag, message cut short); smaller screens show the full message.
// At any width a click, Enter or Space opens the entry to show its details (time with seconds, type, level, show).
function logRowWide(row) {  // every entry opens (to its details), at any screen width
  row.classList.add('more'); row.setAttribute('role', 'button'); row.tabIndex = 0; row.setAttribute('aria-expanded', String(row.classList.contains('open')));
}
// One icon per log category (the keys are the server's: log_cats() in settingsroutes.py)
const LOG_ICONS = {all: 'log', activity: 'bolt', errors: 'alert', plex: 'tv', auto: 'refresh'};
function logRow(x, cat) {
  const key = x.catkey || cat;
  const row = h('div', {class: 'logrow ' + (x.level || 'info')},
    h('div', {class: 'logmeta'}, h('span', {class: 'logicon', title: x.cat || ''}, icon(LOG_ICONS[key] || 'log')), h('span', {class: 'logat'}, x.at.replace(/:\d\d$/, '')), cat === 'all' && x.cat ? h('span', {class: 'logcat'}, x.cat) : null),
    h('div', {class: 'logline'}, x.show ? h('span', {class: 'logshow', title: x.show}, x.show) : null, h('span', {class: 'logtext'}, x.text)),
    h('dl', {class: 'logdetail'}, ...[['Time', x.at], ['Type', x.cat ? x.cat.charAt(0).toUpperCase() + x.cat.slice(1) : (cat === 'all' ? '' : cat)], ['Level', {error: 'Error', warn: 'Warning'}[x.level] || 'Information'], x.show ? ['Show', x.show] : null, ...(x.detail || []).map((d, i) => [i ? '' : 'Details', d])]
      .filter(r => r && r[1]).flatMap(([k, v]) => [h('dt', {}, k), h('dd', {}, v)])));
  const flip = () => { const on = row.classList.toggle('open'); row.setAttribute('aria-expanded', String(on)); };
  // selecting text to copy it must not open the row: only a selection that is inside this row stops the click
  row.addEventListener('click', () => { const sel = getSelection(); if (sel && sel.toString() && row.contains(sel.anchorNode)) return; flip(); });
  row.addEventListener('keydown', e => { if (e.target !== row) return; if (e.key === 'Enter') { e.preventDefault(); flip(); } else if (e.key === ' ') e.preventDefault(); });
  row.addEventListener('keyup', e => { if (e.target === row && e.key === ' ') flip(); });
  logRowWide(row);
  return row;
}
// ------------------------------------------------------------------ Settings → Logs
// What CardForge did and what went wrong, in categories (the server keeps them: activitylog.py, plus Automatic cards' and
// Mediux's own histories). Newest first; search narrows the list; Clear empties one category after a question.
function logsPanel() {
  let cat = S.logCat || 'all', q = '', counts = {}, shown = 0;
  const SHOWN = 200;  // how many entries a list shows (the server's default); more are kept, the newest come first
  const chips = h('div', {class: 'chips logcats', role: 'tablist', 'aria-label': 'Log categories'}), about = h('p', {class: 'muted small'}), list = h('div', {class: 'loglist'});
  const search = h('input', {type: 'search', class: 'grow', placeholder: 'Search this log', 'aria-label': 'Search this log', oninput: e => { q = e.target.value; clearTimeout(search._t); search._t = setTimeout(load, 250); }});
  const clearBtn = h('button', {class: 'ghost', onclick: async () => {
    const all = cat === 'all', n = counts[cat] || 0;
    const msg = all ? `Clear every log? This empties Activity, Errors, Plex, Automatic cards and Mediux uploads together${n ? ` (${n >= 500 ? '500+' : n} entries)` : ''}. Only the history is removed: no cards, posters or settings.`
      : 'Clear this log? Only the history is removed: no cards, posters or settings.';
    if (!await ask(msg, {ok: all ? 'Clear all logs' : 'Clear', danger: true})) return;
    try { await api('/api/logs/' + cat, {method: 'DELETE'}); } catch (e) { toastError(e.message); } load(); }});
  const exportBtn = h('button', {onclick: async e => {
    const done = busy(e.currentTarget, 'Exporting…');
    try {
      const r = await fetch('/api/logs/export?cat=' + cat);
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `The server answered ${r.status}.`);
      const url = URL.createObjectURL(await r.blob());
      const a = h('a', {href: url, download: `cardforge-log-${cat}-${new Date().toLocaleString('sv').replace(' ', '_').replace(/:/g, '-')}.txt`});  // date and time, local: 2026-11-28_16-30-33
      document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 10000);
      toast('Exported everything kept in this tab.');
    } catch (er) { toastError(er.message); }
    done(); }}, icon('download'), 'Export');
  const load = async () => {
    try {
      const r = await api('/api/logs?cat=' + cat + '&q=' + encodeURIComponent(q) + '&limit=' + SHOWN);
      counts = Object.fromEntries(r.cats.map(c => [c.key, c.count]));
      chips.replaceChildren(...r.cats.map(c => h('button', {class: 'chip' + (c.key === cat ? ' on' : ''), role: 'tab', 'aria-selected': String(c.key === cat),
        onclick: () => { cat = S.logCat = c.key; load(); }}, icon(LOG_ICONS[c.key] || 'log'), c.name + (c.count ? ` · ${c.count >= 500 ? '500+' : c.count}` : ''))));
      about.textContent = r.cats.find(c => c.key === cat)?.about || '';
      search.placeholder = cat === 'all' ? 'Search all logs' : 'Search this log'; search.setAttribute('aria-label', search.placeholder);
      clearBtn.replaceChildren(icon('trash'), cat === 'all' ? 'Clear all' : 'Clear');
      verboseBox.checked = !!r.verbose;
      shown = r.rows.length;
      list.replaceChildren(...(r.rows.length ? r.rows.map(x => logRow(x, cat)) : [h('p', {class: 'muted'}, q ? 'Nothing matches.' : 'Nothing logged yet.')]),
        ...(r.rows.length >= SHOWN ? [h('p', {class: 'muted small'}, `Showing the newest ${SHOWN}. Search to narrow it down.`)] : []));
    } catch (e) { list.replaceChildren(h('p', {class: 'bad'}, e.message)); }
  };
  clearBtn.append(icon('trash'), cat === 'all' ? 'Clear all' : 'Clear');
  // Verbose logging: while on, new entries also keep their details (file paths, requests); earlier entries have none
  const verboseBox = h('input', {type: 'checkbox', role: 'switch', class: 'switch', 'aria-label': 'Verbose logging', onchange: async e => {
    const want = e.target.checked;
    try { await api('/api/settings', {method: 'PUT', json: {VERBOSE_LOGS: want ? 'on' : ''}}); toastOk(want ? 'Verbose logging is on. New entries keep their details.' : 'Verbose logging is off.'); }
    catch (er) { e.target.checked = !want; toastError(er.message); } }});
  const verboseRow = h('label', {class: 'swrow plain'}, h('span', {class: 'ticktext'}, 'Verbose logging',
    h('small', {class: 'muted'}, 'Keeps more detail with each new entry, such as the files a save wrote and what Sonarr sent. Entries made before you switch it on have none. Turn it off when you are done: it makes the log longer.')), verboseBox);
  load();
  return h('div', {class: 'panel'}, h('div', {class: 'sec'}, 'Logs'), verboseRow, chips, about,
    h('div', {class: 'row wrap logbar'}, clearable(search), h('button', {onclick: load}, icon('refresh'), 'Refresh'), exportBtn, clearBtn), list);
}
// ------------------------------------------------------------------ Settings → Optional tools
// Extras that are downloaded only when wanted (a model file kept on the NAS in DATA_DIR/models): what each does, where
// CardForge uses it, its links and licence, and Download / Stop / Remove. Nothing downloads by itself. While one is on
// its way the card polls the server once a second, and stops when the page is left.
function toolsPanel(tools, redraw, values = {}) {
  const cards = tools.map(t => toolCard(t, redraw, values));
  return h('div', {class: 'panel'}, panelHead({title: 'Optional tools', info: 'Extra features that need a file downloaded first. Each is kept in CardForge’s data folder and runs on the same computer, so no picture leaves it. Nothing downloads until you press Download.'}),
    h('div', {class: 'toollist'}, ...cards),
    h('div', {class: 'sec setsub'}, 'Already included'),
    h('p', {class: 'muted small'}, 'Card fonts are your own: add them under Fonts.'));
}
// Remove logo's switch: a network logo is filled in by itself on a video frame he picks by hand (never by Download images or Automatic cards)
function logoAutoSwitch(values) {
  const on = values.LOGO_AUTO === 'on';
  const box = h('input', {type: 'checkbox', role: 'switch', checked: on, onchange: async e => {
    const want = e.target.checked;
    try { await api('/api/settings', {method: 'PUT', json: {LOGO_AUTO: want ? 'on' : ''}}); values.LOGO_AUTO = want ? 'on' : ''; toast(want ? 'Network logos will be removed from video frames you pick' : 'Network logos are left alone'); }
    catch (er) { e.target.checked = !want; toastError(er.message); } }});
  return h('div', {class: 'toolswitch'}, h('label', {class: 'check'}, box, 'Remove network logos from video frames I pick'),
    h('p', {class: 'muted small'}, 'Only when a logo is clearly there, and only for a frame you choose yourself under Video frames. Anything unsure is left as it is. A frame it changed shows “Put back the original”.'));
}
// Plex only: after a save, CardForge chooses the picture Plex already holds from the saved card's file (nothing is sent to Plex)
function plexPickSwitch(values) {
  const box = h('input', {type: 'checkbox', role: 'switch', class: 'switch', checked: values.PLEX_PICK_CARD !== 'off', onchange: async e => {
    const want = e.target.checked;
    try { await api('/api/settings', {method: 'PUT', json: {PLEX_PICK_CARD: want ? 'on' : 'off'}}); values.PLEX_PICK_CARD = want ? 'on' : 'off'; toast(want ? 'New cards will be selected in Plex after saving' : 'Plex will choose its own picture'); }
    catch (er) { e.target.checked = !want; toastError(er.message); } }});
  return h('div', {class: 'toolswitch'}, h('label', {class: 'check'}, box, 'Use new cards in Plex'),
    h('p', {class: 'muted small'}, 'After saving, CardForge selects the new card in Plex. Nothing is uploaded. Turn it off to let Plex choose.'));
}
function toolCard(t, redraw, values = {}) {
  const st = t.status, on = st.state === 'downloading';
  const pctDone = st.total ? Math.min(100, Math.round(st.done / st.total * 100)) : 0;
  const pill = st.state === 'system' ? h('span', {class: 'pill free'}, 'Already on this system')
    : st.ready ? h('span', {class: 'pill free'}, `Installed · ${fmtSize(st.bytes)}`)
    : on ? h('span', {class: 'pill'}, st.total ? `Downloading ${pctDone}%` : 'Starting…')
    : st.state === 'error' ? h('span', {class: 'pill bad'}, 'Download failed') : h('span', {class: 'pill'}, `Not downloaded · about ${st.approx_mb} MB`);
  const bar = h('i', {style: {width: pctDone + '%'}});
  const act = async (fn, wait) => { try { await fn(); } catch (e) { toastError(e.message); } redraw(); };
  const call = (method, tail = '') => api(`/api/tools/${t.key}${tail}`, {method});
  const go = h('button', {class: 'primary', onclick: e => act(async () => { busy(e.currentTarget, 'Starting…'); await call('POST', '/download'); })}, icon('download'), `Download · about ${st.approx_mb} MB`);
  const stop = h('button', {onclick: e => act(async () => { busy(e.currentTarget, 'Stopping…'); await call('POST', '/stop'); await new Promise(r => setTimeout(r, 700)); })}, icon('x'), 'Stop');
  const again = h('button', {onclick: () => act(async () => {
    if (!await ask(`Download ${t.name} again? The file now saved is removed first.`, {ok: 'Download again'})) return;
    await call('DELETE'); await call('POST', '/download'); })}, icon('refresh'), 'Download again');
  const del = h('button', {class: 'ghost', onclick: () => act(async () => {
    if (!await ask(`Remove the downloaded ${t.name} file (${fmtSize(st.bytes)}) from CardForge’s data folder? ${t.name} stops working until you download it again. Your pictures and cards aren’t touched.`, {ok: 'Remove', danger: true})) return;
    await call('DELETE'); toast(`${t.name} removed`); })}, icon('trash'), 'Remove');
  const el = h('section', {class: 'tool', 'aria-label': t.name},
    h('div', {class: 'toolhead'}, h('h3', {}, t.name), pill),
    h('p', {}, t.what),
    h('div', {class: 'toolfacts'},
      h('div', {}, h('div', {class: 'muted small'}, 'How CardForge uses it'), h('div', {}, t.use)),
      h('div', {}, h('div', {class: 'muted small'}, 'Licence'), h('div', {}, t.licence.text, ' ', h('a', {href: t.licence.url, target: '_blank', rel: 'noopener', class: 'inline'}, 'Read the licence')))),
    t.key === 'lama' ? logoAutoSwitch(values) : null,
    on ? h('div', {class: 'bar'}, bar) : null,
    st.state === 'error' ? h('p', {class: 'toolerr small'}, st.error) : null,
    h('div', {class: 'row wrap toollinks'}, t.links.map(l => h('a', {class: 'btn small', href: l.url, target: '_blank', rel: 'noopener'}, icon('external'), l.label))),
    h('div', {class: 'row wrap toolact'}, on ? stop : st.state === 'system' ? null : st.ready ? [again, del] : go));
  if (on) {  // keep the numbers moving until it finishes, fails or the page is left
    const tick = async () => {
      if (!el.isConnected) return;
      try { const r = (await api('/api/tools')).tools.find(x => x.key === t.key); if (!r) return;
        if (r.status.state === 'downloading') { if (r.status.total) bar.style.width = Math.round(r.status.done / r.status.total * 100) + '%';
          pill.textContent = r.status.total ? `Downloading ${Math.round(r.status.done / r.status.total * 100)}% · ${fmtSize(r.status.done)} of ${fmtSize(r.status.total)}` : 'Starting…'; setTimeout(tick, 1000); }
        else { if (r.status.ready) toast(`${t.name} is ready`); redraw(); } }
      catch { setTimeout(tick, 3000); } };
    setTimeout(tick, 1000);
  }
  return el;
}

// ---- Settings → Backup and restore: export the settings to a JSON file, and import one back (settingsio.py)
async function exportSettings(kind, btn) {
  if (kind === 'full' && !await ask('This file will contain your API keys and tokens (Sonarr, Radarr, TMDB, your media server and the others).\nAnyone who has it can use them. Keep it private and don’t share it.', {ok: 'Export with keys'})) return;
  const done = busy(btn, 'Exporting…');
  try {
    const r = await fetch('/api/settings/export', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CardForge': '1'}, body: JSON.stringify({kind})});
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `The server answered ${r.status}.`);
    const url = URL.createObjectURL(await r.blob());
    const a = h('a', {href: url, download: `cardforge-settings-${kind}-${new Date().toLocaleDateString('sv')}.json`});
    document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 10000);
    toastOk(kind === 'full' ? 'Exported, with keys and tokens. Keep the file private.' : 'Exported, with keys and addresses replaced.');
  } catch (er) { toastError(er.message); }
  done();
}
async function importSettings(btn) {
  const f = (await pickFile('.json,application/json'))[0];
  if (!f) return;
  {
    const done = busy(btn, 'Checking…');
    try {
      if (f.size > 1e6) throw new Error('That file is too big to be a settings file.');
      let data; try { data = JSON.parse(await f.text()); } catch { throw new Error('That isn’t a JSON file.'); }
      const r = await api('/api/settings/import/check', {method: 'POST', json: data});
      done();
      const close = h('button', {class: 'ghost', onclick: closeModal}, r.errors.length ? 'Close' : 'Cancel');
      const list = rows => h('ul', {class: 'chglist'}, rows.map(x => h('li', {}, x)));
      const apply = r.errors.length ? null : h('button', {class: 'primary', onclick: async e => {
        const d2 = busy(e.currentTarget, 'Replacing…');
        try { await api('/api/settings/import', {method: 'POST', json: data}); closeModal(); toastOk('Settings replaced'); settingsPage('backup'); }
        catch (er) { d2(); toastError(er.message); } }}, 'Replace settings');
      modal(h('div', {class: 'stack'}, h('h2', {style: {marginTop: 0}}, r.errors.length ? 'This file can’t be imported' : 'Replace settings with this file?'),
        r.errors.length ? [h('p', {class: 'muted small'}, 'Nothing was changed.'), list(r.errors)] : [
          h('p', {class: 'muted small'}, 'Everything the file doesn’t set goes back to its default. Keys and tokens the file leaves out are kept.'),
          r.changes.length ? h('div', {class: 'chgrows'}, r.changes.map(c => h('div', {class: 'chg' + (c.highlight ? ' hot' : '')},
            h('span', {class: 'chgname'}, c.label),
            h('span', {class: 'chgval small'}, c.status === 'changed' ? (c.from !== undefined ? `${c.from} → ${c.to}` : 'changed')
              : c.status === 'reset' ? 'reset to default' : c.status === 'kept' ? 'kept' : c.note || c.status),
            c.highlight ? h('span', {class: 'chgwarn small'}, c.highlight) : null))) : h('p', {}, 'Nothing would change.')],
        r.warnings.length ? list(r.warnings) : null,
        h('div', {class: 'row wrap sheetfoot'}, apply, close)));
    } catch (er) { done(); toastError(er.message); }
  }
}
// a row of link buttons for the Credits page
// each item: name, address and the file name of its small logo in static/credits (the site's own icon, saved with CardForge)
const creditLinks = items => h('div', {class: 'row wrap creditrow'}, items.map(([name, url, logo]) => h('a', {class: 'btn creditlink', href: url, target: '_blank', rel: 'noopener', 'data-tip': name, 'aria-label': name}, h('img', {src: `credits/${logo}.png`, alt: name, height: 32, class: ['hbomax', 'disney', 'cbs', 'whatfontis', 'bbc', 'paramount', 'stan', 'tmdb', 'appletv', 'tvmaze', 'plex', 'jellyfin', 'emby', 'sonarr', 'fontsinuse', 'dafont', 'wikisimpsons', 'radarr', 'fonts1001'].includes(logo) ? 'nocorner' : ''}))));
function backupPanel() {
  return h('div', {class: 'panel'}, panelHead({title: 'Backup and restore', info: 'Saves CardForge’s settings (connections, folders, file names, automatic cards) to a JSON file, and puts them back from one.'}),
    h('div', {class: 'bkgrid'},
      h('div', {class: 'bkopt'}, h('button', {onclick: e => exportSettings('redacted', e.currentTarget)}, icon('download'), 'Export (redacted)'),
        h('p', {class: 'muted small'}, 'A redacted file has its keys, tokens and addresses replaced, so it is safe to share but can’t be imported.')),
      h('div', {class: 'bkopt'}, h('button', {onclick: e => exportSettings('full', e.currentTarget)}, icon('download'), 'Export (full, with keys and tokens)'),
        h('p', {class: 'muted small'}, 'A full file contains your keys and tokens. Keep it private.')),
      h('div', {class: 'bkopt'}, h('button', {onclick: e => importSettings(e.currentTarget)}, icon('upload'), 'Import settings…'),
        h('p', {class: 'muted small'}, 'Importing replaces the current settings. Keys the file leaves out stay as they are.'))),
    h('p', {class: 'muted small'}, 'Not included: shows, templates, fonts and cards, push subscriptions, and the Sonarr webhook URL. A fresh install makes a new webhook secret: paste the new URL into Sonarr again.'));
}
async function settingsPage(sec) {
  if (sec === 'locations') sec = 'folders';  // the tab's earlier name (old links still work)
  const v = $('#view');
  const [s, mx, ic, pu, au, tl] = await Promise.all([api('/api/settings'), api('/api/mediux'), api('/api/imgcache'), api('/api/push'), api('/api/auto'),
    api('/api/tools').catch(() => ({tools: []}))]);
  if (s.locations) S.loc = s.locations;
  // an example in an empty box starts with "e.g." so it can't be mistaken for a saved value
  const field = (k, example = '') => h('input', {value: s.values[k] || '', placeholder: example ? 'e.g. ' + example : ''});
  const conn = {SONARR_URL: field('SONARR_URL', 'http://sonarr-address:8989'), SONARR_API_KEY: field('SONARR_API_KEY'),
    RADARR_URL: field('RADARR_URL', 'http://radarr-address:7878'), RADARR_API_KEY: field('RADARR_API_KEY'), TMDB_KEY: field('TMDB_KEY'),
    PLEX_URL: field('PLEX_URL', 'http://plex-address:32400'), PLEX_TOKEN: field('PLEX_TOKEN'),
    JELLYFIN_URL: field('JELLYFIN_URL', 'http://jellyfin-address:8096'), JELLYFIN_KEY: field('JELLYFIN_KEY'),
    EMBY_URL: field('EMBY_URL', 'http://emby-address:8096'), EMBY_KEY: field('EMBY_KEY'), WHATFONTIS_API_KEY: field('WHATFONTIS_API_KEY'), FANART_API_KEY: field('FANART_API_KEY')};
  const connIcon = (k, png) => h('img', {class: 'connicon', src: png ? `credits/${k}.png` : `credits/icons/${k}.svg`, alt: '', height: 24});
  const group = (title, ...kids) => h('div', {class: 'setgroup'}, h('div', {class: 'sec connsec'}, title), ...kids);
  // the media server (Plex, Jellyfin or Emby), one at a time: a dropdown picks it, its own address and key show below, and Test connection
  // asks the server (nothing is saved by testing)
  const MS = ['plex', 'jellyfin', 'emby'];
  let msKind = MS.includes(s.values.MEDIA_SERVER) ? s.values.MEDIA_SERVER : 'plex';
  const msKeys = {plex: ['PLEX_URL', 'PLEX_TOKEN'], jellyfin: ['JELLYFIN_URL', 'JELLYFIN_KEY'], emby: ['EMBY_URL', 'EMBY_KEY']};
  const msHelp = {plex: 'Refreshes a season in Plex after its cards are saved. Token: in Plex Web open an item → … → Get Info → View XML, then copy the text after X-Plex-Token= from the address bar.',
    jellyfin: 'Refreshes a season in Jellyfin after its cards are saved, and sends posters. Key: Dashboard → Advanced → API Keys → New API Key. Sending posters needs an administrator’s key. Use the server’s network address: inside Docker, localhost is CardForge itself.',
    emby: 'Refreshes a season in Emby after its cards are saved, and sends posters. Key: Emby Server → Advanced → Api Keys → New Api Key. Sending posters needs an administrator’s key. Use the server’s network address: inside Docker, localhost is CardForge itself.'};
  const msForms = MS.map(k => h('div', {class: 'form'}, h('label', {}, 'URL', conn[msKeys[k][0]]), h('label', {}, k === 'plex' ? 'Token' : 'API key', conn[msKeys[k][1]])));
  const msNote = h('p', {class: 'muted small'}), msOut = h('div', {class: 'small wiztest', 'aria-live': 'polite'});
  const msIcon = connIcon(msKind);
  const msDraw = () => { msIcon.src = `credits/icons/${msKind}.svg`; msForms.forEach((f, i) => { f.hidden = MS[i] !== msKind; }); msNote.textContent = msHelp[msKind]; msPick.hidden = msKind !== 'plex'; msOut.className = 'small wiztest'; msOut.textContent = ''; };
  const msTest = async btn => { const stop = busy(btn, 'Testing…'); let r;
    try { r = await api('/api/mediaserver/test', {method: 'POST', json: {kind: msKind, url: conn[msKeys[msKind][0]].value.trim(), key: conn[msKeys[msKind][1]].value.trim()}}); }
    catch (e) { r = {ok: false, message: e.message}; } finally { stop(); }
    msOut.className = 'small wiztest ' + (r.ok ? 'ok' : 'bad'); msOut.setAttribute('role', r.ok ? 'status' : 'alert'); msOut.textContent = (r.ok ? '✓ ' : '✗ ') + r.message; };
  const msInput = h('input', {type: 'hidden', value: msKind});  // so the save bar sees a change of server (Discard sets it back)
  msInput.addEventListener('input', () => { if (MS.includes(msInput.value)) { msKind = msInput.value; msDraw(); msSel.value = msKind; } });
  const msSel = h('select', {'aria-label': 'Media server', onchange: e => { msInput.value = e.target.value; msInput.dispatchEvent(new Event('input')); }},
    MEDIA_KINDS.map(x => h('option', {value: x.k, selected: x.k === msKind}, x.name)));
  const msPick = plexPickSwitch(s.values);
  const msGroup = group([msIcon, 'Media server'], h('div', {class: 'form'}, h('label', {}, 'Server', msSel)), ...msForms, msNote,
    h('div', {class: 'row wrap'}, h('button', {onclick: e => msTest(e.currentTarget)}, icon('link'), 'Test connection')), msOut, msPick);
  msDraw();
  // the webhook goes to the NAS directly: this page's own address when opened on the network, otherwise the
  // NAS's address taken from the media server's URL (it runs on the same NAS)
  let nas = 'YOUR-SERVER-ADDRESS'; try { nas = new URL(s.values[msKeys[msKind][0]] || s.values.PLEX_URL).hostname || nas; } catch {}
  const hookUrl = (location.protocol === 'http:' ? location.origin : `http://${nas}:8765`) + pu.hook_path;
  const hookIn = h('input', {value: hookUrl, readonly: true, onfocus: e => e.target.select()});
  const radarrHookIn = h('input', {value: hookUrl.replace(pu.hook_path, pu.radarr_hook_path), readonly: true, onfocus: e => e.target.select()});
  // the TV Shows folder as Sonarr records it (on the PC) and as CardForge reaches it (inside Docker); stored
  // together as "Sonarr=CardForge" pairs separated by ";": the first pair is edited here, any others are kept
  // the Movies folder the same way, from Radarr's paths (each movie poster is also saved beside the movie): Folders holds
  // the container side, and Radarr's own (Windows) side is edited there too
  const rpair0 = (s.values.RADARR_PATH_MAP || '').split(';')[0];
  const radarrFrom = rpair0.includes('=') ? rpair0.slice(0, rpair0.indexOf('=')) : rpair0;
  // Radarr's own movie folders, read from Radarr when Folders opens (the PC may be off: then it says so)
  const gb = n => n >= 1e12 ? (n / 1e12).toFixed(1) + ' TB' : Math.round(n / 1e9) + ' GB';
  const radarrBox = h('div', {}), note = t => h('p', {class: 'muted small'}, t);
  const loadRadarrFolders = () => { radarrBox.replaceChildren(h('div', {class: 'small'}, spinner('Asking Radarr for its movie folders…')));
    return api('/api/radarr-folders').then(r => radarrBox.replaceChildren(!r.radarr ? note('Radarr isn’t set up (Settings → Connections), so its movie folders can’t be shown.')
    : !r.folders.length ? note('Radarr has no root folders.')
    : h('div', {class: 'mxlist'}, r.folders.map(f => h('div', {class: 'mxrow folderrow'},
        h('span', {class: 'grow'}, h('span', {class: 'foldername'}, 'Radarr: ' + f.path), h('span', {class: 'muted small folderpath'}, (f.free != null ? gb(f.free) + ' free · ' : '') + (f.local ? 'in CardForge: ' + f.local : f.movies ? 'its movies aren’t in CardForge’s Movies folder' : 'no movies in it yet'))),
        h('span', {class: 'small ' + (f.ok ? 'ok' : 'bad')}, f.ok ? '✓ Connected' : '✗ Not found')))))).catch(e => radarrBox.replaceChildren(note(e.message))); };
  const sonarrBox = h('div', {});  // the same for Sonarr's root folders (its TV library)
  const loadSonarrFolders = () => { sonarrBox.replaceChildren(h('div', {class: 'small'}, spinner('Asking Sonarr for its TV folders…')));
    return api('/api/sonarr-folders').then(r => sonarrBox.replaceChildren(!r.sonarr ? note('Sonarr isn’t set up (Settings → Connections), so its TV folders can’t be shown.')
    : !r.folders.length ? note('Sonarr has no root folders.')
    : h('div', {class: 'mxlist'}, r.folders.map(f => h('div', {class: 'mxrow folderrow'},
        h('span', {class: 'grow'}, h('span', {class: 'foldername'}, 'Sonarr: ' + f.path), h('span', {class: 'muted small folderpath'}, (f.free != null ? gb(f.free) + ' free · ' : '') + (f.local ? 'in CardForge: ' + f.local : f.shows ? 'its shows aren’t in CardForge’s TV Shows folder' : 'no shows in it yet'))),
        h('span', {class: 'small ' + (f.ok ? 'ok' : 'bad')}, f.ok ? '✓ Connected' : '✗ Not found')))))).catch(e => sonarrBox.replaceChildren(note(e.message))); };
  const pair0 = (s.values.SONARR_PATH_MAP || '').split(';')[0];  // Sonarr's Windows path to TV Shows (Folders holds the container side)
  const mapFrom = pair0.includes('=') ? pair0.slice(0, pair0.indexOf('=')) : pair0;
  const waiting = au.jobs.filter(j => j.step !== 'saved').length;
  const scanBtn = h('button', {class: 'primary', onclick: e => { busy(e.currentTarget, 'Scanning…'); scanSonarr(); }}, icon('refresh'), 'Scan Sonarr now');
  if (s.scanning || S.scanning) { busy(scanBtn, 'Scanning…'); if (!S.scanning) scanSonarr(true); }
  const authState = await api('/api/auth/status').catch(() => ({enabled: false}));
  const loc = s.locations || {};  // Folders: only the rows for what is connected (folderRowsShown); the sidebar follows the same rows
  const fshown = folderRowsShown(s), fids = ['tv', 'backup', 'movies', 'movies_backup', 'collections_backup', 'mediux'].filter(k => fshown[k]);
  const foldersOk = fids.every(k => loc[k]?.required ? loc[k].exists : !loc[k]?.set || loc[k].exists);
  const foldersNote = fshown.none ? 'No source configured' : fshown.tv && !loc.tv?.exists ? 'TV Shows folder missing' : fshown.movies && !loc.movies?.exists ? 'Movies folder missing'
    : foldersOk ? 'All present' : 'Folder missing';

  // File names: only built when its tab is open (it asks for the show list)
  const nm = await api('/api/names');
  const namesSet = Object.values(nm.values).some(Boolean);
  const nmPanel = sec === 'names' ? await namesPanel(nm, {redraw: () => settingsPage('names')}) : null;

  // each section: its sidebar line (name, icon, a short status, a count or warning) and what it shows
  const sections = [
    {id: 'auto', name: 'Automation', icon: 'bolt', badge: waiting, dot: waiting ? ['run', `${plural(waiting, 'item')} waiting`] : au.scope === 'off' ? ['off', 'Off'] : null,
      note: au.scope === 'off' ? 'Off' : au.mode === 'save' ? 'Automatic save' : 'Approval required', body: () => autoPanel(au)},
    {id: 'mediux', name: 'Mediux', icon: 'upload', logo: 'mediux', badge: mx.files.length,
      note: mx.files.length ? `${[(mx.cards || mx.files).length && plural((mx.cards || mx.files).length, 'card'), (mx.posters || []).length && plural(mx.posters.length, 'poster')].filter(Boolean).join(', ')} pending` : 'None pending', body: () => h('div', {class: 'stack'}, mediuxPanel(mx))},
    {id: 'connections', name: 'Connections', icon: 'link', body: () =>
      h('div', {class: 'panel'}, h('div', {class: 'sec'}, 'Connections'),
        // two groups: the apps that manage the media, and the services CardForge gets artwork and fonts from
        h('div', {class: 'sec setsub'}, 'Media management'),
        h('div', {class: 'setgroups'},
          group([connIcon('sonarr'), 'Sonarr'], h('div', {class: 'form'}, h('label', {}, 'URL', conn.SONARR_URL), h('label', {}, 'API key', conn.SONARR_API_KEY),
            h('label', {}, 'Webhook URL', h('div', {class: 'row copyrow'}, hookIn, h('button', {class: 'ghost small iconbtn', title: 'Copy', 'aria-label': 'Copy the webhook URL', onclick: () => copyText(hookIn.value)}, icon('copy'))))),
            h('p', {class: 'muted small'}, 'Add this URL as a Webhook in Sonarr (Settings → Connect), with On File Import, On File Upgrade and On Rename. It contains an access key, so keep it private.')),
          group([connIcon('radarr'), 'Radarr'], h('div', {class: 'form'}, h('label', {}, 'URL', conn.RADARR_URL), h('label', {}, 'API key', conn.RADARR_API_KEY),
            h('label', {}, 'Webhook URL', h('div', {class: 'row copyrow'}, radarrHookIn, h('button', {class: 'ghost small iconbtn', title: 'Copy', 'aria-label': 'Copy the Radarr webhook URL', onclick: () => copyText(radarrHookIn.value)}, icon('copy'))))),
            h('p', {class: 'muted small'}, 'Lists Movies and Collections in Posters and retains their folder naming convention. Key: Radarr → Settings → General. Add the webhook URL in Radarr (Settings → Connect → Webhook) with On Import and On Upgrade, so new movies show in Posters straight away. It contains an access key, so keep it private.')),
          msGroup),
        h('div', {class: 'sec setsub'}, 'Artwork and fonts'),
        h('div', {class: 'setgroups'},
          group([connIcon('tmdb', true), 'TMDB'], h('div', {class: 'form'}, h('label', {}, 'API key or read access token', conn.TMDB_KEY)),
            h('p', {class: 'muted small'}, 'Identifies Shows and supplies relevant artwork.')),
          group([connIcon('fanart', true), 'fanart.tv'], h('div', {class: 'form'}, h('label', {}, 'Personal API key', conn.FANART_API_KEY)),
            h('p', {class: 'muted small'}, 'Supplies clear logos for Find font when TMDB has none. Use a personal API key from fanart.tv.')),
          group([connIcon('whatfontis', true), 'WhatFontIs'], h('div', {class: 'form'}, h('label', {}, 'API key', conn.WHATFONTIS_API_KEY)),
            h('p', {class: 'muted small'}, 'Powers Find font (200 searches a day). Key: whatfontis.com → API.'))),
        h('p', {class: 'muted small'}, 'Saved keys show only their last four characters; leave one unchanged to keep it.'),
        saveBar([...Object.values(conn), msInput], async btn => {
          const b = {}; for (const k in conn) b[k] = conn[k].value.trim();
          // the server choice is saved only when that server's boxes are filled in (or it is Plex), so looking at Jellyfin never switches Plex off
          if (msKind === 'plex' || msKeys[msKind].some(k => b[k])) b.MEDIA_SERVER = msKind;
          const done = busy(btn, 'Saving…');
          try { await api('/api/settings', {method: 'PUT', json: b}); toast('Connections saved'); S.unsavedText = null; settingsPage('connections'); } catch (er) { done(); toastError(er.message); } }, 'Connections'))},
    {id: 'access', name: 'Access', icon: 'lock', note: authState.enabled ? 'Password enabled' : 'No password', body: () => accessPanel(authState)},
    {id: 'notifications', name: 'Notifications', icon: 'bell', dot: pu.devices.length ? ['ok', plural(pu.devices.length, 'device')] : ['off', 'Off'],
      note: pu.devices.length ? plural(pu.devices.length, 'device') : 'Disabled', body: () => pushPanel(pu)},
    {id: 'folders', name: 'Folders', icon: 'folder', warn: !foldersOk, dot: fshown.none ? ['off', 'Nothing connected'] : foldersOk ? ['ok', 'All folders connected'] : ['warn', 'A folder needs attention'],
      note: foldersNote, body: () => { if (fshown.movies) loadRadarrFolders(); if (fshown.tv) loadSonarrFolders();
        return h('div', {class: 'stack'}, foldersPanel(s, {sonarrFrom: mapFrom, radarrFrom, radarrBox, sonarrBox, shown: fshown, redraw: () => settingsPage('folders')}), saveQualityPanel(s)); }},
    {id: 'names', name: 'File names', icon: 'type', note: namesSet ? 'Custom' : 'Default', body: () => nmPanel},
    {id: 'tools', name: 'Optional tools', icon: 'download', note: tl.tools.length ? `${tl.tools.filter(x => x.status.ready).length} of ${tl.tools.length} downloaded` : 'Not available',
      body: () => toolsPanel(tl.tools, () => { if (location.hash.startsWith('#/settings/tools')) settingsPage('tools'); }, s.values)},
    {id: 'backup', name: 'Backup and restore', icon: 'save', note: 'Export, import', body: () => backupPanel()},
    {id: 'logs', name: 'Logs', icon: 'log', note: 'Activity, errors', body: () => logsPanel()},
    {id: 'library', name: 'Library', icon: 'books', note: s.scan ? `Last scan: ${scanWhen(s.scan.at)}` : 'Not scanned', body: () =>
      h('div', {class: 'panel'}, h('div', {class: 'sec'}, 'Library'),
        h('div', {class: 'sec setsub'}, 'Sonarr'),
        h('p', {class: 'muted small'}, `Scans Sonarr nightly at ${s.scan_hour}:00 and after each import. `,
          s.scan ? `Last scan: ${scanWhen(s.scan.at)} (${s.scan.by === 'nightly' ? 'nightly' : 'manual'}, ${plural(s.scan.shows, 'show')}).` : 'No full scan has run yet.'),
        h('div', {class: 'row wrap'}, scanBtn),
        h('p', {class: 'muted small'}, 'Complete shows also count cards already beside their videos.'),
        // Radarr: what Posters → Movies and Collections list; read again straight away here
        h('div', {class: 'sec setsub'}, 'Radarr'),
        h('p', {class: 'muted small'}, 'The Posters page reads Radarr whenever it opens. Scan now to refresh it and see how many movies still need a poster. ',
          !s.radarr_on ? 'Radarr isn’t set up yet (Settings → Connections).'
          : s.radarr_scan ? `Last scan: ${scanWhen(s.radarr_scan.at)}, ${plural(s.radarr_scan.movies, 'movie')} (${s.radarr_scan.movies_todo} without a poster), ${plural(s.radarr_scan.collections, 'collection')} (${s.radarr_scan.collections_todo} without).`
          : 'No scan yet.'),
        h('div', {class: 'row wrap'}, h('button', {class: 'primary', disabled: !s.radarr_on, onclick: async e => {
          const done = busy(e.currentTarget, 'Scanning…');
          try { const r = await api('/api/radarr/scan', {method: 'POST'});
            toast(`Radarr: ${plural(r.movies, 'movie')}, ${plural(r.collections, 'collection')}.` + lostBackups(r), 6000);
            if (location.hash.startsWith('#/settings/library')) settingsPage('library'); else done(); }
          catch (er) { done(); toastError(er.message); } }}, icon('refresh'), 'Scan Radarr now')),
        // poster thumbnails: built once here (new shows and movies get theirs automatically)
        h('div', {class: 'sec setsub'}, 'Poster thumbnails'),
        s.thumbs_built ? h('p', {class: 'muted small'}, `Built ${scanWhen(s.thumbs_built.at)}: ${plural(s.thumbs_built.built, 'poster')} for TV shows and movies`
            + (s.thumbs_built.failed ? ` (${s.thumbs_built.failed} with no poster anywhere)` : '') + '. New shows and movies get theirs automatically the first time they’re listed.')
          : [h('p', {class: 'muted small'}, 'Small poster copies kept by CardForge so lists load quickly. Made automatically as lists open, or build them all now.'),
             h('div', {class: 'row wrap'}, (b => { if (S.thumbing) busy(b, 'Building…'); return b; })(h('button', {onclick: e => { busy(e.currentTarget, 'Building…'); buildThumbs(); }}, icon('refresh'), 'Build thumbnails')))])},
    {id: 'cache', name: 'Image cache', icon: 'disk', note: fmtSize(ic.total), warn: ic.total >= cacheAlertMB(s.values) * 1024 ** 2, dot: ic.total >= cacheAlertMB(s.values) * 1024 ** 2 ? ['warn', 'Over its alert size'] : null, body: () => {
      const icNote = h('p', {class: 'muted small'}), icRows = h('div', {class: 'muted small icrows'}), icStillsNote = h('p', {class: 'muted small'});
      IC.btn = h('button', {onclick: () => clearImageCache()}); icBtnDraw();
      let first = true;  // the first fill happens while the page is still being built (not on screen yet), so it may not check isConnected
      IC.fill = x => {
        if (!first && !icNote.isConnected) return;
        icNote.textContent = `${fmtSize(x.total)} can be cleared safely.${x.stale ? ' Checking saved images…' : ''} Nothing is lost: previews, artwork and episode lists rebuild as needed, and saved episode images are only removed when Backup holds an identical copy.`;
        icRows.replaceChildren(...[...(x.parts || []).map(y => [y.label, y.bytes, y.files]),
            x.stills && x.stills.files ? ['Saved episode images with a Backup copy', x.stills.bytes, x.stills.files] : null].filter(Boolean)
          .map(([label, bytes, files]) => h('div', {class: 'icrow'}, h('span', {}, label), h('span', {}, `${fmtSize(bytes)} · ${plural(files, 'file')}`))));
        icStillsNote.textContent = x.stills && x.stills.note ? `Saved episode images: ${x.stills.note}` : ''; icStillsNote.hidden = !icStillsNote.textContent;
        const nn = document.querySelector('.setnav a[href="#/settings/cache"] .setnav-note');  // the list's size follows
        if (nn) { nn.textContent = fmtSize(x.total); nn.classList.toggle('alert', x.total >= cacheAlertMB(s.values) * 1024 ** 2); nn.classList.toggle('s-warn', x.total >= cacheAlertMB(s.values) * 1024 ** 2); }
      };
      IC.fill(ic); first = false;
      if (ic.stale) imgCacheCheck().then(c => IC.fill?.(c), () => {});
      return h('div', {class: 'stack'}, h('div', {class: 'panel'}, h('div', {class: 'sec'}, 'Image cache'),
        // saved images that Backup holds identical copies of are worked out on opening this page (it asks Sonarr and compares files);
        // when that finishes the numbers below change where they are, so nothing the person is pressing gets replaced
        icNote, icRows, icStillsNote,
        h('p', {class: 'muted small'}, 'Sizes are the files’ own sizes, as a file manager’s Properties shows them. Not counted, and not cleared: saved episode images without an identical Backup copy, poster thumbnails, cards and posters you saved, and CardForge’s backups. Clear and the alert below use this same total. Clear asks before it removes saved images.'),
        IC.btn), cacheAlertPanel(s)); }},
    // credits for what CardForge is built with: each one's author, where it's from and its licence
    {id: 'plugins', name: 'Plugins', icon: 'plug', note: pluginsNote(), body: () => pluginsPanel()},
    {id: 'api', name: 'API', icon: 'code', note: 'Plugin development', body: () => apiPanel()},
    ...CFPlugins.settingsSections(),
    {id: 'tour', name: 'Guided tour', icon: 'eye', note: 'Interface walkthrough', body: () =>
      h('div', {class: 'panel'}, h('div', {class: 'sec'}, 'Guided tour'),
        h('p', {class: 'muted small'}, 'Opens each main page and points out what it is for. It changes nothing.'),
        h('div', {class: 'row wrap'}, h('button', {class: 'primary', onclick: () => tourStart()}, icon('next'), 'Start the tour')))},
    {id: 'credits', name: 'Credits', icon: 'info', note: 'Sources, fonts, licences', body: () =>
      h('div', {class: 'panel'}, h('div', {class: 'sec'}, 'Credits'),
        h('p', {class: 'creditline'}, '© 2026 Sarrius'),
        h('div', {class: 'sec setsub'}, 'Data and artwork'),
        h('p', {class: 'muted small'}, 'Where CardForge gets show information and pictures from.'),
        creditLinks([['fanart.tv', 'https://fanart.tv', 'fanart'], ['TMDB', 'https://www.themoviedb.org', 'tmdb'], ['TVmaze', 'https://www.tvmaze.com', 'tvmaze']]),
        h('div', {class: 'sec setsub'}, 'Media servers and libraries'),
        h('p', {class: 'muted small'}, 'What CardForge connects to.'),
        creditLinks([['Plex', 'https://www.plex.tv', 'plex'], ['Jellyfin', 'https://jellyfin.org', 'jellyfin'], ['Emby', 'https://emby.media', 'emby'], ['Sonarr', 'https://sonarr.tv', 'sonarr'], ['Radarr', 'https://radarr.video', 'radarr']]),
        h('div', {class: 'sec setsub'}, 'Font finders'),
        h('p', {class: 'muted small'}, 'Find font uses WhatFontIs and links to the other three.'),
        creditLinks([['WhatFontIs', 'https://www.whatfontis.com', 'whatfontis'], ['Fonts In Use', 'https://fontsinuse.com', 'fontsinuse'], ['1001 Fonts', 'https://www.1001fonts.com', 'fonts1001'], ['DaFont', 'https://www.dafont.com', 'dafont']]),
        h('div', {class: 'sec setsub'}, 'Poster communities'),
        creditLinks([['Mediux', 'https://mediux.io', 'mediux']]),
        h('div', {class: 'sec setsub'}, 'Site font'),
        h('div', {class: 'setgroups creditgroups'},
          group('Allo', h('p', {}, 'The typeface for all the text in CardForge.'), h('p', {}, 'By Josh Puckett, based on Inter by The Inter Project Authors.', h('br'),
              h('span', {class: 'muted small'}, 'Licensed under the SIL Open Font License 1.1.')),
            h('div', {class: 'row wrap'},
              h('a', {class: 'btn', href: 'https://allo.joshpuckett.me', target: '_blank', rel: 'noopener'}, icon('external'), 'Allo website'),
              h('a', {class: 'btn', href: 'https://joshpuckett.me', target: '_blank', rel: 'noopener'}, icon('external'), 'Josh Puckett'),
              h('a', {class: 'btn', href: 'fonts/Allo-OFL.txt', target: '_blank', rel: 'noopener'}, icon('external'), 'Licence')))),
        h('div', {class: 'sec setsub'}, 'Default template'),
        h('div', {class: 'setgroups creditgroups'},
          group('Default title card', h('p', {}, 'The Default card is based on a design by UniversalPolymath on Reddit.'),
            h('div', {class: 'row wrap'},
              h('a', {class: 'btn', href: 'https://old.reddit.com/u/UniversalPolymath', target: '_blank', rel: 'noopener'}, icon('external'), 'u/UniversalPolymath'))),
          group('Montserrat', h('p', {}, 'Regular, SemiBold and ExtraBold, used by the Default card and poster.'), h('p', {}, 'Copyright 2024 The Montserrat.Git Project Authors.', h('br'),
              h('span', {class: 'muted small'}, 'Licensed under the SIL Open Font License 1.1.')),
            h('div', {class: 'row wrap'},
              h('a', {class: 'btn', href: 'https://github.com/JulietaUla/Montserrat', target: '_blank', rel: 'noopener'}, icon('external'), 'Montserrat website'),
              h('a', {class: 'btn', href: 'fonts/Montserrat-OFL.txt', target: '_blank', rel: 'noopener'}, icon('external'), 'Licence'))),
          group('Barlow Condensed', h('p', {}, 'Bold, used by the Default card for the episode title.'), h('p', {}, 'Copyright 2017 The Barlow Project Authors.', h('br'),
              h('span', {class: 'muted small'}, 'Licensed under the SIL Open Font License 1.1.')),
            h('div', {class: 'row wrap'},
              h('a', {class: 'btn', href: 'https://github.com/jpt/barlow', target: '_blank', rel: 'noopener'}, icon('external'), 'Barlow website'),
              h('a', {class: 'btn', href: 'fonts/BarlowCondensed-OFL.txt', target: '_blank', rel: 'noopener'}, icon('external'), 'Licence')))),
        h('div', {class: 'sec setsub'}, 'Interface'),
        h('div', {class: 'setgroups creditgroups'},
          group('Bloom', h('p', {}, 'The way the menus in CardForge open and close.'), h('p', {}, h('span', {class: 'muted small'}, 'Licensed under the MIT License. Copyright (c) 2026 Josh Puckett.')),
            h('div', {class: 'row wrap'},
              h('a', {class: 'btn', href: 'https://joshpuckett.me/bloom', target: '_blank', rel: 'noopener'}, icon('external'), 'Bloom website'),
              h('a', {class: 'btn', href: 'https://github.com/joshpuckett/bloom/blob/main/LICENSE', target: '_blank', rel: 'noopener'}, icon('external'), 'Licence'))),
          group('DialKit', h('p', {}, 'The slider bars that show a number, such as sizes and spacing in the editors.'), h('p', {}, h('span', {class: 'muted small'}, 'Licensed under the MIT License. Copyright (c) 2026 Josh Puckett.')),
            h('div', {class: 'row wrap'},
              h('a', {class: 'btn', href: 'https://www.dialkit.dev', target: '_blank', rel: 'noopener'}, icon('external'), 'DialKit website'),
              h('a', {class: 'btn', href: 'https://github.com/joshpuckett/dialkit/blob/main/LICENSE', target: '_blank', rel: 'noopener'}, icon('external'), 'Licence')))))},
  ];
  const cur = sections.find(x => x.id === sec);
  const open = cur || sections.find(x => x.id === 'connections');  // a wide screen opens the first section (Connections); a phone shows the list
  const nav = h('nav', {class: 'setnav', 'aria-label': 'Settings sections'});
  // the sidebar's groups, in order; each section keeps its id, so old links (#/settings/library and so on) still open it
  const groups = [['Connect', ['connections', 'library', 'folders']], ['Make', ['auto', 'names', 'mediux']],
    ['Care', ['access', 'notifications', 'tools', 'cache', 'backup', 'logs']], ['Add-ons', ['plugins', ...sections.filter(x => x.plugin).map(x => x.id), 'api']], ['About', ['tour', 'credits']]];
  for (const [head, ids] of groups) {
    const list = h('div', {class: 'setnav-list'});
    nav.append(h('div', {class: 'setnav-h'}, head), list);
    for (const x of ids.map(id => sections.find(y => y.id === id))) {
      list.append(h('a', {href: '#/settings/' + x.id, class: [x === open ? 'on' : '', x.plugin ? 'sub' : ''].join(' ').trim() || null, 'aria-current': x === open ? 'page' : null},
        h('span', {class: 'setnav-ic'}, x.logo ? h('img', {class: 'setnav-logo', src: `credits/${x.logo}.png`, alt: ''}) : icon(x.icon)),
        h('span', {class: 'setnav-t'}, h('span', {class: 'setnav-name'}, x.name, x.dot ? stDot(x.dot[0], x.dot[1]) : null),
          x.note ? h('span', {class: 'setnav-note' + (x.warn ? ' alert s-warn' : '')}, x.note) : null),
        x.badge ? h('span', {class: 'setnav-cnt ' + (x.warn ? 'alert s-warn' : 's-run')}, String(x.badge)) : null,
        h('span', {class: 'setnav-go'}, icon('next'))));
    }
  }
  nav.append(h('p', {class: 'muted small setbuild'}, `CardForge build ${s.version || 'dev'}`));
  if (S.setSec !== sec) window.scrollTo(0, 0);  // a new section starts at the top; saving in one stays put
  S.setSec = sec;
  v.replaceChildren(h('div', {class: 'setpage' + (cur ? '' : ' home')},
    h('h1', {class: 'seth1'}, 'Settings'),
    nav,
    h('section', {class: 'setmain', 'aria-label': open.name},
      h('a', {class: 'back setback', href: '#/settings'}, icon('back'), 'Settings'),
      sectionHeading(open.name, open.plugin),
      await open.body())));
}


// The name of an open Settings / Setup section. On a phone the page's own "Settings" heading is hidden while a section is open, so the
// section name is the page title there (h1); on wider screens it stays an h2 under the visible h1. Follows the window crossing the line
const PHONE_SETTINGS = matchMedia('(max-width:760px)');
function sectionHeading(text, plugin) {
  const make = () => h(PHONE_SETTINGS.matches ? 'h1' : 'h2', {class: 'seth2'}, text, plugin ? pluginTag(plugin) : null);
  let el = make();
  PHONE_SETTINGS.onchange = () => { if (!el.isConnected) return; const n = make(); el.replaceWith(n); el = n; };
  return el;
}

// Stale page guard. iPhone Safari can reload a tab (after it was put to sleep or ran short of memory) from its own cache, which
// brings back an old copy of the page, even one from before a tab such as Posters existed. The page knows the build it was stamped
// with (the ?v= on its script); whenever it comes back to the screen it asks the server which build is running, and if they differ
// it reloads once. A saved note stops it from reloading again if the server still disagrees.
const BUILD = (() => { try { return new URL(document.querySelector('script[src*="app.js"]').src).searchParams.get('v') || 'dev'; } catch { return 'dev'; } })();
let _verAt = 0;
async function checkBuild() {
  if (BUILD === 'dev' || Date.now() - _verAt < 15000) return;
  _verAt = Date.now();
  try {
    const r = await fetch('/api/version', {cache: 'no-store'}); if (!r.ok) return;
    const {version} = await r.json(); if (!version || version === 'dev' || version === BUILD) return;
    if (sessionStorage.getItem('cf-stale') === version) return;
    sessionStorage.setItem('cf-stale', version); location.reload();
  } catch { /* offline or sleeping: try again next time */ }
}


// Settings -> Plugins: each plugin with a switch, what it adds, and what went wrong if it failed. The front-end files load when the page
// opens, so a change needs a reload (the server side follows the switch at once)
function pluginsNote() {
  const l = CFPlugins.list();
  return l.length ? `${l.filter(x => x.enabled && !x.failed).length} of ${l.length} enabled` : 'None installed';
}
// What the review and first-switch-on dialogs say about an ADDED plugin. The permissions are only what the plugin says about itself and the hints
// are a rough read of its code: both are labelled so, every time.
const PLUG_HINTS_NOTE = 'Hints only: this can’t find everything and flags harmless code too. Not a guarantee.';
function pluginFacts(p) {
  const perms = p.permission_lines === null ? ['Doesn’t say what it needs.'] : p.permission_lines.length ? p.permission_lines : ['Needs nothing special.'];
  const hints = p.hints?.items?.length ? [...p.hints.items.map(x => x.text), ...(p.hints.more ? [`…and ${p.hints.more} more`] : [])] : ['No hints found.'];
  return `Fingerprint (SHA-256):\n${p.fingerprint}\n\nWhat it says it needs (declared by the plugin, not enforced):\n${perms.map(x => '• ' + x).join('\n')}\n\nHints from reading its code:\n${hints.map(x => '• ' + x).join('\n')}\n${PLUG_HINTS_NOTE}`;
}
const PLUG_WARN = 'A plugin is Python code. It runs with the same access as CardForge, so it can read and change everything CardForge can. Only use plugins you made or trust.';
const plugStatusPill = {unreviewed: 'Not reviewed yet', changed: 'Changed since it was added', safe: 'Not loaded: safe mode is on', restart: 'On: restart CardForge to load it',
  running: 'On', off: 'Off', failed: 'Not working'};
// Restart CardForge (Settings → Plugins). The server ends its own process and Docker's restart policy starts it again (app/restart.py).
// Asks first (and says what is running that it would cut off), then waits for the new copy: /api/health answers again AND /api/restart
// names a different boot than before, so the old copy answering in its last second is not mistaken for the new one. Then a full reload.
const RESTART_WAIT_MS = 120000;
async function restartCardForge(btn, status) {
  let st;
  try { st = await api('/api/restart'); } catch (e) { toastError(e.message); return; }
  if (!st.available) { toast(st.why, 10000, 'error'); return; }
  const now = st.busy || [];
  const list = now.length > 1 ? now.slice(0, -1).join(', ') + ' and ' + now[now.length - 1] : now[0];
  if (!await ask('Restart CardForge?\nIt is unavailable for about half a minute. A card save or download in progress would be cut off.' + (now.length ? `\n\nCardForge is busy with ${list} right now. Restarting now would cut it off.` : ''),
    {ok: now.length ? 'Restart anyway' : 'Restart', danger: now.length > 0})) return;
  const done = busy(btn, 'Restarting…');
  const say = t => { if (status?.isConnected) status.textContent = t; };
  try { await api('/api/restart', {method: 'POST', json: {force: now.length > 0}}); }
  catch (e) { done(); toast(e.message, 9000, 'error'); return; }
  say('Restarting… this page reloads when CardForge is back.'); toast('Restarting…', 4000);
  const until = Date.now() + RESTART_WAIT_MS, sleep = ms => new Promise(r => setTimeout(r, ms));
  const get = path => fetch(path, {cache: 'no-store', signal: AbortSignal.timeout(4000)});
  await sleep(2000);
  while (Date.now() < until) {
    try {
      const r = await get('/api/health');
      if (r.ok) {
        const b = await get('/api/restart').catch(() => null);
        const j = b && b.ok ? await b.json().catch(() => null) : null;
        if (!j || j.boot !== st.boot) { say('Back. Reloading…'); location.reload(); return; }
      }
    } catch { /* still down: keep waiting */ }
    if (until - Date.now() < RESTART_WAIT_MS - 25000) say('Still waiting for CardForge…');
    await sleep(1500);
  }
  done(); say('');
  toast('CardForge didn’t restart in 2 minutes. Check its restart policy.', 15000, 'error');
}
// How the page writes a plugin: every word of its name starts with a capital (letters after the first are left as they are, so Apple TV stays Apple TV), and a version reads "Version 1.0".
const plugName = n => String(n || '').replace(/(^|\s)(\S)/g, (m, a, b) => a + b.toUpperCase());
const plugVersion = v => v ? 'Version ' + v : '';
// What a plugin changed, newest version first (the plugin.json "changes" list): a heading and one line per change under each version.
const plugChanges = list => list && list.length ? h('div', {}, h('span', {class: 'muted small'}, 'Changes'),
  h('ul', {class: 'plugadds'}, list.map(c => h('li', {}, 'Version ' + c.version, h('ul', {class: 'plugadds'}, c.items.map(x => h('li', {}, x))))))) : null;
async function pluginsPanel() {
  const list = await api('/api/plugins').catch(e => { toast(e.message); return null; });
  const safe = await api('/api/plugins/safe-mode').catch(() => ({on: false, env: false, switch: false}));
  const au = await api('/api/auth/status').catch(() => null);  // adding, switching on and trusting an added plugin need a real login
  const needPw = au && !au.enabled, needLogin = au && au.enabled && !au.session;
  const rs = await api('/api/restart').catch(() => null);  // can this copy restart itself (Docker with a restart policy)?
  const restartStatus = h('p', {class: 'muted small', role: 'status', 'aria-live': 'polite'});
  const restartBtn = (label, cls) => h('button', {class: cls, onclick: e => restartCardForge(e.currentTarget, restartStatus)}, icon('refresh'), label);
  const loginNote = needPw ? h('p', {class: 'warntext plugneedlogin'}, 'To add or switch on plugins, or mark the templates they draw, you need a password. ', h('a', {class: 'warnlink', href: '#/settings/access'}, 'Set one in Settings → Access'), '.')
    : needLogin ? h('p', {class: 'warntext plugneedlogin'}, 'To add or switch on plugins, or mark the templates they draw, you need to be logged in with your password. The home-network setting is not enough. ',
      h('a', {class: 'warnlink', href: '#/login', onclick: () => { S.auth = {enabled: true, logged_in: false}; S.returnTo = '#/settings/plugins'; }}, 'Log in now'), '.') : null;
  const reload = h('div', {class: 'row wrap', style: {alignItems: 'center', gap: '10px', display: 'none'}},
    h('span', {class: 'muted small'}, 'Reload the page to apply.'),
    h('button', {class: 'primary small', onclick: () => location.reload()}, 'Reload page'));
  const loadErr = Object.fromEntries(CFPlugins.list().map(x => [x.id, x.loadError]));
  const redraw = () => { if (location.hash.startsWith('#/settings/plugins')) settingsPage('plugins'); };
  const removeBtn = p => h('button', {class: 'ghost small danger', onclick: async e => {
    const btn = e.currentTarget;  // read before the await: it is null afterwards
    if (!await ask(`Remove the plugin “${p.name}”?\nIts folder and anything the plugin saved in it are deleted. CardForge's own settings and files are not touched.`, {ok: 'Remove', danger: true})) return;
    const done = busy(btn, 'Removing…');
    try { await api(`/api/plugins/${encodeURIComponent(p.id)}`, {method: 'DELETE'}); toastOk(`Removed “${p.name}”. Restart CardForge to finish.`, 6000); redraw(); }
    catch (er) { done(); toastError(er.message); } }}, icon('trash'), 'Remove');
  // Replace (added plugins only): Select a .zip, the server checks it and says what would change (nothing is changed yet), then he is asked. The old folder is
  // moved into the backups folder, never deleted; the new copy is off and starts after he switches it on and restarts (app/plugininstall.py replace()).
  const ZIPH = {'Content-Type': 'application/zip'};
  const replaceBtn = p => h('button', {class: 'ghost small', title: 'Put a newer .zip of this plugin in its place. The old copy is kept in the backups folder.', onclick: async e => {
    const btn = e.currentTarget;
    const base = `/api/plugins/${encodeURIComponent(p.id)}/replace`;
    const [f] = await pickFile('.zip,application/zip'); if (!f) return;
    const done = busy(btn, 'Checking…');
    let c;
    try { c = await api(base + '?check=1', {method: 'POST', body: f, headers: ZIPH}); }
    catch (er) { done(); toast(er.message, 12000, 'error'); return; }
    done();
    const newer = c.relation === 'newer';
    const rel = c.relation === 'older' ? 'This zip is an OLDER version than the one installed.' : c.relation === 'same' ? 'This zip is the same version as the one installed.'
      : c.relation === 'unknown' ? 'CardForge can’t tell whether this zip is newer than the one installed.' : '';
    const blocked = c.was_on || c.used_by_count ? '\n\nUntil it is switched on and CardForge has restarted, title cards and posters whose templates need it are blocked and, if its plugin.json says it draws card layouts, Automatic cards in “save” mode stop.' : '';
    const chg = (c.changes || []).map(x => `Version ${x.version}\n` + x.items.map(i => '• ' + i).join('\n')).join('\n');
    if (!await ask(`Replace “${plugName(c.name)}”?\n\nVersion ${c.old_version || 'unknown'} → ${c.new_version}.${rel ? '\n' + rel : ''}\n\n`
      + (chg ? `Changes since the installed version:\n${chg}\n\n` : '')
      + `Afterwards the plugin is switched off. Switch it on again in Settings → Plugins and restart CardForge for the new files to run.\n`
      + `The old copy is kept in CardForge’s backups folder; nothing is deleted. Files the plugin saved of its own are carried over.${blocked}\n\n`
      + `${PLUG_WARN}\nReplace does not look for updates: it only uses the file you selected.`, {ok: newer ? 'Replace' : 'Replace anyway', danger: !newer})) return;
    const go = busy(btn, 'Replacing…');
    try { const r = await api(`${base}?confirm=1&expect=${encodeURIComponent(c.old_fingerprint)}`, {method: 'POST', body: f, headers: ZIPH}); toastOk(r.message, 20000); redraw(); }
    catch (er) { go(); toast(er.message, 12000, 'error'); } }}, icon('upload'), 'Replace');
  const plugActions = p => h('div', {class: 'row wrap'}, p.where === 'added' ? replaceBtn(p) : null, removeBtn(p));
  // Mark templates this plugin draws: for a plugin that is on and has a card layout. Asks first, naming the templates; the server copies each file it changes
  // to backups/ and writes "profile" into it. Never runs by itself.
  const markBtn = p => { if (!(p.has_card_layout && p.enabled && !p.failed && (p.where !== 'added' || p.status === 'running'))) return null;
    const note = h('p', {class: 'muted small plugmarknote'});  // how many would change: one read when the page opens, for a plugin that draws card layouts
    api(`/api/plugins/${encodeURIComponent(p.id)}/mark-templates`).then(r => { const n = r.names.length;
      if (n) note.textContent = `${plural(n, 'title card template')} the plugin draws ${n === 1 ? 'has' : 'have'} no mark yet. Use “Mark templates this plugin draws” so CardForge knows ${n === 1 ? 'it needs' : 'they need'} this plugin.`; }, () => {});
    return h('div', {}, note, markRow(p)); };
  const markRow = p => h('div', {class: 'row wrap'},
    h('button', {class: 'ghost small', title: 'Writes the plugin\u2019s name into the card templates it draws, so CardForge knows they need it', onclick: async e => {
      const btn = e.currentTarget;
      let names;
      try { names = (await api(`/api/plugins/${encodeURIComponent(p.id)}/mark-templates`)).names; } catch (er) { toastError(er.message); return; }
      if (!names.length) { toast('Nothing to mark.', 6000); return; }
      if (!await ask(`Mark ${plural(names.length, 'title card template')} that the plugin “${p.name}” draws?\n${names.join(', ')}\n\nA copy of each is kept in the backups folder first. After this, those templates say they need this plugin.`, {ok: 'Mark templates'})) return;
      const done = busy(btn, 'Marking…');
      try { const r = await api(`/api/plugins/${encodeURIComponent(p.id)}/mark-templates`, {method: 'POST', json: {names}}); done(); toastOk(`Marked ${plural(r.marked, 'template')}.`, 6000); CFPlugins.forgetTemplateUse(); redraw(); }
      catch (er) { done(); toastError(er.message); } }}, icon('check'), 'Mark templates this plugin draws'));
  // An added plugin: off until switched on, never loaded while off, not reviewed or changed, or in safe mode. Switching on is picked up at the next restart.
  const addedRow = p => {
    const st = p.status, canSwitch = !p.failed && (st === 'off' || st === 'restart' || st === 'running' || st === 'safe');
    const pill = h('span', {class: 'pill' + (st === 'failed' || st === 'changed' || st === 'unreviewed' ? ' bad' : '')}, plugStatusPill[st] || st);
    const name = h('span', {class: 'ticktext plugname'}, plugName(p.name), h('small', {class: 'muted'}, plugVersion(p.version)), pill);
    const sw = canSwitch ? h('input', {type: 'checkbox', class: 'switch', role: 'switch', checked: p.wanted, 'aria-label': `${p.name} on or off`,
      onchange: async () => {
        const on = sw.checked;
        if (on && !p.ever_enabled && !await ask(`Switch on “${p.name}” for the first time?\n${PLUG_WARN}\n\n${pluginFacts(p)}`, {ok: 'Switch on', danger: true})) { sw.checked = false; return; }
        sw.disabled = true;
        try { const r = await api(`/api/plugins/${encodeURIComponent(p.id)}/enabled`, {method: 'POST', json: {enabled: on}});
          toastOk(on ? (r.status === 'safe' ? 'Recorded. It stays off while safe mode is on.' : 'On. Restart CardForge to load it.') : 'Off.', 5000); redraw(); }
        catch (e) { sw.checked = !on; sw.disabled = false; toast(e.message, 8000, 'error'); } }}) : null;
    const head = h('label', {class: 'swrow' + (sw ? '' : ' nopoint')}, name, sw);
    const full = h('code', {class: 'plugfp'}, p.fingerprint.slice(0, 12));
    let open = false;
    const fp = h('button', {class: 'ghost small plugfpbtn', 'aria-label': 'Show the whole fingerprint', onclick: () => { open = !open; full.textContent = open ? p.fingerprint : p.fingerprint.slice(0, 12); }}, 'Fingerprint ', full);
    const review = h('button', {class: 'primary small', onclick: async e => {
      const btn = e.currentTarget;
      let now; try { now = await api(`/api/plugins/${encodeURIComponent(p.id)}/review`); } catch (er) { toast(er.message, 8000, 'error'); return; }
      const why = now.status === 'changed' ? 'Its files are not the ones that were added or last reviewed.' : 'It was not added here, so CardForge has not seen it before.';
      if (!await ask(`Review and trust “${now.name}”?\n${why}\n${PLUG_WARN}\n\nTrusting only records this fingerprint. It does not switch the plugin on.\n\n${pluginFacts(now)}`, {ok: 'Trust these files'})) return;
      const done = busy(btn, 'Saving…');
      try { await api(`/api/plugins/${encodeURIComponent(p.id)}/trust`, {method: 'POST', json: {sha256: now.fingerprint}}); toastOk('Trusted. It is still off.', 5000); redraw(); }
      catch (er) { done(); toast(er.message, 10000, 'error'); } }}, 'Review and trust');
    const perms = p.permission_lines === null ? h('p', {class: 'muted small'}, 'Doesn’t say what it needs.')
      : h('div', {}, h('span', {class: 'muted small'}, 'Says it needs (declared by the plugin, not enforced)'), p.permission_lines.length ? h('ul', {class: 'plugadds'}, p.permission_lines.map(x => h('li', {}, x))) : h('p', {class: 'muted small'}, 'Nothing special.'));
    const hints = h('details', {class: 'plughints'}, h('summary', {class: 'muted small'}, `Hints from reading its code (${p.hints.total})`),
      p.hints.items.length ? h('ul', {class: 'plugadds'}, p.hints.items.map(x => h('li', {class: x.kind === 'mismatch' ? 'warntext' : ''}, x.text)), p.hints.more ? h('li', {}, `…and ${p.hints.more} more`) : null) : h('p', {class: 'muted small'}, 'None found.'),
      h('p', {class: 'muted small'}, PLUG_HINTS_NOTE));
    return h('div', {class: 'plugrow'}, head,
      h('div', {class: 'plugdet'},
        st === 'unreviewed' ? h('p', {class: 'warntext'}, 'This plugin was not added here, so it has not been reviewed and is not loaded.') : null,
        st === 'changed' ? h('p', {class: 'warntext'}, 'Its files changed after they were added or last reviewed, so it is not loaded.') : null,
        st === 'restart' ? h('div', {class: 'row wrap', style: {alignItems: 'center', gap: '10px'}}, h('span', {class: 'muted small'}, 'Restart CardForge to load it.'), restartBtn('Restart CardForge', 'small')) : null,
        st === 'safe' ? h('p', {class: 'muted small'}, 'Safe mode is on, so no added plugin is loaded.') : null,
        p.provides.length ? h('div', {}, h('span', {class: 'muted small'}, 'Adds'), h('ul', {class: 'plugadds'}, p.provides.map(x => h('li', {}, x)))) : null,
        plugChanges(p.changes),
        perms, hints,
        p.failed ? h('p', {class: 'warntext'}, p.error) : null,
        loadErr[p.id] ? h('p', {class: 'warntext'}, 'A file of this plugin did not load: ' + loadErr[p.id]) : null,
        p.used_by.length ? h('p', {class: 'muted small plugused'}, `Used by ${plural(p.used_by.length, 'template')}: `, p.used_by.map(u => `${u.name} (${u.kind === 'card' ? 'title card' : 'poster'})`).join(', ')) : null,
        markBtn(p),
        h('div', {class: 'row wrap'}, fp, st === 'unreviewed' || st === 'changed' ? review : null),
        plugActions(p)));
  };
  const rowOf = p => {
    if (p.where === 'added') return addedRow(p);
    const head = p.installed_pending
      ? h('div', {class: 'swrow nopoint'}, h('span', {class: 'ticktext plugname'}, plugName(p.name), h('small', {class: 'muted'}, plugVersion(p.version)),
          p.failed ? h('span', {class: 'pill bad'}, 'Not working') : h('span', {class: 'pill'}, 'Installed, waiting for a restart')))
      : (() => {
        const sw = h('input', {type: 'checkbox', class: 'switch', role: 'switch', checked: p.enabled && !p.failed, disabled: p.failed, 'aria-label': `${p.name} on or off`,
          onchange: async () => {
            sw.disabled = true;
            try { await api(`/api/plugins/${encodeURIComponent(p.id)}/enabled`, {method: 'POST', json: {enabled: sw.checked}}); reload.style.display = ''; }
            catch (e) { sw.checked = !sw.checked; toast(e.message); }
            sw.disabled = false; }});
        return h('label', {class: 'swrow'}, h('span', {class: 'ticktext plugname'}, plugName(p.name), h('small', {class: 'muted'}, plugVersion(p.version)),
          p.failed ? h('span', {class: 'pill bad'}, 'Not working') : null), sw); })();
    return h('div', {class: 'plugrow'}, head,
      h('div', {class: 'plugdet'},
        p.installed_pending && !p.failed ? h('div', {class: 'row wrap', style: {alignItems: 'center', gap: '10px'}}, h('span', {class: 'muted small'}, 'Restart CardForge to turn it on.'), restartBtn('Restart CardForge', 'small')) : null,
        p.provides.length ? h('div', {}, h('span', {class: 'muted small'}, 'Adds'), h('ul', {class: 'plugadds'}, p.provides.map(x => h('li', {}, x)))) : null,
        plugChanges(p.changes),
        p.failed ? h('p', {class: 'warntext'}, p.error) : null,
        loadErr[p.id] ? h('p', {class: 'warntext'}, 'A file of this plugin did not load: ' + loadErr[p.id]) : null,
        p.used_by.length ? h('p', {class: 'muted small plugused'}, `Used by ${plural(p.used_by.length, 'template')}: `, p.used_by.map(u => `${u.name} (${u.kind === 'card' ? 'title card' : 'poster'})`).join(', ')) : null,
        markBtn(p),
        p.removable ? plugActions(p) : null));
  };
  const builtinRows = (list || []).filter(p => p.where !== 'added').map(rowOf), addedRows = (list || []).filter(p => p.where === 'added').map(rowOf);
  const safeWhy = safe.env ? 'Safe mode is on because CardForge was started with CARDFORGE_SAFE_MODE=1. Remove that setting from the server to turn it off.'
    : safe.switch ? 'Safe mode is on because of the switch below. Switch it off and restart CardForge to load added plugins again.' : '';
  const safeSw = h('input', {type: 'checkbox', class: 'switch', role: 'switch', checked: safe.switch, 'aria-label': 'Don’t load added plugins',
    onchange: async () => {
      const on = safeSw.checked; safeSw.disabled = true;
      try { await api('/api/plugins/safe-mode', {method: 'POST', json: {on}}); toastOk(on ? 'Safe mode is on. Added plugins are off now and are not loaded at the next start.' : 'Safe mode is off. Added plugins load again at the next start.', 6000); redraw(); }
      catch (e) { safeSw.checked = !on; safeSw.disabled = false; toast(e.message, 8000, 'error'); } }});
  const safeBox = h('div', {class: 'swlist plugsafe'}, h('label', {class: 'swrow'}, h('span', {class: 'ticktext'}, 'Don’t load added plugins',
    h('small', {class: 'muted'}, 'Safe mode: only the plugins that come with CardForge run. Use it if something is wrong or you are not sure about an added plugin.')), safeSw));
  const addBtn = h('button', {class: 'primary', onclick: async () => {
    if (!await ask('Add a plugin\n\nA plugin is Python code. It runs with the same access as CardForge, so it can read and change everything CardForge can. Only add plugins you made or trust.\n\nChoose the plugin\u2019s .zip (up to 20 MB). It is checked first, and nothing is saved if it is refused. It is added switched off, and does nothing until you switch it on and restart CardForge.', {ok: 'Choose a zip'})) return;
    const [f] = await pickFile('.zip,application/zip'); if (!f) return;
    const done = busy(addBtn, 'Adding…');
    try { const r = await api('/api/plugins/install', {method: 'POST', body: f, headers: {'Content-Type': 'application/zip'}}); toastOk(r.message, 8000); redraw(); }
    catch (e) { done(); toast(e.message, 12000, 'error'); }
  }}, icon('upload'), 'Add plugin');
  return h('div', {class: 'panel'}, h('div', {class: 'sec'}, 'Plugins'),
    h('p', {class: 'muted small'}, 'Plugins add things CardForge does not do on its own, such as extra image sources. Switch one off to hide what it adds. Plugins you add stay off until you switch them on, and are only loaded when CardForge starts.'),
    loginNote,
    safe.on ? h('p', {class: 'warntext plugsafewhy'}, safeWhy || 'Safe mode is on.') : null, safeBox,
    list === null ? h('p', {class: 'warntext'}, 'The plugin list could not be read.') : [
      h('div', {class: 'sec setsub'}, 'Pre-installed plugins'),
      h('p', {class: 'muted small'}, 'These come with CardForge. They can be switched off but not removed.'),
      builtinRows.length ? h('div', {class: 'plugbento'}, builtinRows) : h('p', {class: 'muted'}, 'None.'),
      h('div', {class: 'sec setsub plugsechead'}, h('span', {}, 'Your plugins'), addBtn),
      h('p', {class: 'muted small'}, 'Plugins you added yourself.'),
      addedRows.length ? h('div', {class: 'plugbento'}, addedRows) : h('p', {class: 'muted'}, 'You have not added any plugins.')],
    reload,
    h('div', {class: 'sec setsub'}, 'Restart CardForge'),
    h('p', {class: 'muted small'}, 'Plugins you add or switch on are loaded only when CardForge starts. Restarting takes about half a minute, and this page reloads when CardForge is back. It works when CardForge runs in Docker with a restart policy (restart: unless-stopped in the compose file); a container started with plain docker run and no --restart would stop and stay stopped.'),
    rs && !rs.available ? h('p', {class: 'warntext'}, rs.why) : null,
    h('div', {class: 'row wrap'}, restartBtn('Restart CardForge', 'primary')),
    restartStatus);
}


// Settings → API: the plugin dev kit's addresses (app/plugindev.py), for an AI model or a person writing a plugin. Read-only help: nothing
// here installs or runs a plugin. The rows are written out here; scripts/test_apipage.py checks them against the app's real routes.
const DEV_KIT = [
  ['GET', '/api/plugin-dev', 'What the kit holds, the size limits and the plugin API version.'],
  ['GET', '/api/plugin-dev/guide', 'The guide, as Markdown. Start here: it is built from the code, so it matches this version.'],
  ['GET', '/api/plugin-dev/schema', 'A JSON Schema for plugin.json, the zip rules and the reserved names.'],
  ['GET', '/api/plugin-dev/examples', 'The plugins that ship with CardForge (never one that was added).'],
  ['GET', '/api/plugin-dev/examples/{id}', 'One shipped plugin’s source files. Put an id from the list above in place of {id}.'],
  ['POST', '/api/plugin-dev/validate', 'Checks a plugin .zip sent as the raw body (Content-Type: application/zip). Finds what Add plugin would refuse, plus hints.'],
  ['POST', '/api/plugin-dev/validate-files', 'The same check for files sent as JSON: {"files": {"plugin.json": "…", "plugin.py": "…"}}. For when a zip can’t be made.'],
];
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); toastOk('Copied'); return true; }
  catch {
    const t = h('textarea', {style: {position: 'fixed', top: '0', left: '0', opacity: '0'}, 'aria-hidden': 'true', tabindex: '-1'}); t.value = text;
    document.body.append(t); t.focus(); t.select();
    let ok = false; try { ok = document.execCommand('copy'); } catch {}
    t.remove();
    if (ok) toastOk('Copied'); else toast('Could not copy. Select the text and copy it yourself.');
    return ok;
  }
}
// The public copy of the plugin help (its own repo, made by scripts/export_plugin_kit.py): an AI on the web can read it, unlike this site's own addresses.
const KIT_REPO = 'https://github.com/sarrius-hub/cardforge-plugin-kit';
const KIT_RAW = 'https://raw.githubusercontent.com/sarrius-hub/cardforge-plugin-kit/main';
const KIT_SITE = 'https://sarrius-hub.github.io/cardforge-plugin-kit/';
function devKitBrief(base) {
  return `CardForge is a self-hosted web app that makes TV episode title cards and posters. It can be extended with plugins: a folder with a plugin.json and a plugin.py, sent as a .zip. You are writing one.

Everything you need is in a public repo: ${KIT_REPO}
Use these in this order:
1. GET ${KIT_RAW}/docs/guide.md  (the guide, Markdown; read it first)
2. GET ${KIT_RAW}/schema/plugin.schema.json  (JSON Schema for plugin.json and the zip rules)
3. ${KIT_REPO}/tree/main/examples/cbs  (a complete small plugin: plugin.json and plugin.py)
4. GET ${KIT_RAW}/kit.json  (the plugin API version and the size limits)
5. If you can run Python, check the plugin before you hand it back: clone the repo and run  python3 validator/check_plugin.py <plugin folder or .zip>  (add --json for a machine-readable answer). Fix every error and check again. It reads the code without running it, so it can't tell whether the plugin works.

The finished zip is added by the person in CardForge: Settings → Plugins → Add plugin.`;
}
function devKitLiveBrief(base) {
  const L = DEV_KIT.map(([m, p]) => `${m} ${base}${p}`).join('\n');
  return `CardForge is a self-hosted web app that makes TV episode title cards and posters. It can be extended with plugins: a folder with a plugin.json and a plugin.py, sent as a .zip. You are writing one.

These read-only helper addresses are for that. Nothing here installs or runs a plugin. (They are on this CardForge itself, so you can only reach them from the same network. A public copy of the guide, schema, example and checker is at ${KIT_REPO}.)

Base address: ${base}

Use them in this order:
1. GET ${base}/api/plugin-dev/guide  (the guide, Markdown; read it first)
2. GET ${base}/api/plugin-dev/schema  (JSON Schema for plugin.json and the zip rules)
3. GET ${base}/api/plugin-dev/examples, then GET ${base}/api/plugin-dev/examples/{id}  (source of the plugins that ship with CardForge)
4. Before you hand the plugin back, check it: POST ${base}/api/plugin-dev/validate-files with {"files": {"plugin.json": "...", "plugin.py": "..."}}, or POST ${base}/api/plugin-dev/validate with the .zip as the raw body (Content-Type: application/zip). The answer has ok, errors, warnings and hints. Fix the errors and check again.

All of them:
${L}

Every POST must carry the header X-CardForge: 1, and a browser must not send it from another site (a request marked Sec-Fetch-Site other than same-origin is refused). GET needs no header.
Access: with no password set, CardForge is open to anyone who can reach it. With a password set, every /api call, these included, needs a logged-in session (the cf_session cookie) unless the home-network setting is on and the request comes straight from a private or loopback address with no proxy or tunnel headers. The dev kit has no extra login of its own.

The finished zip is added by the person in CardForge: Settings → Plugins → Add plugin. The checker never imports or runs your code, so it can't tell whether the plugin works.`;
}
// The Examples popup on Settings → API: pictures of what plugins can draw and the source of a whole small plugin (kept out of the page so it stays short).
// A full-size view of one example picture, inside the app: a Back button and Esc close it, and the picture scrolls both ways.
function showPicture(src) {
  const back = document.activeElement;
  const done = () => { window.removeEventListener('keydown', key, true); layer.remove(); back?.focus?.({preventScroll: true}); };
  const key = e => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done(); } };
  const layer = h('div', {class: 'picview', role: 'dialog', 'aria-label': 'Screenshot, full size'},
    h('div', {class: 'picbar'}, h('button', {class: 'primary', onclick: done}, 'Back'), h('span', {class: 'muted small'}, 'Scroll to look around')),
    h('div', {class: 'picscroll'}, h('img', {src, alt: ''})));
  window.addEventListener('keydown', key, true);
  document.body.append(layer);
  layer.querySelector('button').focus({preventScroll: true});
}
function pluginExamplesPopup(cbsExample) {
  modal(h('div', {class: 'stack kitpop'}, h('h2', {style: {marginTop: 0}}, 'What plugins can do'),
    h('div', {class: 'kitpics'},
      h('figure', {}, h('img', {src: 'plugin-examples/plugin-card.jpg', alt: 'A title card drawn by a plugin: a still from an episode with the episode title and the season and episode number in a yellow-edged bar', loading: 'lazy', width: 960, height: 540, onerror: ev => ev.target.closest('figure')?.remove()}),
        h('figcaption', {}, 'A title card drawn by a plugin’s card layout.')),
      h('figure', {}, h('img', {src: 'plugin-examples/plugin-poster.jpg', alt: 'A season poster drawn by a plugin: yellow and black stripes with the show title and a large angled season number', loading: 'lazy', width: 600, height: 900, onerror: ev => ev.target.closest('figure')?.remove()}),
        h('figcaption', {}, 'A season poster drawn by the same plugin’s poster design.')),
      h('figure', {class: 'wide'}, h('button', {class: 'picbtn', 'aria-label': 'Enlarge the screenshot', onclick: () => showPicture('plugin-examples/plugin-poster-panel.jpg')},
          h('img', {src: 'plugin-examples/plugin-poster-panel.jpg', alt: 'The poster template editor with a plugin’s own options: colour pickers, season number font, size and angle, and a season number that can be dragged on the poster', loading: 'lazy', width: 1500, height: 997, onerror: ev => ev.target.closest('figure')?.remove()})),
        h('figcaption', {}, 'A plugin can also add its own options to the editor: colours, the season number’s font, size and angle. Select the picture to enlarge it.'))),
    cbsExample ? h('details', {class: 'kitcode'}, h('summary', {}, `See a whole plugin: CBS pictures (${cbsExample.split('\n').length} lines of Python)`),
      h('p', {class: 'muted small'}, 'This is the real plugin.py of the CBS picture source that ships with CardForge. Plugins can stay this small.'),
      h('pre', {tabindex: '0'}, cbsExample)) : null,
    h('div', {class: 'row wrap'}, h('button', {class: 'primary', onclick: closeModal}, 'Close'))));
}
async function apiPanel() {
  const cbsExample = (await api('/api/plugin-dev/examples/cbs').catch(() => null))?.files?.['plugin.py'] || '';  // the shipped CBS plugin, read from this version; left out if it can't be read
  const kit = await api('/api/plugin-dev').catch(() => null);  // the limits come from the server; without them the page just leaves that line out
  const base = location.origin, mb = n => `${Math.round(n / 1048576 * 10) / 10} MB`, lim = kit?.limits;
  const row = ([m, p, what]) => h('div', {class: 'apirow'},
    h('div', {class: 'apihead'}, h('span', {class: 'apimeth ' + m.toLowerCase()}, m), h('code', {class: 'apipath'}, p)),
    h('p', {class: 'muted small'}, what),
    h('button', {class: 'ghost small', 'aria-label': `Copy the address of ${m} ${p}`, onclick: () => copyText(base + p)}, icon('copy'), 'Copy address'));
  return h('div', {class: 'stack'}, h('div', {class: 'panel'}, h('div', {class: 'sec'}, 'Plugin kit (public)'),
    h('div', {class: 'sec setsub'}, 'Public repo'),
    h('p', {}, 'The guide, the plugin.json schema, an example plugin and a checker, in a public repo that an AI model on the web can read. Nothing here installs or runs a plugin.'),
    h('div', {class: 'row wrap'}, h('button', {class: 'primary', onclick: () => copyText(devKitBrief(base))}, icon('copy'), 'Copy for an AI')),
    h('p', {class: 'muted small'}, 'Copies a short brief with the public addresses and the order to read them in. Paste it into the chat with the model.'),
    h('div', {class: 'row wrap'}, h('button', {class: 'ghost', onclick: () => pluginExamplesPopup(cbsExample)}, 'Examples'),
      h('button', {class: 'ghost', onclick: () => window.open(KIT_REPO, '_blank', 'noopener')}, 'Open the repo'),
      h('button', {class: 'ghost', onclick: () => window.open(KIT_SITE, '_blank', 'noopener')}, 'Open the guide site')),
    h('div', {class: 'sec setsub'}, 'What a plugin can add'),
    h('ul', {class: 'kitlist'},
      h('li', {}, h('b', {}, 'A picture source. '), 'A new place episode pictures come from, such as a channel’s own site.'),
      h('li', {}, h('b', {}, 'A card layout. '), 'A special design that draws title cards its own way.'),
      h('li', {}, h('b', {}, 'A poster design. '), 'A complete poster style, drawn by the plugin.'),
      h('li', {}, h('b', {}, 'Its own screens. '), 'Extra settings or pages inside CardForge.'))),
    h('div', {class: 'panel'}, h('div', {class: 'sec'}, 'Plugin dev kit on this CardForge'),
    h('p', {}, 'These are this CardForge’s own read-only helper addresses. They match this exact version, but only answer on your network, so a model on the web can’t reach them.'),
    h('div', {class: 'sec setsub'}, 'This site’s address'),
    h('div', {class: 'row copyrow'}, h('input', {value: base, readonly: true, 'aria-label': 'This site’s address', autocapitalize: 'none', spellcheck: 'false'}),
      h('button', {class: 'ghost small iconbtn', title: 'Copy', 'aria-label': 'Copy this site’s address', onclick: () => copyText(base)}, icon('copy'))),
    h('div', {class: 'sec setsub'}, 'Addresses'),
    h('div', {class: 'apirows'}, ...DEV_KIT.map(row)),
    h('p', {class: 'muted small'}, 'The POST addresses need the header X-CardForge: 1. With a password set, all of these need a login like the rest of /api (the home-network setting in Access still applies).'
      + (lim ? ` A plugin zip may be at most ${mb(lim.zip_max_bytes)} (${mb(lim.unpacked_max_bytes)} unpacked, ${lim.entries_max} entries); the JSON check takes at most ${lim.validate_files_max} files, ${mb(lim.validate_files_max_bytes)} together.` : '')),
    h('div', {class: 'row wrap'}, h('button', {class: 'ghost', onclick: () => copyText(devKitLiveBrief(base))}, icon('copy'), 'Copy brief for this site')),
    h('p', {class: 'muted small'}, 'Copies a brief with this site’s address, for a model that can reach it.'),
    h('p', {class: 'muted small'}, 'When the plugin is finished, add its .zip in ', h('a', {class: 'textlink', href: '#/settings/plugins'}, 'Settings → Plugins'), '.')));
}
