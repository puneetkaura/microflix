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

function connectPlayer(screen, url) {
  const player = document.createElement("iframe");
  player.title = document.querySelector(".film-page h1").textContent;
  player.allow = "autoplay; fullscreen; picture-in-picture; encrypted-media";
  player.allowFullscreen = true;
  player.setAttribute("aria-hidden", "true");
  player.src = url;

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
      player.removeAttribute("aria-hidden");
      resolve(player);
    }
    window.addEventListener("message", ready);
    screen.append(player);
  });
}

async function play(initialUrl) {
  if (!playForm || openingPlayer) return;
  openingPlayer = true;
  const screen = document.querySelector("#screen");
  const trigger = screen.querySelector("[data-play]");
  const feedback = document.querySelector("#play-status");
  trigger.hidden = true;
  feedback.textContent = "Opening the player…";
  try {
    let url = initialUrl;
    if (!url) {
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
      if (!response.ok) throw new Error();
      ({ url } = await response.json());
    }
    if (sheet.open) hideSheet();
    const player = await connectPlayer(screen, url);
    feedback.textContent = "";
    if (!initialUrl) player.focus();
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

const initialPlayerUrl = document.querySelector("#screen")?.dataset.playerUrl;
if (initialPlayerUrl) play(initialPlayerUrl);
