const params = new URLSearchParams(location.search);
const soort = params.get("soort") || "chat";
const id = params.get("id") || "";

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || data.error || "Verzoek lukte niet.");
  return data;
}

function show(pane) {
  document.getElementById(pane).hidden = false;
}

let chatBound = false;

async function openChatWindow() {
  document.getElementById("venster-title").textContent = "Chat";
  show("chat-pane");
  const chat = await api("/api/chats/" + id);
  document.getElementById("venster-status").textContent = chat.title || "Gesprek";
  const thread = document.getElementById("venster-thread");
  thread.innerHTML = "";
  for (const msg of chat.messages || []) {
    const item = document.createElement("article");
    item.className = "card";
    item.textContent = (msg.role === "user" ? "Jij: " : "Antwoord: ") + (msg.content || "");
    thread.appendChild(item);
  }
  if (chatBound) return;
  chatBound = true;
  document.getElementById("venster-composer").addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = document.getElementById("venster-input").value.trim();
    if (!text) return;
    document.getElementById("venster-status").textContent = "Bezig…";
    const start = await api("/api/start").catch(() => ({}));
    const res = await fetch("/api/chats/" + id + "/messages", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        model: start.model || "auto",
        work_mode: start.work_mode || "plan",
        style: start.style || null,
      }),
    });
    await res.text();
    document.getElementById("venster-input").value = "";
    await openChatWindow();
  });
}

async function openProjectWindow() {
  document.getElementById("venster-title").textContent = "Project";
  show("project-pane");
  const data = await api("/api/projects");
  const projects = data.projects || [];
  const projectList = document.getElementById("project-list");
  projectList.innerHTML = "";
  const withChats = projects.filter((item) => Number(item.chat_count || 0) > 0);
  const shown = id ? [] : (withChats.length ? withChats : projects);
  for (const item of shown) {
    const row = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "ghost";
    const count = Number(item.chat_count || 0);
    button.textContent = (item.name || "Project") + (count ? " · " + count : "");
    button.addEventListener("click", () => {
      location.href = "/venster?soort=project&id=" + encodeURIComponent(item.id);
    });
    row.appendChild(button);
    projectList.appendChild(row);
  }
  const project = projects.find((item) => item.id === id);
  document.getElementById("venster-status").textContent = project ? project.name : (id ? "Project" : "Projecten");
  document.getElementById("project-meta").textContent = project
    ? (project.instructions || "Geen instructies.")
    : (id ? "Dit project staat niet in de lijst." : "Kies een project om de gesprekken te zien.");
  const list = document.getElementById("project-chats");
  const countEl = document.getElementById("project-chat-count");
  list.innerHTML = "";
  if (!id) {
    countEl.textContent = shown.length ? shown.length + " projecten." : "Geen projecten.";
  } else {
    const chats = await api("/api/chats?project=" + encodeURIComponent(id));
    const rows = chats.chats || [];
    countEl.textContent = rows.length ? rows.length + " gesprekken." : "Geen gesprekken in dit project.";
    for (const chat of rows) {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "ghost";
      button.textContent = chat.title || "Gesprek";
      button.addEventListener("click", () => {
        window.open("/venster?soort=chat&id=" + encodeURIComponent(chat.id), "chat-" + chat.id, "width=980,height=760");
      });
      item.appendChild(button);
      list.appendChild(item);
    }
  }
  document.getElementById("project-kennis-zoek").addEventListener("click", async () => {
    const out = document.getElementById("project-kennis-out");
    try {
      const found = await api("/api/kennis/zoek", {
        method: "POST",
        body: JSON.stringify({
          query: document.getElementById("project-kennis-vraag").value,
          project_id: id,
        }),
      });
      out.textContent = (found.hits || []).map((hit) => hit.pad + ": " + hit.passage).join("\n\n") || found.detail || "Niets gevonden.";
    } catch (err) {
      out.textContent = err.message;
    }
  });
}

function openDesignWindow() {
  document.getElementById("venster-title").textContent = "Ontwerp";
  document.getElementById("venster-status").textContent = "Lokaal, zonder share-link.";
  show("design-pane");
  document.getElementById("design-build").addEventListener("click", async () => {
    const status = document.getElementById("venster-status");
    status.textContent = "Bouwen…";
    try {
      const made = await api("/api/ontwerp", {
        method: "POST",
        body: JSON.stringify({
          beschrijving: document.getElementById("design-text").value,
          soort: document.getElementById("design-soort").value,
        }),
      });
      const frame = document.getElementById("design-frame");
      frame.hidden = false;
      frame.src = made.preview + "?t=" + Date.now();
      status.textContent = "Preview staat in dit venster. Bestanden blijven op deze Mac.";
    } catch (err) {
      status.textContent = err.message;
    }
  });
}

if (soort === "project") openProjectWindow().catch((err) => {
  document.getElementById("venster-status").textContent = err.message;
});
else if (soort === "ontwerp") openDesignWindow();
else openChatWindow().catch((err) => {
  document.getElementById("venster-status").textContent = err.message;
});
