  const $ = (id) => document.getElementById(id);

  async function api(path, options) {
    const response = await fetch(path, options);
    return response.json();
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
      voice_mode: 'Voice mode'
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
      remove.addEventListener('click', () => runMemory('delete ' + item.id));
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
      $('memoryCommand').value = '';
      refresh();
    } catch (error) {
      addMessage('ash', 'Memory error: ' + error.message);
    }
  }

  async function refresh() {
    try {
      const status = await api('/api/status');
      $('version').textContent = 'v' + status.version + ' · ' + status.release;
      $('jobs').textContent = status.counts.jobs;
      $('tasks').textContent = status.counts.tasks;
      $('workers').textContent = status.counts.workers;
      renderPulse(status);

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
      renderMemory(memory.items || []);
    } catch (error) {
      addMessage('ash', 'Could not refresh status: ' + error.message);
    }
  }

  $('composer').addEventListener('submit', async (event) => {
    event.preventDefault();
    const message = $('input').value.trim();
    if (!message) return;
    addMessage('user', message);
    $('input').value = '';
    $('composer').classList.add('busy');
    try {
      const result = await api('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message })
      });
      addMessage('ash', result.reply || 'No response.');
    } catch (error) {
      addMessage('ash', 'Connection error: ' + error.message);
    } finally {
      $('composer').classList.remove('busy');
      refresh();
    }
  });

  $('memorySend').addEventListener('click', () => {
    const command = $('memoryCommand').value.trim();
    if (command) runMemory(command);
  });

  $('refresh').addEventListener('click', refresh);
  $('themeToggle').addEventListener('click', () => {
    const light = document.body.classList.toggle('light');
    $('themeToggle').textContent = light ? 'Switch to dark glass' : 'Switch to light glass';
  });

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
  }

  refresh();
