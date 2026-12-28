(() => {
  const KEY = "vit-theme-choice";
  const CHOICES = ["auto", "light", "dark"];
  const media = window.matchMedia("(prefers-color-scheme: light)");
  let choice = "auto";

  function clean(value) {
    return CHOICES.includes(value) ? value : "auto";
  }

  function paint() {
    const shown = choice === "auto" ? (media.matches ? "light" : "dark") : choice;
    document.documentElement.dataset.theme = shown;
    document.documentElement.style.colorScheme = shown;
    for (const pick of document.querySelectorAll("[data-theme-pick]")) pick.value = choice;
  }

  function use(value) {
    choice = clean(value);
    try { localStorage.setItem(KEY, choice); } catch (_) {}
    paint();
  }

  async function load() {
    try {
      const res = await fetch("/api/theme");
      if (res.ok) use((await res.json()).theme);
    } catch (_) {}
  }

  async function set(value) {
    use(value);
    const res = await fetch("/api/theme", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ theme: choice }),
    });
    if (!res.ok) throw new Error("Het thema is niet bewaard.");
  }

  try { choice = clean(localStorage.getItem(KEY)); } catch (_) {}
  paint();
  media.addEventListener("change", paint);
  window.addEventListener("storage", (event) => {
    if (event.key === KEY) {
      choice = clean(event.newValue);
      paint();
    }
  });
  window.addEventListener("focus", load);
  document.addEventListener("DOMContentLoaded", () => {
    for (const pick of document.querySelectorAll("[data-theme-pick]")) {
      pick.addEventListener("change", () => set(pick.value).catch(() => {}));
    }
    paint();
  });
  window.vitTheme = { get: () => choice, set, load, use };
  load();
})();
