// Starts CardForge. This file is loaded last (index.html): everything above it, in the files before, is defined by now.
// The pages the address can open, in the order they are tried (route() in shows.js):
routes.push([/^#?\/?$/, showsPage], [/^#\/posters(?:\/(movies|collections))?$/, postersPage], [/^#\/posters\/(tv-\d+(?:-s\d+)?|movie-\d+|collection-\d+)$/, posterEditor], [/^#\/show\/(\d+)(?:\/s\/(\d+))?(?:\/e\/(S\d+E\d+(?:-E\d+)?))?$/, showPage], [/^#\/login$/, loginPage], [/^#\/setup(?:\/([\w-]+))?$/, setupPage], [/^#\/design(?:\/(cards|posters|fonts|x_\w+))?$/, designPage],[/^#\/templates\/poster\/([A-Za-z0-9_-]+)$/, b64 => posterEditor('tpl-' + b64)], [/^#\/settings(?:\/(\w+))?$/, settingsPage]);

// a fresh load opens the page in the address (a refresh stays put; a bookmark or link opens that show or page);
// the home-screen icon opens on Shows
setTimeout(() => document.getElementById('splash')?.remove(), 1400);  // the loading screen fades out by 1.25 s
// the folders (which of Backup and Mediux Upload are set) name places in many messages: read before the first page,
// but never waited for more than a moment
// a page that opens on the Shows list asks for its list now rather than after the folders answer (one round trip sooner)
if (/^#?\/?$/.test(location.hash || '#/')) S.pre = {prog: api('/api/progress'), auto: api('/api/auto').catch(() => ({jobs: []}))};
S.pre?.prog.catch(() => {});  // a failure is shown by the Shows page when it reads it
const pluginsReady = loadPlugins().catch(() => {});  // plugins' files, started now and waited for (at most about 2 seconds) before the first page
Promise.race([api('/api/locations'), new Promise((_, no) => setTimeout(no, 1200))]).then(l => { S.loc = l; }).catch(() => {}).finally(async () => { await Promise.race([pluginsReady, new Promise(r => setTimeout(r, 2000))]); await route(); S.pre = null; });


document.addEventListener('visibilitychange', () => { if (!document.hidden) checkBuild(); });
addEventListener('pageshow', checkBuild);
checkBuild();

// "Back to top": a pill button, centred at the bottom, that appears once the page is scrolled about a screen down and takes the page back to its top
{ const up = h('button', {type: 'button', class: 'totop', tabindex: '-1', onclick: () => scrollTo({top: 0, behavior: matchMedia('(prefers-reduced-motion:reduce)').matches ? 'auto' : 'smooth'})}, icon('top'), h('span', {}, 'Back to top'));
  document.body.append(up);
  let on = false;
  const sync = () => { const want = scrollY > Math.max(500, innerHeight * 0.8); if (want === on) return; on = want; up.classList.toggle('on', on); up.tabIndex = on ? 0 : -1; };
  addEventListener('scroll', sync, {passive: true}); sync(); }
