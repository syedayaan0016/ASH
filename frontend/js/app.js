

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
    if (typeof window._ashSyncThemeSwitch === 'function') window._ashSyncThemeSwitch();
  }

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

  function card(title, detail) {
    const node = document.createElement('article');
    node.className = 'data-card';
    const heading = document.createElement('h3'); heading.textContent = title; node.appendChild(heading);
    const content = document.createElement('pre');
    content.textContent = typeof detail === 'string' ? detail : JSON.stringify(detail, null, 2);
    node.appendChild(content);
    return node;
  }

  function sogBtn(label, cls) {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'sog-btn ' + (cls || ''); b.textContent = label; return b;
  }
  async function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text); return true;
    }
    const ta = document.createElement('textarea'); ta.value = text; ta.style.position='fixed'; ta.style.opacity='0';
    document.body.appendChild(ta); ta.focus(); ta.select();
    let ok = false; try { ok = document.execCommand('copy'); } catch { ok = false; } ta.remove(); return ok;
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
  function makeWave() {
    const w = document.createElement('div'); w.className = 'sog-wave'; w.setAttribute('aria-hidden','true');
    for (let i=0;i<9;i++) w.appendChild(document.createElement('span'));
    return w;
  }
  function setVoiceUi(state, label) {
    const w = $('voiceWave'); const s = $('voiceState');
    if (w) w.classList.toggle('live', state === 'listening');
    if (s) { s.textContent = label; s.className = 'sog-voice-status ' + (state === 'sent' ? 'good' : ''); }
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
      const remove = document.createElement('button'); remove.className='sog-btn bad'; remove.dataset.label='Delete'; remove.textContent = 'Delete';
      remove.addEventListener('click', () => {
        if (remove.dataset.confirm === '1') { runMemory('delete ' + item.id); return; }
        remove.dataset.confirm='1'; remove.dataset.state='confirm'; remove.textContent='Confirm delete';
        window.clearTimeout(remove._t); remove._t = window.setTimeout(()=>{ remove.dataset.confirm=''; remove.dataset.state=''; remove.textContent='Delete'; }, 2500);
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
    document.body.dataset.screen = name;
    if (name === 'chat') return;
    const titles = { memory: 'Memory Centre', agents: 'Agent Workspace', automation: 'Automation Centre', tasks: 'Tasks', images: 'Image Studio', settings: 'Settings', about: 'About, Privacy & Legal' };
    $('workspaceTitle').textContent = titles[name] || 'ASH';
    const help = {
      memory: 'Persistent memory is separate from temporary conversation history. Search, edit, promote, and delete saved items here.',
      agents: 'Worker lifecycle from the local backend. No simulated agents or progress are shown.',
      automation: 'Live job history and proposal decisions. Starting a run remains an explicit developer CLI action.',
      tasks: 'Create persistent pending tasks and review their live status. Starting development runs remains an explicit CLI action.',
      images: 'Generated files and image history are stored in unencrypted local storage. A selected external provider may receive the prompt.',
      settings: 'Local privacy and interface preferences.',
      about: 'Truthful product, privacy, and data-handling information for this local beta build. Legal/compliance review is still required for deployed services.',
    };
    $('workspaceHelp').textContent = help[name] || 'Live data from this ASH instance.';
    const box = $('workspaceData'); box.replaceChildren();
    if (name === 'memory') {
      const form = document.createElement('form'); form.className = 'memory-form';
      const searchWrap = document.createElement('div'); searchWrap.className='sog-search'; searchWrap.style.marginBottom='10px';
      const searchIcon = document.createElement('span'); searchIcon.className='sog-search-icon'; searchIcon.textContent='⌕';
      const search = document.createElement('input'); search.id = 'memorySearch'; search.placeholder = 'Live search memories…'; search.setAttribute('aria-label', 'Search saved memories');
      searchWrap.append(searchIcon, search);
      const command = document.createElement('input'); command.id = 'memoryWorkspaceCommand'; command.placeholder = 'on / off / add general <memory>'; command.maxLength = 240;
      const submit = document.createElement('button'); submit.className='sog-btn primary'; submit.textContent = 'Run memory command';
      form.append(command, submit);
      box.appendChild(searchWrap); box.appendChild(form);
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
      const track = document.createElement('span'); track.className='sog-switch-track'; const thumb=document.createElement('span'); thumb.className='sog-switch-thumb'; thumb.textContent='☀'; track.appendChild(thumb);
      const meta = document.createElement('span'); meta.className='sog-switch-meta'; meta.innerHTML='<b id="sogThemeName">Lunar glass</b><span id="sogThemeHint">Dark smoked optical mode</span>';
      themeLabel.append(themeInput, track, meta);
      themeInput.addEventListener('change', () => { applyTheme(!themeInput.checked); syncThemeSwitch(); });
      themeComp.appendChild(themeLabel); grid.appendChild(themeComp);

      // Elastic volume control (real: controls browser TTS volume when used; saved locally)
      const volComp = document.createElement('div'); volComp.className='sog-component';
      volComp.innerHTML = '<h3>Elastic volume</h3><p>Controls voice reply volume for browser speech output (saved on device). Native/unsupported playback may ignore this.</p>';
      const volWrap = document.createElement('div'); volWrap.className='sog-volume';
      const volIcon = document.createElement('span'); volIcon.className='vol-icon'; volIcon.textContent='◔';
      const vol = document.createElement('input'); vol.type='range'; vol.min='0'; vol.max='100'; vol.value=String(Number(localStorage.getItem('ash-tts-volume') ?? 80)); vol.className='sog-slider'; vol.id='ttsVolumeSlider';
      const volOut = document.createElement('output'); volOut.id='ttsVolumeOut';
      const syncVol = ()=>{ const v=Number(vol.value); vol.style.setProperty('--p', v+'%'); volOut.textContent=v+'%'; localStorage.setItem('ash-tts-volume', String(v)); window.ashTtsVolume = v/100; volIcon.textContent = v<5?'○':v<35?'◔':v<70?'◑':'●'; };
      vol.addEventListener('input', syncVol); syncVol();
      volWrap.append(volIcon, vol, volOut); volComp.appendChild(volWrap); grid.appendChild(volComp);

      // Sliding control: text size (real local UI preference)
      const textComp = document.createElement('div'); textComp.className='sog-component';
      textComp.innerHTML = '<h3>Text size</h3><p>Sliding control for readable UI text size (saved on device).</p>';
      const textWrap = document.createElement('div'); textWrap.className='sog-volume';
      const textIcon=document.createElement('span'); textIcon.className='vol-icon'; textIcon.textContent='A';
      const textRange = document.createElement('input'); textRange.type='range'; textRange.min='90'; textRange.max='120'; textRange.value=String(Number(localStorage.getItem('ash-ui-text')||100)); textRange.className='sog-slider';
      const textOut = document.createElement('output');
      const syncText = ()=>{ const v=Number(textRange.value); textRange.style.setProperty('--p', ((v-90)/30*100)+'%'); textOut.textContent=v+'%'; document.documentElement.style.fontSize = v+'%'; localStorage.setItem('ash-ui-text', String(v)); };
      textRange.addEventListener('input', syncText); syncText();
      textWrap.append(textIcon,textRange,textOut); textComp.appendChild(textWrap); grid.appendChild(textComp);

      // Cart-style increment/decrement: memory list limit (real)
      const stepComp = document.createElement('div'); stepComp.className='sog-component';
      stepComp.innerHTML = '<h3>Memory list limit</h3><p>Cart-style +/- controls how many saved memories are shown in the sidebar list.</p>';
      const stepper = document.createElement('div'); stepper.className='sog-stepper';
      const minus=sogBtn('−',''); minus.setAttribute('aria-label','Show fewer memories');
      const val=document.createElement('div'); val.className='sog-step-value'; 
      const plus=sogBtn('+',''); plus.setAttribute('aria-label','Show more memories');
      const getLimit=()=>Math.max(3, Math.min(20, Number(localStorage.getItem('ash-memory-limit')||8)));
      const renderLimit=()=>{ const v=getLimit(); val.innerHTML = String(v) + '<small>ITEMS</small>'; window.ashMemoryLimit=v; };
      minus.addEventListener('click', ()=>{ localStorage.setItem('ash-memory-limit', String(getLimit()-1)); renderLimit(); renderMemory(window.ashMemories||[]); });
      plus.addEventListener('click', ()=>{ localStorage.setItem('ash-memory-limit', String(getLimit()+1)); renderLimit(); renderMemory(window.ashMemories||[]); });
      renderLimit();
      stepper.append(minus,val,plus); stepComp.appendChild(stepper); grid.appendChild(stepComp);

      // Copy/share real actions
      const shareComp = document.createElement('div'); shareComp.className='sog-component';
      shareComp.innerHTML = '<h3>Share / copy latest reply</h3><p>Uses the real latest ASH reply. Share uses system share when available; otherwise copies.</p>';
      const shareRow=document.createElement('div'); shareRow.className='sog-row';
      const copyB=sogBtn('Copy reply',''); const shareB=sogBtn('Share','primary'); const fb=document.createElement('div'); fb.className='sog-feedback';
      wireCopyButton(copyB, getLastAshReply, fb); wireShareButton(shareB, ()=>({title:'ASH reply', text:getLastAshReply()}), fb);
      shareRow.append(copyB,shareB); shareComp.append(shareRow,fb); grid.appendChild(shareComp);

      // Delete/clear confirm
      const clearComp = document.createElement('div'); clearComp.className='sog-component';
      clearComp.innerHTML = '<h3>Delete confirmation</h3><p>Clears temporary conversation only after confirmation. Memory is not deleted by this action.</p>';
      const clearRow=document.createElement('div'); clearRow.className='sog-row';
      const clearB=sogBtn('Clear temporary conversation','bad'); clearB.dataset.label='Clear temporary conversation';
      const clearFb=document.createElement('div'); clearFb.className='sog-feedback';
      clearB.addEventListener('click', ()=>{
        if (clearB.dataset.confirm==='1') {
          sessionStorage.removeItem('ash-conversation'); $('messages').replaceChildren(); addMessage('ash', 'Temporary conversation cleared.');
          clearB.dataset.confirm=''; clearB.dataset.state='done'; clearB.textContent='Cleared'; setFeedback(clearFb,'Temporary conversation cleared.','good');
          window.setTimeout(()=>{ clearB.dataset.state=''; clearB.textContent=clearB.dataset.label; }, 1600);
        } else {
          clearB.dataset.confirm='1'; clearB.dataset.state='confirm'; clearB.textContent='Confirm clear';
          setFeedback(clearFb,'Press again to confirm. This only clears temporary conversation.','');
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
        const thumbEl = sw?.parentElement?.querySelector('.sog-switch-thumb'); if(thumbEl) thumbEl.textContent = dark ? '☾' : '☀';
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
          document.body.appendChild(a); a.click(); a.remove(); URL.revokeObjectURL(url);
          addMessage('ash', 'Memory export downloaded.');
        } catch (error) { addMessage('ash', 'Export error: ' + error.message); }
      });
      if (!STATIC_PREVIEW) box.appendChild(exportBtn);
      if (STATIC_PREVIEW) {
        box.appendChild(card('Static preview', previewNotice() + ' Memory export, live status, and backend settings are unavailable here.'));
        box.appendChild(card('About this preview', 'This page shows the ASH UI shell only. It does not prove a private/local session on this host and does not process your data.'));
        return;
      }
      box.appendChild(card('Privacy', 'Memory stays on this device. Image prompts and metadata are stored in unencrypted local storage; generated files stay local. A selected provider receives the prompt only after explicit consent. Provider keys stay on the backend; chat history is temporary browser-session context. This local interface uses no analytics and no tracking cookies.'));
      box.appendChild(card('Your data controls', 'Export: use “Export my memory (JSON)”. Delete: remove items in Memory, or run `/memory delete <ID>` / disable memory. Account deletion: ASH has no cloud account in this local build; local data is stored in the ASH memory/ folder on this device and can be removed by the operator. Data-retention/legal requests for a deployed service must be handled by that service operator.'));
      box.appendChild(card('Terms & disclosures', 'Local-first beta software provided as-is; no warranty. AI responses can be wrong—verify important output. Quotas/rate limits depend on the provider you configure; ASH shows provider status but cannot guarantee third-party availability. Payments are optional and handled by the configured payment provider; ASH does not store card data. No compliance certification is claimed by this UI.'));
      const clear = document.createElement('button'); clear.textContent = 'Clear temporary conversation';
      clear.addEventListener('click', () => {
        if (clear.dataset.confirm === 'true') {
          sessionStorage.removeItem('ash-conversation'); $('messages').replaceChildren(); addMessage('ash', 'Temporary conversation cleared.'); clear.dataset.confirm = 'false'; clear.textContent = 'Clear temporary conversation';
        } else { clear.dataset.confirm = 'true'; clear.textContent = 'Confirm clear conversation'; }
      });
      box.appendChild(clear);
      api('/api/about').then((about) => {
        box.appendChild(card('About ASH', about));
        const contact = document.createElement('p'); contact.className = 'note';
        contact.textContent = `© ${new Date().getFullYear()} ${about.name || 'ASH'} · ${about.version || ''} · ${about.contact || ''}`;
        box.appendChild(contact);
      }).catch(() => {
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
      api('/api/about').then((about) => {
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
        box.appendChild(card('Privacy policy (local beta)', [
          'ASH is local-first. This interface runs on loopback and stores memory on this device.',
          'Data collected/stored locally: messages you enter, memory items you save, image history metadata/files you generate, and local settings.',
          'Data sent to third parties: only when you use a configured external AI/payment provider; the relevant prompt/request is sent to that provider. Local providers keep processing on-device.',
          'No analytics, no advertising SDKs, and no tracking cookies are built into this local interface.',
          'Retention: local data remains until you delete it (memory items, conversation clear, local files) or the operator removes local storage.',
          'Legal review required: deployed/public operators must publish their own final privacy notice and lawful-basis details.',
        ]));
        box.appendChild(card('Terms of service (local beta)', [
          'Beta software provided as-is, without warranty. Verify important outputs.',
          'You are responsible for how you use ASH and for reviewing AI-generated code/actions before applying them.',
          'No compliance certification is claimed by this UI.',
          'For deployed services, the operator must provide final terms, contact, and dispute details.',
        ]));
        box.appendChild(card('Cookies & tracking', 'This local interface does not use analytics or advertising cookies. It uses browser storage for session/UI state (for example temporary conversation and theme preference) on this device.'));
        box.appendChild(card('Your data controls', [
          'Export memory: Settings → “Export my memory (JSON)”.',
          'Delete memory: Memory screen → delete an item, or use /memory delete <id> / memory off.',
          'Clear temporary conversation: Settings → “Clear temporary conversation”.',
          'Account deletion: no cloud account exists in this local build. For a deployed hosted service, contact the operator for account/data deletion requests.',
        ]));
        box.appendChild(card('AI & third-party disclosure', [
          'AI output may be incorrect or incomplete.',
          'Configured external providers may process prompts/data you send them; review their terms/privacy before use.',
          'Payments, when configured, are handled by the selected payment provider; ASH does not collect card numbers.',
        ]));
        const note = document.createElement('p'); note.className = 'note';
        note.textContent = `© ${new Date().getFullYear()} ${about.name || 'ASH'} ${about.version || ''}. Draft disclosures for local beta; operator/legal review required before public deployment.`;
        box.appendChild(note);
      }).catch(() => {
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
    const limit = Math.max(3, Math.min(20, Number(localStorage.getItem('ash-memory-limit') || 8)));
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
      remove.className = 'mini ghost sog-btn';
      remove.addEventListener('click', () => {
        if (remove.dataset.confirm === '1') { runMemory('delete ' + item.id); return; }
        remove.dataset.confirm = '1';
        remove.dataset.state = 'confirm';
        remove.textContent = 'Confirm delete';
        window.clearTimeout(remove._t);
        remove._t = window.setTimeout(() => { remove.dataset.confirm=''; remove.dataset.state=''; remove.textContent='Delete'; }, 2500);
      });
      actions.appendChild(remove);
      card.appendChild(actions);
      box.appendChild(card);
    });
  }

  async function runMemory(command) {
    if (STATIC_PREVIEW) { addMessage('ash', previewNotice()); return; }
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
    if (STATIC_PREVIEW) { showStaticPreview(); return; }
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
    } finally {
      _refreshing = false;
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
        const v = Number(localStorage.getItem('ash-tts-volume'));
        utterance.volume = Number.isFinite(v) ? Math.max(0, Math.min(1, v / 100)) : 0.8;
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
  function closePanels() {
    document.body.classList.remove('panels-open');
    $('moreTab')?.setAttribute('aria-expanded', 'false');
  }
  $('brandHome')?.addEventListener('click', () => {
    closePanels();
    showScreen('chat');
  });
  $('moreTab')?.addEventListener('click', () => {
    const open = document.body.classList.toggle('panels-open');
    $('moreTab').setAttribute('aria-expanded', String(open));
  });
  document.querySelectorAll('[data-screen]').forEach((button) => button.addEventListener('click', () => {
    closePanels();
    showScreen(button.dataset.screen);
  }));
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') closePanels();
  });
  $('closePanels')?.addEventListener('click', closePanels);
  $('voice').addEventListener('click', () => {
    const nativeBridge = window.ASHNative;
    if (nativeBridge && typeof nativeBridge.startVoiceInput === 'function') {
      window.ashVoiceMode = true; setOrb('listening', 'Listening…'); setVoiceUi('listening','Listening… speak now'); $('voice').disabled = true;
      const ok = nativeBridge.startVoiceInput();
      if (!ok) { $('voice').disabled = false; window.ashVoiceMode = false; setOrb('error', 'Voice input unavailable'); setVoiceUi('idle','Voice input unavailable'); addMessage('ash', 'Voice input is unavailable. Check microphone permission or type a message.'); }
      return;
    }
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Recognition) { setVoiceUi('idle','Voice unavailable in this browser (type instead)'); addMessage('ash', 'Voice input is not supported by this browser. You can still type a message.'); return; }
    const recognition = new Recognition(); recognition.lang = navigator.language || 'en-US'; recognition.interimResults = false;
    window.ashVoiceMode = true; setOrb('listening', 'Listening…'); setVoiceUi('listening','Listening… speak now'); $('voice').disabled = true;
    recognition.onresult = (event) => { $('input').value = event.results[0][0].transcript; setVoiceUi('sent','Voice captured. Sending…'); $('composer').requestSubmit(); };
    recognition.onerror = () => { window.ashVoiceMode = false; setOrb('error', 'Voice input failed'); setVoiceUi('idle','Voice input error'); addMessage('ash', 'Voice input failed. Check microphone permission or type your message.'); };
    recognition.onend = () => { $('voice').disabled = false; if (!$('composer').classList.contains('busy')) { setOrb('idle', 'ASH is ready'); if (($('voiceState')?.textContent||'').includes('Listening')) setVoiceUi('idle','Voice idle'); } };
    try { recognition.start(); } catch { $('voice').disabled = false; setOrb('error', 'Voice input unavailable'); setVoiceUi('idle','Voice input unavailable'); }
  });
  // Called from the Android shell (ASHNative) with speech-recognition results.
  // Called by the Android shell when speech recognition fails or returns nothing.
  window.ashNativeVoiceError = (code) => {
    window.ashVoiceMode = false;
    $('voice').disabled = false;
    setOrb('idle', 'ASH is ready');
    setVoiceUi('idle','Voice input unavailable');
  };

  window.ashNativeVoiceResult = (text, isFinal) => {
    if (typeof text !== 'string' || !text.trim()) return;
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
      try {
        const config = await api('/api/payments/config');
        if (config.provider !== 'razorpay') {
          addMessage('ash', 'Payments are not configured on this ASH server.');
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
        addMessage('ash', 'Payment error: ' + (error.message || 'unavailable'));
      }
    });
  }

  async function loadPersonality() {
    if (STATIC_PREVIEW) return;
    try {
      const profile = await api('/api/personality');
      $('personalityMode').value = profile.mode;
      $('personalityTone').value = profile.tone;
      $('personalityProfanity').checked = Boolean(profile.profanity_permitted);
    } catch (error) { $('personalityStatus').textContent = 'Settings unavailable.'; }
  }

  $('personalitySave')?.addEventListener('click', async () => {
    if (STATIC_PREVIEW) { addMessage('ash', previewNotice()); return; }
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
    const consentLabel = document.createElement('label'); consentLabel.className = 'image-consent';
    const consent = document.createElement('input'); consent.type = 'checkbox'; consent.id = 'imageConfirm';
    const consentText = document.createElement('span');
    consentText.textContent = 'I approve sending this prompt to the selected provider and accept its displayed cost or quota use.';
    consentLabel.append(consent, consentText);
    const submit = document.createElement('button');
    submit.type = 'submit'; submit.className = 'image-submit'; submit.textContent = 'Generate image';
    submit.disabled = true;
    const status = document.createElement('div'); status.className = 'note';
    status.id = 'imageStatus'; status.setAttribute('role', 'status'); status.setAttribute('aria-live', 'polite');
    status.textContent = 'Choose a provider, review its limits, then confirm before generating.';
    const preview = document.createElement('img');
    preview.id = 'imageResult'; preview.className = 'image-preview';
    preview.alt = 'Latest generated image'; preview.hidden = true;
    form.append(promptLabel, prompt, providerLabel, providerSelect, sizeLabel,
      sizeSelect, info, consentLabel, submit, status, preview);
    box.appendChild(form);

    const historyHeading = document.createElement('h3');
    historyHeading.textContent = 'Recent image history';
    historyHeading.style.margin = '24px 0 10px';
    const gallery = document.createElement('div'); gallery.className = 'image-gallery';
    box.append(historyHeading, gallery);

    const updateDetails = () => updateImageProviderDetails(
      providerSelect, sizeSelect, info, consent, submit,
    );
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
        const filename = String(result.path || '').split(/[\\/]/).pop();
        preview.src = '/generated/' + encodeURIComponent(filename);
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
    if (Number.isFinite(savedText) && savedText >= 90 && savedText <= 120) document.documentElement.style.fontSize = savedText + '%';
    window.ashTtsVolume = Math.max(0, Math.min(1, Number(localStorage.getItem('ash-tts-volume') ?? 80) / 100));
  } catch { /* Keep defaults. */ }

  if ('serviceWorker' in navigator && IS_LOOPBACK_HOST && !STATIC_PREVIEW) {
    navigator.serviceWorker.register('/sw.js').catch(() => {
      $('networkStatus').textContent = 'Offline install cache unavailable';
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
