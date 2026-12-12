const playForm = document.querySelector("#playback");
let openingPlayer = false;

function connectPlayer(screen, ticket) {
  if (!customElements.get("mux-player")) throw new Error("Player unavailable");
  const player = document.createElement("mux-player");
  player.setAttribute("stream-type", "on-demand");
  player.setAttribute("playsinline", "");
  player.setAttribute("preload", "auto");
  player.setAttribute("autoplay", "any");
  player.setAttribute("video-title", document.querySelector(".film-page h1").textContent);
  player.tokens = ticket.media.tokens;
  meterPlayback(player, ticket);
  player.playbackId = ticket.media.playback_id;
  screen.append(player);
  return player;
}

function meterPlayback(player, ticket) {
  const listeners = new AbortController();
  const options = { signal: listeners.signal };
  let position = 0;
  let lastUpdate = performance.now();
  let playing = false;
  let normalSpeedOnly = true;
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
    sample();
    closed = true;
    clearInterval(interval);
    listeners.abort();
    player.pause();
    player.inert = true;
  }

  function body() {
    if (!closed) sample();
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

  // played is the media engine's record of positions actually rendered. It
  // remains available when mobile browsers coalesce timeupdate callbacks.
  // Track repeated watches as well, since played merges overlapping ranges.
  function sample() {
    const next = player.currentTime * 1000;
    if (!Number.isFinite(next)) return;
    const now = performance.now();
    const elapsed = now - lastUpdate;
    const advance = next - position;
    if (playing && !player.seeking && advance > 0 && advance <= elapsed * player.playbackRate + 250) {
      watched += advance / (player.playbackRate || 1);
    }
    const ranges = player.media?.nativeEl?.played ?? player.played;
    if (ranges && normalSpeedOnly) {
      let unique = 0;
      for (let i = 0; i < ranges.length; i++) unique += (ranges.end(i) - ranges.start(i)) * 1000;
      watched = Math.max(watched, unique);
    }
    position = next;
    lastUpdate = now;
  }

  player.addEventListener("ratechange", () => {
    normalSpeedOnly = normalSpeedOnly && player.playbackRate === 1;
    sample();
  }, options);
  player.addEventListener("playing", () => { sample(); playing = true; }, options);
  player.addEventListener("timeupdate", sample, options);
  player.addEventListener("seeking", () => { playing = false; sample(); }, options);
  player.addEventListener("seeked", () => { sample(); playing = !player.paused; }, options);
  player.addEventListener("waiting", () => { sample(); playing = false; }, options);
  player.addEventListener("pause", () => { sample(); playing = false; sync(); }, options);
  player.addEventListener("ended", () => { sample(); playing = false; showReceipt(); }, options);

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
  window.addEventListener("pagehide", () => navigator.sendBeacon(ticket.usage, body()), options);
  document.addEventListener("visibilitychange", () => { if (document.hidden) sync(); }, options);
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
    player.addEventListener("error", () => { feedback.textContent = "Playback was interrupted. Use the player to try again."; });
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
