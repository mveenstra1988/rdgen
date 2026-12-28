const state = {
  chatId: null,
  busy: false,
  attachments: [],
  task: null,
  pending: null,
  talking: false,
  projectId: "",
  editorOriginal: "",
};

const els = {
  login: document.getElementById("login"),
  thread: document.getElementById("thread"),
  list: document.getElementById("chat-list"),
  title: document.getElementById("view-title"),
  status: document.getElementById("status-line"),
  input: document.getElementById("input"),
  pick: document.getElementById("model-pick"),
  rail: document.querySelector(".rail"),
  settings: document.getElementById("settings"),
};

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (res.status === 401) {
    els.login.hidden = false;
    let detail = "Pincode nodig.";
    try {
      const data = await res.json();
      detail = data.detail || data.error || detail;
    } catch (_) {}
    throw new Error(detail);
  }
  if (!res.ok) {
    let detail = "Er ging iets mis.";
    try {
      const data = await res.json();
      detail = data.detail || data.error || detail;
    } catch (_) {}
    throw new Error(detail);
  }
  if (res.status === 204) return null;
  return res.json();
}

function renderMarkdown(text) {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function showEmpty() {
  els.thread.innerHTML = `<div class="empty"><h2>Waar wil je aan werken?</h2><div class="start-choices"><button type="button" data-start="vraag">Vragen</button><button type="button" data-start="site">Website bouwen</button><button type="button" data-start="storing">Storing oppakken</button><button type="button" data-start="dag">Dagstart</button></div><div id="day-start" class="hint"></div></div>`;
  bindStartChoices();
}

function bindStartChoices() {
  els.thread.querySelectorAll("[data-start]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const kind = btn.dataset.start;
      if (kind === "site") {
        showView("editor");
        return;
      }
      if (kind === "storing") {
        document.getElementById("customer-work").checked = false;
        state.task = "storing";
        els.input.placeholder = "Wat is de storing?";
      }
      if (kind === "dag") showDayStart();
      els.input.focus();
    });
  });
}

function addMessage(msg) {
  const empty = els.thread.querySelector(".empty");
  if (empty) empty.remove();
  const wrap = document.createElement("article");
  wrap.className = `msg ${msg.role}`;
  wrap.dataset.id = msg.id || "";
  const route = msg.route
    ? `<p class="route">${msg.route.reason || ""} ${msg.route.model_label ? "· " + msg.route.model_label : ""}${msg.route.review ? " · " + msg.route.review : ""}</p>`
    : "";
  wrap.innerHTML = `${route}<details class="steps-fold"><summary>Stappen</summary><ol class="steps"></ol></details><div class="bubble">${renderMarkdown(msg.content || "")}</div>`;
  const steps = msg.steps || msg.route?.steps || [];
  for (const step of steps) addStep(wrap, step);
  foldSteps(wrap, Boolean(msg.content));
  if (msg.customer_text) {
    const split = document.createElement("div");
    split.className = "card";
    split.innerHTML = `<strong>Klanttekst</strong><p></p><strong>Intern</strong><p></p>`;
    split.querySelectorAll("p")[0].textContent = msg.customer_text;
    split.querySelectorAll("p")[1].textContent = msg.internal_text || "Geen interne tekst.";
    wrap.appendChild(split);
  }
  if (msg.choices && !msg.chosen) renderChoice(wrap, msg);
  if (msg.delivery) renderDelivery(wrap, msg.delivery);
  const imageHit = String(msg.content || "").match(/\/api\/images\/[A-Za-z0-9._-]+/);
  if (imageHit) {
    const img = document.createElement("img");
    img.src = imageHit[0];
    img.alt = "Beeld uit deze chat";
    img.className = "chat-image";
    wrap.appendChild(img);
  }
  if (msg.role === "user" && msg.id) {
    const edit = document.createElement("button");
    edit.type = "button";
    edit.className = "ghost";
    edit.textContent = "Bewerken";
    edit.addEventListener("click", () => editMessage(msg.id, msg.content || ""));
    wrap.appendChild(edit);
  }
  if (msg.role === "assistant" && msg.id) {
    const vote = document.createElement("div");
    vote.className = "row";
    for (const [label, value] of [["Goed", "up"], ["Niet goed", "down"]]) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ghost";
      btn.textContent = msg.vote === value ? label + " ✓" : label;
      btn.addEventListener("click", async () => {
        await api(`/api/chats/${state.chatId}/feedback`, {
          method: "POST",
          body: JSON.stringify({ message_id: msg.id, vote: value }),
        });
        btn.textContent = label + " ✓";
        if (value === "down") {
          const why = window.prompt("Wat moet anders?");
          if (why && why.trim()) {
            await api("/api/adapt", {
              method: "POST",
              body: JSON.stringify({
                text: ((await api("/api/adapt")).text || "").trim() + "\n- " + why.trim(),
              }),
            });
          }
        }
      });
      vote.appendChild(btn);
    }
    wrap.appendChild(vote);
  }
  linkFiles(wrap, msg.content || "");
  els.thread.appendChild(wrap);
  els.thread.scrollTop = els.thread.scrollHeight;
  return wrap;
}

function linkFiles(wrap, text) {
  const hits = [...String(text || "").matchAll(/(?:@)?([\w./-]+\.(?:html|css|js|md|json|py|txt))/g)];
  const names = [...new Set(hits.map((item) => item[1]))].slice(0, 4);
  if (!names.length) return;
  const row = document.createElement("div");
  row.className = "file-links";
  for (const name of names) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ghost";
    btn.textContent = "Open " + name;
    btn.addEventListener("click", async () => {
      showView("editor");
      await openEditorFile(name);
    });
    row.appendChild(btn);
  }
  wrap.appendChild(row);
}

function showArtifact(text) {
  const box = document.getElementById("artifact");
  const match = (text || "").match(/```[a-zA-Z0-9_-]*\n([\s\S]*?)```/);
  if (!match) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  document.getElementById("artifact-body").textContent = match[1].trim();
}

function foldSteps(wrap, done) {
  const fold = wrap.querySelector(".steps-fold");
  const list = wrap.querySelector(".steps");
  if (!fold || !list) return;
  const count = list.children.length;
  const summary = fold.querySelector("summary");
  if (!count) {
    fold.hidden = true;
    return;
  }
  fold.hidden = false;
  summary.textContent = done ? `${count} stappen, klaar` : `${count} stappen`;
  fold.open = !done;
}

function addStep(wrap, text) {
  const list = wrap.querySelector(".steps");
  if (!list || !text) return;
  const item = document.createElement("li");
  item.textContent = text;
  list.appendChild(item);
  foldSteps(wrap, false);
}

async function refreshChats() {
  const query = document.getElementById("chat-search").value.trim();
  const project = state.projectId || "";
  const params = new URLSearchParams();
  if (query) params.set("q", query);
  if (project) params.set("project", project);
  const data = await api("/api/chats" + (params.toString() ? "?" + params.toString() : ""));
  els.list.innerHTML = "";
  const chats = data.chats || [];
  const addChat = (chat, parent) => {
    const row = document.createElement("div");
    row.className = "chat-row";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = chat.title || "Nieuwe chat";
    btn.className = chat.id === state.chatId ? "active" : "";
    btn.addEventListener("click", () => openChat(chat.id));
    const pin = document.createElement("button");
    pin.type = "button";
    pin.className = "ghost pin";
    pin.textContent = chat.pinned ? "Los" : "Vast";
    pin.title = chat.pinned ? "Losmaken" : "Vastzetten";
    pin.addEventListener("click", async (event) => {
      event.stopPropagation();
      await api(`/api/chats/${chat.id}`, { method: "PATCH", body: JSON.stringify({ pinned: !chat.pinned }) });
      await refreshChats();
    });
    row.appendChild(btn);
    row.appendChild(pin);
    row.draggable = true;
    row.addEventListener("dragstart", (event) => {
      event.dataTransfer.setData("text/chat", chat.id);
    });
    parent.appendChild(row);
  };
  const plain = chats.filter((item) => item.role !== "leider" && item.role !== "sub");
  const pinned = plain.filter((item) => item.pinned);
  if (pinned.length) {
    const label = document.createElement("p");
    label.className = "chat-label";
    label.textContent = "Vastgezet";
    els.list.appendChild(label);
    for (const chat of pinned) addChat(chat, els.list);
  }
  for (const chat of plain.filter((item) => !item.pinned)) addChat(chat, els.list);
  const projects = (await api("/api/projects")).projects || [];
  for (const project of projects) {
    const team = chats.filter((item) => item.project_id === project.id && (item.role === "leider" || item.role === "sub"));
    if (!team.length && project.source && project.id !== state.projectId) continue;
    const fold = document.createElement("details");
    fold.className = "chat-group" + (project.customer ? " customer" : "");
    fold.dataset.project = project.id;
    const summary = document.createElement("summary");
    summary.textContent = project.customer ? project.name + " · klant" : project.name;
    fold.appendChild(summary);
    for (const chat of team) addChat(chat, fold);
    fold.addEventListener("dragover", (event) => event.preventDefault());
    fold.addEventListener("drop", async (event) => {
      event.preventDefault();
      const id = event.dataTransfer.getData("text/chat");
      if (!id) return;
      await api(`/api/chats/${id}`, { method: "PATCH", body: JSON.stringify({ project_id: project.id }) });
      await refreshChats();
    });
    els.list.appendChild(fold);
  }
}

async function refreshProjects() {
  const data = await api("/api/projects");
  const pick = document.getElementById("project-pick");
  let current = state.projectId || "";
  if (current && !(data.projects || []).some((item) => item.id === current)) {
    state.projectId = "";
    current = "";
  }
  pick.innerHTML = `<option value="">Geen project</option>`;
  for (const project of data.projects || []) {
    const opt = document.createElement("option");
    opt.value = project.id;
    opt.textContent = project.customer ? project.name + " · klant" : project.name;
    pick.appendChild(opt);
  }
  pick.value = current;
  const chosen = (data.projects || []).find((item) => item.id === current);
  const card = document.getElementById("project-card");
  card.hidden = !chosen;
  const empty = document.getElementById("project-empty");
  if (empty) empty.hidden = Boolean(chosen);
  if (chosen) card.open = true;
  if (chosen) {
    document.getElementById("project-name").value = chosen.name || "";
    document.getElementById("project-instructions").value = chosen.instructions || "";
    document.getElementById("project-memory").value = chosen.memory_mode || "default";
    document.getElementById("project-customer").checked = Boolean(chosen.customer);
    document.getElementById("project-files").textContent = (chosen.files || []).map((item) => item.name).join(", ");
    const dossier = chosen.dossier || {};
    document.getElementById("project-dossier-goal").value = dossier.goal || chosen.goal || "";
    document.getElementById("project-decisions").value = (dossier.decisions || []).join("\n");
    document.getElementById("project-open").value = (dossier.open || []).join("\n");
    document.getElementById("project-promised").value = (dossier.promised || []).join("\n");
  }
  document.querySelector(".rail-label").classList.toggle("customer", Boolean(chosen && chosen.customer));
  const carry = document.getElementById("project-carry");
  if (carry) {
    carry.textContent = chosen
      ? "Nieuw gesprek krijgt: " + [chosen.name, chosen.instructions ? "instructies" : "", (chosen.files || []).length ? "bestanden" : "", chosen.customer ? "klant" : ""].filter(Boolean).join(", ")
      : "Geen project. Een nieuw gesprek krijgt alleen de vaste instructies.";
  }
}

async function openChat(id) {
  const chat = await api(`/api/chats/${id}`);
  state.chatId = chat.id;
  state.projectId = chat.project_id || "";
  document.getElementById("project-pick").value = state.projectId;
  if (chat.style) document.getElementById("style-pick").value = chat.style;
  if (chat.permission) document.getElementById("permission-pick").value = chat.permission;
  document.getElementById("thinking-on").checked = Boolean(chat.thinking);
  if (chat.work_mode) document.getElementById("work-mode").value = chat.work_mode;
  document.getElementById("chat-rules").value = chat.rules || "";
  document.getElementById("resume-chat").hidden = !chat.resume;
  els.title.textContent = chat.title || "Nieuwe chat";
  document.getElementById("made-image").hidden = true;
  document.getElementById("live-changes").hidden = true;
  await refreshContext();
  els.thread.innerHTML = "";
  if (!chat.messages.length) showEmpty();
  for (const msg of chat.messages) addMessage(msg);
  els.rail.classList.remove("open");
  await refreshProjects();
  await refreshContext();
  await refreshChats();
}

async function ensureChat() {
  if (state.chatId) return state.chatId;
  const chat = await api("/api/chats", {
    method: "POST",
    body: JSON.stringify({
      project_id: state.projectId || "",
      style: document.getElementById("style-pick").value,
      incognito: document.getElementById("incognito-on").checked,
    }),
  });
  state.chatId = chat.id;
  return chat.id;
}

async function refreshStatus() {
  const data = await api("/api/status");
  const bits = [];
  bits.push(data.lmstudio.online ? `LM Studio: ${data.lmstudio.models.length} model` : "LM Studio uit");
  const cli = data.cli || {};
  state.cli = cli;
  state.models = data.models || [];
  for (const name of ["claude", "codex", "cursor", "grok"]) {
    if (cli[name]?.available) bits.push(name === "codex" ? "ChatGPT aan" : `${name} aan`);
  }
  try {
    const settings = await api("/api/settings");
    const bouw = await api("/api/bouw");
    const projectName = document.getElementById("project-pick").selectedOptions[0]?.textContent || "Geen project";
    bits.push(projectName);
    if (settings.workspace) bits.push(settings.workspace.split("/").filter(Boolean).pop());
    if (settings.workspace_note) bits.push(settings.workspace_note);
    bits.push(bouw.preview && bouw.preview.running ? "Preview aan" : "Preview uit");
  } catch (_) {}
  els.status.textContent = bits.join(" · ");
  const current = els.pick.value || "auto";
  els.pick.innerHTML = `<option value="auto">Auto</option>`;
  for (const model of data.models || []) {
    const opt = document.createElement("option");
    opt.value = model.id;
    opt.textContent = model.label;
    els.pick.appendChild(opt);
  }
  if ([...els.pick.options].some((o) => o.value === current)) els.pick.value = current;
  fillSettings(data);
}

function fillSettings(status) {
  const cli = status.cli || {};
  document.getElementById("cli-state").textContent = ["claude", "codex", "cursor", "gemini", "antigravity", "grok"]
    .filter((name) => cli[name]?.binary)
    .map((name) => `${name}: ${cli[name]?.detail || "onbekend"}`)
    .join(" · ") || "Geen abonnementen op deze Mac. De lokale modellen antwoorden.";
  const subs = document.getElementById("sub-list");
  subs.innerHTML = "";
  for (const sub of status.subscriptions || []) {
    const li = document.createElement("li");
    const text = document.createElement("span");
    text.textContent = `${sub.label} · ${sub.provider} · ${sub.login}`;
    const del = document.createElement("button");
    del.type = "button";
    del.textContent = "Weg";
    del.addEventListener("click", async () => {
      await api(`/api/subscriptions/${sub.id}`, { method: "DELETE" });
      await refreshStatus();
    });
    li.append(text, del);
    subs.appendChild(li);
  }
}

async function loadSettingsForm() {
  const data = await api("/api/settings");
  document.getElementById("workspace").value = data.workspace || "";
  document.getElementById("instructions").value = data.instructions || "";
  document.getElementById("custom-style").value = data.custom_style || "";
  const memory = await api("/api/memory");
  document.getElementById("memory-text").value = memory.text || "";
  const adapted = await api("/api/adapt");
  document.getElementById("adapt-text").value = adapted.text || "";
  document.getElementById("lan-on").checked = !!data.lan_enabled;
  document.getElementById("review-on").checked = !!data.quality_review;
  document.getElementById("cli-claude").checked = !!data.use_cli?.claude;
  document.getElementById("cli-codex").checked = !!data.use_cli?.codex;
  document.getElementById("cli-cursor").checked = !!data.use_cli?.cursor;
  document.getElementById("cli-gemini").checked = !!data.use_cli?.gemini;
  document.getElementById("cli-grok").checked = !!data.use_cli?.grok;
  document.getElementById("servicehub-url").value = data.servicehub_url || "https://servicehub.vitwerkplek.nl";
  document.getElementById("servicehub-token-file").value = data.servicehub_token_file || "";
  document.getElementById("servicehub-employee").value = data.servicehub_employee || "mike@veenstrait.nl";
  document.getElementById("servicehub-default-persona").value = data.servicehub_persona || "saskia";
  document.getElementById("servicehub-auto-send").checked = !!data.servicehub_auto_send;
  document.getElementById("servicehub-persona").value = data.servicehub_persona || "saskia";
  document.getElementById("servicehub-state").textContent = data.servicehub_auto_send
    ? "Automatisch versturen staat aan."
    : "Automatisch versturen staat uit. Eerst de klanttekst, daarna ja.";
  document.getElementById("lan-urls").textContent = (data.lan_urls || []).length
    ? `Open op je telefoon: ${data.lan_urls.join(" of ")}`
    : "Nog geen telefoonadres. Zet telefoontoegang aan en sla op.";
}

document.getElementById("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const pin = document.getElementById("pin").value;
  const err = document.getElementById("login-error");
  try {
    await api("/api/login", { method: "POST", body: JSON.stringify({ pin }) });
    els.login.hidden = true;
    err.hidden = true;
    await boot();
  } catch (e) {
    err.hidden = false;
    err.textContent = e.message;
  }
});

document.getElementById("new-chat").addEventListener("click", async () => {
  state.chatId = null;
  const chat = await api("/api/chats", {
    method: "POST",
    body: JSON.stringify({
      project_id: state.projectId || "",
      style: startAnswers.style || document.getElementById("style-pick").value,
      incognito: document.getElementById("incognito-on").checked,
    }),
  });
  await openChat(chat.id);
  if (startAnswers.model) useModel(startAnswers.model);
});

document.getElementById("chat-search").addEventListener("input", () => {
  refreshChats();
});

document.getElementById("project-pick").addEventListener("change", async (event) => {
  state.projectId = event.target.value;
  await refreshProjects();
  await refreshChats();
});

document.getElementById("project-new").addEventListener("click", async () => {
  const name = window.prompt("Naam van het project?");
  if (!name) return;
  const project = await api("/api/projects", {
    method: "POST",
    body: JSON.stringify({ name, instructions: "" }),
  });
  state.projectId = project.id;
  await refreshProjects();
  await refreshChats();
});

document.getElementById("project-save").addEventListener("click", async () => {
  const msg = document.getElementById("project-msg");
  try {
    await api("/api/projects", {
      method: "POST",
      body: JSON.stringify({
        id: state.projectId,
        name: document.getElementById("project-name").value,
        instructions: document.getElementById("project-instructions").value,
        memory_mode: document.getElementById("project-memory").value,
        customer: document.getElementById("project-customer").checked,
        dossier: {
          goal: document.getElementById("project-dossier-goal").value,
          decisions: document.getElementById("project-decisions").value.split("\n"),
          open: document.getElementById("project-open").value.split("\n"),
          promised: document.getElementById("project-promised").value.split("\n"),
        },
      }),
    });
    msg.textContent = "Project bewaard.";
    await refreshProjects();
  } catch (e) {
    msg.textContent = e.message;
  }
});

const appShell = document.querySelector(".app");
if (localStorage.getItem("vit-rail") === "dicht") appShell.classList.add("rail-collapsed");

document.getElementById("toggle-rail").addEventListener("click", () => {
  if (window.matchMedia("(max-width: 800px)").matches) {
    els.rail.classList.toggle("open");
    return;
  }
  const collapsed = appShell.classList.toggle("rail-collapsed");
  localStorage.setItem("vit-rail", collapsed ? "dicht" : "open");
});


document.getElementById("dock-menu").addEventListener("click", () => {
  els.rail.classList.toggle("open");
});
document.querySelectorAll("#dock [data-view]").forEach((btn) => {
  btn.addEventListener("click", () => showView(btn.dataset.view));
});

document.addEventListener("keydown", (event) => {
  const meta = event.metaKey || event.ctrlKey;
  if (meta && event.key === "Enter") {
    event.preventDefault();
    document.getElementById("composer").requestSubmit();
  }
  if (meta && event.key.toLowerCase() === "k" && event.shiftKey) {
    event.preventDefault();
    openSearch();
    return;
  }
  if (meta && event.key.toLowerCase() === "k") {
    event.preventDefault();
    appShell.classList.remove("rail-collapsed");
    els.rail.classList.add("open");
    document.getElementById("chat-search").focus();
  }
  if (event.key === "Escape") {
    if (els.settings.open) els.settings.close();
    const zoek = document.getElementById("zoekvenster");
    if (zoek.open) zoek.close();
    document.getElementById("chat-preview").hidden = true;
    document.getElementById("preview-drag").hidden = true;
    document.querySelector(".chat-split").classList.remove("with-preview");
    document.querySelector(".fold[open]")?.removeAttribute("open");
    els.rail.classList.remove("open");
  }
});

const TIPS = {
  "new-chat": "Start een leeg gesprek.",
  "chat-search": "Zoek in de titels en de tekst van gesprekken.",
  "project-pick": "Koppel het gesprek aan een project.",
  "project-new": "Maak een project met eigen instructies.",
  "open-settings": "Werkmap, project, taken, bibliotheek, geheugen, aanpassingen, abonnementen en telefoon.",
  "toggle-rail": "Klap het menu in of uit.",
  "model-pick": "Auto kiest per vraag. Je kunt ook één model vastzetten.",
  "work-mode": "Chat antwoordt alleen. Plan kijkt eerst. Agent mag werken als wijzigingen aan staan.",
  "pick-file": "Neem een bestand uit de werkmap mee.",
  voice: "Zet spreken om in tekst.",
  "customer-work": "Klantwerk blijft gescheiden. Je ziet eerst wat er naar de AI gaat.",
  "allow-changes": "Zet dit aan als de chat bestanden mag aanpassen.",
  "help-chat": "Open de uitleg over de chat.",
  "task-ticket": "Maak een ticket met diagnose, klantantwoord en volgende controle.",
  "task-storing": "Maak een storingskaart en een korte checklist.",
  "task-offerte": "Maak een oplevering en offerte.",
  "task-handover": "Maak een overdracht voor een collega.",
  "speak-answer": "Lees het laatste antwoord voor.",
  "make-image": "Maak een beeld bij de tekst in het invoerveld.",
  talk: "Voer een gesproken gesprek.",
  "style-pick": "Kies hoe het antwoord geschreven wordt.",
  "permission-pick": "Kies of de chat eerst vraagt, alleen plant, of mag wijzigen.",
  "tone-pick": "Kies een gewone, directe of luchtige toon.",
  "companion-pick": "Kies een lokale metgezel met eigen geheugen.",
  "research-on": "Zoek bronnen en maak een verslag.",
  "thinking-on": "Laat het model eerst nadenken.",
  "incognito-on": "Bewaar dit gesprek niet bij de andere gesprekken.",
  "study-on": "Geef hints in plaats van meteen het hele antwoord.",
  "search-on": "Zoek op internet bij deze vraag.",
  "deepsearch-on": "Zoek op internet en op X.",
  "together-on": "Laat meerdere modellen antwoorden.",
  "regen-answer": "Maak het laatste antwoord opnieuw.",
  "copy-answer": "Kopieer het laatste antwoord.",
  "archive-chat": "Haal dit gesprek uit de lijst.",
  "keep-chat": "Bewaar een tijdelijk gesprek.",
  "make-video": "Maak een kort filmpje van een beeld.",
  "stop-speak": "Stop het voorlezen.",
  "save-skill": "Bewaar de laatste vraag als skill.",
  input: "Typ een vraag. Typ / voor de commando's.",
  "project-lead": "Laat de projectleider het doel zelf afronden.",
  "project-auto": "Sta de leider toe om bestanden in de werkmap te wijzigen.",
  "help-search": "Zoek een onderdeel in de handleiding.",
};
for (const [id, text] of Object.entries(TIPS)) {
  const node = document.getElementById(id);
  if (node) node.title = text;
}

document.getElementById("open-settings").addEventListener("click", async () => {
  await loadSettingsForm();
  await refreshStatus();
  await refreshProjects();
  await refreshTasks();
  await refreshLibrary();
  const audit = await api("/api/audit");
  document.getElementById("audit-log").textContent = (audit.items || [])
    .map((item) => `${item.model || "geen model"} · ${(item.scrambled || []).join(", ") || "niets versleuteld"} · ${item.customer ? "klant" : "intern"}`)
    .join("\n") || "Nog geen logboek.";
  els.settings.showModal();
});

document.getElementById("sub-add").addEventListener("click", async () => {
  await api("/api/subscriptions", {
    method: "POST",
    body: JSON.stringify({
      provider: document.getElementById("sub-provider").value,
      label: document.getElementById("sub-label").value,
    }),
  });
  document.getElementById("sub-label").value = "";
  await refreshStatus();
});

document.getElementById("save-settings").addEventListener("click", async () => {
  const msg = document.getElementById("settings-msg");
  try {
    await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        workspace: document.getElementById("workspace").value,
        instructions: document.getElementById("instructions").value,
        custom_style: document.getElementById("custom-style").value,
        lan_enabled: document.getElementById("lan-on").checked,
        pin: document.getElementById("lan-pin").value,
        quality_review: document.getElementById("review-on").checked,
        servicehub_url: document.getElementById("servicehub-url").value,
        servicehub_token_file: document.getElementById("servicehub-token-file").value,
        servicehub_employee: document.getElementById("servicehub-employee").value,
        servicehub_persona: document.getElementById("servicehub-default-persona").value,
        servicehub_auto_send: document.getElementById("servicehub-auto-send").checked,
        use_cli: {
          claude: document.getElementById("cli-claude").checked,
          codex: document.getElementById("cli-codex").checked,
          cursor: document.getElementById("cli-cursor").checked,
          gemini: document.getElementById("cli-gemini").checked,
          grok: document.getElementById("cli-grok").checked,
        },
      }),
    });
    msg.textContent = "Opgeslagen.";
    await refreshStatus();
    await loadSettingsForm();
  } catch (e) {
    msg.textContent = e.message;
  }
});

document.getElementById("attach").addEventListener("change", async (event) => {
  const files = [...event.target.files];
  state.attachments = [];
  for (const file of files.slice(0, 6)) {
    const body = new FormData();
    body.append("file", file);
    const res = await fetch("/api/uploads", { method: "POST", body });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Bijlage lukte niet.");
    state.attachments.push(data);
  }
  document.getElementById("attach-list").textContent = state.attachments.map((item) => item.name).join(", ");
});

async function localDictate(autoStopMs) {
  if (!navigator.mediaDevices || !window.MediaRecorder) {
    throw new Error("Deze browser kan geen lokale opname maken.");
  }
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  const rec = new MediaRecorder(stream);
  const chunks = [];
  rec.ondataavailable = (event) => {
    if (event.data && event.data.size) chunks.push(event.data);
  };
  const stopped = new Promise((resolve) => {
    rec.onstop = resolve;
  });
  rec.start();
  document.getElementById("attach-list").textContent = autoStopMs
    ? "Opname loopt een paar seconden. Audio blijft op deze Mac."
    : "Opname loopt. Klik nog eens op Spreken om te stoppen. Audio blijft op deze Mac.";
  await new Promise((resolve) => {
    if (autoStopMs) {
      setTimeout(resolve, autoStopMs);
      return;
    }
    const stop = () => {
      document.getElementById("voice").removeEventListener("click", stop);
      resolve();
    };
    document.getElementById("voice").addEventListener("click", stop);
  });
  if (rec.state !== "inactive") rec.stop();
  await stopped;
  stream.getTracks().forEach((track) => track.stop());
  const blob = new Blob(chunks, { type: rec.mimeType || "audio/webm" });
  const body = new FormData();
  body.append("file", blob, "opname.webm");
  const res = await fetch("/api/dictee", { method: "POST", body });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "Dictatie lukte niet.");
  return data.text || "";
}

let dictating = false;
document.getElementById("voice").addEventListener("click", async () => {
  if (dictating) return;
  dictating = true;
  try {
    const text = await localDictate();
    if (text) els.input.value = text;
    document.getElementById("attach-list").textContent = text ? "Dictatie staat in het invoerveld." : "Geen tekst herkend.";
  } catch (err) {
    document.getElementById("attach-list").textContent = err.message;
  } finally {
    dictating = false;
  }
});

document.getElementById("pick-file").addEventListener("click", async () => {
  const data = await api("/api/files");
  const name = (data.files || [])[0];
  if (!name) {
    document.getElementById("attach-list").textContent = "Kies eerst een werkmap met bestanden.";
    return;
  }
  const chosen = window.prompt("Welk bestand?", name);
  if (chosen) els.input.value = `${els.input.value} @${chosen}`.trim();
});

async function sendQuestion(text, attachments, task) {
  state.busy = true;
  const chatId = await ensureChat();
  await api(`/api/chats/${chatId}`, {
    method: "PATCH",
    body: JSON.stringify({
      style: document.getElementById("style-pick").value,
      permission: document.getElementById("permission-pick").value,
      thinking: document.getElementById("thinking-on").checked,
      work_mode: document.getElementById("work-mode").value,
      model: els.pick.value || "auto",
      project_id: state.projectId || "",
    }),
  });
  addMessage({ role: "user", content: text });
  const pending = addMessage({ role: "assistant", content: "", route: { reason: "Auto kijkt naar deze vraag…" } });
  const bubble = pending.querySelector(".bubble");
  const routeEl = pending.querySelector(".route");
  try {
    const res = await fetch(`/api/chats/${chatId}/messages`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        model: els.pick.value || "auto",
        attachments,
        work_mode: document.getElementById("work-mode").value,
        allow_changes: document.getElementById("allow-changes").checked,
        scope_files: document.getElementById("scope-files").checked,
        customer: document.getElementById("customer-work").checked,
        task: task || null,
        research: document.getElementById("research-on").checked,
        thinking: document.getElementById("thinking-on").checked,
        style: document.getElementById("style-pick").value,
        study: document.getElementById("study-on").checked,
        live_search: document.getElementById("search-on").checked,
        deepsearch: document.getElementById("deepsearch-on").checked,
        together: document.getElementById("together-on").checked,
        choice: document.getElementById("choice-on").checked,
        tone: document.getElementById("tone-pick").value,
        companion: document.getElementById("companion-pick").value,
      }),
    });
    if (res.status === 401) {
      els.login.hidden = false;
      throw new Error("Pincode nodig.");
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buf = "";
    let answer = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const parts = buf.split("\n\n");
      buf = parts.pop() || "";
      for (const part of parts) {
        const line = part.split("\n").find((l) => l.startsWith("data:"));
        if (!line) continue;
        const event = JSON.parse(line.slice(5).trim());
        if (event.type === "rules") {
          document.getElementById("chat-rules").value = event.text || "";
        } else if (event.type === "pack") {
          const fold = document.getElementById("pack-fold");
          fold.hidden = false;
          document.getElementById("pack-body").textContent = event.text || "";
        } else if (event.type === "image") {
          const img = document.createElement("img");
          img.src = event.url;
          img.alt = event.text || "Beeld";
          img.className = "chat-image";
          pending.appendChild(img);
          const made = document.getElementById("made-image");
          made.hidden = false;
          made.src = event.url;
          addStep(pending, event.text || "Beeld gemaakt in deze chat.");
        } else if (event.type === "need_yes") {
          const card = document.getElementById("yes-card");
          card.hidden = false;
          card.dataset.pending = event.id || "";
          document.getElementById("yes-body").textContent = (event.tool || "") + "\n" + JSON.stringify(event.payload || {}, null, 2);
          addStep(pending, event.text || "Wacht op jouw ja.");
        } else if (event.type === "change") {
          const box = document.getElementById("live-changes");
          box.hidden = false;
          document.getElementById("live-changes-body").textContent = (event.path || "") + "\n" + (event.text || "");
          addStep(pending, "Gewijzigd: " + (event.path || ""));
        } else if (event.type === "step") {
          addStep(pending, event.text);
          routeEl.textContent = event.text;
        } else if (event.type === "route") {
          routeEl.textContent = `${event.route.reason} · ${event.route.model_label}`;
        } else if (event.type === "token") {
          answer += event.text;
          bubble.innerHTML = renderMarkdown(answer);
        } else if (event.type === "replace") {
          answer = event.text;
          bubble.innerHTML = renderMarkdown(answer);
          showArtifact(answer);
        } else if (event.type === "retry" || event.type === "review" || event.type === "status" || event.type === "tool" || event.type === "privacy") {
          addStep(pending, event.text);
          routeEl.textContent = event.text;
        } else if (event.type === "error") {
          addStep(pending, event.text);
          bubble.textContent = event.text;
        } else if (event.type === "done") {
          els.title.textContent = event.chat.title;
          if (event.changes && event.changes.length) showChatChanges(event.changes);
          if (event.message.choices && !event.message.chosen) renderChoice(pending, event.message);
          if (event.message.customer_text) {
            const split = document.createElement("div");
            split.className = "card";
            split.textContent = "Klanttekst: " + event.message.customer_text;
            pending.appendChild(split);
          }
          if (event.message.delivery) renderDelivery(pending, event.message.delivery);
          if (event.reload && event.chat.id) {
            await openChat(event.chat.id);
          }
          if (event.message.route) {
            const r = event.message.route;
            routeEl.textContent = `${r.reason} · ${r.model_label}${r.review ? " · " + r.review : ""}`;
          }
          foldSteps(pending, true);
        }
      }
      els.thread.scrollTop = els.thread.scrollHeight;
    }
    await refreshChats();
    await refreshContext();
    return answer;
  } catch (e) {
    bubble.textContent = e.message;
    return "";
  } finally {
    state.busy = false;
    els.input.focus();
  }
}

document.getElementById("composer").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (state.busy) return;
  const text = els.input.value.trim();
  if (!text) return;
  const attachments = state.attachments;
  const preview = await api("/api/preview", {
    method: "POST",
    body: JSON.stringify({ text, attachments }),
  });
  if (preview.needs_approval) {
    state.pending = { text, attachments, task: state.task || null };
    document.getElementById("preview").hidden = false;
    document.getElementById("preview-body").textContent = preview.preview;
    return;
  }
  els.input.value = "";
  showSlash();
  state.attachments = [];
  document.getElementById("attach-list").textContent = "";
  const task = state.task || null;
  state.task = null;
  await sendQuestion(text, attachments, task);
});

document.getElementById("preview-send").addEventListener("click", async () => {
  const pending = state.pending;
  if (!pending) return;
  document.getElementById("preview").hidden = true;
  state.pending = null;
  els.input.value = "";
  state.attachments = [];
  document.getElementById("attach-list").textContent = "";
  await sendQuestion(pending.text, pending.attachments, pending.task);
});

for (const [id, task] of [["task-ticket", "ticket"], ["task-storing", "storing"], ["task-offerte", "offerte"], ["task-handover", "overdracht"]]) {
  document.getElementById(id).addEventListener("click", () => {
    state.task = task;
    document.getElementById("attach-list").textContent = "Volgende vraag gebruikt: " + task;
  });
}

document.getElementById("stop-speak").addEventListener("click", () => {
  if (window.speechSynthesis) window.speechSynthesis.cancel();
});

document.getElementById("make-video").addEventListener("click", async () => {
  const prompt = els.input.value.trim() || "filmpje";
  const note = document.getElementById("video-note");
  note.textContent = "Video maken…";
  try {
    const data = await api("/api/video", { method: "POST", body: JSON.stringify({ prompt }) });
    const video = document.getElementById("made-video");
    video.hidden = false;
    video.src = data.url + "?t=" + Date.now();
    note.textContent = data.note || "Filmpje klaar.";
    await refreshLibrary();
  } catch (e) {
    note.textContent = e.message;
  }
});

document.getElementById("save-skill").addEventListener("click", async () => {
  const bubbles = [...document.querySelectorAll(".msg.user .bubble")];
  const text = bubbles.length ? bubbles[bubbles.length - 1].textContent : els.input.value.trim();
  if (!text) return;
  const name = window.prompt("Naam van de skill", text.slice(0, 40));
  if (!name) return;
  await api("/api/skills/save", { method: "POST", body: JSON.stringify({ name, body: text }) });
  document.getElementById("attach-list").textContent = "Skill bewaard: " + name;
});

document.getElementById("speak-answer").addEventListener("click", () => {
  const bubbles = [...document.querySelectorAll(".msg.assistant .bubble")];
  const text = bubbles.length ? bubbles[bubbles.length - 1].textContent : "";
  if (!text || !window.speechSynthesis) return;
  window.speechSynthesis.cancel();
  window.speechSynthesis.speak(new SpeechSynthesisUtterance(text));
});

els.input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    document.getElementById("composer").requestSubmit();
  }
});

async function openEditorFile(name) {
  const file = await api("/api/file?path=" + encodeURIComponent(name));
  document.getElementById("editor-path").textContent = file.path;
  document.getElementById("editor-body").value = file.content;
  state.editorOriginal = file.content;
  document.getElementById("editor-diff").hidden = true;
  document.getElementById("editor-diff-actions").hidden = true;
  paintEditor();
  document.getElementById("editor-msg").textContent = "";
}

let editorLoad = 0;

async function loadEditor() {
  const ticket = ++editorLoad;
  const box = document.getElementById("editor-files");
  const data = await api("/api/files");
  if (ticket !== editorLoad) return;
  box.innerHTML = "";
  const query = (document.getElementById("editor-zoek").value || "").toLowerCase();
  const files = (data.files || []).filter((name) => name.toLowerCase().includes(query));
  if (!files.length) {
    box.textContent = "Kies eerst een werkmap, of maak een nieuw bestand.";
    return;
  }
  const groups = {};
  for (const name of files) {
    const folder = name.includes("/") ? name.slice(0, name.lastIndexOf("/")) : "Werkmap";
    (groups[folder] ||= []).push(name);
  }
  for (const folder of Object.keys(groups).sort()) {
    const label = document.createElement("p");
    label.className = "file-folder";
    label.textContent = folder;
    box.appendChild(label);
    for (const name of groups[folder]) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ghost";
      btn.textContent = name.split("/").pop();
      btn.title = name;
      btn.addEventListener("click", () => openEditorFile(name));
      box.appendChild(btn);
    }
  }
}

document.getElementById("editor-zoek").addEventListener("input", () => loadEditor());
document.getElementById("editor-body").addEventListener("input", () => paintEditor());

document.getElementById("editor-create").addEventListener("click", async () => {
  const name = document.getElementById("editor-new").value.trim();
  const msg = document.getElementById("editor-msg");
  if (!name) {
    msg.textContent = "Geef een bestandsnaam.";
    return;
  }
  try {
    await api("/api/file", { method: "POST", body: JSON.stringify({ path: name, content: "" }) });
    await loadEditor();
    await openEditorFile(name);
    msg.textContent = "Nieuw bestand.";
  } catch (e) {
    msg.textContent = e.message;
  }
});

function lineDiff(before, after) {
  const oldLines = String(before || "").split("\n");
  const newLines = String(after || "").split("\n");
  const max = Math.max(oldLines.length, newLines.length);
  const lines = [];
  for (let i = 0; i < max; i++) {
    const left = oldLines[i];
    const right = newLines[i];
    if (left === right) continue;
    if (left !== undefined) lines.push("- " + left);
    if (right !== undefined) lines.push("+ " + right);
  }
  return lines.join("\n") || "Geen verschil.";
}

document.getElementById("editor-save").addEventListener("click", () => {
  const path = document.getElementById("editor-path").textContent;
  const msg = document.getElementById("editor-msg");
  if (!path) {
    msg.textContent = "Kies eerst een bestand.";
    return;
  }
  const diff = document.getElementById("editor-diff");
  diff.hidden = false;
  diff.textContent = lineDiff(state.editorOriginal || "", document.getElementById("editor-body").value);
  document.getElementById("editor-diff-actions").hidden = false;
  msg.textContent = "Controleer het verschil. Daarna bewaren of niet.";
});

document.getElementById("editor-diff-no").addEventListener("click", () => {
  document.getElementById("editor-diff").hidden = true;
  document.getElementById("editor-diff-actions").hidden = true;
  document.getElementById("editor-msg").textContent = "Niet bewaard.";
});

document.getElementById("editor-diff-ok").addEventListener("click", async () => {
  const path = document.getElementById("editor-path").textContent;
  const msg = document.getElementById("editor-msg");
  try {
    const content = document.getElementById("editor-body").value;
    await api("/api/file", {
      method: "POST",
      body: JSON.stringify({ path, content }),
    });
    state.editorOriginal = content;
    document.getElementById("editor-diff").hidden = true;
    document.getElementById("editor-diff-actions").hidden = true;
    msg.textContent = "Bewaard.";
    await refreshPreview();
  } catch (e) {
    msg.textContent = e.message;
  }
});

async function refreshPreview() {
  const data = await api("/api/bouw");
  if (!data.preview || !data.preview.running) return;
  const url = data.preview.url + "?t=" + Date.now();
  document.getElementById("bouw-frame").src = url;
  document.getElementById("chat-frame").src = url;
  await refreshStatus();
}

document.getElementById("make-image").addEventListener("click", async () => {
  const prompt = els.input.value.trim() || "beeld";
  const note = document.getElementById("image-note");
  note.textContent = "Beeld maken…";
  try {
    const data = await api("/api/image", { method: "POST", body: JSON.stringify({ prompt }) });
    const img = document.getElementById("made-image");
    img.hidden = false;
    img.src = data.url + "?t=" + Date.now();
    img.alt = data.prompt;
    note.textContent = data.source === "lokaal"
      ? (data.detail || "Lokaal schetsbeeld.")
      : ("Beeld via " + data.source + ".");
  } catch (e) {
    note.textContent = e.message;
  }
});

async function refreshContext() {
  if (!state.chatId) return;
  const data = await api(`/api/chats/${state.chatId}/context`);
  document.getElementById("context-line").textContent = data.full >= 70
    ? `Gesprek ${data.full}% vol. Oudere beurten worden ingekort.`
    : `Gesprek ${data.full}% vol.`;
  document.getElementById("resume-chat").hidden = !data.resume;
  if (data.rules) document.getElementById("chat-rules").value = data.rules;
  if (data.carried && data.carried.length) {
    document.getElementById("project-carry").textContent = "Dit gesprek krijgt mee: " + data.carried.join(", ");
  }
  if (data.carried_text) {
    document.getElementById("pack-fold").hidden = false;
    document.getElementById("pack-body").textContent = data.carried_text;
  }
}

document.getElementById("chat-rules").addEventListener("change", async () => {
  if (!state.chatId) await ensureChat();
  await api(`/api/chats/${state.chatId}`, {
    method: "PATCH",
    body: JSON.stringify({ rules: document.getElementById("chat-rules").value }),
  });
  await refreshContext();
});

document.getElementById("compact-chat").addEventListener("click", async () => {
  if (!state.chatId) return;
  els.input.value = "/compact";
  document.getElementById("composer").requestSubmit();
});

document.getElementById("resume-chat").addEventListener("click", async () => {
  if (!state.chatId) return;
  const data = await api(`/api/chats/${state.chatId}/context`);
  if (!data.resume) return;
  els.input.value = data.resume_partial
    ? data.resume + "\n\nGa verder vanaf dit onafgemaakte antwoord:\n" + data.resume_partial
    : data.resume;
  document.getElementById("composer").requestSubmit();
});

document.getElementById("make-diagram").addEventListener("click", async () => {
  const prompt = els.input.value.trim() || "vraag, antwoord";
  const note = document.getElementById("image-note");
  note.textContent = "Diagram maken…";
  try {
    const data = await api("/api/diagram", { method: "POST", body: JSON.stringify({ prompt }) });
    const img = document.getElementById("made-image");
    img.hidden = false;
    img.src = data.url + "?t=" + Date.now();
    img.alt = data.prompt;
    note.textContent = "Diagram staat in de chat. Je hoeft niet naar een ander programma.";
  } catch (e) {
    note.textContent = e.message;
  }
});

document.getElementById("talk").addEventListener("click", () => {
  state.talking = !state.talking;
  document.getElementById("talk").textContent = state.talking ? "Stop gesprek" : "Gesprek";
  if (!state.talking) {
    if (window.speechSynthesis) window.speechSynthesis.cancel();
    return;
  }
  document.getElementById("attach-list").textContent = "Gesprek gebruikt lokale dictatie. Audio blijft op deze Mac.";
  listenOnce();
});

async function listenOnce() {
  if (!state.talking) return;
  try {
    const text = await localDictate(6000);
    if (!text || !state.talking) return;
    els.input.value = "";
    const answer = await sendQuestion(text, [], null);
    if (!state.talking) return;
    if (answer && window.speechSynthesis) {
      const utter = new SpeechSynthesisUtterance(answer);
      utter.lang = "nl-NL";
      utter.onend = () => listenOnce();
      window.speechSynthesis.speak(utter);
    } else {
      listenOnce();
    }
  } catch (err) {
    document.getElementById("attach-list").textContent = err.message;
    state.talking = false;
  }
}

function showView(name) {
  for (const view of document.querySelectorAll(".view")) view.hidden = view.id !== `view-${name}`;
  for (const btn of document.querySelectorAll(".modes button, #dock [data-view]")) btn.classList.toggle("active", btn.dataset.view === name);
  const titles = { chat: "Chat", models: "Modellen", bots: "Bots", import: "Importeren", skills: "Skills", editor: "Bouwen", help: "Handleiding" };
  els.title.textContent = titles[name] || "Chat";
  document.getElementById("model-wrap").hidden = name !== "chat";
  document.getElementById("new-chat").hidden = name !== "chat";
  if (name === "models") loadModels();
  if (name === "bots") loadBots();
  if (name === "import") loadImport();
  if (name === "skills") loadSkills();
  if (name === "editor") {
    loadEditor();
    loadBouw();
  }
  els.rail.classList.remove("open");
}

document.querySelectorAll(".modes button").forEach((btn) => {
  btn.addEventListener("click", () => showView(btn.dataset.view));
});

async function loadModels() {
  const data = await api("/api/local");
  const rec = data.recommend || {};
  document.getElementById("machine-line").textContent =
    `${rec.memory_gb || "?"} GB geheugen · ${rec.chip || "deze computer"}`;
  const box = document.getElementById("model-cards");
  box.innerHTML = "";
  for (const role of ["chat", "code"]) {
    const item = rec[role] || {};
    const ready = role === "chat" ? data.chat_ready : data.code_ready;
    const card = document.createElement("article");
    card.className = "card";
    card.innerHTML = `<h3>${role === "chat" ? "Chat" : "Code en agents"}</h3>
      <p>${item.label || ""}</p>
      <p class="hint">${ready ? "Al gedownload." : "Nog niet gedownload."}</p>`;
    const btn = document.createElement("button");
    btn.className = "primary";
    btn.type = "button";
    btn.textContent = ready ? "Laden" : "Downloaden en laden";
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      if (!ready) {
        const job = await api("/api/local/download", { method: "POST", body: JSON.stringify({ role }) });
        btn.textContent = job.detail || "Bezig…";
        for (let i = 0; i < 600; i++) {
          await new Promise((r) => setTimeout(r, 2000));
          const state = await api(`/api/local/jobs/${job.id}`);
          btn.textContent = state.detail || state.state;
          if (state.state !== "bezig") break;
        }
      } else {
        await api("/api/local/prepare", { method: "POST", body: "{}" });
      }
      await loadModels();
    });
    card.appendChild(btn);
    box.appendChild(card);
  }
  document.getElementById("model-note").textContent = data.runtime
    ? (data.server ? "De modelserver draait." : "De modelserver staat uit.")
    : "De lokale modelruntime ontbreekt nog. Installeer LM Studio één keer. Daarna downloadt en start VIT AI system de modellen zelf.";
  document.getElementById("server-line").textContent = data.server
    ? `Server aan op ${data.endpoint || "http://127.0.0.1:1234/v1"}.`
    : "Server uit.";
  renderLibrary(data);
  renderDisk(data);
}

function loadOptions() {
  const raw = document.getElementById("load-context").value.trim();
  return {
    context_length: raw ? Number(raw) : 0,
    gpu: document.getElementById("load-gpu").value || "max",
  };
}

function renderDisk(data) {
  const box = document.getElementById("disk-list");
  box.innerHTML = "";
  const rows = data.disk || [];
  if (!rows.length) {
    box.textContent = "Nog geen modellen op schijf.";
    return;
  }
  for (const item of rows) {
    const row = document.createElement("article");
    row.className = "card model-row";
    const size = item.size_bytes ? `${(item.size_bytes / 1e9).toFixed(2)} GB` : "grootte onbekend";
    row.innerHTML = `<div><strong>${item.label || item.id}</strong><p class="hint">${item.id} · ${size}${item.params ? " · " + item.params : ""}${item.arch ? " · " + item.arch : ""}</p></div>`;
    box.appendChild(row);
  }
}

function renderLibrary(data) {
  const box = document.getElementById("model-list");
  const query = (document.getElementById("model-search").value || "").trim().toLowerCase();
  box.innerHTML = "";
  const rows = (data.library || []).filter((item) => {
    const hay = `${item.id} ${item.label}`.toLowerCase();
    return !query || hay.includes(query);
  });
  if (!rows.length) {
    box.textContent = query ? "Geen model in de lijst. Je kunt deze naam wel downloaden." : "Nog geen modellen.";
    return;
  }
  for (const item of rows) {
    const row = document.createElement("article");
    row.className = "card model-row";
    const status = item.loaded ? "Geladen." : item.downloaded ? "Op schijf." : "Nog niet gedownload.";
    const fit = item.fits ? "Past bij dit geheugen." : `Vraagt meer geheugen, vanaf ${item.from_gb} GB.`;
    const pick = item.recommended ? " Aanbevolen." : "";
    row.innerHTML = `<div><strong>${item.label}</strong><p class="hint">${item.id} · ${status} ${fit}${pick}</p></div>`;
    const actions = document.createElement("div");
    actions.className = "row";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = item.downloaded && !item.loaded ? "primary" : "ghost";
    if (item.loaded) {
      btn.textContent = "Uit geheugen";
      btn.addEventListener("click", () => modelAction("/api/local/unload", item.id, btn));
    } else if (item.downloaded) {
      btn.textContent = "Laden";
      btn.addEventListener("click", () => modelAction("/api/local/load", item.id, btn));
    } else {
      btn.textContent = "Downloaden";
      btn.addEventListener("click", () => downloadModel(item.id, btn));
    }
    actions.appendChild(btn);
    row.appendChild(actions);
    box.appendChild(row);
  }
}

async function modelAction(path, model, btn) {
  btn.disabled = true;
  try {
    const payload = path === "/api/local/load" ? { model, ...loadOptions() } : { model };
    const result = await api(path, { method: "POST", body: JSON.stringify(payload) });
    document.getElementById("model-note").textContent = result.detail || "";
  } catch (e) {
    document.getElementById("model-note").textContent = e.message;
  }
  await loadModels();
}

async function downloadModel(model, btn) {
  btn.disabled = true;
  btn.textContent = "Bezig…";
  try {
    const format = document.getElementById("discover-format").value;
    const job = await api("/api/local/download", { method: "POST", body: JSON.stringify({ model, format }) });
    for (let i = 0; i < 600; i++) {
      await new Promise((r) => setTimeout(r, 1500));
      const state = await api(`/api/local/jobs/${job.id}`);
      btn.textContent = state.detail || state.state;
      if (state.state !== "bezig") break;
    }
  } catch (e) {
    document.getElementById("model-note").textContent = e.message;
  }
  await loadModels();
}

document.getElementById("model-search").addEventListener("input", async () => {
  const data = await api("/api/local");
  renderLibrary(data);
});

document.getElementById("model-download-search").addEventListener("click", async () => {
  const model = document.getElementById("model-search").value.trim();
  if (!model) return;
  await downloadModel(model, document.getElementById("model-download-search"));
});

document.getElementById("prepare-models").addEventListener("click", async () => {
  await api("/api/local/prepare", { method: "POST", body: "{}" });
  await loadModels();
});

document.getElementById("discover-run").addEventListener("click", async () => {
  const query = document.getElementById("discover-search").value.trim();
  const format = document.getElementById("discover-format").value;
  const box = document.getElementById("discover-list");
  box.textContent = "Zoeken…";
  try {
    const data = await api(`/api/local/search?q=${encodeURIComponent(query)}&format=${encodeURIComponent(format)}`);
    box.innerHTML = "";
    if (!(data.models || []).length) {
      box.textContent = "Geen modellen gevonden.";
      return;
    }
    for (const item of data.models) {
      const row = document.createElement("article");
      row.className = "card model-row";
      const fit = item.need_gb ? (item.fits ? `Past, ongeveer ${item.need_gb} GB.` : `Vraagt ongeveer ${item.need_gb} GB.`) : "Grootte onbekend tot download.";
      row.innerHTML = `<div><strong>${item.id}</strong><p class="hint">${item.downloads} downloads · ${fit}</p></div>`;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "primary";
      btn.textContent = "Downloaden";
      btn.addEventListener("click", () => downloadModel(item.id, btn));
      row.appendChild(btn);
      box.appendChild(row);
    }
  } catch (e) {
    box.textContent = e.message;
  }
});

document.getElementById("import-run").addEventListener("click", async () => {
  const path = document.getElementById("import-path").value.trim();
  try {
    const result = await api("/api/local/import", { method: "POST", body: JSON.stringify({ path }) });
    document.getElementById("model-note").textContent = result.detail || "";
  } catch (e) {
    document.getElementById("model-note").textContent = e.message;
  }
  await loadModels();
});

document.getElementById("unload-all").addEventListener("click", async () => {
  try {
    const result = await api("/api/local/unload-all", { method: "POST", body: "{}" });
    document.getElementById("model-note").textContent = result.detail || "";
  } catch (e) {
    document.getElementById("model-note").textContent = e.message;
  }
  await loadModels();
});

document.getElementById("server-start").addEventListener("click", async () => {
  const result = await api("/api/local/server", { method: "POST", body: JSON.stringify({ role: "start" }) });
  document.getElementById("runtime-output").textContent = result.detail || "";
  await loadModels();
});

document.getElementById("server-stop").addEventListener("click", async () => {
  const result = await api("/api/local/server", { method: "POST", body: JSON.stringify({ role: "stop" }) });
  document.getElementById("runtime-output").textContent = result.detail || "";
  await loadModels();
});

document.getElementById("runtime-list").addEventListener("click", async () => {
  const result = await api("/api/local/runtime");
  document.getElementById("runtime-output").textContent = result.detail || "";
});

document.getElementById("runtime-update").addEventListener("click", async () => {
  const result = await api("/api/local/runtime/update", { method: "POST", body: "{}" });
  document.getElementById("runtime-output").textContent = result.detail || "";
});

document.getElementById("server-logs").addEventListener("click", async () => {
  const result = await api("/api/local/logs");
  document.getElementById("runtime-output").textContent = result.detail || "";
});

document.getElementById("compare-run").addEventListener("click", async () => {
  const models = [document.getElementById("compare-a").value.trim(), document.getElementById("compare-b").value.trim()];
  const prompt = document.getElementById("compare-prompt").value.trim();
  try {
    const data = await api("/api/local/compare", { method: "POST", body: JSON.stringify({ prompt, models }) });
    document.getElementById("compare-left").textContent = `${data.results[0].model}\n\n${data.results[0].text}`;
    document.getElementById("compare-right").textContent = `${data.results[1].model}\n\n${data.results[1].text}`;
  } catch (e) {
    document.getElementById("compare-left").textContent = e.message;
  }
});

async function loadBots() {
  const data = await api("/api/bots");
  const members = document.getElementById("team-members");
  members.innerHTML = "";
  const botPick = document.getElementById("bot-pick");
  botPick.innerHTML = "";
  for (const bot of data.bots || []) {
    const label = document.createElement("label");
    label.className = "check";
    label.innerHTML = `<input type="checkbox" value="${bot.id}"> ${bot.name}`;
    members.appendChild(label);
    const opt = document.createElement("option");
    opt.value = bot.id;
    opt.textContent = bot.name;
    botPick.appendChild(opt);
  }
  const teamPick = document.getElementById("team-pick");
  teamPick.innerHTML = "";
  for (const team of data.teams || []) {
    const opt = document.createElement("option");
    opt.value = team.id;
    opt.textContent = team.name;
    teamPick.appendChild(opt);
  }
}

document.getElementById("bot-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  await api("/api/bots", {
    method: "POST",
    body: JSON.stringify({
      name: document.getElementById("bot-name").value,
      instruction: document.getElementById("bot-instruction").value,
    }),
  });
  await loadBots();
});

document.getElementById("team-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const members = [...document.querySelectorAll("#team-members input:checked")].map((el) => el.value);
  await api("/api/teams", {
    method: "POST",
    body: JSON.stringify({ name: document.getElementById("team-name").value, members }),
  });
  await loadBots();
});

async function runPicked(url) {
  const out = document.getElementById("bot-output");
  out.textContent = "Bezig…";
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: document.getElementById("bot-task").value }),
  });
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  let text = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const parts = buf.split("\n\n");
    buf = parts.pop() || "";
    for (const part of parts) {
      const line = part.split("\n").find((l) => l.startsWith("data:"));
      if (!line) continue;
      const event = JSON.parse(line.slice(5).trim());
      if (event.type === "token") text += event.text || "";
      if (event.type === "member") text += `\n\n${event.name}\n${event.text}`;
      if (event.type === "done" && event.text) text = event.text;
      if (event.type === "error") text = event.text;
      if (event.type === "step") out.textContent = event.text;
    }
  }
  out.textContent = text || out.textContent;
}

document.getElementById("run-bot").addEventListener("click", () => {
  const id = document.getElementById("bot-pick").value;
  if (id) runPicked(`/api/bots/${id}/run`);
});
document.getElementById("run-team").addEventListener("click", () => {
  const id = document.getElementById("team-pick").value;
  if (id) runPicked(`/api/teams/${id}/run`);
});

async function loadImport() {
  const data = await api("/api/import/preview");
  const box = document.getElementById("import-cards");
  box.innerHTML = "";
  const labels = { claude: "Claude", chatgpt: "ChatGPT", codex: "Codex", cursor: "Cursor" };
  for (const [key, label] of Object.entries(labels)) {
    const card = document.createElement("article");
    card.className = "card";
    const count = data.counts?.[key] || 0;
    card.innerHTML = `<h3>${label}</h3><p>${count} gesprekken gevonden.</p>`;
    box.appendChild(card);
  }
}

document.getElementById("import-run").addEventListener("click", async () => {
  const msg = document.getElementById("import-msg");
  msg.textContent = "Bezig met importeren…";
  const data = await api("/api/import", { method: "POST", body: JSON.stringify({}) });
  msg.textContent = `${data.imported} gesprekken geïmporteerd.`;
  await refreshChats();
});

function skillCard(skill) {
  const card = document.createElement("article");
  card.className = "card";
  const title = document.createElement("h3");
  title.textContent = skill.name || "Skill";
  const detail = document.createElement("p");
  detail.className = "hint";
  const kind = skill.kind === "router" ? "router" : "skill";
  const bits = [skill.category || "", skill.repo || skill.source || "", kind, skill.description || ""];
  if (skill.stars) bits.push(`${skill.stars} sterren`);
  detail.textContent = bits.filter(Boolean).join(" · ");
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "ghost";
  btn.textContent = skill.enabled ? "Aan" : "Uit";
  btn.addEventListener("click", async () => {
    await api(`/api/skills/${encodeURIComponent(skill.id)}`, {
      method: "POST",
      body: JSON.stringify({ enabled: !skill.enabled }),
    });
    await loadSkills();
  });
  card.append(title, detail, btn);
  return card;
}

let skillFilter = "";

async function loadSkills() {
  const data = await api("/api/skills");
  const box = document.getElementById("skill-cards");
  box.innerHTML = "";
  const items = [...(data.routers || []), ...(data.skills || [])].filter((skill) => !skillFilter || skill.category === skillFilter);
  items.sort((a, b) => (b.stars || 0) - (a.stars || 0));
  for (const skill of items) box.appendChild(skillCard(skill));
  document.getElementById("skills-msg").textContent = `${items.length} skills en routers in deze lijst.`;
}

document.querySelectorAll("#skill-filters button").forEach((btn) => {
  btn.addEventListener("click", () => {
    skillFilter = btn.dataset.skillFilter || "";
    loadSkills();
  });
});

document.getElementById("skills-adopt").addEventListener("click", async () => {
  await api("/api/skills/adopt", { method: "POST", body: "{}" });
  await loadSkills();
});

async function boot() {
  try {
    await refreshProjects();
    await refreshStatus();
    await refreshChats();
    await refreshTasks();
    await refreshLibrary();
    const chats = await api("/api/chats");
    if (chats.chats[0]) await openChat(chats.chats[0].id);
    else showEmpty();
    await startTour();
  } catch (e) {
    if (e.message !== "Pincode nodig.") els.status.textContent = e.message;
  }
}

document.getElementById("adapt-save").addEventListener("click", async () => {
  await api("/api/adapt", {
    method: "POST",
    body: JSON.stringify({ text: document.getElementById("adapt-text").value }),
  });
  document.getElementById("settings-msg").textContent = "Aanpassingen bewaard.";
});

document.getElementById("memory-save").addEventListener("click", async () => {
  await api("/api/memory", {
    method: "POST",
    body: JSON.stringify({ text: document.getElementById("memory-text").value }),
  });
  document.getElementById("settings-msg").textContent = "Geheugen bewaard.";
});

document.getElementById("artifact-copy").addEventListener("click", async () => {
  const text = document.getElementById("artifact-body").textContent || "";
  if (navigator.clipboard) await navigator.clipboard.writeText(text);
});

document.getElementById("artifact-save").addEventListener("click", () => {
  const text = document.getElementById("artifact-body").textContent || "";
  const blob = new Blob([text], { type: "text/plain" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "resultaat.txt";
  link.click();
  URL.revokeObjectURL(link.href);
});

const SLASH = ["/help", "/clear", "/compact", "/plan", "/init", "/memory", "/aanpassen", "/model", "/permissions", "/resume", "/rename", "/export", "/status", "/context", "/diff", "/doctor", "/mcp", "/ssh", "/koppelingen", "/systemen", "/skills", "/style", "/project", "/research", "/effort", "/branch", "/rewind", "/btw", "/agents", "/fork", "/copy", "/archive", "/delete", "/mention", "/cd", "/pwd", "/goal", "/recap", "/memories", "/approve", "/usage"];

function showSlash() {
  const menu = document.getElementById("slash-menu");
  const value = els.input.value;
  if (!value.startsWith("/") || value.includes(" ")) {
    menu.hidden = true;
    menu.innerHTML = "";
    return;
  }
  const hits = SLASH.filter((item) => item.startsWith(value.toLowerCase()));
  menu.innerHTML = "";
  for (const item of hits.slice(0, 8)) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ghost";
    btn.textContent = item;
    btn.addEventListener("click", () => {
      els.input.value = item + " ";
      menu.hidden = true;
      els.input.focus();
    });
    menu.appendChild(btn);
  }
  menu.hidden = hits.length === 0;
}

els.input.addEventListener("input", showSlash);

async function readStream(res, pending) {
  const bubble = pending.querySelector(".bubble");
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  let answer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const parts = buf.split("\n\n");
    buf = parts.pop() || "";
    for (const part of parts) {
      const line = part.split("\n").find((l) => l.startsWith("data:"));
      if (!line) continue;
      const event = JSON.parse(line.slice(5).trim());
      if (event.type === "replace") {
        answer = event.text;
        bubble.innerHTML = renderMarkdown(answer);
      } else if (event.type === "step") {
        addStep(pending, event.text);
      } else if (event.type === "done" && event.reload && event.chat?.id) {
        await openChat(event.chat.id);
      }
    }
  }
  return answer;
}

async function editMessage(id, current) {
  const text = window.prompt("Pas de vraag aan", current);
  if (!text || !state.chatId) return;
  await api(`/api/chats/${state.chatId}/edit`, {
    method: "POST",
    body: JSON.stringify({ message_id: id, text }),
  });
  await openChat(state.chatId);
  document.getElementById("regen-answer").click();
}

document.getElementById("regen-answer").addEventListener("click", async () => {
  if (!state.chatId || state.busy) return;
  state.busy = true;
  const pending = addMessage({ role: "assistant", content: "", route: { reason: "Opnieuw…" } });
  try {
    const res = await fetch(`/api/chats/${state.chatId}/regenerate`, { method: "POST" });
    await readStream(res, pending);
    await openChat(state.chatId);
  } finally {
    state.busy = false;
  }
});

document.getElementById("copy-answer").addEventListener("click", async () => {
  const bubbles = [...document.querySelectorAll(".msg.assistant .bubble")];
  const text = bubbles.length ? bubbles[bubbles.length - 1].innerText : "";
  if (text && navigator.clipboard) await navigator.clipboard.writeText(text);
});

document.getElementById("archive-chat").addEventListener("click", async () => {
  if (!state.chatId) return;
  await api(`/api/chats/${state.chatId}`, { method: "PATCH", body: JSON.stringify({ archived: true }) });
  state.chatId = null;
  showEmpty();
  await refreshChats();
});

document.getElementById("keep-chat").addEventListener("click", async () => {
  if (!state.chatId) return;
  await api(`/api/chats/${state.chatId}/keep`, { method: "POST", body: "{}" });
  document.getElementById("incognito-on").checked = false;
  await refreshChats();
});

document.getElementById("project-lead").addEventListener("click", async () => {
  const out = document.getElementById("project-lead-out");
  if (!state.projectId) return;
  out.textContent = "De leider begint…";
  const res = await fetch(`/api/projects/${state.projectId}/lead`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      goal: document.getElementById("project-goal").value,
      allow_changes: document.getElementById("project-auto").checked,
    }),
  });
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  let lines = [];
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const parts = buf.split("\n\n");
    buf = parts.pop() || "";
    for (const part of parts) {
      const line = part.split("\n").find((item) => item.startsWith("data:"));
      if (!line) continue;
      const event = JSON.parse(line.slice(5).trim());
      if (event.type === "step") lines.push(event.text);
      if (event.type === "done") lines.push(event.text || "");
      if (event.type === "error") lines.push(event.text || "Mislukt.");
      out.textContent = lines.join("\n");
    }
  }
  await refreshChats();
});

document.getElementById("project-stop").addEventListener("click", async () => {
  if (!state.projectId) return;
  await api(`/api/projects/${state.projectId}/lead/stop`, { method: "POST", body: "{}" });
  const out = document.getElementById("project-lead-out");
  out.textContent = (out.textContent ? out.textContent + "\n" : "") + "Stop gevraagd. De leider stopt bij de volgende stap.";
});

document.getElementById("project-file").addEventListener("change", async (event) => {
  const file = event.target.files && event.target.files[0];
  if (!file || !state.projectId) return;
  const body = new FormData();
  body.append("file", file);
  const res = await fetch("/api/uploads", { method: "POST", body });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "Bestand lukte niet.");
  const projects = await api("/api/projects");
  const current = (projects.projects || []).find((item) => item.id === state.projectId);
  const files = [...((current && current.files) || []), { name: data.name, text: data.text }];
  await api("/api/projects", {
    method: "POST",
    body: JSON.stringify({
      id: state.projectId,
      name: document.getElementById("project-name").value,
      instructions: document.getElementById("project-instructions").value,
      memory_mode: document.getElementById("project-memory").value,
      files,
    }),
  });
  await refreshProjects();
});

async function refreshTasks() {
  const data = await api("/api/tasks");
  const list = document.getElementById("task-list");
  list.innerHTML = "";
  for (const task of data.tasks || []) {
    const item = document.createElement("li");
    item.textContent = `${task.text} · ${task.done ? "gedaan" : "gepland"}`;
    list.appendChild(item);
  }
}

async function refreshLibrary() {
  const data = await api("/api/library");
  const list = document.getElementById("library-list");
  list.innerHTML = "";
  for (const item of data.items || []) {
    const row = document.createElement("li");
    row.textContent = `${item.kind}: ${item.name}`;
    list.appendChild(row);
  }
}

document.getElementById("task-save").addEventListener("click", async () => {
  await api("/api/tasks", {
    method: "POST",
    body: JSON.stringify({
      text: document.getElementById("task-text").value,
      minutes: Number(document.getElementById("task-minutes").value || 30),
      repeat: document.getElementById("task-repeat").checked,
    }),
  });
  document.getElementById("task-text").value = "";
  await refreshTasks();
});

function paintEditor() {
  const text = document.getElementById("editor-body").value || "";
  const safe = text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  document.getElementById("editor-hl").innerHTML = safe
    .replace(/("[^"]*")/g, "<span style=\"color:#f0d7a2\">$1</span>")
    .replace(/(&lt;\/?[a-zA-Z0-9-]+)/g, "<span style=\"color:#8ee0c8\">$1</span>");
}

function showChatChanges(files) {
  const box = document.getElementById("chat-changes");
  const preview = document.getElementById("chat-preview");
  preview.hidden = false;
  document.querySelector(".chat-split").classList.add("with-preview");
  box.textContent = files.map((item) => `${item.kind}: ${item.path}`).join(" · ") || "Geen wijzigingen.";
}

async function loadBouw() {
  const msg = document.getElementById("bouw-msg");
  try {
    const data = await api("/api/bouw");
    document.getElementById("bouw-git").textContent = (data.git && data.git.text) || "Nog geen werkmap.";
    document.getElementById("bouw-terminal").textContent = (data.terminal || []).join("\n") || "Nog geen uitvoer.";
    document.getElementById("bouw-env").textContent = (data.env || []).length ? "Namen in .env: " + data.env.join(", ") : "Geen .env in de werkmap.";
    const db = document.getElementById("bouw-db");
    db.innerHTML = "";
    for (const name of data.databases || []) {
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = name;
      db.appendChild(opt);
    }
    const changes = document.getElementById("bouw-changes");
    const files = (data.changes && data.changes.files) || [];
    changes.textContent = files.length ? files.map((item) => `${item.kind}: ${item.path}`).join("\n") : "Geen open wijzigingen.";
    const parts = document.getElementById("bouw-parts");
    parts.innerHTML = "";
    for (const part of data.parts || []) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ghost";
      btn.textContent = part.name;
      btn.addEventListener("click", () => {
        const body = document.getElementById("editor-body");
        body.value = (body.value ? body.value + "\n" : "") + part.html;
        paintEditor();
      });
      parts.appendChild(btn);
    }
    if (data.preview && data.preview.url) setPreview(data.preview.url);
  } catch (e) {
    msg.textContent = e.message;
  }
}

function setPreview(url) {
  document.getElementById("bouw-frame").src = url;
  document.getElementById("chat-frame").src = url;
  document.getElementById("chat-preview").hidden = false;
  document.getElementById("preview-drag").hidden = false;
  document.querySelector(".chat-split").classList.add("with-preview");
}

async function bouwCall(path, body) {
  const msg = document.getElementById("bouw-msg");
  try {
    const data = await api(path, { method: "POST", body: JSON.stringify(body || {}) });
    await loadBouw();
    await loadEditor();
    return data;
  } catch (e) {
    msg.textContent = e.message;
    return null;
  }
}

document.getElementById("bouw-preview").addEventListener("click", async () => {
  const data = await bouwCall("/api/bouw/preview", {});
  if (data && data.url) setPreview(data.url + "?t=" + Date.now());
});
document.getElementById("bouw-preview-stop").addEventListener("click", () => bouwCall("/api/bouw/preview", { kind: "stop" }));
document.getElementById("bouw-desktop").addEventListener("click", () => {
  document.getElementById("bouw-frame").classList.remove("phone");
  document.getElementById("chat-frame").classList.remove("phone");
  document.querySelector(".bouw-preview").classList.remove("phone-frame");
});
document.getElementById("bouw-phone").addEventListener("click", () => {
  document.getElementById("bouw-frame").classList.add("phone");
  document.getElementById("chat-frame").classList.add("phone");
  document.querySelector(".bouw-preview").classList.add("phone-frame");
});
document.getElementById("bouw-shot").addEventListener("click", async () => {
  const phone = document.getElementById("bouw-frame").classList.contains("phone");
  const data = await bouwCall("/api/bouw/screenshot", { width: phone ? 390 : 1280 });
  if (!data) return;
  const img = document.getElementById("bouw-shot-img");
  img.hidden = false;
  img.src = data.url + "?t=" + Date.now();
});
for (const kind of ["website", "landing", "app"]) {
  document.getElementById("bouw-" + kind).addEventListener("click", () => bouwCall("/api/bouw/template", { kind, name: state.projectId || "" }));
}
document.getElementById("bouw-keep").addEventListener("click", () => bouwCall("/api/bouw/changes", { kind: "keep" }));
document.getElementById("bouw-revert").addEventListener("click", () => bouwCall("/api/bouw/changes", { kind: "revert" }));
document.getElementById("bouw-git-init").addEventListener("click", () => bouwCall("/api/bouw/git", { kind: "init" }));
document.getElementById("bouw-git-branch").addEventListener("click", () => bouwCall("/api/bouw/git", { kind: "branch", name: document.getElementById("bouw-branch").value }));
document.getElementById("bouw-git-commit").addEventListener("click", () => bouwCall("/api/bouw/git", { kind: "commit", text: document.getElementById("bouw-commit").value }));
function renderChoice(wrap, msg) {
  const box = document.createElement("div");
  box.className = "card choice-box";
  const diff = msg.choices.verschil || {};
  const lines = [...(diff.alleen_eerste || []).map((item) => "Eerste: " + item), ...(diff.alleen_tweede || []).map((item) => "Tweede: " + item)];
  box.innerHTML = `<strong>Twee antwoorden</strong><p class="hint"></p><div class="row"></div>`;
  box.querySelector(".hint").textContent = lines.length ? lines.join(" ") : "De antwoorden zeggen hetzelfde.";
  for (const [label, which] of [[msg.choices.eerste.label || "Eerste", "eerste"], [msg.choices.tweede.label || "Tweede", "tweede"]]) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ghost";
    btn.textContent = "Kies " + label;
    btn.addEventListener("click", async () => {
      await api(`/api/chats/${state.chatId}/choose`, { method: "POST", body: JSON.stringify({ message_id: msg.id, which }) });
      await openChat(state.chatId);
    });
    box.querySelector(".row").appendChild(btn);
  }
  wrap.appendChild(box);
}

function renderDelivery(wrap, report) {
  const box = document.createElement("div");
  box.className = "hint";
  const bad = (report.items || []).filter((item) => !item.ok);
  box.textContent = bad.length ? "Oplevering open: " + bad.map((item) => item.name + " (" + item.detail + ")").join(", ") : "Oplevering nagelopen: alles goed.";
  wrap.appendChild(box);
}

async function showDayStart() {
  const data = await api("/api/dagstart");
  const box = document.getElementById("day-start");
  if (!box) return;
  const jobs = (data.jobs || []).map((item) => item.name + (item.open && item.open.length ? ": " + item.open.join(", ") : "")).join(" · ");
  const waiting = (data.waiting || []).map((item) => item.title).join(", ");
  const failed = (data.failed || []).map((item) => item.title).join(", ");
  box.textContent = "Open klussen: " + (jobs || "geen") + ". Wacht op Hervat: " + (waiting || "geen") + ". Gisteren mislukt: " + (failed || "geen") + ".";
}

document.getElementById("look-screen").addEventListener("click", async () => {
  const data = await api("/api/screen", { method: "POST", body: "{}" });
  const note = [data.title, data.text || data.detail].filter(Boolean).join("\n");
  els.input.value = (els.input.value ? els.input.value + "\n\n" : "") + "Dit staat op het scherm:\n" + note;
  els.input.focus();
});

let servicehubDraftId = "";
let servicehubSourceId = "";

function renderServiceHubList(items) {
  const list = document.getElementById("servicehub-list");
  list.innerHTML = "";
  (items || []).forEach((item) => {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ghost";
    const when = item.when ? item.when + " · " : "";
    btn.textContent = when + (item.preview || item.subject || item.id);
    btn.addEventListener("click", () => {
      servicehubSourceId = item.id || "";
      document.getElementById("servicehub-incoming").value = [item.subject, item.from, item.preview].filter(Boolean).join("\n");
    });
    li.appendChild(btn);
    list.appendChild(li);
  });
}

document.getElementById("servicehub-open").addEventListener("click", async () => {
  const card = document.getElementById("servicehub-card");
  card.hidden = false;
  try {
    const status = await api("/api/servicehub");
    document.getElementById("servicehub-msg").textContent = status.detail || "";
    document.getElementById("servicehub-persona").value = status.persona || "saskia";
  } catch (e) {
    document.getElementById("servicehub-msg").textContent = e.message;
  }
});

document.getElementById("servicehub-load").addEventListener("click", async () => {
  const msg = document.getElementById("servicehub-msg");
  try {
    const channel = document.getElementById("servicehub-channel").value;
    const data = await api("/api/servicehub/berichten?channel=" + encodeURIComponent(channel));
    renderServiceHubList(data.items || []);
    msg.textContent = (data.items || []).length
      ? "Berichten uit ServiceHub. Kies er een, maak daarna het concept."
      : "Geen berichten gevonden in ServiceHub voor dit kanaal.";
  } catch (e) {
    msg.textContent = e.message;
  }
});

document.getElementById("servicehub-draft").addEventListener("click", async () => {
  const msg = document.getElementById("servicehub-msg");
  try {
    const data = await api("/api/servicehub/concept", {
      method: "POST",
      body: JSON.stringify({
        incoming: document.getElementById("servicehub-incoming").value,
        channel: document.getElementById("servicehub-channel").value,
        persona: document.getElementById("servicehub-persona").value,
        source_id: servicehubSourceId,
      }),
    });
    servicehubDraftId = data.id || "";
    document.getElementById("servicehub-customer").textContent = data.customer || "";
    document.getElementById("servicehub-draft-body").textContent = data.draft || "";
    msg.textContent = data.needs_yes
      ? "Klanttekst staat eerst. Er gaat niets weg zonder ja."
      : "Automatisch versturen staat aan. Controleer de klanttekst.";
  } catch (e) {
    msg.textContent = e.message;
  }
});

document.getElementById("servicehub-yes").addEventListener("click", async () => {
  const msg = document.getElementById("servicehub-msg");
  if (!servicehubDraftId) return;
  try {
    const data = await api("/api/servicehub/akkoord", {
      method: "POST",
      body: JSON.stringify({ id: servicehubDraftId, yes: true }),
    });
    msg.textContent = data.detail || "Ja ontvangen.";
  } catch (e) {
    msg.textContent = e.message;
  }
});

document.getElementById("servicehub-no").addEventListener("click", async () => {
  const msg = document.getElementById("servicehub-msg");
  if (!servicehubDraftId) return;
  try {
    const data = await api("/api/servicehub/akkoord", {
      method: "POST",
      body: JSON.stringify({ id: servicehubDraftId, yes: false }),
    });
    msg.textContent = data.detail || "Nee ontvangen.";
  } catch (e) {
    msg.textContent = e.message;
  }
});

document.getElementById("servicehub-send").addEventListener("click", async () => {
  const msg = document.getElementById("servicehub-msg");
  if (!servicehubDraftId) return;
  try {
    const data = await api("/api/servicehub/verstuur", {
      method: "POST",
      body: JSON.stringify({ id: servicehubDraftId }),
    });
    msg.textContent = data.detail || "Er is niets verstuurd.";
  } catch (e) {
    msg.textContent = e.message;
  }
});

document.getElementById("split-answer").addEventListener("click", async () => {
  const chat = await api(`/api/chats/${state.chatId}`);
  const last = [...(chat.messages || [])].reverse().find((msg) => msg.role === "assistant");
  if (!last) return;
  const data = await api("/api/split", { method: "POST", body: JSON.stringify({ text: last.content || "" }) });
  const box = document.getElementById("delivery-report");
  if (box) box.textContent = "Klanttekst: " + data.customer;
  els.input.value = data.customer || "";
});

document.getElementById("bouw-oplevering").addEventListener("click", async () => {
  const data = await bouwCall("/api/bouw/oplevering", { project_id: state.projectId || "" });
  const list = document.getElementById("bouw-check-list");
  list.innerHTML = "";
  for (const item of (data && data.items) || []) {
    const row = document.createElement("li");
    row.textContent = `${item.ok ? "Goed" : "Open"}: ${item.name}. ${item.detail}`;
    list.appendChild(row);
  }
});

document.getElementById("bouw-check").addEventListener("click", async () => {
  const data = await bouwCall("/api/bouw/check", {});
  const list = document.getElementById("bouw-check-list");
  list.innerHTML = "";
  for (const item of (data && data.items) || []) {
    const row = document.createElement("li");
    row.textContent = `${item.ok ? "Goed" : "Open"}: ${item.name}. ${item.detail}`;
    list.appendChild(row);
  }
});
document.getElementById("bouw-db-open").addEventListener("click", async () => {
  const data = await bouwCall("/api/bouw/data", { database: document.getElementById("bouw-db").value });
  document.getElementById("bouw-db-out").textContent = data ? JSON.stringify(data, null, 2) : "";
});
document.getElementById("bouw-stage").addEventListener("click", async () => {
  const data = await bouwCall("/api/bouw/stage", { name: "site" });
  if (data) document.getElementById("bouw-msg").textContent = "Staging staat in " + data.path;
});
document.getElementById("bouw-publish").addEventListener("click", async () => {
  if (!window.confirm("Zet deze lokale staging naar de gekozen productiemap?")) return;
  const data = await bouwCall("/api/bouw/publish", { path: document.getElementById("bouw-prod").value, confirm: true });
  if (data) document.getElementById("bouw-msg").textContent = "Productie staat in " + data.path;
});
document.getElementById("brand-save").addEventListener("click", async () => {
  if (!state.projectId) {
    document.getElementById("bouw-msg").textContent = "Kies eerst een project.";
    return;
  }
  const current = ((await api("/api/projects")).projects || []).find((item) => item.id === state.projectId) || {};
  await api("/api/projects", {
    method: "POST",
    body: JSON.stringify({
      id: state.projectId,
      name: current.name || document.getElementById("project-name").value || "Project",
      instructions: current.instructions || "",
      memory_mode: current.memory_mode || "default",
      files: current.files || [],
      brand_name: document.getElementById("brand-name").value,
      brand_color: document.getElementById("brand-color").value,
      brand_font: document.getElementById("brand-font").value,
      brand_tone: document.getElementById("brand-tone").value,
    }),
  });
  document.getElementById("bouw-msg").textContent = "Huisstijl bewaard.";
});
document.getElementById("editor-zoek-run").addEventListener("click", async () => {
  const data = await api("/api/bouw/zoek?q=" + encodeURIComponent(document.getElementById("editor-zoek").value));
  const box = document.getElementById("editor-files");
  box.innerHTML = "";
  for (const hit of data.hits || []) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ghost";
    btn.textContent = hit.path;
    btn.addEventListener("click", () => openEditorFile(hit.path));
    box.appendChild(btn);
  }
});
document.getElementById("editor-open-chat").addEventListener("click", () => {
  const path = document.getElementById("editor-path").textContent;
  if (!path || path === "Kies een bestand." || path === "Kies links een bestand.") return;
  showView("chat");
  els.input.value = `${els.input.value} @${path}`.trim();
});
document.getElementById("chat-preview-open").addEventListener("click", async () => {
  const data = await api("/api/bouw/preview", { method: "POST", body: "{}" });
  if (data.url) setPreview(data.url + "?t=" + Date.now());
});
document.getElementById("chat-preview-close").addEventListener("click", () => {
  document.getElementById("chat-preview").hidden = true;
  document.getElementById("preview-drag").hidden = true;
  document.querySelector(".chat-split").classList.remove("with-preview");
});

function rememberSize(key, value) {
  localStorage.setItem(key, String(Math.round(value)));
}

function dragSplit(handle, onMove) {
  if (!handle) return;
  handle.addEventListener("pointerdown", (event) => {
    event.preventDefault();
    handle.setPointerCapture(event.pointerId);
    const move = (next) => onMove(next.clientX);
    const stop = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", stop);
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", stop);
  });
}

const savedRail = Number(localStorage.getItem("vit-rail-width") || 248);
document.documentElement.style.setProperty("--rail", `${Math.min(360, Math.max(200, savedRail))}px`);
const savedPreview = Number(localStorage.getItem("vit-preview-width") || 38);
document.documentElement.style.setProperty("--preview", `${Math.min(58, Math.max(26, savedPreview))}%`);
const savedCode = Number(localStorage.getItem("vit-code-width") || 52);
document.documentElement.style.setProperty("--code", `${Math.min(70, Math.max(32, savedCode))}%`);

dragSplit(document.getElementById("rail-drag"), (x) => {
  const width = Math.min(360, Math.max(200, x - 10));
  document.documentElement.style.setProperty("--rail", `${width}px`);
  rememberSize("vit-rail-width", width);
});
dragSplit(document.getElementById("preview-drag"), (x) => {
  const stage = document.querySelector(".stage").getBoundingClientRect();
  const pct = Math.min(58, Math.max(26, ((stage.right - x) / stage.width) * 100));
  document.documentElement.style.setProperty("--preview", `${pct}%`);
  rememberSize("vit-preview-width", pct);
});
dragSplit(document.getElementById("bouw-drag"), (x) => {
  const split = document.querySelector(".bouw-split").getBoundingClientRect();
  const pct = Math.min(70, Math.max(32, ((x - split.left) / split.width) * 100));
  document.documentElement.style.setProperty("--code", `${pct}%`);
  rememberSize("vit-code-width", pct);
});

const pinDrop = document.getElementById("pin-drop");
pinDrop.addEventListener("dragover", (event) => event.preventDefault());
pinDrop.addEventListener("drop", async (event) => {
  event.preventDefault();
  const id = event.dataTransfer.getData("text/chat");
  if (!id) return;
  await api(`/api/chats/${id}`, { method: "PATCH", body: JSON.stringify({ pinned: true }) });
  await refreshChats();
});

async function openSearch() {
  const dialog = document.getElementById("zoekvenster");
  dialog.showModal();
  document.getElementById("zoek-alles").focus();
  await runSearch();
}

async function runSearch() {
  const query = document.getElementById("zoek-alles").value.trim().toLowerCase();
  const box = document.getElementById("zoek-hits");
  box.innerHTML = "";
  const add = (label, action) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ghost";
    btn.textContent = label;
    btn.addEventListener("click", async () => {
      document.getElementById("zoekvenster").close();
      await action();
    });
    box.appendChild(btn);
  };
  const chats = (await api("/api/chats" + (query ? "?q=" + encodeURIComponent(query) : ""))).chats || [];
  for (const chat of chats.slice(0, 8)) add("Gesprek: " + (chat.title || "Nieuwe chat"), () => openChat(chat.id));
  if (query) {
    try {
      const files = await api("/api/bouw/zoek?q=" + encodeURIComponent(query));
      for (const hit of (files.hits || []).slice(0, 8)) {
        add("Bestand: " + hit.path, async () => {
          showView("editor");
          await openEditorFile(hit.path);
        });
      }
    } catch (_) {}
  }
  const settings = [
    ["Instellingen: werkmap", () => document.getElementById("open-settings").click()],
    ["Instellingen: project", () => document.getElementById("open-settings").click()],
    ["Bouwen", () => showView("editor")],
    ["Handleiding", () => showView("help")],
  ];
  for (const [label, action] of settings) {
    if (!query || label.toLowerCase().includes(query)) add(label, action);
  }
}

document.getElementById("open-zoek").addEventListener("click", () => openSearch());
document.getElementById("zoek-alles").addEventListener("input", () => runSearch());

function panelKey(el, index) {
  return (el.closest("section")?.id || "app") + ":" + (el.querySelector("summary")?.textContent || index);
}

function rememberPanels() {
  const open = [];
  document.querySelectorAll("details.fold, details.chat-group").forEach((el, index) => {
    const key = panelKey(el, index);
    el.dataset.panel = key;
    if (el.open) open.push(key);
    el.addEventListener("toggle", () => {
      const current = JSON.parse(localStorage.getItem("vit-panels") || "[]");
      const next = current.filter((item) => item !== key);
      if (el.open) next.push(key);
      localStorage.setItem("vit-panels", JSON.stringify(next));
    });
  });
  const saved = JSON.parse(localStorage.getItem("vit-panels") || "[]");
  document.querySelectorAll("details.fold, details.chat-group").forEach((el) => {
    if (saved.includes(el.dataset.panel)) el.open = true;
  });
}

function optionsOf(id) {
  return [...document.getElementById(id).options].map((opt) => [opt.value, opt.textContent]);
}

const START_LOGINS = [
  ["claude", "Claude"],
  ["codex", "ChatGPT"],
  ["cursor", "Cursor"],
  ["gemini", "Gemini"],
  ["grok", "Grok"],
];

const TOUR = [
  {
    title: "Werkmap",
    text: "In welke map mag de app werken? Chat en Bouwen gebruiken deze map.",
    fields: [{ key: "workspace", label: "Map", folder: "Kies de werkmap" }],
  },
  {
    title: "Model",
    text: "De app antwoordt met de lokale modellen op deze Mac. Auto kiest per vraag.",
    fields: [{ key: "model", label: "Model", options: () => optionsOf("model-pick"), fallback: "auto" }],
    logins: true,
  },
  {
    title: "Chat",
    text: "Hoe wil je gesprekken beginnen?",
    fields: [
      { key: "style", label: "Stijl", options: () => optionsOf("style-pick"), fallback: "gewoon" },
      { key: "custom_style", label: "Eigen stijl", area: true, placeholder: "Beschrijf je eigen schrijfstijl." },
      { key: "work_mode", label: "Modus", options: () => optionsOf("work-mode"), fallback: "agent" },
      { key: "instructions", label: "Vaste instructies", area: true, placeholder: "Bijvoorbeeld: antwoord in het Nederlands." },
    ],
  },
  {
    title: "Bouwen",
    text: "Hoe wil je Bouwen gebruiken?",
    fields: [
      { key: "preview", label: "Preview", options: () => [["desktop", "Desktop"], ["phone", "Telefoon"]], fallback: "desktop" },
      { key: "view", label: "App opent op", options: () => [["chat", "Chat"], ["editor", "Bouwen"]], fallback: "chat" },
    ],
  },
  {
    title: "Thema",
    text: "Welk thema wil je? Auto volgt je Mac.",
    fields: [{ key: "theme", label: "Thema", options: () => optionsOf("theme-pick"), fallback: "auto" }],
  },
];
let tourAt = 0;
let startAnswers = {};
let loginTimer = null;
let loginBusy = false;
let loginAgain = false;
const loginWaiting = new Map();

function useModel(id) {
  if (id && [...els.pick.options].some((o) => o.value === id)) els.pick.value = id;
}

function applyStart(answers) {
  startAnswers = answers || {};
  if (startAnswers.theme) window.vitTheme.use(startAnswers.theme);
  useModel(startAnswers.model);
  if (startAnswers.style) document.getElementById("style-pick").value = startAnswers.style;
  if (startAnswers.work_mode) document.getElementById("work-mode").value = startAnswers.work_mode;
  if (startAnswers.workspace) document.getElementById("workspace").value = startAnswers.workspace;
  if (startAnswers.preview === "phone") document.getElementById("bouw-phone").click();
  if (startAnswers.preview === "desktop") document.getElementById("bouw-desktop").click();
}

function tourError(message) {
  const out = document.getElementById("tour-error");
  out.textContent = message || "";
  out.hidden = !message;
}

async function browseFolder(input, prompt) {
  const data = await api("/api/folder", { method: "POST", body: JSON.stringify({ start: input.value, prompt }) });
  if (data.path) input.value = data.path;
  return data.path;
}

function tourField(field) {
  const wrap = document.createElement("div");
  wrap.className = "tour-field";
  const label = document.createElement("label");
  label.textContent = field.label;
  label.htmlFor = "tour-" + field.key;
  let input;
  if (field.options) {
    input = document.createElement("select");
    for (const [value, text] of field.options()) {
      const opt = document.createElement("option");
      opt.value = value;
      opt.textContent = text;
      input.appendChild(opt);
    }
    const wanted = startAnswers[field.key] || field.fallback;
    if ([...input.options].some((o) => o.value === wanted)) input.value = wanted;
  } else if (field.area) {
    input = document.createElement("textarea");
    input.rows = 2;
    input.placeholder = field.placeholder || "";
    input.value = startAnswers[field.key] || "";
  } else {
    input = document.createElement("input");
    input.type = "text";
    input.value = startAnswers[field.key] || (field.key === "workspace" ? startAnswers.suggested_workspace : "") || "";
  }
  input.id = "tour-" + field.key;
  input.dataset.key = field.key;
  if (field.key === "theme") input.addEventListener("change", () => window.vitTheme.use(input.value));
  wrap.appendChild(label);
  if (!field.folder) {
    wrap.appendChild(input);
    return wrap;
  }
  const row = document.createElement("div");
  row.className = "tour-folder";
  const browse = document.createElement("button");
  browse.type = "button";
  browse.className = "ghost";
  browse.id = "tour-browse-" + field.key;
  browse.textContent = "Bladeren";
  browse.addEventListener("click", async () => {
    browse.disabled = true;
    tourError("");
    try {
      const path = await browseFolder(input, field.folder);
      if (path) applyStart(await api("/api/start", { method: "POST", body: JSON.stringify({ [field.key]: path }) }));
    } catch (err) {
      tourError(err.message);
    } finally {
      browse.disabled = false;
    }
  });
  row.append(input, browse);
  wrap.appendChild(row);
  return wrap;
}

function loginInfo(name) {
  const cli = state.cli || {};
  if (name === "gemini" && cli.antigravity?.binary) return cli.antigravity;
  return cli[name] || {};
}

function loginText(name, info) {
  if (info.available) return "ingelogd";
  if (info.detail === "uitgezet") return "uitgezet";
  if (loginWaiting.has(name)) return "Rond het inloggen af. Daarna komt VIT AI system vanzelf terug.";
  if (name === "grok") return "niet ingelogd. De Grok CLI heeft een eigen login, los van Cursor.";
  return "niet ingelogd";
}

function hintLine(text, id) {
  const line = document.createElement("p");
  line.className = "hint";
  if (id) line.id = id;
  line.textContent = text;
  return line;
}

function tourLocal() {
  const local = (state.models || []).filter((model) => model.local);
  const box = document.createElement("div");
  box.className = "tour-local";
  box.id = "tour-local";
  box.appendChild(hintLine(local.length
    ? "Lokale modellen klaar: " + local.map((model) => model.label).join(", ")
    : state.localRuntime === false
      ? "Er draait nu geen lokaal model."
      : "De app zet een lokaal model klaar."));
  if (state.connections?.length) box.appendChild(hintLine("Koppelingen van de app: " + state.connections.join(", ")));
  return box;
}

function tourLogins() {
  const list = document.createElement("div");
  list.className = "tour-logins";
  list.id = "tour-logins";
  const use = startAnswers.use_cli || {};
  const present = START_LOGINS.filter(([name]) => loginInfo(name).binary);
  if (!present.length) return list;
  list.appendChild(hintLine("Abonnementen die al op deze Mac staan. Deze zijn optioneel."));
  for (const [name, title] of present) {
    const info = loginInfo(name);
    if (info.available) loginWaiting.delete(name);
    const row = document.createElement("div");
    row.className = "tour-login";
    row.dataset.login = name;
    const label = document.createElement("label");
    label.className = "check";
    const box = document.createElement("input");
    box.type = "checkbox";
    box.dataset.cli = name;
    box.checked = use[name] !== false;
    box.addEventListener("change", async () => {
      tourError("");
      try {
        await api("/api/start", { method: "POST", body: JSON.stringify({ use_cli: { [name]: box.checked } }) });
        startAnswers.use_cli = { ...(startAnswers.use_cli || {}), [name]: box.checked };
        await checkLogins();
      } catch (err) {
        tourError(err.message);
      }
    });
    label.append(box, " " + title);
    const detail = document.createElement("span");
    detail.className = "hint";
    detail.textContent = loginText(name, info);
    row.append(label, detail);
    if (!info.available && info.detail !== "uitgezet") {
      const login = document.createElement("button");
      login.type = "button";
      login.className = "ghost";
      login.textContent = "Inloggen";
      login.addEventListener("click", async () => {
        tourError("");
        try {
          await api("/api/start/login", { method: "POST", body: JSON.stringify({ name }) });
          loginWaiting.set(name, Date.now());
          detail.textContent = loginText(name, info);
          watchLogins();
        } catch (err) {
          tourError(err.message);
        }
      });
      row.appendChild(login);
    }
    list.appendChild(row);
  }
  const again = document.createElement("button");
  again.type = "button";
  again.className = "ghost";
  again.id = "tour-refresh";
  again.textContent = "Vernieuwen";
  again.addEventListener("click", async () => {
    again.disabled = true;
    tourError("");
    try {
      await checkLogins();
    } catch (err) {
      tourError(err.message);
    } finally {
      again.disabled = false;
    }
  });
  list.appendChild(again);
  return list;
}

function onModelStep() {
  return !document.getElementById("rondleiding").hidden && Boolean(TOUR[tourAt]?.logins);
}

function loginSignature() {
  const cli = Object.entries(state.cli || {}).map(([name, info]) => name + ":" + info.available + ":" + info.detail + ":" + info.binary);
  const models = (state.models || []).map((model) => model.id);
  return JSON.stringify([cli, models, state.connections || [], state.localRuntime]);
}

async function checkLogins() {
  if (loginBusy) {
    loginAgain = true;
    return;
  }
  loginBusy = true;
  try {
    const before = loginSignature();
    const data = await api("/api/start/logins", { method: "POST", body: "{}" });
    state.cli = data.cli || {};
    state.models = data.models || [];
    state.connections = data.connections || [];
    state.localRuntime = data.local_runtime;
    if (loginSignature() === before) return;
    const current = els.pick.value || "auto";
    els.pick.innerHTML = `<option value="auto">Auto</option>`;
    for (const model of state.models) els.pick.appendChild(new Option(model.label, model.id));
    useModel(current);
    if (!onModelStep()) return;
    const pick = document.getElementById("tour-model");
    const chosen = pick.value;
    pick.innerHTML = "";
    for (const [value, text] of optionsOf("model-pick")) pick.appendChild(new Option(text, value));
    pick.value = [...pick.options].some((o) => o.value === chosen) ? chosen : "auto";
    document.getElementById("tour-local").replaceWith(tourLocal());
    document.getElementById("tour-logins").replaceWith(tourLogins());
  } finally {
    loginBusy = false;
    if (loginAgain) {
      loginAgain = false;
      await checkLogins();
    }
  }
}

function stopWatchingLogins() {
  clearTimeout(loginTimer);
  loginTimer = null;
}

function watchLogins() {
  stopWatchingLogins();
  for (const [name, since] of loginWaiting) {
    if (loginInfo(name).available || Date.now() - since > 600000) loginWaiting.delete(name);
  }
  if (!onModelStep()) {
    if (!loginWaiting.size) return;
    loginTimer = setTimeout(async () => {
      await checkLogins().catch(() => {});
      watchLogins();
    }, 3000);
    return;
  }
  const waiting = START_LOGINS.some(([name]) => {
    const info = loginInfo(name);
    return info.binary && !info.available && info.detail !== "uitgezet";
  });
  const noLocal = !(state.models || []).some((model) => model.local) && state.localRuntime !== false;
  if (!waiting && !noLocal) return;
  loginTimer = setTimeout(async () => {
    if (!onModelStep()) return;
    await checkLogins().catch(() => {});
    watchLogins();
  }, loginWaiting.size ? 3000 : 8000);
}

function recheckLogins() {
  if (onModelStep() || loginWaiting.size) checkLogins().catch(() => {});
}
window.addEventListener("focus", recheckLogins);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) recheckLogins();
});

function showTour() {
  const step = TOUR[tourAt];
  stopWatchingLogins();
  document.getElementById("rondleiding").hidden = false;
  document.getElementById("tour-step").textContent = `Stap ${tourAt + 1} van ${TOUR.length}`;
  document.getElementById("tour-title").textContent = step.title;
  document.getElementById("tour-text").textContent = step.text;
  tourError("");
  document.getElementById("tour-next").textContent = tourAt === TOUR.length - 1 ? "Klaar" : "Volgende";
  const box = document.getElementById("tour-fields");
  box.innerHTML = "";
  if (step.logins) box.appendChild(tourLocal());
  for (const field of step.fields) box.appendChild(tourField(field));
  if (step.logins) {
    box.appendChild(tourLogins());
    checkLogins().catch(() => {}).finally(watchLogins);
  } else if (loginWaiting.size) {
    watchLogins();
  }
  const style = document.getElementById("tour-style");
  const custom = document.getElementById("tour-custom_style");
  if (style && custom) {
    const toggle = () => { custom.parentElement.hidden = style.value !== "eigen"; };
    style.addEventListener("change", toggle);
    toggle();
  }
  const first = box.querySelector("[data-key]");
  if (first) first.focus();
}

async function saveTourStep() {
  const payload = {};
  for (const input of document.querySelectorAll("#tour-fields [data-key]")) payload[input.dataset.key] = input.value;
  if ("workspace" in payload && !payload.workspace.trim()) throw new Error("Kies eerst een map.");
  const logins = [...document.querySelectorAll("#tour-fields [data-cli]")];
  if (logins.length) payload.use_cli = Object.fromEntries(logins.map((box) => [box.dataset.cli, box.checked]));
  applyStart(await api("/api/start", { method: "POST", body: JSON.stringify(payload) }));
}

async function startTour() {
  try {
    const answers = await api("/api/start");
    applyStart(answers);
    if (!answers.done) {
      tourAt = 0;
      showTour();
    } else if (answers.view === "editor") {
      showView("editor");
    }
  } catch (_) {}
}

async function endTour() {
  document.getElementById("rondleiding").hidden = true;
  watchLogins();
  try {
    applyStart(await api("/api/start", { method: "POST", body: JSON.stringify({ done: true }) }));
    if (startAnswers.view === "editor") showView("editor");
    await refreshStatus();
    useModel(startAnswers.model);
  } catch (_) {}
}

document.getElementById("tour-skip").addEventListener("click", endTour);
document.getElementById("tour-next").addEventListener("click", async () => {
  const next = document.getElementById("tour-next");
  next.disabled = true;
  try {
    await saveTourStep();
    tourAt += 1;
    if (tourAt >= TOUR.length) await endTour();
    else showTour();
  } catch (err) {
    tourError(err.message);
  } finally {
    next.disabled = false;
  }
});
document.getElementById("tour-fields").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && event.target.matches("input[type=text]")) {
    event.preventDefault();
    document.getElementById("tour-next").click();
  }
});

document.getElementById("workspace-browse").addEventListener("click", async () => {
  const msg = document.getElementById("settings-msg");
  try {
    const path = await browseFolder(document.getElementById("workspace"), "Kies de werkmap");
    if (!path) return;
    startAnswers = await api("/api/start", { method: "POST", body: JSON.stringify({ workspace: path }) });
    msg.textContent = "Werkmap bewaard.";
    await refreshStatus();
  } catch (err) {
    msg.textContent = err.message;
  }
});
document.getElementById("kennis-browse").addEventListener("click", async () => {
  try {
    await browseFolder(document.getElementById("kennis-map"), "Kies de map voor de kennisbank");
  } catch (err) {
    document.getElementById("kennis-out").textContent = err.message;
  }
});
document.getElementById("tour-again").addEventListener("click", async () => {
  els.settings.close();
  applyStart(await api("/api/start"));
  tourAt = 0;
  showTour();
});

document.getElementById("bouw-terminal-run").addEventListener("click", async () => {
  const cmd = document.getElementById("bouw-terminal-cmd").value;
  try {
    const data = await api("/api/terminal", { method: "POST", body: JSON.stringify({ command: cmd }) });
    document.getElementById("bouw-terminal").textContent = data.text || "";
  } catch (e) {
    document.getElementById("bouw-terminal").textContent = e.message;
  }
});

async function loadKoppelingen() {
  const box = document.getElementById("koppelingen-state");
  try {
    const data = await api("/api/koppelingen");
    const lines = [];
    (data.cli || []).filter((item) => item.present).forEach((item) => lines.push(item.name + ": " + item.detail + (!item.ready && item.login ? " (" + item.login + ")" : "")));
    lines.push("MCP: " + ((data.mcp || []).map((item) => item.name).join(", ") || "geen"));
    lines.push("SSH: " + ((data.ssh_hosts || []).slice(0, 12).join(", ") || "geen"));
    if ((data.needs_login || []).length) lines.push("Optioneel inloggen: " + data.needs_login.join(", "));
    if (data.github_mcp) lines.push("GitHub MCP: binary aanwezig");
    lines.push("Office365 MCP: " + (data.office365 ? "startbestand aanwezig" : "geen startbestand"));
    (data.systems || []).forEach((item) => {
      lines.push(item.name + ": " + (item.ready ? "klaar" : "los") + (item.missing && item.missing.length ? " (" + item.missing.join(", ") + ")" : ""));
    });
    box.textContent = lines.join("\n");
    const systeem = document.getElementById("systeem-id");
    if (systeem) {
      systeem.innerHTML = "";
      (data.systems || []).forEach((item) => {
        const opt = document.createElement("option");
        opt.value = item.id;
        opt.textContent = item.name;
        systeem.appendChild(opt);
      });
    }
    const mcp = document.getElementById("mcp-server");
    mcp.innerHTML = "";
    (data.mcp || []).forEach((item) => {
      const opt = document.createElement("option");
      opt.value = item.name;
      opt.textContent = item.source + ": " + item.name;
      mcp.appendChild(opt);
    });
    const ssh = document.getElementById("ssh-host");
    ssh.innerHTML = "";
    (data.ssh_hosts || []).forEach((host) => {
      const opt = document.createElement("option");
      opt.value = host;
      opt.textContent = host;
      ssh.appendChild(opt);
    });
  } catch (e) {
    box.textContent = e.message;
  }
}

document.getElementById("koppelingen-refresh").addEventListener("click", loadKoppelingen);
document.getElementById("open-settings").addEventListener("click", loadKoppelingen);
document.getElementById("mcp-tools").addEventListener("click", async () => {
  const out = document.getElementById("koppelingen-out");
  try {
    const data = await api("/api/mcp/tools", {
      method: "POST",
      body: JSON.stringify({ server: document.getElementById("mcp-server").value }),
    });
    out.textContent = (data.tools || []).map((item) => item.name).join("\n") || "Geen tools.";
  } catch (e) {
    out.textContent = e.message;
  }
});
document.getElementById("chrome-lijst").addEventListener("click", async () => {
  const out = document.getElementById("koppelingen-out");
  try {
    const data = await api("/api/chrome");
    out.textContent = (data.pages || []).map((item) => (item.host || "") + (item.path || "")).join("\n") || "Geen tabbladen.";
  } catch (e) {
    out.textContent = e.message;
  }
});
document.getElementById("chrome-lees").addEventListener("click", async () => {
  const out = document.getElementById("koppelingen-out");
  try {
    const data = await api("/api/chrome", {
      method: "POST",
      body: JSON.stringify({ actie: "lees", tab: document.getElementById("chrome-tab").value }),
    });
    out.textContent = (data.host || "") + "\n" + (data.title || "") + "\n" + (data.text || "");
  } catch (e) {
    out.textContent = e.message;
  }
});
document.getElementById("ssh-run").addEventListener("click", async () => {
  const out = document.getElementById("koppelingen-out");
  try {
    const data = await api("/api/ssh", {
      method: "POST",
      body: JSON.stringify({
        host: document.getElementById("ssh-host").value,
        command: document.getElementById("ssh-cmd").value,
      }),
    });
    out.textContent = data.text || "";
  } catch (e) {
    out.textContent = e.message;
  }
});
async function loadSystemen() {
  const box = document.getElementById("systemen-state");
  if (!box) return;
  try {
    const data = await api("/api/systemen/status", { method: "POST", body: JSON.stringify({ systeem: "" }) });
    box.textContent = (data.systems || []).map((item) => item.name + ": " + (item.detail || "")).join("\n");
  } catch (e) {
    box.textContent = e.message;
  }
}
const systemenRefresh = document.getElementById("systemen-refresh");
if (systemenRefresh) systemenRefresh.addEventListener("click", loadSystemen);
const systeemZoek = document.getElementById("systeem-zoek-run");
if (systeemZoek) {
  systeemZoek.addEventListener("click", async () => {
    const out = document.getElementById("systemen-out");
    try {
      const data = await api("/api/systemen/zoek", {
        method: "POST",
        body: JSON.stringify({
          systeem: document.getElementById("systeem-id").value,
          query: document.getElementById("systeem-zoek").value,
        }),
      });
      const items = data.items || [];
      out.textContent = items.map((item) => (typeof item === "string" ? item : (item.name || item.id || JSON.stringify(item)))).join("\n") || "Niets gevonden.";
    } catch (e) {
      out.textContent = e.message;
    }
  });
}
const systeemLijst = document.getElementById("systeem-lijst-run");
if (systeemLijst) {
  systeemLijst.addEventListener("click", async () => {
    const out = document.getElementById("systemen-out");
    try {
      const data = await api("/api/systemen/werk", {
        method: "POST",
        body: JSON.stringify({
          systeem: document.getElementById("systeem-id").value,
          actie: "lijst",
          query: document.getElementById("systeem-zoek").value,
        }),
      });
      const items = data.items || data.systems || [];
      out.textContent = items.map((item) => (typeof item === "string" ? item : (item.name || item.title || item.domain || item.store || JSON.stringify(item)))).join("\n") || (data.detail || "Niets gevonden.");
    } catch (e) {
      out.textContent = e.message;
    }
  });
}
const systeemWerk = document.getElementById("systeem-werk-run");
if (systeemWerk) {
  systeemWerk.addEventListener("click", async () => {
    const out = document.getElementById("systemen-out");
    try {
      const data = await api("/api/systemen/werk", {
        method: "POST",
        body: JSON.stringify({
          systeem: document.getElementById("systeem-id").value,
          actie: document.getElementById("systeem-actie").value || "status",
          query: document.getElementById("systeem-zoek").value,
          ja: document.getElementById("systeem-ja").checked,
        }),
      });
      out.textContent = JSON.stringify(data, null, 2);
    } catch (e) {
      out.textContent = e.message;
    }
  });
}

function openAppWindow(url, name) {
  window.open(url, name, "width=1040,height=780");
}

document.getElementById("open-chat-window").addEventListener("click", async () => {
  const chatId = state.chatId || (await ensureChat());
  openAppWindow("/venster?soort=chat&id=" + encodeURIComponent(chatId), "chat-" + chatId);
});
document.getElementById("open-project-window").addEventListener("click", () => {
  const projectId = state.projectId || "";
  const url = projectId
    ? "/venster?soort=project&id=" + encodeURIComponent(projectId)
    : "/venster?soort=project";
  openAppWindow(url, projectId ? "project-" + projectId : "projecten");
});
document.getElementById("open-design-window").addEventListener("click", () => {
  openAppWindow("/venster?soort=ontwerp", "ontwerp");
});

async function answerYes(ja) {
  const card = document.getElementById("yes-card");
  const pendingId = card.dataset.pending || "";
  if (!state.chatId || !pendingId) return;
  const data = await api(`/api/chats/${state.chatId}/tool-ja`, {
    method: "POST",
    body: JSON.stringify({ id: pendingId, ja }),
  });
  card.hidden = true;
  card.dataset.pending = "";
  addMessage({ role: "assistant", content: data.text || "" });
}
document.getElementById("yes-allow").addEventListener("click", () => answerYes(true));
document.getElementById("yes-deny").addEventListener("click", () => answerYes(false));

const kennisIndex = document.getElementById("kennis-index");
if (kennisIndex) {
  kennisIndex.addEventListener("click", async () => {
    const out = document.getElementById("kennis-out");
    try {
      const data = await api("/api/kennis/index", {
        method: "POST",
        body: JSON.stringify({
          map: document.getElementById("kennis-map").value,
          project_id: state.projectId || "",
        }),
      });
      out.textContent = (data.detail || "") + " Stukken: " + (data.stukken || 0);
    } catch (err) {
      out.textContent = err.message;
    }
  });
}
const kennisZoek = document.getElementById("kennis-zoek");
if (kennisZoek) {
  kennisZoek.addEventListener("click", async () => {
    const out = document.getElementById("kennis-out");
    try {
      const data = await api("/api/kennis/zoek", {
        method: "POST",
        body: JSON.stringify({
          query: document.getElementById("kennis-vraag").value,
          map: document.getElementById("kennis-map").value,
          project_id: state.projectId || "",
        }),
      });
      out.textContent = (data.hits || []).map((hit) => hit.pad + ": " + hit.passage).join("\n\n") || data.detail || "Niets gevonden.";
    } catch (err) {
      out.textContent = err.message;
    }
  });
}

rememberPanels();

boot();
