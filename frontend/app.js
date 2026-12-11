const screens = ["chat", "company", "cards", "result", "memory"];

const state = {
  dialogId: null,
  pending: null,
  people: [
    { name: "Аня", wishes: "лёгкая комедия" },
    { name: "Боря", wishes: "фантастика не длиннее двух часов" }
  ],
  cards: [],
  shortlists: [],
  cardIndex: 0,
  voterIndex: 0,
  roundId: null,
  excludedFilmIds: [],
  rankedCards: [],
  memory: []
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
    answer.querySelector(".bubble").textContent = "Сервер не ответил. Проверьте соединение и попробуйте ещё раз.";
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
    const response = await fetch("/api/confirm", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action_id: action.id, approved: approved })
    });
    if (!response.ok) {
      throw new Error("status " + response.status);
    }
    if (approved) {
      await loadMemory();
    }
    addMessage("assistant", approved ? "Запись сохранена." : "Действие отклонено.");
  } catch (error) {
    addMessage("assistant", "Не удалось обработать подтверждение. Попробуйте ещё раз.");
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

async function apiJSON(url, method = "GET", body = null) {
  const options = { method, headers: { "Content-Type": "application/json" } };
  if (body !== null) {
    options.body = JSON.stringify(body);
  }
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.detail || ("status " + response.status));
  }
  return data;
}

async function startMatch(excludedFilmIds = []) {
  if (!state.people.length) {
    addMessage("assistant", "Сначала добавьте участников компании.");
    return;
  }
  const button = el("start-match");
  button.disabled = true;
  button.textContent = "Подбираю…";
  try {
    const data = await apiJSON("/api/group/match", "POST", {
      dialog_id: state.dialogId,
      participants: state.people,
      excluded_film_ids: excludedFilmIds
    });
    state.roundId = data.round_id;
    state.cards = data.cards || [];
    state.shortlists = data.picks || [];
    state.cardIndex = 0;
    state.voterIndex = 0;
    state.excludedFilmIds = data.excluded_film_ids || excludedFilmIds;
    state.rankedCards = [];
    if (!state.cards.length) {
      renderResult("Общий список фильмов не собрался. Измените пожелания и попробуйте ещё раз.");
      showScreen("result");
      return;
    }
    renderShortlists();
    renderCards();
    showScreen("cards");
  } catch (error) {
    addMessage("assistant", "Не удалось подобрать фильмы: " + error.message);
  } finally {
    button.disabled = false;
    button.textContent = "Подобрать фильмы";
  }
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
  const voter = state.people[state.voterIndex];
  el("voter-label").textContent = voter ? "Голосует: " + voter.name : "";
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

function renderShortlists() {
  const container = el("shortlists");
  container.textContent = "";
  state.shortlists.forEach((pick) => {
    const section = document.createElement("section");
    section.className = "shortlist-person";
    const heading = document.createElement("h3");
    heading.textContent = pick.name;
    section.appendChild(heading);
    const list = document.createElement("ol");
    (pick.candidates || []).forEach((candidate) => {
      const item = document.createElement("li");
      const title = document.createElement("strong");
      title.textContent = candidate.title + (candidate.year ? " (" + candidate.year + ")" : "");
      const reason = document.createElement("p");
      reason.textContent = candidate.reason || "";
      item.appendChild(title);
      item.appendChild(reason);
      list.appendChild(item);
    });
    if (!list.children.length) {
      const item = document.createElement("li");
      item.textContent = "Подходящие варианты не найдены.";
      list.appendChild(item);
    }
    section.appendChild(list);
    container.appendChild(section);
  });
}

async function rateCard(rating) {
  const card = state.cards[state.cardIndex];
  const voter = state.people[state.voterIndex];
  if (!card || !voter || !state.roundId) {
    return;
  }
  const buttons = [...document.querySelectorAll(".rating-button")];
  buttons.forEach((button) => { button.disabled = true; });
  try {
    const result = await apiJSON("/api/group/rate", "POST", {
      round_id: state.roundId,
      name: voter.name,
      film_id: card.film_id,
      rating
    });
    state.excludedFilmIds = result.excluded_film_ids || state.excludedFilmIds;
    if (result.status === "ranked") {
      state.rankedCards = result.ranked_cards || [];
      renderResult();
      showScreen("result");
      return;
    }
    state.cardIndex += 1;
    if (state.cardIndex >= state.cards.length) {
      if (state.voterIndex + 1 < state.people.length) {
        state.voterIndex += 1;
        state.cardIndex = 0;
        window.alert("Передайте устройство участнику " + state.people[state.voterIndex].name + ".");
      }
    }
    renderCards();
  } catch (error) {
    addMessage("assistant", "Оценка не сохранена: " + error.message);
  } finally {
    buttons.forEach((button) => { button.disabled = false; });
  }
}

function renderResult(message = "") {
  const body = el("result-body");
  body.textContent = "";
  const restartButton = el("restart");
  restartButton.hidden = !state.rankedCards.length;
  if (state.rankedCards.length) {
    const intro = document.createElement("p");
    intro.className = "muted";
    intro.textContent = "Все варианты остаются в рейтинге, даже если кому-то фильм не понравился.";
    body.appendChild(intro);
    const list = document.createElement("ol");
    list.className = "ranked-list";
    state.rankedCards.forEach((card) => {
      const item = document.createElement("li");
      const heading = document.createElement("h2");
      heading.textContent = card.title + (card.year ? " (" + card.year + ")" : "");
      const score = document.createElement("div");
      score.className = "ranked-score";
      score.textContent = "Средняя оценка: " + card.average_rating + "/4 · " +
        [1, 2, 3, 4].map((value) => value + ": " + (card.rating_counts?.[value] || 0)).join(" · ");
      const reason = document.createElement("p");
      reason.textContent = card.reason || "";
      item.appendChild(heading);
      item.appendChild(score);
      item.appendChild(reason);
      list.appendChild(item);
    });
    body.appendChild(list);
    return;
  }
  const empty = document.createElement("p");
  empty.className = "muted";
  empty.textContent = message || "Фильм не выбран.";
  body.appendChild(empty);
}

function restart() {
  startMatch(state.excludedFilmIds);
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

async function loadMemory() {
  try {
    state.memory = await apiJSON("/api/memory");
    renderMemory();
  } catch (error) {
    addMessage("assistant", "Не удалось загрузить память: " + error.message);
  }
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
  try {
    await apiJSON("/api/memory/" + encodeURIComponent(id), "PUT", { text: value.trim() });
    await loadMemory();
  } catch (error) {
    window.alert("Не удалось изменить запись: " + error.message);
  }
}

async function removeMemory(id) {
  try {
    await apiJSON("/api/memory/" + encodeURIComponent(id), "DELETE");
    await loadMemory();
  } catch (error) {
    window.alert("Не удалось удалить запись: " + error.message);
  }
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
  el("start-match").addEventListener("click", () => startMatch([]));
  document.querySelectorAll(".rating-button").forEach((button) => {
    button.addEventListener("click", () => rateCard(Number(button.dataset.rating)));
  });
  el("restart").addEventListener("click", restart);
  el("confirm-yes").addEventListener("click", () => answerConfirm(true));
  el("confirm-no").addEventListener("click", () => answerConfirm(false));
  showScreen("chat");
  renderPeople();
  renderCards();
  renderResult();
  renderMemory();
  addMessage("assistant", "Привет! Опишите, какой фильм нужен, и я помогу выбрать.");
  loadMemory();
}

document.addEventListener("DOMContentLoaded", init);
