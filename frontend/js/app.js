async function clearSavedConversation() {
  await api('/api/conversation/clear', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirm: true }),
  });
  sessionStorage.removeItem('ash-conversation');
  $('messages').replaceChildren();
  if (typeof resetAttachments === 'function') resetAttachments();
  addMessage('ash', 'Current conversation and this tab were cleared. Other saved conversations are kept.');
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
  // Streaming is opt-in (deployment sets window.ASH_STREAMING = true before
  // this script runs); default OFF keeps the plain /api/chat flow unchanged.
  if (typeof window.ASH_STREAMING !== 'boolean') window.ASH_STREAMING = false;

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
    agents: ['specialization', 'capabilities', 'description', 'permissions', 'progress', 'tools', 'context_scope', 'required_providers', 'harnesses', 'version', 'license'],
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

  // Workforce run presentation: real status labels and step progress only.
  function runStatusLabel(status) {
    const s = String(status || 'unknown').toLowerCase();
    if (['completed', 'complete', 'ok', 'done', 'success', 'succeeded'].includes(s)) return 'Completed';
    if (['running', 'in_progress', 'active'].includes(s)) return 'Running';
    if (['failed', 'error'].includes(s)) return 'Failed';
    if (['pending', 'queued'].includes(s)) return 'Queued';
    if (['cancelled', 'canceled', 'stopped'].includes(s)) return 'Cancelled';
    return s ? s.charAt(0).toUpperCase() + s.slice(1) : 'Unknown';
  }
  function runStatusTone(status) {
    const s = String(status || '').toLowerCase();
    if (['completed', 'complete', 'ok', 'done', 'success', 'succeeded'].includes(s)) return 'good';
    if (['failed', 'error'].includes(s)) return 'bad';
    if (['running', 'in_progress', 'active'].includes(s)) return 'active';
    return '';
  }
  function formatRunTime(value) {
    if (value === null || value === undefined || value === '') return '';
    let date;
    if (typeof value === 'number') date = new Date(value < 1e12 ? value * 1000 : value);
    else if (/^\d+(\.\d+)?$/.test(String(value))) date = new Date(Number(value) * 1000);
    else date = new Date(value);
    return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
  }
  function runProgress(run) {
    const total = Math.max(0, Number(run && run.steps_total) || 0);
    const done = Math.min(total, Math.max(0, Number(run && run.steps_done) || 0));
    return { total, done, percent: total ? Math.round((done * 100) / total) : 0 };
  }
  function runMetaText(run) {
    const progress = runProgress(run);
    const parts = [`${progress.done}/${progress.total} steps completed`];
    const failed = Number(run && run.steps_failed) || 0;
    const active = Number(run && run.steps_active) || 0;
    if (failed) parts.push(`${failed} failed`);
    if (active) parts.push(`${active} active`);
    const when = formatRunTime(run && run.updated_at);
    if (when) parts.push(when);
    return parts.join(' \u00b7 ');
  }
  function runProgressBar(run) {
    const progress = runProgress(run);
    const track = document.createElement('div');
    track.className = 'run-track';
    track.setAttribute('role', 'progressbar');
    track.setAttribute('aria-valuemin', '0');
    track.setAttribute('aria-valuemax', String(progress.total || 0));
    track.setAttribute('aria-valuenow', String(progress.done));
    track.setAttribute('aria-label', 'Run steps completed');
    const fill = document.createElement('div');
    fill.className = 'run-fill' + (progress.percent >= 100 ? ' complete' : '');
    fill.style.width = progress.percent + '%';
    track.appendChild(fill);
    return track;
  }

  function renderRecentRuns(runs) {
    const box = $('homeRuns');
    if (!box) return;
    box.replaceChildren();
    const list = Array.isArray(runs) ? runs.slice(0, 5) : [];
    if (!list.length) {
      const empty = document.createElement('p');
      empty.className = 'note';
      empty.textContent = 'No recorded runs yet.';
      box.appendChild(empty);
      return;
    }
    list.forEach((run) => {
      const row = document.createElement('div');
      row.className = 'run-row';
      const head = document.createElement('div');
      head.className = 'run-head';
      const title = document.createElement('b');
      title.textContent = run.title || run.id || 'Run';
      const badge = document.createElement('span');
      badge.className = 'badge run-status ' + runStatusTone(run.status);
      badge.textContent = runStatusLabel(run.status);
      head.append(title, badge);
      row.appendChild(head);
      row.appendChild(runProgressBar(run));
      const meta = document.createElement('small');
      meta.className = 'run-meta';
      meta.textContent = runMetaText(run);
      row.appendChild(meta);
      box.appendChild(row);
    });
  }

  function runCard(run) {
    const node = document.createElement('article');
    node.className = 'data-card run-card';
    const head = document.createElement('div');
    head.className = 'run-head';
    const heading = document.createElement('h3');
    heading.textContent = run.title || run.id || 'Run';
    const badge = document.createElement('span');
    badge.className = 'badge run-status ' + runStatusTone(run.status);
    badge.textContent = runStatusLabel(run.status);
    head.append(heading, badge);
    node.appendChild(head);
    node.appendChild(runProgressBar(run));
    const meta = document.createElement('small');
    meta.className = 'run-meta';
    meta.textContent = runMetaText(run);
    node.appendChild(meta);
    if (run.id) {
      const btn = sogBtn('View run details');
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        try {
          const detail = await api('/api/agents/run?id=' + encodeURIComponent(run.id));
          node.appendChild(renderRunDetail(detail.run || detail));
          btn.remove();
        } catch (error) {
          btn.disabled = false;
          const failure = document.createElement('small');
          failure.className = 'run-reason';
          failure.textContent = error.message;
          node.appendChild(failure);
        }
      });
      node.appendChild(btn);
    }
    return node;
  }

  function renderRunDetail(detail) {
    const wrap = document.createElement('div');
    wrap.className = 'run-detail';
    const head = document.createElement('div');
    head.className = 'run-head';
    const title = document.createElement('h3');
    title.textContent = detail.title || detail.id || 'Run';
    const badge = document.createElement('span');
    badge.className = 'badge run-status ' + runStatusTone(detail.status);
    badge.textContent = runStatusLabel(detail.status);
    head.append(title, badge);
    wrap.appendChild(head);
    const counts = document.createElement('small');
    counts.className = 'run-meta';
    const when = formatRunTime(detail.updated_at || detail.created_at);
    counts.textContent = `${Number(detail.steps_done) || 0}/${Number(detail.steps_total) || 0} completed`
      + ` \u00b7 ${Number(detail.steps_failed) || 0} failed`
      + ` \u00b7 ${Number(detail.steps_active) || 0} active`
      + (when ? ` \u00b7 ${when}` : '');
    wrap.appendChild(counts);
    const steps = Array.isArray(detail.steps) ? detail.steps : [];
    steps.forEach((step) => {
      const row = document.createElement('div');
      row.className = 'run-step';
      const head = document.createElement('div');
      head.className = 'run-step-head';
      const name = document.createElement('b');
      name.textContent = step.id || 'step';
      const badge = document.createElement('span');
      badge.className = 'badge run-status ' + runStatusTone(step.status);
      badge.textContent = runStatusLabel(step.status);
      head.append(name, badge);
      row.appendChild(head);
      const meta = [
        step.agent ? `agent ${step.agent}` : '',
        step.duration_ms !== null && step.duration_ms !== undefined ? `${step.duration_ms} ms` : '',
        step.attempts ? `${step.attempts} attempt(s)` : '',
      ].filter(Boolean).join(' \u00b7 ');
      if (meta) {
        const line = document.createElement('small');
        line.className = 'run-meta';
        line.textContent = meta;
        row.appendChild(line);
      }
      if (step.reason) {
        const reason = document.createElement('small');
        reason.className = 'run-reason';
        reason.textContent = String(step.reason).slice(0, 200);
        row.appendChild(reason);
      }
      wrap.appendChild(row);
    });
    if (!steps.length) {
      const empty = document.createElement('p');
      empty.className = 'note';
      empty.textContent = 'No step records in this run.';
      wrap.appendChild(empty);
    }
    return wrap;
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
    const titles = { memory: 'Memory Centre', agents: 'Agent Workspace', automation: 'Automation Centre', tasks: 'Tasks', images: 'Image Studio', repositories: 'Repository Intelligence', integrations: 'MCP Integrations', settings: 'Settings', about: 'About, Privacy & Legal' };
    setTextIfChanged($('workspaceTitle'), titles[name] || 'ASH');
    $('workspaceTitle')?.focus({ preventScroll: true });
    const help = {
      memory: 'Persistent memory is separate from temporary conversation history. Search, edit, promote, and delete saved items here.',
      agents: 'Worker lifecycle from the local backend. No simulated agents or progress are shown.',
      automation: 'Live job history and proposal decisions. Starting a run remains an explicit developer CLI action.',
      tasks: 'Create persistent pending tasks and review their live status. Starting development runs remains an explicit CLI action.',
      images: 'Generated files and image history are stored in unencrypted local storage. A selected external provider may receive the prompt.',
      repositories: 'Connected GitHub repositories, indexing status, token usage, and cross-repository search. Tokens stay on this device and are never sent to the browser.',
      integrations: 'Connected MCP servers and the four production studios. Reads run automatically; writes, publishing, payments and deletions each need your explicit approval.',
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
      clearComp.innerHTML = '<h3>Delete confirmation</h3><p>Clears the current conversation and this tab after confirmation. Other saved conversations and memory are kept.</p>';
      const clearRow=document.createElement('div'); clearRow.className='sog-row';
      const clearB=sogBtn('Clear current conversation','bad'); clearB.dataset.label='Clear current conversation';
      const clearFb=document.createElement('div'); clearFb.className='sog-feedback'; clearFb.setAttribute('role', 'status');
      clearB.addEventListener('click', async ()=>{
        if (clearB.dataset.confirm==='1') {
          clearB.disabled = true;
          try {
            await clearSavedConversation();
            clearB.dataset.confirm=''; clearB.dataset.state='done'; clearB.textContent='Cleared'; setFeedback(clearFb,'Current conversation cleared. Other saved conversations are kept.','good');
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
      exportChatBtn.textContent = 'Export current conversation (JSON)';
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
      box.appendChild(card('Your data controls', 'Export: use “Export my memory (JSON)” and “Export current conversation (JSON)”. Delete: remove items in Memory, or run `/memory delete <ID>` / disable memory; clear the current chat below. Account deletion: ASH has no cloud account in this local build; local data is stored in the ASH memory/ folder on this device and can be removed by the operator. Data-retention/legal requests for a deployed service must be handled by that service operator.'));
      box.appendChild(card('Terms & disclosures', 'Local-first beta software provided as-is; no warranty. AI responses can be wrong—verify important output. Quotas/rate limits depend on the provider you configure; ASH shows provider status but cannot guarantee third-party availability. Payments are optional and handled by the configured payment provider; ASH does not store card data. No compliance certification is claimed by this UI.'));
      const clear = document.createElement('button'); clear.textContent = 'Clear current conversation';
      clear.addEventListener('click', async () => {
        if (clear.dataset.confirm === '1') {
          clear.disabled = true;
          try {
            await clearSavedConversation();
            clear.dataset.confirm = ''; clear.textContent = 'Clear current conversation';
          } catch (error) {
            addMessage('ash', error.message || 'Could not clear conversation history.');
          } finally { clear.disabled = false; }
        } else {
          clear.dataset.confirm = '1'; clear.textContent = 'Confirm clear conversation';
          window.clearTimeout(clear._t);
          clear._t = window.setTimeout(() => {
            clear.dataset.confirm = ''; clear.textContent = 'Clear current conversation';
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

      // Read-only intelligence & infrastructure dashboard (existing endpoint).
      const infraCard = card('Intelligence & infrastructure', 'Loading provider status\u2026');
      box.appendChild(infraCard);
      Promise.all([api('/api/infra/status'), api('/api/capabilities')]).then(([infra, caps]) => {
        if (!currentScreenIs('settings', screenRenderToken)) return;
        infraCard.replaceChildren();
        const heading = document.createElement('h3'); heading.textContent = 'Intelligence & infrastructure'; infraCard.appendChild(heading);
        const body = document.createElement('div');
        fieldRow(body, 'zero-paid mode', infra.zero_paid_mode ? 'on' : 'off');
        fieldRow(body, 'offline capable', infra.offline_capable ? 'yes' : 'no local model');
        fieldRow(body, 'preferred local model', infra.local_preferred_model || 'none');
        fieldRow(body, 'device RAM budget', `${infra.local_max_ram_mb || 0} MB`);
        const providers = infra.providers || {};
        const providerNames = Object.keys(providers);
        if (!providerNames.length) fieldRow(body, 'providers', 'none configured');
        providerNames.forEach((name) => {
          const state = providers[name] || {};
          const usage = state.quota || {};
          fieldRow(body, name, [
            state.available ? 'available' : 'unavailable',
            state.privacy || null,
            state.in_cooldown ? `cooldown ${state.cooldown_remaining || 0}s` : null,
            state.latency_ms ? `${state.latency_ms} ms` : null,
            `${usage.daily_requests || 0} req today`,
          ].filter(Boolean).join(' \u00b7 '));
        });
        fieldRow(body, 'chat models', (caps.text_chat || []).join(', ') || 'none');
        fieldRow(body, 'image models', (caps.image_generation || [])
          .map((item) => (typeof item === 'string' ? item : item.name || item.id))
          .filter(Boolean).join(', ') || 'none');
        infraCard.appendChild(body);
      }).catch(() => {
        if (!currentScreenIs('settings', screenRenderToken)) return;
        infraCard.replaceChildren();
        const heading = document.createElement('h3'); heading.textContent = 'Intelligence & infrastructure'; infraCard.appendChild(heading);
        const note = document.createElement('p'); note.textContent = 'Provider status is unavailable on this server.';
        infraCard.appendChild(note);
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
          'Export conversation: Settings → “Export current conversation (JSON)”.',
          'Delete memory: Memory screen → delete an item, or use /memory delete <id> / memory off.',
          'Delete saved conversation: Settings → “Clear current conversation” and confirm.',
          'Delete generated images: Images → delete and confirm. Remove app preference data from this browser’s site storage.',
          'Account deletion: no cloud account exists in this local build. For a deployed hosted service, contact the operator for account/data deletion requests.',
        ]));
        box.appendChild(card('AI & third-party disclosure', [
          'AI output may be incorrect or incomplete.',
          'Configured external AI providers may receive prompts and relevant conversation context. Review the provider’s terms/privacy and select local-only mode when cloud processing is not acceptable.',
          'Payments, when configured, are handled by the selected payment provider; ASH does not collect card numbers.',
        ]));
        const exportChat = document.createElement('button'); exportChat.textContent = 'Export current conversation (JSON)';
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
    } else if (name === 'repositories') {
      loadRepositoryWorkspace();
    } else if (name === 'integrations') {
      loadIntegrationWorkspace();
    } else loadWorkspace(name);
  }

  async function watchMcpTask(taskId, container) {
    const panel = document.createElement('div');
    container.prepend(panel);
    let ticks = 0;
    const tick = async () => {
      ticks += 1;
      let task;
      try { task = await api(`/api/mcp/task?id=${encodeURIComponent(taskId)}`); }
      catch (error) { panel.replaceChildren(card('Task unavailable', error.message)); return; }
      panel.replaceChildren(card(`Task ${taskId}`, [
        ['State', task.state], ['Request', task.request],
      ]));
      const events = (task.events || []).slice(-25).map((event) => {
        const stamp = new Date(event.ts * 1000).toLocaleTimeString();
        return `${stamp} · ${event.kind}${event.step_id ? ` [${event.step_id}]` : ''}: ${event.message}`;
      });
      panel.appendChild(card('Live timeline', events.length ? events : ['No events yet.']));
      if (['completed', 'failed', 'cancelled', 'partial', 'waiting_approval'].includes(task.state)) {
        if (task.state === 'waiting_approval') await showMcpApprovals(taskId, panel, container);
        return;
      }
      setTimeout(tick, Math.min(1000 + ticks * 100, 4000));
    };
    await tick();
  }

  async function showMcpApprovals(taskId, panel, container) {
    let data;
    try { data = await api('/api/mcp/approvals'); }
    catch (error) { panel.appendChild(card('Approvals unavailable', error.message)); return; }
    const entry = (data.pending || []).find((item) => item.task_id === taskId);
    if (!entry) {
      panel.appendChild(card('Approval required', 'This request is no longer pending. Refresh to see the final state.'));
      return;
    }
    (entry.approval_requests || []).forEach((request) => {
      const row = card(`Approval needed: ${request.permission}`, [
        ['Tool', `${request.server}:${request.tool}`],
        ['Step', request.step_id],
        ['Why', request.reason],
      ]);
      const actions = document.createElement('div'); actions.className = 'sog-row';
      const approve = sogBtn('Approve', 'primary');
      const deny = sogBtn('Deny', 'bad');
      const decide = async (allowed) => {
        approve.disabled = true; deny.disabled = true;
        try {
          await api('/api/mcp/resume', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ task_id: taskId, approvals: { [request.key]: allowed } }),
          });
          setTimeout(() => watchMcpTask(taskId, container), 400);
        } catch (error) {
          panel.appendChild(card('Could not resume', error.message));
        }
      };
      approve.addEventListener('click', () => decide(true));
      deny.addEventListener('click', () => decide(false));
      actions.append(approve, deny);
      row.appendChild(actions);
      panel.appendChild(row);
    });
  }

  async function loadIntegrationWorkspace() {
    const box = $('workspaceData');
    if (STATIC_PREVIEW) { box.replaceChildren(); box.appendChild(card('Static preview', previewNotice())); return; }
    const loadToken = screenRenderToken;
    box.replaceChildren(card('Loading', 'Reading MCP integrations…'));
    let status;
    try { status = await api('/api/mcp/status'); }
    catch (error) { box.replaceChildren(card('MCP hub unavailable', error.message)); return; }
    if (!currentScreenIs('integrations', loadToken)) return;
    box.replaceChildren();
    box.appendChild(card('MCP hub', [
      ['Servers available', `${status.available} of ${status.server_count}`],
      ['Discovered tools', String(status.tool_count)],
      ['Studios', status.studios.map((studio) => `${studio.label}: ${studio.available_servers}/${studio.total_servers} servers`).join(' · ')],
    ]));

    const actions = document.createElement('div');
    actions.className = 'sog-row';
    actions.style.marginBottom = '10px';
    const refresh = sogBtn('Refresh discovery', 'primary');
    refresh.addEventListener('click', async () => {
      refresh.disabled = true; refresh.textContent = 'Discovering…';
      try {
        const report = await api('/api/mcp/discover', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
        });
        refresh.textContent = `Refreshed: ${report.ok_count}/${report.server_count} servers`;
        setTimeout(() => { if (currentScreenIs('integrations', loadToken)) loadIntegrationWorkspace(); }, 700);
      } catch (error) {
        refresh.disabled = false; refresh.textContent = 'Refresh discovery';
        box.prepend(card('Discovery failed', error.message));
      }
    });
    actions.appendChild(refresh);
    const toggleTools = sogBtn('Show tools');
    actions.appendChild(toggleTools);
    box.appendChild(actions);
    const toolsBox = document.createElement('div');
    box.appendChild(toolsBox);
    toggleTools.addEventListener('click', async () => {
      if (toolsBox.dataset.open === '1') {
        toolsBox.replaceChildren(); toolsBox.dataset.open = '0'; toggleTools.textContent = 'Show tools'; return;
      }
      toolsBox.dataset.open = '1'; toggleTools.textContent = 'Hide tools';
      toolsBox.replaceChildren(card('Loading tools', 'Reading the discovery cache…'));
      try {
        const data = await api('/api/mcp/tools');
        toolsBox.replaceChildren(card(`Discovered tools (${data.tools.length})`,
          data.tools.slice(0, 300).map((tool) => `${tool.server} · ${tool.name}: ${tool.description.slice(0, 140)}`)));
      } catch (error) {
        toolsBox.replaceChildren(card('Tools unavailable', error.message));
      }
    });

    status.studios.forEach((studio) => {
      box.appendChild(card(studio.label, [
        ['Description', studio.description],
        ['Servers', studio.servers.map((server) => `${server.server} (${server.status}${server.tool_count ? `, ${server.tool_count} tools` : ''})`).join('\n')],
        ['Capabilities', studio.capabilities.join(', ')],
      ]));
    });

    const form = document.createElement('form');
    form.className = 'memory-form';
    const input = document.createElement('input');
    input.placeholder = 'Describe what you want to make or do…';
    input.maxLength = 2000;
    input.setAttribute('aria-label', 'MCP request');
    const submit = document.createElement('button');
    submit.type = 'submit'; submit.className = 'sog-btn primary'; submit.textContent = 'Plan task';
    form.append(input, submit);
    box.appendChild(form);

    const planBox = document.createElement('div');
    box.appendChild(planBox);
    const taskBox = document.createElement('div');
    box.appendChild(taskBox);
    let currentPlan = null;

    const renderPlan = () => {
      if (!currentPlan) return;
      planBox.replaceChildren();
      planBox.appendChild(card(`Plan: ${currentPlan.request}`, [
        ['Studio', currentPlan.studio || 'auto'],
        ['Steps', String(currentPlan.steps.length)],
        ['Missing capabilities', (currentPlan.missing || []).join(', ') || 'none'],
      ]));
      if ((currentPlan.notes || []).length) planBox.appendChild(card('Notes', currentPlan.notes));
      planBox.appendChild(card('Steps', currentPlan.steps.map((step, index) =>
        `${index + 1}. ${step.id} · ${step.capability || step.tool || 'tool'} · ${step.description}`)));
      if (!currentPlan.steps.length) return;
      const run = sogBtn('Run plan', 'primary');
      run.addEventListener('click', async () => {
        run.disabled = true;
        try {
          const started = await api('/api/mcp/run', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ plan: currentPlan }),
          });
          watchMcpTask(started.task_id, taskBox);
        } catch (error) {
          run.disabled = false;
          taskBox.appendChild(card('Could not start', error.message));
        }
      });
      planBox.appendChild(run);
    };

    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      const request = input.value.trim();
      if (request.length < 3) return;
      submit.disabled = true;
      planBox.replaceChildren(card('Planning', request));
      try {
        currentPlan = await api('/api/mcp/plan', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ request }),
        });
      } catch (error) {
        planBox.replaceChildren(card('Planning failed', error.message));
        submit.disabled = false;
        return;
      }
      submit.disabled = false;
      renderPlan();
    });
  }

  async function loadWorkspace(name) {
    const box = $('workspaceData');
    if (STATIC_PREVIEW) { box.replaceChildren(); box.appendChild(card('Static preview', previewNotice())); return; }
    box.appendChild(card('Loading', 'Reading live ASH state…'));
    const loadToken = screenRenderToken;
    if (name === 'agents') {
      try {
        const overview = await api('/api/agents/overview');
        if (!currentScreenIs(name, loadToken)) return;
        box.replaceChildren();
        box.appendChild(card('Proposed vs executed', 'Roster roles are definitions, not running processes. Progress and permissions below come from real backend records; no simulated activity is shown.'));
        const summary = overview.summary || {};
        const tasks = summary.tasks || {};
        const jobs = summary.jobs || {};
        const proposals = summary.proposals || {};
        const runs = summary.runs || {};
        box.appendChild(card('Real workspace status', {
          workers: summary.workers || { total: 0 },
          tasks: { total: tasks.total || 0, by_status: tasks.by_status || {} },
          jobs: { total: jobs.total || 0, by_status: jobs.by_status || {} },
          proposals: { total: proposals.total || 0, by_decision: proposals.by_decision || {} },
          orchestration_runs: { total: runs.total || 0 },
        }));
        const agents = Array.isArray(overview.agents) ? overview.agents : [];
        if (!agents.length) box.appendChild(card('Agent roster', 'No agent definitions reported.'));
        agents.forEach((agent) => {
          box.appendChild(card(agent.name || agent.id || 'Agent', {
            id: agent.id,
            specialization: agent.specialization,
            description: agent.description,
            permissions: agent.permissions || { tools: agent.tools || [], context_scope: agent.context_scope || [] },
            required_providers: agent.required_providers || [],
            harnesses: agent.harnesses || [],
            progress: agent.progress || { active_workers: 0, note: 'No simulated progress.' },
          }, 'agents'));
        });
        const runList = Array.isArray(overview.runs) ? overview.runs : [];
        if (runList.length) {
          const runsHeading = document.createElement('h3');
          runsHeading.textContent = 'Recent runs';
          box.appendChild(runsHeading);
          runList.forEach((run) => box.appendChild(runCard(run)));
        }
        else box.appendChild(card('Orchestration runs', 'No recorded workforce runs yet.'));
        return;
      } catch (error) {
        if (!currentScreenIs(name, loadToken)) return;
        box.replaceChildren();
        box.appendChild(card('Agents workspace unavailable', error.message));
        return;
      }
    }
    const endpoints = name === 'tasks' ? ['/api/tasks'] : ['/api/jobs', '/api/proposals'];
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
        const title = endpoints[index].includes('/agents') ? 'Agent roster'
          : endpoints[index].includes('workers') ? 'Worker status (running)'
          : endpoints[index].includes('tasks') ? 'Task status'
          : endpoints[index].includes('jobs') ? 'Job history (executed)'
          : 'Proposals (not executed until approved)';
        if (data.warning) { box.appendChild(card(title + ' unavailable', data.warning)); return; }
        if (Array.isArray(values) && values.length) values.forEach((item) => {
          const kind = endpoints[index].includes('/agents') ? 'agents'
            : endpoints[index].includes('workers') ? 'workers'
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
    // Local-only indicator: streaming transport is opt-in and default OFF.
    const streamRow = document.createElement('div');
    streamRow.className = 'trace-row';
    const streamLabel = document.createElement('span');
    streamLabel.textContent = 'Streaming mode';
    const streamValue = document.createElement('span');
    streamValue.textContent = window.ASH_STREAMING === true ? 'on (opt-in)' : 'off (default)';
    streamRow.appendChild(streamLabel);
    streamRow.appendChild(streamValue);
    box.appendChild(streamRow);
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
    const countEntries = (value) => {
      if (Array.isArray(value)) return value.length;
      if (value && typeof value === 'object') return Object.keys(value).length;
      return 0;
    };
    const divergences = status.divergences || {};
    const divergent = countEntries(divergences.tasks) + countEntries(divergences.jobs);
    if (status.state_error) {
      box.textContent = 'Runtime state unavailable · local state could not be read';
    } else if (jobs || workers) {
      box.textContent = `${jobs} job${jobs === 1 ? '' : 's'} · ${workers} worker${workers === 1 ? '' : 's'} active`;
    } else {
      box.textContent = tasks ? `${tasks} task${tasks === 1 ? '' : 's'} queued` : 'Idle · ready for tasks';
    }
    if (!status.state_error && divergent) {
      box.textContent += ` · ${divergent} state divergence${divergent === 1 ? '' : 's'}`;
    }
    // The bar is a workload split (active jobs vs open items), not completion.
    const total = jobs + tasks;
    const fill = $('taskProgress');
    if (fill) fill.style.transform = `scaleX(${total ? Math.max(0.08, Math.round((jobs / total) * 100) / 100) : 0})`;
    const label = $('taskProgressLabel');
    if (label) {
      label.textContent = status.state_error
        ? 'Progress unavailable while runtime state is unreadable.'
        : total
          ? `Workload split: ${jobs} active job${jobs === 1 ? '' : 's'} of ${total} open item${total === 1 ? '' : 's'} (not a completion percentage).`
          : 'No active workload.';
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
      // sequential vs ~26 ms parallel on-device). Recent runs must never
      // take the whole status panel down, so its failure resolves to null.
      const [status, trace, memory, runs] = await Promise.all([
        api('/api/status'), api('/api/trace'), api('/api/memory'),
        api('/api/agents/runs').catch(() => null),
      ]);
      setTextIfChanged($('networkStatus'), 'Local service connected');
      setTextIfChanged($('version'), 'v' + status.version + ' · ' + status.release);
      setTextIfChanged($('jobs'), status.counts.jobs);
      setTextIfChanged($('tasks'), status.counts.tasks);
      setTextIfChanged($('workers'), status.counts.workers);
      setTextIfChanged($('homeActivity'), `Jobs ${status.counts.jobs} \u00b7 Tasks ${status.counts.tasks} \u00b7 Workers ${status.counts.workers}`);
      renderPulse(status);
      renderAgentSurface(status);
      renderRecentRuns(runs && Array.isArray(runs.runs) ? runs.runs : []);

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

  let lastUserMessage = '';
  let pendingReply = false;
  let activeController = null;

  function clearRetryActions() {
    document.querySelectorAll('#messages .msg-action[data-action="regenerate"], #messages .msg-action[data-action="retry"]')
      .forEach((button) => button.remove());
  }

  function dropLastStoredMessage(role) {
    try {
      const history = JSON.parse(sessionStorage.getItem('ash-conversation') || '[]');
      if (Array.isArray(history) && history.length && history[history.length - 1].role === role) {
        history.pop();
        sessionStorage.setItem('ash-conversation', JSON.stringify(history));
      }
    } catch { /* Browser storage unavailable: the visible conversation still works. */ }
  }

  function showTyping() {
    const row = document.createElement('div');
    row.className = 'msg ash typing';
    row.setAttribute('aria-label', 'ASH is thinking');
    const bubble = document.createElement('div');
    bubble.className = 'bubble';
    for (let dot = 0; dot < 3; dot += 1) bubble.appendChild(document.createElement('span'));
    row.appendChild(bubble);
    $('messages').appendChild(row);
    $('messages').scrollTop = $('messages').scrollHeight;
    return row;
  }

  async function regenerate(row) {
    if (pendingReply || !lastUserMessage) return;
    row.remove();
    dropLastStoredMessage('ash');
    await requestReply(lastUserMessage);
  }

  async function requestReply(message) {
    if (pendingReply) return;
    pendingReply = true;
    lastUserMessage = message;
    clearRetryActions();
    $('composer').classList.add('busy');
    $('send').disabled = true;
    const stopButton = $('stop');
    if (stopButton) stopButton.hidden = false;
    activeController = typeof AbortController === 'function' ? new AbortController() : null;
    const turnGen = liveGen; let liveScheduled = false;
    setOrb('processing', 'ASH is thinking');
    const typing = showTyping();
    // Streaming bubble state (only used when ASH_STREAMING is on).
    let streamedRow = null;
    let accumulatedStream = '';
    const renderStreamed = (text) => {
      if (!streamedRow) return;
      const bubble = streamedRow.querySelector('.bubble');
      if (bubble) { bubble.replaceChildren(); renderMarkdown(text, bubble); }
      streamedRow.dataset.plain = text;
      $('messages').scrollTop = $('messages').scrollHeight;
    };
    const persistStreamed = (text) => {
      try {
        const history = JSON.parse(sessionStorage.getItem('ash-conversation') || '[]');
        history.push({ role: 'ash', text: String(text), at: Date.now() });
        sessionStorage.setItem('ash-conversation', JSON.stringify(history.slice(-100)));
      } catch { /* Visible conversation still works without storage. */ }
    };
    const chatFallback = () => api('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      signal: activeController ? activeController.signal : undefined,
      body: JSON.stringify({ message })
    });
    try {
      let result;
      const streamingOn = window.ASH_STREAMING === true && !STATIC_PREVIEW &&
        typeof createSSEParser === 'function' && typeof fetch === 'function';
      if (!streamingOn) {
        result = await chatFallback();
      } else {
        const token = document.querySelector('meta[name="ash-token"]')?.content;
        const response = await fetch('/api/chat/stream', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            ...(token ? { 'X-ASH-Token': token } : {}),
          },
          signal: activeController ? activeController.signal : undefined,
          body: JSON.stringify({ message })
        });
        const contentType = response.headers.get('content-type') || '';
        if (!contentType.includes('text/event-stream') ||
            !response.body || typeof response.body.getReader !== 'function') {
          // Older/plain-JSON server: keep its reply if it has one, else use
          // the unchanged /api/chat flow.
          let data = null;
          try { data = await response.json(); } catch { data = null; }
          result = (response.ok && data && typeof data.reply === 'string')
            ? { reply: data.reply }
            : await chatFallback();
        } else {
          typing.remove();
          streamedRow = addMessage('ash', '', { persist: false, onRetry: regenerate });
          accumulatedStream = '';
          const decoder = new TextDecoder();
          const parser = createSSEParser();
          const reader = response.body.getReader();
          let finalReply = null;
          let streamError = null;
          let lastRender = 0;
          const handleEvent = (evt) => {
            if (evt.event === 'delta' && evt.data && typeof evt.data.text === 'string') {
              accumulatedStream += evt.data.text;
              const now = Date.now();
              if (now - lastRender >= 80) { lastRender = now; renderStreamed(accumulatedStream); }
            } else if (evt.event === 'done' && evt.data) {
              finalReply = typeof evt.data.reply === 'string' ? evt.data.reply : accumulatedStream;
            } else if (evt.event === 'error') {
              streamError = evt.data || {};
              if (typeof streamError.partial === 'string' && streamError.partial) {
                accumulatedStream = streamError.partial;
              }
            }
          };
          try {
            for (;;) {
              const { done, value } = await reader.read();
              if (done) break;
              parser.push(decoder.decode(value, { stream: true })).forEach(handleEvent);
            }
            parser.flush().forEach(handleEvent);
          } catch (streamReadError) {
            // Stop/abort: keep whatever arrived, then let the outer catch
            // show the usual "Reply stopped." handling.
            if (accumulatedStream) { renderStreamed(accumulatedStream); persistStreamed(accumulatedStream); }
            throw streamReadError;
          }
          if (streamError) {
            renderStreamed(accumulatedStream);
            if (accumulatedStream) persistStreamed(accumulatedStream);
            result = { reply: accumulatedStream, interrupted: true, error: streamError.error || '' };
          } else {
            const fullReply = finalReply == null ? accumulatedStream : finalReply;
            renderStreamed(fullReply);
            persistStreamed(fullReply);
            result = { reply: fullReply };
          }
        }
      }
      typing.remove();
      if (!streamedRow) {
        addMessage('ash', result.reply || 'No response.', { onRetry: regenerate });
      } else if (result.interrupted) {
        addMessage('ash', 'Reply interrupted — the partial text above was kept.', { error: true, onRetry: lastUserMessage ? regenerate : undefined });
      }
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
      typing.remove();
      if (error && error.name === 'AbortError') {
        addMessage('ash', 'Reply stopped.', { onRetry: lastUserMessage ? regenerate : undefined });
        setOrb('idle', 'ASH is ready');
      } else {
        addMessage('ash', 'Connection error: ' + error.message, { error: true, onRetry: lastUserMessage ? regenerate : undefined });
        setOrb('error', 'ASH could not respond');
        if (liveActive) setLiveCaption('Connection error: ' + error.message);
      }
    } finally {
      pendingReply = false;
      activeController = null;
      if (stopButton) stopButton.hidden = true;
      $('composer').classList.remove('busy');
      $('send').disabled = false;
      const voiceState = $('voiceState');
      if (voiceState && /Voice captured/.test(voiceState.textContent || '')) {
        setVoiceUi('idle', 'Voice idle');
      }
      if (liveActive && turnGen === liveGen && !liveScheduled) scheduleLiveTurn(turnGen, 500);
      refresh();
    }
  }

  const MAX_ATTACHMENT_BYTES = 8 * 1024;
  const MAX_ATTACHMENT_TOTAL = 12 * 1024;
  // The server refuses bodies over 16,000 bytes; keep a margin for the
  // message text and the per-file wrapper lines.
  const MAX_REQUEST_BYTES = 15 * 1024;
  // Text attachments are sent with the message and are byte-capped below the
  // server limit. Image previews are client-side only (FileReader data URL):
  // they are shown locally but never transmitted, so they are exempt from the
  // message byte caps — but capped here to avoid freezing the WebView.
  const MAX_IMAGE_PREVIEW_BYTES = 512 * 1024;
  const MAX_IMAGE_PREVIEWS = 3;
  let attachmentFiles = [];
  let imagePreviews = [];

  function byteLength(text) {
    if (typeof TextEncoder === 'function') return new TextEncoder().encode(text).length;
    return text.length;
  }

  function attachmentBytes() {
    return attachmentFiles.reduce(
      (total, file) => total + byteLength(file.text) + byteLength(file.name) + 16, 0,
    );
  }

  function renderAttachments() {    const box = $('attachments');
    if (!box) return;
    box.replaceChildren();
    box.hidden = attachmentFiles.length === 0 && imagePreviews.length === 0;
    attachmentFiles.forEach((file, index) => {
      const chip = document.createElement('span');
      chip.className = 'attach-chip';
      chip.appendChild(document.createTextNode(file.name));
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'attach-remove';
      remove.setAttribute('aria-label', 'Remove ' + file.name);
      remove.textContent = '\u00d7';
      remove.addEventListener('click', () => { attachmentFiles.splice(index, 1); renderAttachments(); });
      chip.appendChild(remove);
      box.appendChild(chip);
    });
    imagePreviews.forEach((preview, index) => {
      const chip = document.createElement('span');
      chip.className = 'attach-chip attach-image';
      const img = document.createElement('img');
      img.className = 'attach-image-thumb';
      img.src = preview.dataUrl;
      img.alt = 'Preview of ' + preview.name;
      img.loading = 'lazy';
      chip.appendChild(img);
      const name = document.createElement('span');
      name.className = 'attach-image-name';
      name.textContent = preview.name;
      chip.appendChild(name);
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'attach-remove';
      remove.setAttribute('aria-label', 'Remove ' + preview.name);
      remove.textContent = '\u00d7';
      remove.addEventListener('click', () => { imagePreviews.splice(index, 1); renderAttachments(); });
      chip.appendChild(remove);
      box.appendChild(chip);
    });
  }

  function resetAttachments() {
    attachmentFiles = [];
    imagePreviews = [];
    renderAttachments();
  }

  function outgoingMessage(message) {
    // Only text attachments are transmitted; image previews are local-only.
    if (!attachmentFiles.length) return message;
    if (typeof buildOutgoingMessage === 'function') return buildOutgoingMessage(attachmentFiles, message);
    const files = attachmentFiles.map((file) => `[Attached file: ${file.name}]\n\`\`\`\n${file.text}\n\`\`\`\n`).join('\n');
    return files + '\n' + message;
  }

  // Older WebViews have no File.text(); fall back to FileReader.
  function readFileText(file) {
    if (typeof file.text === 'function') return file.text();
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ''));
      reader.onerror = () => reject(new Error('could not read file'));
      reader.readAsText(file);
    });
  }

  function readImageDataUrl(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = () => reject(new Error('could not read image'));
      reader.readAsDataURL(file);
    });
  }

  function safeAttachmentName(name) {
    const raw = typeof name === 'string' && name ? name : 'attachment';
    return raw.replace(/[\x00-\x1f\x7f]/g, '').slice(0, 120) || 'attachment';
  }

  $('attach')?.addEventListener('click', () => $('attachInput')?.click());
  $('attachInput')?.addEventListener('change', async () => {
    const input = $('attachInput');
    const picked = Array.from(input.files || []);
    input.value = '';
    for (const file of picked) {
      const fileName = safeAttachmentName(file.name);
      if (file.type.startsWith('image/')) {
        if (imagePreviews.length >= MAX_IMAGE_PREVIEWS) {
          addMessage('ash', `Image previews are limited to ${MAX_IMAGE_PREVIEWS} per message; ${fileName} was not added.`, { persist: false });
          continue;
        }
        if (file.size > MAX_IMAGE_PREVIEW_BYTES) {
          addMessage('ash', `${fileName} is larger than 512 KB and was not added as a preview.`, { persist: false });
          continue;
        }
        try {
          const dataUrl = await readImageDataUrl(file);
          if (typeof isSafeImagePreview === 'function' ? !isSafeImagePreview(dataUrl)
              : (typeof dataUrl !== 'string' || !dataUrl.startsWith('data:image/'))) {
            addMessage('ash', `${fileName} is not a supported image preview.`, { persist: false });
            continue;
          }
          if (imagePreviews.some((p) => p.name === fileName && p.dataUrl === dataUrl)) {
            addMessage('ash', `${fileName} is already attached as a preview.`, { persist: false });
            continue;
          }
          imagePreviews.push({ name: fileName, dataUrl, size: file.size });
        } catch {
          addMessage('ash', `${fileName} could not be read as an image preview.`, { persist: false });
        }
        continue;
      }
      if (file.size > MAX_ATTACHMENT_BYTES) {
        addMessage('ash', `${fileName} is larger than 8 KB and was not attached (text attachments only).`, { persist: false });
        continue;
      }
      try {
        const text = await readFileText(file);
        const bytes = byteLength(text);
        if (!text.trim()) {
          addMessage('ash', `${fileName} is empty and was not attached.`, { persist: false });
          continue;
        }
        if (attachmentFiles.some((f) => f.name === fileName && f.text === text)) {
          addMessage('ash', `${fileName} is already attached.`, { persist: false });
          continue;
        }
        if (bytes > MAX_ATTACHMENT_BYTES || attachmentBytes() + bytes > MAX_ATTACHMENT_TOTAL) {
          addMessage('ash', `Attachments are limited to 8 KB per file and 12 KB total; ${fileName} was not added.`, { persist: false });
          continue;
        }
        attachmentFiles.push({ name: fileName, text });
      } catch {
        addMessage('ash', `${fileName} could not be read as a text attachment.`, { persist: false });
      }
    }
    renderAttachments();
  });

  $('composer').addEventListener('submit', (event) => {
    event.preventDefault();
    if (STATIC_PREVIEW) { addMessage('ash', previewNotice()); return; }
    const message = $('input').value.trim();
    if (pendingReply) return;
    if (!message && !attachmentFiles.length) {
      if (imagePreviews.length) {
        addMessage('ash', 'Image previews stay on this device and are not sent. Add a message to send, or remove the preview.', { persist: false });
      }
      return;
    }
    const outgoing = outgoingMessage(message);
    if (byteLength(outgoing) > MAX_REQUEST_BYTES) {
      addMessage('ash', 'Message plus attachments exceed the 15 KB request limit. Shorten the message or remove an attachment.', { persist: false });
      return;
    }
    const names = attachmentFiles.map((file) => file.name);
    const imageNames = imagePreviews.map((p) => p.name);
    const allNames = [...names, ...imageNames];
    const imageNote = imagePreviews.length
      ? `\n\n🖼️ Image preview(s) shown locally (${imagePreviews.length}); image files are not transmitted with this message.`
      : '';
    const shown = [
      message,
      allNames.length ? `\u{1F4CE} ${allNames.join(', ')}` : '',
    ].filter(Boolean).join('\n\n');
    addMessage('user', shown + imageNote, {
      images: imagePreviews.map((p) => ({ name: p.name, dataUrl: p.dataUrl })),
    });
    $('input').value = '';
    resetAttachments();
    requestReply(outgoing);
  });

  $('stop')?.addEventListener('click', () => { if (activeController) activeController.abort(); });

  const chatSearch = $('chatSearch');
  function applyChatFilter() {
    const query = (chatSearch ? chatSearch.value : '').trim().toLowerCase();
    let shown = 0;
    let total = 0;
    document.querySelectorAll('#messages .msg').forEach((row) => {
      // The typing row is transient: hide it while searching, never count it.
      if (row.classList.contains('typing')) { row.hidden = Boolean(query); return; }
      total += 1;
      // Match the reply text only: action labels ("Copy", "Regenerate")
      // would otherwise make every message match common words.
      const bubble = row.querySelector('.bubble');
      const haystack = ((bubble || row).textContent || '').toLowerCase();
      const match = !query || haystack.includes(query);
      row.hidden = !match;
      if (match) shown += 1;
    });
    const status = $('chatSearchStatus');
    if (status) status.textContent = query ? `${shown}/${total}` : '';
  }
  if (chatSearch) chatSearch.addEventListener('input', applyChatFilter);
  // New messages arriving during an active query are filtered immediately.
  window.ashFilterConversation = applyChatFilter;

  // -- Local conversation history --------------------------------------
  function conversationTime(seconds) {
    const value = Number(seconds);
    if (!Number.isFinite(value) || value <= 0) return '';
    try { return new Date(value * 1000).toLocaleString(); } catch { return ''; }
  }

  function renderConversationList(data) {
    const list = $('conversationList');
    if (!list) return;
    list.replaceChildren();
    const items = data.conversations || [];
    if (!items.length) { list.appendChild(card('No conversations', 'Send a message to start one.')); return; }
    if (data.message_limit) {
      list.appendChild(card('Working context', `The assistant uses the last ${data.message_limit} messages of a conversation; the full conversation stays saved on this device.`));
    }
    items.forEach((item) => {
      const row = document.createElement('div');
      row.className = 'conversation-row' + (item.id === data.active ? ' active' : '');
      const info = document.createElement('div');
      info.className = 'conversation-info';
      const title = document.createElement('b');
      title.textContent = item.title || 'Untitled';
      const meta = document.createElement('small');
      meta.textContent = `${item.message_count} message${item.message_count === 1 ? '' : 's'} · ${conversationTime(item.updated_at)}`;
      info.append(title, meta);
      const actions = document.createElement('div');
      actions.className = 'conversation-actions';
      const busy = Boolean(pendingReply);
      const open = sogBtn(item.id === data.active ? 'Current' : 'Open');
      open.disabled = item.id === data.active || busy;
      open.addEventListener('click', () => conversationAction('/api/conversations/open', { id: item.id }));
      const rename = sogBtn('Rename');
      rename.disabled = busy;
      rename.addEventListener('click', async () => {
        const next = window.prompt('Rename conversation', item.title || '');
        if (next === null) return;
        await conversationAction('/api/conversations/rename', { id: item.id, title: next });
      });
      const remove = sogBtn('Delete', 'bad');
      remove.disabled = busy;
      remove.addEventListener('click', async () => {
        if (remove.dataset.confirm !== '1') {
          remove.dataset.confirm = '1';
          remove.textContent = 'Confirm delete';
          window.setTimeout(() => { remove.dataset.confirm = ''; remove.textContent = 'Delete'; }, 2500);
          return;
        }
        await conversationAction('/api/conversations/delete', { id: item.id, confirm: true });
      });
      actions.append(open, rename, remove);
      row.append(info, actions);
      list.appendChild(row);
    });
  }

  function renderConversationMessages(messages) {
    $('messages').replaceChildren();
    const mapped = (messages || []).map((message) => ({
      role: message.role === 'assistant' ? 'ash' : 'user',
      text: message.content,
    })).filter((message) => typeof message.text === 'string' && message.text.trim());
    try {
      sessionStorage.setItem('ash-conversation', JSON.stringify(mapped.map((message) => ({ ...message, at: Date.now() }))));
    } catch { /* Storage unavailable: the server remains the source of truth. */ }
    if (!mapped.length) {
      addMessage('ash', 'New conversation. Ask me anything — saved memories still apply.', { persist: false });
      return;
    }
    mapped.forEach((message) => addMessage(message.role, message.text, { persist: false }));
  }

  let conversationSeq = 0;
  let conversationBusy = false;

  async function conversationAction(path, payload) {
    if (pendingReply) {
      addMessage('ash', 'Wait for the current reply to finish, or stop it, before switching conversations.', { persist: false });
      return;
    }
    if (conversationBusy) return; // one action at a time: no double-create
    conversationBusy = true;
    const seq = ++conversationSeq;
    try {
      await api(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await api('/api/conversations');
      if (seq !== conversationSeq) return; // a newer action already won
      renderConversationList(data);
      renderConversationMessages(data.messages || []);
      resetAttachments();
      lastUserMessage = '';
    } catch (error) {
      addMessage('ash', 'Conversation error: ' + error.message, { persist: false });
    } finally {
      conversationBusy = false;
    }
  }

  async function loadConversations() {
    const list = $('conversationList');
    if (!list) return;
    if (STATIC_PREVIEW) { list.replaceChildren(card('Static preview', previewNotice())); return; }
    list.replaceChildren(card('Loading', 'Reading local conversations…'));
    try {
      renderConversationList(await api('/api/conversations'));
    } catch (error) {
      list.replaceChildren(card('Conversations unavailable', error.message));
    }
  }

  $('chatHistory')?.addEventListener('click', () => {
    const panel = $('conversationPanel');
    if (!panel) return;
    const opening = panel.hidden;
    panel.hidden = !opening;
    $('chatHistory').setAttribute('aria-expanded', String(opening));
    if (opening) loadConversations();
  });
  $('closeConversations')?.addEventListener('click', () => {
    const panel = $('conversationPanel');
    if (panel) panel.hidden = true;
    $('chatHistory')?.setAttribute('aria-expanded', 'false');
  });
  $('newConversation')?.addEventListener('click', () => conversationAction('/api/conversations/new', {}));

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
    const muteButton = $('liveMute');
    if (muteButton) muteButton.textContent = 'Mute';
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
    } else if (state === 'interrupted') {
      if (liveMuted) { setOrb('interrupted', 'Muted'); return; }
      if (liveRecognition) { setOrb('listening', 'Listening\u2026'); return; }
      setOrb('listening', 'Listening\u2026');
      scheduleLiveTurn(liveGen, 350);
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
      if (liveActive) setOrb('processing', 'ASH is thinking');
      else setOrb('idle', 'ASH is ready');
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
        if (!isLocalAssetUrl(order.url)) {
          addMessage('ash', 'Payment page URL was invalid.');
          return;
        }
        // The server appends an order-scoped capability token to Razorpay
        // checkout URLs. The session token is never put in a URL: it would
        // leak through history, logs and referrers.
        const url = location.origin + order.url;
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
        if (isLocalAssetUrl(result.url)) {
          preview.src = result.url;
          preview.hidden = false;
        }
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

  // Local server assets are same-origin paths; never javascript:, data:text or //host.
  // Backslashes and control characters are rejected too: browsers normalise
  // '/\evil.com' to '//evil.com' and would leave the origin.
  function isLocalAssetUrl(value) {
    if (typeof value !== 'string' || !value.startsWith('/')) return false;
    if (value.startsWith('//')) return false;
    return !/[\\\u0000-\u001f\u007f]/.test(value);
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
        const safeUrl = isLocalAssetUrl(item.url);
        const thumbnail = document.createElement('img');
        if (safeUrl) thumbnail.src = item.url;
        thumbnail.alt = safeUrl
          ? `Generated image: ${String(item.prompt || '').slice(0, 100)}`
          : 'Generated image unavailable';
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
        const download = document.createElement('a');
        if (safeUrl) {
          download.href = item.url;
          download.download = item.filename;
          download.textContent = 'Open image';
        } else {
          download.textContent = 'Image unavailable';
          download.setAttribute('aria-disabled', 'true');
        }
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

  // ========================================================================
  // Repository Intelligence dashboard
  // ========================================================================

  async function loadRepositoryWorkspace() {
    const box = $('workspaceData');
    if (STATIC_PREVIEW) {
      box.replaceChildren(card('Static preview', previewNotice()));
      return;
    }
    box.replaceChildren(card('Loading repository intelligence', 'Reading connected repositories and token usage…'));

    try {
      const [repos, usage, providers] = await Promise.all([
        api('/api/repos'),
        api('/api/token-optimizer/usage'),
        api('/api/token-optimizer/providers'),
      ]);
      if (!currentScreenIs('repositories', screenRenderToken)) return;
      box.replaceChildren();

      // Section 1: Connect a repository
      const connectSection = document.createElement('section');
      connectSection.className = 'sog-card';
      const connectHeading = document.createElement('h3');
      connectHeading.textContent = 'Connect a GitHub repository';
      connectSection.appendChild(connectHeading);
      const connectBody = document.createElement('div');
      connectBody.style.display = 'grid';
      connectBody.style.gap = '10px';
      connectBody.style.gridTemplateColumns = '1fr';

      const ownerInput = document.createElement('input');
      ownerInput.placeholder = 'owner (e.g. ash-assistant)';
      ownerInput.maxLength = 100;
      const repoInput = document.createElement('input');
      repoInput.placeholder = 'repository (e.g. ASH)';
      repoInput.maxLength = 100;
      const tokenInput = document.createElement('input');
      tokenInput.type = 'password';
      tokenInput.placeholder = 'GitHub personal access token (optional, for private repos)';
      tokenInput.maxLength = 200;
      const connectBtn = document.createElement('button');
      connectBtn.type = 'button';
      connectBtn.className = 'sog-btn primary';
      connectBtn.textContent = 'Connect repository';
      const connectStatus = document.createElement('p');
      connectStatus.className = 'note';
      connectStatus.setAttribute('role', 'status');

      connectBtn.addEventListener('click', async () => {
        const owner = ownerInput.value.trim();
        const repo = repoInput.value.trim();
        const token = tokenInput.value.trim() || undefined;
        if (!owner || !repo) {
          connectStatus.textContent = 'Owner and repository are required.';
          connectStatus.className = 'note sog-feedback bad';
          return;
        }
        connectBtn.disabled = true;
        connectStatus.textContent = 'Connecting…';
        try {
          await api('/api/repos/connect', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ full_name: `${owner}/${repo}`, token }),
          });
          connectStatus.textContent = `Connected ${owner}/${repo}. Tokens are stored on this device only.`;
          connectStatus.className = 'note sog-feedback good';
          ownerInput.value = ''; repoInput.value = ''; tokenInput.value = '';
          loadRepositoryWorkspace();
        } catch (error) {
          connectStatus.textContent = 'Connection failed: ' + error.message;
          connectStatus.className = 'note sog-feedback bad';
        } finally {
          connectBtn.disabled = false;
        }
      });

      connectBody.append(ownerInput, repoInput, tokenInput, connectBtn, connectStatus);
      connectSection.appendChild(connectBody);
      box.appendChild(connectSection);

      // Section 2: Connected repositories
      const reposSection = document.createElement('section');
      reposSection.className = 'sog-card';
      const reposHeading = document.createElement('h3');
      reposHeading.textContent = 'Connected repositories';
      reposSection.appendChild(reposHeading);
      const reposList = document.createElement('div');
      reposList.id = 'reposList';
      reposList.className = 'data-list';
      reposSection.appendChild(reposList);
      box.appendChild(reposSection);

      const repoArray = Array.isArray(repos.repos) ? repos.repos : [];
      if (!repoArray.length) {
        reposList.appendChild(card('No connected repositories', 'Connect a GitHub repository above. Public repositories work without a token; private repositories require an explicitly authorized GitHub token.'));
      } else {
        repoArray.forEach((repo) => {
          const node = document.createElement('article');
          node.className = 'data-card repo-card';
          const statusColor = repo.index_status === 'indexed' ? 'var(--sog-green)' : repo.index_status === 'indexing' ? 'var(--sog-cyan)' : 'var(--muted)';
          node.innerHTML = `
            <div style="display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:6px">
              <b style="font-size:15px">${escapeHtml(repo.full_name || repo.name)}</b>
              <span class="pill" style="font-size:11px;padding:4px 8px;border:1px solid ${statusColor};color:${statusColor};border-radius:999px">${repo.private ? 'private' : 'public'} · ${escapeHtml(String(repo.index_status || 'idle'))}</span>
              ${repo.token_configured ? '<span class="pill" style="font-size:11px;padding:4px 8px;border:1px solid var(--sog-border);color:var(--muted);border-radius:999px">token set</span>' : ''}
            </div>
            <div style="display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--muted);margin-bottom:8px">
              <span><b>Files indexed:</b> ${Number(repo.file_count) || 0}</span>
              <span><b>Branch:</b> ${escapeHtml(repo.default_branch || 'main')}</span>
              <span><b>Language:</b> ${escapeHtml(repo.language || '—')}</span>
              <span><b>Progress:</b> ${Math.max(0, Math.min(100, Number(repo.progress) || 0))}%</span>
            </div>
          `;
          const actions = document.createElement('div');
          actions.className = 'sog-row';
          actions.style.gap = '8px';
          const refreshBtn = document.createElement('button');
          refreshBtn.type = 'button'; refreshBtn.className = 'sog-btn'; refreshBtn.textContent = 'Refresh status';
          const indexBtn = document.createElement('button');
          indexBtn.type = 'button'; indexBtn.className = 'sog-btn'; indexBtn.textContent = repo.index_status === 'indexed' ? 'Re-index' : 'Index now';
          const disconnectBtn = document.createElement('button');
          disconnectBtn.type = 'button'; disconnectBtn.className = 'sog-btn bad'; disconnectBtn.textContent = 'Disconnect';

          refreshBtn.addEventListener('click', async () => {
            refreshBtn.disabled = true;
            try {
              await api('/api/repos/refresh', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ full_name: repo.full_name }) });
              loadRepositoryWorkspace();
            } catch (error) { addMessage('ash', 'Refresh failed: ' + error.message); } finally { refreshBtn.disabled = false; }
          });
          indexBtn.addEventListener('click', async () => {
            indexBtn.disabled = true;
            try {
              await api('/api/repos/index', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ full_name: repo.full_name }) });
              loadRepositoryWorkspace();
            } catch (error) { addMessage('ash', 'Indexing failed: ' + error.message); } finally { indexBtn.disabled = false; }
          });
          disconnectBtn.addEventListener('click', async () => {
            if (!confirm(`Disconnect ${repo.full_name} and remove its indexed data?`)) return;
            disconnectBtn.disabled = true;
            try {
              await api('/api/repos/disconnect', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ full_name: repo.full_name }) });
              loadRepositoryWorkspace();
            } catch (error) { addMessage('ash', 'Disconnect failed: ' + error.message); } finally { disconnectBtn.disabled = false; }
          });
          actions.append(refreshBtn, indexBtn, disconnectBtn);
          node.appendChild(actions);
          reposList.appendChild(node);
        });
      }

      // Section 3: Token usage
      const tokenSection = document.createElement('section');
      tokenSection.className = 'sog-card';
      const tokenHeading = document.createElement('h3');
      tokenHeading.textContent = 'Token usage & optimization';
      tokenSection.appendChild(tokenHeading);
      const tokenBody = document.createElement('div');
      const totals = usage.totals || {};
      const cache = usage.cache_effectiveness || {};
      tokenBody.innerHTML = `
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-bottom:12px">
          <div class="sog-component" style="padding:10px">
            <div style="font-size:11px;color:var(--muted);text-transform:uppercase">Total tokens</div>
            <div style="font-size:20px;font-variant-numeric:tabular-nums">${Number(totals.total_tokens) || 0}</div>
          </div>
          <div class="sog-component" style="padding:10px">
            <div style="font-size:11px;color:var(--muted);text-transform:uppercase">Input tokens</div>
            <div style="font-size:20px;font-variant-numeric:tabular-nums">${Number(totals.input_tokens) || 0}</div>
          </div>
          <div class="sog-component" style="padding:10px">
            <div style="font-size:11px;color:var(--muted);text-transform:uppercase">Output tokens</div>
            <div style="font-size:20px;font-variant-numeric:tabular-nums">${Number(totals.output_tokens) || 0}</div>
          </div>
          <div class="sog-component" style="padding:10px">
            <div style="font-size:11px;color:var(--muted);text-transform:uppercase">Cached input</div>
            <div style="font-size:20px;font-variant-numeric:tabular-nums">${Number(totals.cached_input_tokens) || 0}</div>
          </div>
        </div>
        <div style="font-size:12px;color:var(--muted);margin-bottom:8px">
          <span style="margin-right:12px"><b>Cache hit rate:</b> ${Number(cache.cache_ratio_percent) || 0}%</span>
          <span style="margin-right:12px"><b>Requests:</b> ${Number(totals.requests) || 0}</span>
          <span><b>Estimated cost:</b> $${(Number(totals.estimated_usd) || 0).toFixed(4)}</span>
        </div>
        <div style="font-size:11px;color:var(--muted)">Token figures are estimates from provider-reported usage where available, otherwise character-based estimation. Actual billing depends on your provider.</div>
      `;
      tokenSection.appendChild(tokenBody);
      box.appendChild(tokenSection);

      // Section 4: Provider usage
      const provSection = document.createElement('section');
      provSection.className = 'sog-card';
      const provHeading = document.createElement('h3');
      provHeading.textContent = 'Provider usage';
      provSection.appendChild(provHeading);
      const provBody = document.createElement('div');
      const provMap = usage.providers || {};
      const provEntries = Object.entries(provMap);
      if (!provEntries.length) {
        provBody.textContent = 'No provider usage recorded yet.';
      } else {
        provEntries.forEach(([pid, entry]) => {
          const row = document.createElement('div');
          row.className = 'trace-row';
          row.style.padding = '6px 0';
          row.style.borderBottom = '1px solid var(--sog-border)';
          const left = document.createElement('span');
          left.textContent = pid;
          const right = document.createElement('span');
          right.style.fontFamily = 'ui-monospace, monospace';
          right.style.fontSize = '12px';
          right.textContent = `${entry.input_tokens || 0} in / ${entry.output_tokens || 0} out · ${entry.requests || 0} req · ${entry.errors || 0} err`;
          row.append(left, right);
          provBody.appendChild(row);
        });
      }
      provSection.appendChild(provBody);
      box.appendChild(provSection);

      // Section 5: Cross-repository search
      const searchSection = document.createElement('section');
      searchSection.className = 'sog-card';
      const searchHeading = document.createElement('h3');
      searchHeading.textContent = 'Search across repositories';
      searchSection.appendChild(searchHeading);
      const searchBody = document.createElement('div');
      searchBody.style.display = 'grid';
      searchBody.style.gap = '10px';
      const searchInput = document.createElement('input');
      searchInput.placeholder = 'Search files and symbols across connected repositories';
      searchInput.maxLength = 200;
      const searchBtn = document.createElement('button');
      searchBtn.type = 'button';
      searchBtn.className = 'sog-btn primary';
      searchBtn.textContent = 'Search';
      const searchResults = document.createElement('div');
      searchResults.id = 'repoSearchResults';
      searchResults.className = 'data-list';
      searchBtn.addEventListener('click', async () => {
        const q = searchInput.value.trim();
        if (!q) { searchResults.replaceChildren(card('Enter a query to search.')); return; }
        searchBtn.disabled = true;
        searchResults.replaceChildren(card('Searching…', 'Querying connected repositories…'));
        try {
          const data = await api('/api/repos/search?query=' + encodeURIComponent(q));
          if (!currentScreenIs('repositories', screenRenderToken)) return;
          searchResults.replaceChildren();
          const results = Array.isArray(data.results) ? data.results : [];
          if (!results.length) {
            searchResults.appendChild(card('No matches', 'No files matched your query across connected repositories.'));
          } else {
            results.slice(0, 20).forEach((r) => {
              const node = document.createElement('div');
              node.className = 'trace-row';
              node.style.padding = '6px 0';
              node.style.borderBottom = '1px solid var(--sog-border)';
              const left = document.createElement('span');
              left.textContent = `${r.repository} › ${r.path}`;
              const right = document.createElement('span');
              right.style.fontSize = '11px';
              right.style.color = 'var(--muted)';
              right.textContent = `score ${r.score || 0}`;
              node.append(left, right);
              searchResults.appendChild(node);
            });
          }
        } catch (error) {
          searchResults.replaceChildren(card('Search unavailable', error.message));
        } finally {
          searchBtn.disabled = false;
        }
      });
      searchBody.append(searchInput, searchBtn, searchResults);
      searchSection.appendChild(searchBody);
      box.appendChild(searchSection);

    } catch (error) {
      if (!currentScreenIs('repositories', screenRenderToken)) return;
      box.replaceChildren(card('Unable to load repository dashboard', error.message));
    }
  }

  function escapeHtml(text) {
    if (typeof text !== 'string') return '';
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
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
    loadConversations();
    window.setInterval(() => { if (!document.hidden) refresh(); }, 60000);
  } else {
    addMessage('ash', previewNotice());
  }
