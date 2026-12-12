const form = document.querySelector("[data-card-setup]");
if (form) {
  const status = form.querySelector('[role="status"]');
  const manual = form.querySelector('[value="manual"]');
  let stripe;
  let elements;

  async function request(action) {
    const data = new FormData(form);
    data.set("action", action);
    const response = await fetch(form.action, {method: "POST", body: data});
    if (response.redirected) { location.assign(response.url); return {}; }
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Refresh and try again.");
    if (result.next) location.replace(result.next);
    return result;
  }

  async function openCardFields() {
    if (!form.dataset.key.startsWith("pk_test_")) throw new Error("Stripe test mode is unavailable.");
    if (!window.Stripe) {
      await new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = "https://js.stripe.com/clover/stripe.js";
        script.onload = resolve;
        script.onerror = () => reject(new Error("Couldn’t load Stripe. Try the test Visa helper."));
        document.head.append(script);
      });
    }
    const result = await request("start");
    if (!result.client_secret) return;
    stripe = window.Stripe(form.dataset.key);
    elements = stripe.elements({clientSecret: result.client_secret, appearance: {theme: "night"}});
    elements.create("payment").mount(form.querySelector("[data-element]"));
    manual.textContent = "Save test card";
    status.textContent = "Use sandbox card details only.";
  }

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (form.getAttribute("aria-busy") === "true") return;
    const helper = event.submitter?.value === "test_visa";
    form.setAttribute("aria-busy", "true");
    const buttons = form.querySelectorAll("button");
    buttons.forEach(button => button.disabled = true);
    status.textContent = helper || elements ? "Saving your test card…" : "Opening Stripe…";
    try {
      if (helper) await request("test_visa");
      else if (!elements) await openCardFields();
      else {
        const result = await stripe.confirmSetup({elements, redirect: "if_required",
          confirmParams: {return_url: form.action}});
        if (result.error) throw new Error(result.error.message);
        await request("finish");
      }
    } catch (error) {
      status.textContent = error.message || "Couldn’t confirm the card. Try again.";
    } finally {
      form.removeAttribute("aria-busy");
      buttons.forEach(button => button.disabled = false);
    }
  });
  if (new URLSearchParams(location.search).has("setup_intent_client_secret")) {
    history.replaceState(null, "", form.action);
    request("finish").catch(error => status.textContent = error.message);
  }
}
