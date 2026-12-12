const playForm = document.querySelector("#playback");
let openingPlayer = false;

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
  const listeners = new AbortController();
  const options = { signal: listeners.signal };
  let playing = false;
  let position = 0;
  let lastUpdate = performance.now();
  let watched = 0;
  let lastAck = 0;
  let closed = false;
  let settling = false;
  const receipt = document.querySelector("#watch-receipt");
  const content = receipt.querySelector("[data-receipt-body]");
  const done = receipt.querySelector("[data-dismiss-receipt]");
  const retry = receipt.querySelector("[data-retry-receipt]");

  function stop() {
    if (closed) return;
    closed = true;
    clearInterval(interval);
    listeners.abort();
    player.contentWindow.postMessage(JSON.stringify({ context: "player.js", version, method: "pause" }), origin);
    player.inert = true;
  }

  function body() {
    const fields = new FormData(playForm);
    fields.set("watched", Math.floor(watched));
    return fields;
  }

  async function settle(final = false) {
    const fields = body();
    if (final) fields.set("finish", "1");
    const response = await fetch(ticket.usage, {
      method: "POST", body: fields, keepalive: true, signal: AbortSignal.timeout(7000)
    });
    if (!response.ok || response.redirected) throw new Error();
    return response.json();
  }

  async function showReceipt() {
    if (settling || receipt.hasAttribute("data-settled")) return;
    settling = true;
    stop();
    if (!receipt.open) receipt.showModal();
    content.textContent = "Calculating your viewing cost…";
    retry.hidden = true;
    try {
      const result = await settle(true);
      content.innerHTML = result.receipt_html;
      receipt.setAttribute("data-settled", "");
      done.hidden = false;
      done.focus();
    } catch {
      content.textContent = "Couldn’t confirm the final amount. Retry to see your receipt.";
      retry.hidden = false;
      retry.focus();
    } finally { settling = false; }
  }

  async function sync() {
    try {
      const result = await settle();
      if (closed || result.counted < lastAck) return;
      lastAck = result.counted;
    } catch {
      if (!closed) showReceipt();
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
      // Ignore seek jumps. A stalled playhead accrues no charge.
      if (playing && advanced > 0 && advanced <= elapsed * 2 + 200) {
        watched += Math.min(advanced, elapsed);
      }
      position = next;
      lastUpdate = now;
    } else if (data.event === "ended") {
      playing = false;
      showReceipt();
    } else if (data.event === "pause") {
      playing = false;
      sync();
    }
  }

  retry.addEventListener("click", showReceipt);
  for (const link of document.querySelectorAll('a[href="' + done.getAttribute("href") + '"]')) {
    if (link === done) continue;
    link.addEventListener("click", event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      showReceipt();
    });
  }
  document.addEventListener("submit", event => {
    if (!event.target.matches("[data-logout]")) return;
    stop();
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
      if (!response.ok) throw new Error();
      ticket = await response.json();
    }
    const player = await connectPlayer(screen, ticket);
    feedback.textContent = "";
    player.focus();
  } catch {
    feedback.textContent = "The film couldn’t load. Check your connection and try again.";
    trigger.textContent = "Retry player";
    trigger.hidden = false;
  } finally {
    openingPlayer = false;
  }
}

document.querySelector("[data-play]").addEventListener("click", () => play());

const viewingReceipt = document.querySelector("#watch-receipt");
if (viewingReceipt) {
  viewingReceipt.addEventListener("cancel", event => {
    event.preventDefault();
    if (viewingReceipt.hasAttribute("data-settled")) viewingReceipt.querySelector("[data-dismiss-receipt]").click();
  });
  if (viewingReceipt.hasAttribute("data-settled")) viewingReceipt.showModal();
}
const initialTicket = document.querySelector("#initial-ticket");
if (document.querySelector("[data-start-player]")) play(initialTicket ? JSON.parse(initialTicket.textContent) : null);
