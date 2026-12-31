const TRACKER_URL = 'http://127.0.0.1:8765/api/cookies/upload';

function toNetscapeLine(c) {
  const domain = c.domain || '';
  const includeSubdomains = domain.startsWith('.') ? 'TRUE' : 'FALSE';
  const path = c.path || '/';
  const secure = c.secure ? 'TRUE' : 'FALSE';
  const expiry = c.expirationDate ? Math.floor(c.expirationDate) : 0;
  return [domain, includeSubdomains, path, secure, expiry, c.name, c.value].join('\t');
}

function buildNetscapeTxt(cookies) {
  const seen = new Set();
  const lines = ['# Netscape HTTP Cookie File'];
  for (const c of cookies) {
    const key = `${c.domain}\t${c.path}\t${c.name}`;
    if (seen.has(key)) continue;
    seen.add(key);
    lines.push(toNetscapeLine(c));
  }
  return lines.join('\n') + '\n';
}

document.getElementById('sendBtn').addEventListener('click', async () => {
  const btn = document.getElementById('sendBtn');
  const status = document.getElementById('status');
  const token = document.getElementById('token').value.trim();

  btn.disabled = true;
  status.className = '';
  status.textContent = 'Reading cookies from browser...';

  try {
    const [yt, google] = await Promise.all([
      chrome.cookies.getAll({ domain: 'youtube.com' }),
      chrome.cookies.getAll({ domain: 'google.com' }),
    ]);
    const all = [...yt, ...google];
    if (!all.length) {
      throw new Error('No YouTube/Google cookies found. Sign into YouTube in Brave first.');
    }

    const content = buildNetscapeTxt(all);
    const headers = { 'Content-Type': 'application/json' };
    if (token) headers['Authorization'] = `Bearer ${token}`;

    const res = await fetch(TRACKER_URL, {
      method: 'POST',
      headers,
      body: JSON.stringify({ content }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `HTTP ${res.status}`);
    }

    const kb = ((data.size_bytes || content.length) / 1024).toFixed(1);
    status.className = 'ok';
    status.textContent = `Synced ${all.length} cookies (${kb} KB) to tracker. Select "Imported cookies.txt" and click Start.`;
  } catch (err) {
    status.className = 'err';
    status.textContent = String(err.message || err);
  } finally {
    btn.disabled = false;
  }
});
