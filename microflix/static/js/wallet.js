let sheet = document.querySelector("#funds");
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
const playForm = document.querySelector("#playback");
let polling;
let openingPlayer = false;

function showSheet() {
  if (!sheet.open) sheet.showModal();
}

function hideSheet() {
  if (!sheet.open) return;
  const close = () => {
    sheet.close();
    delete sheet.dataset.closing;
  };
  if (reducedMotion.matches) return close();
  sheet.dataset.closing = "yes";
  sheet.animate([{ opacity: 1 }, { opacity: 0, transform: "translateY(5px)" }],
    { duration: 120, easing: "ease-in" }).finished.then(close, close);
}

function connectPlayer(screen, ticket) {
  const player = document.createElement("iframe");
  player.title = document.querySelector(".film-page h1").textContent;
  player.allow = "autoplay; fullscreen; picture-in-picture; encrypted-media";
  player.allowFullscreen = true;
  // The player.js receiver verifies messages against its embedding origin.
  player.referrerPolicy = "origin";
  player.setAttribute("aria-hidden", "true");
  player.src = ticket.url;

  // A cross-origin iframe can fire load even when its document failed to load.
  // Mux emits the player.js ready message once its controls are available.
  return new Promise((resolve, reject) => {
    const timeout = setTimeout(() => {
      window.removeEventListener("message", ready);
      player.remove();
      reject(new Error("Player timed out"));
    }, 15000);
    function ready(event) {
      if (event.origin !== "https://player.mux.com" || event.source !== player.contentWindow) return;
      let signal = event.data;
      if (typeof signal === "string") {
        try { signal = JSON.parse(signal); } catch { return; }
      }
      if (signal?.context !== "player.js" || signal.event !== "ready") return;
      clearTimeout(timeout);
      window.removeEventListener("message", ready);
      meterPlayback(player, ticket, signal.version);
      player.removeAttribute("aria-hidden");
      resolve(player);
    }
    window.addEventListener("message", ready);
    screen.append(player);
  });
}

function meterPlayback(player, ticket, version) {
  const origin = "https://player.mux.com";
  const feedback = document.querySelector("#play-status");
  const listeners = new AbortController();
  const options = { signal: listeners.signal };
  let playing = false;
  let position = 0;
  let lastUpdate = performance.now();
  let watched = 0;
  let limit = ticket.remaining;
  let freeLimit = ticket.free_ms;
  let lastAck = 0;
  let closed = false;

  function showTime() {
    const seconds = Math.ceil(Math.max(0, freeLimit - watched) / 1000);
    const pad = value => String(value).padStart(2, "0");
    const display = document.querySelector("[data-time-left]");
    if (display) display.textContent = Math.floor(seconds / 3600) + "h " +
      pad(Math.floor(seconds / 60) % 60) + "m " + pad(seconds % 60) + "s";
  }

  function stop(message, retry) {
    if (closed) return;
    closed = true;
    clearInterval(interval);
    listeners.abort();
    player.remove();
    feedback.textContent = message;
    playForm.parentElement.querySelector(".play-overlay").hidden = !retry;
  }

  function body() {
    const fields = new FormData(playForm);
    fields.set("watched", Math.floor(watched));
    return fields;
  }

  async function sync() {
    try {
      const response = await fetch(ticket.usage, {
        method: "POST", body: body(), keepalive: true, signal: AbortSignal.timeout(7000)
      });
      if (!response.ok || response.redirected) throw new Error();
      const result = await response.json();
      if (result.counted < lastAck) return true;
      lastAck = result.counted;
      freeLimit = Math.min(freeLimit, result.counted + result.free_ms);
      for (const total of document.querySelectorAll("[data-balance]")) {
        total.textContent = (result.balance_cents / 100).toLocaleString("en-US", {style: "currency", currency: "USD"});
      }
      limit = Math.min(limit, result.counted + result.remaining);
      showTime();
      if (watched >= limit) stop("Viewing time is used. Close the player to see your receipt.", false);
      return true;
    } catch {
      stop("Connection interrupted. Close the player to save your viewing receipt.", false);
      return false;
    }
  }

  function receive(event) {
    if (event.origin !== origin || event.source !== player.contentWindow) return;
    let data = event.data;
    if (typeof data === "string") {
      try { data = JSON.parse(data); } catch { return; }
    }
    if (data?.context !== "player.js") return;
    const now = performance.now();
    if (data.listener === "initial-paused") {
      playing = data.value === false;
    } else if (data.event === "play") {
      playing = true;
      lastUpdate = now;
    } else if (data.event === "timeupdate" && Number.isFinite(data.value?.seconds)) {
      const next = data.value.seconds * 1000;
      const elapsed = now - lastUpdate;
      const advanced = next - position;
      // Ignore seek jumps. A stalled playhead consumes no free time.
      if (playing && advanced > 0 && advanced <= elapsed * 2 + 200) {
        watched = Math.min(limit, watched + Math.min(advanced, elapsed));
        showTime();
      }
      position = next;
      lastUpdate = now;
      if (watched >= limit) {
        sync();
        stop("Viewing time is used. Close the player to see your receipt.", false);
      }
    } else if (data.event === "pause" || data.event === "ended") {
      playing = false;
      sync();
    }
  }

  // Settle the final cumulative update before showing the server-rendered receipt.
  for (const link of document.querySelectorAll('a[href="' + new URL(ticket.receipt, location.href).pathname + '"]')) {
    link.href = ticket.receipt;
    link.addEventListener("click", async event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      if (!closed) stop("Saving your viewing receipt…", false);
      if (await sync()) location.assign(ticket.receipt);
      else feedback.textContent = "Couldn’t save the last seconds. Press Close to retry.";
    });
  }
  document.addEventListener("submit", event => {
    if (!event.target.matches("[data-logout]")) return;
    if (!closed) stop("Saving viewing time…", false);
    for (const [name, value] of Object.entries({viewing_session: ticket.session, watched: Math.floor(watched)})) {
      const field = document.createElement("input");
      field.type = "hidden";
      field.name = name;
      field.value = value;
      event.target.append(field);
    }
  });
  const interval = setInterval(() => { if (playing || watched - lastAck >= 1) sync(); }, 3000);
  window.addEventListener("message", receive, options);
  window.addEventListener("pagehide", () => navigator.sendBeacon(ticket.usage, body()), options);
  document.addEventListener("visibilitychange", () => { if (document.hidden) sync(); }, options);
  for (const event of ["timeupdate", "play", "pause", "ended"]) {
    player.contentWindow.postMessage(JSON.stringify({
      context: "player.js", version, method: "addEventListener", value: event, listener: event
    }), origin);
  }
  // Autoplay may have fired before the ready message and subscriptions.
  player.contentWindow.postMessage(JSON.stringify({
    context: "player.js", version, method: "getPaused", listener: "initial-paused"
  }), origin);
}

async function play(initialTicket) {
  if (!playForm || openingPlayer) return;
  openingPlayer = true;
  const screen = document.querySelector("#screen");
  const trigger = screen.querySelector("[data-play]");
  const feedback = document.querySelector("#play-status");
  trigger.hidden = true;
  feedback.textContent = "Opening the player…";
  try {
    let ticket = initialTicket;
    if (!ticket) {
      const response = await fetch(playForm.action, {
        method: "POST", body: new FormData(playForm), signal: AbortSignal.timeout(15000)
      });
      if (response.redirected) { location.assign(response.url); return; }
      if (response.status === 402) {
        trigger.hidden = false;
        feedback.textContent = "";
        if (sheet.dataset.state) location.assign("?fund=1");
        else showSheet();
        return;
      }
      if (response.status === 403) {
        if ((await response.json()).exhausted) {
          if (sheet.open) hideSheet();
          feedback.textContent = "Your three free hours are used. Paid playback is coming later.";
          return;
        }
      }
      if (!response.ok) throw new Error();
      ticket = await response.json();
    }
    if (sheet.open) hideSheet();
    const player = await connectPlayer(screen, ticket);
    feedback.textContent = "";
    player.focus();
  } catch {
    if (sheet.open && !sheet.dataset.closing) hideSheet();
    feedback.textContent = "The film couldn’t load. Check your connection and try again.";
    trigger.textContent = "Retry player";
    trigger.hidden = false;
  } finally {
    openingPlayer = false;
  }
}

let stripeScript;
let checkout;
let session;
let busy = false;
let dismissRequested = false;

function loadStripe() {
  if (window.Stripe) return Promise.resolve(window.Stripe);
  if (!stripeScript) {
    stripeScript = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "https://js.stripe.com/endive/stripe.js";
      script.onload = () => resolve(window.Stripe);
      script.onerror = () => {
        script.remove();
        stripeScript = undefined;
        reject(new Error("The secure payment form couldn’t load. Please try again."));
      };
      document.head.append(script);
    });
  }
  return stripeScript;
}

function message(text) {
  sheet.querySelector("[data-checkout-message]").textContent = text;
}

function disposeCheckout() {
  if (checkout) checkout.destroy();
  checkout = undefined;
}

async function post(url, body) {
  const response = await fetch(url, { method: "POST", body });
  if (response.redirected) throw new Error("Your login expired. Refresh this page to sign in again.");
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Checkout couldn’t open. Please try again.");
  return data;
}

async function showResult(url) {
  const previous = sheet;
  const response = await fetch(url);
  if (!response.ok) throw new Error();
  const page = new DOMParser().parseFromString(await response.text(), "text/html");
  const next = page.querySelector("#funds");
  if (!next?.dataset.state) throw new Error();
  if (previous !== sheet || !sheet.open || sheet.dataset.closing) return;
  if (sheet.dataset.state === next.dataset.state) return;
  disposeCheckout();
  session = undefined;
  sheet.dataset.state = next.dataset.state;
  sheet.replaceChildren(...next.children);
  const heading = sheet.querySelector("#fund-title");
  heading.tabIndex = -1;
  const description = heading.nextElementSibling;
  if (description?.matches("p")) {
    description.id = "fund-result-description";
    heading.setAttribute("aria-describedby", description.id);
  }
  heading.focus();
  const total = page.querySelector("[data-balance]").textContent;
  document.querySelectorAll("[data-balance]").forEach(element => {
    element.textContent = total;
    if (next.dataset.state === "paid") element.classList.add("fresh-balance");
  });
  const offer = page.querySelector("[data-offer]");
  if (offer) document.querySelector("[data-offer]").replaceWith(offer);
  for (const selector of ["[data-reload]", ".play-overlay"]) {
    const control = document.querySelector(selector);
    if (control) control.hidden = page.querySelector(selector).hidden;
  }
  const receipts = page.querySelector("[data-history]");
  if (receipts) document.querySelector("[data-history]").replaceWith(receipts);
}

async function refreshPayment(attempt = 0) {
  clearTimeout(polling);
  if (!sheet.open || sheet.dataset.state !== "pending") return;
  try {
    await showResult(sheet.dataset.check);
  } catch { /* The status link stays available during a network interruption. */ }
  if (sheet.open && sheet.dataset.state === "pending" && attempt < 5) {
    polling = setTimeout(() => refreshPayment(attempt + 1), 4000);
  }
}

async function finish(url) {
  disposeCheckout();
  session = undefined;
  delete sheet.dataset.embedded;
  sheet.querySelector(".fund-form").hidden = true;
  sheet.querySelector(".embedded-panel").hidden = true;
  sheet.querySelector("#fund-title").textContent = "Checking your payment";
  sheet.querySelector("#fund-title + p").hidden = true;
  sheet.dataset.check = url;
  sheet.dataset.state = "pending";
  const retry = document.createElement("a");
  retry.className = "btn btn-outline rounded-full";
  retry.href = url;
  retry.textContent = "Check status";
  const status = sheet.querySelector("[data-checkout-message]");
  status.replaceChildren("We’ll update your balance when Stripe confirms. ", retry);
  await refreshPayment();
}

async function dismiss() {
  if (busy) { dismissRequested = true; return; }
  if (!session) { hideSheet(); return; }
  busy = true;
  try {
    const {check} = await post(session.cancel, new FormData(sheet.querySelector(".fund-form")));
    if (session) await finish(check);
  } catch {
    if (session) message("Couldn’t close checkout. Check your connection and try again.");
  } finally {
    busy = false;
    dismissRequested = false;
  }
}

async function startCheckout(form, card) {
  if (busy) return;
  busy = true;
  const body = new FormData(form);
  body.set("card", card);
  const choice = body.get("amount") + card;
  if (form.dataset.choice && form.dataset.choice !== choice) {
    form.elements.attempt.value = crypto.randomUUID();
    body.set("attempt", form.elements.attempt.value);
  }
  form.dataset.choice = choice;
  form.inert = true;
  form.setAttribute("aria-busy", "true");
  message("Opening secure checkout…");
  try {
    const Stripe = await loadStripe();
    const data = await post(form.action, body);
    if (!data.clientSecret) { await finish(data.check); return; }
    session = data;
    if (dismissRequested) return;
    const embedded = await Stripe(data.publishableKey).createEmbeddedCheckoutPage({
      fetchClientSecret: async () => data.clientSecret,
      onComplete: () => { if (session === data) finish(data.check); }
    });
    if (session !== data) { embedded.destroy(); return; }
    checkout = embedded;
    if (dismissRequested) return;
    form.hidden = true;
    sheet.dataset.embedded = "yes";
    sheet.querySelector("#fund-title").textContent = "Add $" + (Number(body.get("amount")) / 100);
    sheet.querySelector("#fund-title + p").hidden = true;
    sheet.querySelector(".embedded-panel").hidden = false;
    checkout.mount("#stripe-checkout");
    sheet.scrollTop = 0;
    message("");
  } catch (error) {
    disposeCheckout();
    if (session) {
      sheet.querySelector(".embedded-panel").hidden = true;
      form.hidden = false;
      delete sheet.dataset.embedded;
    }
    message(error instanceof SyntaxError || error instanceof TypeError
      ? "Checkout couldn’t connect. Check your connection and try again."
      : error.message);
  } finally {
    form.inert = false;
    form.removeAttribute("aria-busy");
    busy = false;
    if (dismissRequested) { dismissRequested = false; dismiss(); }
  }
}

document.addEventListener("click", event => {
  if (event.target.closest("[data-play]")) { play(); return; }
  if (event.target.closest("[data-open-funds]") && !sheet.dataset.state) {
    event.preventDefault();
    showSheet();
  }
  if (event.target.closest("[data-dismiss]") || event.target === sheet) dismiss();
});

document.addEventListener("submit", event => {
  if (!event.target.matches(".fund-form")) return;
  event.preventDefault();
  startCheckout(event.target, event.submitter?.value || "manual");
});

function watchSheet() {
  sheet.addEventListener("close", event => {
    if (event.target !== sheet) return;
    clearTimeout(polling);
    if (location.search) history.replaceState(null, "", location.pathname);
  });
  sheet.addEventListener("cancel", event => { event.preventDefault(); dismiss(); });
}

watchSheet();
if (sheet.dataset.auto === "yes") showSheet();
if (sheet.dataset.state === "pending") polling = setTimeout(() => refreshPayment(), 2000);
if (sheet.dataset.state === "paid") {
  document.querySelectorAll("[data-balance]").forEach(el => el.classList.add("fresh-balance"));
}

if (document.querySelector("[data-start-player]")) {
  const initialTicket = document.querySelector("#initial-ticket");
  play(initialTicket ? JSON.parse(initialTicket.textContent) : null);
}
