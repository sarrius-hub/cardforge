// Title card frames: Settings page where he sets, for each show, how its episodes' title cards are found in the video.
CFPlugins.register('titlecards', {
  settingsSection: {
    id: 'main', title: 'Title card frames', icon: 'link',
    note: 'Per-show method',
    body: async () => {
      const [list, got] = await Promise.all([api('/api/series').catch(() => []), api('/api/plugins/titlecards/shows')]);
      const modes = {...got.modes}, q = h('input', {type: 'search', placeholder: 'Find a show', 'aria-label': 'Find a show'});
      const rows = h('div', {class: 'swlist'});
      const NAMES = [['off', 'Off'], ['still', 'Still picture'], ['typed', 'Typed title']];
      const current = s => modes[s.id] || (/taskmaster/i.test(s.title) ? 'typed' : 'off');  // the same rule as the plugin's
      const touched = new Set();  // shows changed on this page stay listed, even if set back to Off, until the page is left
      const draw = () => {
        const f = q.value.trim().toLowerCase();
        const shown = list.filter(s => f ? s.title.toLowerCase().includes(f) : current(s) !== 'off' || touched.has(s.id));  // no search: only the shows that are on
        if (!shown.length) { rows.replaceChildren(h('p', {class: 'muted'}, f ? 'No show found.' : 'No show is on yet. Search for a show to turn it on.')); return; }
        rows.replaceChildren(...shown.map(s => {
          const sel = h('select', {'aria-label': s.title + ': how to find title cards', onchange: async () => {
            const was = current(s);
            try { const r = await api('/api/plugins/titlecards/shows/' + s.id, {method: 'PUT', json: {mode: sel.value}}); Object.assign(modes, {[s.id]: sel.value}); touched.add(s.id); }
            catch (e) { sel.value = was; toast('Not saved: ' + (e.message || e)); }
          }}, ...NAMES.map(([v, n]) => h('option', {value: v, selected: v === current(s)}, n)));
          return h('label', {class: 'swrow'}, h('span', {class: 'ticktext'}, s.title, s.year ? h('small', {class: 'muted'}, String(s.year)) : null), sel);
        }));
      };
      q.oninput = draw; draw();
      return h('div', {class: 'panel'},
        h('p', {class: 'muted'}, 'The list shows the shows that are on. Search to find another show and turn it on. For a show that is not Off, the picture list of an episode also offers frames from its video. Still picture: a picture that stands still for a moment, such as a full-screen title card. Typed title: the intro that types the episode title along the bottom (Taskmaster). You choose the frame by hand. Download images and Automatic cards never pick one. It needs the episode\'s video file and ffmpeg.'),
        q, rows);
    },
  },
});
