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

  function setOrb(state, label) {
    const orb = $('assistantOrb');
    orb.dataset.state = state;
    orb.setAttribute('aria-label', 'ASH ' + state);
    $('orbStatus').textContent = label;
  }

  function applyTheme(light) {
    document.body.classList.toggle('light', Boolean(light));
    const toggle = $('themeToggle');
    if (toggle) toggle.textContent = light ? 'Switch to dark glass' : 'Switch to light glass';
    const settingsToggle = $('settingsThemeToggle');
    if (settingsToggle) settingsToggle.textContent = light ? 'Switch to dark glass' : 'Switch to light glass';
    try { localStorage.setItem('ash-theme', light ? 'light' : 'dark'); } catch { /* Theme still changes for this session. */ }
  }

  function card(title, detail) {
    const node = document.createElement('article');
    node.className = 'data-card';
    const heading = document.createElement('h3'); heading.textContent = title; node.appendChild(heading);
    const content = document.createElement('pre');
    content.textContent = typeof detail === 'string' ? detail : JSON.stringify(detail, null, 2);
    node.appendChild(content);
    return node;
  }

  function renderWorkspaceMemories(items, query) {
    const list = $('workspaceMemories');
    if (!list) return;
    list.replaceChildren();
    const matches = items.filter((item) => (item.content || '').toLowerCase().includes((query || '').toLowerCase()));
    if (!matches.length) { list.appendChild(card('No matching memories', 'Try another search or add a memory above.')); return; }
    matches.forEach((item) => {
      const node = card((item.category || 'general') + (item.promoted ? ' · active' : ' · held'), item.content || '');
      const actions = document.createElement('div');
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
      if (!item.promoted) {
        const promote = document.createElement('button'); promote.textContent = 'Promote';
        promote.addEventListener('click', () => runMemory('promote ' + item.id)); actions.appendChild(promote);
      }
      const remove = document.createElement('button'); remove.textContent = 'Delete';
      remove.addEventListener('click', () => {
        remove.textContent = 'Confirm delete';
        remove.onclick = () => runMemory('delete ' + item.id);
      });
      actions.appendChild(remove); node.appendChild(actions); list.appendChild(node);
    });
  }

  function showScreen(name) {
    const chat = document.querySelector('main.chat');
    const workspace = $('workspace');
    document.querySelectorAll('[data-screen]').forEach((button) => {
      if (button.dataset.screen === name) button.setAttribute('aria-current', 'page');
      else button.removeAttribute('aria-current');
    });
    chat.hidden = name !== 'chat'; workspace.hidden = name === 'chat';
    if (name === 'chat') return;
    const titles = { memory: 'Memory Centre', agents: 'Agent Workspace', automation: 'Automation Centre', tasks: 'Tasks', settings: 'Settings' };
    $('workspaceTitle').textContent = titles[name] || 'ASH';
    const help = {
      memory: 'Persistent memory is separate from temporary conversation history. Search, edit, promote, and delete saved items here.',
      agents: 'Worker lifecycle from the local backend. No simulated agents or progress are shown.',
      automation: 'Live job history and proposal decisions. Starting a run remains an explicit developer CLI action.',
      tasks: 'Create persistent pending tasks and review their live status. Starting development runs remains an explicit CLI action.',
      settings: 'Local privacy and interface preferences.',
    };
    $('workspaceHelp').textContent = help[name] || 'Live data from this ASH instance.';
    const box = $('workspaceData'); box.replaceChildren();
    if (name === 'memory') {
      const form = document.createElement('form'); form.className = 'memory-form';
      const search = document.createElement('input'); search.id = 'memorySearch'; search.placeholder = 'Search saved memories'; search.setAttribute('aria-label', 'Search saved memories');
      const command = document.createElement('input'); command.id = 'memoryWorkspaceCommand'; command.placeholder = 'on / off / add general <memory>'; command.maxLength = 240;
      const submit = document.createElement('button'); submit.textContent = 'Run memory command';
      form.append(search, command, submit); box.appendChild(form);
      const list = document.createElement('div'); list.id = 'workspaceMemories'; list.className = 'data-list'; box.appendChild(list);
      search.addEventListener('input', () => renderWorkspaceMemories(window.ashMemories || [], search.value));
      form.addEventListener('submit', (event) => { event.preventDefault(); if (command.value.trim()) runMemory(command.value.trim()); });
      renderWorkspaceMemories(window.ashMemories || [], '');
    } else if (name === 'settings') {
      const toggle = document.createElement('button'); toggle.id = 'memoryToggle'; toggle.textContent = 'Loading memory setting…';
      toggle.addEventListener('click', () => runMemory(toggle.dataset.enabled === 'true' ? 'off' : 'on'));
      box.appendChild(toggle);
      const theme = document.createElement('button'); theme.id = 'settingsThemeToggle';
      theme.textContent = document.body.classList.contains('light') ? 'Switch to dark glass' : 'Switch to light glass';
      theme.addEventListener('click', () => applyTheme(!document.body.classList.contains('light'))); box.appendChild(theme);
      box.appendChild(card('Privacy', 'Memory is stored locally on this device. Provider API keys remain on the backend. Conversation shown here is temporary browser-session context.'));
      const clear = document.createElement('button'); clear.textContent = 'Clear temporary conversation';
      clear.addEventListener('click', () => {
        if (clear.dataset.confirm === 'true') {
          sessionStorage.removeItem('ash-conversation'); $('messages').replaceChildren(); addMessage('ash', 'Temporary conversation cleared.'); clear.dataset.confirm = 'false'; clear.textContent = 'Clear temporary conversation';
        } else { clear.dataset.confirm = 'true'; clear.textContent = 'Confirm clear conversation'; }
      });
      box.appendChild(clear);
      refresh();
    } else loadWorkspace(name);
  }

  async function loadWorkspace(name) {
    const box = $('workspaceData'); box.appendChild(card('Loading', 'Reading live ASH state…'));
    const endpoints = name === 'agents' ? ['/api/workers'] : name === 'tasks' ? ['/api/tasks'] : ['/api/jobs', '/api/proposals'];
    try {
      const responses = await Promise.all(endpoints.map((endpoint) => api(endpoint)));
      box.replaceChildren();
      if (name === 'tasks') {
        const form = document.createElement('form'); form.className = 'memory-form';
        const title = document.createElement('input'); title.placeholder = 'Task title'; title.maxLength = 200; title.required = true;
        const description = document.createElement('textarea'); description.placeholder = 'Description (optional)'; description.maxLength = 4000;
        const submit = document.createElement('button'); submit.textContent = 'Create pending task';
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
          const node = card(item.title || item.name || item.id || item.file || item.path || title, item);
          if (endpoints[index].includes('proposals') && (item.decision || 'pending') === 'pending') {
            let sourceReviewed = false;
            let reviewToken = '';
            const preview = document.createElement('pre'); preview.hidden = true; node.appendChild(preview);
            const inspect = document.createElement('button'); inspect.textContent = 'Review proposal source';
            inspect.addEventListener('click', async () => {
              inspect.disabled = true;
              try {
                const result = await api('/api/proposals/content?file=' + encodeURIComponent(item.file));
                preview.textContent = result.content + (result.truncated ? '\n\nSource truncated; inspect the complete file on device before deciding.' : '');
                preview.hidden = false; sourceReviewed = !result.truncated;
                reviewToken = result.review_token || '';
                node.querySelectorAll('[data-decision]').forEach((action) => { action.disabled = !sourceReviewed; });
              } catch (error) { preview.textContent = 'Source could not be loaded: ' + error.message; preview.hidden = false; }
              finally { inspect.disabled = false; }
            }); node.appendChild(inspect);
            ['approved', 'rejected'].forEach((decision) => {
              const action = document.createElement('button'); action.dataset.decision = decision;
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
    } catch (error) { box.replaceChildren(card('Unable to load live state', error.message)); }
  }

  function addMessage(role, text) {
    const row = document.createElement('div');
    row.className = 'msg ' + role;
    const bubble = document.createElement('div');
    bubble.className = 'bubble';
    bubble.textContent = text;
    row.appendChild(bubble);
    $('messages').appendChild(row);
    $('messages').scrollTop = $('messages').scrollHeight;
    try {
      const history = JSON.parse(sessionStorage.getItem('ash-conversation') || '[]');
      history.push({ role, text, at: Date.now() });
      sessionStorage.setItem('ash-conversation', JSON.stringify(history.slice(-100)));
    } catch { /* Current conversation remains usable when browser storage is unavailable. */ }
  }

  function restoreConversation() {
    try {
      const history = JSON.parse(sessionStorage.getItem('ash-conversation') || '[]');
      if (!Array.isArray(history) || !history.length) return;
      $('messages').replaceChildren();
      history.filter((item) => item && ['user', 'ash'].includes(item.role) && typeof item.text === 'string')
        .slice(-100).forEach((item) => {
          const row = document.createElement('div'); row.className = 'msg ' + item.role;
          const bubble = document.createElement('div'); bubble.className = 'bubble'; bubble.textContent = item.text;
          row.appendChild(bubble); $('messages').appendChild(row);
        });
      $('messages').scrollTop = $('messages').scrollHeight;
    } catch { /* Start with the welcome state when browser storage is malformed. */ }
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
      fill.style.width = width + '%';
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
      fill.style.width = total ? Math.max(8, Math.round((jobs / total) * 100)) + '%' : '0%';
    }
  }

  function renderMemory(items) {
    const box = $('memoryItems');
    box.innerHTML = '';
    if (!items.length) {
      box.textContent = 'No saved memories.';
      return;
    }
    items.slice(-8).forEach((item) => {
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

      const actions = document.createElement('div');
      if (!item.promoted) {
        const promote = document.createElement('button');
        promote.className = 'mini ghost';
        promote.textContent = 'Promote';
        promote.addEventListener('click', () => runMemory('promote ' + item.id));
        actions.appendChild(promote);
      }
      const remove = document.createElement('button');
      remove.className = 'mini ghost';
      remove.textContent = 'Delete';
      remove.addEventListener('click', () => {
        remove.textContent = 'Confirm delete';
        remove.onclick = () => runMemory('delete ' + item.id);
      });
      actions.appendChild(remove);
      card.appendChild(actions);
      box.appendChild(card);
    });
  }

  async function runMemory(command) {
    try {
      const result = await api('/api/memory', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ command })
      });
      addMessage('ash', result.reply || 'Memory updated.');
      window.ashMemories = result.items || window.ashMemories || [];
      if ($('workspace').hidden === false) renderWorkspaceMemories(window.ashMemories, $('memorySearch')?.value || '');
      $('memoryCommand').value = '';
      refresh();
    } catch (error) {
      addMessage('ash', 'Memory error: ' + error.message);
    }
  }

  async function refresh() {
    try {
      const status = await api('/api/status');
      $('networkStatus').textContent = 'Local service connected';
      $('version').textContent = 'v' + status.version + ' · ' + status.release;
      $('jobs').textContent = status.counts.jobs;
      $('tasks').textContent = status.counts.tasks;
      $('workers').textContent = status.counts.workers;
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

      const trace = await api('/api/trace');
      renderTrace(trace);
      const memory = await api('/api/memory');
      window.ashMemories = memory.items || [];
      renderMemory(memory.items || []);
      $('memoryStatus').textContent = `Memory ${memory.enabled ? 'on' : 'off'} · ${memory.items?.length || 0} saved`;
      const toggle = $('memoryToggle');
      if (toggle) {
        toggle.dataset.enabled = String(Boolean(memory.enabled));
        toggle.textContent = `Personal memory ${memory.enabled ? 'on' : 'off'} · tap to ${memory.enabled ? 'disable' : 'enable'}`;
      }
      if ($('workspaceMemories')) renderWorkspaceMemories(memory.items || [], $('memorySearch')?.value || '');
      // A successful refresh after an outage must not leave the orb offline.
      if ($('assistantOrb')?.dataset.state === 'offline') setOrb('idle', 'ASH is ready');
    } catch (error) {
      $('networkStatus').textContent = 'Offline / service unavailable';
      setOrb('offline', 'ASH service is unavailable');
    }
  }

  $('composer').addEventListener('submit', async (event) => {
    event.preventDefault();
    const message = $('input').value.trim();
    if (!message) return;
    addMessage('user', message);
    $('input').value = '';
    $('composer').classList.add('busy');
    $('send').disabled = true;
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
        try { nativeBridge.speak(result.reply || ''); } finally { window.ashVoiceMode = false; setOrb('idle', 'ASH is ready'); }
      } else if (window.ashVoiceMode && 'speechSynthesis' in window) {
        const utterance = new SpeechSynthesisUtterance(result.reply || '');
        utterance.onend = () => { window.ashVoiceMode = false; setOrb('idle', 'ASH is ready'); };
        speechSynthesis.speak(utterance);
      } else window.ashVoiceMode = false;
    } catch (error) {
      addMessage('ash', 'Connection error: ' + error.message);
      setOrb('error', 'ASH could not respond');
    } finally {
      $('composer').classList.remove('busy');
      $('send').disabled = false;
      refresh();
    }
  });

  $('memorySend').addEventListener('click', () => {
    const command = $('memoryCommand').value.trim();
    if (command) runMemory(command);
  });

  $('refresh').addEventListener('click', refresh);
  $('moreTab')?.addEventListener('click', () => {
    const open = document.body.classList.toggle('panels-open');
    $('moreTab').setAttribute('aria-expanded', String(open));
  });
  document.querySelectorAll('[data-screen]').forEach((button) => button.addEventListener('click', () => {
    document.body.classList.remove('panels-open');
    $('moreTab')?.setAttribute('aria-expanded', 'false');
    showScreen(button.dataset.screen);
  }));
  $('voice').addEventListener('click', () => {
    const nativeBridge = window.ASHNative;
    if (nativeBridge && typeof nativeBridge.startVoiceInput === 'function') {
      window.ashVoiceMode = true; setOrb('listening', 'Listening…'); $('voice').disabled = true;
      const ok = nativeBridge.startVoiceInput();
      if (!ok) { $('voice').disabled = false; window.ashVoiceMode = false; setOrb('error', 'Voice input unavailable'); addMessage('ash', 'Voice input is unavailable. Check microphone permission or type a message.'); }
      return;
    }
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Recognition) { addMessage('ash', 'Voice input is not supported by this browser. You can still type a message.'); return; }
    const recognition = new Recognition(); recognition.lang = navigator.language || 'en-US'; recognition.interimResults = false;
    window.ashVoiceMode = true; setOrb('listening', 'Listening…'); $('voice').disabled = true;
    recognition.onresult = (event) => { $('input').value = event.results[0][0].transcript; $('composer').requestSubmit(); };
    recognition.onerror = () => { window.ashVoiceMode = false; setOrb('error', 'Voice input failed'); addMessage('ash', 'Voice input failed. Check microphone permission or type your message.'); };
    recognition.onend = () => { $('voice').disabled = false; if (!$('composer').classList.contains('busy')) setOrb('idle', 'ASH is ready'); };
    try { recognition.start(); } catch { $('voice').disabled = false; setOrb('error', 'Voice input unavailable'); }
  });
  // Called from the Android shell (ASHNative) with speech-recognition results.
  // Called by the Android shell when speech recognition fails or returns nothing.
  window.ashNativeVoiceError = (code) => {
    window.ashVoiceMode = false;
    $('voice').disabled = false;
    setOrb('idle', 'ASH is ready');
  };

  window.ashNativeVoiceResult = (text, isFinal) => {
    if (typeof text !== 'string' || !text.trim()) return;
    $('input').value = text;
    if (isFinal) {
      $('voice').disabled = false;
      setOrb('idle', 'ASH is ready');
      $('composer').requestSubmit();
    }
  };
  $('razorpayPay')?.addEventListener('click', async () => {
    try {
      const config = await api('/api/payments/config');
      if (config.provider !== 'razorpay') {
        addMessage('ash', 'Razorpay is not the active payment provider.');
        return;
      }
      const order = await api('/api/payments/order', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}'
      });
      const url = order.url.startsWith('/')
        ? location.origin + order.url : order.url;
      if (window.ASHNative && typeof window.ASHNative.openCheckout === 'function') {
        if (!window.ASHNative.openCheckout(url)) addMessage('ash', 'Could not open the payment page.');
      } else if (!window.open(url, '_blank')) {
        location.href = url;
      }
    } catch (error) {
      addMessage('ash', 'Payment error: ' + error.message);
    }
  });

  async function loadPersonality() {
    try {
      const profile = await api('/api/personality');
      $('personalityMode').value = profile.mode;
      $('personalityTone').value = profile.tone;
      $('personalityProfanity').checked = Boolean(profile.profanity_permitted);
    } catch (error) { $('personalityStatus').textContent = 'Settings unavailable.'; }
  }

  $('personalitySave')?.addEventListener('click', async () => {
    const body = {
      mode: $('personalityMode').value,
      tone: $('personalityTone').value,
      profanity_permitted: $('personalityProfanity').checked,
      custom_instructions: ''
    };
    try {
      await api('/api/personality', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
      });
      $('personalityStatus').textContent = 'Saved. New style applies to the next reply.';
    } catch (error) { $('personalityStatus').textContent = error.message; }
  });

  $('imageGenerate')?.addEventListener('click', async () => {
    const status = $('imageStatus');
    status.textContent = 'Generating (paid API)…';
    try {
      const result = await api('/api/images/generate', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          prompt: $('imagePrompt').value,
          size: $('imageSize').value,
          provider: $('imageProvider').value,
          confirm: true
        })
      });
      const image = $('imageResult');
      image.src = result.path;
      image.hidden = false;
      status.textContent = `Saved ${result.path} (${result.bytes} bytes).`;
    } catch (error) { status.textContent = error.message; }
  });

  $('themeToggle').addEventListener('click', () => {
    applyTheme(!document.body.classList.contains('light'));
  });
  try { if (localStorage.getItem('ash-theme') === 'light') applyTheme(true); } catch { /* Keep the default dark theme. */ }

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js').catch(() => {
      $('networkStatus').textContent = 'Offline install cache unavailable';
    });
  }

  restoreConversation();
  refresh();
  loadPersonality();
  window.setInterval(() => { if (!document.hidden) refresh(); }, 60000);
