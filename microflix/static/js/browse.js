const grid = document.querySelector("[data-ratings-url]");
const genres = document.querySelector(".genre-picker");
function filterByGenre() {
  const value = new URL(location.href).searchParams.get("genre") || "";
  const links = Array.from(genres.querySelectorAll("a"));
  const active = links.find(link => link.dataset.genre === value) || links[0];
  for (const link of links) {
    if (link === active) link.setAttribute("aria-current", "true");
    else link.removeAttribute("aria-current");
  }
  let visible = 0;
  for (const card of grid.querySelectorAll("[data-film]")) {
    card.hidden = Boolean(active.dataset.genre && card.dataset.genre !== active.dataset.genre);
    if (!card.hidden) visible++;
  }
  document.querySelector("[data-genre-empty]").hidden = visible !== 0;
}
genres.addEventListener("click", event => {
  const link = event.target.closest("a");
  if (!link || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey || event.button !== 0) return;
  event.preventDefault();
  if (link.href !== location.href) history.pushState(null, "", link.href);
  filterByGenre();
});
window.addEventListener("popstate", filterByGenre);
filterByGenre();

let revision = 0;

async function refreshScores() {
  if (document.hidden) return;
  const version = ++revision;
  try {
    const response = await fetch(grid.dataset.ratingsUrl);
    if (!response.ok) return;
    const scores = await response.json();
    if (version !== revision) return;
    for (const card of grid.querySelectorAll("[data-film]")) {
      if (scores[card.dataset.film]) card.querySelector("[data-score]").textContent = scores[card.dataset.film];
    }
  } catch { /* Keep the last confirmed scores while offline. */ }
}
const picker = document.querySelector("#rating-picker");
if (picker) {
  const form = picker.querySelector("[data-vote]");
  const meter = form.querySelector(".star-meter");
  const feedback = form.querySelector(".rating-feedback");
  const closeButton = picker.querySelector(".close-rating");
  let opener;

  function preview(value) {
    if (meter.inert) return;
    for (const star of meter.children) {
      star.classList.toggle("filled", Number(star.value) <= Number(value));
    }
    feedback.textContent = value ? Number(value) + (Number(value) === 1 ? " star" : " stars") : "Tap a half or whole star.";
  }

  grid.addEventListener("click", event => {
    const trigger = event.target.closest("[data-rate]");
    if (!trigger) return;
    opener = trigger;
    form.action = trigger.dataset.rate;
    const card = trigger.closest("[data-film]");
    picker.querySelector("#rating-film").textContent = card.querySelector("h3").textContent;
    picker.querySelector("#rating-heading").textContent = trigger.dataset.ownScore ? "Edit your rating" : "Your rating";
    for (const star of meter.children) {
      star.setAttribute("aria-pressed", Number(star.value) === Number(trigger.dataset.ownScore));
    }
    picker.showModal();
    preview(trigger.dataset.ownScore);
  });
  closeButton.addEventListener("click", () => picker.close());
  picker.addEventListener("cancel", event => {
    if (meter.inert) event.preventDefault();
  });
  picker.addEventListener("click", event => {
    if (meter.inert || event.target !== picker) return;
    const box = picker.getBoundingClientRect();
    if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) picker.close();
  });
  meter.addEventListener("pointerover", event => {
    if (event.target.matches("button")) preview(event.target.value);
  });
  meter.addEventListener("pointerleave", () => preview(opener.dataset.ownScore));
  meter.addEventListener("focusin", event => preview(event.target.value));

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (!event.submitter || meter.inert) return;
    const trigger = opener;
    const card = trigger.closest("[data-film]");
    const score = event.submitter.value;
    const fields = new FormData(form);
    fields.set("score", score);
    preview(score);
    meter.inert = true;
    meter.setAttribute("aria-busy", "true");
    closeButton.disabled = true;
    feedback.textContent = "Saving " + score + (score === "1" ? " star…" : " stars…");
    try {
      const response = await fetch(form.action, {
        method: "POST", body: fields, headers: {Accept: "application/json"},
        signal: AbortSignal.timeout(12000)
      });
      if (response.redirected) { location.assign(response.url); return; }
      if (!response.ok) throw new Error();
      const result = await response.json();
      revision++;
      trigger.dataset.ownScore = score;
      trigger.querySelector("[data-own-value]").textContent = score;
      const ownRating = trigger.querySelector(".own-rating");
      ownRating.hidden = false;
      trigger.setAttribute("aria-describedby", trigger.querySelector(".collection-score").id + " " + ownRating.id);
      trigger.querySelector("[data-rating-action]").textContent = "Edit";
      card.querySelector("[data-score]").textContent = result.rating;
      card.querySelector(".vote-status").textContent = "Saved · " + score + (score === "1" ? " star" : " stars");
      if (opener === trigger && picker.open) picker.close();
    } catch {
      const message = "Couldn’t confirm your rating. Tap a star to retry.";
      card.querySelector(".vote-status").textContent = message;
      if (opener === trigger) feedback.textContent = message;
    } finally {
      meter.inert = false;
      meter.removeAttribute("aria-busy");
      closeButton.disabled = false;
    }
  });
}
setInterval(refreshScores, 10000);
document.addEventListener("visibilitychange", refreshScores);
