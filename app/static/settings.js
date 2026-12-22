// ============================================================== settings (+ fonts, notifications, Mediux)
// push notifications: work in the Home Screen app opened over https (iPhone, iOS 16.4+) and in desktop browsers
const pushReady = () => 'serviceWorker' in navigator && 'PushManager' in window && window.isSecureContext;
let swError = '';  // why the background worker couldn't be registered, if it couldn't (shown under Notifications)
const registerSW = () => navigator.serviceWorker.register('/sw.js').then(() => { swError = ''; }).catch(e => { swError = e?.message || String(e); });
if (pushReady()) {
  registerSW();
  // a notification tapped while CardForge is already open: go to the page it's about
  navigator.serviceWorker.addEventListener('message', e => { if (e.data?.open) location.hash = new URL(e.data.open, location.href).hash || '#/'; });
}
// an iPad's Safari describes itself as a Mac (since iPadOS 13); a Mac has no touch screen, so touch points tell them apart
const isIPad = () => /iPad/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
// opened from the Home Screen (not in a Safari tab): iPhone/iPad's own flag, or the standard display-mode check
const isHomeScreenApp = () => navigator.standalone === true || matchMedia('(display-mode: standalone)').matches;
const deviceName = () => { const u = navigator.userAgent;
  return /iPhone/.test(u) ? 'iPhone' : isIPad() ? 'iPad' : /Android/.test(u) ? 'Android'
    : /Windows/.test(u) ? 'Windows PC' : /Mac/.test(u) ? 'Mac' : 'Browser'; };
const b64ToBytes = b => Uint8Array.from(atob(b.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - b.length % 4) % 4)), c => c.charCodeAt(0));
// Recent activity: a box that is as tall as its first 3 rows (measured, since rows wrap to 2 lines on a phone) and scrolls for the rest
function autoLogList(log) {
  const list = h('div', {class: 'autolog autoscroll'}, log.map(l => h('div', {class: 'small'},
    h('span', {class: 'muted'}, l.at + ' · '), h('a', {href: `#/show/${l.sid}`}, `${l.show} ${l.code}`), ' ' + l.text)));
  const fit = () => { const r = [...list.children].slice(0, 3); if (r.length < 3 || !list.isConnected) { list.style.maxHeight = ''; return; }
    const last = r[2];
    list.style.maxHeight = (last.offsetTop - r[0].offsetTop + last.offsetHeight) + 'px'; };
  if (window.ResizeObserver) new ResizeObserver(fit).observe(list);
  return list;
}
const SCOPE_HELP = {continuing: 'Every continuing or upcoming show with its own template gets cards for new episodes. No backlog.',
  manual: 'Only shows you switch on in their Settings tab get cards.', off: 'Nothing runs. Waiting episodes stay listed.'};
// automatic cards: what happens after a card is built, the Automation choice, episodes awaiting action, recent activity
function autoPanel(au) {
  const box = h('div', {class: 'panel'});
  const draw = () => {
    const open = j => `#/show/${j.sid}/s/${j.season}/e/${j.code}`;
    const waiting = au.jobs.filter(j => j.step !== 'saved');
    const mode = h('select', {onchange: async e => { au = await api('/api/auto', {method: 'PUT', json: {mode: e.target.value}}); toast('Saved'); draw(); }},
      h('option', {value: 'ask'}, 'Hold for approval'), h('option', {value: 'save'}, 'Save it to all locations'));
    mode.value = au.mode;
    const scopeSel = h('select', {onchange: async e => {
      try { au = await api('/api/auto', {method: 'PUT', json: {scope: e.target.value}}); S.auto = au; toast('Saved'); }
      catch (x) { toastError(x.message); }
      draw(); }},
      h('option', {value: 'continuing'}, 'On for all continuing shows'), h('option', {value: 'manual'}, 'On for manually enabled'), h('option', {value: 'off'}, 'Off'));
    scopeSel.value = au.scope;
    const shows = au.shows || [], held = au.scope === 'continuing' ? (au.held || []) : [];
    const hn = held.map(x => x.title), hlist = hn.length > 8 ? hn.slice(0, 8).join(', ') + ` and ${hn.length - 8} more` : andList(hn);
    const heldNote = held.length === 1 ? `1 show left out because its template needs a plugin that isn't running: ${hlist}.`
      : held.length ? `${held.length} shows left out because their templates need a plugin that isn't running: ${hlist}.` : '';
    box.replaceChildren(h('div', {class: 'sec'}, 'Automation'),
      h('p', {class: 'muted small'}, 'Builds cards for new episodes of the shows chosen below. Waits for the title and an episode image (never a video frame); after 2 days without either, or with a missing font or picture, the episode is held for you.'),
      h('div', {class: 'form'}, h('label', {}, 'When a card is built', mode)),
      h('div', {class: 'form'}, h('label', {}, 'Automation', scopeSel, h('small', {class: 'muted'}, SCOPE_HELP[au.scope] || ''))),
      h('div', {class: 'sec setsub'}, `Automated shows · ${au.scope === 'off' ? 0 : shows.length}`),
      au.scope !== 'off' && !au.shows_error && shows.length ? h('p', {class: 'muted small', style: {margin: '0 0 4px'}}, 'Select a show to open it.') : null,
      au.scope === 'off' ? h('p', {class: 'muted small'}, 'Automation is off.')
        : au.shows_error ? h('p', {class: 'muted small'}, 'Couldn’t read the show list from Sonarr, so the shows can’t be listed now.')
        : shows.length ? h('div', {class: 'mxlist'}, shows.map(x => h('div', {class: 'mxrow mxgo', style: {overflowWrap: 'anywhere'}}, h('a', {href: `#/show/${x.sid}`}, x.title))))
        : h('p', {class: 'muted small'}, au.scope === 'continuing' ? 'No continuing shows with their own template yet.' : 'No shows are automated yet.'),
      heldNote ? h('p', {class: 'muted small'}, heldNote) : null,
      waiting.length ? [h('div', {class: 'sec setsub'}, `Awaiting action · ${waiting.length}`),
        // grouped by show, each with a way to clear its list (which also turns its Auto Create off)
        ...[...new Set(waiting.map(j => j.sid))].map(sid => { const mine = waiting.filter(j => j.sid === sid), name = mine[0].show;
          const cont = au.scope === 'continuing';
          return [h('div', {class: 'row wrap autoshow'}, h('b', {class: 'grow'}, `${name} · ${mine.length}`),
            h('button', {class: 'ghost small', onclick: async e => {
              const btn = e.currentTarget; // e.currentTarget is null after an await
              if (!await ask(cont ? `Clear ${plural(mine.length, 'item')} for ${name}?\nNo cards or images are deleted.` : `Clear ${plural(mine.length, 'item')} for ${name} and turn off Auto Create for this show?\nNo cards or images are deleted.`, {ok: 'Clear', danger: true})) return;
              const done = busy(btn, 'Clearing…');
              try { const r = await api('/api/auto/clear', {method: 'POST', json: {sid}}); toastOk(`Cleared ${plural(r.cleared, 'item')} for ${name}` + (cont ? '' : '; Auto Create is off'));
                S.auto = null; settingsPage(S.setSec); } catch (x) { done(); toastError(x.message); } }}, cont ? 'Clear' : 'Clear and turn off Auto Create')),
        h('div', {class: 'mxlist'}, mine.map(j => h('div', {class: 'mxrow auto-' + j.step},
          h('a', {href: open(j)}, h('b', {}, `${j.show} ${j.code}`), ' ', j.title && j.title.toUpperCase() !== 'TBA' ? j.title : '',
            h('span', {class: 'muted'}, ' · ' + (j.step === 'needs' ? j.note : AUTO_STEP[j.step]))),
          j.step === 'needs' ? h('button', {class: 'ghost small', onclick: async () => {
            try { await api('/api/auto/retry', {method: 'POST', json: {sid: j.sid, code: j.code}}); toast('Retrying'); au = await api('/api/auto'); draw(); }
            catch (x) { toastError(x.message); } }}, 'Try again') : null)))]; }).flat()] : null,
      au.log.length ? [h('div', {class: 'sec setsub'}, 'Recent activity'),
        autoLogList(au.log),
        h('div', {class: 'row'}, h('button', {class: 'ghost small', onclick: async e => { const btn = e.currentTarget;  // e.currentTarget is gone after an await
          if (!await ask('Clear the recent activity list?\nAwaiting action, Auto Create and all cards and images stay as they are.', {ok: 'Clear', danger: true})) return;
          const done = busy(btn, 'Clearing…');
          try { const r = await api('/api/auto/log/clear', {method: 'POST', json: {}}); toastOk(`Cleared ${plural(r.cleared, 'activity item')}`);
            au = await api('/api/auto'); S.auto = au; draw(); } catch (x) { done(); toastError(x.message); } }}, 'Clear recent activity'))] : null);
  };
  draw();
  return box;
}
// the JPEG quality of saved cards and posters (60 to 100, 95 when never changed); previews and pictures sent only to the screen are not affected
function saveQualityPanel(s) {
  const cur = Math.min(100, Math.max(60, parseInt(s.values.SAVE_QUALITY, 10) || 95));
  const range = h('input', {type: 'range', min: 60, max: 100, step: 1, value: cur, 'aria-label': 'Saved picture quality'});
  const save = h('button', {class: 'primary', onclick: async e => {
    const q = +range.value, done = busy(e.currentTarget, 'Saving…');
    try { await api('/api/settings', {method: 'PUT', json: {SAVE_QUALITY: q === 95 ? '' : String(q)}}); s.values.SAVE_QUALITY = q === 95 ? '' : String(q); toast(`Saved pictures use quality ${q}`); }
    catch (x) { toastError(x.message); } done(); }}, 'Save quality');
  const reset = h('button', {class: 'ghost', onclick: () => { range.value = 95; range.dispatchEvent(new Event('input', {bubbles: true})); }}, 'Recommended');
  return h('div', {class: 'panel'}, h('div', {class: 'sec'}, 'Saved picture quality'),
    h('p', {class: 'muted small'}, 'The JPEG quality of title cards and posters when they are saved. Higher keeps more detail and makes bigger files; lower makes smaller files. 95 is the standard setting, and full colour detail is always kept. The picture size never changes. Pictures already saved stay as they are until they are saved again.'),
    h('div', {class: 'fld'}, numBox(range, '', 'Quality')),
    h('div', {class: 'row wrap'}, save, reset));
}
// the image cache alert's limit in MB: the MB setting, else an older GB setting converted (1 GB = 1024 MB), else 1024
const cacheAlertMB = v => +v.CACHE_ALERT_MB || (+v.CACHE_ALERT_GB || 1) * 1024;
// the image cache alert: its limit in MB (the NAS checks every hour); a limit saved earlier in GB shows as MB
function cacheAlertPanel(s) {
  const gb = h('input', {type: 'number', min: 1, step: 1, inputmode: 'numeric', value: cacheAlertMB(s.values), 'aria-label': 'Clearable images limit in MB', class: 'gbbox'});
  const alerts = h('div', {class: 'panel'}, h('div', {class: 'sec'}, 'Image cache alert'),
    h('p', {class: 'muted small'}, 'Notifies you when what can be cleared (the image cache and saved images with a Backup copy) passes this size. Checked every hour.'),
    h('div', {class: 'row wrap'}, h('label', {class: 'row gbrow'}, gb, h('span', {}, 'MB')),
      h('button', {class: 'primary', onclick: async e => { const v = +gb.value;
        if (!(v > 0)) { toast('Enter a size above 0 MB.'); return gb.focus(); }
        const done = busy(e.currentTarget, 'Saving…');
        try { await api('/api/settings', {method: 'PUT', json: {CACHE_ALERT_MB: String(v)}}); s.values.CACHE_ALERT_MB = String(v); toast(`Image cache alert set to ${v} MB`); settingsPage('cache'); }
        catch (x) { toastError(x.message); } done(); }}, 'Save alert limit')));
  return alerts;
}
// notifications for this device, and the list of devices that receive them
function pushPanel(pu) {
  const box = h('div', {class: 'panel'});
  let myId = ''; try { myId = localStorage.getItem('cf.pushId') || ''; } catch {}
  const apple = /iPhone/.test(navigator.userAgent) || isIPad();
  const homeScreen = 'Notifications require the CardForge Home Screen app. In Safari, open CardForge’s HTTPS address, tap Share → Add to Home Screen, then open CardForge from the new icon.';
  // the background worker that receives notifications must be running first: waited for up to 5 seconds, so the panel
  // never stays blank; if it isn't, the panel says so (with the browser's reason) and offers to try again
  const workerReady = () => Promise.race([navigator.serviceWorker.ready, new Promise(res => setTimeout(() => res(null), 5000))]);
  const draw = async () => {
    let sub = null, reg = null;
    const blocked = !pushReady() || (apple && !isHomeScreenApp());
    const head = [h('div', {class: 'sec'}, 'Notifications'), h('p', {class: 'muted small'}, 'Alerts you when a card is built or an episode needs attention.'),
      // on a computer: they come through the browser, so it has to be running (Mozilla's Windows helper is the exception)
      !apple && !/Android/.test(navigator.userAgent) ? h('p', {class: 'muted small'}, 'On a computer, notifications arrive while the browser is open, even with no CardForge tab. With the browser closed, whether they arrive depends on the browser and the computer.') : null];
    if (!blocked) { box.replaceChildren(...head, spinner('Checking this device…'));
      reg = await workerReady(); if (reg) { try { sub = await reg.pushManager.getSubscription(); } catch {} } }
    const on = !!sub && pu.devices.some(d => d.id === myId);
    box.replaceChildren(...head,
      blocked
        ? h('div', {class: 'warn', style: {marginTop: 0}}, apple ? homeScreen : 'Notifications require CardForge to be opened over HTTPS (for example behind a reverse proxy with a certificate).')
        : !reg ? h('div', {}, h('div', {class: 'warn', style: {marginTop: 0}}, 'CardForge’s background worker isn’t running on this device, so notifications can’t be enabled yet.'
              + (swError ? ` The browser said: ${swError}` : '')),
            h('div', {class: 'row wrap'}, h('button', {onclick: async e => { const done = busy(e.currentTarget, 'Starting…'); await registerSW(); done(); draw(); }}, icon('refresh'), 'Try again')))
        : h('div', {class: 'row wrap'},
          on ? [h('span', {class: 'small'}, icon('check'), ' Enabled on this device'),
                h('button', {class: 'ghost small', onclick: async e => { const done = busy(e.currentTarget, 'Sending…');
                  try { await api('/api/push/test', {method: 'POST', json: {id: myId}}); toastOk('Test notification sent'); } catch (x) { toastError(x.message); } done(); }}, 'Send test'),
                h('button', {class: 'ghost small', onclick: async () => { try { await sub.unsubscribe(); } catch {}
                  await api('/api/push/unsubscribe', {method: 'POST', json: {id: myId, endpoint: sub.endpoint}}); pu = await api('/api/push'); toast('Notifications disabled'); draw(); }}, 'Disable')]
             : h('button', {class: 'primary', onclick: async e => {  // the permission prompt must come from a tap
                  const done = busy(e.currentTarget, 'Enabling…');
                  try {
                    if (await Notification.requestPermission() !== 'granted') throw new Error('Notifications are blocked for CardForge. Allow them in Settings → Notifications → CardForge on this device.');
                    const s2 = (await reg.pushManager.getSubscription()) || await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: b64ToBytes(pu.key)});
                    const r = await api('/api/push/subscribe', {method: 'POST', json: {subscription: s2.toJSON(), name: deviceName()}});
                    myId = r.id; try { localStorage.setItem('cf.pushId', myId); } catch {}
                    pu = await api('/api/push'); toastOk('Notifications enabled'); draw();
                  } catch (x) { done(); toastError(x.message); } }}, icon('bell'), 'Enable notifications')),
      pu.devices.length ? [h('div', {class: 'sec setsub'}, 'Devices'),
        h('div', {class: 'mxlist'}, pu.devices.map(d => h('div', {class: 'mxrow'},
          h('span', {}, d.name, h('span', {class: 'muted'}, ` · added ${d.added}${d.id === myId ? ' · this device' : ''}`)),
          // Send test: to that device only (e.g. from the iPhone to the PC while Firefox is closed there)
          h('span', {class: 'row'}, h('button', {class: 'ghost small', onclick: async e => { const done = busy(e.currentTarget, 'Sending…');
              try { await api('/api/push/test', {method: 'POST', json: {id: d.id}}); toastOk(`Test notification sent to ${d.name}`); } catch (x) { toastError(x.message); } done(); }}, 'Send test'),
            h('button', {class: 'ghost small', onclick: async () => { await api('/api/push/unsubscribe', {method: 'POST', json: {id: d.id}}); pu = await api('/api/push'); draw(); }}, 'Remove')))))] : null);
  };
  draw();
  return box;
}
// files awaiting upload to Mediux: one list, a line per show (its poster lines, then its season lines); each show downloads
// as one zip, the whole list as one zip; Clear recent empties everything
function mediuxPanel(mx) {
  const cards = mx.cards || mx.files, posters = mx.posters || [];
  const nameOf = (kind, f) => {  // the line under a show: what a poster is, or a card group's season folder
    const parts = f.split('/'), file = parts[parts.length - 1].replace(/\.jpg$/i, '');
    if (kind === 'cards') return parts.length > 2 ? (/^(season|series)\s*0+$/i.test(parts[1]) ? 'Specials' : parts[1]) : (parts.length > 1 ? 'Show folder' : 'Cards');  // the "Season 00" folder reads Specials; the folder itself keeps its name
    if (parts[0] === 'Movies') return file;
    if (/^poster$/i.test(file)) return 'Show poster';
    if (/^season-specials-poster$/i.test(file)) return 'Specials';
    const m = /^season0*(\d+)$/i.exec(file);
    return m ? (+m[1] ? 'Season ' + String(m[1]).padStart(2, '0') : 'Specials') : file;
  };
  const group = () => {  // [[show, [poster lines], [[season line, cards], ...], cards, posters], ...] by show name
    const g = {};
    for (const [kind, files] of [['posters', posters], ['cards', cards]]) for (const f of files) {
      const parts = f.split('/'), show = parts.length > 1 ? parts[0] : '', line = nameOf(kind, f);
      const e = (g[show] ||= {pl: {}, cl: {}, p: 0, c: 0});
      if (kind === 'posters') { e.pl[line] = (e.pl[line] || 0) + 1; e.p++; } else { e.cl[line] = (e.cl[line] || 0) + 1; e.c++; }
    }
    const by = (a, b) => a[0].localeCompare(b[0]), rank = l => l === 'Show poster' ? 0 : l === 'Specials' ? 2 : 1;  // show poster, seasons, Specials
    return Object.keys(g).sort((a, b) => a.localeCompare(b)).map(show => [show, Object.entries(g[show].pl).sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0])), Object.entries(g[show].cl).sort(by), g[show].c, g[show].p]);
  };
  const counts = (c, p) => [c && plural(c, 'card'), p && plural(p, 'poster')].filter(Boolean).join(' · ');
  const clear = async btn => {
    if (!await ask(`Clear ${andList([cards.length && plural(cards.length, 'card'), posters.length && plural(posters.length, 'poster')].filter(Boolean))} from the Mediux list? Their Mediux copies will be removed. The cards and posters ${andList([backupOn() && 'in your backup folders', 'beside the videos'].filter(Boolean))} are not affected.`, {ok: 'Clear', danger: true})) return;
    const stop = busy(btn, 'Clearing…');
    try { await api('/api/mediux', {method: 'DELETE'}); toastOk('Mediux list cleared'); settingsPage(S.setSec); }
    catch (e) { stop(); toastError(e.message); }
  };
  const list = () => h('ul', {class: 'mxshows'}, group().map(([show, pl, cl, c, p]) => h('li', {class: 'mxitem'},
    h('div', {class: 'mxtop'}, h('span', {class: 'mxname'}, show || 'Top of the folder', h('span', {class: 'muted small'}, ' · ' + counts(c, p))),
      show ? h('a', {class: 'btn ghost small iconbtn', href: `/api/mediux/show.zip?show=${encodeURIComponent(show)}`, download: '',
        title: `Download ${show} (zip)`, 'aria-label': `Download ${show} as a zip file`}, icon('download')) : null),
    pl.length ? [h('div', {class: 'mxlabel'}, 'Posters'), h('ul', {class: 'mxsub muted small'}, pl.map(([line, n]) => h('li', null, line + (n > 1 ? ` · ${n}` : ''))))] : null,
    cl.length ? [h('div', {class: 'mxlabel'}, 'Cards'), h('ul', {class: 'mxsub muted small'}, cl.map(([line, n]) => h('li', null, `${line} · ${plural(n, 'card')}`)))] : null)));
  if (mx.on === false) return h('div', {class: 'panel'}, h('div', {class: 'sec'}, 'Awaiting upload'),  // no Mediux Upload folder set
    h('p', {class: 'muted small'}, 'No Mediux Upload folder is set, so no copies are made for Mediux. Choose one in ', h('a', {href: '#/settings/folders'}, 'Folders'), '.'));
  const what = andList([cards.length && plural(cards.length, 'card'), posters.length && plural(posters.length, 'poster')].filter(Boolean));
  return h('div', {class: 'panel mxpanel'}, h('div', {class: 'sec'}, 'Awaiting upload'),
    h('p', {class: 'muted small'}, !mx.files.length ? 'Nothing awaiting upload. Each saved card and poster is copied here for Mediux.'
      : mx.shared ? `${what} awaiting upload in ${mx.path}. Upload them from that folder or download below, then select Clear recent.`
      : `${what} awaiting upload. Download below, upload them to Mediux, then select Clear recent.`),
    mx.files.length ? list() : null,
    mx.files.length ? h('div', {class: 'row wrap'},
      h('a', {class: 'btn ghost', href: '/api/mediux.zip', download: ''}, icon('download'), 'Download all (zip)'),
      h('button', {class: 'ghost', onclick: e => clear(e.currentTarget)}, 'Clear recent')) : null);
}
// after a PSD import: fonts the template uses that CardForge doesn't have. Asks whether to add them now (names listed).
async function offerFontUpload(missing) {
  if (!missing?.length) return;
  if (await ask(`This template uses ${missing.length === 1 ? 'a font' : 'fonts'} CardForge doesn’t have:\n${missing.join('\n')}\n\nWould you like to add ${missing.length === 1 ? 'it' : 'them'} now? Choose the font file${missing.length === 1 ? '' : 's'} (.ttf, .otf or .zip).`, {ok: 'Add fonts', cancel: 'Not now'})) await uploadFonts();
}
async function uploadFonts() {
  const files = await pickFile('.ttf,.otf,.ttc,.zip', true);
  for (const f of files) { const fd = new FormData(); fd.append('file', f); await api('/api/fonts', {method: 'POST', body: fd}); }
  if (files.length) { toast(`Uploaded ${plural(files.length, 'font')}`);
    try { noteFontsMissing(await api('/api/fonts')); } catch {}  // the Design dot follows the new reading
    route(); }
}
// Find font (template editor): draw a box around a title in a picture and WhatFontIs suggests the
// fonts that look most like it (fontfind.py; the key is in Settings → Connections). Its own layer above the editor.
// Font files are downloaded by hand (DaFont, 1001 Fonts, a font's own site) and added here: a .ttf, .otf or a .zip.
// opts: picture (an address on this site, or none: choose one), template (its show's clear logo from TMDB is the first
// picture), name (the show's, for Fonts In Use), onAdded(names): the fonts just added, so the editor can use the first
function findFont({picture = null, template = '', name = '', onAdded} = {}) {
  $('.ffind')?.remove();
  let url = picture, own = null, box = null, drag = null;
  const img = h('img', {alt: '', draggable: false}), sel = h('div', {class: 'ffbox hidden'});
  const pic = h('div', {class: 'ffpic holddrag'}, img, sel), empty = h('div', {class: 'ffempty muted'}, 'Choose a picture with the title in it (a screenshot or the logo).');
  const res = h('div', {class: 'ffres'}), free = h('input', {type: 'checkbox', role: 'switch'}), pro = h('input', {type: 'checkbox', role: 'switch'});
  const close = () => { layer.remove(); document.removeEventListener('keydown', esc, true); if (own) URL.revokeObjectURL(own); };
  const esc = e => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); } };
  const pickBtn = h('button', {class: 'ghost', onclick: () => choose()});
  const from = h('div', {class: 'muted small ffrom'});
  const show = () => { from.textContent = ''; pic.classList.toggle('hidden', !url); empty.classList.toggle('hidden', !!url); if (url) img.src = url; box = null; sel.classList.add('hidden');
    pickBtn.replaceChildren(icon('image'), url ? 'Use another picture' : 'Choose picture'); };
  const choose = async () => { const [f] = await pickFile('image/*'); if (!f) return; if (own) URL.revokeObjectURL(own); url = own = URL.createObjectURL(f); show(); res.replaceChildren(); };
  // the box, as fractions of the picture (so it doesn't matter how big the picture is drawn)
  const at = e => { const r = img.getBoundingClientRect(); return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))]; };
  const place = () => { if (!box) return sel.classList.add('hidden'); const [x0, y0, x1, y1] = box; sel.classList.remove('hidden');
    Object.assign(sel.style, {left: x0 * 100 + '%', top: y0 * 100 + '%', width: (x1 - x0) * 100 + '%', height: (y1 - y0) * 100 + '%'}); };
  // the box is drawn with a mouse at once; with a finger, a swipe scrolls the sheet and a hold then drag draws the box
  const startBox = e => { drag = at(e); box = null; place(); try { pic.setPointerCapture(e.pointerId); } catch {} return true; };
  holdDrag(pic, {busy: () => !!drag, begin: (hd, e) => startBox(e), mouse: (hd, e) => { e.preventDefault(); startBox(e); }});
  pic.addEventListener('pointermove', e => { if (!drag) return; const [x, y] = at(e);
    box = [Math.min(drag[0], x), Math.min(drag[1], y), Math.max(drag[0], x), Math.max(drag[1], y)]; place(); });
  pic.addEventListener('pointercancel', () => { drag = null; });
  pic.addEventListener('pointerup', () => { drag = null; if (box && (box[2] - box[0] < .01 || box[3] - box[1] < .01)) { box = null; place(); } });
  // the boxed part (or the whole picture), at most 1600 pixels across, as a PNG (JPEG if that would be too big)
  const crop = () => { const W = img.naturalWidth, H = img.naturalHeight, [x0, y0, x1, y1] = box || [0, 0, 1, 1];
    const sw = (x1 - x0) * W, sh = (y1 - y0) * H, k = Math.min(1, 1600 / Math.max(sw, sh));
    const c = h('canvas', {width: Math.max(1, Math.round(sw * k)), height: Math.max(1, Math.round(sh * k))});
    const g = c.getContext('2d'); g.drawImage(img, x0 * W, y0 * H, sw, sh, 0, 0, c.width, c.height);
    // see-through parts (a clear logo) go on a background that contrasts with the letters: black behind light ones
    const px = g.getImageData(0, 0, c.width, c.height).data; let lum = 0, n = 0, clear = false;
    for (let k = 0; k < px.length; k += 16) { const a = px[k + 3]; if (a < 250) clear = true; if (a > 128) { lum += .299 * px[k] + .587 * px[k + 1] + .114 * px[k + 2]; n++; } }
    if (clear) { g.globalCompositeOperation = 'destination-over'; g.fillStyle = n && lum / n > 140 ? '#000' : '#fff'; g.fillRect(0, 0, c.width, c.height); g.globalCompositeOperation = 'source-over'; }
    const png = c.toDataURL('image/png'); return png.length < 6.5e6 ? png : c.toDataURL('image/jpeg', .92); };
  const site = (label, href) => h('a', {class: 'btn ghost small', href, target: '_blank', rel: 'noopener'}, label, icon('external'));
  // each match's sample: its uppercase, lowercase or digits picture (WhatFontIs sends all three), as the stepper above
  // the results says; switching only changes the pictures, so it costs no search
  const SETS = [['image', 'ABC', 'Uppercase'], ['image1', 'abc', 'Lowercase'], ['image2', '123', 'Digits']];
  let set = 1; try { const v = +localStorage.getItem('cf.ffSet'); if (v >= 0 && v <= 2 && localStorage.getItem('cf.ffSet') !== null) set = v; } catch {}
  const pic4 = f => f[SETS[set][0]] || f.image;
  let samples = [];  // [picture, match] for the results shown
  const sample = f => { const i = h('img', {src: pic4(f), alt: '', loading: 'lazy', referrerpolicy: 'no-referrer'}); samples.push([i, f]); return i; };
  // three labelled buttons (ABC, abc, 123), the chosen one highlighted; arrow keys move between them
  const setPicker = () => {
    const btns = SETS.map((x, i) => h('button', {type: 'button', class: 'chip ffset' + (i === set ? ' on' : ''), role: 'radio', 'aria-checked': String(i === set), 'aria-label': x[2], title: x[2],
      tabindex: i === set ? 0 : -1, onclick: () => pick(i)}, x[1]));
    const pick = i => { if (i === set) return; set = i; try { localStorage.setItem('cf.ffSet', String(i)); } catch {}
      btns.forEach((bt, j) => { bt.classList.toggle('on', j === set); bt.setAttribute('aria-checked', String(j === set)); bt.tabIndex = j === set ? 0 : -1; });
      samples.forEach(([im, f]) => { im.src = pic4(f); }); };
    return h('div', {class: 'ffsets', role: 'radiogroup', 'aria-label': 'Sample letters', onkeydown: e => {
      const to = {ArrowRight: set + 1, ArrowDown: set + 1, ArrowLeft: set - 1, ArrowUp: set - 1}[e.key];
      if (to === undefined) return; e.preventDefault(); pick((to + SETS.length) % SETS.length); btns[set].focus(); }}, btns);
  };
  const row = f => h('div', {class: 'ffrow'},
    f.image ? sample(f) : h('div'),
    h('div', {class: 'ffinfo'}, h('div', {class: 'fftitle'}, f.title, f.type ? h('span', {class: 'pill' + (f.type === 'Free' ? ' free' : '')}, f.type) : null),
      f.site ? h('div', {class: 'muted small'}, f.site) : null,
      h('div', {class: 'row wrap'}, f.url ? site('WhatFontIs', f.url) : null,
        site('DaFont', 'https://www.dafont.com/search.php?q=' + encodeURIComponent(f.title)),
        site('1001 Fonts', 'https://www.1001fonts.com/search.html?search=' + encodeURIComponent(f.title)))));
  const go = async b => { if (!url) return choose();
    if (!img.complete || !img.naturalWidth) { toast('The picture is still loading.'); return; }
    const done = busy(b, 'Finding…'); res.replaceChildren(spinner(pro.checked ? 'Asking WhatFontIs (a thorough search takes 5–10 seconds)…' : 'Asking WhatFontIs…'));
    try { const image = crop(), found = await api('/api/font-find', {method: 'POST', json: {image, free: free.checked, pro: pro.checked}});
      // the part of the picture searched with, pinned at the top while the matches scroll under it, to compare
      const mine = h('div', {class: 'ffmine'}, h('img', {src: image, alt: 'Your title'}));
      samples = [];
      if (free.checked && !found.some(f => f.type === 'Free')) { free.checked = false;
        res.replaceChildren(h('p', {class: 'muted'}, 'No matching free fonts found.')); return; }
      res.replaceChildren(...(found.length ? [mine, h('div', {class: 'row ffhead'}, h('div', {class: 'sec grow'}, `${found.length} closest fonts`), setPicker()), ...found.map(row)]
        : [h('p', {class: 'muted'}, 'WhatFontIs found nothing like it. Draw the box tighter around the letters, or tick Search harder.')]));
    } catch (e) { res.replaceChildren(h('p', {class: 'muted'}, e.message, /Settings/.test(e.message) ? [' ', h('a', {href: '#/settings/connections', onclick: close}, 'Open Settings → Connections')] : null)); }
    finally { done(); } };
  const add = async () => { const files = await pickFile('.ttf,.otf,.ttc,.zip', true); if (!files.length) return; const added = [];
    for (const f of files) { const fd = new FormData(); fd.append('file', f);
      try { added.push(...(await api('/api/fonts', {method: 'POST', body: fd})).added); } catch (e) { toastError(e.message); } }
    if (!added.length) return;
    toast(`Added ${added.length > 1 ? plural(added.length, 'font') + ': ' : ''}${added.join(', ')}`, 5000);
    await onAdded?.(added); close(); };
  const findBtn = h('button', {class: 'primary', onclick: e => go(e.currentTarget)}, icon('search'), 'Find font');
  const fiuLink = n => n ? site('Fonts In Use: “' + n + '”', 'https://fontsinuse.com/search?terms=' + encodeURIComponent(n)) : h('span');
  let fiu = fiuLink(name);
  const layer = h('div', {class: 'modal ffind', onclick: e => { if (e.target === layer) close(); }},
    h('div', {class: 'sheet ffsheet', role: 'dialog', 'aria-label': 'Find font'},
      h('button', {class: 'x closebtn', 'aria-label': 'Close', onclick: close}, '✕'),
      h('h2', {style: {marginTop: 0}}, 'Find font'),
      h('p', {class: 'muted small'}, 'Draw a box around the title’s letters (or leave it for the whole picture), then Find font. WhatFontIs suggests the fonts that look most like it.'),
      empty, pic, from,
      h('div', {class: 'row wrap'}, pickBtn,
        h('label', {class: 'check'}, free, 'Free fonts only'), h('label', {class: 'check', title: 'Several passes over the picture: slower (5–10 seconds), better with effects and textures'}, pro, 'Search harder'),
        h('span', {class: 'grow'}), findBtn),
      res,
      h('div', {class: 'sec'}, 'Add the font'),
      h('p', {class: 'muted small'}, 'Download it (DaFont, 1001 Fonts or the font’s own site), then add the file here: a .ttf, .otf, or the .zip it came in.'
        + (name ? ' To see what fonts others found for it, search Fonts In Use.' : '')),
      h('div', {class: 'row wrap'}, h('button', {onclick: add}, icon('upload'), 'Upload fonts'), fiu)));
  document.body.append(layer); document.addEventListener('keydown', esc, true);
  show();
  // no picture given: the clear logo of the show that uses this template (TMDB, else fanart.tv), while one hasn't been chosen meanwhile
  if (!url && template) {
    empty.replaceChildren(spinner('Getting the show’s clear logo…'));
    api('/api/font-find/logo?template=' + encodeURIComponent(template)).then(r => {
      if (url) return;
      if (r.url) { url = rimg(r.url); show(); from.textContent = `Clear logo from ${r.source}${r.show ? ' for ' + r.show : ''}`; if (r.show) fiu.replaceWith(fiu = fiuLink(r.show)); }
      else empty.replaceChildren('No clear logo found for this template’s show. Choose a picture with the title in it (a screenshot or the logo).');
    }).catch(() => { if (!url) empty.replaceChildren('Choose a picture with the title in it (a screenshot or the logo).'); });
  }
}
// Check font (template editor): the template's fonts against the episode titles of the shows that use it. One show at a time
// (the server reads each show's episode list, which Sonarr answers from its 60-second memory), and the list fills in as they
// come. A replacement he accepts is written into the template's char_map (r.char_map, saved with the template and used when
// a card is drawn); characters he doesn't accept are left as they are.
// opts: name (the template), recipe (the template as it is in the editor), onChange(): the editor redraws and keeps history
function checkFont({name, recipe, onChange}) {
  $('.fcheck')?.remove();
  let stop = false;
  const close = () => { stop = true; layer.remove(); document.removeEventListener('keydown', esc, true); };
  const esc = e => { if (e.key === 'Escape' && !document.querySelector('.dialog')) { e.preventDefault(); e.stopPropagation(); close(); } };
  const agg = new Map();  // font -> {found, chars: Map(char -> row with every episode)}
  const status = h('div', {class: 'muted small fcstatus', role: 'status'}), out = h('div', {class: 'fcres'});
  const map = () => recipe.char_map || {};
  const setMap = (ch, to) => {
    if (to === null) { if (recipe.char_map) { delete recipe.char_map[ch]; if (!Object.keys(recipe.char_map).length) delete recipe.char_map; } }
    else (recipe.char_map = recipe.char_map || {})[ch] = to;
    onChange?.(); draw();
  };
  const show = ch => ch === ' ' ? 'space' : ch;
  const eps = c => { const one = e => `${e.show} · ${e.code} · ${e.title}`;
    return c.eps.length <= 2 ? h('div', {class: 'muted small'}, c.eps.map(one).join('\n'))
      : h('details', {class: 'fcdet'}, h('summary', {class: 'muted small'}, `${plural(c.eps.length, 'title')}, such as ${c.eps[0].title}`), h('div', {class: 'muted small'}, c.eps.map(one).join('\n'))); };
  const row = c => { const to = map()[c.ch];
    return h('div', {class: 'fcrow'},
      h('div', {class: 'fcch', 'aria-hidden': 'true'}, show(c.ch)),
      h('div', {class: 'fcinfo'}, h('div', {class: 'fctitle'}, `${show(c.ch)}  `, h('span', {class: 'muted small'}, c.code)), eps(c)),
      h('div', {class: 'fcact'},
        to !== undefined ? [h('span', {class: 'small'}, to === '' ? 'Left out' : `Drawn as “${to}”`), h('button', {class: 'ghost small', onclick: () => setMap(c.ch, null)}, 'Undo')]
          : c.suggest ? h('button', {class: 'small', title: `Draw “${c.suggest}” wherever a title has ${show(c.ch)}`, onclick: () => setMap(c.ch, c.suggest)}, `Use “${c.suggest}”`)
          : h('span', {class: 'muted small'}, 'No stand-in found'))); };
  function draw() {
    out.replaceChildren(...[...agg].map(([font, f]) => h('div', {class: 'fcfont'},
      h('div', {class: 'sec'}, font),
      !f.found ? h('p', {class: 'muted small'}, 'This font isn’t installed (or can’t be read), so it can’t be checked.')
        : f.chars.size ? [h('p', {class: 'muted small'}, `${plural(f.chars.size, 'character')} it can’t draw.`), ...[...f.chars.values()].sort((a, b) => b.eps.length - a.eps.length).map(row)]
        : h('p', {class: 'muted small'}, 'It can draw every character in these titles.'))));
  }
  const layer = h('div', {class: 'modal ffind fcheck', onclick: e => { if (e.target === layer) close(); }},
    h('div', {class: 'sheet ffsheet', role: 'dialog', 'aria-label': 'Check font'},
      h('button', {class: 'x closebtn', 'aria-label': 'Close', onclick: close}, '✕'),
      h('h2', {style: {marginTop: 0}}, 'Check font'),
      h('p', {class: 'muted small'}, 'Lists the characters in the episode titles of the shows that use this template that its fonts can’t draw. Where the font has the plain letter but not its accent, the plain letter is drawn and the accent is lost. Pick a stand-in to draw instead, then press Save in the editor to keep it with the template.'),
      status, out));
  document.body.append(layer); document.addEventListener('keydown', esc, true);
  (async () => {
    status.replaceChildren(spinner('Finding the shows that use this template…'));
    let shows;
    try { shows = await api(`/api/recipes/${encodeURIComponent(name)}/font-check-shows`); }
    catch (e) { return status.replaceChildren(e.message); }
    if (!shows.length) return status.replaceChildren('No show uses this template yet, so there are no titles to check.');
    let n = 0, titles = 0;
    for (const sh of shows) {
      if (stop) return;
      status.replaceChildren(spinner(`Checking ${sh.title} (${++n} of ${shows.length})…`));
      try {
        const r = await api(`/api/recipes/${encodeURIComponent(name)}/font-check`, {method: 'POST', json: {recipe, sid: sh.id}});
        if (stop) return;
        titles += r.episodes;
        for (const f of r.fonts) {
          const a = agg.get(f.font) || agg.set(f.font, {found: f.found, chars: new Map()}).get(f.font);
          for (const c of f.chars) { const m = a.chars.get(c.ch) || a.chars.set(c.ch, {...c, eps: []}).get(c.ch); m.eps.push(...c.eps); }
        }
        draw();
      } catch (e) { if (stop) return; toast(`${sh.title}: ${e.message}`, 6000); }
    }
    status.textContent = `Checked ${plural(titles, 'title')} in ${plural(shows.length, 'show')}.`;
  })();
}
// Settings: a sidebar of sections under four headings: Connect (connections, library, folders), Make (automatic cards,
// file names, Mediux upload), Care (notifications, optional tools, image cache, backup, logs) and About (credits). One section
// shows at a time, at #/settings/<section>. On a phone #/settings is the list of sections, and each opens on its own
// Scan Sonarr now (or follow a scan already running, e.g. the nightly one): a running toast says which show is being
// scanned; closing it doesn't stop the scan. Afterwards Library or the Shows page, if open, shows the new counts
async function scanSonarr(follow = false) {
  if (S.scanning) return;
  S.scanning = true;
  const t = $('#toast'); let shown = true, drawn = false, finished = false;
  const draw = st => {
    if (!shown) return;
    // closed (the scan carries on) or replaced by another message: stop showing it
    if (drawn && (t.dataset.job !== 'scan' || t.classList.contains('hidden'))) { shown = false; return; }
    toast([h('span', {class: 'spin'}), ' ', st.total ? `Scanning Sonarr · ${Math.min(st.done + 1, st.total)} of ${st.total}\n${st.show}` : 'Scanning Sonarr: getting the show list…'], 0);
    t.dataset.job = 'scan'; drawn = true;
  };
  const after = () => { const at = location.hash;
    if (at.startsWith('#/settings/library')) settingsPage('library'); else if (['', '#', '#/'].includes(at)) route(); };
  draw({});
  let result = null, err = null;
  const req = follow ? null : api('/api/progress/refresh', {method: 'POST'}).then(r => { result = r; }, e => { err = e; }).finally(() => { finished = true; });
  try {
    while (!finished) {
      let st = {};
      try { st = await api('/api/progress/scan'); } catch {}
      if (follow && !st.running) break;
      if (!finished && st.running) draw(st);
      await new Promise(r => setTimeout(r, 800));
    }
    if (req) await req;
  } finally { S.scanning = false; }
  if (err && /already running/.test(err.message)) { return scanSonarr(true); }  // the nightly scan got there first: follow it
  if (err) return toastError(err.message);
  toast(result ? `${plural(result.length, 'show')} scanned` : 'Sonarr scan finished');
  after();
}
// Build thumbnails (Settings → Library): every TV show's and movie's poster thumbnail made now on the NAS; a running
// toast counts them; afterwards Library says when, instead of the button
async function buildThumbs(follow = false) {
  if (S.thumbing) return;
  S.thumbing = true;
  const t = $('#toast'); let shown = true, drawn = false;
  const draw = st => { if (!shown) return;
    if (drawn && (t.dataset.job !== 'thumbs' || t.classList.contains('hidden'))) { shown = false; return; }
    toast([h('span', {class: 'spin'}), ' ', st.total ? `Building thumbnails · ${Math.min(st.built + st.failed + 1, st.total)} of ${st.total}` : 'Building thumbnails: getting the lists…'], 0);
    t.dataset.job = 'thumbs'; drawn = true; };
  draw({});
  let st = {};
  try {
    if (!follow) st = await api('/api/posterthumbs/build', {method: 'POST'});
    for (;;) { st = await api('/api/posterthumbs/status'); if (!st.running) break; draw(st); await new Promise(r => setTimeout(r, 900)); }
  } catch (e) { S.thumbing = false; return /already/.test(e.message) ? buildThumbs(true) : toastError(e.message); }
  S.thumbing = false;
  const r = st.record || {};
  toast(`Thumbnails built: ${plural(r.built ?? st.built, 'poster')}` + ((r.failed ?? st.failed) ? ` (${r.failed ?? st.failed} with no poster anywhere)` : ''), 6000);
  if (location.hash.startsWith('#/settings/library')) settingsPage('library');
}
function scanWhen(at) {
  const [d, t] = (at || '').split(' '); if (!t) return at || '';
  const day = x => { const p = n => String(n).padStart(2, '0'); return `${x.getFullYear()}-${p(x.getMonth() + 1)}-${p(x.getDate())}`; };
  const now = new Date(), y = new Date(now); y.setDate(now.getDate() - 1);
  const time = t.replace(/^0/, '');
  if (d === day(now)) return 'today ' + time;
  if (d === day(y)) return 'yesterday ' + time;
  const [Y, M, D] = d.split('-').map(Number);
  return `${D} ${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][M - 1]} ${time}`;
}
// a page's back link on a phone: pinned under the top bar (style.css .pageback); larger screens keep their own in-page link
const pageBack = (href, label) => h('a', {class: 'back pageback', href}, icon('back'), h('span', {}, label));
// the top bar's height, for things pinned just under it (the back links on a phone)
{ const bar = document.querySelector('.topbar'), set = () => document.documentElement.style.setProperty('--topbar-h', bar.offsetHeight + 'px');
  if (bar) { set(); new ResizeObserver(set).observe(bar); } }
// a size in MB, or GB from 1024 MB (the image cache: a notification is sent when it passes the limit in Notifications)
// Settings → Image cache: first asks what else could go (kept episode images that Backup holds the same file of), says so in
// plain words, then clears. Cancel leaves everything as it is.
// The Backup check behind "can be cleared safely" is slow on a NAS, so only one runs at a time and everything that wants it
// (the page, the Clear button) waits on that same one. Nothing here re-draws the whole page: the numbers and the button are
// changed where they stand, so a press is never lost to the page being replaced under it (IC.fill / IC.btn belong to the page now open).
const IC = {check: null, busy: '', fill: null, btn: null};
const imgCacheCheck = () => IC.check ||= api('/api/imgcache/clearable').finally(() => { IC.check = null; });
const icBtnDraw = () => { const b = IC.btn; if (b) { b.disabled = !!IC.busy; b.replaceChildren(...(IC.busy ? [h('span', {class: 'spin'}), ' ' + IC.busy] : ['Clear image cache'])); } };
const icSetBusy = label => { IC.busy = label; icBtnDraw(); };
// ask for the latest numbers, show them, and (when saved images are still being checked) show the checked ones when they arrive
function icRefresh() {
  return api('/api/imgcache').then(ic => { IC.fill?.(ic); if (ic.stale) imgCacheCheck().then(c => IC.fill?.(c), () => {}); }, () => {});
}
// Settings → Image cache: first asks what else could go (kept episode images that Backup holds the same file of), says so in
// plain words, then clears. Cancel leaves everything as it is. One press starts one thing; the button shows what it is doing.
async function clearImageCache() {
  if (IC.busy) return;
  icSetBusy('Checking…');
  try {
    let pre = null;
    try { pre = (await imgCacheCheck()).stills; } catch (er) { pre = null; }  // not checked: the cache is cleared as before
    const stills = !!pre && pre.files > 0;
    if (stills) {
      const others = Object.values(pre.kept || {}).reduce((a, n) => a + n, 0);
      icSetBusy('Asking…');
      if (!await ask(`Remove ${plural(pre.files, 'saved image')} (${fmtSize(pre.bytes)}) from CardForge’s storage? Their copies in Backup are kept and these episodes will use them, so Backup needs to be reachable.`
          + (others ? `\n${plural(others, 'other episode image')} stay${others === 1 ? 's' : ''} where ${others === 1 ? 'it is' : 'they are'}.` : ''), {ok: 'Clear'})) return;
    }
    icSetBusy('Clearing…');
    let r;
    try { r = await api('/api/imgcache' + (stills ? '?stills=1' : ''), {method: 'DELETE'}); } catch (er) { return toastError(er.message); }
    toastOk(`Image cache cleared (${fmtSize(r.freed)} freed)` + (!pre ? '\nSaved images weren’t checked.' : '') + (stills ? `\n${plural(r.stills_files, 'saved image')} removed (${fmtSize(r.stills_freed)}); those episodes use their Backup copies.` : '')
      + (r.note ? `\n${r.note}` : (pre && !stills && pre.note && pre.backup_set !== false ? `\nSaved images were left: ${pre.note}` : '')), 5000);
  } finally {
    icSetBusy('');
    if (location.hash.startsWith('#/settings/cache')) icRefresh();
  }
}
const fmtSize = bytes => bytes >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(2)} GB` : `${(bytes / 1048576).toFixed(1)} MB`;
