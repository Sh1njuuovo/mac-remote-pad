const $ = selector => document.querySelector(selector);
const main = $('main');
const pad = $('#pad');
const login = $('#login');
const canvas = $('#canvas');
const screenImage = $('#screen');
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

async function api(path, data) {
  const response = await fetch('/api/' + path, data === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data)
  });
  if (response.status === 401 && path !== 'login') {
    conversations.close();
    pad.hidden = true;
    login.hidden = false;
    setAuto(false);
    return;
  }
  if (!response.ok) throw new Error((await response.json()).error);
  return path === 'screen' ? response.blob() : response.json();
}

login.onsubmit = async event => {
  event.preventDefault();
  try {
    await api('login', { pin: $('#pin').value });
    login.reset();
    $('#error').hidden = true;
    login.hidden = true;
    pad.hidden = false;
    refresh();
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
async function loadApps() {
  const result = await api('apps');
  if (!result) return;
  const { apps, front } = result;
  const app = ['Antigravity', 'ChatGPT'].includes(front) ? front : null;
  if (app !== conversationApp) {
    conversations.close();
    conversationApp = app;
    newProjectId = null;
    $('.stamp').hidden = !!app;
    conversation.hidden = !app;
    $('#conversationTitle').textContent = '切换对话';
    if (app) loadConversations().catch(showError);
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
    create.className = 'primary';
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
  if (!others.hidden) loadApps().catch(showError);
};
document.addEventListener('click', event => {
  if (!more.contains(event.target)) toggleMenu(false);
  const app = event.target.closest('[data-app]');
  if (app) control('activate', { name: app.dataset.app });
});

let busy = false;
let pending = false;
let timer;
async function refresh() {
  if (busy) {
    pending = true;
    return;
  }
  busy = true;
  $('#refresh').classList.add('busy');
  try {
    await loadApps().catch(showError);
    if (!login.hidden) return;
    pad.hidden = false;
    const blob = await api('screen');
    if (!blob) return;
    const previous = screenImage.src;
    screenImage.src = URL.createObjectURL(blob);
    if (previous) URL.revokeObjectURL(previous);
    await screenImage.decode();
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
    }
  }
}

function setAuto(on) {
  $('#auto').setAttribute('aria-pressed', on);
  clearInterval(timer);
  timer = on ? setInterval(() => {
    if (!document.hidden && !busy) refresh();
  }, 2500) : null;
}
$('#auto').onclick = () => setAuto(!timer);
$('#refresh').onclick = () => refresh();
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && !pad.hidden) refresh();
});

let refreshTimer;
async function control(path, data) {
  try {
    if (!await api(path, data)) return;
    clearTimeout(refreshTimer);
    const opened = path === 'conversations/open';
    if (opened && data.app === 'ChatGPT') newProjectId = data.projectId ?? null;
    refreshTimer = setTimeout(() => {
      refresh();
      if (opened && data.app === conversationApp) loadConversations().catch(showError);
    }, opened ? 450 : 400);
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
  for (const button of document.querySelectorAll('[data-zoom]')) {
    button.setAttribute('aria-pressed', zoom === Number(button.dataset.zoom));
  }
}
new ResizeObserver(draw).observe(canvas);

function transform(from, to, factor) {
  const next = clamp(zoom * factor, 1, 8);
  left = to.x - (from.x - left) * next / zoom;
  topOffset = to.y - (from.y - topOffset) * next / zoom;
  zoom = next;
  draw();
}
for (const button of document.querySelectorAll('[data-zoom]')) {
  button.onclick = () => {
    const center = { x: canvas.clientWidth / 2, y: canvas.clientHeight / 2 };
    transform(center, center, Number(button.dataset.zoom) / zoom);
  };
}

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

refresh();
