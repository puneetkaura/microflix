const grid = document.querySelector("[data-ratings-url]");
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
  let opener;

  function preview(value) {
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
    for (const star of meter.children) {
      star.setAttribute("aria-pressed", Number(star.value) === Number(trigger.dataset.ownScore));
    }
    picker.showModal();
    preview(trigger.dataset.ownScore);
  });
  picker.querySelector(".close-rating").addEventListener("click", () => picker.close());
  picker.addEventListener("click", event => {
    if (event.target !== picker) return;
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
    if (!event.submitter || form.inert) return;
    const trigger = opener;
    const card = trigger.closest("[data-film]");
    const score = event.submitter.value;
    const fields = new FormData(form);
    fields.set("score", score);
    form.inert = true;
    feedback.textContent = "Saving…";
    try {
      const response = await fetch(form.action, {
        method: "POST", body: fields, headers: {Accept: "application/json"}
      });
      if (response.redirected) { location.assign(response.url); return; }
      if (!response.ok) throw new Error();
      const result = await response.json();
      revision++;
      trigger.dataset.ownScore = score;
      card.querySelector("[data-score]").textContent = result.rating;
      card.querySelector(".vote-status").textContent = "Saved · " + score + (score === "1" ? " star" : " stars");
      if (opener === trigger && picker.open) picker.close();
    } catch {
      const message = "Couldn’t save your rating. Try again.";
      card.querySelector(".vote-status").textContent = message;
      if (opener === trigger) feedback.textContent = message;
    } finally { form.inert = false; }
  });
}
setInterval(refreshScores, 10000);
document.addEventListener("visibilitychange", refreshScores);
