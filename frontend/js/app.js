async function clearSavedConversation() {
  await api('/api/conversation/clear', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirm: true }),
  });
  sessionStorage.removeItem('ash-conversation');
  $('messages').replaceChildren();
  addMessage('ash', 'Saved conversation history and this tab were cleared.');
}

async function exportConversation() {
  const saved = await api('/api/conversation/export');
  let browserHistory = [];
  try { browserHistory = JSON.parse(sessionStorage.getItem('ash-conversation') || '[]'); }
  catch { browserHistory = []; }
  const blob = new Blob([JSON.stringify({
    saved_history: saved.messages || [], browser_session: browserHistory,
  }, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url; link.download = 'ash-conversation-export.json';
  document.body.appendChild(link); link.click(); link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

  function setOrb(state, label) {
    document.querySelectorAll('.orb').forEach((orb) => {
      orb.dataset.state = state;
      if (orb.id === 'assistantOrb') {
        orb.setAttribute('aria-label', state === 'idle' ? 'ASH idle. Start live voice session' : 'ASH ' + state);
      }
    });
    setTextIfChanged($('orbStatus'), label);
    const liveLabel = $('liveStateLabel');
    if (liveLabel && typeof liveActive !== 'undefined' && liveActive) liveLabel.textContent = label;
  }

  function applyTheme(light) {
    document.body.classList.toggle('light', Boolean(light));
    document.documentElement.classList.toggle('theme-light', Boolean(light));
    const chrome = document.querySelector('meta[name="theme-color"]');
    if (chrome) chrome.setAttribute('content', light ? '#f3f6fc' : '#03050d');
    const toggle = $('themeToggle');
    if (toggle) toggle.textContent = light ? 'Switch to dark glass' : 'Switch to light glass';
    try { localStorage.setItem('ash-theme', light ? 'light' : 'dark'); } catch { /* Theme still changes for this session. */ }
    if (typeof window._ashSyncThemeSwitch === 'function') window._ashSyncThemeSwitch();
  }

  function applyReduceMotion(on) {
    document.body.classList.toggle('reduce-motion', Boolean(on));
    document.documentElement.classList.toggle('reduce-motion', Boolean(on));
    try { localStorage.setItem('ash-reduced-motion', on ? '1' : '0'); } catch { /* session-only */ }
  }
  try { if (localStorage.getItem('ash-reduced-motion') === '1') applyReduceMotion(true); } catch { /* session-only */ }

  const ASH_TOKEN = document.querySelector('meta[name="ash-token"]')?.content || '';
  const IS_LOOPBACK_HOST = ['127.0.0.1', 'localhost', '::1', '[::1]'].includes(location.hostname);
  // Static preview mode: no injected backend token (e.g. Cloudflare Pages static hosting).
  // This prevents misleading "live/private/local" behavior when no ASH backend exists.
  const STATIC_PREVIEW = !ASH_TOKEN || ASH_TOKEN === '__ASH_TOKEN__' || !IS_LOOPBACK_HOST;

  function previewNotice() {
    return 'Static UI preview: the local ASH backend is unavailable on this host. Run ASH locally for live features.';
  }

  function showStaticPreview() {
    if (!STATIC_PREVIEW) return;
    const banner = $('previewBanner');
    if (banner) banner.hidden = false;
    document.body.classList.add('static-preview');
    const net = $('networkStatus');
    if (net) net.textContent = 'Static preview · no local backend';
    const st = $('orbStatus');
    if (st) st.textContent = 'Preview mode (no backend)';
    const sidebarNote = $('sidebarNote');
    if (sidebarNote) sidebarNote.textContent = 'Static UI preview only. No local backend, no private session, and no data is processed here. Run ASH locally on your own device for real use.';
    // Disable actions that would imply a working/private local backend.
    ['send', 'voice', 'refresh', 'memorySend', 'personalitySave', 'razorpayPay'].forEach((id) => {
      const el = $(id); if (el) el.disabled = true;
    });
    const input = $('input'); if (input) { input.disabled = true; input.placeholder = 'Local backend unavailable in static preview'; }
    const mem = $('memoryCommand'); if (mem) { mem.disabled = true; mem.placeholder = 'Unavailable in static preview'; }
  }

  // Phase 2 relocation (SAGE): status-panel contents move into the Home status
  // strip; Personality/Tools panels and the pay button move into Settings on
  // demand and restore to the sidebar when leaving Settings. IDs/flows intact.
  const PANEL_MOVES = [['panelSystem', 'homeStatusSystem'], ['panelAgent', 'homeStatusAgent'], ['panelTrace', 'homeStatusTrace'], ['panelPulse', 'homeStatusPulse']];
  for (const [panelId, mountId] of PANEL_MOVES) {
    const panel = document.getElementById(panelId);
    const mount = document.getElementById(mountId);
    if (panel && mount) { [...panel.childNodes].forEach((n) => mount.appendChild(n)); panel.remove(); }
  }
  const personalityPanel = $('panelPersonality');
  const toolsPanel = $('panelTools');
  const payBtnEl = $('razorpayPay');
  const PANEL_HOMES = [personalityPanel, toolsPanel, payBtnEl]
    .map((el) => (el ? [el, el.parentElement, el.nextElementSibling] : null)).filter(Boolean);
  function restoreSidebarPanels() {
    for (const [el, parent, next] of PANEL_HOMES) {
      if (!el || !parent) continue;
      if (next && next.parentNode === parent) parent.insertBefore(el, next);
      else parent.appendChild(el);
    }
  }

  // Single privacy-copy source feeding both Settings and About (SAGE Phase 2).
  const PRIVACY_POLICY_LINES = [
    'ASH is a single-user local app. Memory, recent conversation context, image prompts/history/files, and app preferences are stored on this device. Local files are not encrypted.',
    'Conversation context is kept in a local file for follow-up replies until you clear it in Settings. Browser tab history is also kept in session storage until you clear it or close the tab.',
    'Configured external AI providers may receive the current message and relevant context, including promoted memory, when a request is routed to them. Local-only mode prevents text-provider egress. Image generation uses a cloud provider and is sent only after the explicit consent checkbox.',
    'Provider keys stay on the backend and are never sent to the browser.',
    'No analytics, no advertising SDKs, and no tracking cookies are built into this local interface.',
    'Retention: saved chat, memory, and image records remain until you delete them. Export or delete conversation in Settings; edit/delete memory in Memory; delete generated images in Images. Browser preferences can be removed from browser storage.',
    'The loopback session token prevents ordinary cross-site browser requests. It does not defend against other software running on the same device.',
    'This local notice is not a legal compliance claim. Any public operator must provide its identity, contact, purposes, legal basis, retention schedule, and privacy-request process after qualified legal review.',
  ];

  // Per-endpoint structured-card field order (SAGE Phase 1). Allowlisted scalar
  // fields render first as label/value rows; any remaining scalar fields follow,
  // and nested values render inside a JSON <details>, so no field that the old
  // JSON dump showed can silently disappear.
  const CARD_FIELDS = {
    workers: ['state', 'title', 'started_at', 'finished_at', 'thread_alive'],
    tasks: ['status', 'title', 'description', 'created_at', 'updated_at'],
    jobs: ['status', 'desired_status', 'title', 'created_at', 'updated_at', 'error'],
    proposals: ['decision', 'file', 'title', 'path', 'created_at', 'updated_at'],
  };
  const CARD_TITLE_KEYS = new Set(['title', 'name', 'id', 'file', 'path']);

  function fieldRow(content, label, value) {
    const row = document.createElement('div'); row.className = 'trace-row';
    const name = document.createElement('span'); name.textContent = label;
    const val = document.createElement('span'); val.textContent = value;
    row.append(name, val); content.appendChild(row);
  }

  function renderObjectFields(content, obj, kind) {
    const order = CARD_FIELDS[kind] || [];
    const keys = [
      ...order.filter((key) => key in obj),
      ...Object.keys(obj).filter((key) => !order.includes(key)),
    ];
    for (const key of keys) {
      if (CARD_TITLE_KEYS.has(key)) continue;
      const value = obj[key];
      if (value === null || value === undefined) continue;
      const label = key.replace(/_/g, ' ');
      if (typeof value === 'object') {
        const det = document.createElement('details');
        const sum = document.createElement('summary'); sum.textContent = label;
        const pre = document.createElement('pre'); pre.textContent = JSON.stringify(value, null, 2);
        det.append(sum, pre); content.appendChild(det);
      } else {
        fieldRow(content, label, String(value));
      }
    }
  }

  function card(title, detail, kind) {
    const node = document.createElement('article');
    node.className = 'data-card';
    const heading = document.createElement('h3'); heading.textContent = title; node.appendChild(heading);
    if (typeof detail === 'string') {
      const content = document.createElement('pre');
      content.textContent = detail;
      node.appendChild(content);
    } else if (Array.isArray(detail) && detail.every((e) => Array.isArray(e) && e.length === 2)) {
      const content = document.createElement('div');
      detail.forEach(([label, value]) => fieldRow(content, String(label), String(value ?? '')));
      node.appendChild(content);
    } else if (Array.isArray(detail)) {
      const content = document.createElement('pre');
      content.textContent = detail.join('\n\n');
      node.appendChild(content);
    } else if (detail && typeof detail === 'object') {
      const content = document.createElement('div');
      renderObjectFields(content, detail, kind);
      node.appendChild(content);
    }
    return node;
  }

  function sogBtn(label, cls) {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'sog-btn ' + (cls || ''); b.textContent = label; return b;
  }
  // Announce status changes only; the #workspace live region must not be
  // re-announced every 60s refresh with identical text.
  function setTextIfChanged(el, text) {
    if (!el || el.textContent === text) return;
    el.textContent = text;
  }
  async function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text); return true;
    }
    const previousFocus = document.activeElement;
    const ta = document.createElement('textarea'); ta.value = text; ta.style.position='fixed'; ta.style.opacity='0';
    document.body.appendChild(ta); ta.focus(); ta.select();
    let ok = false; try { ok = document.execCommand('copy'); } catch { ok = false; } ta.remove();
    if (previousFocus && typeof previousFocus.focus === 'function') {
      previousFocus.focus({ preventScroll: true });
    }
    return ok;
  }
  function setFeedback(el, msg, kind) {
    if (!el) return; el.textContent = msg; el.className = 'sog-feedback ' + (kind || '');
  }
  function pulseState(btn, state, label, ms) {
    if (!btn) return; btn.dataset.state = state; if (label) btn.textContent = label;
    window.clearTimeout(btn._sogTimer);
    btn._sogTimer = window.setTimeout(() => { btn.dataset.state = ''; btn.textContent = btn.dataset.label || label || btn.textContent; }, ms || 1600);
  }
  function wireCopyButton(btn, getText, feedback) {
    btn.dataset.label = btn.textContent;
    btn.addEventListener('click', async () => {
      const text = String(getText() || '').trim();
      if (!text) { setFeedback(feedback, 'Nothing to copy yet.', 'bad'); pulseState(btn,'','No content',1200); return; }
      try {
        const ok = await copyText(text);
        if (!ok) throw new Error('copy-failed');
        pulseState(btn, 'done', 'Copied', 1400); setFeedback(feedback, 'Copied to clipboard.', 'good');
      } catch (e) { pulseState(btn, '', 'Copy failed', 1400); setFeedback(feedback, 'Copy failed. You can select and copy manually.', 'bad'); }
    });
  }
  function wireShareButton(btn, getPayload, feedback) {
    btn.dataset.label = btn.textContent;
    btn.addEventListener('click', async () => {
      const payload = getPayload() || {};
      const text = String(payload.text || '').trim();
      if (!text) { setFeedback(feedback, 'Nothing to share yet.', 'bad'); return; }
      try {
        if (navigator.share) {
          await navigator.share({ title: payload.title || 'ASH', text });
          pulseState(btn,'done','Shared',1400); setFeedback(feedback,'Share sheet opened.', 'good');
        } else {
          const ok = await copyText(text);
          if (!ok) throw new Error('copy-failed');
          pulseState(btn,'done','Copied link/text',1400); setFeedback(feedback,'Sharing unavailable here; copied instead.', 'good');
        }
      } catch (e) {
        if (e && e.name === 'AbortError') { setFeedback(feedback,'Share cancelled.', ''); return; }
        setFeedback(feedback,'Share failed.', 'bad');
      }
    });
  }
  function setVoiceUi(state, label) {
    const w = $('voiceWave'); const s = $('voiceState');
    if (w) w.classList.toggle('live', state === 'listening');
    if (s) { s.textContent = label; s.className = 'sog-voice-status ' + (state === 'sent' ? 'good' : ''); }
    const btn = $('voice');
    if (btn) btn.setAttribute('aria-label', state === 'listening' ? 'Stop voice input' : 'Start voice input');
  }
  function getLastAshReply() {
    const rows = Array.from(document.querySelectorAll('.msg.ash .bubble'));
    return rows.length ? rows[rows.length - 1].textContent || '' : '';
  }

  const copyLastBtn = $('copyLastReply');
  const shareLastBtn = $('shareLastReply');
  const chatFeedback = $('chatActionFeedback');
  if (copyLastBtn) wireCopyButton(copyLastBtn, getLastAshReply, chatFeedback);
  if (shareLastBtn) wireShareButton(shareLastBtn, () => ({ title: 'ASH reply', text: getLastAshReply() }), chatFeedback);


  function memoryDeleteButton(item, className, withLabel) {
    const remove = document.createElement('button');
    remove.className = className;
    if (withLabel) remove.dataset.label = 'Delete';
    remove.textContent = 'Delete';
    remove.addEventListener('click', () => {
      if (remove.dataset.confirm === '1') { runMemory('delete ' + item.id); return; }
      remove.dataset.confirm = '1';
      remove.dataset.state = 'confirm';
      remove.textContent = 'Confirm delete';
      window.clearTimeout(remove._t);
      remove._t = window.setTimeout(() => {
        remove.dataset.confirm = ''; remove.dataset.state = ''; remove.textContent = 'Delete';
      }, 2500);
    });
    return remove;
  }

  function memoryActions(item, node, options) {
    const actions = document.createElement('div');
    if (options.editable) {
      const edit = document.createElement('button'); edit.textContent = 'Edit';
      edit.addEventListener('click', () => {
        if (node.querySelector('.memory-edit')) return;
        const editor = document.createElement('textarea'); editor.className = 'memory-edit';
        editor.maxLength = 2000; editor.value = item.content || ''; editor.setAttribute('aria-label', 'Edit memory');
        const save = document.createElement('button'); save.textContent = 'Save memory';
        save.addEventListener('click', () => {
          const content = editor.value.trim();
          if (content) runMemory('update ' + item.id + ' ' + content);
        });
        const cancel = document.createElement('button'); cancel.textContent = 'Cancel edit';
        cancel.addEventListener('click', () => { editor.remove(); save.remove(); cancel.remove(); });
        node.append(editor, save, cancel); editor.focus();
      });
      actions.appendChild(edit);
    }
    if (!item.promoted) {
      const promote = document.createElement('button');
      if (options.promoteClass) promote.className = options.promoteClass;
      promote.textContent = 'Promote';
      promote.addEventListener('click', () => runMemory('promote ' + item.id));
      actions.appendChild(promote);
    }
    actions.appendChild(memoryDeleteButton(item, options.deleteClass, options.deleteWithLabel));
    return actions;
  }

  function renderWorkspaceMemories(items, query) {
    const list = $('workspaceMemories');
    if (!list) return;
    if (!Array.isArray(items)) {
      list.replaceChildren();
      list.appendChild(card('Loading memories…', 'Waiting for the first memory list.'));
      return;
    }
    // Skip a rebuild when the visible data is unchanged; a 60s refresh must
    // not wipe in-progress edits or pending delete confirmations.
    const signature = JSON.stringify([
      query || '',
      (items || []).map((item) => [item.id, item.category, item.content, item.promoted])
    ]);
    if (list.dataset.renderSignature === signature) return;
    list.dataset.renderSignature = signature;
    list.replaceChildren();
    const matches = items.filter((item) => (item.content || '').toLowerCase().includes((query || '').toLowerCase()));
    if (!matches.length) { list.appendChild(card('No matching memories', 'Try another search or add a memory above.')); return; }
    matches.forEach((item) => {
      const node = card((item.category || 'general') + (item.promoted ? ' · active' : ' · held'), item.content || '');
      node.appendChild(memoryActions(item, node, {
        editable: true, promoteClass: '', deleteClass: 'sog-btn bad', deleteWithLabel: true,
      }));
      list.appendChild(node);
    });
  }

  let screenRenderToken = 0;
  function currentScreenIs(name, token) {
    return document.body.dataset.screen === name && token === screenRenderToken;
  }

  function showScreen(name) {
    if (liveActive) stopLive();
    screenRenderToken += 1;
    const chat = document.querySelector('main.chat');
    const workspace = $('workspace');
    document.querySelectorAll('[data-screen]').forEach((button) => {
      if (button.dataset.screen === name) button.setAttribute('aria-current', 'page');
      else button.removeAttribute('aria-current');
    });
    chat.hidden = name !== 'chat'; workspace.hidden = name === 'chat';
    document.body.dataset.screen = name;
    if (name !== 'settings') restoreSidebarPanels();
    if (name === 'chat') return;
    const titles = { memory: 'Memory Centre', agents: 'Agent Workspace', automation: 'Automation Centre', tasks: 'Tasks', images: 'Image Studio', settings: 'Settings', about: 'About, Privacy & Legal' };
    setTextIfChanged($('workspaceTitle'), titles[name] || 'ASH');
    $('workspaceTitle')?.focus({ preventScroll: true });
    const help = {
      memory: 'Persistent memory is separate from temporary conversation history. Search, edit, promote, and delete saved items here.',
      agents: 'Worker lifecycle from the local backend. No simulated agents or progress are shown.',
      automation: 'Live job history and proposal decisions. Starting a run remains an explicit developer CLI action.',
      tasks: 'Create persistent pending tasks and review their live status. Starting development runs remains an explicit CLI action.',
      images: 'Generated files and image history are stored in unencrypted local storage. A selected external provider may receive the prompt.',
      settings: 'Local privacy and interface preferences.',
      about: 'Truthful product, privacy, and data-handling information for this local beta build. Legal/compliance review is still required for deployed services.',
    };
    setTextIfChanged($('workspaceHelp'), help[name] || 'Live data from this ASH instance.');
    const box = $('workspaceData'); box.replaceChildren();
    if (name === 'memory') {
      const form = document.createElement('form'); form.className = 'memory-form';
      const searchWrap = document.createElement('div'); searchWrap.className='sog-search'; searchWrap.style.marginBottom='10px';
      const searchIcon = document.createElement('span'); searchIcon.className='sog-search-icon'; searchIcon.innerHTML='<svg class="ic" aria-hidden="true"><use href="#i-search"/></svg>';
      const search = document.createElement('input'); search.id = 'memorySearch'; search.placeholder = 'Live search memories…'; search.setAttribute('aria-label', 'Search saved memories');
      searchWrap.append(searchIcon, search);
      const command = document.createElement('input'); command.id = 'memoryWorkspaceCommand'; command.placeholder = 'on / off / add general <memory>'; command.maxLength = 240; command.setAttribute('aria-label', 'Memory command');
      const submit = document.createElement('button'); submit.className='sog-btn primary'; submit.textContent = 'Run memory command';
      form.append(command, submit);
      const status = document.createElement('p'); status.id = 'memoryWorkspaceStatus'; status.className = 'note';
      status.setAttribute('role', 'status');
      box.appendChild(searchWrap); box.appendChild(form); box.appendChild(status);
      const list = document.createElement('div'); list.id = 'workspaceMemories'; list.className = 'data-list'; box.appendChild(list);
      search.addEventListener('input', () => renderWorkspaceMemories(window.ashMemories || [], search.value));
      form.addEventListener('submit', (event) => { event.preventDefault(); if (command.value.trim()) runMemory(command.value.trim()); });
      renderWorkspaceMemories(window.ashMemories || [], '');
    } else if (name === 'settings') {
      const controls = document.createElement('section'); controls.className='sog-card';
      controls.innerHTML = '<div class="sog-label">Smoked Optical Glass controls</div>';
      const grid = document.createElement('div'); grid.className='sog-grid';

      // Theme switch (solar/lunar)
      const themeComp = document.createElement('div'); themeComp.className='sog-component';
      themeComp.innerHTML = '<h3>Solar / lunar theme</h3><p>Switches ASH theme. Preference is saved on this device.</p>';
      const themeLabel = document.createElement('label'); themeLabel.className='sog-switch';
      const themeInput = document.createElement('input'); themeInput.type='checkbox'; themeInput.id='sogThemeSwitch'; themeInput.checked = !document.body.classList.contains('light');
      const track = document.createElement('span'); track.className='sog-switch-track'; const thumb=document.createElement('span'); thumb.className='sog-switch-thumb'; thumb.innerHTML='<svg class="ic" aria-hidden="true"><use href="#i-sun"/></svg>'; track.appendChild(thumb);
      const meta = document.createElement('span'); meta.className='sog-switch-meta'; meta.innerHTML='<b id="sogThemeName">Lunar glass</b><span id="sogThemeHint">Dark smoked optical mode</span>';
      themeLabel.append(themeInput, track, meta);
      themeInput.addEventListener('change', () => { applyTheme(!themeInput.checked); syncThemeSwitch(); });
      themeComp.appendChild(themeLabel); grid.appendChild(themeComp);
      const motionComp = document.createElement('div'); motionComp.className = 'sog-component';
      motionComp.innerHTML = '<h3>Reduce motion</h3><p>Stops interface animation on this device. The system preference still applies.</p>';
      const motionLabel = document.createElement('label'); motionLabel.className = 'sog-switch';
      const motionInput = document.createElement('input'); motionInput.type = 'checkbox'; motionInput.id = 'reduceMotionSwitch';
      motionInput.checked = document.body.classList.contains('reduce-motion');
      const motionTrack = document.createElement('span'); motionTrack.className = 'sog-switch-track';
      const motionMeta = document.createElement('span'); motionMeta.className = 'sog-switch-meta';
      motionMeta.innerHTML = '<b>Reduce motion</b><span>Calm, static interface</span>';
      motionInput.addEventListener('change', () => applyReduceMotion(motionInput.checked));
      motionLabel.append(motionInput, motionTrack, motionMeta); motionComp.appendChild(motionLabel); grid.appendChild(motionComp);

      // Elastic volume control (real: controls browser TTS volume when used; saved locally)
      const volComp = document.createElement('div'); volComp.className='sog-component';
      volComp.innerHTML = '<h3>Elastic volume</h3><p>Controls voice reply volume for browser speech output (saved on device). Native/unsupported playback may ignore this.</p>';
      const volWrap = document.createElement('div'); volWrap.className='sog-volume';
      const volIcon = document.createElement('span'); volIcon.className='vol-icon'; volIcon.innerHTML='<svg class="ic" aria-hidden="true"><use href="#i-volume"/></svg>';
      const vol = document.createElement('input'); vol.type='range'; vol.min='0'; vol.max='100'; vol.value=String(Number(localStorage.getItem('ash-tts-volume') ?? 80)); vol.className='sog-slider'; vol.id='ttsVolumeSlider'; vol.setAttribute('aria-label', 'Voice reply volume');
      const volOut = document.createElement('output'); volOut.id='ttsVolumeOut';
      const syncVol = ()=>{ const v=Number(vol.value); vol.style.setProperty('--p', v+'%'); volOut.textContent=v+'%'; localStorage.setItem('ash-tts-volume', String(v)); window.ashTtsVolume = v/100; volIcon.style.opacity = String(0.35 + 0.65 * (v / 100)); };
      vol.addEventListener('input', syncVol); syncVol();
      volWrap.append(volIcon, vol, volOut); volComp.appendChild(volWrap); grid.appendChild(volComp);

      // Sliding control: text size (real local UI preference)
      const textComp = document.createElement('div'); textComp.className='sog-component';
      textComp.innerHTML = '<h3>Text size</h3><p>Sliding control for readable UI text size (saved on device).</p>';
      const textWrap = document.createElement('div'); textWrap.className='sog-volume';
      const textIcon=document.createElement('span'); textIcon.className='vol-icon'; textIcon.textContent='A';
      const textRange = document.createElement('input'); textRange.type='range'; textRange.min='90'; textRange.max='120'; textRange.value=String(Number(localStorage.getItem('ash-ui-text')||100)); textRange.className='sog-slider'; textRange.id='uiTextSizeSlider'; textRange.setAttribute('aria-label', 'Text size');
      const textOut = document.createElement('output');
      const syncText = ()=>{ const v=Number(textRange.value); textRange.style.setProperty('--p', ((v-90)/30*100)+'%'); textOut.textContent=v+'%'; document.documentElement.style.zoom = String(v/100); localStorage.setItem('ash-ui-text', String(v)); };
      textRange.addEventListener('input', syncText); syncText();
      textWrap.append(textIcon,textRange,textOut); textComp.appendChild(textWrap); grid.appendChild(textComp);

      // Cart-style increment/decrement: memory list limit (real)
      const stepComp = document.createElement('div'); stepComp.className='sog-component';
      stepComp.innerHTML = '<h3>Memory list limit</h3><p>Cart-style +/- controls how many saved memories are shown in the sidebar list.</p>';
      const stepper = document.createElement('div'); stepper.className='sog-stepper';
      const minus=sogBtn('−',''); minus.setAttribute('aria-label','Show fewer memories');
      const val=document.createElement('div'); val.className='sog-step-value'; val.setAttribute('aria-live', 'polite');
      const plus=sogBtn('+',''); plus.setAttribute('aria-label','Show more memories');
      const getLimit=()=>Math.max(3, Math.min(20, Number(localStorage.getItem('ash-memory-limit')||8)));
      const renderLimit=()=>{ const v=getLimit(); val.innerHTML = String(v) + '<small>ITEMS</small>'; window.ashMemoryLimit=v; minus.disabled = v <= 3; plus.disabled = v >= 20; };
      minus.addEventListener('click', ()=>{ localStorage.setItem('ash-memory-limit', String(getLimit()-1)); renderLimit(); renderMemory(window.ashMemories||[]); });
      plus.addEventListener('click', ()=>{ localStorage.setItem('ash-memory-limit', String(getLimit()+1)); renderLimit(); renderMemory(window.ashMemories||[]); });
      renderLimit();
      stepper.append(minus,val,plus); stepComp.appendChild(stepper); grid.appendChild(stepComp);

      // Copy/share real actions
      const shareComp = document.createElement('div'); shareComp.className='sog-component';
      shareComp.innerHTML = '<h3>Share / copy latest reply</h3><p>Uses the real latest ASH reply. Share uses system share when available; otherwise copies.</p>';
      const shareRow=document.createElement('div'); shareRow.className='sog-row';
      const copyB=sogBtn('Copy reply',''); const shareB=sogBtn('Share','primary'); const fb=document.createElement('div'); fb.className='sog-feedback'; fb.setAttribute('role', 'status');
      wireCopyButton(copyB, getLastAshReply, fb); wireShareButton(shareB, ()=>({title:'ASH reply', text:getLastAshReply()}), fb);
      shareRow.append(copyB,shareB); shareComp.append(shareRow,fb); grid.appendChild(shareComp);

      // Delete/clear confirm
      const clearComp = document.createElement('div'); clearComp.className='sog-component';
      clearComp.innerHTML = '<h3>Delete confirmation</h3><p>Clears saved conversation history and this tab after confirmation. Saved memory is kept.</p>';
      const clearRow=document.createElement('div'); clearRow.className='sog-row';
      const clearB=sogBtn('Clear saved conversation','bad'); clearB.dataset.label='Clear saved conversation';
      const clearFb=document.createElement('div'); clearFb.className='sog-feedback'; clearFb.setAttribute('role', 'status');
      clearB.addEventListener('click', async ()=>{
        if (clearB.dataset.confirm==='1') {
          clearB.disabled = true;
          try {
            await clearSavedConversation();
            clearB.dataset.confirm=''; clearB.dataset.state='done'; clearB.textContent='Cleared'; setFeedback(clearFb,'Saved conversation history cleared.','good');
          } catch (error) { setFeedback(clearFb, error.message || 'Could not clear conversation history.','bad'); }
          clearB.disabled = false;
          window.setTimeout(()=>{ clearB.dataset.state=''; clearB.textContent=clearB.dataset.label; }, 1600);
        } else {
          clearB.dataset.confirm='1'; clearB.dataset.state='confirm'; clearB.textContent='Confirm clear';
          setFeedback(clearFb,'Press again to delete saved conversation history. Saved memory is kept.','');
          window.clearTimeout(clearB._t); clearB._t=window.setTimeout(()=>{ clearB.dataset.confirm=''; clearB.dataset.state=''; clearB.textContent=clearB.dataset.label; setFeedback(clearFb,'',''); }, 2500);
        }
      });
      clearRow.appendChild(clearB); clearComp.append(clearRow,clearFb); grid.appendChild(clearComp);

      controls.appendChild(grid); box.appendChild(controls);

      function syncThemeSwitch(){
        const dark = !document.body.classList.contains('light');
        const sw=$('sogThemeSwitch'); if(sw) sw.checked=dark;
        const n=$('sogThemeName'); if(n) n.textContent = dark ? 'Lunar glass' : 'Solar glass';
        const h=$('sogThemeHint'); if(h) h.textContent = dark ? 'Dark smoked optical mode' : 'Light glass mode';
        const thumbEl = sw?.parentElement?.querySelector('.sog-switch-thumb'); if(thumbEl) thumbEl.innerHTML = dark ? '<svg class="ic" aria-hidden="true"><use href="#i-moon"/></svg>' : '<svg class="ic" aria-hidden="true"><use href="#i-sun"/></svg>';
      }
      syncThemeSwitch();
      window._ashSyncThemeSwitch = syncThemeSwitch;

      if (!STATIC_PREVIEW) {
        const toggle = document.createElement('button'); toggle.id = 'memoryToggle'; toggle.className='sog-btn'; toggle.textContent = 'Loading memory setting…';
        toggle.addEventListener('click', () => runMemory(toggle.dataset.enabled === 'true' ? 'off' : 'on'));
        box.appendChild(toggle);
      }
      const exportBtn = document.createElement('button'); exportBtn.textContent = 'Export my memory (JSON)';
      exportBtn.addEventListener('click', async () => {
        if (STATIC_PREVIEW) { addMessage('ash', previewNotice()); return; }
        try {
          const token = document.querySelector('meta[name="ash-token"]')?.content || '';
          const res = await fetch('/api/memory/export', { headers: { 'X-ASH-Token': token } });
          if (!res.ok) throw new Error('Export unavailable (' + res.status + ')');
          const blob = await res.blob(); const url = URL.createObjectURL(blob);
          const a = document.createElement('a'); a.href = url; a.download = 'ash-memory-export.json';
          document.body.appendChild(a); a.click(); a.remove();
          window.setTimeout(() => URL.revokeObjectURL(url), 1000);
          addMessage('ash', 'Memory export downloaded.');
        } catch (error) { addMessage('ash', 'Export error: ' + error.message); }
      });
      if (!STATIC_PREVIEW) box.appendChild(exportBtn);
      const exportChatBtn = document.createElement('button');
      exportChatBtn.textContent = 'Export conversation (JSON)';
      exportChatBtn.addEventListener('click', () => exportConversation().catch((error) => {
        addMessage('ash', error.message || 'Conversation export unavailable.');
      }));
      if (!STATIC_PREVIEW) box.appendChild(exportChatBtn);
      if (STATIC_PREVIEW) {
        box.appendChild(card('Static preview', previewNotice() + ' Memory export, live status, and backend settings are unavailable here.'));
        box.appendChild(card('About this preview', 'This page shows the ASH UI shell only. It does not prove a private/local session on this host and does not process your data.'));
        return;
      }
      box.appendChild(card('Privacy', PRIVACY_POLICY_LINES));
      box.appendChild(card('Your data controls', 'Export: use “Export my memory (JSON)” and “Export conversation (JSON)”. Delete: remove items in Memory, or run `/memory delete <ID>` / disable memory; clear saved chat below. Account deletion: ASH has no cloud account in this local build; local data is stored in the ASH memory/ folder on this device and can be removed by the operator. Data-retention/legal requests for a deployed service must be handled by that service operator.'));
      box.appendChild(card('Terms & disclosures', 'Local-first beta software provided as-is; no warranty. AI responses can be wrong—verify important output. Quotas/rate limits depend on the provider you configure; ASH shows provider status but cannot guarantee third-party availability. Payments are optional and handled by the configured payment provider; ASH does not store card data. No compliance certification is claimed by this UI.'));
      const clear = document.createElement('button'); clear.textContent = 'Clear saved conversation';
      clear.addEventListener('click', async () => {
        if (clear.dataset.confirm === '1') {
          clear.disabled = true;
          try {
            await clearSavedConversation();
            clear.dataset.confirm = ''; clear.textContent = 'Clear saved conversation';
          } catch (error) {
            addMessage('ash', error.message || 'Could not clear conversation history.');
          } finally { clear.disabled = false; }
        } else {
          clear.dataset.confirm = '1'; clear.textContent = 'Confirm clear conversation';
          window.clearTimeout(clear._t);
          clear._t = window.setTimeout(() => {
            clear.dataset.confirm = ''; clear.textContent = 'Clear saved conversation';
          }, 2500);
        }
      });
      box.appendChild(clear);
      const paymentsCard = card('Payments', 'Loading payment status\u2026');
      box.appendChild(paymentsCard);
      api('/api/payments/config').then((cfg) => {
        if (!currentScreenIs('settings', screenRenderToken)) return;
        paymentsCard.replaceChildren();
        const payHeading = document.createElement('h3'); payHeading.textContent = 'Payments'; paymentsCard.appendChild(payHeading);
        const payBody = document.createElement('div');
        fieldRow(payBody, 'provider', cfg.provider || 'not configured');
        fieldRow(payBody, 'currency', cfg.currency || '\u2014');
        fieldRow(payBody, 'amount', `${cfg.currency || ''} ${((cfg.amount_minor || 0) / 100).toFixed(2)}`);
        fieldRow(payBody, 'razorpay keys', cfg.razorpay_key_set ? 'configured' : 'not configured');
        fieldRow(payBody, 'webhooks', cfg.razorpay_webhook_set ? 'configured' : 'not configured');
        fieldRow(payBody, 'mode', cfg.live ? 'live' : 'test');
        paymentsCard.appendChild(payBody);
      }).catch(() => {
        if (!currentScreenIs('settings', screenRenderToken)) return;
        const pre = paymentsCard.querySelector('pre');
        if (pre) pre.textContent = 'Payment status unavailable.';
      });
      if (payBtnEl) box.appendChild(payBtnEl);
      if (personalityPanel) box.appendChild(personalityPanel);
      if (toolsPanel) box.appendChild(toolsPanel);
      const aboutToken = screenRenderToken;
      api('/api/about').then((about) => {
        if (!currentScreenIs('settings', aboutToken)) return;
        box.appendChild(card('About ASH', about));
        const contact = document.createElement('p'); contact.className = 'note';
        contact.textContent = `© ${new Date().getFullYear()} ${about.name || 'ASH'} · ${about.version || ''} · ${about.contact || ''}`;
        box.appendChild(contact);
      }).catch(() => {
        if (!currentScreenIs('settings', aboutToken)) return;
        const contact = document.createElement('p'); contact.className = 'note';
        contact.textContent = `© ${new Date().getFullYear()} ASH · local beta build`;
        box.appendChild(contact);
      });
      refresh();
    } else if (name === 'about') {
      if (STATIC_PREVIEW) {
        box.replaceChildren();
        box.appendChild(card('Static UI preview', [
          'This hosted page is a static UI shell only. The local ASH backend is unavailable here.',
          'No chat, memory, tasks, images, payments, export, or live status are active on this host.',
          'This preview does not create a private local ASH session and does not process your data.',
          'For real local-first use, run ASH on your own device.',
        ]));
        box.appendChild(card('Product note', 'ASH itself is designed as local-first software. That guarantee applies to a local ASH install you control, not to this static preview host.'));
        return;
      }
      box.appendChild(card('Loading', 'Reading local app information…'));
      const aboutToken = screenRenderToken;
      api('/api/about').then((about) => {
        if (!currentScreenIs('about', aboutToken)) return;
        box.replaceChildren();
        box.appendChild(card('About ASH', [
          ['Name', about.name || 'ASH'],
          ['Version', about.version || ''],
          ['Release', about.release || ''],
          ['Developer', about.developer || ''],
          ['License', about.license || 'See LICENSE'],
          ['Data location', about.data_storage || 'Local device storage'],
        ]));
        const contact = about.contact || '';
        const contactCard = document.createElement('div'); contactCard.className = 'lg-card';
        const b = document.createElement('b'); b.textContent = 'Contact'; contactCard.appendChild(b);
        const p = document.createElement('div');
        if (/^https?:\/\//i.test(contact) || /^mailto:/i.test(contact)) {
          const a = document.createElement('a'); a.href = contact; a.textContent = contact; a.rel = 'noopener'; p.appendChild(a);
        } else if (/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(contact)) {
          const a = document.createElement('a'); a.href = 'mailto:' + contact; a.textContent = contact; p.appendChild(a);
        } else {
          p.textContent = contact || 'Set by the operator/deployer. No contact is bundled in this build.';
        }
        contactCard.appendChild(p); box.appendChild(contactCard);
        box.appendChild(card('Privacy policy (local beta)', PRIVACY_POLICY_LINES));
        box.appendChild(card('Terms of service (local beta)', [
          'ASH is local beta software provided as-is, without a warranty. AI output can be wrong; verify important results and do not treat it as professional advice.',
          'Review AI-generated code and automation proposals. ASH requires explicit approval before applying a proposal; you are responsible for actions you approve.',
          'Optional configured support payments are one-time; ASH does not offer subscriptions in this build. The amount and currency are shown before checkout. Checkout and card handling are performed by the configured provider.',
          'No compliance certification is claimed by this UI.',
          'Cancel before submitting payment to avoid a charge. Post-payment refund requests depend on the payment provider and applicable terms; this build does not bundle an operator contact or refund administrator. Establish both before offering payments publicly.',
          'For hosted distributions, the operator must publish final terms, identity, contact, refund, and dispute details after qualified legal review.',
        ]));
        box.appendChild(card('Cookies & browser storage', 'The local app sets no tracking or advertising cookies. It uses sessionStorage for the open tab’s conversation display and localStorage for preferences such as theme and text size. Saved conversation context is stored in a local file by the backend.'));
        box.appendChild(card('Your data controls', [
          'Export memory: Settings → “Export my memory (JSON)”.',
          'Export conversation: Settings → “Export conversation (JSON)”.',
          'Delete memory: Memory screen → delete an item, or use /memory delete <id> / memory off.',
          'Delete saved conversation: Settings → “Clear saved conversation” and confirm.',
          'Delete generated images: Images → delete and confirm. Remove app preference data from this browser’s site storage.',
          'Account deletion: no cloud account exists in this local build. For a deployed hosted service, contact the operator for account/data deletion requests.',
        ]));
        box.appendChild(card('AI & third-party disclosure', [
          'AI output may be incorrect or incomplete.',
          'Configured external AI providers may receive prompts and relevant conversation context. Review the provider’s terms/privacy and select local-only mode when cloud processing is not acceptable.',
          'Payments, when configured, are handled by the selected payment provider; ASH does not collect card numbers.',
        ]));
        const exportChat = document.createElement('button'); exportChat.textContent = 'Export conversation (JSON)';
        exportChat.addEventListener('click', () => exportConversation().catch((error) => {
          addMessage('ash', error.message || 'Conversation export unavailable.');
        }));
        box.appendChild(exportChat);
        const note = document.createElement('p'); note.className = 'note';
        note.textContent = `© ${new Date().getFullYear()} ${about.name || 'ASH'} ${about.version || ''}. Draft disclosures for local beta; operator/legal review required before public deployment.`;
        box.appendChild(note);
      }).catch(() => {
        if (!currentScreenIs('about', aboutToken)) return;
        box.replaceChildren();
        box.appendChild(card('About ASH', 'Local app information is unavailable right now. Refresh status and try again.'));
      });
    } else if (name === 'images') {
      loadImageWorkspace();
    } else loadWorkspace(name);
  }

  async function loadWorkspace(name) {
    const box = $('workspaceData');
    if (STATIC_PREVIEW) { box.replaceChildren(); box.appendChild(card('Static preview', previewNotice())); return; }
    box.appendChild(card('Loading', 'Reading live ASH state…'));
    const loadToken = screenRenderToken;
    const endpoints = name === 'agents' ? ['/api/workers'] : name === 'tasks' ? ['/api/tasks'] : ['/api/jobs', '/api/proposals'];
    try {
      const responses = await Promise.all(endpoints.map((endpoint) => api(endpoint)));
      if (!currentScreenIs(name, loadToken)) return;
      box.replaceChildren();
      if (name === 'tasks') {
        const form = document.createElement('form'); form.className = 'memory-form';
        const title = document.createElement('input'); title.placeholder = 'Task title'; title.maxLength = 200; title.required = true; title.setAttribute('aria-label', 'Task title');
        const description = document.createElement('textarea'); description.placeholder = 'Description (optional)'; description.maxLength = 4000; description.setAttribute('aria-label', 'Task description');
        const submit = document.createElement('button'); submit.className = 'sog-btn primary'; submit.textContent = 'Create pending task';
        form.append(title, description, submit); box.appendChild(form);
        form.addEventListener('submit', async (event) => {
          event.preventDefault(); submit.disabled = true;
          try {
            await api('/api/tasks', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: title.value, description: description.value }) });
            loadWorkspace('tasks');
          } catch (error) { submit.disabled = false; box.prepend(card('Task was not created', error.message)); }
        });
      }
      responses.forEach((data, index) => {
        const key = Object.keys(data).find((field) => Array.isArray(data[field]) || (data[field] && typeof data[field] === 'object'));
        let values = key ? data[key] : [];
        if (values && !Array.isArray(values) && typeof values === 'object') {
          values = Object.entries(values).map(([id, item]) => ({ id, ...(item && typeof item === 'object' ? item : { value: item }) }));
        }
        const title = endpoints[index].includes('workers') ? 'Worker status' : endpoints[index].includes('tasks') ? 'Task status' : endpoints[index].includes('jobs') ? 'Job history' : 'Pending proposals';
        if (data.warning) { box.appendChild(card(title + ' unavailable', data.warning)); return; }
        if (Array.isArray(values) && values.length) values.forEach((item) => {
          const kind = endpoints[index].includes('workers') ? 'workers'
            : endpoints[index].includes('tasks') ? 'tasks'
            : endpoints[index].includes('jobs') ? 'jobs' : 'proposals';
          const node = card(item.title || item.name || item.id || item.file || item.path || title, item, kind);
          if (endpoints[index].includes('proposals') && (item.decision || 'pending') === 'pending') {
            let sourceReviewed = false;
            let reviewToken = '';
            const preview = document.createElement('pre'); preview.hidden = true; node.appendChild(preview);
            const inspect = document.createElement('button'); inspect.className = 'sog-btn'; inspect.textContent = 'Review proposal source';
            inspect.addEventListener('click', async () => {
              inspect.disabled = true;
              const originalLabel = inspect.textContent;
              inspect.textContent = 'Loading source…';
              try {
                const result = await api('/api/proposals/content?file=' + encodeURIComponent(item.file));
                preview.textContent = result.content + (result.truncated ? '\n\nSource truncated; inspect the complete file on device before deciding.' : '');
                preview.hidden = false; sourceReviewed = !result.truncated;
                reviewToken = result.review_token || '';
                node.querySelectorAll('[data-decision]').forEach((action) => { action.disabled = !sourceReviewed; });
              } catch (error) { preview.textContent = 'Source could not be loaded: ' + error.message; preview.hidden = false; }
              finally { inspect.disabled = false; inspect.textContent = originalLabel; }
            }); node.appendChild(inspect);
            ['approved', 'rejected'].forEach((decision) => {
              const action = document.createElement('button'); action.className = decision === 'approved' ? 'sog-btn primary' : 'sog-btn bad'; action.dataset.decision = decision;
              action.disabled = true; action.textContent = decision === 'approved' ? 'Approve proposal' : 'Reject proposal';
              action.addEventListener('click', async () => {
                if (!sourceReviewed) return;
                action.disabled = true;
                try {
                  await api('/api/proposals/decide', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ file: item.file, decision, review_token: reviewToken }) });
                  showScreen(name);
                } catch (error) { action.disabled = false; addMessage('ash', error.message); }
              }); node.appendChild(action);
            });
          }
          box.appendChild(node);
        });
        else box.appendChild(card(title, 'No records currently reported.'));
      });
    } catch (error) {
      if (!currentScreenIs(name, loadToken)) return;
      box.replaceChildren(card('Unable to load live state', error.message));
    }
  }

  function renderTrace(trace) {
    const box = $('traceRows');
    box.innerHTML = '';
    const labels = {
      input_chars: 'Input size',
      history_messages: 'History used',
      personal_memory_used: 'Personal memory',
      dynamic_context_used: 'Dynamic context',
      follow_up: 'Follow-up',
      voice_mode: 'Voice mode',
      compaction_dropped: 'Compacted exchanges',
      compaction_tokens_before: 'Tokens before',
      compaction_tokens_after: 'Tokens after',
      estimated_prompt_tokens: 'Prompt tokens',
      personality_mode: 'Personality',
      profanity_permitted: 'Profanity style',
      educational_context: 'Educational context',
      profanity_detected: 'Profanity detected',
      policy_version: 'Policy version'
    };
    Object.keys(labels).forEach((key) => {
      const row = document.createElement('div');
      row.className = 'trace-row';
      const label = document.createElement('span');
      label.textContent = labels[key];
      const value = document.createElement('span');
      const raw = trace[key];
      value.textContent = typeof raw === 'boolean' ? (raw ? 'yes' : 'no') : String(raw ?? '—');
      row.appendChild(label);
      row.appendChild(value);
      box.appendChild(row);
    });
  }

  function renderPulse(status) {
    const box = $('pulse');
    box.innerHTML = '';
    const entries = Object.entries(status.provider_status || {});
    if (!entries.length) {
      box.textContent = 'No provider data.';
      return;
    }
    entries.slice(0, 8).forEach(([name, info]) => {
      const row = document.createElement('div');
      row.className = 'pulse';
      const head = document.createElement('div');
      head.textContent = name + (info.available ? '' : ' · unavailable');
      const track = document.createElement('div');
      track.className = 'pulse-track';
      const fill = document.createElement('div');
      fill.className = 'pulse-fill';
      const cooldown = info.cooldown_remaining || 0;
      const width = info.available ? Math.max(6, 100 - Math.min(100, cooldown / 3)) : 0;
      fill.style.transform = `scaleX(${width / 100})`;
      track.appendChild(fill);
      row.appendChild(head);
      row.appendChild(track);
      box.appendChild(row);
    });
  }

  function renderAgentSurface(status) {
    const box = $('agentActivity');
    if (!box) return;
    const counts = status.counts || {};
    const jobs = Number(counts.jobs || 0);
    const tasks = Number(counts.tasks || 0);
    const workers = Number(counts.workers || 0);
    if (jobs || workers) {
      box.textContent = `${jobs} job${jobs === 1 ? '' : 's'} · ${workers} worker${workers === 1 ? '' : 's'} active`;
    } else {
      box.textContent = tasks ? `${tasks} task${tasks === 1 ? '' : 's'} queued` : 'Idle · ready for tasks';
    }
    const fill = $('taskProgress');
    if (fill) {
      const total = jobs + tasks;
      fill.style.transform = `scaleX(${total ? Math.max(0.08, Math.round((jobs / total) * 100) / 100) : 0})`;
    }
  }

  function renderMemory(items) {
    const box = $('memoryItems');
    const limit = Math.max(3, Math.min(20, Number(localStorage.getItem('ash-memory-limit') || 8)));
    // Avoid rebuilding the sidebar on every 60s refresh when nothing changed;
    // rebuilding also drops focus from Promote/Delete buttons mid-interaction.
    const signature = JSON.stringify([
      limit, items.map((item) => [item.id, item.category, item.content,
                                  item.source, item.promoted])
    ]);
    if (box.dataset.renderSignature === signature) return;
    box.dataset.renderSignature = signature;
    box.innerHTML = '';
    if (!items.length) {
      box.textContent = 'No saved memories.';
      return;
    }
    items.slice(-limit).forEach((item) => {
      const card = document.createElement('div');
      card.className = 'memory-item';
      const row = document.createElement('div');
      row.className = 'row';
      const text = document.createElement('span');
      text.className = 'text';
      text.textContent = '[' + item.category + '] ' + item.content;
      row.appendChild(text);
      const badge = document.createElement('span');
      badge.className = 'badge' + ((item.source === 'user' || item.promoted) ? ' on' : '');
      badge.textContent = (item.source || 'user') + (item.promoted ? ' · live' : ' · held');
      row.appendChild(badge);
      card.appendChild(row);

      card.appendChild(memoryActions(item, card, {
        editable: false, promoteClass: 'mini ghost',
        deleteClass: 'mini ghost sog-btn', deleteWithLabel: false,
      }));
      box.appendChild(card);
    });
  }

  function memoryFeedback(text, isError) {
    const local = $('memoryWorkspaceStatus');
    if (local && $('workspace').hidden === false && document.body.dataset.screen === 'memory') {
      local.textContent = text;
      local.className = 'note' + (isError ? ' sog-feedback bad' : ' sog-feedback good');
    } else {
      addMessage('ash', text);
    }
  }

  async function runMemory(command) {
    if (STATIC_PREVIEW) { memoryFeedback(previewNotice(), false); return; }
    try {
      const result = await api('/api/memory', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ command })
      });
      const reply = result.reply || 'Memory updated.';
      memoryFeedback(reply, false);
      window.ashMemories = result.items || window.ashMemories || [];
      if ($('workspace').hidden === false && document.body.dataset.screen === 'memory') {
        renderWorkspaceMemories(window.ashMemories, $('memorySearch')?.value || '');
      }
      const workspaceCommand = $('memoryWorkspaceCommand');
      if (workspaceCommand) workspaceCommand.value = '';
      const sidebarCommand = $('memoryCommand');
      if (sidebarCommand) sidebarCommand.value = '';
      refresh();
    } catch (error) {
      memoryFeedback('Memory error: ' + error.message, true);
    }
  }

  let _refreshing = false;
  async function refresh() {
    if (STATIC_PREVIEW) { showStaticPreview(); return; }
    if (_refreshing) return;
    _refreshing = true;
    const refreshBtn = $('refresh');
    if (refreshBtn) { refreshBtn.disabled = true; refreshBtn.textContent = 'Refreshing…'; }
    try {
      // Independent reads: issue them together so refresh waits for the
      // slowest endpoint instead of the sum of all three (measured ~33 ms
      // sequential vs ~26 ms parallel on-device).
      const [status, trace, memory] = await Promise.all([
        api('/api/status'), api('/api/trace'), api('/api/memory')
      ]);
      setTextIfChanged($('networkStatus'), 'Local service connected');
      setTextIfChanged($('version'), 'v' + status.version + ' · ' + status.release);
      setTextIfChanged($('jobs'), status.counts.jobs);
      setTextIfChanged($('tasks'), status.counts.tasks);
      setTextIfChanged($('workers'), status.counts.workers);
      setTextIfChanged($('homeActivity'), `Jobs ${status.counts.jobs} \u00b7 Tasks ${status.counts.tasks} \u00b7 Workers ${status.counts.workers}`);
      renderPulse(status);
      renderAgentSurface(status);

      const box = $('providers');
      box.innerHTML = '';
      if (!status.providers.length) {
        box.innerHTML = '<span class="pill"><span class="dot"></span>local UI ready</span>';
      } else {
        status.providers.forEach((name) => {
          const pill = document.createElement('span');
          pill.className = 'pill';
          pill.innerHTML = '<span class="dot"></span>';
          pill.appendChild(document.createTextNode(name));
          box.appendChild(pill);
        });
      }

      renderTrace(trace);
      window.ashMemories = memory.items || [];
      renderMemory(memory.items || []);
      setTextIfChanged($('memoryStatus'), `Memory ${memory.enabled ? 'on' : 'off'} · ${memory.items?.length || 0} saved`);
      const toggle = $('memoryToggle');
      if (toggle) {
        toggle.dataset.enabled = String(Boolean(memory.enabled));
        toggle.textContent = `Personal memory ${memory.enabled ? 'on' : 'off'} · tap to ${memory.enabled ? 'disable' : 'enable'}`;
      }
      if ($('workspaceMemories')) renderWorkspaceMemories(memory.items || [], $('memorySearch')?.value || '');
      // A successful refresh after an outage must not leave the orb offline.
      if ($('assistantOrb')?.dataset.state === 'offline') setOrb('idle', 'ASH is ready');
    } catch (error) {
      setTextIfChanged($('networkStatus'), 'Offline / service unavailable');
      setOrb('offline', 'ASH service is unavailable');
      if (liveActive) setLiveCaption('Disconnected. Tap the orb to retry, or End to return to chat.');
    } finally {
      _refreshing = false;
      if (refreshBtn) { refreshBtn.disabled = false; refreshBtn.textContent = 'Refresh status'; }
    }
  }

  $('composer').addEventListener('submit', async (event) => {
    event.preventDefault();
    if (STATIC_PREVIEW) { addMessage('ash', previewNotice()); return; }
    const message = $('input').value.trim();
    if (!message) return;
    addMessage('user', message);
    $('input').value = '';
    $('composer').classList.add('busy');
    $('send').disabled = true;
    const turnGen = liveGen; let liveScheduled = false;
    setOrb('processing', 'ASH is thinking');
    try {
      const result = await api('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message })
      });
      addMessage('ash', result.reply || 'No response.');
      setOrb('responding', 'ASH responded');
      const nativeBridge = window.ASHNative;
      if (window.ashVoiceMode && nativeBridge && typeof nativeBridge.speak === 'function') {
        if (liveActive) setOrb('speaking', 'Speaking\u2026');
        try { nativeBridge.speak(result.reply || ''); } finally {
          window.ashVoiceMode = false;
          if (liveActive && turnGen === liveGen) {
            // Android bridge has no utterance-progress callback; the wait below
            // is an internal timing estimate, never presented as synced state.
            const estimate = Math.min(9000, Math.max(1200, (result.reply || '').length * 70));
            liveScheduled = true; scheduleLiveTurn(turnGen, estimate);
          } else if (!liveActive) setOrb('idle', 'ASH is ready');
        }
      } else if (window.ashVoiceMode && 'speechSynthesis' in window) {
        const utterance = new SpeechSynthesisUtterance(result.reply || '');
        const v = Number(window.ashTtsVolume);
        utterance.volume = Number.isFinite(v) ? Math.max(0, Math.min(1, v)) : 0.8;
        const onSpeechEnd = () => {
          window.ashVoiceMode = false;
          if (liveActive && turnGen === liveGen) { liveScheduled = true; setOrb('listening', 'Listening\u2026'); scheduleLiveTurn(turnGen, 350); }
          else if (!liveActive) setOrb('idle', 'ASH is ready');
        };
        utterance.onend = onSpeechEnd;
        utterance.onerror = onSpeechEnd;
        utterance.onboundary = () => { if (liveActive && turnGen === liveGen) setOrb('speaking', 'Speaking\u2026'); };
        if (liveActive) { liveScheduled = true; setOrb('speaking', 'Speaking\u2026'); }
        speechSynthesis.speak(utterance);
      } else {
        window.ashVoiceMode = false;
        if (liveActive && turnGen === liveGen) { liveScheduled = true; scheduleLiveTurn(turnGen, 400); }
      }
    } catch (error) {
      addMessage('ash', 'Connection error: ' + error.message);
      setOrb('error', 'ASH could not respond');
      if (liveActive) setLiveCaption('Connection error: ' + error.message);
    } finally {
      $('composer').classList.remove('busy');
      $('send').disabled = false;
      const voiceState = $('voiceState');
      if (voiceState && /Voice captured/.test(voiceState.textContent || '')) {
        setVoiceUi('idle', 'Voice idle');
      }
      if (liveActive && turnGen === liveGen && !liveScheduled) scheduleLiveTurn(turnGen, 500);
      refresh();
    }
  });

  function submitSidebarMemory() {
    const input = $('memoryCommand');
    const command = input.value.trim();
    if (command) runMemory(command);
  }
  $('memorySend').addEventListener('click', submitSidebarMemory);
  $('memoryCommand').addEventListener('keydown', (event) => {
    if (event.key === 'Enter') { event.preventDefault(); submitSidebarMemory(); }
  });

  $('refresh').addEventListener('click', refresh);
  function setPanelsDialog(open) {
    const sidebar = $('sidebar');
    if (!sidebar) return;
    if (open) {
      sidebar.setAttribute('role', 'dialog');
      sidebar.setAttribute('aria-modal', 'true');
      sidebar.setAttribute('aria-label', 'More panels');
      document.querySelectorAll('main.chat, #workspace').forEach((el) => el.setAttribute('inert', ''));
      $('closePanels')?.focus({ preventScroll: true });
    } else {
      sidebar.removeAttribute('role');
      sidebar.removeAttribute('aria-modal');
      document.querySelectorAll('main.chat, #workspace').forEach((el) => el.removeAttribute('inert'));
    }
  }
  function closePanels() {
    const sidebar = $('sidebar');
    const focusInside = Boolean(sidebar && sidebar.contains(document.activeElement));
    document.body.classList.remove('panels-open');
    setPanelsDialog(false);
    $('moreTab')?.setAttribute('aria-expanded', 'false');
    if (focusInside) $('moreTab')?.focus({ preventScroll: true });
  }
  $('brandHome')?.addEventListener('click', () => {
    closePanels();
    showScreen('chat');
  });
  $('moreTab')?.addEventListener('click', () => {
    const open = document.body.classList.toggle('panels-open');
    setPanelsDialog(open);
    $('moreTab').setAttribute('aria-expanded', String(open));
  });
  $('navMoreBtn')?.addEventListener('click', () => {
    const overflow = $('navOverflow'); const btn = $('navMoreBtn');
    if (!overflow || !btn) return;
    overflow.hidden = !overflow.hidden;
    btn.setAttribute('aria-expanded', String(!overflow.hidden));
  });
  document.querySelectorAll('[data-screen]').forEach((button) => button.addEventListener('click', () => {
    closePanels();
    const overflow = $('navOverflow');
    if (overflow && !overflow.hidden) { overflow.hidden = true; $('navMoreBtn')?.setAttribute('aria-expanded', 'false'); }
    showScreen(button.dataset.screen);
  }));
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    if (liveActive) stopLive();
    else closePanels();
  });
  $('closePanels')?.addEventListener('click', closePanels);
  let liveActive = false, liveGen = 0, liveMuted = false, liveCaptionsOn = true;
  let liveRecognition = null, liveTimer = null;

  function setLiveCaption(text) {
    const cap = $('liveCaption');
    if (cap) cap.textContent = text || '';
  }
  function scheduleLiveTurn(gen, delay) {
    window.clearTimeout(liveTimer);
    liveTimer = window.setTimeout(() => {
      if (liveActive && gen === liveGen && !liveMuted) startDictation(gen);
    }, delay || 350);
  }
  function stopLiveAudio() {
    try { if (liveRecognition) liveRecognition.abort(); } catch { /* already stopped */ }
    liveRecognition = null;
    if ('speechSynthesis' in window) { try { speechSynthesis.cancel(); } catch { /* nothing speaking */ } }
    const nb = window.ASHNative;
    if (nb && typeof nb.stopSpeaking === 'function') { try { nb.stopSpeaking(); } catch { /* bridge gone */ } }
  }
  function reducedMotionOn() {
    return document.body.classList.contains('reduce-motion')
      || window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  }
  function orbDeltaToDock() {
    const dock = $('assistantOrb'); const orb = $('liveOrb');
    if (!orb || !dock || reducedMotionOn()) return null;
    const d = dock.getBoundingClientRect(); const l = orb.getBoundingClientRect();
    if (!l.width) return null;
    return {
      dx: (d.left + d.width / 2) - (l.left + l.width / 2),
      dy: (d.top + d.height / 2) - (l.top + l.height / 2),
      sc: d.width / l.width,
    };
  }
  function enterLive() {
    if (liveActive || STATIC_PREVIEW) return;
    if ($('composer').classList.contains('busy')) return;
    liveActive = true; liveGen++; liveMuted = false;
    $('liveMute')?.setAttribute('aria-pressed', 'false');
    const layer = $('liveSession'); const chat = document.querySelector('main.chat');
    layer.hidden = false;
    chat.classList.add('live-mode');
    document.querySelectorAll('main.chat > :not(.live-session)').forEach((el) => el.setAttribute('inert', ''));
    document.querySelectorAll('aside.sidebar, nav.tabbar, main.workspace').forEach((el) => el.setAttribute('inert', ''));
    requestAnimationFrame(() => layer.classList.add('on'));
    const orb = $('liveOrb');
    const delta = orbDeltaToDock();
    if (orb && delta) {
      orb.animate(
        [{ transform: `translate(${delta.dx}px, ${delta.dy}px) scale(${delta.sc})` }, { transform: 'translate(0px, 0px) scale(1)' }],
        { duration: 520, easing: 'cubic-bezier(.22,1,.36,1)' });
    }
    setLiveCaption('Live session \u2014 speak naturally.');
    $('liveEnd')?.focus({ preventScroll: true });
    startDictation(liveGen);
  }
  let liveExitFocus = null;
  function stopLive() {
    if (!liveActive) return;
    liveActive = false; liveGen++;
    window.clearTimeout(liveTimer);
    stopLiveAudio();
    window.ashVoiceMode = false;
    const layer = $('liveSession'); const chat = document.querySelector('main.chat');
    const orb = $('liveOrb');
    const finish = () => {
      layer.hidden = true; layer.classList.remove('on'); chat.classList.remove('live-mode');
      document.querySelectorAll('main.chat > :not(.live-session)').forEach((el) => el.removeAttribute('inert'));
      document.querySelectorAll('aside.sidebar, nav.tabbar, main.workspace').forEach((el) => el.removeAttribute('inert'));
      const target = liveExitFocus || $('voice');
      liveExitFocus = null;
      target?.focus({ preventScroll: true });
    };
    const delta = !layer.hidden ? orbDeltaToDock() : null;
    if (orb && delta) {
      const anim = orb.animate(
        [{ transform: 'translate(0px, 0px) scale(1)' }, { transform: `translate(${delta.dx}px, ${delta.dy}px) scale(${delta.sc})` }],
        { duration: 420, easing: 'cubic-bezier(.5,0,.75,0)' });
      anim.onfinish = finish;
    } else finish();
    setOrb('idle', 'ASH is ready');
    setVoiceUi('idle', 'Voice idle');
    $('voice').disabled = false;
  }
  function startDictation(gen) {
    if (liveActive && gen !== liveGen) return;
    const nativeBridge = window.ASHNative;
    if (nativeBridge && typeof nativeBridge.startVoiceInput === 'function') {
      window.ashVoiceMode = true; setOrb('listening', 'Listening\u2026'); setVoiceUi('listening', 'Listening\u2026 speak now'); $('voice').disabled = true;
      const ok = nativeBridge.startVoiceInput();
      if (!ok) {
        $('voice').disabled = false; window.ashVoiceMode = false;
        setOrb('error', 'Voice input unavailable'); setVoiceUi('idle', 'Voice input unavailable');
        if (liveActive) setLiveCaption('Voice input is unavailable. Check microphone permission, or tap End to type instead.');
        else addMessage('ash', 'Voice input is unavailable. ASH uses your device/browser speech service; check microphone permission or type a message.');
      }
      return;
    }
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Recognition) {
      setVoiceUi('idle', 'Voice unavailable in this browser (type instead)');
      if (liveActive) { setOrb('error', 'Voice unsupported'); setLiveCaption('Voice input is not supported by this browser.'); }
      else addMessage('ash', 'Voice input is not supported by this browser. You can still type a message.');
      return;
    }
    const recognition = new Recognition();
    recognition.lang = navigator.language || 'en-US';
    recognition.interimResults = liveActive;
    liveRecognition = recognition;
    window.ashVoiceMode = true; setOrb('listening', 'Listening\u2026'); setVoiceUi('listening', 'Listening\u2026 speak now'); $('voice').disabled = true;
    recognition.onresult = (event) => {
      if (liveActive && gen !== liveGen) return;
      const result = event.results[0];
      const transcript = result[0].transcript;
      if (liveActive && !result.isFinal) { setLiveCaption(transcript); return; }
      $('input').value = transcript;
      if (liveActive) setLiveCaption(transcript);
      setVoiceUi('sent', 'Voice captured. Sending\u2026'); $('composer').requestSubmit();
    };
    recognition.onerror = () => {
      if (liveActive && gen !== liveGen) return;
      window.ashVoiceMode = false; setOrb('error', 'Voice input failed'); setVoiceUi('idle', 'Voice input error');
      if (liveActive) setLiveCaption('Voice input failed. Check microphone permission.');
      else addMessage('ash', 'Voice input failed. ASH uses your device/browser speech service; check microphone permission or type your message.');
    };
    recognition.onend = () => {
      $('voice').disabled = false;
      if (liveRecognition === recognition) liveRecognition = null;
      if (liveActive) {
        if (gen === liveGen && !liveMuted && !$('composer').classList.contains('busy')) scheduleLiveTurn(gen, 350);
        return;
      }
      if (!$('composer').classList.contains('busy')) { setOrb('idle', 'ASH is ready'); if (($('voiceState')?.textContent || '').includes('Listening')) setVoiceUi('idle', 'Voice idle'); }
    };
    try { recognition.start(); } catch {
      $('voice').disabled = false; setOrb('error', 'Voice input unavailable'); setVoiceUi('idle', 'Voice input unavailable');
      if (liveActive) setLiveCaption('Voice input unavailable.');
    }
  }
  $('voice').addEventListener('click', () => { if (!liveActive) startDictation(undefined); });
  $('assistantOrb')?.addEventListener('click', () => { if (!liveActive) enterLive(); });
  $('liveOrb')?.addEventListener('click', () => {
    if (!liveActive) return;
    const state = $('assistantOrb')?.dataset.state;
    if (state === 'speaking') {
      stopLiveAudio(); liveGen++;
      setOrb('interrupted', 'Interrupted'); setLiveCaption('');
      scheduleLiveTurn(liveGen, 350);
    } else if (state === 'error' || state === 'offline') {
      liveGen++; startDictation(liveGen);
    }
  });
  $('liveEnd')?.addEventListener('click', stopLive);
  $('liveKeyboard')?.addEventListener('click', () => { liveExitFocus = $('input'); stopLive(); });
  $('liveMute')?.addEventListener('click', (event) => {
    liveMuted = !liveMuted;
    event.currentTarget.setAttribute('aria-pressed', String(liveMuted));
    event.currentTarget.textContent = liveMuted ? 'Unmute' : 'Mute';
    if (liveMuted) {
      liveGen++; stopLiveAudio();
      setOrb('idle', 'Muted'); setLiveCaption('Microphone muted.');
    } else {
      liveGen++; startDictation(liveGen);
    }
  });
  $('liveCaptions')?.addEventListener('click', (event) => {
    liveCaptionsOn = !liveCaptionsOn;
    event.currentTarget.setAttribute('aria-pressed', String(liveCaptionsOn));
    const cap = $('liveCaption');
    if (cap) cap.hidden = !liveCaptionsOn;
  });
  document.addEventListener('visibilitychange', () => { if (document.hidden && liveActive) stopLive(); });

  // Called from the Android shell (ASHNative) with speech-recognition results.
  // Called by the Android shell when speech recognition fails or returns nothing.
  window.ashNativeVoiceError = (code) => {
    window.ashVoiceMode = false;
    $('voice').disabled = false;
    if (liveActive) {
      setOrb('error', 'Voice input unavailable');
      setLiveCaption('Voice input unavailable. Check microphone permission.');
      setVoiceUi('idle', 'Voice input unavailable');
      return;
    }
    setOrb('idle', 'ASH is ready');
    setVoiceUi('idle','Voice input unavailable');
  };

  window.ashNativeVoiceResult = (text, isFinal) => {
    if (typeof text !== 'string' || !text.trim()) return;
    if (liveActive) setLiveCaption(text);
    $('input').value = text;
    if (isFinal) {
      $('voice').disabled = false;
      setOrb('idle', 'ASH is ready');
      setVoiceUi('sent','Voice captured. Sending…');
      $('composer').requestSubmit();
    }
  };
  const payBtn = $('razorpayPay');
  if (payBtn) {
    payBtn.hidden = true;
    if (!STATIC_PREVIEW) {
      api('/api/payments/config').then((config) => {
        if (config && config.provider === 'razorpay') {
          payBtn.hidden = false;
          payBtn.title = `Optional payment (${config.currency || 'INR'} ${(config.amount_minor || 0) / 100})`;
        }
      }).catch(() => { /* No payment provider configured; keep hidden. */ });
    }
    payBtn.addEventListener('click', async () => {
      if (STATIC_PREVIEW) { addMessage('ash', previewNotice()); return; }
      payBtn.disabled = true;
      try {
        const config = await api('/api/payments/config');
        if (config.provider !== 'razorpay') {
          addMessage('ash', 'Payments are not configured on this ASH server.');
          return;
        }
        const order = await api('/api/payments/order', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}'
        });
        if (typeof order.url !== 'string' || !order.url.startsWith('/') || order.url.startsWith('//')) {
          addMessage('ash', 'Payment page URL was invalid.');
          return;
        }
        // The server appends an order-scoped capability token to Razorpay
        // checkout URLs; only fall back to the session token if one is absent.
        let url = location.origin + order.url;
        if (!url.includes('token=')) {
          url += (url.includes('?') ? '&' : '?') + 'token=' + encodeURIComponent(ASH_TOKEN);
        }
        if (window.ASHNative && typeof window.ASHNative.openCheckout === 'function') {
          if (!window.ASHNative.openCheckout(url)) addMessage('ash', 'Could not open the payment page.');
        } else if (!window.open(url, '_blank', 'noopener,noreferrer')) {
          location.href = url;
        }
      } catch (error) {
        addMessage('ash', 'Payment error: ' + (error.message || 'unavailable'));
      } finally {
        payBtn.disabled = false;
      }
    });
  }

  async function loadPersonality() {
    if (STATIC_PREVIEW) return;
    try {
      const profile = await api('/api/personality');
      $('personalityMode').value = profile.mode;
      $('personalityTone').value = profile.tone;
      $('personalityCustom').value = profile.custom_instructions || '';
      $('personalityProfanity').checked = Boolean(profile.profanity_permitted);
    } catch (error) { $('personalityStatus').textContent = 'Settings unavailable.'; }
  }

  $('personalitySave')?.addEventListener('click', async () => {
    if (STATIC_PREVIEW) { addMessage('ash', previewNotice()); return; }
    const saveBtn = $('personalitySave');
    saveBtn.disabled = true;
    saveBtn.textContent = 'Saving…';
    const body = {
      mode: $('personalityMode').value,
      tone: $('personalityTone').value,
      profanity_permitted: $('personalityProfanity').checked,
      custom_instructions: $('personalityCustom').value
    };
    try {
      await api('/api/personality', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
      });
      $('personalityStatus').textContent = 'Saved. New style applies to the next reply.';
    } catch (error) { $('personalityStatus').textContent = error.message; }
    finally { saveBtn.disabled = false; saveBtn.textContent = 'Save personality'; }
  });

  let imageProviderCapabilities = [];
  let imageProvidersRequest;

  function imageProviderReady(item) {
    return item && item.key_configured !== false && item.account_configured !== false;
  }

  function loadImageProviders() {
    if (!imageProvidersRequest) {
      imageProvidersRequest = api('/api/capabilities').then((caps) => {
        imageProviderCapabilities = Array.isArray(caps.image_generation) ? caps.image_generation : [];
        return imageProviderCapabilities;
      }).catch(() => {
        imageProviderCapabilities = [];
        imageProvidersRequest = null;
        return imageProviderCapabilities;
      });
    }
    return imageProvidersRequest;
  }

  function updateImageProviderDetails(providerSelect, sizeSelect, info, consent, submit) {
    const provider = imageProviderCapabilities.find((item) => item.id === providerSelect.value);
    const previousSize = sizeSelect.value;
    sizeSelect.replaceChildren();
    if (provider && Array.isArray(provider.sizes)) {
      provider.sizes.forEach((value) => {
        const option = document.createElement('option');
        option.value = value;
        option.textContent = value.replace('x', ' × ');
        sizeSelect.appendChild(option);
      });
      sizeSelect.value = provider.sizes.includes(previousSize) ? previousSize : provider.sizes[0];
    }
    if (provider) {
      info.textContent = provider.limitations || 'Provider-specific limits apply.';
      if (!imageProviderReady(provider)) info.textContent += ' Provider setup is incomplete.';
    } else info.textContent = 'No image provider is available from this ASH server.';
    submit.disabled = !imageProviderReady(provider) || !consent.checked;
    return provider;
  }

  async function loadImageWorkspace() {
    if (STATIC_PREVIEW) {
      const box = $('workspaceData'); if (box) { box.replaceChildren(); box.appendChild(card('Static preview', previewNotice())); }
      return;
    }
    const box = $('workspaceData');
    box.replaceChildren(card('Loading image studio', 'Reading local provider settings…'));
    await loadImageProviders();
    if (document.body.dataset.screen !== 'images') return;
    box.replaceChildren();

    const form = document.createElement('form');
    form.className = 'image-form data-card';
    const promptLabel = document.createElement('label');
    promptLabel.htmlFor = 'imagePrompt';
    promptLabel.textContent = 'Describe the image';
    const prompt = document.createElement('textarea');
    prompt.id = 'imagePrompt'; prompt.setAttribute('aria-label', 'Image prompt');
    prompt.maxLength = 2000; prompt.required = true;
    prompt.placeholder = 'Describe what you want to create';
    const providerLabel = document.createElement('label');
    providerLabel.htmlFor = 'imageProvider'; providerLabel.textContent = 'Image provider';
    const providerSelect = document.createElement('select'); providerSelect.id = 'imageProvider';
    imageProviderCapabilities.forEach((item) => {
      const ready = imageProviderReady(item);
      const option = document.createElement('option');
      option.value = item.id; option.disabled = !ready;
      option.textContent = `${item.name} · ${item.cost}${ready ? '' : ' · setup required'}`;
      providerSelect.appendChild(option);
    });
    const firstReady = [...providerSelect.options].find((option) => !option.disabled);
    if (firstReady) providerSelect.value = firstReady.value;
    const sizeLabel = document.createElement('label');
    sizeLabel.htmlFor = 'imageSize'; sizeLabel.textContent = 'Image size';
    const sizeSelect = document.createElement('select'); sizeSelect.id = 'imageSize';
    const info = document.createElement('p'); info.className = 'note';
    info.setAttribute('role', 'status'); info.setAttribute('aria-live', 'polite');
    const consentLabel = document.createElement('label'); consentLabel.className = 'image-consent sog-switch';
    const consent = document.createElement('input'); consent.type = 'checkbox'; consent.id = 'imageConfirm';
    const consentText = document.createElement('span');
    consentText.textContent = 'I approve sending this prompt to the selected provider and accept its displayed cost or quota use.';
    const consentTrack = document.createElement('span'); consentTrack.className = 'sog-switch-track';
    consentLabel.append(consent, consentTrack, consentText);
    const submit = document.createElement('button');
    submit.type = 'submit'; submit.className = 'image-submit sog-btn primary'; submit.textContent = 'Generate image';
    submit.disabled = true;
    const status = document.createElement('div'); status.className = 'note';
    status.id = 'imageStatus'; status.setAttribute('role', 'status'); status.setAttribute('aria-live', 'polite');
    status.textContent = 'Choose a provider, review its limits, then confirm before generating.';
    const preview = document.createElement('img');
    preview.id = 'imageResult'; preview.className = 'image-preview';
    preview.alt = 'Latest generated image'; preview.hidden = true;
    const promptWrap = document.createElement('div'); promptWrap.className = 'image-promptbar';
    promptWrap.append(prompt, submit);
    const providerSeg = document.createElement('div'); providerSeg.className = 'segmented';
    providerSeg.setAttribute('role', 'group'); providerSeg.setAttribute('aria-label', 'Image provider');
    const sizeSeg = document.createElement('div'); sizeSeg.className = 'segmented';
    sizeSeg.setAttribute('role', 'group'); sizeSeg.setAttribute('aria-label', 'Image size');
    function syncSegmented(container, selectEl) {
      [...container.children].forEach((btn, i) => {
        const on = Boolean(selectEl.options[i]) && selectEl.value === selectEl.options[i].value;
        btn.setAttribute('aria-pressed', String(on));
      });
    }
    function buildSegmented(selectEl, container) {
      const sig = [...selectEl.options].map((o) => `${o.value}:${o.disabled}:${o.textContent}`).join('|');
      const many = selectEl.options.length > 5;
      container.hidden = many;
      selectEl.hidden = !many;
      if (container.dataset.sig === sig) { syncSegmented(container, selectEl); return; }
      container.dataset.sig = sig;
      container.replaceChildren();
      [...selectEl.options].forEach((opt) => {
        const btn = document.createElement('button');
        btn.type = 'button'; btn.className = 'sog-btn seg-btn'; btn.textContent = opt.textContent;
        btn.disabled = opt.disabled;
        btn.addEventListener('click', () => {
          selectEl.value = opt.value;
          selectEl.dispatchEvent(new Event('change'));
          syncSegmented(container, selectEl);
        });
        container.appendChild(btn);
      });
      syncSegmented(container, selectEl);
    }
    form.append(promptLabel, promptWrap, providerLabel, providerSelect, providerSeg, sizeLabel,
      sizeSelect, sizeSeg, info, consentLabel, status, preview);
    box.appendChild(form);

    const historyHeading = document.createElement('h3');
    historyHeading.textContent = 'Recent image history';
    historyHeading.style.margin = '24px 0 10px';
    const gallery = document.createElement('div'); gallery.className = 'image-gallery';
    box.append(historyHeading, gallery);

    const updateDetails = () => {
      updateImageProviderDetails(providerSelect, sizeSelect, info, consent, submit);
      buildSegmented(providerSelect, providerSeg);
      buildSegmented(sizeSelect, sizeSeg);
    };
    providerSelect.addEventListener('change', updateDetails);
    consent.addEventListener('change', updateDetails);
    updateDetails();
    loadImageHistory(gallery, status, { prompt, providerSelect, sizeSelect, updateDetails });

    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      const selectedProvider = imageProviderCapabilities.find((item) => item.id === providerSelect.value);
      if (!prompt.value.trim() || !imageProviderReady(selectedProvider) || !consent.checked) return;
      submit.disabled = true;
      status.textContent = `Sending prompt to ${selectedProvider.name} · ${selectedProvider.cost}…`;
      try {
        const result = await api('/api/images/generate', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            prompt: prompt.value.trim(), size: sizeSelect.value,
            provider: providerSelect.value, confirm: true,
          }),
        });
        preview.src = result.url;
        preview.hidden = false;
        status.textContent = result.history_saved
          ? `Image saved locally (${result.bytes} bytes) and added to private history.`
          : `Image saved locally (${result.bytes} bytes), but history could not be updated.`;
        consent.checked = false;
        updateDetails();
        await loadImageHistory(gallery, status, { prompt, providerSelect, sizeSelect, updateDetails });
      } catch (error) {
        status.textContent = error.message;
        updateDetails();
      }
    });
  }

  async function loadImageHistory(gallery, status, controls) {
    gallery.replaceChildren(card('Loading history', 'Reading this device’s image database…'));
    try {
      const data = await api('/api/images/history?limit=48');
      const images = Array.isArray(data.images) ? data.images : [];
      gallery.replaceChildren();
      if (!images.length) {
        gallery.appendChild(card('No images yet', 'Generated images and prompts will appear here after your first successful run.'));
        return;
      }
      images.forEach((item) => {
        const tile = document.createElement('article'); tile.className = 'image-tile';
        const thumbnail = document.createElement('img');
        thumbnail.src = item.url; thumbnail.alt = `Generated image: ${String(item.prompt || '').slice(0, 100)}`;
        thumbnail.loading = 'lazy'; tile.appendChild(thumbnail);
        const heading = document.createElement('h3');
        heading.textContent = `${item.provider} · ${item.size}`; tile.appendChild(heading);
        const promptText = document.createElement('p'); promptText.textContent = item.prompt || '';
        tile.appendChild(promptText);
        const when = document.createElement('p'); when.className = 'note';
        const parsedDate = new Date(item.created_at);
        when.textContent = Number.isNaN(parsedDate.getTime()) ? item.created_at : parsedDate.toLocaleString();
        tile.appendChild(when);
        const actions = document.createElement('div'); actions.className = 'image-actions';
        const reuse = document.createElement('button'); reuse.type = 'button'; reuse.textContent = 'Reuse prompt';
        reuse.addEventListener('click', () => {
          controls.prompt.value = item.prompt || '';
          const option = [...controls.providerSelect.options].find((candidate) => candidate.value === item.provider);
          if (option && !option.disabled) {
            controls.providerSelect.value = item.provider;
            controls.updateDetails();
            if ([...controls.sizeSelect.options].some((candidate) => candidate.value === item.size)) {
              controls.sizeSelect.value = item.size;
            }
          }
          controls.prompt.focus(); status.textContent = 'Prompt loaded. Review it and confirm before sending.';
        });
        const download = document.createElement('a'); download.href = item.url;
        download.download = item.filename; download.textContent = 'Open image';
        const remove = document.createElement('button'); remove.type = 'button'; remove.textContent = 'Delete';
        remove.addEventListener('click', () => {
          const confirmDelete = document.createElement('button');
          confirmDelete.type = 'button'; confirmDelete.textContent = 'Confirm delete image';
          const cancel = document.createElement('button'); cancel.type = 'button'; cancel.textContent = 'Cancel';
          cancel.addEventListener('click', () => { actions.replaceChildren(reuse, download, remove); });
          confirmDelete.addEventListener('click', async () => {
            confirmDelete.disabled = true;
            try {
              await api('/api/images/history/delete', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ image_id: item.id, confirm: true }),
              });
              status.textContent = 'Image and history record deleted.';
              await loadImageHistory(gallery, status, controls);
            } catch (error) { status.textContent = error.message; confirmDelete.disabled = false; }
          });
          actions.replaceChildren(confirmDelete, cancel);
        });
        actions.append(reuse, download, remove); tile.appendChild(actions);
        gallery.appendChild(tile);
      });
    } catch (error) {
      gallery.replaceChildren(card('History unavailable', error.message));
    }
  }

  $('themeToggle').addEventListener('click', () => {
    applyTheme(!document.body.classList.contains('light'));
  });
  try {
    if (localStorage.getItem('ash-theme') === 'light') applyTheme(true);
    const savedText = Number(localStorage.getItem('ash-ui-text') || 100);
    if (Number.isFinite(savedText) && savedText >= 90 && savedText <= 120) document.documentElement.style.zoom = String(savedText / 100);
    window.ashTtsVolume = Math.max(0, Math.min(1, Number(localStorage.getItem('ash-tts-volume') ?? 80) / 100));
  } catch { /* Keep defaults. */ }

  if ('serviceWorker' in navigator && IS_LOOPBACK_HOST && !STATIC_PREVIEW) {
    navigator.serviceWorker.register('/sw.js').catch(() => {
      setTextIfChanged($('networkStatus'), 'Offline install cache unavailable');
    });
  }

  const copy = $('sidebarCopy'); if (copy) copy.textContent = `© ${new Date().getFullYear()} ASH · Beta`;
  restoreConversation();
  showStaticPreview();
  if (!STATIC_PREVIEW) {
    refresh();
    loadPersonality();
    loadImageProviders();
    window.setInterval(() => { if (!document.hidden) refresh(); }, 60000);
  } else {
    addMessage('ash', previewNotice());
  }
