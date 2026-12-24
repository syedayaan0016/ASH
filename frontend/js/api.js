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
    const merged = { ...(options || {}) };
    if (token) {
      merged.headers = { ...(merged.headers || {}), 'X-ASH-Token': token };
    }
    const response = await fetch(path, merged);
    let data;
    try { data = await response.json(); }
    catch (error) {
      // An aborted request must stay an AbortError so the UI can show
      // "stopped" instead of a connection error.
      if (error && error.name === 'AbortError') throw error;
      throw new Error('The local service returned an unreadable response.');
    }
    if (!response.ok) {
      const message = (data && (data.error || data.reply)) || `Request failed (${response.status}).`;
      throw new Error(message);
    }
    return data;
  }
