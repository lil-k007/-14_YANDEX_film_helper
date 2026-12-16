const screens = ["chat", "company", "cards", "result", "memory"];

function makeDialogId() {
  if (window.crypto && typeof window.crypto.randomUUID === "function") {
    return window.crypto.randomUUID().replaceAll("-", "");
  }
  return Array.from(window.crypto.getRandomValues(new Uint8Array(16)), (value) =>
    value.toString(16).padStart(2, "0")
  ).join("");
}

const state = {
  dialogId: makeDialogId(),
  sessionVersion: 0,
  pending: null,
  companies: [],
  companyId: null,
  people: [],
  roundParticipants: [],
  matchInFlight: false,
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

function showError(message = "") {
  const box = el("app-error");
  box.textContent = message;
  box.hidden = !message;
}

function resetSessionView(message, dialogId = makeDialogId()) {
  state.sessionVersion += 1;
  state.dialogId = dialogId;
  state.pending = null;
  state.cards = [];
  state.roundParticipants = [];
  state.matchInFlight = false;
  const matchButton = el("start-match");
  matchButton.disabled = !state.companyId || state.people.length === 0;
  matchButton.textContent = "Подобрать фильмы";
  state.shortlists = [];
  state.cardIndex = 0;
  state.voterIndex = 0;
  state.roundId = null;
  state.excludedFilmIds = [];
  state.rankedCards = [];
  el("messages").textContent = "";
  el("chat-input").value = "";
  el("confirm-modal").hidden = true;
  renderCards();
  renderShortlists();
  renderResult();
  if (message) {
    addMessage("assistant", message);
  }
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
  const requestVersion = state.sessionVersion;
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
    const data = await response.json();
    if (requestVersion === state.sessionVersion) {
      applyChatAnswer(answer, data);
    }
  } catch (error) {
    if (requestVersion === state.sessionVersion) {
      answer.querySelector(".bubble").textContent = "Сервер не ответил. Проверьте соединение и попробуйте ещё раз.";
    }
  }
}

async function startNewSession() {
  const button = el("new-session");
  button.disabled = true;
  showError();
  try {
    const session = await apiJSON("/api/session/new", "POST", {
      dialog_id: state.dialogId,
      round_id: state.roundId
    });
    resetSessionView("Новая сессия. Компания и её участники сохранены.", session.dialog_id);
    showScreen("chat");
  } catch (error) {
    showError("Не удалось начать новую сессию: " + error.message + ". Повторите попытку.");
  } finally {
    button.disabled = false;
  }
}

function openConfirm(action) {
  state.pending = action;
  el("confirm-text").textContent = action.description;
  el("confirm-modal").hidden = false;
}

async function answerConfirm(approved) {
  const requestVersion = state.sessionVersion;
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
    if (requestVersion !== state.sessionVersion) {
      return;
    }
    if (approved) {
      await loadMemory();
    }
    addMessage("assistant", approved ? "Запись сохранена." : "Действие отклонено.");
  } catch (error) {
    if (requestVersion === state.sessionVersion) {
      addMessage("assistant", "Не удалось обработать подтверждение. Попробуйте ещё раз.");
    }
  }
}

function renderPeople() {
  const list = el("people");
  list.textContent = "";
  state.people.forEach((person) => {
    const item = document.createElement("li");
    item.className = "person";
    const details = document.createElement("div");
    details.className = "person-details";
    const name = document.createElement("span");
    name.className = "person-name";
    name.textContent = person.name;
    const wishes = document.createElement("span");
    wishes.className = "person-wishes";
    wishes.textContent = person.wishes;
    details.appendChild(name);
    details.appendChild(wishes);
    const edit = document.createElement("button");
    edit.className = "ghost";
    edit.type = "button";
    edit.textContent = "Изменить";
    edit.addEventListener("click", () => editPerson(person));
    const remove = document.createElement("button");
    remove.className = "ghost danger";
    remove.type = "button";
    remove.textContent = "Удалить";
    remove.addEventListener("click", () => deletePerson(person, remove));
    item.appendChild(details);
    item.appendChild(edit);
    item.appendChild(remove);
    list.appendChild(item);
  });
}

function renderCompany() {
  const select = el("company-select");
  select.textContent = "";
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = state.companies.length ? "Выберите компанию" : "Компаний пока нет";
  placeholder.disabled = state.companies.length > 0;
  select.appendChild(placeholder);
  state.companies.forEach((company) => {
    const option = document.createElement("option");
    option.value = company.company_id;
    option.textContent = company.name;
    select.appendChild(option);
  });
  select.value = state.companyId || "";
  const hasCompany = Boolean(state.companyId);
  el("company-empty-state").hidden = hasCompany;
  el("people-empty-state").hidden = !hasCompany || state.people.length > 0;
  el("rename-company").disabled = !hasCompany;
  el("delete-company").disabled = !hasCompany;
  const rosterFull = state.people.length >= 8;
  el("people-limit").hidden = !hasCompany || !rosterFull;
  el("add-person-toggle").disabled = !hasCompany || rosterFull;
  el("add-person-toggle").title = rosterFull ? "В компании может быть не больше 8 участников" : "";
  el("add-person-toggle").hidden = !hasCompany;
  el("start-match").disabled = !hasCompany || state.people.length === 0;
  if (!hasCompany) {
    el("person-form").hidden = true;
  }
  renderPeople();
}

function saveActiveCompanyId(companyId) {
  try {
    if (companyId) {
      window.localStorage.setItem("film-helper-company-id", companyId);
    } else {
      window.localStorage.removeItem("film-helper-company-id");
    }
  } catch (error) {
    // Сохранение выбора необязательно: компании остаются на сервере.
  }
}

async function loadCompanies(preferredId = null) {
  const companies = await apiJSON("/api/companies");
  let savedId = null;
  try {
    savedId = window.localStorage.getItem("film-helper-company-id");
  } catch (error) {
    savedId = null;
  }
  const wantedId = preferredId || state.companyId || savedId;
  const selected = companies.find((company) => company.company_id === wantedId) || companies[0] || null;
  state.companies = companies;
  state.companyId = selected ? selected.company_id : null;
  state.people = selected ? selected.participants : [];
  saveActiveCompanyId(state.companyId);
  renderCompany();
  return companies;
}

async function switchCompany(companyId) {
  if (!companyId) {
    el("company-select").value = state.companyId || "";
    return;
  }
  if (companyId === state.companyId) {
    return;
  }
  const select = el("company-select");
  select.disabled = true;
  showError();
  try {
    const companies = await apiJSON("/api/companies");
    const nextCompany = companies.find((company) => company.company_id === companyId);
    if (!nextCompany) {
      throw new Error("Компания не найдена");
    }
    const session = await apiJSON("/api/session/new", "POST", {
      dialog_id: state.dialogId,
      round_id: state.roundId
    });
    resetSessionView("Компания переключена. Начните новую сессию.", session.dialog_id);
    el("person-form").hidden = true;
    el("person-name").value = "";
    el("person-wishes").value = "";
    state.companies = companies;
    state.companyId = nextCompany.company_id;
    state.people = nextCompany.participants;
    saveActiveCompanyId(state.companyId);
    renderCompany();
    showScreen("company");
  } catch (error) {
    select.value = state.companyId || "";
    showError("Не удалось переключить компанию: " + error.message + ". Текущая сессия сохранена.");
  } finally {
    select.disabled = false;
  }
}

async function createCompany(event) {
  event.preventDefault();
  const input = el("company-name");
  const name = input.value.trim();
  if (!name) {
    showError("Введите название компании.");
    return;
  }
  const button = event.currentTarget.querySelector("button[type='submit']");
  button.disabled = true;
  try {
    const company = await apiJSON("/api/companies", "POST", { name });
    input.value = "";
    await switchCompany(company.company_id);
  } catch (error) {
    showError("Не удалось создать компанию: " + error.message);
  } finally {
    button.disabled = false;
  }
}

async function renameCompany() {
  const company = state.companies.find((item) => item.company_id === state.companyId);
  if (!company) {
    return;
  }
  const name = window.prompt("Название компании", company.name);
  if (name === null) {
    return;
  }
  try {
    await apiJSON("/api/companies/" + encodeURIComponent(company.company_id), "PATCH", {
      name: name.trim()
    });
    await loadCompanies(company.company_id);
    showError();
  } catch (error) {
    showError("Не удалось переименовать компанию: " + error.message);
  }
}

async function deleteCompany() {
  const company = state.companies.find((item) => item.company_id === state.companyId);
  if (!company || state.matchInFlight) {
    return;
  }
  if (!window.confirm(`Удалить компанию «${company.name}» и всех её участников? Текущая сессия будет сброшена.`)) {
    return;
  }
  const button = el("delete-company");
  button.disabled = true;
  showError();
  try {
    const session = await apiJSON("/api/session/new", "POST", {
      dialog_id: state.dialogId,
      round_id: state.roundId
    });
    resetSessionView("Сессия завершена.", session.dialog_id);
    await apiJSON("/api/companies/" + encodeURIComponent(company.company_id), "DELETE");
    state.companies = state.companies.filter((item) => item.company_id !== company.company_id);
    const next = state.companies[0] || null;
    state.companyId = next ? next.company_id : null;
    state.people = next ? next.participants : [];
    saveActiveCompanyId(state.companyId);
    renderCompany();
    showScreen("company");
  } catch (error) {
    showError("Не удалось удалить компанию: " + error.message);
  } finally {
    button.disabled = !state.companyId;
  }
}

async function addPerson(event) {
  event.preventDefault();
  if (state.roundId) {
    showError("Начните новую сессию перед изменением состава участников.");
    return;
  }
  const name = el("person-name").value.trim();
  const wishes = el("person-wishes").value.trim();
  if (!state.companyId || !name || !wishes) {
    showError("Укажите имя участника и его предпочтения.");
    return;
  }
  const button = event.currentTarget.querySelector("button[type='submit']");
  button.disabled = true;
  try {
    await apiJSON(
      "/api/companies/" + encodeURIComponent(state.companyId) + "/participants",
      "POST",
      { name, wishes }
    );
    el("person-name").value = "";
    el("person-wishes").value = "";
    el("person-form").hidden = true;
    await loadCompanies(state.companyId);
    showError();
  } catch (error) {
    showError("Не удалось добавить участника: " + error.message);
  } finally {
    button.disabled = false;
  }
}

async function editPerson(person) {
  if (state.roundId) {
    showError("Начните новую сессию перед изменением состава участников.");
    return;
  }
  const name = window.prompt("Имя участника", person.name);
  if (name === null) {
    return;
  }
  const wishes = window.prompt("Предпочтения в кино", person.wishes);
  if (wishes === null) {
    return;
  }
  try {
    await apiJSON(
      "/api/companies/" + encodeURIComponent(state.companyId) +
        "/participants/" + encodeURIComponent(person.participant_id),
      "PATCH",
      { name: name.trim(), wishes: wishes.trim() }
    );
    await loadCompanies(state.companyId);
    showError();
  } catch (error) {
    showError("Не удалось изменить профиль участника: " + error.message);
  }
}

async function deletePerson(person, button) {
  if (state.roundId) {
    showError("Начните новую сессию перед изменением состава участников.");
    return;
  }
  const confirmed = window.confirm(
    `Удалить участника «${person.name}» и его предпочтения из этой компании?`
  );
  if (!confirmed) {
    return;
  }
  button.disabled = true;
  try {
    await apiJSON(
      "/api/companies/" + encodeURIComponent(state.companyId) +
        "/participants/" + encodeURIComponent(person.participant_id),
      "DELETE"
    );
    await loadCompanies(state.companyId);
    showError();
  } catch (error) {
    showError("Не удалось удалить участника: " + error.message);
  } finally {
    button.disabled = false;
  }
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
  if (!state.companyId) {
    showError("Сначала создайте или выберите компанию.");
    showScreen("company");
    return;
  }
  if (!state.people.length) {
    showError("Добавьте хотя бы одного участника в выбранную компанию.");
    showScreen("company");
    return;
  }
  if (state.matchInFlight || (state.roundId && state.rankedCards.length === 0)) {
    showError("Сначала завершите текущую оценку или начните новую сессию.");
    return;
  }
  const button = el("start-match");
  const requestVersion = state.sessionVersion;
  const requestCompanyId = state.companyId;
  state.matchInFlight = true;
  button.disabled = true;
  button.textContent = "Подбираю…";
  const restartButton = el("restart");
  restartButton.disabled = true;
  restartButton.textContent = "Подбираем другие варианты…";
  el("match-progress").hidden = false;
  el("result-progress").hidden = false;
  try {
    const data = await apiJSON("/api/group/match", "POST", {
      company_id: requestCompanyId,
      dialog_id: state.dialogId,
      excluded_film_ids: excludedFilmIds
    });
    if (requestVersion !== state.sessionVersion || requestCompanyId !== state.companyId) {
      return;
    }
    state.roundId = data.round_id;
    state.cards = data.cards || [];
    state.shortlists = data.picks || [];
    state.roundParticipants = state.shortlists.map(({ name, wishes }) => ({ name, wishes }));
    state.cardIndex = 0;
    state.voterIndex = 0;
    state.excludedFilmIds = data.excluded_film_ids || excludedFilmIds;
    state.rankedCards = [];
    renderShortlists();
    renderCards();
    if (!state.cards.length) {
      renderResult("Новых вариантов не найдено. Начните новую сессию или измените пожелания.");
      showScreen("result");
      return;
    }
    showScreen("cards");
  } catch (error) {
    if (requestVersion === state.sessionVersion) {
      showError("Не удалось подобрать фильмы: " + error.message);
    }
  } finally {
    if (requestVersion === state.sessionVersion) {
      state.matchInFlight = false;
      button.disabled = false;
      button.textContent = "Подобрать фильмы";
      restartButton.disabled = false;
      restartButton.textContent = "Найти другие варианты";
      el("match-progress").hidden = true;
      el("result-progress").hidden = true;
    }
  }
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
    el("rating-actions").hidden = true;
    el("voter-label").textContent = "";
    counter.textContent = "Карточки закончились";
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "Все карточки просмотрены.";
    deck.appendChild(empty);
    return;
  }
  el("rating-actions").hidden = false;
  counter.textContent = state.cardIndex + 1 + " из " + state.cards.length;
  const voter = state.roundParticipants[state.voterIndex];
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
  article.appendChild(title);
  article.appendChild(year);
  article.appendChild(reason);
  if (card.availability && card.availability.status === "available") {
    (card.availability.services || []).forEach((service) => {
      if (!isSafeUrl(service.url)) return;
      const link = document.createElement("a");
      link.className = "service";
      link.textContent = "Смотреть: " + service.name;
      link.href = service.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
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
  const requestVersion = state.sessionVersion;
  const card = state.cards[state.cardIndex];
  const voter = state.roundParticipants[state.voterIndex];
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
    if (requestVersion !== state.sessionVersion) {
      return;
    }
    state.excludedFilmIds = result.excluded_film_ids || state.excludedFilmIds;
    if (result.status === "ranked") {
      state.rankedCards = result.ranked_cards || [];
      renderResult();
      showScreen("result");
      return;
    }
    state.cardIndex += 1;
    if (state.cardIndex >= state.cards.length) {
      if (state.voterIndex + 1 < state.roundParticipants.length) {
        state.voterIndex += 1;
        state.cardIndex = 0;
        window.alert("Передайте устройство участнику " + state.roundParticipants[state.voterIndex].name + ".");
      }
    }
    renderCards();
  } catch (error) {
    if (requestVersion === state.sessionVersion) {
      addMessage("assistant", "Оценка не сохранена: " + error.message);
    }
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
  if (!state.memory.length) {
    const empty = document.createElement("li");
    empty.className = "muted";
    empty.textContent = "В памяти пока нет сохранённых предпочтений.";
    list.appendChild(empty);
  }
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
    const details = document.createElement("div");
    details.className = "memory-details";
    details.appendChild(name);
    details.appendChild(text);
    const actions = document.createElement("div");
    actions.className = "memory-actions";
    actions.appendChild(edit);
    actions.appendChild(remove);
    item.appendChild(details);
    item.appendChild(actions);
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

async function init() {
  const resultProgress = el("match-progress").cloneNode(true);
  resultProgress.id = "result-progress";
  resultProgress.querySelector("linearGradient").id = "result-gear-color";
  resultProgress.querySelector("path").setAttribute("fill", "url(#result-gear-color)");
  el("restart").after(resultProgress);
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      showScreen(tab.dataset.screen);
      if (tab.dataset.screen === "company") {
        loadCompanies().catch((error) => showError("Не удалось загрузить компании: " + error.message));
      }
    });
  });
  el("chat-send").addEventListener("click", sendChat);
  el("chat-input").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      sendChat();
    }
  });
  el("new-session").addEventListener("click", startNewSession);
  el("company-select").addEventListener("change", (event) => {
    switchCompany(event.currentTarget.value);
  });
  el("company-form").addEventListener("submit", createCompany);
  el("rename-company").addEventListener("click", renameCompany);
  el("delete-company").addEventListener("click", deleteCompany);
  el("add-person-toggle").addEventListener("click", () => {
    const form = el("person-form");
    form.hidden = !form.hidden;
    if (!form.hidden) {
      el("person-name").focus();
    }
  });
  el("person-form").addEventListener("submit", addPerson);
  el("start-match").addEventListener("click", () => startMatch([]));
  document.querySelectorAll(".rating-button").forEach((button) => {
    button.addEventListener("click", () => rateCard(Number(button.dataset.rating)));
  });
  el("restart").addEventListener("click", restart);
  el("confirm-yes").addEventListener("click", () => answerConfirm(true));
  el("confirm-no").addEventListener("click", () => answerConfirm(false));
  renderCards();
  renderResult();
  renderMemory();
  addMessage("assistant", "Привет! Опишите, какой фильм нужен, и я помогу выбрать.");
  try {
    await loadCompanies();
    showScreen(state.companyId ? "chat" : "company");
  } catch (error) {
    showError("Не удалось загрузить компании: " + error.message);
    showScreen("company");
  }
  await loadMemory();
}

document.addEventListener("DOMContentLoaded", init);
