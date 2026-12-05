const root = document.documentElement;
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");
const finePointer = matchMedia("(hover: hover) and (pointer: fine)");

// Inline style attributes are blocked by the CSP, so stagger indices arrive as data-i.
for (const el of document.querySelectorAll("[data-i]")) el.style.setProperty("--i", el.dataset.i);

function initTheme() {
  const button = document.querySelector("[data-theme-toggle]");
  if (!button) return;
  const sync = () => button.setAttribute("aria-pressed", String(root.dataset.theme === "dark"));
  sync();
  button.addEventListener("click", () => {
    const next = root.dataset.theme === "dark" ? "light" : "dark";
    const apply = () => {
      root.dataset.theme = next;
      localStorage.setItem("theme", next);
      sync();
    };
    if (!document.startViewTransition || reduceMotion.matches) return apply();
    document.startViewTransition(apply);
  });
}

function initHeader() {
  const header = document.querySelector("[data-header]");
  if (!header) return;
  let lastY = scrollY;
  let ticking = false;
  const update = () => {
    const y = scrollY;
    header.classList.toggle("is-scrolled", y > 24);
    const menuOpen = root.classList.contains("menu-open");
    header.classList.toggle("is-hidden", !menuOpen && y > 320 && y > lastY + 4);
    if (y < lastY - 4 || y < 320) header.classList.remove("is-hidden");
    lastY = y;
    ticking = false;
  };
  addEventListener("scroll", () => {
    if (!ticking) requestAnimationFrame(update);
    ticking = true;
  }, { passive: true });
  update();
  header.addEventListener("focusin", () => header.classList.remove("is-hidden"));
}

function initNavBlob() {
  const nav = document.querySelector("[data-nav]");
  if (!nav) return;
  const blob = nav.querySelector(".nav__blob");
  const moveTo = (link) => {
    if (!link) return (blob.style.opacity = "0");
    const navBox = nav.getBoundingClientRect();
    const box = link.getBoundingClientRect();
    blob.style.inlineSize = `${box.width}px`;
    // The blob is anchored at inset-inline-start, which is the right edge in RTL.
    const offset = getComputedStyle(nav).direction === "rtl" ? box.right - navBox.right : box.left - navBox.left;
    blob.style.transform = `translateX(${offset}px)`;
    blob.style.opacity = "1";
  };
  for (const link of nav.querySelectorAll("a")) {
    link.addEventListener("pointerenter", () => moveTo(link));
    link.addEventListener("focus", () => moveTo(link));
  }
  nav.addEventListener("pointerleave", () => moveTo(nav.querySelector("[aria-current='page']")));
  moveTo(nav.querySelector("[aria-current='page']"));
}

function initMenu() {
  const toggle = document.querySelector("[data-menu-toggle]");
  const drawer = document.getElementById("drawer");
  if (!toggle || !drawer) return;
  const set = (open) => {
    root.classList.toggle("menu-open", open);
    toggle.setAttribute("aria-expanded", String(open));
    drawer.inert = !open;
    if (open) drawer.querySelector("a")?.focus({ preventScroll: true });
  };
  drawer.inert = true;
  toggle.addEventListener("click", () => set(!root.classList.contains("menu-open")));
  drawer.addEventListener("click", (e) => e.target.closest("a") && set(false));
  addEventListener("keydown", (e) => {
    if (e.key === "Escape" && root.classList.contains("menu-open")) {
      set(false);
      toggle.focus();
    }
  });
}

function initButtons() {
  for (const btn of document.querySelectorAll(".btn")) {
    btn.addEventListener("pointerenter", (e) => {
      const box = btn.getBoundingClientRect();
      btn.style.setProperty("--px", `${e.clientX - box.left}px`);
      btn.style.setProperty("--py", `${e.clientY - box.top}px`);
      btn.style.setProperty("--fill-scale", String(Math.hypot(box.width, box.height) * 2.2 / 1.6));
    });
    if (!finePointer.matches || reduceMotion.matches || btn.dataset.magnetic === undefined) continue;
    btn.addEventListener("pointermove", (e) => {
      const box = btn.getBoundingClientRect();
      btn.style.setProperty("--mx", `${(e.clientX - box.left - box.width / 2) * 0.18}px`);
      btn.style.setProperty("--my", `${(e.clientY - box.top - box.height / 2) * 0.3}px`);
    });
    btn.addEventListener("pointerleave", () => {
      btn.style.setProperty("--mx", "0px");
      btn.style.setProperty("--my", "0px");
    });
  }
}

function initReveal() {
  const items = document.querySelectorAll(".reveal, .steps li");
  if (!("IntersectionObserver" in window) || reduceMotion.matches) {
    items.forEach((el) => el.classList.add("is-in"));
    return;
  }
  const io = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (entry.isIntersecting) {
        entry.target.classList.add("is-in");
        io.unobserve(entry.target);
      }
    }
  }, { rootMargin: "0px 0px -12% 0px", threshold: 0.1 });
  items.forEach((el) => io.observe(el));
}

function initSpecimen() {
  const doc = document.querySelector("[data-tilt]");
  if (!doc || !finePointer.matches || reduceMotion.matches) return;
  const area = doc.closest(".hero") ?? doc;
  area.addEventListener("pointermove", (e) => {
    const x = e.clientX / innerWidth - 0.5;
    const y = e.clientY / innerHeight - 0.5;
    doc.style.setProperty("--ry", `${-8 + x * 10}deg`);
    doc.style.setProperty("--rx", `${4 - y * 8}deg`);
  });
  area.addEventListener("pointerleave", () => {
    doc.style.removeProperty("--ry");
    doc.style.removeProperty("--rx");
  });
}

function initToTop() {
  const btn = document.querySelector("[data-to-top]");
  if (!btn) return;
  let ticking = false;
  const update = () => {
    const max = root.scrollHeight - innerHeight;
    const progress = max > 0 ? Math.min(scrollY / max, 1) : 0;
    btn.style.setProperty("--progress", progress.toFixed(4));
    btn.classList.toggle("is-visible", scrollY > innerHeight * 0.6);
    ticking = false;
  };
  addEventListener("scroll", () => {
    if (!ticking) requestAnimationFrame(update);
    ticking = true;
  }, { passive: true });
  update();
  btn.addEventListener("click", () => {
    btn.classList.remove("is-launching");
    void btn.offsetWidth;
    btn.classList.add("is-launching");
    scrollTo({ top: 0, behavior: reduceMotion.matches ? "auto" : "smooth" });
    document.getElementById("main")?.focus({ preventScroll: true });
  });
  btn.addEventListener("animationend", () => btn.classList.remove("is-launching"));
}

function initPasswordToggles() {
  for (const btn of document.querySelectorAll("[data-reveal]")) {
    const input = document.getElementById(btn.dataset.reveal);
    if (!input) continue;
    btn.hidden = false;
    btn.addEventListener("click", () => {
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      btn.setAttribute("aria-pressed", String(show));
      btn.setAttribute("aria-label", show ? btn.dataset.labelHide : btn.dataset.labelShow);
      input.focus({ preventScroll: true });
      const end = input.value.length;
      input.setSelectionRange(end, end);
    });
  }
}

function initDropzones() {
  for (const zone of document.querySelectorAll("[data-drop]")) {
    const input = zone.querySelector("input[type=file]");
    const text = zone.querySelector("[data-drop-text]");
    const show = () => input.files[0] && (text.textContent = `${input.files[0].name} · ${(input.files[0].size / 1048576).toFixed(1)} MB`);
    input.addEventListener("change", show);
    for (const type of ["dragenter", "dragover"]) zone.addEventListener(type, () => zone.classList.add("is-over"));
    for (const type of ["dragleave", "drop"]) zone.addEventListener(type, () => zone.classList.remove("is-over"));
  }
}

function initYear() {
  for (const el of document.querySelectorAll("[data-year]")) el.textContent = String(new Date().getFullYear());
}

// navigator.onLine only knows whether a network adapter is up, so a small request to /healthz confirms real access.
async function reachable() {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 4000);
  try {
    const response = await fetch("/healthz", { cache: "no-store", signal: controller.signal });
    return response.ok;
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

function initConnection() {
  const bar = document.querySelector("[data-net]");
  const page = document.querySelector("[data-offline-page]");
  let offline = false;
  let hideTimer;

  const show = (isOffline) => {
    if (!bar || isOffline === offline) return;
    offline = isOffline;
    clearTimeout(hideTimer);
    bar.querySelector("[data-net-text]").textContent = isOffline ? bar.dataset.offlineText : bar.dataset.onlineText;
    bar.classList.toggle("net--online", !isOffline);
    bar.hidden = false;
    if (!isOffline) hideTimer = setTimeout(() => (bar.hidden = true), 3000);
  };
  const check = async () => show(!(await reachable()));

  addEventListener("offline", () => show(true));
  addEventListener("online", check);
  document.addEventListener("htmx:sendError", check);
  if (!navigator.onLine) show(true);

  if (!page) return;
  const status = page.querySelector("[data-offline-status]");
  // The service worker serves this page in place of the one that failed, so reloading opens the page the reader wanted.
  const servedInPlace = location.pathname !== page.dataset.offlinePath;
  const setState = (state) => {
    page.dataset.state = state;
    for (const el of page.querySelectorAll("[data-when]")) el.hidden = el.dataset.when !== state;
    const title = page.querySelector("[data-offline-title]");
    title.textContent = state === "online" ? title.dataset.onlineText : title.dataset.offlineText;
    document.title = `${title.textContent.replace(/[.۔]$/, "")} · Daftar`;
  };
  let delay = 3000;
  let timer;
  const attempt = async () => {
    clearTimeout(timer);
    status.textContent = status.dataset.checking;
    if (await reachable()) {
      show(false);
      if (servedInPlace) {
        status.textContent = status.dataset.back;
        location.reload();
        return;
      }
      setState("online");
      status.textContent = "";
      return;
    }
    setState("offline");
    status.textContent = status.dataset.waiting;
    delay = Math.min(delay * 1.5, 30000);
    timer = setTimeout(attempt, delay);
  };
  const run = () => {
    attempt().catch(() => setState("offline"));
  };
  page.querySelector("[data-offline-retry]")?.addEventListener("click", () => {
    delay = 3000;
    run();
  });
  addEventListener("online", run);
  addEventListener("offline", () => {
    setState("offline");
    run();
  });
  run();
}

function initVerify() {
  const form = document.querySelector("[data-verify]");
  if (!form || !crypto.subtle) return;
  const input = form.querySelector("[data-verify-file]");
  const hash = form.querySelector("[data-verify-hash]");
  const name = form.querySelector("[data-verify-name]");
  const status = form.querySelector("[data-verify-status]");
  const zone = form.querySelector("[data-verify-drop]");
  const check = async (file) => {
    if (!file) return;
    name.textContent = file.name;
    status.textContent = status.dataset.hashing;
    const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
    hash.value = Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
    status.textContent = "";
    form.requestSubmit();
  };
  const run = (file) => {
    check(file).catch(() => {
      status.textContent = "";
    });
  };
  input.addEventListener("change", () => run(input.files[0]));
  for (const type of ["dragenter", "dragover"]) {
    zone.addEventListener(type, (event) => {
      event.preventDefault();
      zone.classList.add("is-over");
    });
  }
  zone.addEventListener("dragleave", () => zone.classList.remove("is-over"));
  zone.addEventListener("drop", (event) => {
    event.preventDefault();
    zone.classList.remove("is-over");
    run(event.dataTransfer.files[0]);
  });
}

function initCleanSearch() {
  // Empty filters and the default sort change nothing, so they are kept out of the request and the shared link.
  document.addEventListener("htmx:configRequest", (event) => {
    if (!event.detail.elt.matches?.("form.search")) return;
    const params = event.detail.parameters;
    for (const name of Object.keys(params)) {
      if (params[name] === "" || (name === "sort" && params[name] === "relevance")) delete params[name];
    }
  });
}

function initServiceWorker() {
  if (!("serviceWorker" in navigator)) return;
  addEventListener("load", () => navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {}));
}

initTheme();
initHeader();
initNavBlob();
initMenu();
initButtons();
initReveal();
initSpecimen();
initToTop();
initPasswordToggles();
initDropzones();
initYear();
initConnection();
initVerify();
initCleanSearch();
initServiceWorker();
