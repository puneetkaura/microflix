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
grid.addEventListener("submit", async event => {
  const form = event.target.closest("[data-vote]");
  if (!form) return;
  event.preventDefault();
  const card = form.closest("[data-film]");
  const status = card.querySelector(".vote-status");
  const button = form.querySelector("button");
  button.disabled = true;
  try {
    const response = await fetch(form.action, {
      method: "POST", body: new FormData(form), headers: {Accept: "application/json"}
    });
    if (response.redirected) { location.assign(response.url); return; }
    if (!response.ok) throw new Error();
    const result = await response.json();
    revision++;
    card.querySelector("[data-score]").textContent = result.rating;
    status.textContent = "Your rating was saved.";
  } catch {
    status.textContent = "Couldn’t save your rating. Try again.";
  } finally { button.disabled = false; }
});
setInterval(refreshScores, 10000);
document.addEventListener("visibilitychange", refreshScores);
