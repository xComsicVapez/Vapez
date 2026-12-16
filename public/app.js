const $ = (sel, root = document) => root.querySelector(sel);
const app = $('#app');

const store = {
  get(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw === null ? fallback : JSON.parse(raw);
    } catch {
      return fallback;
    }
  },
  set(key, value) {
    localStorage.setItem(key, JSON.stringify(value));
  },
};

const state = {
  config: { siteName: 'Vapez', matureEnabled: true },
  characters: [],
  filter: 'All',
  streaming: null,
};

const ageVerified = () => store.get('vz_age', null)?.verified === true;
const userName = () => store.get('vz_name', '');
const customCharacters = () => store.get('vz_custom', []);
const allCharacters = () => [...customCharacters(), ...state.characters];
const findCharacter = (id) => allCharacters().find((c) => c.id === id);
const chats = () => store.get('vz_chats', {});

function getChat(id) {
  return chats()[id] || { messages: [], updated: 0 };
}
function saveChat(id, chat) {
  const all = chats();
  all[id] = { ...chat, updated: Date.now() };
  store.set('vz_chats', all);
}
function deleteChat(id) {
  const all = chats();
  delete all[id];
  store.set('vz_chats', all);
}

function escapeHtml(str) {
  return String(str).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
}
function formatMessage(text) {
  return escapeHtml(text).replace(/\*([^*\n]+)\*/g, '<em>*$1*</em>');
}
function gradientCss(c) {
  const [a, b] = c.gradient || ['#ff4d8d', '#a855f7'];
  return `linear-gradient(145deg, ${escapeHtml(a)}, ${escapeHtml(b)})`;
}
function avatarHtml(c, cls = '') {
  const inner = c.image ? `<img src="${escapeHtml(c.image)}" alt="" />` : escapeHtml(c.emoji || c.name?.[0] || '?');
  return `<div class="avatar ${cls}" style="background:${gradientCss(c)}">${inner}</div>`;
}
const isMature = (c) => state.config.matureEnabled && ageVerified() && c.nsfw === true;

let toastTimer;
function toast(msg) {
  const el = $('#toast');
  el.textContent = msg;
  el.classList.remove('hidden');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add('hidden'), 3200);
}

/* ---------- Age gate ---------- */

function initAgeGate() {
  const gate = $('#age-gate');
  if (ageVerified()) return;
  gate.classList.remove('hidden');
  const max = new Date();
  max.setFullYear(max.getFullYear() - 18);
  $('#age-dob').max = max.toISOString().slice(0, 10);
  $('#age-enter').onclick = () => {
    const value = $('#age-dob').value;
    const err = $('#age-error');
    if (!value) return (err.textContent = 'Please enter your date of birth.');
    const dob = new Date(value + 'T00:00:00');
    const adult = new Date(dob);
    adult.setFullYear(adult.getFullYear() + 18);
    if (Number.isNaN(dob.getTime()) || adult > new Date()) {
      err.textContent = 'Sorry, you must be 18 or older to use this site.';
      $('#age-enter').disabled = true;
      store.set('vz_age', { verified: false, at: Date.now() });
      return;
    }
    store.set('vz_age', { verified: true, at: Date.now() });
    gate.classList.add('hidden');
    render();
  };
  if (store.get('vz_age', null)?.verified === false) {
    $('#age-error').textContent = 'Sorry, you must be 18 or older to use this site.';
    $('#age-enter').disabled = true;
  }
}

/* ---------- Settings ---------- */

function initSettings() {
  const modal = $('#settings-modal');
  $('#settings-btn').onclick = () => {
    $('#setting-name').value = userName();
    modal.classList.remove('hidden');
  };
  modal.addEventListener('click', (e) => {
    if (e.target === modal) modal.classList.add('hidden');
  });
  $('#settings-save').onclick = () => {
    store.set('vz_name', $('#setting-name').value.trim());
    modal.classList.add('hidden');
    toast('Saved');
  };
  $('#clear-data').onclick = () => {
    if (!confirm('Delete all conversations and custom characters from this browser?')) return;
    localStorage.removeItem('vz_chats');
    localStorage.removeItem('vz_custom');
    modal.classList.add('hidden');
    location.hash = '#/';
    render();
    toast('All chats deleted');
  };
}

async function checkHealth() {
  const el = $('#model-status');
  try {
    const res = await fetch('/api/health');
    const data = await res.json();
    el.classList.toggle('ok', data.ok);
    el.classList.toggle('err', !data.ok);
    $('.status-text', el).textContent = data.ok ? data.model : 'Model offline';
    el.title = data.ok ? `${data.provider} · ${data.model}` : data.error || `Model ${data.model} is not installed`;
    $('#settings-info').innerHTML = data.ok
      ? `Connected to <code>${escapeHtml(data.provider)}</code> using <code>${escapeHtml(data.model)}</code>.`
      : `Model offline: ${escapeHtml(data.error || `install it with ollama pull ${data.model}`)}`;
  } catch {
    el.classList.add('err');
    $('.status-text', el).textContent = 'Server offline';
  }
}

/* ---------- Explore ---------- */

function renderExplore() {
  const chars = allCharacters();
  const tags = ['All', ...new Set(chars.flatMap((c) => c.tags || []))];
  if (!tags.includes(state.filter)) state.filter = 'All';
  const visible = state.filter === 'All' ? chars : chars.filter((c) => (c.tags || []).includes(state.filter));

  app.innerHTML = `
    <section class="hero">
      <div>
        <h1>Meet your <span class="grad">AI companion</span></h1>
        <p>Flirty, sweet, mysterious, or just a friend who always listens. Pick someone below, or design your perfect match.</p>
      </div>
      <a class="btn primary" href="#/create">✨ Create your own</a>
    </section>
    <div class="filters">
      ${tags.map((t) => `<button class="chip ${t === state.filter ? 'active' : ''}" data-tag="${escapeHtml(t)}">${escapeHtml(t)}</button>`).join('')}
    </div>
    <section class="grid">
      ${visible.map(cardHtml).join('')}
      <a class="card create-card" href="#/create"><div class="empty-inner" style="text-align:center"><div class="plus">+</div><strong>Create a companion</strong></div></a>
    </section>`;

  app.querySelectorAll('.chip').forEach((chip) =>
    chip.addEventListener('click', () => {
      state.filter = chip.dataset.tag;
      renderExplore();
    }),
  );
  app.querySelectorAll('.card[data-id]').forEach((card) =>
    card.addEventListener('click', () => (location.hash = `#/chat/${card.dataset.id}`)),
  );
}

function cardHtml(c) {
  return `
    <button class="card" data-id="${escapeHtml(c.id)}">
      <div class="card-art" style="background:${gradientCss(c)}">
        ${c.image ? `<img src="${escapeHtml(c.image)}" alt="" />` : `<span class="emoji">${escapeHtml(c.emoji || '💬')}</span>`}
      </div>
      ${c.nsfw && state.config.matureEnabled ? '<span class="badge-18">18+</span>' : ''}
      ${c.custom ? '<span class="badge-custom">Yours</span>' : ''}
      <div class="card-body">
        <h3 class="card-name">${escapeHtml(c.name)} <span class="age">${escapeHtml(c.age)}</span></h3>
        <p class="card-tagline">${escapeHtml(c.tagline || '')}</p>
        <div class="tags">${(c.tags || []).slice(0, 3).map((t) => `<span class="tag">${escapeHtml(t)}</span>`).join('')}</div>
      </div>
    </button>`;
}

/* ---------- Chat ---------- */

function sortedConversations() {
  const all = chats();
  return Object.entries(all)
    .filter(([id, chat]) => findCharacter(id) && chat.messages.length)
    .sort((a, b) => b[1].updated - a[1].updated);
}

function renderChatList(activeId) {
  const convos = sortedConversations();
  if (!convos.length) return '<p class="empty" style="padding:20px;font-size:14px">No chats yet.</p>';
  return convos
    .map(([id, chat]) => {
      const c = findCharacter(id);
      const last = chat.messages[chat.messages.length - 1];
      return `
        <button class="convo ${id === activeId ? 'active' : ''}" data-id="${escapeHtml(id)}">
          ${avatarHtml(c)}
          <div class="convo-meta">
            <div class="convo-name">${escapeHtml(c.name)}</div>
            <div class="convo-preview">${escapeHtml((last.role === 'user' ? 'You: ' : '') + last.content.replace(/\*/g, ''))}</div>
          </div>
        </button>`;
    })
    .join('');
}

function renderChats() {
  const convos = sortedConversations();
  if (convos.length) {
    location.replace(`#/chat/${convos[0][0]}`);
    return;
  }
  app.innerHTML = `
    <div class="empty">
      <h2>No conversations yet</h2>
      <p>Find someone you vibe with and say hi.</p>
      <p style="margin-top:20px"><a class="btn primary" href="#/">Explore companions</a></p>
    </div>`;
}

function renderChat(id) {
  const c = findCharacter(id);
  if (!c) {
    app.innerHTML = `<div class="empty"><h2>Companion not found</h2><p><a class="btn" href="#/">Back to Explore</a></p></div>`;
    return;
  }
  const chat = getChat(id);
  if (!chat.messages.length && c.greeting) {
    chat.messages.push({ role: 'assistant', content: c.greeting, ts: Date.now() });
    saveChat(id, chat);
  }
  const mature = isMature(c);

  app.innerHTML = `
    <div class="chat-layout">
      <aside class="chat-sidebar"><h3>Chats</h3><div id="convo-list">${renderChatList(id)}</div></aside>
      <section class="chat-main">
        <header class="chat-header">
          ${avatarHtml(c, 'lg')}
          <div class="who">
            <h2>${escapeHtml(c.name)}, ${escapeHtml(c.age)}</h2>
            <p>${escapeHtml(c.tagline || '')}</p>
          </div>
          <span class="mode-pill ${mature ? 'mature' : ''}" title="${mature ? 'Mature mode: adult themes allowed' : 'Standard mode'}">${mature ? '18+ mode' : 'Standard'}</span>
          <div class="actions">
            ${c.custom ? `<a class="icon-btn" href="#/edit/${escapeHtml(c.id)}" title="Edit character" style="display:grid;place-items:center;text-decoration:none">✎</a>` : ''}
            <button class="icon-btn" id="reset-chat" title="Start over">↺</button>
          </div>
        </header>
        <div class="messages" id="messages"></div>
        <form class="composer" id="composer">
          <textarea id="input" rows="1" placeholder="Message ${escapeHtml(c.name)}…" maxlength="4000"></textarea>
          <button class="send-btn" id="send" type="submit" aria-label="Send">➤</button>
        </form>
      </section>
    </div>`;

  renderMessages(c);

  $('#convo-list').addEventListener('click', (e) => {
    const btn = e.target.closest('.convo');
    if (btn) location.hash = `#/chat/${btn.dataset.id}`;
  });
  $('#reset-chat').onclick = () => {
    if (!confirm(`Start a new conversation with ${c.name}? This deletes the current one.`)) return;
    stopStreaming();
    deleteChat(id);
    renderChat(id);
  };

  const input = $('#input');
  input.addEventListener('input', () => {
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight, 160) + 'px';
  });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      $('#composer').requestSubmit();
    }
  });
  $('#composer').addEventListener('submit', (e) => {
    e.preventDefault();
    if (state.streaming) return stopStreaming();
    const text = input.value.trim();
    if (!text) return;
    input.value = '';
    input.style.height = 'auto';
    const current = getChat(id);
    current.messages.push({ role: 'user', content: text, ts: Date.now() });
    saveChat(id, current);
    renderMessages(c);
    generateReply(c);
  });
  input.focus();
}

function renderMessages(c) {
  const box = $('#messages');
  if (!box) return;
  const { messages } = getChat(c.id);
  box.innerHTML = messages
    .map((m, i) => {
      const isLastAssistant = m.role === 'assistant' && i === messages.length - 1 && i > 0;
      return `
      <div class="msg ${m.role === 'user' ? 'user' : 'bot'}">
        ${m.role === 'user' ? '' : avatarHtml(c)}
        <div>
          <div class="bubble">${formatMessage(m.content)}</div>
          <div class="msg-tools">
            <button data-act="copy" data-i="${i}">Copy</button>
            ${isLastAssistant ? `<button data-act="regen">↻ Regenerate</button>` : ''}
            ${m.role === 'user' ? `<button data-act="delete" data-i="${i}">Delete</button>` : ''}
          </div>
        </div>
      </div>`;
    })
    .join('');
  box.onclick = (e) => {
    const btn = e.target.closest('button[data-act]');
    if (!btn || state.streaming) return;
    const chat = getChat(c.id);
    if (btn.dataset.act === 'copy') {
      navigator.clipboard?.writeText(chat.messages[btn.dataset.i].content);
      toast('Copied');
    } else if (btn.dataset.act === 'regen') {
      chat.messages.pop();
      saveChat(c.id, chat);
      renderMessages(c);
      generateReply(c);
    } else if (btn.dataset.act === 'delete') {
      chat.messages.splice(Number(btn.dataset.i));
      saveChat(c.id, chat);
      renderMessages(c);
    }
  };
  box.scrollTop = box.scrollHeight;
}

function appendBubble(c, cls = 'bot') {
  const box = $('#messages');
  const wrap = document.createElement('div');
  wrap.className = `msg ${cls}`;
  wrap.innerHTML = `${avatarHtml(c)}<div><div class="bubble"><span class="typing"><span></span><span></span><span></span></span></div></div>`;
  box.appendChild(wrap);
  box.scrollTop = box.scrollHeight;
  return wrap;
}

function setSending(on) {
  const btn = $('#send');
  if (!btn) return;
  btn.classList.toggle('stop', on);
  btn.textContent = on ? '■' : '➤';
  btn.setAttribute('aria-label', on ? 'Stop' : 'Send');
}

function stopStreaming() {
  state.streaming?.abort();
}

async function generateReply(c) {
  const chat = getChat(c.id);
  const controller = new AbortController();
  state.streaming = controller;
  setSending(true);

  const wrap = appendBubble(c);
  const bubble = $('.bubble', wrap);
  const box = $('#messages');
  let reply = '';
  let failed = null;

  const payload = {
    messages: chat.messages.map(({ role, content }) => ({ role, content })),
    userName: userName(),
    ageVerified: ageVerified(),
  };
  if (c.custom) payload.character = { ...c, id: c.id.replace(/^custom-/, '') };
  else payload.characterId = c.id;

  try {
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      if (data.blocked) {
        const latest = getChat(c.id);
        if (latest.messages.at(-1)?.role === 'user') latest.messages.pop();
        saveChat(c.id, latest);
      }
      throw new Error(data.error || `Request failed (${res.status})`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let nl;
      while ((nl = buffer.indexOf('\n')) >= 0) {
        const line = buffer.slice(0, nl).trim();
        buffer = buffer.slice(nl + 1);
        if (!line) continue;
        const evt = JSON.parse(line);
        if (evt.error) throw new Error(evt.error);
        if (evt.token) {
          reply += evt.token;
          bubble.innerHTML = formatMessage(reply);
          box.scrollTop = box.scrollHeight;
        }
      }
    }
  } catch (err) {
    if (err.name !== 'AbortError') failed = err.message;
  } finally {
    state.streaming = null;
    setSending(false);
  }

  if (failed) {
    wrap.classList.add('error');
    bubble.textContent = failed;
    reply = '';
  }
  if (reply.trim()) {
    const latest = getChat(c.id);
    latest.messages.push({ role: 'assistant', content: reply.trim(), ts: Date.now() });
    saveChat(c.id, latest);
    renderMessages(c);
    const list = $('#convo-list');
    if (list) list.innerHTML = renderChatList(c.id);
  } else if (!failed) {
    wrap.remove();
  }
}

/* ---------- Create / edit ---------- */

function renderCreate(editId) {
  const existing = editId ? customCharacters().find((c) => c.id === editId) : null;
  const c = existing || { name: '', age: 21, emoji: '💖', gradient: ['#ff4d8d', '#a855f7'], tags: [], nsfw: false };

  app.innerHTML = `
    <div class="form-page">
      <h1>${existing ? `Edit ${escapeHtml(c.name)}` : 'Create your companion'}</h1>
      <p>Describe who they are and how they talk. The more detail, the better they'll stay in character.</p>
      <form class="form-card" id="create-form" novalidate>
        <div class="row">
          <label class="field"><span>Name</span><input name="name" maxlength="40" required value="${escapeHtml(c.name)}" placeholder="e.g. Mia" /></label>
          <label class="field"><span>Age (18+)</span><input name="age" type="number" min="18" max="999" required value="${escapeHtml(c.age)}" /></label>
          <label class="field"><span>Emoji</span><input name="emoji" maxlength="4" value="${escapeHtml(c.emoji || '')}" /></label>
        </div>
        <label class="field"><span>Tagline</span><input name="tagline" maxlength="140" value="${escapeHtml(c.tagline || '')}" placeholder="A one-line hook shown on their card" /></label>
        <label class="field"><span>Tags</span><input name="tags" value="${escapeHtml((c.tags || []).join(', '))}" placeholder="Romantic, Funny, Shy" /><small>Comma separated</small></label>
        <label class="field"><span>Appearance</span><textarea name="appearance" maxlength="2000" placeholder="Hair, eyes, style, vibe…">${escapeHtml(c.appearance || '')}</textarea></label>
        <label class="field"><span>Personality</span><textarea name="personality" maxlength="2000" required placeholder="How do they act, talk, and feel? What do they love?">${escapeHtml(c.personality || '')}</textarea></label>
        <label class="field"><span>Scenario</span><textarea name="scenario" maxlength="2000" placeholder="How do you know each other? Where does the story start?">${escapeHtml(c.scenario || '')}</textarea></label>
        <label class="field"><span>First message</span><textarea name="greeting" maxlength="2000" placeholder="*smiles* Hey, I was hoping you'd show up…">${escapeHtml(c.greeting || '')}</textarea></label>
        <div class="row" style="grid-template-columns:1fr 1fr">
          <label class="field"><span>Card color 1</span><input name="g1" type="color" value="${escapeHtml(c.gradient[0])}" /></label>
          <label class="field"><span>Card color 2</span><input name="g2" type="color" value="${escapeHtml(c.gradient[1])}" /></label>
        </div>
        ${state.config.matureEnabled ? `<label class="check"><input type="checkbox" name="nsfw" ${c.nsfw ? 'checked' : ''} /> <span>Allow mature (18+) roleplay with this character. All characters must be adults; content involving minors is always blocked.</span></label>` : ''}
        <p class="form-error" id="create-error"></p>
        <div class="form-actions">
          ${existing ? '<button type="button" class="btn danger ghost" id="delete-char">Delete</button>' : ''}
          <a class="btn ghost" href="${existing ? `#/chat/${escapeHtml(c.id)}` : '#/'}">Cancel</a>
          <button class="btn primary" type="submit">${existing ? 'Save changes' : 'Create & chat'}</button>
        </div>
      </form>
    </div>`;

  $('#create-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    const character = {
      id: existing ? existing.id : `custom-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`,
      name: f.get('name').trim(),
      age: Number(f.get('age')),
      emoji: f.get('emoji').trim() || '💖',
      tagline: f.get('tagline').trim(),
      tags: f.get('tags').split(',').map((t) => t.trim()).filter(Boolean).slice(0, 6),
      appearance: f.get('appearance').trim(),
      personality: f.get('personality').trim(),
      scenario: f.get('scenario').trim(),
      greeting: f.get('greeting').trim(),
      gradient: [f.get('g1'), f.get('g2')],
      nsfw: f.get('nsfw') === 'on',
      custom: true,
    };
    const err = $('#create-error');
    if (!character.personality) return (err.textContent = 'Give them a personality.');
    const res = await fetch('/api/characters/validate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...character, id: character.id.replace(/^custom-/, '') }),
    });
    const data = await res.json();
    if (!data.ok) return (err.textContent = data.errors.join('\n'));

    const list = customCharacters().filter((x) => x.id !== character.id);
    store.set('vz_custom', [character, ...list]);
    if (existing && existing.greeting !== character.greeting) {
      const chat = getChat(character.id);
      if (chat.messages.length <= 1) deleteChat(character.id);
    }
    location.hash = `#/chat/${character.id}`;
  });

  $('#delete-char')?.addEventListener('click', () => {
    if (!confirm(`Delete ${existing.name} and your chat history with them?`)) return;
    store.set('vz_custom', customCharacters().filter((x) => x.id !== existing.id));
    deleteChat(existing.id);
    location.hash = '#/';
  });
}

/* ---------- Router ---------- */

function render() {
  if (state.streaming) stopStreaming();
  const hash = location.hash.replace(/^#/, '') || '/';
  const [, route, param] = hash.split('/');
  document.querySelectorAll('[data-nav]').forEach((a) => {
    const nav = a.dataset.nav;
    a.classList.toggle(
      'active',
      (nav === 'explore' && !route) || (nav === 'chats' && (route === 'chats' || route === 'chat')) || (nav === 'create' && route === 'create'),
    );
  });
  if (route === 'chat' && param) return renderChat(decodeURIComponent(param));
  if (route === 'chats') return renderChats();
  if (route === 'create') return renderCreate();
  if (route === 'edit' && param) return renderCreate(decodeURIComponent(param));
  renderExplore();
}

async function init() {
  try {
    const [config, characters] = await Promise.all([
      fetch('/api/config').then((r) => r.json()),
      fetch('/api/characters').then((r) => r.json()),
    ]);
    state.config = config;
    state.characters = characters;
  } catch {
    toast('Could not reach the server');
  }
  document.title = `${state.config.siteName} · AI Companions`;
  document.querySelectorAll('[data-site-name]').forEach((el) => (el.textContent = state.config.siteName));
  $('.brand-mark').textContent = state.config.siteName[0]?.toUpperCase() || 'V';

  initAgeGate();
  initSettings();
  window.addEventListener('hashchange', render);
  render();
  checkHealth();
  setInterval(checkHealth, 30000);
}

init();
