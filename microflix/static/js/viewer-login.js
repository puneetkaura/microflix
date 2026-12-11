// Keep the film and headline in place while Django handles each sign-in step.
const welcome = document.querySelector(".welcome");
welcome.querySelector("form").noValidate = true;

function showError(form, message, field) {
  const error = form.querySelector("#error");
  error.textContent = message;
  error.hidden = false;
  if (field) {
    field.setAttribute("aria-invalid", "true");
    const description = field.id === "code" ? "sent error" : "error";
    field.setAttribute("aria-describedby", description);
    field.focus();
    if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
      field.animate([
        { transform: "translateX(0)" }, { transform: "translateX(-4px)" },
        { transform: "translateX(3px)" }, { transform: "translateX(0)" }
      ], { duration: 200, easing: "ease-out" });
    }
  }
}

welcome.addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  if (form.getAttribute("aria-busy") === "true") return;
  const button = event.submitter || form.querySelector(".primary");
  const field = form.querySelector("input:not([type=hidden])");
  if (!button.formNoValidate && !field.validity.valid) {
    const message = field.id === "code"
      ? "Enter all four digits from your email. Every digit gets a speaking part."
      : "Enter an email address like you@example.com.";
    showError(form, message, field);
    return;
  }

  const data = new FormData(form);
  data.set("action", button.value);
  form.setAttribute("aria-busy", "true");
  const label = button.textContent;
  button.textContent = { send: "Sending…", verify: "Signing in…", change: "One moment…" }[button.value];
  try {
    const endpoint = new URL(form.getAttribute("action"), location.href);
    const response = await fetch(endpoint, { method: "POST", body: data });
    if (!response.ok) throw new Error("Unavailable");
    if (new URL(response.url).pathname !== endpoint.pathname) {
      location.replace(response.url);
      return;
    }
    const page = new DOMParser().parseFromString(await response.text(), "text/html");
    const next = page.querySelector(".entry");
    if (!next) throw new Error("Missing sign-in form");
    next.noValidate = true;
    form.replaceWith(next);
    const nextField = next.querySelector("input:not([type=hidden])");
    const error = next.querySelector("#error");
    if (!error.hidden) {
      showError(next, error.textContent, nextField);
    } else {
      next.classList.add("reveal");
      nextField.focus({ preventScroll: true });
    }
  } catch {
    showError(form, "We lost the connection. Check your internet and try again.");
  } finally {
    form.removeAttribute("aria-busy");
    button.textContent = label;
  }
});
