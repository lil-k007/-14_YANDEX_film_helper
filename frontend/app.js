const screens = ["chat", "company", "cards", "result", "memory"];

const state = {
  dialogId: null,
  pending: null,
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
  winner: null,
  memory: [
    { id: "a1", name: "Аня", text: "любит комедии" },
    { id: "b2", name: "Боря", text: "не любит фильмы длиннее двух часов" }
  ]
};

const el = (id) => document.getElementById(id);

function showScreen(name) {
  screens.forEach((screen) => {
    el("screen-" + screen).hidden = screen !== name;
  });
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.screen === name);
  });
}

function addMessage(role, text) {
  const item = document.createElement("article");
  item.className = "message " + role;
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  bubble.textContent = text;
  item.appendChild(bubble);
  el("messages").appendChild(item);
  el("messages").scrollTop = el("messages").scrollHeight;
  return item;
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
  addSources(message, data.sources);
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
  state.dialogId = null;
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
    await fetch("/api/confirm", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action_id: action.id, approved: approved })
    });
  } catch (error) {
    addMessage("assistant", approved ? "Действие подтверждено (макет)." : "Действие отклонено (макет).");
  }
}

function renderPeople() {
  const list = el("people");
  list.textContent = "";
  state.people.forEach((person) => {
    const item = document.createElement("li");
    item.className = "person";
    const name = document.createElement("span");
    name.className = "person-name";
    name.textContent = person.name;
    const wishes = document.createElement("span");
    wishes.className = "person-wishes";
    wishes.textContent = person.wishes;
    item.appendChild(name);
    item.appendChild(wishes);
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

function renderCards() {
  const deck = el("deck");
  deck.textContent = "";
  const counter = el("cards-counter");
  const card = state.cards[state.cardIndex];
  if (!card) {
    counter.textContent = "Карточки закончились";
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "Все карточки просмотрены.";
    deck.appendChild(empty);
    return;
  }
  counter.textContent = state.cardIndex + 1 + " из " + state.cards.length;
  const article = document.createElement("article");
  article.className = "film-card";
  const title = document.createElement("h2");
  title.textContent = card.title;
  const year = document.createElement("div");
  year.className = "film-year";
  year.textContent = card.year;
  const reason = document.createElement("p");
  reason.className = "film-reason";
  reason.textContent = card.reason;
  const availability = document.createElement("div");
  availability.className = "film-availability";
  availability.textContent = availabilityText(card.availability);
  article.appendChild(title);
  article.appendChild(year);
  article.appendChild(reason);
  article.appendChild(availability);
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
      article.appendChild(link);
    });
  }
  deck.appendChild(article);
}

function voteCard(liked) {
  const card = state.cards[state.cardIndex];
  if (!card) {
    return;
  }
  if (liked) {
    state.winner = card;
  }
  state.cardIndex += 1;
  renderCards();
  if (state.cardIndex >= state.cards.length) {
    renderResult();
    showScreen("result");
  }
}

function renderResult() {
  const body = el("result-body");
  body.textContent = "";
  if (state.winner) {
    const title = document.createElement("h2");
    title.textContent = state.winner.title;
    const meta = document.createElement("div");
    meta.className = "muted";
    meta.textContent = state.winner.year;
    const reason = document.createElement("p");
    reason.textContent = state.winner.reason;
    body.appendChild(title);
    body.appendChild(meta);
    body.appendChild(reason);
    return;
  }
  const empty = document.createElement("p");
  empty.className = "muted";
  empty.textContent = "Фильм не выбран.";
  body.appendChild(empty);
}

function restart() {
  state.cardIndex = 0;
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
    const name = document.createElement("span");
    name.className = "memory-name";
    name.textContent = record.name;
    const text = document.createElement("span");
    text.className = "memory-text";
    text.textContent = record.text;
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
    item.appendChild(name);
    item.appendChild(text);
    item.appendChild(edit);
    item.appendChild(remove);
    list.appendChild(item);
  });
}

function editMemory(id) {
  const record = state.memory.find((item) => item.id === id);
  if (!record) {
    return;
  }
  const value = window.prompt("Новый текст", record.text);
  if (value === null) {
    return;
  }
  record.text = value.trim();
  renderMemory();
}

function removeMemory(id) {
  state.memory = state.memory.filter((item) => item.id !== id);
  renderMemory();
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
  el("card-yes").addEventListener("click", () => voteCard(true));
  el("card-no").addEventListener("click", () => voteCard(false));
  el("restart").addEventListener("click", restart);
  el("confirm-yes").addEventListener("click", () => answerConfirm(true));
  el("confirm-no").addEventListener("click", () => answerConfirm(false));
  showScreen("chat");
  renderPeople();
  renderCards();
  renderResult();
  renderMemory();
  addMessage("assistant", "Привет! Опишите, какой фильм нужен, и я помогу выбрать.");
}

document.addEventListener("DOMContentLoaded", init);
