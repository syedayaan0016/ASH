/* Pre-paint theme restore: runs synchronously in <head> before the body is
   parsed, so a saved light preference never flashes dark. app.js keeps the
   body.light class and this html class in sync afterwards. */
try {
  if (localStorage.getItem('ash-theme') === 'light') {
    document.documentElement.classList.add('theme-light');
  }
  if (localStorage.getItem('ash-reduced-motion') === '1') {
    document.documentElement.classList.add('reduce-motion');
  }
} catch (error) { /* storage unavailable: stay with the dark default */ }
