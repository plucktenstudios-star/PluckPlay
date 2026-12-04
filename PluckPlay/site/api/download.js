const REPO = 'plucktenstudios-star/PluckPlay-Releases';
const FALLBACK = {
  apk: `https://github.com/${REPO}/releases/latest`,
  win: `https://github.com/${REPO}/releases/latest`,
  roku: `https://github.com/${REPO}/releases/latest`,
};

const MATCHERS = {
  apk: name => /^PluckPlay-Android-.*\.apk$/i.test(name),
  win: name => /^PluckPlay-.*-Windows-x64-Setup\.exe$/i.test(name),
  roku: name => /^PluckPlay-Roku-.*\.zip$/i.test(name),
};

export default async function handler(req, res) {
  const target = String(req.query?.target || 'apk').toLowerCase();
  const matcher = MATCHERS[target] || MATCHERS.apk;
  let destination = FALLBACK[target] || FALLBACK.apk;

  try {
    const response = await fetch(`https://api.github.com/repos/${REPO}/releases/latest`, {
      headers: {
        Accept: 'application/vnd.github+json',
        'User-Agent': 'PluckPlay-Download-Portal',
      },
      signal: AbortSignal.timeout(6000),
    });
    if (response.ok) {
      const release = await response.json();
      const assets = Array.isArray(release?.assets) ? release.assets : [];
      const found = assets.find(a => a?.state === 'uploaded' && matcher(String(a?.name || '')));
      if (found?.browser_download_url) {
        destination = found.browser_download_url;
      }
    }
  } catch {
    // Fallback para /releases/latest caso a API do GitHub falhe
  }

  res.setHeader('Cache-Control', 'public, s-maxage=300, stale-while-revalidate=600');
  res.redirect(302, destination);
}
