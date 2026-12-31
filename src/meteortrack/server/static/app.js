let ACCESS_TOKEN = '';
try { ACCESS_TOKEN = localStorage.getItem('meteortrack.token') || ''; } catch {}
const overlayUrl = location.origin + '/overlay' + (ACCESS_TOKEN ? '?token=' + encodeURIComponent(ACCESS_TOKEN) : '');
document.getElementById('overlayUrl').textContent = overlayUrl;
document.getElementById('copyOverlay').onclick = async () => { try { await navigator.clipboard.writeText(overlayUrl); } catch {} };
document.getElementById('accessToken').value = ACCESS_TOKEN;
document.getElementById('accessTokenSave').onclick = () => {
  ACCESS_TOKEN = document.getElementById('accessToken').value.trim();
  try { localStorage.setItem('meteortrack.token', ACCESS_TOKEN); } catch {}
  location.reload();
};

function showToast(msg, kind) {
  const wrap = document.getElementById('toast');
  const t = document.createElement('div');
  t.className = 't ' + (kind === 'err' ? 'err' : 'ok');
  t.textContent = String(msg);
  wrap.appendChild(t);
  setTimeout(() => { try { t.remove(); } catch {} }, 4200);
}

// ---- i18n ----
let I18N = { languages: [{ code: 'en', name: 'English', dir: 'ltr' }], translations: { en: {} } };
let LANG = 'en';
function t(key, vars) {
  const dict = (I18N.translations || {})[LANG] || {};
  const en = (I18N.translations || {}).en || {};
  let str = dict[key] != null ? dict[key] : en[key];
  if (str == null) str = key;
  if (vars) for (const k of Object.keys(vars)) str = str.split('{' + k + '}').join(String(vars[k]));
  return str;
}
function applyI18n() {
  const meta = (I18N.languages || []).find((l) => l.code === LANG) || { dir: 'ltr' };
  document.documentElement.lang = LANG;
  document.documentElement.dir = meta.dir || 'ltr';
  document.querySelectorAll('[data-i18n]').forEach((el) => {
    const val = t(el.getAttribute('data-i18n'));
    if (val !== el.getAttribute('data-i18n')) el.textContent = val;
  });
  document.querySelectorAll('[data-i18n-title]').forEach((el) => {
    const val = t(el.getAttribute('data-i18n-title'));
    if (val !== el.getAttribute('data-i18n-title')) el.title = val;
  });
  document.querySelectorAll('[data-i18n-placeholder]').forEach((el) => {
    const val = t(el.getAttribute('data-i18n-placeholder'));
    if (val !== el.getAttribute('data-i18n-placeholder')) el.placeholder = val;
  });
  document.querySelectorAll('[data-i18n-tip]').forEach((el) => {
    const val = t(el.getAttribute('data-i18n-tip'));
    if (val !== el.getAttribute('data-i18n-tip')) el.setAttribute('data-tip', val);
  });
  updateDeleteSelectedLabel();
  updateLabelPreview();
  updateProfilePreview();
  try { maskRefreshStatus(); } catch {}
  renderGrid();
  renderEvents(lastEvents);
  refresh();
}
async function initI18n() {
  try {
    const r = await fetch('/i18n.json', { cache: 'no-store' });
    I18N = await r.json();
  } catch { /* keep English fallback */ }
  let saved = 'en';
  try { saved = localStorage.getItem('meteortrack.lang') || 'en'; } catch {}
  LANG = (I18N.languages || []).some((l) => l.code === saved) ? saved : 'en';
  const sel = document.getElementById('langSelect');
  sel.innerHTML = '';
  for (const l of I18N.languages || []) {
    const o = document.createElement('option');
    o.value = l.code;
    o.textContent = l.name;
    sel.appendChild(o);
  }
  sel.value = LANG;
  sel.onchange = () => {
    LANG = sel.value;
    try { localStorage.setItem('meteortrack.lang', LANG); } catch {}
    applyI18n();
  };
  applyI18n();
}

// ---- theme ----
(function initTheme() {
  const btn = document.getElementById('themeToggle');
  const order = ['dark', 'light', 'midnight'];
  const meta = {
    dark: { icon: '🌙', label: 'Theme: Dark (click for Light)' },
    light: { icon: '☀️', label: 'Theme: Light (click for Midnight night-vision)' },
    midnight: { icon: '🔴', label: 'Theme: Midnight night-vision (click for Dark)' },
  };
  let theme = 'dark';
  try {
    const saved = localStorage.getItem('meteortrack.theme');
    if (order.includes(saved)) theme = saved;
  } catch {}
  const apply = (th) => {
    document.documentElement.setAttribute('data-theme', th);
    btn.textContent = meta[th].icon;
    btn.title = meta[th].label;
    btn.setAttribute('aria-label', meta[th].label);
  };
  apply(theme);
  btn.onclick = () => {
    theme = order[(order.indexOf(theme) + 1) % order.length];
    try { localStorage.setItem('meteortrack.theme', theme); } catch {}
    apply(theme);
  };
})();

(function initOnboard() {
  const ob = document.getElementById('onboard');
  let dismissed = false;
  try { dismissed = localStorage.getItem('meteortrack.onboardDismissed') === '1'; } catch {}
  ob.hidden = dismissed;
  document.getElementById('onboardDismiss').onclick = () => {
    ob.hidden = true;
    try { localStorage.setItem('meteortrack.onboardDismissed', '1'); } catch {}
  };
})();

function switchMainTab(tab) {
  let dismissed = false;
  try { dismissed = localStorage.getItem('meteortrack.onboardDismissed') === '1'; } catch {}
  document.querySelectorAll('#mainTabs button[data-tab]').forEach(btn => {
    const active = btn.dataset.tab === tab;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-selected', active ? 'true' : 'false');
  });
  document.querySelectorAll('main > section.card[data-tab-group]').forEach(card => {
    const match = card.dataset.tabGroup === tab;
    if (card.id === 'onboard') {
      card.hidden = !match || dismissed;
    } else {
      card.hidden = !match;
    }
  });
  const mainEl = document.querySelector('main');
  if (mainEl) mainEl.className = 'tab-' + tab;
  try { localStorage.setItem('meteortrack.activeTab', tab); } catch {}
}

(function initMainTabs() {
  const tabs = document.querySelectorAll('#mainTabs button[data-tab]');
  tabs.forEach(btn => {
    btn.onclick = () => switchMainTab(btn.dataset.tab);
  });
  let saved = 'live';
  try { saved = localStorage.getItem('meteortrack.activeTab') || 'live'; } catch {}
  if (!document.querySelector('#mainTabs button[data-tab="' + saved + '"]')) saved = 'live';
  switchMainTab(saved);
})();

let profilesCache = {};
function updateProfilePreview() {
  const name = document.getElementById('profileSelect').value;
  const el = document.getElementById('profilePreview');
  const p = profilesCache[name];
  if (!p) { el.textContent = ''; return; }
  el.textContent =
    name + ': ' + (p.source_type || '?') + ' · ' + (p.provider || 'default') +
    ' · conf ' + (p.confidence_threshold ?? 0.5) +
    (p.camera_motion_guard === false ? ' · motion guard off' : '') +
    (p.label ? ' · "' + p.label + '"' : '');
}

let sourceType = 'file';
const sourceByTab = { file: '', network: '', platform: '', device: '' };
const sourceInputEl = document.getElementById('source');
if (sourceInputEl) {
  sourceInputEl.addEventListener('input', () => {
    sourceByTab[sourceType] = sourceInputEl.value;
  });
}
async function refreshProfiles() {
  try {
    const d = await api('/api/profiles');
    profilesCache = d.profiles || {};
    const sel = document.getElementById('profileSelect');
    const cur = sel.value;
    sel.innerHTML = '';
    for (const name of Object.keys(d.profiles || {})) {
      const o = document.createElement('option');
      o.value = name;
      o.textContent = name;
      sel.appendChild(o);
    }
    if (cur && Array.from(sel.options).some((o) => o.value === cur)) sel.value = cur;
    updateProfilePreview();
  } catch {}
}
function currentProfile() {
  return {
    source_type: sourceType,
    source: document.getElementById('source').value,
    provider: document.getElementById('provider').value,
    confidence_threshold: parseFloat(document.getElementById('confidence').value || '0.5'),
    camera_motion_guard: document.getElementById('motionGuard').checked,
    label: document.getElementById('formatTemplate').value,
  };
}
function applyProfile(p) {
  if (!p) return;
  sourceType = p.source_type || sourceType;
  sourceByTab[sourceType] = p.source || '';
  document.getElementById('source').value = p.source || '';
  document.getElementById('provider').value = p.provider || 'default';
  const confVal = p.confidence_threshold ?? 0.5;
  document.getElementById('confidence').value = confVal;
  const confSlider = document.getElementById('confidenceSlider');
  if (confSlider) confSlider.value = String(Math.min(0.95, Math.max(0.1, parseFloat(confVal) || 0.5)));
  document.getElementById('motionGuard').checked = p.camera_motion_guard !== false;
  if (p.label) {
    document.getElementById('formatTemplate').value = p.label.endsWith('{count}') ? p.label.slice(0, -7) : p.label;
    updateLabelPreview();
  }
  syncTabs();
}
function syncTabs() {
  document.querySelectorAll('.tabs [data-tab]').forEach(b => b.classList.toggle('active', b.dataset.tab === sourceType));
  const cookiesRow = document.getElementById('cookiesRow');
  if (cookiesRow) cookiesRow.hidden = (sourceType !== 'platform');
  const cookiesStatus = document.getElementById('cookiesStatus');
  if (cookiesStatus && sourceType !== 'platform') cookiesStatus.hidden = true;
  if (sourceType === 'platform') checkSelectedBrowserCookies();
}
document.querySelectorAll('.tabs [data-tab]').forEach(btn => btn.addEventListener('click', () => {
  const el = document.getElementById('source');
  if (el) sourceByTab[sourceType] = el.value;
  sourceType = btn.dataset.tab;
  if (el) el.value = sourceByTab[sourceType] || '';
  syncTabs();
}));
syncTabs();

let _cookiesFileLoaded = false;
function setCookiesStatus(text, kind) {
  const el = document.getElementById('cookiesStatus');
  if (!el) return;
  if (!text || sourceType !== 'platform') { el.hidden = true; el.textContent = ''; el.className = 'muted cookies-status'; return; }
  el.textContent = text;
  el.className = 'muted cookies-status' + (kind ? ' ' + kind : '');
  el.hidden = false;
}
async function refreshCookiesStatus(autoSelect) {
  const opt = document.getElementById('cookiesFileOption');
  const rm = document.getElementById('cookiesRemoveBtn');
  const sel = document.getElementById('cookiesBrowser');
  try {
    const d = await api('/api/cookies/status');
    _cookiesFileLoaded = !!(d && d.loaded);
    if (opt) opt.hidden = !_cookiesFileLoaded;
    if (rm) rm.hidden = !_cookiesFileLoaded;
    if (autoSelect && _cookiesFileLoaded && sel) sel.value = 'file';
    if (!_cookiesFileLoaded && sel && sel.value === 'file') sel.value = '';
    if (_cookiesFileLoaded && sel && sel.value === 'file') {
      const kb = Math.max(1, Math.round((d.size_bytes || 0) / 1024));
      setCookiesStatus(t('source.cookiesLoaded', { kb: kb }), 'ok');
    }
  } catch {}
}
async function checkSelectedBrowserCookies() {
  const sel = document.getElementById('cookiesBrowser');
  if (!sel || sourceType !== 'platform') return;
  const val = sel.value.trim();
  if (!val) { setCookiesStatus('', ''); return; }
  if (val === 'file') {
    await refreshCookiesStatus(false);
    return;
  }
  try {
    const d = await api('/api/cookies/check?browser=' + encodeURIComponent(val));
    if (!d || !d.status || d.status === 'none' || d.status === 'unknown') { setCookiesStatus('', ''); return; }
    if (d.status === 'ok') setCookiesStatus(d.message, 'ok');
    else if (d.status === 'locked' || d.status === 'app_bound') setCookiesStatus(d.message, 'warn');
    else setCookiesStatus(d.message || '', 'err');
  } catch { setCookiesStatus('', ''); }
}
(function initCookiesUi() {
  const sel = document.getElementById('cookiesBrowser');
  const impBtn = document.getElementById('cookiesImportBtn');
  const bridgeBtn = document.getElementById('cookiesBridgeBtn');
  const fileIn = document.getElementById('cookiesFileInput');
  const rmBtn = document.getElementById('cookiesRemoveBtn');
  if (sel) sel.addEventListener('change', () => checkSelectedBrowserCookies());
  if (bridgeBtn) {
    bridgeBtn.onclick = async () => {
      const showSteps = async (extPath) => {
        if (extPath) {
          try { await navigator.clipboard.writeText(extPath); } catch {}
          setCookiesStatus(
            'Path copied: ' + extPath + ' — Open brave://extensions, enable Developer mode, click Load unpacked, paste the path, then click the extension icon to sync YouTube cookies.',
            'ok'
          );
        } else {
          setCookiesStatus(
            'Open brave://extensions, enable Developer mode, click Load unpacked, and select the companion_extension folder next to the app (or run scripts/setup_cookie_bridge.bat).',
            'warn'
          );
        }
      };
      try {
        const d = await api('/api/cookies/setup-bridge', { method: 'POST' });
        await showSteps(d && d.path ? d.path : '');
      } catch {
        await showSteps('');
      }
    };
  }
  if (impBtn && fileIn) {
    impBtn.onclick = () => fileIn.click();
    fileIn.onchange = async () => {
      const f = fileIn.files && fileIn.files[0];
      fileIn.value = '';
      if (!f) return;
      if (f.size > 2 * 1024 * 1024) { showToast('cookies.txt is too large (max 2 MB)', 'err'); return; }
      const content = await f.text();
      const r = await api('/api/cookies/upload', { method: 'POST', body: JSON.stringify({ content }) });
      if (r && r.detail) {
        showToast(String(r.detail), 'err');
        setCookiesStatus(String(r.detail), 'err');
      } else {
        await refreshCookiesStatus(true);
        showToast(t('source.cookiesImported'), 'ok');
      }
    };
  }
  if (rmBtn) {
    rmBtn.onclick = async () => {
      const r = await api('/api/cookies', { method: 'DELETE' });
      if (r && r.detail) { showToast(String(r.detail), 'err'); return; }
      await refreshCookiesStatus(false);
      setCookiesStatus('', '');
      showToast(t('source.cookiesRemoved'), 'ok');
    };
  }
  refreshCookiesStatus(false);
})();

(function initConfidenceSync() {
  const slider = document.getElementById('confidenceSlider');
  const num = document.getElementById('confidence');
  if (!slider || !num) return;
  slider.addEventListener('input', () => { num.value = slider.value; });
  num.addEventListener('input', () => {
    const v = parseFloat(num.value);
    if (!Number.isNaN(v)) slider.value = String(Math.min(0.95, Math.max(0.1, v)));
  });
})();

function fmtVideoTime(e) {
  // Position within the source video/stream (mm:ss.mmm), from the detector's record.
  let ms = e.t_ms;
  if ((ms == null) && e.raw && typeof e.raw.video_start_s === 'number') ms = Math.round(e.raw.video_start_s * 1000);
  if (ms == null || !Number.isFinite(ms)) return '-';
  ms = Math.max(0, Math.floor(ms));
  const totalSec = Math.floor(ms / 1000);
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  const msPart = ms % 1000;
  const p = (n, w) => String(n).padStart(w || 2, '0');
  const base = (h > 0 ? h + ':' + p(m) + ':' + p(s) : p(m) + ':' + p(s));
  return base + '.' + p(msPart, 3);
}

const lightbox = document.getElementById('lightbox');
function closeLightbox() {
  lightbox.hidden = true;
  const v = document.getElementById('lbVideo');
  v.hidden = true;
  v.style.display = 'none';
  try { v.pause(); v.removeAttribute('src'); v.load(); } catch {}
}
lightbox.addEventListener('click', (ev) => { if (ev.target === lightbox) closeLightbox(); });
document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') closeLightbox(); });
document.getElementById('lbClose').onclick = closeLightbox;

function openLightbox(e, mode = 'snapshot') {
  if (!e || (!e.snapshot_path && !e.clip_path)) return;
  const showVideo = mode === 'video' && !!e.clip_path;
  const showSnapshot = !showVideo && !!e.snapshot_path;
  const vid = document.getElementById('lbVideo');
  if (showVideo) {
    const cname = String(e.clip_path).split(/[/\\]/).pop();
    vid.src = '/api/clips/' + encodeURIComponent(cname);
    vid.hidden = false;
    vid.style.display = 'block';
    vid.currentTime = 0;
  } else {
    vid.hidden = true;
    vid.style.display = 'none';
    try { vid.pause(); } catch {}
    vid.removeAttribute('src');
  }
  const name = showSnapshot ? String(e.snapshot_path).split(/[/\\]/).pop() : '';
  const imgWrap = document.querySelector('.lb-imgwrap');
  if (name) {
    imgWrap.style.display = 'inline-block';
    document.getElementById('lbImg').src = '/api/snapshots/' + encodeURIComponent(name);
  } else {
    imgWrap.style.display = 'none';
    document.getElementById('lbImg').removeAttribute('src');
  }
  const cellLabel = (gridData.event_cells || {})[e.event_id] || null;
  const gridEl = document.getElementById('lbGrid');
  gridEl.innerHTML = '';
  gridEl.style.gridTemplateColumns = 'repeat(' + gridData.cols + ',1fr)';
  gridEl.style.gridTemplateRows = 'repeat(' + gridData.rows + ',1fr)';
  for (let r = 0; r < gridData.rows; r++) {
    for (let c = 0; c < gridData.cols; c++) {
      const lab = String.fromCharCode(65 + r) + (c + 1);
      const cell = document.createElement('div');
      cell.className = 'lbc' + (lab === cellLabel ? ' hot' : '');
      const sp = document.createElement('span');
      sp.className = 'lbl';
      sp.textContent = lab;
      cell.appendChild(sp);
      gridEl.appendChild(cell);
    }
  }
  const phys = (e.raw && e.raw.physics) || {};
  const physBits = [
    phys.class ? String(phys.class).replace(/_/g, ' ') : null,
    phys.length_px != null ? phys.length_px + ' px' : null,
    phys.duration_s != null ? phys.duration_s + ' s' : null,
    phys.speed_px_s != null ? Math.round(phys.speed_px_s) + ' px/s' : null,
    phys.relative_magnitude != null ? 'm_rel ' + phys.relative_magnitude : null,
  ].filter(Boolean);
  document.getElementById('lbCap').textContent =
    t('lb.position') + ' ' + (cellLabel || '?') + '  ·  ' + t('lb.videoTime') + ' ' + fmtVideoTime(e) +
    '  ·  ' + t('lb.confidence') + ' ' + (e.confidence ?? '-') + '  ·  ' + (e.occurred_at_utc || '') +
    (physBits.length ? '  ·  ' + physBits.join('  ·  ') : '');
  lightbox.hidden = false;
}

async function api(path, opts) {
  const o = opts || {};
  const headers = Object.assign({'Content-Type':'application/json'}, o.headers || {});
  if (ACCESS_TOKEN) headers['Authorization'] = 'Bearer ' + ACCESS_TOKEN;
  const r = await fetch(path, Object.assign({}, o, {headers}));
  const t = await r.text();
  try { return JSON.parse(t); } catch { return { raw: t }; }
}

let gridData = { rows: 6, cols: 6, cells: [], event_cells: {}, unlocated: 0 };
let gridFilter = null; // active cell label or null

const eventFiltersKey = 'meteortrack.eventFilters';
let eventFilters = { minConfidence: 0, status: 'all', klass: 'all', sort: 'time', cell: null };
try { Object.assign(eventFilters, JSON.parse(localStorage.getItem(eventFiltersKey) || '{}')); } catch {}
eventFilters.minConfidence = Math.max(0, Math.min(1, Number(eventFilters.minConfidence) || 0));
if (!['all', 'detected', 'confirmed', 'rejected'].includes(eventFilters.status)) eventFilters.status = 'all';
if (!['all', 'meteor', 'slow_object', 'noise', 'uncertain'].includes(eventFilters.klass)) eventFilters.klass = 'all';
if (!['time', 'confidence'].includes(eventFilters.sort)) eventFilters.sort = 'time';
eventFilters.cell = typeof eventFilters.cell === 'string' ? eventFilters.cell : null;
gridFilter = eventFilters.cell;
function saveEventFilters() { try { localStorage.setItem(eventFiltersKey, JSON.stringify(eventFilters)); } catch {} }
function syncFilterControls() {
  document.getElementById('filterMinConf').value = eventFilters.minConfidence;
  document.getElementById('filterStatus').value = eventFilters.status;
  document.getElementById('filterClass').value = eventFilters.klass;
  document.getElementById('filterSort').value = eventFilters.sort;
  const wrap = document.getElementById('filterCellWrap');
  wrap.hidden = !gridFilter;
  if (gridFilter) document.getElementById('filterCell').textContent = gridFilter;
}

const gridPrefsKey = 'meteortrack.gridPrefs';
let gridPrefs = { highlight: true, hot: false };
try { Object.assign(gridPrefs, JSON.parse(localStorage.getItem(gridPrefsKey) || '{}')); } catch {}
function saveGridPrefs() { localStorage.setItem(gridPrefsKey, JSON.stringify(gridPrefs)); }

function heatColor(ratio) {
  // ratio 0..1 -> blue (cool) through yellow to red (hot)
  const hue = 220 - 220 * Math.min(Math.max(ratio, 0), 1);
  const alpha = 0.25 + 0.55 * Math.min(Math.max(ratio, 0), 1);
  return 'hsla(' + hue.toFixed(0) + ',90%,50%,' + alpha.toFixed(2) + ')';
}

let _lastGridSig = '';
function renderGrid() {
  const sig = JSON.stringify([gridFilter, gridPrefs, gridData]);
  if (sig === _lastGridSig) return;
  _lastGridSig = sig;
  const map = document.getElementById('gridMap');
  map.innerHTML = '';
  map.style.gridTemplateColumns = 'repeat(' + gridData.cols + ', 1fr)';
  const byKey = {};
  for (const c of (gridData.cells || [])) byKey[c.row + ',' + c.col] = c;
  const cellsWithCounts = (gridData.cells || []).filter(c => (c.count || 0) > 0);
  const maxCount = cellsWithCounts.length ? Math.max(...cellsWithCounts.map(c => c.count)) : 0;
  for (let r = 0; r < gridData.rows; r++) {
    for (let c = 0; c < gridData.cols; c++) {
      const cell = byKey[r + ',' + c] || { count: 0, event_ids: [] };
      const label = String.fromCharCode(65 + r) + (c + 1);
      const div = document.createElement('div');
      div.className = 'gridCell' + (gridFilter === label ? ' active' : '');
      if (!gridPrefs.highlight) {
        div.style.background = 'var(--cell-bg)';
      } else if (gridPrefs.hot && maxCount > 0 && (cell.count || 0) > 0) {
        div.style.background = heatColor(cell.count / maxCount);
      } else {
        const intensity = Math.min(0.12 + 0.18 * (cell.count || 0), 0.85);
        div.style.background = 'rgba(79,140,255,' + intensity.toFixed(2) + ')';
      }
      const lab = document.createElement('span'); lab.className = 'cellLabel'; lab.textContent = label; div.appendChild(lab);
      const cnt = document.createElement('span'); cnt.className = 'cellCount'; cnt.textContent = cell.count ? String(cell.count) : ''; div.appendChild(cnt);
      div.title = label + ': ' + (cell.count || 0) + ' detection(s)';
      div.onclick = () => {
        gridFilter = (gridFilter === label ? null : label);
        eventFilters.cell = gridFilter;
        saveEventFilters();
        syncFilterControls();
        renderGrid();
        renderEvents(lastEvents, true);
        if (gridFilter) switchMainTab('events');
      };
      div.tabIndex = 0;
      div.setAttribute('role', 'button');
      div.addEventListener('keydown', (kev) => {
        if (kev.key === 'Enter' || kev.key === ' ') { kev.preventDefault(); div.click(); }
      });
      map.appendChild(div);
    }
  }
  // Hot-zone ranking list.
  const hotList = document.getElementById('hotZoneList');
  if (gridPrefs.hot && cellsWithCounts.length) {
    const ranked = cellsWithCounts.slice().sort((a, b) => b.count - a.count).slice(0, 5);
    hotList.textContent = t('map.mostActive') + ranked.map(c => c.label + ' (' + c.count + ')').join(' · ');
  } else {
    hotList.textContent = '';
  }
  const total = (gridData.cells || []).reduce((a, c) => a + (c.count || 0), 0);
  document.getElementById('gridInfo').textContent =
    t('map.gridInfo', {
      rows: gridData.rows, cols: gridData.cols, located: total,
      unlocated: (gridData.unlocated || 0),
      filter: gridFilter ? ' | filtering cell ' + gridFilter + ' (click again to clear)' : '',
    });
}

document.getElementById('toggleHighlight').checked = !!gridPrefs.highlight;
document.getElementById('toggleHotZones').checked = !!gridPrefs.hot;
document.getElementById('toggleHighlight').onchange = (ev) => { gridPrefs.highlight = ev.target.checked; saveGridPrefs(); renderGrid(); };
document.getElementById('toggleHotZones').onchange = (ev) => { gridPrefs.hot = ev.target.checked; saveGridPrefs(); renderGrid(); };

let lastEvents = [];
const selectedIds = new Set();

// Highlights export state (survives table re-renders).
const exportLinks = new Map();    // date -> { name, url }
const busyExports = new Set();    // dates currently exporting (kept until terminal state)
const exportProgress = new Map(); // date -> { done, total }
const exportTimers = new Map();   // date -> setInterval id
const exportPollFails = new Map();// date -> consecutive poll failures
const exportLastTick = new Map(); // date -> { key, at } stall-escape tracker

function stopExportPoll(date) {
  const timer = exportTimers.get(date);
  if (timer) { clearInterval(timer); exportTimers.delete(date); }
  busyExports.delete(date);
  exportProgress.delete(date);
  exportPollFails.delete(date);
  exportLastTick.delete(date);
  updateExportButton(date);
}

// Direct DOM touch only: the 1s poll must NEVER call renderEvents (that
// would tear down the whole table every second during live detection).
function updateExportButton(date) {
  const btn = document.querySelector('button[data-export-date="' + date + '"]');
  if (!btn) return; // table re-render will pick state up from the maps
  if (busyExports.has(date)) {
    btn.disabled = true;
    const p = exportProgress.get(date);
    btn.textContent = (p && p.total)
      ? t('events.exportingProgress', { done: p.done, total: p.total })
      : t('events.exporting');
  } else {
    btn.disabled = false;
    btn.textContent = exportLinks.has(date) ? t('events.exportAgain') : t('events.exportHighlights');
  }
}

async function pollExport(date) {
  let r;
  try {
    r = await api('/api/highlights/export/progress/' + encodeURIComponent(date));
  } catch (e) {
    r = null; // transport failure handled below
  }
  const state = r && r.state;
  if (state !== 'running' && state !== 'done' && state !== 'failed' && state !== 'idle') {
    const fails = (exportPollFails.get(date) || 0) + 1;
    exportPollFails.set(date, fails);
    if (fails >= 3) {
      // Server unreachable / contract broken: stop and say so (Goldfish #12).
      stopExportPoll(date);
      showToast(t('toast.exportFail', { error: (r && (r.detail || r.raw)) || 'poll failed' }), 'err');
    }
    return;
  }
  exportPollFails.delete(date);
  if (state === 'running') {
    const done = r.done || 0, total = r.total || 0;
    // Stall escape: if the counter has not moved for 10 minutes the
    // worker is wedged; stop polling and re-enable the button so the
    // user is never stuck watching a frozen "Exporting..." (audit #6).
    const tick = exportLastTick.get(date);
    const now = Date.now();
    if (!tick || tick.done !== done || tick.total !== total) {
      exportLastTick.set(date, { done, total, at: now });
    } else if (now - tick.at > 600000) {
      stopExportPoll(date);
      showToast(t('toast.exportStalled'), 'err');
      renderEvents(lastEvents);
      return;
    }
    exportProgress.set(date, { done, total });
    updateExportButton(date);
    return;
  }
  // Terminal guard: concurrent immediate+interval polls must not both
  // toast/act on the same terminal state (audit #5).
  if (!busyExports.has(date)) return;
  if (state === 'done' && r.result) {
    exportLinks.set(date, {
      name: r.result.name,
      url: '/api/highlights/export/' + encodeURIComponent(date) + '/' + encodeURIComponent(r.result.name),
    });
    const kindKey = r.result.kind === 'video' ? 'toast.exportOkVideo' : 'toast.exportOkZip';
    showToast(t(kindKey, { n: r.result.clips }), 'ok');
  } else if (state === 'failed') {
    showToast(t('toast.exportFail', { error: r.error || 'export failed' }), 'err');
  }
  // 'idle' (server restarted mid-export): silent reset.
  stopExportPoll(date);
  renderEvents(lastEvents); // table needs the fresh link/busy state once, at terminal
}

async function exportHighlights(date) {
  if (busyExports.has(date)) return;
  busyExports.add(date);
  updateExportButton(date);
  try {
    const r = await api('/api/highlights/export', {
      method: 'POST',
      body: JSON.stringify({ date }),
    });
    if (!r || r.detail) throw new Error((r && r.detail) || 'export failed');
    // 202 accepted: keep the date busy until a terminal poll state.
    if (!exportTimers.has(date)) {
      exportTimers.set(date, setInterval(() => pollExport(date), 1000));
    }
    pollExport(date); // immediate first poll
  } catch (e) {
    stopExportPoll(date);
    showToast(t('toast.exportFail', { error: (e && e.message) || String(e) }), 'err');
    renderEvents(lastEvents);
  }
}

function updateDeleteSelectedLabel() {
  const b = document.getElementById('deleteSelectedBtn');
  if (b) b.textContent = t('events.deleteSelected', { n: selectedIds.size });
}

let _lastEventsSig = '';
function renderEvents(items, force = false) {
  lastEvents = items || [];
  let shown = lastEvents.filter((e) => {
    if (typeof e.confidence === 'number' && e.confidence < eventFilters.minConfidence) return false;
    if (eventFilters.status !== 'all' && String(e.status || 'detected') !== eventFilters.status) return false;
    const ph = (e.raw && e.raw.physics) || {};
    if (eventFilters.klass !== 'all' && String(ph.class || 'uncertain') !== eventFilters.klass) return false;
    return true;
  });
  if (gridFilter) {
    const cell = (gridData.cells || []).find(c => c.label === gridFilter);
    const ids = new Set((cell && cell.event_ids) || []);
    shown = shown.filter(e => ids.has(e.event_id));
  }
  if (eventFilters.sort === 'confidence') {
    shown = shown.slice().sort((a, b) => (b.confidence || 0) - (a.confidence || 0));
  }
  const cMode = (document.getElementById('mode') || {}).value || 'auto_with_undo';
  const sig = JSON.stringify([
    gridFilter,
    eventFilters,
    cMode,
    Array.from(busyExports),
    Array.from(exportLinks.entries()),
    shown.map(e => [e.event_id, e.status, e.clip_path, e.snapshot_path, (gridData.event_cells || {})[e.event_id]]),
  ]);
  if (!force && sig === _lastEventsSig) return;
  _lastEventsSig = sig;
  const body = document.getElementById('eventsBody');
  body.innerHTML = '';
  updateDeleteSelectedLabel();
  if (!shown.length) {
    const filtersActive = eventFilters.minConfidence > 0 || eventFilters.status !== 'all';
    const emptyMsg = gridFilter
      ? t('events.emptyCell', { cell: gridFilter })
      : (filtersActive ? t('events.emptyFiltered') : t('events.empty'));
    body.innerHTML = '<tr><td colspan="9" class="muted">' + emptyMsg + '</td></tr>';
    return;
  }
  const countsByDate = new Map();
  for (const e of shown) {
    const d = String(e.occurred_at_utc || '').slice(0, 10) || 'unknown';
    countsByDate.set(d, (countsByDate.get(d) || 0) + 1);
  }
  let currentDate = null;
  for (const e of shown) {
    const d = String(e.occurred_at_utc || '').slice(0, 10) || 'unknown';
    if (d !== currentDate) {
      currentDate = d;
      const hdr = document.createElement('tr');
      const htd = document.createElement('td');
      htd.colSpan = 9;
      const b = document.createElement('b');
      b.textContent = d;
      htd.appendChild(b);
      htd.appendChild(document.createTextNode('  (' + (countsByDate.get(d) || 0) + ' events) '));
      const clr = document.createElement('button');
      clr.className = 'danger';
      clr.textContent = t('events.clearDate');
      clr.onclick = async () => {
        if (!confirm(t('confirm.clearDate', { date: d }))) return;
        await api('/api/history/date/' + encodeURIComponent(d), { method: 'DELETE' });
        selectedIds.clear();
        exportLinks.delete(d);
        stopExportPoll(d); // clearing the date ends any in-flight poll UI
        showToast(t('toast.clearedDate', { date: d }), 'ok');
        refresh();
      };
      htd.appendChild(clr);
      // Export button + persistent link (only for real YYYY-MM-DD sections).
      if (/^\d{4}-\d{2}-\d{2}$/.test(d)) {
        const exp = document.createElement('button');
        exp.className = 'secondary';
        exp.style.marginLeft = '8px';
        exp.dataset.exportDate = d; // targeted by updateExportButton (no full re-render)
        if (busyExports.has(d)) {
          exp.disabled = true;
          const p = exportProgress.get(d);
          exp.textContent = (p && p.total)
            ? t('events.exportingProgress', { done: p.done, total: p.total })
            : t('events.exporting');
        } else {
          exp.textContent = exportLinks.has(d) ? t('events.exportAgain') : t('events.exportHighlights');
          exp.onclick = () => exportHighlights(d);
        }
        htd.appendChild(exp);
        const link = exportLinks.get(d);
        if (link) {
          const a = document.createElement('a');
          a.href = link.url;
          a.target = '_blank';
          a.rel = 'noopener';
          a.style.marginLeft = '8px';
          a.style.color = 'var(--accent)';
          a.textContent = t('events.openExport', { name: link.name });
          htd.appendChild(a);
        }
        for (const [label, url] of [
          ['CSV', '/api/export/events.csv?date=' + encodeURIComponent(d)],
          ['IMO', '/api/export/imo.txt?date=' + encodeURIComponent(d)],
          ['MD', '/api/export/summary.md?date=' + encodeURIComponent(d)],
          ['GMN', '/api/export/gmn/' + encodeURIComponent(d)],
        ]) {
          const a = document.createElement('a');
          a.href = url;
          a.style.marginLeft = '8px';
          a.style.color = 'var(--accent)';
          a.textContent = label;
          htd.appendChild(a);
        }
      }
      hdr.appendChild(htd);
      body.appendChild(hdr);
    }
    const tr = document.createElement('tr');
    const cbTd = document.createElement('td');
    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.checked = selectedIds.has(e.event_id);
    cb.onchange = () => {
      if (cb.checked) selectedIds.add(e.event_id); else selectedIds.delete(e.event_id);
      updateDeleteSelectedLabel();
    };
    cbTd.appendChild(cb);
    tr.appendChild(cbTd);
    const rawIso = String(e.occurred_at_utc || '');
    const shortTime = rawIso.length >= 19 ? rawIso.slice(11, 19) + ' UTC' : rawIso;
    const posLabel = gridData.event_cells[e.event_id] || '-';
    const confStr = (typeof e.confidence === 'number') ? Math.round(e.confidence * 100) + '%' : '-';
    const timeTd = document.createElement('td');
    timeTd.textContent = shortTime;
    timeTd.title = rawIso;
    tr.appendChild(timeTd);

    const vidTd = document.createElement('td');
    vidTd.textContent = fmtVideoTime(e);
    tr.appendChild(vidTd);

    const posTd = document.createElement('td');
    posTd.textContent = posLabel;
    if (e.snapshot_path) {
      posTd.style.cursor = 'zoom-in';
      posTd.title = t('events.snapTip');
      posTd.onclick = () => openLightbox(e, 'snapshot');
    }
    tr.appendChild(posTd);

    const phys = (e.raw && e.raw.physics) || {};
    const classTd = document.createElement('td');
    const classBadge = document.createElement('span');
    classBadge.className = 'status-badge ' + String(phys.class || 'uncertain');
    classBadge.textContent = String(phys.class || 'uncertain').replace(/_/g, ' ');
    classBadge.title = [
      phys.length_px != null ? phys.length_px + ' px' : null,
      phys.duration_s != null ? phys.duration_s + ' s' : null,
      phys.speed_px_s != null ? Math.round(phys.speed_px_s) + ' px/s' : null,
      phys.linearity != null ? 'linearity ' + phys.linearity : null,
      phys.relative_magnitude != null ? 'rel. mag ' + phys.relative_magnitude : null,
    ].filter(Boolean).join(' · ');
    classTd.appendChild(classBadge);
    tr.appendChild(classTd);

    const stTd = document.createElement('td');
    const badge = document.createElement('span');
    const stVal = String(e.status || 'detected');
    badge.className = 'status-badge ' + stVal;
    badge.textContent = stVal;
    stTd.appendChild(badge);
    tr.appendChild(stTd);

    const confTd = document.createElement('td');
    confTd.textContent = confStr;
    tr.appendChild(confTd);
      const snapTd = document.createElement('td');
      if (e.snapshot_path) {
        const name = String(e.snapshot_path).split(/[/\\]/).pop();
        const img = document.createElement('img'); img.className='thumb'; img.src = '/api/snapshots/' + encodeURIComponent(name); img.alt='snapshot'; img.title = t('events.snapTip'); img.onclick = () => openLightbox(e, 'snapshot'); snapTd.appendChild(img);
      } else { snapTd.textContent = '-'; }
      tr.appendChild(snapTd);
      const actionTd = document.createElement('td');
      const cMode = (document.getElementById('mode') || {}).value || 'auto_with_undo';
      if (e.status === 'rejected' || (cMode === 'confirm_required' && e.status !== 'confirmed')) {
        const cBtn = document.createElement('button'); cBtn.textContent=t('events.confirm'); cBtn.className='secondary'; cBtn.style.marginRight='6px'; cBtn.title = t('events.confirmTip'); cBtn.onclick = async ()=>{ await api('/api/events/' + e.event_id + '/confirm', {method:'POST'}); refresh(); };
        actionTd.appendChild(cBtn);
      }
      if (e.status !== 'rejected') {
        const rBtn = document.createElement('button'); rBtn.textContent=t('events.reject'); rBtn.className='danger'; rBtn.style.marginRight='6px'; rBtn.title = t('events.rejectTip'); rBtn.onclick = async ()=>{ await api('/api/events/' + e.event_id + '/reject', {method:'POST'}); refresh(); };
        actionTd.appendChild(rBtn);
      }
      if (e.clip_path) {
        const vBtn = document.createElement('button'); vBtn.textContent=t('events.clip'); vBtn.className='secondary'; vBtn.style.marginRight='6px'; vBtn.title = t('events.clipTip'); vBtn.onclick = () => openLightbox(e, 'video');
        actionTd.appendChild(vBtn);
      }
      const dBtn = document.createElement('button'); dBtn.textContent=t('events.delete'); dBtn.className='danger'; dBtn.onclick = async ()=>{ if (!confirm(t('confirm.deleteEvent'))) return; await api('/api/events/' + e.event_id, {method:'DELETE'}); selectedIds.delete(e.event_id); showToast(t('toast.eventDeleted'), 'ok'); refresh(); };
      actionTd.appendChild(dBtn);
      tr.appendChild(actionTd);
      body.appendChild(tr);
  }
}

document.getElementById('filterMinConf').addEventListener('input', (ev) => {
  eventFilters.minConfidence = parseFloat(ev.target.value) || 0;
  saveEventFilters();
  renderEvents(lastEvents, true);
});
document.getElementById('filterStatus').addEventListener('change', (ev) => {
  eventFilters.status = ev.target.value;
  saveEventFilters();
  renderEvents(lastEvents, true);
});
document.getElementById('filterClass').addEventListener('change', (ev) => {
  eventFilters.klass = ev.target.value;
  saveEventFilters();
  renderEvents(lastEvents, true);
});
document.getElementById('filterSort').addEventListener('change', (ev) => {
  eventFilters.sort = ev.target.value;
  saveEventFilters();
  renderEvents(lastEvents, true);
});
document.getElementById('filterClear').onclick = () => {
  eventFilters = { minConfidence: 0, status: 'all', klass: 'all', sort: 'time', cell: null };
  gridFilter = null;
  saveEventFilters();
  syncFilterControls();
  renderGrid();
  renderEvents(lastEvents, true);
};
document.getElementById('filterCellClear').onclick = () => {
  gridFilter = null;
  eventFilters.cell = null;
  saveEventFilters();
  syncFilterControls();
  renderGrid();
  renderEvents(lastEvents, true);
};
syncFilterControls();

document.getElementById('deleteSelectedBtn').onclick = async () => {
  if (!selectedIds.size) return;
  if (!confirm(t('confirm.deleteSelected', { n: selectedIds.size }))) return;
  await api('/api/history/delete', { method: 'POST', body: JSON.stringify({ ids: Array.from(selectedIds) }) });
  selectedIds.clear();
  showToast(t('toast.deletedSelected'), 'ok');
  refresh();
};

async function refresh() {
  const h = await api('/api/health');
  document.getElementById('health').textContent = t('status.health') + (h.status || '') + ' | ingest=' + (h.ingest_state || '') + ' | provider=' + ((h.provider||{}).selected || 'n/a') + ' | ' + (h.last_error || '');
  const s = await api('/api/stream/status');
  document.getElementById('statusLine').textContent = t('status.status') + (s.running ? t('status.running') : t('status.stopped')) + ' | ' + ((s.health||{}).ingest_state || '');
  // Status banner + button state (the at-a-glance truth).
  const st = (s.health || {}).ingest_state || h.ingest_state || 'STOPPED';
  const degraded = h.status === 'degraded' || !!h.last_error;
  const cls = st === 'STREAMING' ? 'streaming' : st === 'STOPPED' ? 'stopped' : (degraded ? 'degraded' : 'starting');
  const banner = document.getElementById('statusBanner');
  banner.className = 'banner ' + cls;
  document.getElementById('bannerText').textContent =
    st === 'STREAMING' ? t('banner.streaming') : st === 'STOPPED' ? t('banner.stopped') : t('banner.state', { state: st });
  document.getElementById('bannerErr').textContent = h.last_error ? '— ' + h.last_error : '';
  document.getElementById('startBtn').disabled = !!s.running;
  document.getElementById('stopBtn').disabled = !s.running;
  const o = await api('/api/overlay/state');
  const ovText = o.text || 'Meteor#0';
  setPreviewCountText(ovText);
  try { await loadSkyQuality(); } catch {}
  try { gridData = await api('/api/detection_grid'); } catch {}
  renderGrid();
  const ev = await api('/api/events?limit=200');
  renderEvents(ev.items || []);
}

document.getElementById('clearHistoryBtn').onclick = async () => {
  if (!confirm(t('confirm.clearHistory'))) return;
  await api('/api/history', {method:'DELETE'});
  showToast(t('toast.historyCleared'), 'ok');
  refresh();
};

// ---- Overlay style ----
const OV_SCHEMES = [
  { name: 'Retrowave', text: ['#ff6ec7', '#b967ff', '#01cdfe'], glow: '#b967ff' },
  { name: 'Matrix', text: ['#00ff41', '#00cc33', '#008f11'], glow: '#00ff41' },
  { name: 'Nebula', text: ['#c77dff', '#7b2ff7', '#f72585'], glow: '#9d4edd' },
  { name: 'Dark', text: ['#f8f9fa', '#adb5bd', '#6c757d'], glow: '#495057' },
  { name: 'Fire', text: ['#ffe066', '#ff9f1c', '#e85d04'], glow: '#ff4d00' },
  { name: 'Ice', text: ['#ffffff', '#a8e6ff', '#48cae4'], glow: '#00b4d8' },
  { name: 'Vaporwave', text: ['#ff71ce', '#01cdfe', '#05ffa1'], glow: '#ff71ce' },
  { name: 'Cyberpunk', text: ['#fcee0a', '#ff003c', '#00f0ff'], glow: '#fcee0a' },
  { name: 'Neon', text: ['#ff00ff', '#00ffff', '#ffff00'], glow: '#ff00ff' },
  { name: 'Gold', text: ['#fff3b0', '#ffd700', '#b8860b'], glow: '#ffb700' },
];
const COLOR_SLOT_IDS = ['ovColor', 'ovColor2', 'ovColor3'];
function colorCount() {
  return parseInt(document.getElementById('ovColorCount').value, 10) || 1;
}
function colorSlotValues() {
  return COLOR_SLOT_IDS.map((id) => document.getElementById(id).value);
}
function syncColorSlots() {
  const n = colorCount();
  document.getElementById('ovColor2').hidden = n < 2;
  document.getElementById('ovColor3').hidden = n < 3;
}
function setColorSlots(colors) {
  const list = (colors || []).slice(0, 3);
  COLOR_SLOT_IDS.forEach((id, i) => {
    document.getElementById(id).value = list[i] || list[0] || '#ffffff';
  });
  document.getElementById('ovColorCount').value = String(Math.max(1, list.length || 1));
  syncColorSlots();
}
for (const sc of OV_SCHEMES) {
  const b = document.createElement('button');
  b.className = 'secondary';
  b.style.background = 'linear-gradient(90deg, ' + sc.text.join(', ') + ')';
  b.style.color = '#ffffff';
  b.style.textShadow = '0 0 3px #000, 0 0 6px #000';
  b.style.fontWeight = '700';
  b.textContent = sc.name;
  b.title = 'Apply ' + sc.name + ' gradient text + glow, then Save';
  b.onclick = () => {
    setColorSlots(sc.text);
    document.getElementById('ovGlow').value = sc.glow;
    applyPreviewStyle();
  };
  document.getElementById('schemeRow').appendChild(b);
}
const OV_FONTS = ["Arial","Helvetica","Verdana","Trebuchet MS","Segoe UI","system-ui","Georgia","Times New Roman","Courier New","Impact"];
const ovFontSel = document.getElementById('ovFont');
for (const f of OV_FONTS) {
  const o = document.createElement('option');
  o.value = f; o.textContent = f;
  ovFontSel.appendChild(o);
}
function ovGlowFilter(glow, level) {
  const g = glow || '#4F8CFF';
  if (level === 'off') return 'none';
  if (level === 'small') return 'drop-shadow(0 0 6px ' + g + ')';
  if (level === 'heavy') {
    return 'drop-shadow(0 0 10px ' + g + ') drop-shadow(0 0 24px ' + g + ') drop-shadow(0 0 48px ' + g + ')';
  }
  return 'drop-shadow(0 0 8px ' + g + ') drop-shadow(0 0 18px ' + g + ')';
}
function currentOverlayStyle() {
  const n = colorCount();
  const colors = colorSlotValues().slice(0, n);
  return {
    font: document.getElementById('ovFontCustom').value.trim() || ovFontSel.value,
    color: colors[0],
    text_colors: n >= 2 ? colors : [],
    bold: document.getElementById('ovBold').checked,
    italic: document.getElementById('ovItalic').checked,
    outline_color: document.getElementById('ovOutlineColor').value,
    outline_width: parseInt(document.getElementById('ovOutlineWidth').value || '0', 10),
    border_color: document.getElementById('ovBorderColor').value,
    border_width: parseInt(document.getElementById('ovBorderWidth').value || '0', 10),
    border_radius: parseInt(document.getElementById('ovBorderRadius').value || '0', 10),
    glow: document.getElementById('ovGlow').value,
    glow_level: document.getElementById('ovGlowLevel').value,
    size: parseInt(document.getElementById('ovSize').value || '48', 10),
    align: document.getElementById('ovAlign').value,
    animate: document.getElementById('ovAnimate').checked,
  };
}
function _applyStyleToPreview(textId, boxId, s) {
  const t = document.getElementById(textId);
  const prev = document.getElementById(boxId);
  if (!t || !prev) return;
  t.style.fontFamily = s.font;
  t.style.fontSize = (Number.isFinite(s.size) ? s.size : 48) + 'px';
  t.style.fontWeight = s.bold ? '900' : '400';
  t.style.fontStyle = s.italic ? 'italic' : 'normal';
  const strokeW = Number(s.outline_width) || 0;
  t.style.webkitTextStroke = strokeW > 0 ? strokeW + 'px ' + (s.outline_color || '#000000') : '';
  const borderW = Number(s.border_width) || 0;
  t.style.border = borderW > 0 ? borderW + 'px solid ' + (s.border_color || '#4F8CFF') : 'none';
  t.style.borderRadius = (Number(s.border_radius) || 0) + 'px';
  t.style.padding = borderW > 0 ? '6px 12px' : '0';
  if (Array.isArray(s.text_colors) && s.text_colors.length >= 2) {
    t.style.backgroundImage = 'linear-gradient(90deg, ' + s.text_colors.join(', ') + ')';
    t.style.webkitBackgroundClip = 'text';
    t.style.backgroundClip = 'text';
    t.style.webkitTextFillColor = 'transparent';
    t.style.color = 'transparent';
  } else {
    t.style.backgroundImage = 'none';
    t.style.webkitTextFillColor = '';
    t.style.color = s.color;
  }
  t.style.textShadow = 'none';
  t.style.filter = ovGlowFilter(s.glow, s.glow_level);
  prev.style.justifyContent = s.align === 'center' ? 'center' : (s.align === 'right' ? 'flex-end' : 'flex-start');
  prev.style.display = 'flex';
}
function applyPreviewStyle() {
  const s = currentOverlayStyle();
  _applyStyleToPreview('overlayText', 'overlayPreview', s);
  _applyStyleToPreview('stylePreviewText', 'stylePreview', s);
}
let _lastPreviewCount = null;
function pulseAnimatedPreviews() {
  if (!document.getElementById('ovAnimate').checked) return;
  for (const id of ['overlayText', 'stylePreviewText']) {
    const el = document.getElementById(id);
    if (!el) continue;
    el.classList.remove('pop');
    void el.offsetWidth;
    el.classList.add('pop');
  }
}
function setPreviewCountText(ovText) {
  document.getElementById('countText').textContent = ovText;
  document.getElementById('overlayText').textContent = ovText;
  const spt = document.getElementById('stylePreviewText');
  if (spt) spt.textContent = ovText;
  const m = String(ovText).match(/\d+$/);
  const n = m ? parseInt(m[0], 10) : null;
  if (_lastPreviewCount !== null && n !== null && n > _lastPreviewCount) {
    pulseAnimatedPreviews();
    playAlert(ovText);
  }
  _lastPreviewCount = n;
}
async function loadOverlayStyle() {
  try {
    const s = await api('/api/overlay/style');
    if (!s || s.detail) return;
    if (OV_FONTS.includes(s.font)) { ovFontSel.value = s.font; document.getElementById('ovFontCustom').value = ''; }
    else { document.getElementById('ovFontCustom').value = s.font; }
    const tc = Array.isArray(s.text_colors) ? s.text_colors.filter((c) => /^#[0-9a-f]{6}$/i.test(String(c))) : [];
    setColorSlots(tc.length >= 2 ? tc : [s.color || '#ffffff']);
    document.getElementById('ovBold').checked = s.bold !== false;
    document.getElementById('ovItalic').checked = !!s.italic;
    document.getElementById('ovOutlineColor').value = s.outline_color || '#000000';
    document.getElementById('ovOutlineWidth').value = s.outline_width ?? 0;
    document.getElementById('ovBorderColor').value = s.border_color || '#4F8CFF';
    document.getElementById('ovBorderWidth').value = s.border_width ?? 0;
    document.getElementById('ovBorderRadius').value = s.border_radius ?? 12;
    document.getElementById('ovGlow').value = s.glow;
    document.getElementById('ovGlowLevel').value = s.glow_level;
    document.getElementById('ovSize').value = s.size;
    document.getElementById('ovAlign').value = s.align;
    document.getElementById('ovAnimate').checked = !!s.animate;
    applyPreviewStyle();
  } catch {}
}
document.getElementById('saveStyleBtn').onclick = async () => {
  const r1 = await api('/api/overlay/style', {method:'PUT', body: JSON.stringify(currentOverlayStyle())});
  if (r1 && r1.detail) { showToast(String(r1.detail), 'err'); return; }
  const r2 = await api('/api/counter/config', {method:'PATCH', body: JSON.stringify({format_template: document.getElementById('formatTemplate').value})});
  if (r2 && r2.detail) { showToast(String(r2.detail), 'err'); return; }
  showToast(t('toast.styleSaved'), 'ok');
  refresh();
};
document.getElementById('ovColorCount').addEventListener('change', () => { syncColorSlots(); applyPreviewStyle(); });
for (const id of ['ovFont','ovFontCustom','ovColor','ovColor2','ovColor3','ovBold','ovItalic','ovOutlineColor','ovOutlineWidth','ovBorderColor','ovBorderWidth','ovBorderRadius','ovGlow','ovGlowLevel','ovSize','ovAlign','ovAnimate']) {
  document.getElementById(id).addEventListener('input', applyPreviewStyle);
  document.getElementById(id).addEventListener('change', applyPreviewStyle);
}
document.getElementById('ovAnimate').addEventListener('change', () => {
  if (document.getElementById('ovAnimate').checked) pulseAnimatedPreviews();
});
loadOverlayStyle();

// ---- Exclusion mask editor ----
const maskBg = document.getElementById('maskBg');
const maskPaint = document.getElementById('maskPaint');
const maskCursor = document.getElementById('maskCursor');
const bgCtx = maskBg.getContext('2d');
const paintCtx = maskPaint.getContext('2d');
const curCtx = maskCursor.getContext('2d');
let maskMode = 'paint';
let maskDrawing = false;
let maskLast = null;
let maskHasBackground = false;
const maskUndoStack = [];

function maskPushUndo() {
  try {
    maskUndoStack.push(paintCtx.getImageData(0, 0, maskPaint.width, maskPaint.height));
    while (maskUndoStack.length > 20) maskUndoStack.shift();
  } catch {}
}

function maskSetBackground(img) {
  const iw = img.naturalWidth || img.width;
  const ih = img.naturalHeight || img.height;
  const scale = Math.min(1, 960 / Math.max(iw, 1));
  const w = Math.max(1, Math.round(iw * scale));
  const h = Math.max(1, Math.round(ih * scale));
  maskBg.width = w;
  maskBg.height = h;
  maskPaint.width = w;
  maskPaint.height = h;
  maskCursor.width = w;
  maskCursor.height = h;
  bgCtx.clearRect(0, 0, w, h);
  bgCtx.drawImage(img, 0, 0, w, h);
  paintCtx.clearRect(0, 0, w, h);
  curCtx.clearRect(0, 0, w, h);
  maskUndoStack.length = 0;
  maskHasBackground = true;
}
function maskPoint(ev) {
  const r = maskPaint.getBoundingClientRect();
  return {
    x: (ev.clientX - r.left) * (maskPaint.width / Math.max(r.width, 1)),
    y: (ev.clientY - r.top) * (maskPaint.height / Math.max(r.height, 1)),
  };
}
function maskStroke(from, to) {
  paintCtx.globalCompositeOperation = maskMode === 'erase' ? 'destination-out' : 'source-over';
  paintCtx.strokeStyle = 'rgba(255,0,0,0.65)';
  paintCtx.lineWidth = parseInt(document.getElementById('maskBrush').value, 10);
  paintCtx.lineCap = 'round';
  paintCtx.lineJoin = 'round';
  paintCtx.beginPath();
  paintCtx.moveTo(from.x, from.y);
  paintCtx.lineTo(to.x, to.y);
  paintCtx.stroke();
}
function maskDrawCursor(ev) {
  if (!maskHasBackground) return;
  const p = maskPoint(ev);
  const r = parseInt(document.getElementById('maskBrush').value, 10) / 2;
  curCtx.clearRect(0, 0, maskCursor.width, maskCursor.height);
  curCtx.beginPath();
  curCtx.arc(p.x, p.y, r, 0, Math.PI * 2);
  curCtx.strokeStyle = 'rgba(255,255,255,0.9)';
  curCtx.lineWidth = 1.5;
  curCtx.stroke();
}
maskPaint.addEventListener('pointerdown', (ev) => {
  if (!maskHasBackground) return;
  maskDrawing = true;
  maskPushUndo();
  maskPaint.setPointerCapture(ev.pointerId);
  maskLast = maskPoint(ev);
  maskStroke(maskLast, maskLast);
});
maskPaint.addEventListener('pointermove', (ev) => {
  maskDrawCursor(ev);
  if (!maskDrawing) return;
  const p = maskPoint(ev);
  maskStroke(maskLast, p);
  maskLast = p;
});
const maskEndStroke = () => { maskDrawing = false; maskLast = null; };
maskPaint.addEventListener('pointerup', maskEndStroke);
maskPaint.addEventListener('pointercancel', maskEndStroke);
maskPaint.addEventListener('pointerleave', () => {
  curCtx.clearRect(0, 0, maskCursor.width, maskCursor.height);
});
document.getElementById('maskPaintBtn').onclick = () => { maskMode = 'paint'; };
document.getElementById('maskEraseBtn').onclick = () => { maskMode = 'erase'; };
document.getElementById('maskUndoBtn').onclick = () => {
  const snap = maskUndoStack.pop();
  if (snap) {
    try { paintCtx.putImageData(snap, 0, 0); } catch {}
  }
};
document.getElementById('maskClearBtn').onclick = () => {
  paintCtx.clearRect(0, 0, maskPaint.width, maskPaint.height);
  maskUndoStack.length = 0;
};

document.getElementById('maskFromSnap').onclick = async () => {
  try {
    const d = await api('/api/events?limit=1');
    const items = d.items || [];
    if (!items.length || !items[0].snapshot_path) {
      showToast(t('toast.noSnap'), 'err');
      return;
    }
    const name = String(items[0].snapshot_path).split(/[/\\]/).pop();
    const r = await fetch('/api/snapshots/' + encodeURIComponent(name));
    if (!r.ok) { showToast(t('toast.snapMissing'), 'err'); return; }
    const blob = await r.blob();
    const img = new Image();
    img.onload = () => maskSetBackground(img);
    img.src = URL.createObjectURL(blob);
  } catch { showToast(t('toast.snapLoadFail'), 'err'); }
};
document.getElementById('maskFile').onchange = (ev) => {
  const f = ev.target.files && ev.target.files[0];
  if (!f) return;
  const img = new Image();
  img.onload = () => maskSetBackground(img);
  img.src = URL.createObjectURL(f);
};

async function maskRefreshStatus() {
  try {
    const s = await api('/api/mask');
    document.getElementById('maskStatus').textContent =
      s.active ? t('mask.active') : t('mask.inactive');
  } catch {}
}
document.getElementById('maskSaveBtn').onclick = async () => {
  if (!maskHasBackground) {
    showToast(t('toast.maskNoPic'), 'err');
    return;
  }
  // Build the mask: white = keep, black = exclude (painted alpha).
  const w = maskPaint.width;
  const h = maskPaint.height;
  const src = paintCtx.getImageData(0, 0, w, h).data;
  const off = document.createElement('canvas');
  off.width = w;
  off.height = h;
  const octx = off.getContext('2d');
  const out = octx.createImageData(w, h);
  for (let i = 0; i < src.length; i += 4) {
    const v = src[i + 3] > 0 ? 0 : 255;
    out.data[i] = v;
    out.data[i + 1] = v;
    out.data[i + 2] = v;
    out.data[i + 3] = 255;
  }
  octx.putImageData(out, 0, 0);
  const r = await api('/api/mask', {
    method: 'POST',
    body: JSON.stringify({ png_base64: off.toDataURL('image/png') }),
  });
  if (r && r.detail) { showToast(String(r.detail), 'err'); return; }
  showToast(t('toast.maskSaved'), 'ok');
  maskRefreshStatus();
};
document.getElementById('maskDeleteBtn').onclick = async () => {
  if (!confirm(t('confirm.deleteMask'))) return;
  await api('/api/mask', { method: 'DELETE' });
  showToast(t('toast.maskDeleted'), 'ok');
  maskRefreshStatus();
};
maskRefreshStatus();

// ---- drag & drop ----
function dndGuessTab(text) {
  const low = text.toLowerCase();
  if (/(youtube\.com|youtu\.be|twitch\.tv|kick\.com|tiktok\.com)/.test(low)) return 'platform';
  if (/^(rtsp|rtsps|rtmp|rtmps|srt|udp|https?|file):\/\//.test(low) || /\.(m3u8|flv|mp4|mkv|avi|mov|ts|webm)(\?|$)/.test(low)) return 'network';
  return 'file';
}
document.addEventListener('dragover', (ev) => { ev.preventDefault(); });
document.addEventListener('drop', (ev) => {
  ev.preventDefault();
  const dt = ev.dataTransfer;
  if (!dt) return;
  const files = dt.files || [];
  if (files.length) {
    const f = files[0];
    if ((f.type || '').startsWith('image/')) {
      const img = new Image();
      img.onload = () => maskSetBackground(img);
      img.src = URL.createObjectURL(f);
      showToast(t('toast.imageLoaded', { name: f.name }), 'ok');
      return;
    }
    // Browsers never expose real filesystem paths to web pages; the honest
    // path for local videos is run.bat / the desktop shortcut (argv).
    showToast(t('toast.dndVideoHint'), 'err');
    return;
  }
  const text = (dt.getData('text/uri-list') || dt.getData('text/plain') || '').trim();
  if (text) {
    sourceType = dndGuessTab(text);
    sourceByTab[sourceType] = text;
    document.getElementById('source').value = text;
    syncTabs();
    showToast(t('toast.dndSource'), 'ok');
  }
});

document.getElementById('startBtn').onclick = async () => {
  const cb = document.getElementById('cookiesBrowser').value.trim();
  const payload = { source_type: sourceType, source: document.getElementById('source').value, provider: document.getElementById('provider').value, confidence_threshold: parseFloat(document.getElementById('confidence').value || '0.5'), live_mode: true, camera_motion_guard: document.getElementById('motionGuard').checked, clip_quality: document.getElementById('clipQuality').value, save_fits: document.getElementById('saveFits').checked, stabilize: document.getElementById('stabilize').checked };
  if (cb === 'file') payload.use_cookies_file = true;
  else if (cb) payload.cookies_from_browser = cb;
  const r = await api('/api/stream/start', {method:'POST', body: JSON.stringify(payload)});
  if (r && r.detail) {
    showToast(String(r.detail), 'err');
  } else {
    showToast(t('toast.starting'), 'ok');
    const banner = document.getElementById('statusBanner');
    banner.className = 'banner starting';
    document.getElementById('bannerText').textContent = t('banner.starting');
    document.getElementById('bannerErr').textContent = '';
    document.getElementById('startBtn').disabled = true;
  }
  refresh();
};
document.getElementById('stopBtn').onclick = async () => {
  const r = await api('/api/stream/stop', {method:'POST'});
  if (r && r.detail) showToast(String(r.detail), 'err');
  else showToast(t('toast.stopping'), 'ok');
  refresh();
};
document.getElementById('saveProfileBtn').onclick = async () => {
  const name = document.getElementById('profileName').value.trim() || document.getElementById('profileSelect').value;
  if (!name) { showToast(t('toast.profileNamed'), 'err'); return; }
  const r = await api('/api/profiles/' + encodeURIComponent(name), { method: 'PUT', body: JSON.stringify(currentProfile()) });
  if (r && r.detail) { showToast(String(r.detail), 'err'); return; }
  await refreshProfiles();
  document.getElementById('profileSelect').value = name;
  showToast(t('toast.profileSaved', { name: name }), 'ok');
  updateProfilePreview();
};
document.getElementById('loadProfileBtn').onclick = async () => {
  const name = document.getElementById('profileSelect').value;
  if (!name) return;
  const d = await api('/api/profiles');
  profilesCache = d.profiles || {};
  const p = (d.profiles || {})[name];
  applyProfile(p);
  if (p) showToast(t('toast.profileLoaded', { name: name }), 'ok');
};
document.getElementById('deleteProfileBtn').onclick = async () => {
  const name = document.getElementById('profileSelect').value;
  if (!name) return;
  if (!confirm(t('confirm.deleteProfile', { name: name }))) return;
  await api('/api/profiles/' + encodeURIComponent(name), { method: 'DELETE' });
  await refreshProfiles();
  showToast(t('toast.profileDeleted', { name: name }), 'ok');
};
document.getElementById('profileSelect').addEventListener('change', updateProfilePreview);
document.getElementById('plus1').onclick = async () => { await api('/api/counter/adjust', {method:'POST', body: JSON.stringify({delta:1})}); refresh(); };
document.getElementById('minus1').onclick = async () => { await api('/api/counter/adjust', {method:'POST', body: JSON.stringify({delta:-1})}); refresh(); };
document.getElementById('setOffset').onclick = async () => { await api('/api/counter/offset', {method:'POST', body: JSON.stringify({base_offset: parseInt(document.getElementById('baseOffset').value||'0',10)})}); refresh(); };
document.getElementById('reset').onclick = async () => { await api('/api/counter/reset', {method:'POST', body: JSON.stringify({})}); refresh(); };
function updateLabelPreview() {
  const v = document.getElementById('formatTemplate').value;
  const rendered = /\{count\}|#{2,}/.test(v) ? v.replace(/\{count\}|#{2,}/g, '42') : v + '42';
  document.getElementById('labelPreview').textContent = t('label.previewPrefix') + rendered;
  const spt = document.getElementById('stylePreviewText');
  if (spt) {
    const curCount = (document.getElementById('countText').textContent.match(/\d+$/) || ['0'])[0];
    spt.textContent = /\{count\}|#{2,}/.test(v) ? v.replace(/\{count\}|#{2,}/g, curCount) : v + curCount;
  }
}
const fmtTplInput = document.getElementById('formatTemplate');
if (fmtTplInput) fmtTplInput.addEventListener('input', updateLabelPreview);
updateLabelPreview();
document.getElementById('saveConfig').onclick = async () => {
  const r = await api('/api/counter/config', {method:'PATCH', body: JSON.stringify({counting_mode: document.getElementById('mode').value, format_template: document.getElementById('formatTemplate').value})});
  if (r && r.detail) showToast(String(r.detail), 'err');
  else showToast(t('toast.counterSaved'), 'ok');
  refresh();
};

// ---- Sky & darkness ----
function fmtUtcHm(iso) {
  if (!iso) return '—';
  return String(iso).slice(11, 16) + ' UTC';
}
async function loadSky() {
  let obs = {};
  try { obs = await api('/api/observer'); } catch {}
  if (!obs || obs.detail) obs = {};
  if (typeof obs.latitude === 'number') document.getElementById('obsLat').value = obs.latitude;
  if (typeof obs.longitude === 'number') document.getElementById('obsLon').value = obs.longitude;
  document.getElementById('obsAutoPause').checked = !!obs.auto_pause;
  document.getElementById('obsPauseClouds').checked = !!obs.pause_on_clouds;
  document.getElementById('obsLimMag').value = obs.limiting_magnitude ?? '';
  const hasLoc = typeof obs.latitude === 'number' && typeof obs.longitude === 'number';
  document.getElementById('skyNoLocation').hidden = hasLoc;
  document.getElementById('skyPanel').hidden = !hasLoc;
  if (!hasLoc) return;
  const info = await api('/api/astronomy/night');
  if (!info || info.detail) { showToast(String((info && info.detail) || 'sky failed'), 'err'); return; }
  document.getElementById('skySunset').textContent = fmtUtcHm(info.sunset);
  document.getElementById('skySunrise').textContent = fmtUtcHm(info.sunrise);
  document.getElementById('skyMoon').textContent = Math.round((info.moon_illumination || 0) * 100) + '%';
  document.getElementById('skyMoonrise').textContent = fmtUtcHm(info.moonrise);
  document.getElementById('skyMoonset').textContent = fmtUtcHm(info.moonset);
  document.getElementById('skyDarkStart').textContent = fmtUtcHm(info.dark_start);
  document.getElementById('skyDarkEnd').textContent = fmtUtcHm(info.dark_end);
  document.getElementById('skyDarkHours').textContent = info.dark_hours == null ? '—' : info.dark_hours.toFixed(1) + ' h';
  loadZhr();
}
document.getElementById('obsSave').onclick = async () => {
  const lat = parseFloat(document.getElementById('obsLat').value);
  const lon = parseFloat(document.getElementById('obsLon').value);
  const r = await api('/api/observer', {method:'PUT', body: JSON.stringify({latitude: lat, longitude: lon, auto_pause: document.getElementById('obsAutoPause').checked, pause_on_clouds: document.getElementById('obsPauseClouds').checked, limiting_magnitude: document.getElementById('obsLimMag').value === '' ? null : parseFloat(document.getElementById('obsLimMag').value)})});
  if (r && r.detail) { showToast(String(r.detail), 'err'); return; }
  showToast(t('sky.locationSaved'), 'ok');
  loadSky();
};
async function loadShowers() {
  const d = await api('/api/showers');
  const el = document.getElementById('skyShowers');
  if (!d || d.detail || !Array.isArray(d.active) || !d.active.length) {
    el.textContent = '';
    return;
  }
  el.textContent = '☄️ ' + t('sky.showers') + ': ' + d.active.slice(0, 4)
    .map((s) => s.name + ' (' + s.code + ', ZHR ' + s.zhr + ')').join(' · ');
}
async function loadSkyQuality() {
  const m = await api('/api/sky');
  const el = document.getElementById('skyQuality');
  if (!m || m.detail || !m.status) {
    el.textContent = '';
    return;
  }
  const icon = { clear: '✨', cloudy: '☁️', dawn: '🌅', daylight: '🌞', unknown: '❔' }[m.status] || '❔';
  const bits = [icon + ' ' + m.status];
  if (m.background != null) bits.push('bg ' + m.background);
  if (m.stars != null) bits.push('stars ' + m.stars);
  if (m.sqm_like != null) bits.push('SQM~' + m.sqm_like);
  if (m.stabilized) bits.push('🔒');
  el.textContent = t('sky.quality') + ': ' + bits.join(' · ');
}
async function loadZhr() {
  const d = await api('/api/zhr');
  const el = document.getElementById('skyZhr');
  if (!d || d.detail || d.zhr == null) {
    el.textContent = '—';
    return;
  }
  el.textContent = d.zhr + ' (' + (d.shower ? d.shower.code : '?') + ', alt ' + (d.radiant_altitude_deg ?? '?') + '°, lm ' + d.limiting_magnitude + ')';
}
loadSky();
loadShowers();
loadSkyQuality();
loadZhr();

function renderCamera(d) {
  document.getElementById('camSensorW').value = d.sensor_width_mm ?? '';
  document.getElementById('camSensorH').value = d.sensor_height_mm ?? '';
  document.getElementById('camFocal').value = d.focal_length_mm ?? '';
  document.getElementById('camRotation').value = d.rotation_deg ?? 0;
  document.getElementById('camRa').value = d.center_ra_deg ?? '';
  document.getElementById('camDec').value = d.center_dec_deg ?? '';
  const c = d.calibration || {};
  const fov = (c.fov_width_deg != null && c.fov_height_deg != null)
    ? c.fov_width_deg.toFixed(2) + '° × ' + c.fov_height_deg.toFixed(2) + '°'
    : '—';
  const scale = c.pixel_scale_px_per_deg != null ? c.pixel_scale_px_per_deg.toFixed(1) + ' px/°' : '— px/°';
  document.getElementById('camInfo').textContent = 'FOV: ' + fov + '  ·  ' + scale;
}
async function loadCamera() {
  const d = await api('/api/camera');
  if (!d || d.detail) return;
  renderCamera(d);
}
document.getElementById('camSave').onclick = async () => {
  const num = (id) => {
    const v = document.getElementById(id).value.trim();
    return v === '' ? null : parseFloat(v);
  };
  const r = await api('/api/camera', { method: 'PUT', body: JSON.stringify({
    sensor_width_mm: num('camSensorW'),
    sensor_height_mm: num('camSensorH'),
    focal_length_mm: num('camFocal'),
    rotation_deg: num('camRotation'),
    center_ra_deg: num('camRa'),
    center_dec_deg: num('camDec'),
  })});
  if (r && r.detail) { showToast(String(r.detail), 'err'); return; }
  showToast(t('cam.saved'), 'ok');
  renderCamera(r);
};
loadCamera();

// ---- Season analytics ----
async function loadAnalytics() {
  const days = parseInt(document.getElementById('analyticsDays').value, 10) || 0;
  const d = await api('/api/analytics/summary?days=' + days);
  const box = document.getElementById('analyticsPanel');
  box.innerHTML = '';
  if (!d || d.detail || !d.totals || !d.totals.events) {
    box.textContent = t('analytics.noData');
    return;
  }
  const tot = d.totals;
  const line = (txt, bold) => {
    const p = document.createElement('div');
    if (bold) p.style.fontWeight = '700';
    p.textContent = txt;
    box.appendChild(p);
    return p;
  };
  line(
    t('analytics.events') + ': ' + tot.events +
    ' · ' + t('multi.counted') + ': ' + tot.counted +
    ' · ' + t('analytics.nights') + ': ' + tot.nights +
    ' · ' + t('analytics.rate') + ': ' + (tot.rate_per_night ?? '—')
  );
  const table = (title, rows) => {
    if (!rows || !rows.length) return;
    const h = line(title, true);
    h.style.marginTop = '8px';
    for (const r of rows.slice(0, 10)) {
      const name = r.name ?? r.date ?? r.hour ?? '?';
      const count = r.counted ?? r.n ?? 0;
      line(name + ': ' + count);
    }
  };
  table(t('events.thClass'), d.by_class);
  table(t('analytics.topShowers'), d.top_showers);
  table(t('analytics.topCells'), d.top_cells);
  table(t('analytics.byNight'), d.by_date);
  const hours = d.by_hour || [];
  if (hours.length) {
    const h = line(t('analytics.byHour'), true);
    h.style.marginTop = '8px';
    const max = Math.max(...hours.map((x) => x.n));
    const pre = document.createElement('pre');
    pre.style.margin = '4px 0';
    pre.style.fontSize = '12px';
    pre.textContent = hours
      .map((x) => x.hour + ' ' + '█'.repeat(Math.max(1, Math.round(12 * x.n / max))) + ' ' + x.n)
      .join('\n');
    box.appendChild(pre);
  }
  document.getElementById('analyticsInfo').textContent =
    String(d.generated_at_utc || '').slice(0, 19).replace('T', ' ') + ' UTC';
}
document.getElementById('analyticsDays').addEventListener('change', loadAnalytics);
document.getElementById('analyticsRefresh').onclick = async () => {
  await api('/api/analytics/refresh', {method: 'POST'});
  loadAnalytics();
};
loadAnalytics();


// ---- Triangulation ----
document.getElementById('triCompute').onclick = async () => {
  const num = (id) => parseFloat(document.getElementById(id).value);
  const cam = (s) => ({
    latitude: num('tri' + s + 'Lat'),
    longitude: num('tri' + s + 'Lon'),
    altitude_m: num('tri' + s + 'Alt') || 0,
    azimuth_deg: num('tri' + s + 'Az'),
    center_altitude_deg: num('tri' + s + 'CenterAlt'),
    fov_width_deg: num('tri' + s + 'FovW') || 60,
    fov_height_deg: num('tri' + s + 'FovH') || 40,
  });
  const payload = {
    event_a: document.getElementById('triEventA').value.trim(),
    event_b: document.getElementById('triEventB').value.trim(),
    camera_a: cam('A'),
    camera_b: cam('B'),
  };
  const el = document.getElementById('triResult');
  if (!payload.event_a || !payload.event_b) { el.textContent = t('tri.hint'); return; }
  const r = await api('/api/triangulate', {method:'POST', body: JSON.stringify(payload)});
  if (r && r.detail) { el.textContent = '⚠ ' + r.detail; return; }
  el.textContent =
    'h ' + (r.start.altitude_m / 1000).toFixed(1) + ' km' +
    ' · Δ ' + (r.start.miss_distance_m / 1000).toFixed(2) + ' km' +
    ' · B ' + (r.start.baseline_m / 1000).toFixed(1) + ' km' +
    ' · ∠ ' + r.start.convergence_angle_deg + '°' +
    ' · L ' + (r.track_length_km ?? '—') + ' km';
};

// ---- Extra cameras ----
let _extraSeq = 0;
document.getElementById('extraStart').onclick = async () => {
  const src = document.getElementById('extraSource').value.trim();
  if (!src) return;
  _extraSeq += 1;
  const payload = {
    id: 'cam' + _extraSeq,
    source_type: document.getElementById('extraSourceType').value,
    source: src,
    live_mode: true,
    confidence_threshold: parseFloat(document.getElementById('confidence').value || '0.5'),
    provider: document.getElementById('provider').value,
  };
  const r = await api('/api/cameras/start', {method:'POST', body: JSON.stringify(payload)});
  if (r && r.detail) { showToast(String(r.detail), 'err'); return; }
  document.getElementById('extraSource').value = '';
  loadExtraCameras();
};
async function loadExtraCameras() {
  const d = await api('/api/cameras');
  const box = document.getElementById('extraList');
  box.innerHTML = '';
  const items = (d && d.items) || [];
  if (!items.length) {
    box.innerHTML = '<span class="muted">' + t('multi.empty') + '</span>';
    return;
  }
  for (const c of items) {
    const row = document.createElement('div');
    row.className = 'row';
    row.style.margin = '4px 0';
    const name = document.createElement('b');
    name.textContent = c.id;
    const src = document.createElement('span');
    src.className = 'muted';
    src.style.fontSize = '12px';
    src.textContent = c.source_type + ' · ' + c.source;
    const state = document.createElement('span');
    state.textContent = (c.running ? '● ' : '○ ') + (c.ingest_state || (c.running ? 'running' : 'stopped')) + ' · ' + t('multi.counted') + ' ' + c.counted;
    row.append(name, src, state);
    if (c.running) {
      const b = document.createElement('button');
      b.className = 'danger';
      b.textContent = t('source.stop');
      b.onclick = async () => { await api('/api/cameras/stop', {method:'POST', body: JSON.stringify({id: c.id})}); loadExtraCameras(); };
      row.appendChild(b);
    }
    box.appendChild(row);
  }
}
loadExtraCameras();
setInterval(loadExtraCameras, 3000);

// ---- Sound alerts ----
const alertPrefsKey = 'meteortrack.alertPrefs';
let alertPrefs = { enabled: false, mode: 'beep', volume: 0.5 };
try { Object.assign(alertPrefs, JSON.parse(localStorage.getItem(alertPrefsKey) || '{}')); } catch {}
function saveAlertPrefs() { try { localStorage.setItem(alertPrefsKey, JSON.stringify(alertPrefs)); } catch {} }
function syncAlertControls() {
  document.getElementById('alertSound').checked = !!alertPrefs.enabled;
  document.getElementById('alertMode').value = alertPrefs.mode;
  document.getElementById('alertVolume').value = alertPrefs.volume;
}
let _audioCtx = null;
function playAlert(text) {
  if (!alertPrefs.enabled) return;
  if (alertPrefs.mode === 'speak' && 'speechSynthesis' in window) {
    try {
      const u = new SpeechSynthesisUtterance(text || '');
      u.volume = Math.max(0, Math.min(1, alertPrefs.volume));
      window.speechSynthesis.cancel();
      window.speechSynthesis.speak(u);
    } catch {}
    return;
  }
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return;
    _audioCtx = _audioCtx || new Ctx();
    const osc = _audioCtx.createOscillator();
    const gain = _audioCtx.createGain();
    osc.frequency.value = 880;
    gain.gain.value = Math.max(0, Math.min(1, alertPrefs.volume)) * 0.15;
    osc.connect(gain);
    gain.connect(_audioCtx.destination);
    osc.start();
    osc.stop(_audioCtx.currentTime + 0.14);
  } catch {}
}
document.getElementById('alertSound').addEventListener('change', (ev) => {
  alertPrefs.enabled = ev.target.checked;
  saveAlertPrefs();
  if (alertPrefs.enabled) playAlert(document.getElementById('countText').textContent);
});
document.getElementById('alertMode').addEventListener('change', (ev) => {
  alertPrefs.mode = ev.target.value;
  saveAlertPrefs();
});
document.getElementById('alertVolume').addEventListener('input', (ev) => {
  alertPrefs.volume = parseFloat(ev.target.value);
  saveAlertPrefs();
});
syncAlertControls();

function connectWs() {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  const ws = new WebSocket(proto + '://' + location.host + '/ws' + (ACCESS_TOKEN ? '?token=' + encodeURIComponent(ACCESS_TOKEN) : ''));
  ws.onmessage = () => refresh();
  ws.onclose = () => setTimeout(connectWs, 1000);
  ws.onerror = () => { try { ws.close(); } catch {} };
}
(async function prefillInitialSource() {
  try {
    const d = await api('/api/initial-source');
    if (d && d.source && !document.getElementById('source').value) {
      sourceType = d.source_type || 'file';
      sourceByTab[sourceType] = d.source;
      document.getElementById('source').value = d.source;
      syncTabs();
    }
  } catch {}
})();
initI18n();
refreshProfiles();
refresh(); connectWs(); setInterval(refresh, 5000);
