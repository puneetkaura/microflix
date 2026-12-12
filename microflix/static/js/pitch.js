const slides = Array.from(document.querySelectorAll(".slide"));
const labels = ["The premise", "The viewer", "The creator", "The billing demo"];
const nav = document.querySelector(".controls");
const previous = nav.querySelector("[data-prev]");
const next = nav.querySelector("[data-next]");
let index = 0;

function display() {
  const target = slides.findIndex(slide => "#" + slide.id === location.hash);
  index = Math.max(0, target);
  slides.forEach((slide, number) => { slide.classList.toggle("current", number === index); });
  nav.querySelector("[data-position]").textContent = (index + 1) + " / " + slides.length;
  nav.querySelector("[data-name]").textContent = labels[index];
  previous.disabled = index === 0;
  next.disabled = index === slides.length - 1;
  window.scrollTo(0, 0);
}

function jump(number) {
  if (number < 0 || number >= slides.length || number === index) return;
  history.pushState(null, "", "#" + slides[number].id);
  display();
}

previous.addEventListener("click", () => jump(index - 1));
next.addEventListener("click", () => jump(index + 1));
window.addEventListener("popstate", display);
window.addEventListener("hashchange", display);
document.addEventListener("keydown", event => {
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const targets = {ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: slides.length - 1};
  if (!(event.key in targets)) return;
  event.preventDefault();
  jump(targets[event.key]);
});
display();
nav.hidden = false;
document.querySelector(".deck").dataset.ready = "";
