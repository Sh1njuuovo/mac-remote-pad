const $ = selector => document.querySelector(selector);
const main = $('main');
const pad = $('#pad');
const login = $('#login');
const canvas = $('#canvas');
const screenImage = $('#screen');
const reader = $('#reader');
const messages = $('#messages');
const bottom = $('#bottom');
const message = $('#message');
const more = $('#more');
const others = $('#others');
const conversation = $('#conversation');
const conversations = $('#conversations');
const conversationList = $('#conversationList');
const pinned = [...document.querySelectorAll('.app')];
const viewport = window.visualViewport;

function fitViewport() {
  const height = viewport?.height ?? window.innerHeight;
  main.style.setProperty('--height', height + 'px');
  main.style.setProperty('--top', (viewport?.pageTop ?? window.scrollY) + 'px');
  main.classList.toggle('compact', height < 600);
}
viewport?.addEventListener('resize', fitViewport);
viewport?.addEventListener('scroll', fitViewport);
window.addEventListener('resize', fitViewport);
fitViewport();

let errorTimer;
function showError(error) {
  const notice = $('#error');
  notice.textContent = error.message;
  notice.hidden = false;
  clearTimeout(errorTimer);
  errorTimer = setTimeout(() => notice.hidden = true, 4500);
}

async function api(path, data, etag) {
  const headers = etag ? { 'If-None-Match': etag } : {};
  const response = await fetch('/api/' + path, data === undefined ? { headers } : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data)
  });
  if (response.status === 401 && path !== 'login') {
    conversations.close();
    pad.hidden = true;
    login.hidden = false;
    setReading(false);
    setAuto(false);
    return;
  }
  if (!response.ok && response.status !== 304) throw new Error((await response.json()).error);
  if (path.startsWith('screen?') || path.startsWith('transcript?')) return response;
  return response.json();
}

login.onsubmit = async event => {
  event.preventDefault();
  try {
    await api('login', { pin: $('#pin').value });
    login.reset();
    $('#error').hidden = true;
    login.hidden = true;
    pad.hidden = false;
    refreshContext();
  } catch (error) {
    showError(error);
  }
};

function toggleMenu(open) {
  more.setAttribute('aria-expanded', open);
  others.hidden = !open;
}

let conversationApp = null;
let newProjectId = null;
let appsRequest = 0;
function selectApp(front) {
  const app = ['Antigravity', 'ChatGPT'].includes(front) ? front : null;
  if (app === conversationApp) return;
  conversations.close();
  conversationApp = app;
  newProjectId = null;
  $('.stamp').hidden = !!app;
  conversation.hidden = !app;
  $('#views').hidden = !app;
  $('#conversationTitle').textContent = '切换对话';
  if (!app) setReading(false);
  else resetTranscript();
}

async function loadApps() {
  const request = ++appsRequest;
  const result = await api('apps');
  if (!result || request !== appsRequest || !login.hidden) return;
  pad.hidden = false;
  const { apps, front } = result;
  const previous = conversationApp;
  const wasReading = reading;
  selectApp(front);
  if (previous !== conversationApp) {
    if (conversationApp) loadConversations().catch(showError);
    if (wasReading) refresh();
  }
  const names = pinned.map(button => button.dataset.app);
  for (const button of pinned) button.classList.toggle('active', button.dataset.app === front);
  more.classList.toggle('active', !names.includes(front));
  const extra = [...new Set(apps)].filter(name => !names.includes(name));
  others.replaceChildren(...extra.map(name => {
    const button = document.createElement('button');
    button.textContent = name;
    button.dataset.app = name;
    button.classList.toggle('active', name === front);
    return button;
  }));
  if (!extra.length) others.textContent = '暂无其他应用';
}

function refreshLists() {
  loadApps().catch(showError);
  if (conversationApp) loadConversations().catch(showError);
}

function refreshContext() {
  refreshLists();
  refresh();
}

function conversationAction(label, data) {
  const button = document.createElement('button');
  button.textContent = label;
  button.onclick = () => {
    conversations.close();
    control('conversations/open', { app: conversationApp, ...data });
  };
  return button;
}

function renderConversations({ projects, currentId, canCreateGeneral }) {
  conversationList.replaceChildren();
  if (canCreateGeneral) {
    const create = conversationAction('+ 新建对话', { type: 'new', projectId: null });
    conversationList.append(create);
  }
  for (const project of projects) {
    const header = document.createElement('div');
    header.className = 'project';
    const name = document.createElement('strong');
    name.textContent = project.name;
    header.append(name);
    if (project.canCreate) {
      header.append(conversationAction('+ 新建', { type: 'new', projectId: project.id }));
    }
    conversationList.append(header);
    for (const item of project.conversations) {
      const button = conversationAction(item.title, { type: 'conversation', id: item.id });
      button.className = 'conversationItem';
      if (item.id === currentId) button.setAttribute('aria-current', 'true');
      conversationList.append(button);
    }
  }
  if (!conversationList.childElementCount) conversationList.textContent = '未读取到对话';
}

let conversationRequest = 0;
async function loadConversations() {
  const request = ++conversationRequest;
  const result = await api('conversations?app=' + conversationApp);
  if (!result || request !== conversationRequest || result.app !== conversationApp) return;
  const { projects, currentId, currentTitle, currentProjectId } = result;
  const current = projects.flatMap(project => project.conversations).find(item => item.id === currentId);
  if (currentId || currentTitle) newProjectId = null;
  const project = projects.find(item => item.canCreate && item.id === (currentProjectId ?? newProjectId));
  let title = currentTitle || current?.title || '切换对话';
  if (!currentId && !currentTitle && (project || projects.length || result.canCreateGeneral)) {
    title = project ? '新对话 · ' + project.name : '新对话';
  }
  $('#conversationTitle').textContent = title;
  if (conversations.open) renderConversations(result);
}

conversation.onclick = () => {
  conversationList.textContent = '正在读取对话…';
  conversations.showModal();
  loadConversations().catch(error => conversationList.textContent = error.message);
};
$('#closeConversations').onclick = () => conversations.close();
conversations.onclick = event => {
  if (event.target === conversations) conversations.close();
};

more.onclick = () => {
  toggleMenu(others.hidden);
  if (!others.hidden) refreshLists();
};
document.addEventListener('click', event => {
  if (!more.contains(event.target)) toggleMenu(false);
  const app = event.target.closest('[data-app]');
  if (app) control('activate', { name: app.dataset.app });
});

function inline(text) {
  return text.replace(/`([^`]+)`|\*\*(.+?)\*\*|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|https?:\/\/[^\s<>"'，。！？、）)]+/g,
    (match, code, bold, label, url) => {
      if (code) return '<code>' + code + '</code>';
      if (bold) return '<strong>' + inline(bold) + '</strong>';
      return '<a target="_blank" rel="noopener noreferrer" href="' + (url || match) + '">' + (label || match) + '</a>';
    });
}

function markdown(text) {
  const lines = text.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;').replaceAll("'", '&#39;').split(/\r?\n/);
  const cells = line => line.trim().replace(/^\||\|$/g, '').split('|').map(cell => cell.trim());
  const row = (line, tag) => '<tr>' + cells(line).map(cell =>
    '<' + tag + '>' + inline(cell) + '</' + tag + '>').join('') + '</tr>';
  const blocks = [];
  let paragraph = [];
  function flush() {
    if (paragraph.length) blocks.push('<p>' + paragraph.join('<br>') + '</p>');
    paragraph = [];
  }
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    const heading = line.match(/^(#{1,6})\s+(.+)/);
    const list = line.match(/^([-*+]|\d+\.)\s+/);
    if (!line) {
      flush();
    } else if (line.startsWith('```')) {
      flush();
      const start = i + 1;
      while (++i < lines.length && !lines[i].trim().startsWith('```')) {}
      blocks.push('<div class="codeBlock"><button class="copy">复制</button><pre><code>' +
        lines.slice(start, i).join('\n') + '</code></pre></div>');
    } else if (line.startsWith('&gt;')) {
      flush();
      const quote = [];
      while (i < lines.length && /^\s*&gt;/.test(lines[i])) {
        quote.push(inline(lines[i++].replace(/^\s*&gt; ?/, '')));
      }
      i--;
      blocks.push('<blockquote>' + quote.join('<br>') + '</blockquote>');
    } else if (line === '---') {
      flush();
      blocks.push('<hr>');
    } else if (heading) {
      flush();
      const tag = 'h' + heading[1].length;
      blocks.push('<' + tag + '>' + inline(heading[2]) + '</' + tag + '>');
    } else if (list) {
      flush();
      const ordered = list[1].endsWith('.');
      const tag = ordered ? 'ol' : 'ul';
      const marker = ordered ? /^\s*\d+\.\s+/ : /^\s*[-*+]\s+/;
      const items = [];
      while (i < lines.length && marker.test(lines[i])) {
        items.push('<li>' + inline(lines[i++].replace(marker, '')) + '</li>');
      }
      i--;
      blocks.push('<' + tag + '>' + items.join('') + '</' + tag + '>');
    } else if (line.includes('|') && lines[i + 1]?.includes('|')
               && cells(lines[i + 1]).every(cell => /^:?-+:?$/.test(cell))) {
      flush();
      const rows = [row(line, 'th')];
      i++;
      while (lines[i + 1]?.includes('|')) rows.push(row(lines[++i], 'td'));
      blocks.push('<div class="table"><table>' + rows.join('') + '</table></div>');
    } else {
      paragraph.push(inline(line));
    }
  }
  flush();
  return blocks.join('');
}

function copySelection(text) {
  const field = document.createElement('textarea');
  field.value = text;
  field.readOnly = true;
  field.style.cssText = 'position:fixed;top:0;left:0;opacity:0;pointer-events:none';
  document.body.append(field);
  try {
    field.focus({ preventScroll: true });
    field.select();
    field.setSelectionRange(0, text.length);
    if (!document.execCommand('copy')) throw new Error('复制失败，请长按代码复制');
  } finally {
    field.remove();
  }
}

messages.onclick = async event => {
  const button = event.target.closest('.copy');
  if (!button) return;
  const text = button.nextElementSibling.textContent;
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text).catch(() => copySelection(text));
    } else {
      copySelection(text);
    }
    button.textContent = '已复制';
    setTimeout(() => button.textContent = '复制', 1500);
  } catch (error) {
    showError(error);
  }
};

let reading = false;
let displayed = [];
let transcriptTag;
let stream;
function closeStream() {
  stream?.close();
  stream = null;
  $('#sync').hidden = true;
}

function startStream() {
  if (!reading || document.hidden || !login.hidden || !window.EventSource) return;
  closeStream();
  const source = new EventSource('/api/transcript/stream?app=' + conversationApp);
  stream = source;
  source.onopen = () => {
    if (source === stream) $('#sync').hidden = false;
  };
  source.onmessage = event => {
    if (source !== stream) return;
    transcriptTag = null;
    renderTranscript(JSON.parse(event.data));
  };
  source.onerror = () => {
    if (source !== stream) return;
    closeStream();
    refresh();
  };
}

function resetTranscript() {
  closeStream();
  transcriptTag = null;
  displayed = [];
  messages.replaceChildren();
  bottom.hidden = $('#activity').hidden = $('#empty').hidden = true;
  startStream();
}

function setReading(on) {
  reading = on;
  $('#viewer').classList.toggle('reading', on);
  $('#picture').setAttribute('aria-pressed', !on);
  $('#chat').setAttribute('aria-pressed', on);
  $('#refresh').setAttribute('aria-label', on ? '刷新对话' : '刷新画面');
  reader.hidden = !on;
  resetTranscript();
  updateTimer();
}

function nearBottom() {
  return reader.scrollHeight - reader.clientHeight - reader.scrollTop < 64;
}
reader.onscroll = () => bottom.hidden = nearBottom();
bottom.onclick = () => reader.scrollTop = reader.scrollHeight;

function renderTranscript({ title, messages: next, running, activity }) {
  const follow = nearBottom();
  if (title) $('#conversationTitle').textContent = title;
  const same = (a, b) => a.role === b.role && a.text === b.text;
  if (next.length === 60 && displayed.length === 60) {
    const dropped = displayed.findIndex(item => same(item, next[0]));
    if (dropped > 0) {
      const height = messages.children[dropped].offsetTop - messages.firstChild.offsetTop;
      displayed.splice(0, dropped);
      for (let i = 0; i < dropped; i++) messages.firstChild.remove();
      reader.scrollTop -= height;
    }
  }
  let index = 0;
  while (index < displayed.length && index < next.length && same(displayed[index], next[index])) index++;
  while (messages.childElementCount > index) messages.lastChild.remove();
  for (const { role, text } of next.slice(index)) {
    const article = document.createElement('article');
    article.className = role;
    if (role === 'user') article.textContent = text;
    else article.innerHTML = markdown(text);
    messages.append(article);
  }
  displayed = next;
  $('#empty').hidden = next.length > 0 || running;
  $('#activity').hidden = !running;
  $('#activity').textContent = activity || '思考 / 执行中…';
  if (follow) reader.scrollTop = reader.scrollHeight;
  bottom.hidden = nearBottom();
}

$('#picture').onclick = () => {
  if (reading) {
    setReading(false);
    refresh();
  }
};
$('#chat').onclick = () => {
  if (!reading) {
    setReading(true);
    refresh();
  }
};

let busy = false;
let pending = false;
let timer;
let screenTag;
let screenDelay = 1000;
let quality = localStorage.getItem('quality') === 'fast' ? 'fast' : 'clear';
const qualityButton = $('#quality');
qualityButton.textContent = quality === 'fast' ? '流畅' : '清晰';
qualityButton.onclick = () => {
  quality = quality === 'fast' ? 'clear' : 'fast';
  qualityButton.textContent = quality === 'fast' ? '流畅' : '清晰';
  localStorage.setItem('quality', quality);
  screenTag = null;
  refresh();
};

async function refresh(manual = false) {
  if (document.hidden || !login.hidden || (stream && !manual)) return;
  if (busy) {
    pending = true;
    return;
  }
  clearTimeout(timer);
  busy = true;
  $('#refresh').classList.add('busy');
  try {
    if (reading) {
      const current = displayed;
      const response = await api('transcript?app=' + conversationApp, undefined, transcriptTag);
      if (!response || response.status === 304) return;
      const result = await response.json();
      if (current === displayed && !document.hidden) {
        transcriptTag = response.headers.get('ETag');
        renderTranscript(result);
      }
      return;
    }
    const requested = quality;
    const response = await api('screen?quality=' + requested, undefined, screenTag);
    if (!response || reading || requested !== quality) return;
    if (response.status === 304) {
      screenDelay = Math.min(2500, screenDelay + 500);
      return;
    }
    screenDelay = 1000;
    const blob = await response.blob();
    if (reading || document.hidden || !login.hidden || requested !== quality) return;
    pad.hidden = false;
    const previous = screenImage.src;
    screenTag = null;
    screenImage.src = URL.createObjectURL(blob);
    if (previous) URL.revokeObjectURL(previous);
    await screenImage.decode();
    screenTag = response.headers.get('ETag');
    screenImage.hidden = false;
    draw();
    $('#stamp').textContent = new Date().toTimeString().slice(0, 8);
  } catch (error) {
    showError(error);
  } finally {
    busy = false;
    $('#refresh').classList.remove('busy');
    if (pending && !pad.hidden) {
      pending = false;
      refresh();
    } else updateTimer();
  }
}

let autoScreen = false;
function updateTimer() {
  clearTimeout(timer);
  if (!busy && !document.hidden && login.hidden && !stream && (reading || autoScreen)) {
    timer = setTimeout(refresh, reading ? 2500 : screenDelay);
  }
}
function setAuto(on) {
  autoScreen = on;
  $('#auto').setAttribute('aria-pressed', on);
  updateTimer();
}
$('#auto').onclick = () => setAuto(!autoScreen);
$('#refresh').onclick = () => {
  if (reading && !stream) startStream();
  refresh(true);
};
document.addEventListener('visibilitychange', () => {
  if (document.hidden) closeStream();
  else startStream();
  updateTimer();
  if (!document.hidden && login.hidden) refreshContext();
});

let refreshTimer;
let listTimer;
async function control(path, data) {
  try {
    if (!await api(path, data)) return;
    clearTimeout(refreshTimer);
    if (path === 'activate' || path === 'conversations/open') {
      clearTimeout(listTimer);
      if (path === 'activate') {
        appsRequest++;
        selectApp(data.name);
      } else {
        resetTranscript();
        if (data.app === 'ChatGPT') newProjectId = data.projectId ?? null;
      }
      listTimer = setTimeout(() => {
        if (document.hidden || !login.hidden) return;
        if (path === 'activate') refreshContext();
        else {
          loadConversations().catch(showError);
          refresh();
        }
      }, 450);
    } else {
      refreshTimer = setTimeout(refresh, 250);
    }
    return true;
  } catch (error) {
    showError(error);
  }
}

let zoom = 1;
let left = 0;
let topOffset = 0;
const clamp = (value, min, max) => Math.max(min, Math.min(value, max));

function draw() {
  if (screenImage.hidden || !canvas.clientHeight) return;
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  const scale = zoom * Math.min(width / screenImage.naturalWidth, height / screenImage.naturalHeight);
  const dx = width - screenImage.naturalWidth * scale;
  const dy = height - screenImage.naturalHeight * scale;
  left = dx >= 0 ? dx / 2 : clamp(left, dx, 0);
  topOffset = dy >= 0 ? dy / 2 : clamp(topOffset, dy, 0);
  screenImage.style.transform = `translate(${left}px, ${topOffset}px) scale(${scale})`;
  $('#zoom').textContent = Number(zoom.toFixed(1)) + 'x';
}
new ResizeObserver(draw).observe(canvas);

function transform(from, to, factor) {
  const next = clamp(zoom * factor, 1, 8);
  left = to.x - (from.x - left) * next / zoom;
  topOffset = to.y - (from.y - topOffset) * next / zoom;
  zoom = next;
  draw();
}
$('#zoom').onclick = () => {
  const center = { x: canvas.clientWidth / 2, y: canvas.clientHeight / 2 };
  transform(center, center, (zoom === 1 ? 2 : 1) / zoom);
};

let viewOnly = false;
$('#viewOnly').onclick = () => {
  viewOnly = !viewOnly;
  $('#viewOnly').setAttribute('aria-pressed', viewOnly);
};

function tap(event) {
  const rect = screenImage.getBoundingClientRect();
  const x = (event.clientX - rect.left) / rect.width;
  const y = (event.clientY - rect.top) / rect.height;
  if (x < 0 || y < 0 || x > 1 || y > 1) return;
  const ripple = $('#ripple');
  ripple.style.left = event.offsetX + 'px';
  ripple.style.top = event.offsetY + 'px';
  ripple.hidden = false;
  ripple.animate([
    { transform: 'scale(.4)', opacity: 1 },
    { transform: 'scale(1.6)', opacity: 0 }
  ], 420).onfinish = () => ripple.hidden = true;
  control('click', { x, y });
}

const pointers = new Map();
let start;
function gesture() {
  const [a, b] = pointers.values();
  if (!b) return a;
  return {
    x: (a.x + b.x) / 2,
    y: (a.y + b.y) / 2,
    distance: Math.hypot(a.x - b.x, a.y - b.y)
  };
}
canvas.onpointerdown = event => {
  if (screenImage.hidden || event.button !== 0) return;
  canvas.setPointerCapture(event.pointerId);
  const point = { x: event.offsetX, y: event.offsetY };
  start = pointers.size ? null : point;
  pointers.set(event.pointerId, point);
};
canvas.onpointermove = event => {
  if (!pointers.has(event.pointerId)) return;
  const point = { x: event.offsetX, y: event.offsetY };
  if (start && Math.hypot(point.x - start.x, point.y - start.y) < 6) return;
  start = null;
  const before = gesture();
  pointers.set(event.pointerId, point);
  const after = gesture();
  transform(before, after, before.distance ? after.distance / before.distance : 1);
};
canvas.onpointerup = event => {
  if (!pointers.delete(event.pointerId)) return;
  if (start && !viewOnly && Math.hypot(event.offsetX - start.x, event.offsetY - start.y) < 6) tap(event);
  start = null;
};
canvas.onpointercancel = event => {
  pointers.delete(event.pointerId);
  start = null;
};

for (const button of document.querySelectorAll('[data-scroll]')) {
  button.onclick = () => control('scroll', { direction: button.dataset.scroll });
}
for (const button of document.querySelectorAll('[data-key]')) {
  button.onclick = () => control('key', { key: button.dataset.key });
}
for (const button of [$('#send'), $('#paste')]) {
  button.onclick = async () => {
    const text = message.value;
    if (!text.trim()) return message.focus();
    button.disabled = true;
    const ok = await control(button.id, { text });
    if (ok && button.id === 'send' && text === message.value) message.value = '';
    button.disabled = false;
  };
}

refreshContext();
