// ============================================================== plugins
// Front end for plugins (app/plugins.py on the server). A plugin's script files load at page start, before the first page opens
// (boot.js waits for loadPlugins(), at most about 2 seconds), and call CFPlugins.register(id, spec) while they load.
//
//   CFPlugins.register('apple-tv', {
//     settingsSection: {id: 'main', title: 'Apple TV', icon: 'link', note: 'short line', body: () => element or Promise<element>},
//     designTab:       {id: 'main', title: 'Apple TV', render: () => element or Promise<element>},
//   });
//
// Either part is optional. The core wraps every contributed title with pluginTag() ("Plugin: <name>") so it is always clear what
// comes from a plugin. A section is reached at #/settings/x_<plugin>_<id>, a design tab at #/design/x_<plugin>_<id>
// (hyphens become underscores). An error inside a plugin's script or body is shown on its own page and never breaks CardForge.
// CFPlugins.list() gives the server's rows (id, name, version, enabled, failed, error, provides, scripts, styles, used_by) plus
// loadError (what went wrong loading its files, '' if nothing); an ADDED plugin's row (where: 'added') also says status (off, restart, running, safe,
// unreviewed, changed, failed), wanted (its switch), fingerprint, permissions and hints: only a plugin that is running has its files loaded.
// CFPlugins.tag(name) is pluginTag(name).
// CFPlugins.sources() gives what is known of the image sources of the plugins that are on; await CFPlugins.loadSources() when they are needed (GET /api/plugins/sources: id, name, plugin, plugin_name, order,
// networks, titles, fields, url_field, tip, links); the show page builds its paste-a-link panel from their url_field, and
// CFPlugins.sourceTag(id) is the "Plugin: <name>" tag for a picture from such a source (null for any other source).
// Front-end files load when the page opens: after a plugin is switched on or off the page needs a reload.
//
// Special card layouts and complete poster designs (the server side is api.card_profile / api.poster_kind). A plugin that has them may also give:
//   posterDesign(ctx)       -> {note: 'one line under the poster', body: () => [elements], when?: () => bool}   the Design tab of a poster template
//                              whose kind this plugin provides (a complete design). The core adds a heading with the "Plugin: <name>" tag and puts the
//                              tag on every heading (.sec) inside the body; Art, Title and Gradient & label say "Not available with the <name> layout (plugin)".
//   posterTemplateTab(ctx)  -> element or [elements]   what the Template tab of a poster shows besides the template list, when the poster's design is
//                              this plugin's complete design (for example a version or a colour for this one poster).
//   posterHandles           -> {<name a draw reported in boxes>: {title: 'Drag to move X', start(ctx) -> [x, y], move(ctx, x, y)}}   parts of the poster the
//                              editor lets him drag. x and y are poster pixels (1000 x 1500); start gives where the part is now, move is given where
//                              the pointer put it (kept inside the poster) and changes the design; the core redraws the poster.
//   cardEditor(r)           -> {noLayers: true}   for a card template (r is the recipe) this plugin draws: the card editor leaves out Layers and says so.
// ctx = {d (the poster's design), changed(ms), drawTab(), colourIn, slider(label, obj, key, min, max, step, unit), fonts (getter), fontWithShow, toast, h,
// api, isTpl, key, poster (the poster's data), fontSel(obj), colour(label, obj, key), tick(label, obj, key, redraw), choice(obj, key, [[value, label]], label), textIn(label, obj, key, hint)}.
function pluginTag(name) { return h('span', {class: 'plugtag', title: 'Added by the plugin ' + name}, 'Plugin: ' + name); }

window.CFPlugins = (() => {
  const specs = new Map();      // plugin id -> spec given to register
  let rows = [];                // the server's list, from the last loadPlugins()
  let srcs = [];                // the image sources of plugins that are on (GET /api/plugins/sources)
  let srcsDone = false, srcsAsk = null;
  const loadErrors = new Map(); // plugin id -> text
  const nameOf = id => rows.find(r => r.id === id)?.name || id;
  const live = id => { const r = rows.find(x => x.id === id); return !!r && r.enabled && !r.failed; };  // on and working
  let uses = null, usesNow = null;  // GET /api/templates/plugins: which card and poster templates need a plugin; kept until a template changes
  const key = (pid, sid) => 'x_' + String(pid).replace(/-/g, '_') + '_' + String(sid || 'main').replace(/\W/g, '_');
  const safe = (pid, what, fn) => async () => {
    try { return await fn(); }
    catch (e) { return h('div', {class: 'panel'}, h('p', {class: 'warntext'}, `${nameOf(pid)} could not show its ${what}: ${e.message || e}`)); } };
  return {
    register(id, spec) { if (id && spec && typeof spec === 'object') specs.set(String(id), spec); },
    list() { return rows.map(r => ({...r, loadError: loadErrors.get(r.id) || ''})); },
    tag: pluginTag,
    sources() { return srcs.slice(); },
    sourcesLoaded() { return srcsDone; },
    // The image sources, asked for once and shared: the show page awaits this when its paste panel or picture list opens, so it never depends
    // on how long the page start waited for loadPlugins(). Never rejects; after a failure the next call asks again.
    loadSources() {
      if (srcsDone) return Promise.resolve(srcs.slice());
      srcsAsk = srcsAsk || api('/api/plugins/sources').then(l => { if (Array.isArray(l)) { srcs = l; srcsDone = true; } srcsAsk = null; return srcs.slice(); }, () => { srcsAsk = null; return srcs.slice(); });
      return srcsAsk;
    },
    // the plugin's spec, only while it is on and working (null otherwise): where the editors look for the extension points above
    spec(pid) { return live(pid) ? specs.get(String(pid)) || null : null; },
    name: nameOf,
    // which templates need a plugin: {cards: {name: {id, name, state: 'on' | 'off' | 'missing', layers, font_check}}, posters: {...}}; never rejects
    templateUse(fresh) {
      if (fresh || !uses) uses = api('/api/templates/plugins').then(u => (usesNow = {cards: u?.cards || {}, posters: u?.posters || {}}), () => ({cards: {}, posters: {}}));
      return uses; },
    useNow(kind, name) { return usesNow?.[kind]?.[name] || null; },  // the last answer of templateUse(), at once (null before it came)
    // the "Uses the <name> plugin" line of a template (info: one entry of templateUse(), or a row's own `plugin` field); a plugin that is off or
    // missing gives the warning form with a link to Settings -> Plugins. null for a plain template
    // link: false inside a button (a list row), where a link can't be tapped: the row's menu has the way to Settings -> Plugins instead
    badge(info, link = true) {
      if (!info) return null;
      if (info.state === 'on') return h('span', {class: 'plugbadge', title: 'This template is drawn by the plugin ' + info.name}, 'Uses the ' + info.name + ' plugin');
      return h('span', {class: 'plugbadge bad'}, 'Needs the ' + info.name + ' plugin (' + (info.state === 'off' ? (info.not_loaded ? 'not loaded' : 'off') : 'not installed') + ')', link ? [' ', h('a', {href: '#/settings/plugins'}, 'Open Plugins')] : null); },
    // the core's own tag on every heading a plugin's panel drew (a heading is any element with class "sec")
    tagHeadings(pid, nodes) {
      const tag = el => { if (el?.classList?.contains('sec') && !el.querySelector('.plugtag')) el.append(pluginTag(nameOf(pid))); };
      for (const n of [].concat(nodes).filter(x => x instanceof Element)) { tag(n); n.querySelectorAll?.('.sec').forEach(tag); }
      return nodes; },
    // "Not available with the <name> layout (plugin)": for a control the plugin's layout leaves out
    unavailable(pid) { return h('p', {class: 'muted small plugna'}, 'Not available with the ' + nameOf(pid) + ' layout (plugin)'); },
    sourceTag(id) { const d = srcs.find(x => x.id === id); return d ? pluginTag(d.plugin_name) : null; },
    _sources(list) { srcs = list; srcsDone = true; },
    _set(list) { rows = list; uses = null; },
    forgetTemplateUse() { uses = null; },
    _error(id, text) { loadErrors.set(id, text); },
    // the Settings sections plugins contributed, in the shape settingsPage uses
    settingsSections() {
      const out = [];
      for (const [pid, spec] of specs) { const s = spec.settingsSection;
        if (s && s.title && typeof s.body === 'function') out.push({id: key(pid, s.id), name: String(s.title), icon: s.icon || 'puzzle', note: s.note || '', plugin: nameOf(pid), body: safe(pid, 'settings', s.body)}); }
      return out;
    },
    designTabs() {
      const out = [];
      for (const [pid, spec] of specs) { const t = spec.designTab;
        if (t && t.title && typeof t.render === 'function') out.push({key: key(pid, t.id), title: String(t.title), plugin: nameOf(pid), render: safe(pid, 'tab', t.render)}); }
      return out;
    },
  };
})();

function addPluginFile(url, kind) {
  return new Promise(done => {
    const el = kind === 'css' ? h('link', {rel: 'stylesheet', href: url}) : h('script', {src: url});
    el.onload = () => done('');
    el.onerror = () => done('the file could not be loaded');
    document.head.append(el);
  });
}

// Reads the plugin list and loads the files of every plugin that is on and working. Never throws and never leaves the page waiting
// on one broken plugin: a file that fails is recorded for Settings -> Plugins.
async function loadPlugins() {
  let list;
  try { list = await api('/api/plugins'); } catch { return; }
  if (!Array.isArray(list)) return;
  CFPlugins._set(list);
  CFPlugins.loadSources();  // not waited for here: a show page asks for it itself when it needs it
  const mount = [];
  for (const p of list) {
    if (!p.enabled || p.failed) continue;
    const base = `/api/plugins/${encodeURIComponent(p.id)}/static/`, v = '?v=' + encodeURIComponent(p.version || '');
    mount.push((async () => {
      for (const f of p.styles || []) { const bad = await addPluginFile(base + f.split('/').map(encodeURIComponent).join('/') + v, 'css'); if (bad) CFPlugins._error(p.id, `${f}: ${bad}`); }
      for (const f of p.scripts || []) { const bad = await addPluginFile(base + f.split('/').map(encodeURIComponent).join('/') + v, 'js'); if (bad) CFPlugins._error(p.id, `${f}: ${bad}`); }
    })());
  }
  await Promise.all(mount);
}
