// ============================================================== first-run setup
// A new install is set up here, one section per page (like Settings). The setup code (printed in CardForge's log) comes first.
// Each section saves when you move on, so a refresh or an interruption loses nothing; Finish only marks setup done. After an
// update CardForge never asks for setup again (setup.py): this page then just says it's finished.
const SETUP_SECTIONS = [
  {id: 'welcome', group: 'Get started', name: 'Welcome', icon: 'bolt'},
  {id: 'sonarr', group: 'Required', name: 'Sonarr › TV Shows', icon: 'link', required: true},
  {id: 'tmdb', group: 'Required', name: 'TMDB', icon: 'image', required: true},
  {id: 'media', group: 'Optional', name: 'Media server', icon: 'tv'},
  {id: 'backup', group: 'Optional', name: 'Backup', icon: 'disk'},
  {id: 'movies', group: 'Optional', name: 'Radarr › Movies', icon: 'books'},
  {id: 'mediux', group: 'Optional', name: 'Mediux Upload', icon: 'upload'},
  {id: 'fonts', group: 'Optional', name: 'Fonts', icon: 'type'},
  {id: 'notifications', group: 'Optional', name: 'Notifications', icon: 'bell'},
  {id: 'access', group: 'Optional', name: 'Access', icon: 'eye'},
  {id: 'extras', group: 'Optional', name: 'Extras', icon: 'search'},
  {id: 'plugins', group: 'Optional', name: 'Plugins', icon: 'plus'},
  {id: 'review', group: 'Finish', name: 'Review & finish', icon: 'check'},
];
const NO_SKIP = ['fonts', 'notifications', 'plugins'];
const wizStore = (k, set) => { try { if (set !== undefined) sessionStorage.setItem(k, JSON.stringify([...set])); return new Set(JSON.parse(sessionStorage.getItem(k) || '[]')); } catch { return new Set(set || []); } };

async function setupPage(sec) {
  const v = $('#view');
  document.body.classList.add('setup-mode');
  const st = await fetch('/api/setup/status', {headers: setupCode() ? {'X-Setup-Code': setupCode()} : {}}).then(r => r.json());
  if (st.complete) { S.setup = st; document.body.classList.remove('setup-mode');  // already set up: an update never asks again; anything can be changed in Settings
    return v.replaceChildren(h('div', {class: 'panel stack'}, h('h1', {}, 'Setup is finished'),
      h('p', {class: 'muted'}, 'CardForge never asks you to run setup again after an update, and your settings stay in its data folder. Change anything in Settings.'),
      h('div', {class: 'row wrap'}, h('a', {class: 'btn primary', href: '#/'}, 'Back to Shows'), h('a', {class: 'btn', href: '#/settings'}, 'Open Settings')))); }
  const warns = [st.settings_problem ? h('div', {class: 'warn'}, st.settings_problem) : null,
    st.data_persisted === false ? h('div', {class: 'warn'}, 'CardForge’s data folder isn’t a mounted volume, so its settings and templates would be lost the next time the container is updated or recreated. Mount a folder or volume at /data in your Docker setup first (see the README).') : null].filter(Boolean);
  const ids = SETUP_SECTIONS.map(x => x.id), all = sec === 'all';
  if (sec === 'plex') sec = 'media';  // the step's earlier name (when it was Plex only)
  if (!st.code_ok) sec = 'welcome';  // nothing else until the code is right
  const cur = all ? null : SETUP_SECTIONS.find(x => x.id === sec) || SETUP_SECTIONS[0];
  const s = st.code_ok ? await api('/api/settings') : null;
  const auth = st.code_ok ? await api('/api/auth/status') : {};
  const val = k => (s?.values?.[k] || ''), loc = k => s?.locations?.[k] || {};
  // the mounted folders other than TV Shows: with none, the optional folder boxes (Backup, Film posters, Movies) are replaced
  // by a line saying they are skipped, instead of boxes that can only show "can't see"
  const mounted = st.code_ok ? (await api('/api/locations/browse').catch(() => ({folders: []}))).folders.map(f => f.path) : [];
  const spare = mounted.filter(p => p !== (loc('tv').path || ''));
  const notMounted = what => h('p', {class: 'muted small'}, `${what}: no folder is mounted for this, so it is skipped. To use it, mount a folder in your Docker setup (see the README), then set it in Settings → Folders.`);
  const visited = wizStore('cf.wizVisited'), skipped = wizStore('cf.wizSkipped');
  if (cur) { visited.add(cur.id); wizStore('cf.wizVisited', visited); }
  const W = (S.wiz ||= {checks: {}});
  const done = {sonarr: !!(val('SONARR_URL') && val('SONARR_API_KEY') && loc('tv').exists), tmdb: !!val('TMDB_KEY'), media: (() => { const k = val('MEDIA_SERVER') || 'plex'; return k === 'plex' ? !!(val('PLEX_URL') && val('PLEX_TOKEN')) : !!(val(k.toUpperCase() + '_URL') && val(k.toUpperCase() + '_KEY')); })(),
    access: !!auth.enabled, backup: !!(loc('backup').set && loc('backup').exists), movies: !!(val('RADARR_URL') && val('RADARR_API_KEY')), mediux: !!(loc('mediux').set && loc('mediux').exists),
    plugins: !!W.plugAdded, welcome: st.code_ok, review: false};
  const state = x => done[x.id] ? 'done' : skipped.has(x.id) ? 'skipped' : x.required && visited.has(x.id) && x.id !== cur?.id ? 'todo' : '';
  const go = id => { location.hash = '#/setup/' + id; };
  const idx = cur ? ids.indexOf(cur.id) : -1;

  // ---- small pieces
  const text = (label, value, o = {}) => { const input = h('input', {value, placeholder: o.placeholder || '', type: o.type || 'text', autocapitalize: 'none', spellcheck: 'false', autocomplete: 'off', 'aria-label': label}); return {input, el: h('label', {}, label, input)}; };
  const testBlock = (svc, getBody, o = {}) => {
    const out = h('div', {class: 'small wiztest'});
    const show = r => { out.className = 'small wiztest ' + (r.ok ? 'ok' : 'bad'); out.setAttribute('role', r.ok ? 'status' : 'alert'); out.textContent = (r.ok ? '✓ ' : '✗ ') + r.message; };
    const run = async btn => { const stop = btn ? busy(btn, 'Testing…') : null;
      try { const r = await api('/api/setup/test/' + svc, {method: 'POST', json: getBody()}); W.checks[svc] = r; show(r); o.onResult?.(r); return r; }
      catch (e) { const r = {ok: false, message: e.message}; W.checks[svc] = r; show(r); return r; } finally { stop?.(); } };
    const btn = h('button', {onclick: e => run(e.currentTarget)}, icon('link'), 'Test connection');
    if (W.checks[svc]) show(W.checks[svc]);
    return {el: h('div', {class: 'stack'}, h('div', {class: 'row wrap'}, btn), out), run, clear: () => { out.className = 'small wiztest'; out.textContent = ''; out.removeAttribute('role'); delete W.checks[svc]; }};
  };
  const folderBlock = (label, info, o = {}) => {
    const input = h('input', {class: 'locinput', value: info.path || '', placeholder: o.placeholder || 'Not set', autocapitalize: 'none', spellcheck: 'false', 'aria-label': label});
    const stateEl = h('span', {class: 'small'});
    const check = async () => { const p = input.value.trim();
      if (!p) { stateEl.className = 'small muted'; stateEl.textContent = o.required ? 'Choose a folder' : 'Not used'; return {ok: !o.required, empty: true}; }
      try { const r = await api('/api/setup/test/folder', {method: 'POST', json: {path: p}}); stateEl.className = 'small wiztest ' + (r.ok ? 'ok' : 'bad'); stateEl.textContent = (r.ok ? '✓ ' : '✗ ') + r.message + (!r.ok && !o.required ? ' This folder is optional: press Clear, then Skip or Next, to leave it out.' : ''); return r; }
      catch (e) { stateEl.className = 'small bad'; stateEl.textContent = e.message; return {ok: false}; } };
    input.addEventListener('change', check); if (info.path) check();
    const clear = h('button', {class: 'ghost small', hidden: !!o.required, onclick: () => { input.value = ''; check(); }}, 'Clear');
    return {input, check, el: h('div', {class: 'locbox'}, h('div', {class: 'row locrow'}, input, h('button', {onclick: () => chooseFolder(input.value.trim(), p => { input.value = p; check(); })}, icon('folder'), 'Choose…')),
      h('div', {class: 'row locstate'}, stateEl, h('span', {class: 'grow'}), clear), o.help ? h('p', {class: 'muted small'}, o.help) : null)};
  };
  const putSettings = body => api('/api/settings', {method: 'PUT', json: body});
  const putFolders = body => api('/api/locations', {method: 'PUT', json: body});

  // ---- the sections: each gives its page, whether Next may be used, and what's saved on Next
  const sections = {};
  const codeBox = text('Setup code', setupCode(), {placeholder: 'Setup code'}); codeBox.input.autocapitalize = 'characters';
  sections.welcome = () => ({canNext: () => st.code_ok, el: h('div', {class: 'stack'}, ...warns,
    h('p', {}, 'CardForge makes title cards and posters for your Plex, Jellyfin or Emby library. This takes a few minutes: connect Sonarr and TMDB, tell it where your TV shows are, and add the extras you want. Everything can be changed later in Settings.'),
    h('div', {class: 'muted small'}, 'Have ready: Sonarr’s address and API key, a TMDB API key, and your TV Shows folder mounted into this container.'),
    st.code_ok ? h('p', {class: 'ok'}, '✓ Setup code accepted.')
      : h('div', {class: 'stack'}, h('p', {class: 'muted'}, 'First, enter the setup code CardForge printed in its log when it started (in Docker, open the container’s log and look for “CardForge setup code”). It keeps strangers on your network from changing your setup.'),
        h('div', {class: 'form'}, codeBox.el),
        h('div', {class: 'row wrap'}, h('button', {class: 'primary', onclick: async e => { const stop = busy(e.currentTarget, 'Checking…');
          try { await api('/api/setup/verify', {method: 'POST', json: {code: codeBox.input.value.trim()}}); try { sessionStorage.setItem('cf.setupCode', codeBox.input.value.trim()); } catch {} setupPage('welcome'); }
          catch (er) { stop(); toastError(er.message); } }}, 'Continue'))))});

  sections.sonarr = () => {
    const url = text('Sonarr address', val('SONARR_URL'), {placeholder: 'http://your-server:8989'}), key = text('Sonarr API key', val('SONARR_API_KEY'));
    const roots = h('div', {class: 'row wrap'}), sonarrPath = text('The same folder, as Sonarr names it', s.values.SONARR_PATH_MAP ? s.values.SONARR_PATH_MAP.split(';')[0].split('=')[0] : '', {placeholder: 'Only if Sonarr names it differently, e.g. D:\\TV Shows'});
    const tv = folderBlock('TV Shows folder', loc('tv'), {required: true, placeholder: '/tv', help: 'Where your TV episodes are, as CardForge sees them. In Docker this is a folder you mounted, for example /tv. Each card and poster is also saved here, beside its video.'});
    const t = testBlock('sonarr', () => ({url: url.input.value, key: key.input.value}), {onResult: r => { roots.replaceChildren(...(r.ok ? (r.root_folders || []).map(f => h('button', {class: 'suggest', title: 'Click to fill in the box above', onclick: () => { sonarrPath.input.value = f; }}, icon('plus'), 'Use Sonarr’s folder: ' + f)) : [])); }});
    if (W.checks.sonarr?.ok) roots.replaceChildren(...(W.checks.sonarr.root_folders || []).map(f => h('button', {class: 'suggest', title: 'Click to fill in the box above', onclick: () => { sonarrPath.input.value = f; }}, icon('plus'), 'Use Sonarr’s folder: ' + f)));
    return {canNext: async () => {
        const r = await t.run(); if (!r.ok) { toastError('Sonarr has to connect first: use Test connection.'); return false; }
        const f = await tv.check();
        if (!f.ok) { toastError('TV Shows folder: ' + (f.message || 'choose a folder CardForge can see.')); tv.input.scrollIntoView({block: 'center', behavior: 'smooth'}); tv.input.focus({preventScroll: true}); return false; }
        return true; },
      save: async () => { await putSettings({SONARR_URL: url.input.value.trim(), SONARR_API_KEY: key.input.value.trim()}); await putFolders({tv: tv.input.value.trim(), ...(sonarrPath.input.value.trim() ? {sonarr: sonarrPath.input.value.trim()} : {})}); },
      el: h('div', {class: 'stack'}, h('p', {class: 'muted'}, 'CardForge reads your shows and episodes from Sonarr. Find the API key in Sonarr → Settings → General.'), h('div', {class: 'form'}, url.el, key.el), t.el,
        h('div', {class: 'sec setsub'}, 'TV Shows folder'), tv.el, h('div', {class: 'form'}, sonarrPath.el), roots,
        h('p', {class: 'muted small'}, 'Sonarr and CardForge can see the same folder under different names (Sonarr on Windows as D:\\TV Shows, CardForge in Docker as /tv). Pick Sonarr’s name for it above, or leave it empty when both use the same path.'))};
  };
  sections.tmdb = () => { const key = text('TMDB API key or read access token', val('TMDB_KEY')); const t = testBlock('tmdb', () => ({key: key.input.value}));
    return {canNext: async () => { const r = await t.run(); if (!r.ok) toastError('TMDB has to accept the key first: use Test connection.'); return r.ok; },
      save: () => putSettings({TMDB_KEY: key.input.value.trim()}),
      el: h('div', {class: 'stack'}, h('p', {class: 'muted'}, 'TMDB supplies episode pictures, posters and logos. It’s free: make an account at themoviedb.org, then Settings → API.'), h('div', {class: 'form'}, key.el), t.el)}; };
  // one media server at a time: a choice of Plex, Jellyfin or Emby, then that server's address and key with Test connection right under them
  sections.media = () => {
    const KINDS = MEDIA_KINDS;
    const keys = {plex: ['PLEX_URL', 'PLEX_TOKEN'], jellyfin: ['JELLYFIN_URL', 'JELLYFIN_KEY'], emby: ['EMBY_URL', 'EMBY_KEY']};
    const ex = {plex: 'http://your-server:32400', jellyfin: 'http://your-server:8096', emby: 'http://your-server:8096'};
    let kind = keys[val('MEDIA_SERVER')] ? val('MEDIA_SERVER') : 'plex';
    const box = {}; for (const x of KINDS) box[x.k] = [text(x.name + ' address', val(keys[x.k][0]), {placeholder: ex[x.k]}), text(x.k === 'plex' ? 'Plex token' : x.name + ' API key', val(keys[x.k][1]))];
    const t = testBlock('media', () => ({kind, url: box[kind][0].input.value, key: box[kind][1].input.value}));
    const fields = h('div', {class: 'form'}), help = h('div', {class: 'stack'});
    const helpFor = {
      plex: [h('div', {class: 'sec setsub'}, 'How to find your Plex token'),
        h('ol', {class: 'muted small'}, h('li', {}, 'Sign in to Plex in a web browser (Plex Web) and open any movie or episode in your library.'),
          h('li', {}, 'Click the “…” button, then Get Info, then View XML (at the bottom of the box).'),
          h('li', {}, 'A new tab opens. Click its address bar and scroll to the end: the token is the text after ', h('code', {}, 'X-Plex-Token='), ' (about 20 letters and numbers).'),
          h('li', {}, 'Copy just that text into the Plex token box above.')),
        h('p', {class: 'muted small'}, 'Keep the token private: anyone who has it can use your Plex server. The address is your server’s, for example http://192.168.1.10:32400.')],
      jellyfin: [h('div', {class: 'sec setsub'}, 'Where do I find this?'),
        h('p', {class: 'muted small'}, 'In Jellyfin, signed in as an administrator: Dashboard → Advanced → API Keys → New API Key. Give it a name such as CardForge, then copy the key from the list. An administrator’s key is needed to send posters.'),
        h('p', {class: 'muted small'}, 'The address is the server’s network address, for example http://192.168.1.10:8096. Inside Docker, localhost is CardForge itself.')],
      emby: [h('div', {class: 'sec setsub'}, 'Where do I find this?'),
        h('p', {class: 'muted small'}, 'In Emby, signed in as an administrator: Emby Server → Advanced → Api Keys → New Api Key. Give it a name such as CardForge, then copy the key from the list. An administrator’s key is needed to send posters.'),
        h('p', {class: 'muted small'}, 'The address is the server’s network address, for example http://192.168.1.10:8096. Inside Docker, localhost is CardForge itself.')]};
    const draw = first => { fields.replaceChildren(box[kind][0].el, box[kind][1].el); help.replaceChildren(...helpFor[kind]); if (!first) t.clear(); };
    const choice = mediaChoice(kind, k => { kind = k; draw(); });
    draw(true);
    const filled = () => !!(box[kind][0].input.value.trim() || box[kind][1].input.value.trim());
    return {optional: true, canNext: async () => { if (!filled()) return true; const r = await t.run(); if (!r.ok) toastError(`${KINDS.find(x => x.k === kind).name} didn’t connect. Fix it or clear both boxes.`); return r.ok; },
      save: () => putSettings({...(filled() || kind === 'plex' ? {MEDIA_SERVER: kind} : {}), [keys[kind][0]]: box[kind][0].input.value.trim(), [keys[kind][1]]: box[kind][1].input.value.trim()}),
      el: h('div', {class: 'stack'}, h('p', {class: 'muted'}, 'After cards are saved, CardForge can ask your media server to refresh that season so the new cards show straight away, and send posters to it. Choose the one you use (one at a time), or skip this.'),
        choice, fields, t.el, help)}; };
  sections.backup = () => {
    const has = k => loc(k).exists;
    if (!spare.length && !has('backup') && !has('movies_backup') && !has('collections_backup'))
      return {optional: true, canNext: () => true, save: () => {}, el: h('div', {class: 'stack'}, h('p', {class: 'muted'}, 'A copy of every card and poster in a folder per show, so nothing is lost if a Plex library is rebuilt. Movie and collection posters can be copied too.'), notMounted('TV Shows backup, Movies backup and Collections backup'))};
    const f = folderBlock('TV Shows backup folder', has('backup') ? loc('backup') : {}, {placeholder: '/covers'});
    const mb = folderBlock('Movies backup folder', has('movies_backup') ? loc('movies_backup') : {}, {placeholder: '/film', help: 'A copy of every movie poster, kept apart from the movies themselves.'});
    const cb = folderBlock('Collections backup folder', has('collections_backup') ? loc('collections_backup') : {}, {placeholder: '/film', help: 'A copy of every collection poster. It can be the same folder as Movies backup.'});
    return {optional: true, canNext: async () => (await f.check()).ok && (await mb.check()).ok && (await cb.check()).ok,
      save: () => putFolders({backup: f.input.value.trim(), movies_backup: mb.input.value.trim(), collections_backup: cb.input.value.trim()}),
      el: h('div', {class: 'stack'}, h('p', {class: 'muted'}, 'A copy of every card and poster in a folder per show (Cards, Posters, Stills, with its Template and Fonts), so nothing is lost if a Plex library is rebuilt. Leave a folder empty for no copy.'), f.el,
        h('div', {class: 'sec setsub'}, 'Movies and collections'), mb.el, cb.el)}; };
  sections.movies = () => { const url = text('Radarr address', val('RADARR_URL'), {placeholder: 'http://your-server:7878'}), key = text('Radarr API key', val('RADARR_API_KEY'));
    const noMovies = !spare.length && !loc('movies').exists;
    const movies = folderBlock('Movies folder', loc('movies').exists ? loc('movies') : {}, {placeholder: '/movies', help: 'Where your movies are, as CardForge sees them. Each movie poster is also saved beside its movie.'});
    const t = testBlock('radarr', () => ({url: url.input.value, key: key.input.value}));
    return {optional: true, canNext: async () => { if (url.input.value.trim() || key.input.value.trim()) { const r = await t.run(); if (!r.ok) { toastError('Radarr has to connect, or clear its boxes to skip it.'); return false; } }
        return noMovies || (await movies.check()).ok; },
      save: async () => { await putSettings({RADARR_URL: url.input.value.trim(), RADARR_API_KEY: key.input.value.trim()}); if (!noMovies) await putFolders({movies: movies.input.value.trim()}); },
      el: h('div', {class: 'stack'}, h('p', {class: 'muted'}, 'For movie and collection posters. Radarr supplies your movies and collections. Leave this empty to skip.'), h('div', {class: 'form'}, url.el, key.el), t.el, noMovies ? notMounted('Movies folder') : movies.el)}; };
  sections.mediux = () => { const f = folderBlock('Mediux Upload folder', loc('mediux').exists ? loc('mediux') : {}, {placeholder: '/mediux'});
    return {optional: true, canNext: async () => (await f.check()).ok, save: () => putFolders({mediux: f.input.value.trim()}),
      el: h('div', {class: 'stack'}, h('p', {class: 'muted'}, 'A copy of every card and poster ready to upload to Mediux. Leave it empty to skip.'), f.el)}; };
  sections.fonts = () => ({optional: true, canNext: () => true,
    el: h('div', {class: 'stack'}, h('p', {class: 'muted'}, 'CardForge comes with a few free fonts. Cards made from your own Photoshop templates use the fonts those templates name: upload them here, or later in Settings → Fonts.'),
      h('div', {class: 'row wrap'}, h('button', {onclick: uploadFonts}, icon('upload'), 'Upload fonts')))});
  sections.notifications = () => ({optional: true, canNext: () => true, el: h('div', {class: 'stack'},
    h('p', {class: 'muted'}, 'CardForge can tell you when Sonarr imports a new episode, and message your phone when a card is ready. Both are set up later in Settings → Notifications:'),
    h('ul', {class: 'muted small'}, h('li', {}, 'In Sonarr, add a Webhook (Settings → Connect) pointing at CardForge, using the address shown in Settings → Connections.'), h('li', {}, 'Phone alerts need CardForge opened over HTTPS and added to your Home Screen.')))});
  sections.access = () => { const p1 = text('Password (at least 8 characters)', '', {type: 'password'}), p2 = text('Repeat it', '', {type: 'password'});
    return {optional: true, canNext: () => { if (!p1.input.value && !p2.input.value) return true; if (p1.input.value !== p2.input.value) { toastError('The two passwords don’t match.'); return false; } if (p1.input.value.length < 8) { toastError('Use at least 8 characters.'); return false; } return true; },
      save: async () => { if (p1.input.value) await api('/api/auth/password', {method: 'PUT', json: {password: p1.input.value}}); },
      el: h('div', {class: 'stack'}, h('p', {class: 'muted'}, auth.enabled ? 'A password is already set. Change it later in Settings → Access.' : 'Anyone who can reach CardForge can use it and change its settings. A password is recommended if it can be reached beyond your own devices. Leave it empty to skip.'),
        auth.enabled ? null : h('div', {class: 'form'}, p1.el, p2.el))}; };
  sections.extras = () => { const wf = text('WhatFontIs API key', val('WHATFONTIS_API_KEY')), fa = text('fanart.tv personal API key', val('FANART_API_KEY'));
    return {optional: true, canNext: () => true, save: () => putSettings({WHATFONTIS_API_KEY: wf.input.value.trim(), FANART_API_KEY: fa.input.value.trim()}),
      el: h('div', {class: 'stack'}, h('p', {class: 'muted'}, 'Optional services. Leave a key empty to skip that service.'),
        h('div', {class: 'sec setsub'}, 'WhatFontIs'), h('p', {class: 'muted small'}, 'Identifies a font from a picture of a title (Find font).'), h('div', {class: 'form one'}, wf.el),
        h('div', {class: 'sec setsub'}, 'fanart.tv'), h('p', {class: 'muted small'}, 'Supplies clear logos when TMDB has none.'), h('div', {class: 'form one'}, fa.el))}; };
  // Plugins: choose several .zip files and add them one after another, with the same route and checks as Settings → Plugins.
  // Each arrives switched off; nothing here switches one on. The warning is asked each time files are chosen.
  sections.plugins = () => {
    const results = h('div', {class: 'stack', 'aria-live': 'polite'});
    const note = h('p', {class: 'muted small'});
    const say = (ok, text) => results.append(h('div', {class: 'small wiztest ' + (ok ? 'ok' : 'bad'), role: ok ? 'status' : 'alert'}, (ok ? '✓ ' : '✗ ') + text));
    const addBtn = h('button', {class: 'primary', onclick: async () => {
      if (!await ask('Add plugins\n\nA plugin is Python code. It runs with the same access as CardForge, so it can read and change everything CardForge can. Only add plugins you made or trust.\n\nChoose one or more plugin .zip files (up to 20 MB each). Each is checked first, and nothing is saved from one that is refused. They are added switched off, and do nothing until you switch them on in Settings → Plugins and restart CardForge.', {ok: 'Choose zips'})) return;
      const files = await pickFile('.zip,application/zip', true); if (!files.length) return;
      const stop = busy(addBtn, 'Adding…'); results.replaceChildren(); note.textContent = ''; let added = 0;
      for (const f of files) {  // one after another; a refused file never stops the rest
        try { const r = await api('/api/plugins/install', {method: 'POST', body: f, headers: {'Content-Type': 'application/zip'}}); added++; W.plugAdded = (W.plugAdded || 0) + 1;
          say(true, `${f.name}: added ${r.name || r.id}. It is switched off.`); }
        catch (e) { say(false, `${f.name}: not added. ${e.message}`); }
      }
      stop();
      if (added) note.textContent = `${added === 1 ? '1 plugin' : added + ' plugins'} added, all switched off. To use one, open Settings → Plugins after setup, look it over and switch it on, then restart CardForge.`;
    }}, icon('upload'), 'Choose plugin zips');
    return {optional: true, canNext: () => true,
      el: h('div', {class: 'stack'}, h('p', {class: 'muted'}, 'Plugins add things CardForge doesn’t do on its own, such as extra image sources. You can add several at once. Skip this if you have none; you can add them later in Settings → Plugins.'),
        h('p', {class: 'muted small'}, 'Added plugins stay switched off. You switch each one on yourself in Settings → Plugins, then restart CardForge.'),
        h('div', {class: 'row wrap'}, addBtn), results, note)}; };
  sections.review = () => {
    const row = (name, ok, note) => h('div', {class: 'mxrow'}, h('span', {class: 'grow'}, h('span', {class: 'foldername'}, name), note ? h('span', {class: 'muted small folderpath'}, note) : null), h('span', {class: 'small ' + (ok ? 'ok' : 'muted')}, ok ? '✓ Set up' : 'Skipped'));
    const missing = [!done.sonarr && 'Sonarr and the TV Shows folder', !done.tmdb && 'a TMDB key'].filter(Boolean);
    const fin = h('button', {class: 'primary', disabled: !!missing.length, onclick: async e => { const stop = busy(e.currentTarget, 'Finishing…');
      try { await api('/api/setup/finalize', {method: 'POST'}); try { sessionStorage.removeItem('cf.setupCode'); sessionStorage.removeItem('cf.wizVisited'); sessionStorage.removeItem('cf.wizSkipped'); } catch {}
        S.setup = {complete: true}; S.auth = null; S.wiz = null; document.body.classList.remove('setup-mode'); toastOk('Setup finished. CardForge is reading your shows from Sonarr.', 6000); location.hash = '#/'; tourOffer(); }
      catch (er) { stop(); toastError(er.message); } }}, icon('check'), 'Finish setup');
    return {final: true, el: h('div', {class: 'stack'}, ...warns,
      missing.length ? h('div', {class: 'warn'}, 'Still needed before you can finish: ' + missing.join(' and ') + '. Go back to those sections.') : h('p', {}, 'That’s everything CardForge needs. You can change any of it later in Settings.'),
      h('div', {class: 'mxlist'}, row('Sonarr › TV Shows', done.sonarr), row('TMDB', done.tmdb), row('Media server', done.media, ({plex: 'Plex', jellyfin: 'Jellyfin', emby: 'Emby'})[val('MEDIA_SERVER') || 'plex']), row('TV Shows backup', done.backup, loc('backup').path), row('Password', done.access),
        row('Radarr › Movies', done.movies), row('Mediux Upload', done.mediux, loc('mediux').path), row('Plugins', done.plugins, done.plugins ? 'Added, switched off' : '')),
      h('div', {class: 'row wrap'}, fin))};
  };

  // ---- the page: the sections on the left (a list on a phone), the open one on the right
  const nav = h('nav', {class: 'setnav', 'aria-label': 'Setup sections'}); let list = null, lastGroup = '';
  for (const x of SETUP_SECTIONS) {
    if (x.group !== lastGroup) { nav.append(h('div', {class: 'setnav-h'}, x.group), list = h('div', {class: 'setnav-list'})); lastGroup = x.group; }
    const sx = state(x);
    list.append(h('a', {href: '#/setup/' + x.id, class: (x === cur ? 'on ' : '') + 'wiz-' + sx, 'aria-current': x === cur ? 'page' : null, 'aria-disabled': !st.code_ok && x.id !== 'welcome' ? 'true' : null},
      h('span', {class: 'setnav-ic'}, icon(sx === 'done' ? 'check' : x.icon)),
      h('span', {class: 'setnav-t'}, h('span', {class: 'setnav-name'}, x.name), h('span', {class: 'setnav-note' + (sx === 'todo' ? ' alert' : '')}, sx === 'done' ? 'Done' : sx === 'skipped' ? 'Skipped' : sx === 'todo' ? 'Needs attention' : x.required ? 'Required' : '')),
      h('span', {class: 'setnav-go'}, icon('next'))));
  }
  const main = h('section', {class: 'setmain', 'aria-label': cur?.name || 'Setup sections'});
  if (cur) {
    const body = sections[cur.id](); if (NO_SKIP.includes(cur.id)) body.noSkip = true;  // nothing to save or check on these, so Skip would do what Next does
    const last = idx === ids.length - 1;
    const next = h('button', {class: 'primary', onclick: async e => { const stop = busy(e.currentTarget, 'Saving…');
      try { if (body.canNext && !(await body.canNext())) { stop(); return; } if (body.save) await body.save(); skipped.delete(cur.id); wizStore('cf.wizSkipped', skipped); go(ids[idx + 1]); }
      catch (er) { stop(); toastError(er.message); } }}, 'Next', icon('next'));
    const skip = h('button', {class: 'ghost', onclick: () => { skipped.add(cur.id); wizStore('cf.wizSkipped', skipped); go(ids[idx + 1]); }}, 'Skip');
    main.append(h('a', {class: 'back setback', href: '#/setup/all'}, icon('back'), 'Sections'), h('p', {class: 'muted small'}, `Step ${idx + 1} of ${ids.length}`), sectionHeading(cur.name + (body.optional ? ' (optional)' : '')),
      h('div', {class: 'panel'}, h('div', {class: 'sec'}, cur.name + (body.optional ? ' (optional)' : '')), body.el),
      body.final ? h('div', {class: 'row wrap wiz-foot'}, h('button', {class: 'ghost', onclick: () => go(ids[idx - 1])}, icon('back'), 'Back'))
        : h('div', {class: 'row wrap wiz-foot'}, idx > 0 ? h('button', {class: 'ghost', onclick: () => go(ids[idx - 1])}, icon('back'), 'Back') : null, h('span', {class: 'grow'}), body.optional && !body.noSkip ? skip : null, st.code_ok || cur.id !== 'welcome' ? next : null));
  }
  if (!cur) main.append(h('p', {class: 'muted'}, 'Choose a section on the left, or start with Welcome.'));
  v.replaceChildren(h('div', {class: 'setpage' + (all ? ' home' : '')}, h('h1', {class: 'seth1'}, 'Set up CardForge'), nav, main));
  if (S.wizSec !== sec) window.scrollTo(0, 0); S.wizSec = sec;
}

// ============================================================== login (only when a password is set: Settings → Access)
async function loginPage() {
  const v = $('#view');
  const pw = h('input', {type: 'password', placeholder: 'Password', autocomplete: 'current-password', 'aria-label': 'Password'});
  const go = async btn => { const stop = busy(btn, 'Logging in…');
    try { await api('/api/auth/login', {method: 'POST', json: {password: pw.value}}); S.auth = {enabled: true, logged_in: true}; const to = S.returnTo || '#/'; S.returnTo = ''; location.hash = to === '#/login' ? '#/' : to; }
    catch (e) { stop(); toastError(e.message); pw.select(); } };
  const btn = h('button', {class: 'primary', onclick: e => go(e.currentTarget)}, 'Log in');
  pw.addEventListener('keydown', e => { if (e.key === 'Enter') go(btn); });
  v.replaceChildren(h('div', {class: 'panel stack loginbox'}, h('h1', {}, 'CardForge'), h('p', {class: 'muted'}, 'Enter the password to continue.'), h('div', {class: 'form'}, h('label', {}, 'Password', pw)), h('div', {class: 'row wrap'}, btn)));
  pw.focus();
}

// Settings → Access: the optional password (set, change, remove, log out)
function accessPanel(auth) {
  const cur = h('input', {type: 'password', autocomplete: 'current-password', 'aria-label': 'Current password'}), n1 = h('input', {type: 'password', autocomplete: 'new-password', 'aria-label': 'New password'}), n2 = h('input', {type: 'password', autocomplete: 'new-password', 'aria-label': 'Repeat the new password'});
  const redraw = async () => { S.auth = null; await settingsPage('access'); };
  const set = async btn => { if (n1.value !== n2.value) return toastError('The two passwords don’t match.');
    const stop = busy(btn, 'Saving…'); try { await api('/api/auth/password', {method: 'PUT', json: {password: n1.value, current: cur.value}}); toast(auth.enabled ? 'Password changed.' : 'Password set. CardForge now asks for it.'); redraw(); } catch (e) { stop(); toastError(e.message); } };
  const remove = async () => { if (!await ask('Remove the password? CardForge will be open to anyone who can reach it.', {ok: 'Remove', danger: true})) return;
    try { await api('/api/auth/password', {method: 'DELETE', json: {current: cur.value}}); toastOk('Password removed.'); redraw(); } catch (e) { toastError(e.message); } };
  const homeSw = h('input', {type: 'checkbox', class: 'switch', role: 'switch', checked: !!auth.home_network, 'aria-label': 'No password on my home network',
    onchange: async () => { const on = homeSw.checked; homeSw.disabled = true;
      try { await api('/api/auth/home', {method: 'PUT', json: {on}}); toastOk(on ? 'On: devices on your home network no longer need the password.' : 'Off: every device needs the password.'); redraw(); }
      catch (e) { homeSw.checked = !on; homeSw.disabled = false; toastError(e.message); } }});
  const homeBox = auth.enabled ? h('div', {class: 'swlist'}, h('label', {class: 'swrow'}, h('span', {class: 'ticktext'}, 'No password on my home network',
    h('small', {class: 'muted'}, 'Devices on your own network get in without it. Anything coming in from the internet, such as through a tunnel or proxy, still needs it.' + (auth.home_network ? (auth.at_home ? ' This device is being treated as at home.' : ' This device is being treated as outside, so it needs the password.') : ''))), homeSw)) : null;
  return h('div', {class: 'panel'}, h('div', {class: 'sec'}, 'Access'),
    h('p', {class: 'muted small'}, auth.enabled ? 'CardForge asks for a password before it shows anything. Forgot it? Start the container once with RESET_PASSWORD=1 to remove it.'
      : 'No password is set, so anyone who can reach CardForge can use it and change its settings. A password is recommended if it can be reached beyond your own devices.'),
    h('div', {class: 'form'}, auth.enabled ? h('label', {}, 'Current password', cur) : null, h('label', {}, auth.enabled ? 'New password' : 'Password (at least 8 characters)', n1), h('label', {}, 'Repeat it', n2)),
    h('div', {class: 'row wrap'}, h('button', {class: 'primary', onclick: e => set(e.currentTarget)}, auth.enabled ? 'Change password' : 'Set password'),
      auth.enabled ? h('button', {class: 'ghost', onclick: remove}, 'Remove password') : null,
      auth.enabled ? h('button', {class: 'ghost', onclick: async () => { await api('/api/auth/logout', {method: 'POST'}); S.auth = {enabled: true, logged_in: false}; location.hash = '#/login'; }}, 'Log out') : null),
    homeBox);
}
