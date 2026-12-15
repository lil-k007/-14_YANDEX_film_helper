const screens = ["chat", "company", "cards", "result", "memory"];

const REACTIONS = [
  { level: 0, icon: "sad", label: "Мимо", color: "#d98a86", soft: "rgba(217, 138, 134, 0.16)" },
  { level: 1, icon: "neutral", label: "Ну такое", color: "#d9a86a", soft: "rgba(217, 168, 106, 0.16)" },
  { level: 2, icon: "smile", label: "Заходит", color: "#a9bf76", soft: "rgba(169, 191, 118, 0.16)" },
  { level: 3, icon: "happy", label: "Идеально", color: "#6fb892", soft: "rgba(111, 184, 146, 0.16)" }
];

const SMILEY_FACE = "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18z";
const SMILEY_EYES = ["M9 10h.01", "M15 10h.01"];
const ICONS = {
  sad: [SMILEY_FACE, ...SMILEY_EYES, "M8.5 16.5q3.5-3.5 7 0"],
  neutral: [SMILEY_FACE, ...SMILEY_EYES, "M8.5 15.5h7"],
  smile: [SMILEY_FACE, ...SMILEY_EYES, "M8.5 15q3.5 2.2 7 0"],
  happy: [SMILEY_FACE, ...SMILEY_EYES, "M8 14q4 4.2 8 0"]
};

const SVG_NS = "http://www.w3.org/2000/svg";

const state = {
  dialogId: null,
  pending: null,
  chats: [],
  currentChatId: null,
  people: [
    { name: "Аня", wishes: "лёгкая комедия" },
    { name: "Боря", wishes: "фантастика не длиннее двух часов" }
  ],
  cards: [
    {
      film_id: "M04",
      title: "Назад в будущее",
      year: 1985,
      reason: "Короткий и лёгкий, подходит и под комедию, и под фантастику.",
      availability: {
        status: "available",
        services: [{ name: "Кинопоиск", url: "https://www.kinopoisk.ru/" }]
      },
      sources: []
    },
    {
      film_id: "M11",
      title: "Москва слезам не верит",
      year: 1979,
      reason: "Спокойный фильм на вечер, нравится разным людям.",
      availability: { status: "unknown", services: [] },
      sources: []
    },
    {
      film_id: "M07",
      title: "Интерстеллар",
      year: 2014,
      reason: "Фантастика с сильной историей, подойдёт любителю жанра.",
      availability: { status: "unavailable", services: [] },
      sources: []
    }
  ],
  cardIndex: 0,
  ratings: {},
  winner: null,
  memory: []
};

const el = (id) => document.getElementById(id);
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const CHATS_KEY = "filmhelper.chats.v1";
const SCREEN_KEY = "filmhelper.screen.v1";

let cardBusy = false;

function makeIcon(paths) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "ico");
  svg.setAttribute("aria-hidden", "true");
  paths.forEach((d) => {
    const path = document.createElementNS(SVG_NS, "path");
    path.setAttribute("d", d);
    path.setAttribute("fill", "none");
    path.setAttribute("stroke", "currentColor");
    path.setAttribute("stroke-width", "2");
    path.setAttribute("stroke-linecap", "round");
    path.setAttribute("stroke-linejoin", "round");
    svg.appendChild(path);
  });
  return svg;
}

function reactionByLevel(level) {
  return REACTIONS.find((item) => item.level === level) || REACTIONS[3];
}

function iconEl(level) {
  return makeIcon(ICONS[reactionByLevel(level).icon]);
}

function showScreen(name) {
  screens.forEach((screen) => {
    el("screen-" + screen).hidden = screen !== name;
  });
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.screen === name);
  });
  try {
    localStorage.setItem(SCREEN_KEY, name);
  } catch (error) {
    void error;
  }
}

function currentChat() {
  return state.chats.find((chat) => chat.id === state.currentChatId) || null;
}

function saveChats() {
  try {
    localStorage.setItem(
      CHATS_KEY,
      JSON.stringify({ chats: state.chats, currentId: state.currentChatId })
    );
  } catch (error) {
    void error;
  }
}

function loadChatsStore() {
  try {
    const raw = localStorage.getItem(CHATS_KEY);
    if (!raw) {
      return false;
    }
    const data = JSON.parse(raw);
    state.chats = Array.isArray(data.chats) ? data.chats : [];
    state.currentChatId = data.currentId || null;
    if (!currentChat() && state.chats.length) {
      state.currentChatId = state.chats[state.chats.length - 1].id;
    }
    const chat = currentChat();
    state.dialogId = chat ? chat.dialogId || null : null;
    return state.chats.length > 0;
  } catch (error) {
    return false;
  }
}

function deriveTitle(messages) {
  const firstUser = messages.find((record) => record.role === "user");
  const text = firstUser ? firstUser.text.trim() : "";
  if (!text) {
    return "Новый диалог";
  }
  return text.length > 40 ? text.slice(0, 40) + "…" : text;
}

function createChat() {
  const chat = {
    id: "c" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
    dialogId: null,
    title: "Новый диалог",
    messages: [],
    updatedAt: Date.now()
  };
  state.chats.push(chat);
  state.currentChatId = chat.id;
  state.dialogId = null;
  return chat;
}

function addMessageEl(role, text) {
  const item = document.createElement("article");
  item.className = "message " + role;
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  bubble.textContent = text;
  item.appendChild(bubble);
  return item;
}

function addMessage(role, text) {
  const chat = currentChat();
  if (!chat) {
    return null;
  }
  const record = { role: role, text: text };
  chat.messages.push(record);
  chat.updatedAt = Date.now();
  if (role === "user") {
    chat.title = deriveTitle(chat.messages);
  }
  const item = addMessageEl(role, text);
  item.__record = record;
  el("messages").appendChild(item);
  el("messages").scrollTop = el("messages").scrollHeight;
  saveChats();
  renderChatList();
  return item;
}

function renderMessages() {
  const box = el("messages");
  box.textContent = "";
  const chat = currentChat();
  if (!chat) {
    return;
  }
  chat.messages.forEach((record) => {
    const item = addMessageEl(record.role, record.text);
    item.__record = record;
    if (record.sources && record.sources.length) {
      addSources(item, record.sources);
    }
    box.appendChild(item);
  });
  box.scrollTop = box.scrollHeight;
}

function formatChatDate(ts) {
  const date = new Date(ts || Date.now());
  const now = new Date();
  const startOfDay = (value) =>
    new Date(value.getFullYear(), value.getMonth(), value.getDate()).getTime();
  const diffDays = Math.round((startOfDay(now) - startOfDay(date)) / 86400000);
  const time =
    String(date.getHours()).padStart(2, "0") + ":" + String(date.getMinutes()).padStart(2, "0");
  if (diffDays === 0) {
    return "сегодня, " + time;
  }
  if (diffDays === 1) {
    return "вчера, " + time;
  }
  const dd = String(date.getDate()).padStart(2, "0");
  const mm = String(date.getMonth() + 1).padStart(2, "0");
  return dd + "." + mm + "." + date.getFullYear();
}

function buildChatItem(chat) {
  const item = document.createElement("div");
  item.className = "chat-item" + (chat.id === state.currentChatId ? " active" : "");
  const open = document.createElement("button");
  open.type = "button";
  open.className = "chat-item-open";
  const title = document.createElement("span");
  title.className = "chat-item-title";
  title.textContent = chat.title;
  const date = document.createElement("span");
  date.className = "chat-item-date";
  date.textContent = formatChatDate(chat.updatedAt);
  open.appendChild(title);
  open.appendChild(date);
  open.addEventListener("click", () => switchChat(chat.id));
  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "chat-item-del";
  remove.setAttribute("aria-label", "Удалить чат");
  remove.textContent = "×";
  remove.addEventListener("click", (event) => {
    event.stopPropagation();
    deleteChat(chat.id);
  });
  item.appendChild(open);
  item.appendChild(remove);
  return item;
}

function renderChatList() {
  const list = el("chat-list");
  list.textContent = "";
  state.chats
    .slice()
    .reverse()
    .forEach((chat) => list.appendChild(buildChatItem(chat)));
}

function switchChat(id) {
  const chat = state.chats.find((item) => item.id === id);
  if (!chat) {
    return;
  }
  state.currentChatId = chat.id;
  state.dialogId = chat.dialogId || null;
  renderMessages();
  renderChatList();
  saveChats();
}

function deleteChat(id) {
  state.chats = state.chats.filter((chat) => chat.id !== id);
  if (state.currentChatId === id) {
    if (state.chats.length) {
      switchChat(state.chats[state.chats.length - 1].id);
      return;
    }
    createChat();
    el("messages").textContent = "";
    renderChatList();
  } else {
    renderChatList();
  }
  saveChats();
}

function addSources(message, sources) {
  if (!sources || sources.length === 0) {
    return;
  }
  const box = document.createElement("div");
  box.className = "sources";
  sources.forEach((source) => {
    const card = document.createElement("div");
    card.className = "source";
    const title = document.createElement("div");
    title.className = "source-title";
    title.textContent = source.section || source.document;
    const quote = document.createElement("div");
    quote.className = "source-quote";
    quote.textContent = source.quote;
    card.appendChild(title);
    card.appendChild(quote);
    box.appendChild(card);
  });
  message.appendChild(box);
}

function applyChatAnswer(message, data) {
  message.querySelector(".bubble").textContent = data.answer;
  state.dialogId = data.dialog_id || state.dialogId;
  const record = message.__record;
  if (record) {
    record.text = data.answer;
    record.sources = data.sources || [];
  }
  const chat = currentChat();
  if (chat) {
    chat.dialogId = state.dialogId;
    chat.updatedAt = Date.now();
  }
  addSources(message, data.sources);
  saveChats();
  if (data.pending_action) {
    openConfirm(data.pending_action);
  }
}

function mockChat(text) {
  return {
    dialog_id: state.dialogId || "0123456789abcdef0123456789abcdef",
    answer: "Макетный ответ на «" + text + "». Подключите бэкенд, чтобы получать ответ модели.",
    sources: [
      {
        document: "comedy.md",
        page: null,
        section: "Назад в будущее",
        quote: "Пример источника из контракта."
      }
    ],
    pending_action: {
      id: "demo-1",
      description: "Запомнить, что Аня любит комедии?"
    },
    usage: { prompt_tokens: 0, completion_tokens: 0 }
  };
}

async function sendChat() {
  const input = el("chat-input");
  const text = input.value.trim();
  if (!text) {
    return;
  }
  input.value = "";
  addMessage("user", text);
  const answer = addMessage("assistant", "…");
  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, dialog_id: state.dialogId })
    });
    if (!response.ok) {
      throw new Error("status " + response.status);
    }
    applyChatAnswer(answer, await response.json());
  } catch (error) {
    applyChatAnswer(answer, mockChat(text));
  }
}

function newDialog() {
  createChat();
  el("messages").textContent = "";
  addMessage("assistant", "Новый диалог. Опишите, какой фильм нужен.");
}

function openConfirm(action) {
  state.pending = action;
  el("confirm-text").textContent = action.description;
  el("confirm-modal").hidden = false;
}

async function answerConfirm(approved) {
  const action = state.pending;
  el("confirm-modal").hidden = true;
  state.pending = null;
  if (!action) {
    return;
  }
  try {
    const response = await fetch("/api/confirm", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action_id: action.id, approved: approved })
    });
    if (!response.ok) {
      throw new Error("status " + response.status);
    }
    const result = await response.json();
    if (result.status === "done") {
      addMessage("assistant", "Готово, запомнил.");
      loadMemory();
    } else if (result.status === "rejected") {
      addMessage("assistant", "Хорошо, не записываю.");
    } else {
      addMessage("assistant", "Действие уже неактуально.");
    }
  } catch (error) {
    addMessage("assistant", "Не удалось выполнить действие.");
  }
}

function renderPeople() {
  const list = el("people");
  list.textContent = "";
  state.people.forEach((person) => {
    const item = document.createElement("li");
    item.className = "person";
    const avatar = document.createElement("span");
    avatar.className = "avatar";
    avatar.textContent = (person.name || "?").trim().charAt(0).toUpperCase();
    const info = document.createElement("div");
    info.className = "person-info";
    const name = document.createElement("span");
    name.className = "person-name";
    name.textContent = person.name;
    const wishes = document.createElement("span");
    wishes.className = "person-wishes";
    wishes.textContent = person.wishes || "без пожеланий";
    info.appendChild(name);
    info.appendChild(wishes);
    item.appendChild(avatar);
    item.appendChild(info);
    list.appendChild(item);
  });
}

function addPerson() {
  const name = el("person-name").value.trim();
  const wishes = el("person-wishes").value.trim();
  if (!name) {
    return;
  }
  state.people.push({ name: name, wishes: wishes });
  el("person-name").value = "";
  el("person-wishes").value = "";
  renderPeople();
}

function availabilityText(availability) {
  if (!availability) {
    return "";
  }
  if (availability.status === "available") {
    return "Есть в сервисах";
  }
  if (availability.status === "unavailable") {
    return "Нет в доступных сервисах";
  }
  return "Не удалось проверить";
}

function isSafeUrl(url) {
  return typeof url === "string" && (url.startsWith("http://") || url.startsWith("https://"));
}

function levelFromValue(value) {
  if (value < 25) {
    return 0;
  }
  if (value < 50) {
    return 1;
  }
  if (value < 75) {
    return 2;
  }
  return 3;
}

function setActiveIcon(level) {
  document.querySelectorAll(".emoji-btn").forEach((button) => {
    button.classList.toggle("active", Number(button.dataset.level) === level);
  });
}

function onSliderInput() {
  const slider = el("rating-slider");
  const value = Number(slider.value);
  const level = levelFromValue(value);
  const reaction = reactionByLevel(level);
  setActiveIcon(level);

  const bubble = el("slider-bubble");
  bubble.hidden = false;
  bubble.style.setProperty("--rc", reaction.color);
  bubble.style.left = value + "%";
  bubble.textContent = "";
  bubble.appendChild(iconEl(level));
}

function buildRating() {
  const row = el("emoji-row");
  row.textContent = "";
  REACTIONS.forEach((reaction) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "emoji-btn";
    button.dataset.level = reaction.level;
    button.setAttribute("aria-label", reaction.label);
    button.style.setProperty("--rc", reaction.color);
    button.style.setProperty("--rc-soft", reaction.soft);
    button.appendChild(iconEl(reaction.level));
    const label = document.createElement("span");
    label.className = "t";
    label.textContent = reaction.label;
    button.appendChild(label);
    button.addEventListener("click", () => commitRating(reaction.level));
    row.appendChild(button);
  });

  const slider = el("rating-slider");
  slider.addEventListener("input", onSliderInput);
  slider.addEventListener("change", () => {
    commitRating(levelFromValue(Number(slider.value)));
  });
}

function renderCards() {
  const deck = el("deck");
  deck.textContent = "";
  const counter = el("cards-counter");
  const progress = el("cards-progress");
  const rating = el("rating");
  const card = state.cards[state.cardIndex];

  if (!card) {
    counter.textContent = "Готово";
    progress.style.width = "100%";
    rating.hidden = true;
    const empty = document.createElement("p");
    empty.className = "muted center";
    empty.textContent = "Все карточки просмотрены.";
    deck.appendChild(empty);
    return;
  }

  counter.textContent = state.cardIndex + 1 + " / " + state.cards.length;
  progress.style.width = (state.cardIndex / state.cards.length) * 100 + "%";
  rating.hidden = false;

  const article = document.createElement("article");
  article.className = "film-card";

  const inner = document.createElement("div");
  inner.className = "film-card-inner";

  const meta = document.createElement("div");
  meta.className = "film-meta";
  const title = document.createElement("h2");
  title.textContent = card.title;
  const year = document.createElement("span");
  year.className = "film-year";
  year.textContent = card.year;
  meta.appendChild(title);
  meta.appendChild(year);

  const reason = document.createElement("p");
  reason.className = "film-reason";
  reason.textContent = card.reason;

  const availability = document.createElement("div");
  const status = card.availability ? card.availability.status : "unknown";
  availability.className = "film-availability " + status;
  availability.textContent = availabilityText(card.availability);

  inner.appendChild(meta);
  inner.appendChild(reason);
  inner.appendChild(availability);

  if (card.availability && card.availability.services) {
    card.availability.services.forEach((service) => {
      const link = document.createElement("a");
      link.className = "service";
      link.textContent = service.name;
      if (isSafeUrl(service.url)) {
        link.href = service.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
      }
      inner.appendChild(link);
    });
  }

  article.appendChild(inner);
  deck.appendChild(article);

  el("rating-slider").value = 50;
  el("slider-bubble").hidden = true;
  setActiveIcon(-1);
}

function commitRating(level) {
  if (cardBusy) {
    return;
  }
  const card = state.cards[state.cardIndex];
  if (!card) {
    return;
  }
  cardBusy = true;
  state.ratings[card.film_id] = level;

  const article = document.querySelector("#deck .film-card");
  const direction = level >= 2 ? "out-right" : "out-left";
  if (article) {
    article.style.transform = "";
    article.classList.add(direction);
  }
  const delay = article && !reduceMotion ? 240 : 0;
  setTimeout(() => {
    cardBusy = false;
    advanceCard();
  }, delay);
}

function advanceCard() {
  state.cardIndex += 1;
  renderCards();
  if (state.cardIndex >= state.cards.length) {
    renderResult();
    showScreen("result");
    if (state.winner) {
      burstConfetti();
    }
  }
}

function computeWinner() {
  let best = null;
  let bestLevel = -1;
  state.cards.forEach((card) => {
    const level = state.ratings[card.film_id] ?? 0;
    if (level > bestLevel) {
      bestLevel = level;
      best = card;
    }
  });
  return bestLevel > 0 ? best : null;
}

function renderResult() {
  const body = el("result-body");
  body.textContent = "";
  state.winner = computeWinner();

  if (state.winner) {
    const level = state.ratings[state.winner.film_id] ?? 3;
    const reaction = reactionByLevel(level);
    const wrap = document.createElement("div");
    wrap.className = "winner";
    const badge = document.createElement("div");
    badge.className = "winner-emoji";
    badge.style.setProperty("--rc", reaction.color);
    badge.style.setProperty("--rc-soft", reaction.soft);
    badge.appendChild(iconEl(level));
    const title = document.createElement("h2");
    title.textContent = state.winner.title;
    const meta = document.createElement("div");
    meta.className = "muted";
    meta.textContent = state.winner.year;
    const reason = document.createElement("p");
    reason.className = "film-reason";
    reason.textContent = state.winner.reason;
    wrap.appendChild(badge);
    wrap.appendChild(title);
    wrap.appendChild(meta);
    wrap.appendChild(reason);
    body.appendChild(wrap);
    return;
  }

  const empty = document.createElement("p");
  empty.className = "muted center";
  empty.textContent = "Общего фильма нет — попробуйте ещё раз.";
  body.appendChild(empty);
}

function restart() {
  state.cardIndex = 0;
  state.ratings = {};
  state.winner = null;
  renderCards();
  renderResult();
  showScreen("cards");
}

function renderMemory() {
  const list = el("memory-list");
  list.textContent = "";
  state.memory.forEach((record) => {
    const item = document.createElement("li");
    item.className = "memory-item";
    const avatar = document.createElement("span");
    avatar.className = "avatar";
    avatar.textContent = (record.name || "?").trim().charAt(0).toUpperCase();
    const info = document.createElement("div");
    info.className = "memory-info";
    const name = document.createElement("span");
    name.className = "memory-name";
    name.textContent = record.name;
    const text = document.createElement("span");
    text.className = "memory-text";
    text.textContent = record.text;
    info.appendChild(name);
    info.appendChild(text);
    const edit = document.createElement("button");
    edit.className = "ghost";
    edit.type = "button";
    edit.textContent = "Исправить";
    edit.addEventListener("click", () => editMemory(record.id));
    const remove = document.createElement("button");
    remove.className = "ghost danger";
    remove.type = "button";
    remove.textContent = "Удалить";
    remove.addEventListener("click", () => removeMemory(record.id));
    item.appendChild(avatar);
    item.appendChild(info);
    item.appendChild(edit);
    item.appendChild(remove);
    list.appendChild(item);
  });
}

async function loadMemory() {
  try {
    const response = await fetch("/api/memory");
    if (!response.ok) {
      throw new Error("status " + response.status);
    }
    state.memory = await response.json();
  } catch (error) {
    state.memory = [];
  }
  renderMemory();
}

async function editMemory(id) {
  const record = state.memory.find((item) => item.id === id);
  if (!record) {
    return;
  }
  const value = window.prompt("Новый текст", record.text);
  if (value === null) {
    return;
  }
  const text = value.trim();
  if (!text) {
    return;
  }
  try {
    const response = await fetch("/api/memory/" + encodeURIComponent(id), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: text })
    });
    if (!response.ok) {
      throw new Error("status " + response.status);
    }
    const updated = await response.json();
    record.text = updated.text;
  } catch (error) {
    record.text = text;
  }
  renderMemory();
}

async function removeMemory(id) {
  try {
    const response = await fetch("/api/memory/" + encodeURIComponent(id), {
      method: "DELETE"
    });
    if (!response.ok) {
      throw new Error("status " + response.status);
    }
  } catch (error) {
    return;
  }
  state.memory = state.memory.filter((item) => item.id !== id);
  renderMemory();
}

function burstConfetti() {
  if (reduceMotion) {
    return;
  }
  const canvas = el("confetti");
  const ctx = canvas.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const width = window.innerWidth;
  const height = window.innerHeight;
  canvas.width = width * dpr;
  canvas.height = height * dpr;
  canvas.style.width = width + "px";
  canvas.style.height = height + "px";
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  const colors = ["#2563eb", "#3b82f6", "#60a5fa", "#1d4ed8", "#93c5fd"];
  const parts = [];
  for (let i = 0; i < 120; i += 1) {
    parts.push({
      x: width / 2 + (Math.random() - 0.5) * 220,
      y: height * 0.32 + (Math.random() - 0.5) * 60,
      vx: (Math.random() - 0.5) * 9,
      vy: -(Math.random() * 9 + 4),
      size: Math.random() * 8 + 4,
      rot: Math.random() * Math.PI,
      vr: (Math.random() - 0.5) * 0.3,
      color: colors[(Math.random() * colors.length) | 0]
    });
  }

  let frame = 0;
  function tick() {
    ctx.clearRect(0, 0, width, height);
    parts.forEach((p) => {
      p.vy += 0.26;
      p.x += p.vx;
      p.y += p.vy;
      p.rot += p.vr;
      ctx.save();
      ctx.translate(p.x, p.y);
      ctx.rotate(p.rot);
      ctx.fillStyle = p.color;
      ctx.fillRect(-p.size / 2, -p.size / 2, p.size, p.size * 0.6);
      ctx.restore();
    });
    frame += 1;
    if (frame < 150) {
      requestAnimationFrame(tick);
    } else {
      ctx.clearRect(0, 0, width, height);
    }
  }
  tick();
}

function init() {
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => showScreen(tab.dataset.screen));
  });
  el("chat-send").addEventListener("click", sendChat);
  el("chat-input").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      sendChat();
    }
  });
  el("new-dialog").addEventListener("click", newDialog);
  el("person-form").addEventListener("submit", (event) => {
    event.preventDefault();
    addPerson();
  });
  el("restart").addEventListener("click", restart);
  el("confirm-yes").addEventListener("click", () => answerConfirm(true));
  el("confirm-no").addEventListener("click", () => answerConfirm(false));

  buildRating();

  let initialScreen = "chat";
  try {
    const saved = localStorage.getItem(SCREEN_KEY);
    if (screens.includes(saved)) {
      initialScreen = saved;
    }
  } catch (error) {
    void error;
  }
  showScreen(initialScreen);

  renderPeople();
  renderCards();
  renderResult();
  loadMemory();
  if (loadChatsStore()) {
    renderMessages();
    renderChatList();
  } else {
    createChat();
    addMessage("assistant", "Напишите, что за вечер и кто смотрит, — предложу фильмы.");
  }
}

document.addEventListener("DOMContentLoaded", init);
