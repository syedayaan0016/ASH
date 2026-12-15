/* ASH chat helpers: message rendering and conversation restore. */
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

