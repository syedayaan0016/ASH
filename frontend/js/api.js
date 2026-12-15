/* ASH API helper: DOM shortcut and authenticated fetch wrapper. */
  const $ = (id) => document.getElementById(id);

  // Progressive enhancement: advanced glass only where the WebView/browser
  // supports backdrop filters. The static fallback remains fully usable.
  const supportsGlass = Boolean(
    window.CSS && CSS.supports &&
    (CSS.supports('backdrop-filter', 'blur(1px)') ||
     CSS.supports('-webkit-backdrop-filter', 'blur(1px)'))
  );
  document.body.classList.add(supportsGlass ? 'lg-enhanced' : 'lg-static');
  async function api(path, options) {
    const token = document.querySelector('meta[name="ash-token"]')?.content;
    if (token && options && options.headers) {
      options.headers['X-ASH-Token'] = token;
    } else if (token) {
      options = { ...(options || {}), headers: { 'X-ASH-Token': token } };
    }
    const response = await fetch(path, options);
    let data;
    try { data = await response.json(); }
    catch { throw new Error('The local service returned an unreadable response.'); }
    if (!response.ok) throw new Error(data.error || data.reply || `Request failed (${response.status}).`);
    return data;
  }
