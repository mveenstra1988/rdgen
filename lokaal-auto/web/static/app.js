const state = {
  chatId: null,
  busy: false,
};

const els = {
  login: document.getElementById("login"),
  thread: document.getElementById("thread"),
  list: document.getElementById("chat-list"),
  title: document.getElementById("chat-title"),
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
  els.thread.innerHTML = `<div class="empty"><h2>Stel een vraag.</h2><p>Auto kiest bij elk bericht opnieuw. Een codevraag en een korte uitleg hoeven niet hetzelfde model te krijgen.</p></div>`;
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
  wrap.innerHTML = `${route}<div class="bubble">${renderMarkdown(msg.content || "")}</div>`;
  els.thread.appendChild(wrap);
  els.thread.scrollTop = els.thread.scrollHeight;
  return wrap;
}

async function refreshChats() {
  const data = await api("/api/chats");
  els.list.innerHTML = "";
  for (const chat of data.chats) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = chat.title || "Nieuwe chat";
    btn.className = chat.id === state.chatId ? "active" : "";
    btn.addEventListener("click", () => openChat(chat.id));
    els.list.appendChild(btn);
  }
}

async function openChat(id) {
  const chat = await api(`/api/chats/${id}`);
  state.chatId = chat.id;
  els.title.textContent = chat.title || "Nieuwe chat";
  els.thread.innerHTML = "";
  if (!chat.messages.length) showEmpty();
  for (const msg of chat.messages) addMessage(msg);
  els.rail.classList.remove("open");
  await refreshChats();
}

async function ensureChat() {
  if (state.chatId) return state.chatId;
  const chat = await api("/api/chats", { method: "POST", body: "{}" });
  state.chatId = chat.id;
  return chat.id;
}

async function refreshStatus() {
  const data = await api("/api/status");
  const bits = [];
  bits.push(data.lmstudio.online ? `LM Studio: ${data.lmstudio.models.length} model` : "LM Studio uit");
  const cli = data.cli || {};
  for (const name of ["claude", "codex", "cursor"]) {
    if (cli[name]?.available) bits.push(name === "codex" ? "ChatGPT aan" : `${name} aan`);
  }
  if ((data.accounts || []).length) bits.push(`${data.accounts.length} sleutel`);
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
  document.getElementById("lm-state").textContent = status.lmstudio.online
    ? `Online: ${(status.lmstudio.models || []).join(", ") || "geen model geladen"}`
    : "LM Studio is niet bereikbaar. Start de lokale server in LM Studio.";
  const cli = status.cli || {};
  document.getElementById("cli-state").textContent = ["claude", "codex", "cursor"]
    .map((name) => `${name}: ${cli[name]?.detail || "onbekend"}`)
    .join(" · ");
  const list = document.getElementById("acc-list");
  list.innerHTML = "";
  for (const acc of status.accounts || []) {
    const li = document.createElement("li");
    li.innerHTML = `<span>${acc.label} · ${acc.provider} · ${acc.api_key_preview || "geen sleutel"}</span>`;
    const del = document.createElement("button");
    del.type = "button";
    del.textContent = "Weg";
    del.addEventListener("click", async () => {
      await api(`/api/accounts/${acc.id}`, { method: "DELETE" });
      await refreshStatus();
    });
    li.appendChild(del);
    list.appendChild(li);
  }
}

async function loadSettingsForm() {
  const data = await api("/api/settings");
  document.getElementById("lm-url").value = data.lmstudio_url || "";
  document.getElementById("lan-on").checked = !!data.lan_enabled;
  document.getElementById("review-on").checked = !!data.quality_review;
  document.getElementById("cli-claude").checked = !!data.use_cli?.claude;
  document.getElementById("cli-codex").checked = !!data.use_cli?.codex;
  document.getElementById("cli-cursor").checked = !!data.use_cli?.cursor;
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
  const chat = await api("/api/chats", { method: "POST", body: "{}" });
  await openChat(chat.id);
});

document.getElementById("toggle-rail").addEventListener("click", () => {
  els.rail.classList.toggle("open");
});

document.getElementById("open-settings").addEventListener("click", async () => {
  await loadSettingsForm();
  await refreshStatus();
  els.settings.showModal();
});

document.getElementById("acc-add").addEventListener("click", async () => {
  await api("/api/accounts", {
    method: "POST",
    body: JSON.stringify({
      provider: document.getElementById("acc-provider").value,
      label: document.getElementById("acc-label").value,
      api_key: document.getElementById("acc-key").value,
      base_url: document.getElementById("acc-url").value,
    }),
  });
  document.getElementById("acc-key").value = "";
  await refreshStatus();
});

document.getElementById("save-settings").addEventListener("click", async () => {
  const msg = document.getElementById("settings-msg");
  try {
    await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        lmstudio_url: document.getElementById("lm-url").value,
        lan_enabled: document.getElementById("lan-on").checked,
        pin: document.getElementById("lan-pin").value,
        quality_review: document.getElementById("review-on").checked,
        use_cli: {
          claude: document.getElementById("cli-claude").checked,
          codex: document.getElementById("cli-codex").checked,
          cursor: document.getElementById("cli-cursor").checked,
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

document.getElementById("composer").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (state.busy) return;
  const text = els.input.value.trim();
  if (!text) return;
  state.busy = true;
  els.input.value = "";
  const chatId = await ensureChat();
  addMessage({ role: "user", content: text });
  const pending = addMessage({ role: "assistant", content: "", route: { reason: "Auto kijkt naar deze vraag…" } });
  const bubble = pending.querySelector(".bubble");
  const routeEl = pending.querySelector(".route");
  try {
    const res = await fetch(`/api/chats/${chatId}/messages`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, model: els.pick.value || "auto" }),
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
        if (event.type === "route") {
          routeEl.textContent = `${event.route.reason} · ${event.route.model_label}`;
        } else if (event.type === "token") {
          answer += event.text;
          bubble.innerHTML = renderMarkdown(answer);
        } else if (event.type === "replace") {
          answer = event.text;
          bubble.innerHTML = renderMarkdown(answer);
        } else if (event.type === "retry" || event.type === "review") {
          routeEl.textContent = event.text;
        } else if (event.type === "error") {
          bubble.textContent = event.text;
        } else if (event.type === "done") {
          els.title.textContent = event.chat.title;
          if (event.message.route) {
            const r = event.message.route;
            routeEl.textContent = `${r.reason} · ${r.model_label}${r.review ? " · " + r.review : ""}`;
          }
        }
      }
      els.thread.scrollTop = els.thread.scrollHeight;
    }
    await refreshChats();
  } catch (e) {
    bubble.textContent = e.message;
  } finally {
    state.busy = false;
    els.input.focus();
  }
});

els.input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    document.getElementById("composer").requestSubmit();
  }
});

async function boot() {
  try {
    await refreshStatus();
    await refreshChats();
    const chats = await api("/api/chats");
    if (chats.chats[0]) await openChat(chats.chats[0].id);
    else showEmpty();
  } catch (e) {
    if (e.message !== "Pincode nodig.") els.status.textContent = e.message;
  }
}

boot();
