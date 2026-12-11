const cards = [...document.querySelectorAll(".card")];
const films = new Map(cards.map(card => [card.dataset.play, card]));
const hero = document.querySelector(".hero");
const shelves = [...document.querySelectorAll(".shelf")];
const browse = document.querySelector('[data-section="browse"]');
const myList = document.querySelector('[data-section="saved"]');
const searchToggle = document.querySelector("#toggle-search");
const searchPanel = document.querySelector("#search-panel");
const query = document.querySelector("#query");
const heading = document.querySelector("#view-title");
const empty = document.querySelector("#empty-state");
const player = document.querySelector("#player");
const video = player.querySelector("video");
const playerSave = document.querySelector("#player-save");
const heroSave = hero.querySelector("[data-save]");
const storageKey = "microflix.watchlist.v1";
let listView = false;
let activeFilm;
let saved = new Set();

try {
  const stored = JSON.parse(localStorage.getItem(storageKey));
  if (Array.isArray(stored)) saved = new Set(stored.filter(id => films.has(id)));
} catch {
  // The list remains available for this visit when browser storage is disabled.
}

function updateSave(button, id) {
  const included = saved.has(id);
  button.textContent = included ? "✓ In My List" : "+ My List";
  button.setAttribute("aria-pressed", String(included));
}

function renderLibrary() {
  const term = query.value.trim().toLowerCase();
  const searching = !searchPanel.hidden;
  hero.hidden = listView || searching;
  heading.hidden = !hero.hidden;
  heading.textContent = searching ? "Search films" : "My List";

  let matches = 0;
  for (const shelf of shelves) {
    let visible = 0;
    for (const card of shelf.querySelectorAll(".card")) {
      const {title, genre, play} = card.dataset;
      card.hidden = (listView && !saved.has(play)) || ![title, genre].some(text => text.toLowerCase().includes(term));
      if (!card.hidden) visible++;
    }
    shelf.hidden = visible === 0;
    matches += visible;
  }
  empty.hidden = matches !== 0;
  empty.textContent = listView
    ? "Save a film with + My List to find it here on this device."
    : "No films found. Try another title or genre.";
  if (!listView && !searching) browse.setAttribute("aria-current", "page");
  else browse.removeAttribute("aria-current");
  if (listView) myList.setAttribute("aria-current", "page");
  else myList.removeAttribute("aria-current");
  updateSave(heroSave, heroSave.dataset.save);
  if (activeFilm) updateSave(playerSave, activeFilm.dataset.play);
}

function switchView(savedOnly, searching) {
  listView = savedOnly;
  searchPanel.hidden = !searching;
  searchToggle.setAttribute("aria-expanded", String(searching));
  query.value = "";
  renderLibrary();
  if (searching) query.focus();
}

function toggleSaved(id) {
  if (saved.has(id)) saved.delete(id);
  else saved.add(id);
  try {
    localStorage.setItem(storageKey, JSON.stringify([...saved]));
  } catch {
    // Saving for the current visit still works in private or restricted browsers.
  }
  renderLibrary();
}

function openFilm(card) {
  activeFilm = card;
  const {title, play, genre, year, minutes} = card.dataset;
  document.querySelector("#player-title").textContent = title;
  document.querySelector("#player-meta").textContent = [year, genre, minutes + " min"].join(" · ");
  document.querySelector("#studio-link").href = "https://studio.blender.org/films/" + play + "/";
  document.querySelector("#watch-error").hidden = true;
  updateSave(playerSave, play);
  video.poster = card.querySelector("img").src;
  video.src = card.href;
  player.showModal();
  video.play().catch(() => {
    // Native controls handle browsers that require another tap for playback.
  });
}

myList.hidden = searchToggle.hidden = heroSave.hidden = false;
browse.addEventListener("click", event => {
  event.preventDefault();
  switchView(false, false);
});
myList.addEventListener("click", () => switchView(true, false));
searchToggle.addEventListener("click", () => switchView(false, searchPanel.hidden));
query.addEventListener("input", renderLibrary);
query.addEventListener("keydown", event => {
  if (event.key === "Escape") {
    switchView(false, false);
    searchToggle.focus();
  }
});
heroSave.addEventListener("click", () => toggleSaved(heroSave.dataset.save));
playerSave.addEventListener("click", () => toggleSaved(activeFilm.dataset.play));
document.querySelectorAll("[data-play]").forEach(link => {
  link.addEventListener("click", event => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    openFilm(films.get(link.dataset.play));
  });
});
video.addEventListener("error", () => {
  if (video.hasAttribute("src")) document.querySelector("#watch-error").hidden = false;
});
player.querySelector(".close").addEventListener("click", () => player.close());
player.addEventListener("close", () => {
  video.pause();
  video.removeAttribute("src");
  video.load();
  activeFilm = null;
});
renderLibrary();
