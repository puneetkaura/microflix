const form = document.querySelector("[data-card-setup]");
if (form) {
  const status = form.querySelector("[data-status]");
  const spinner = form.querySelector("[data-spinner]");
  const manual = form.querySelector('[value="manual"]');
  const actions = form.querySelector("[data-actions]");
  const next = form.querySelector("[data-continue]");
  const preview = form.querySelector("[data-preview]");
  const number = form.querySelector("[data-number]");
  const brand = form.querySelector("[data-brand]");
  const field = form.querySelector("[data-element]");
  let stripe;
  let elements;

  async function request(action) {
    const data = new FormData(form);
    data.set("action", action);
    const response = await fetch(form.action, {method: "POST", body: data});
    if (response.redirected) {
      location.assign(response.url);
      throw new Error("Please sign in again.");
    }
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Refresh and try again.");
    return result;
  }

  function complete(result) {
    actions.hidden = true;
    field.hidden = true;
    next.href = form.hasAttribute("data-inline") ? location.pathname + "#usage" : result.next;
    next.hidden = false;
    status.textContent = "✓ Test card saved with Stripe. Charged $0.00.";
    status.className = "text-sm font-semibold text-emerald-300";
    next.focus({preventScroll: true});
  }

  async function fillVisa() {
    preview.hidden = false;
    field.hidden = true;
    brand.textContent = "Visa · Stripe sandbox";
    const groups = ["••••", "••••", "••••", "••••"];
    for (let i = 0; i < groups.length; i++) {
      groups[i] = "4242";
      number.textContent = groups.join(" ");
      if (!matchMedia("(prefers-reduced-motion: reduce)").matches)
        await new Promise(resolve => setTimeout(resolve, 85));
    }
  }

  async function saveVisa() {
    status.textContent = "Preparing your test Visa…";
    const [setup] = await Promise.all([request("start"), fillVisa()]);
    if (setup.next) { complete(setup); return; }
    status.textContent = "Saving Visa ending in 4242 with Stripe…";
    const result = await request("test_visa");
    if (!result.next) throw new Error("Stripe has not confirmed this card yet.");
    complete(result);
  }

  async function openCardFields() {
    if (!form.dataset.key.startsWith("pk_test_")) throw new Error("Stripe test mode is unavailable.");
    if (!window.Stripe) {
      await new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = "https://js.stripe.com/clover/stripe.js";
        script.onload = resolve;
        script.onerror = () => reject(new Error("Couldn’t load Stripe. Try Add a test card."));
        document.head.append(script);
      });
    }
    const result = await request("start");
    if (result.next) { complete(result); return; }
    stripe = window.Stripe(form.dataset.key);
    elements = stripe.elements({clientSecret: result.client_secret, appearance: {theme: "night"}});
    elements.create("payment").mount(field);
    manual.textContent = "Save entered card";
    status.textContent = "Use sandbox card details only.";
  }

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (form.getAttribute("aria-busy") === "true") return;
    form.setAttribute("aria-busy", "true");
    spinner.hidden = false;
    const buttons = actions.querySelectorAll("button");
    buttons.forEach(button => button.disabled = true);
    status.className = "text-sm font-medium text-base-content/80";
    try {
      if (event.submitter?.value !== "manual") await saveVisa();
      else if (!elements || field.hidden) {
        status.textContent = "Opening Stripe…";
        preview.hidden = true;
        field.hidden = false;
        if (!elements) await openCardFields();
        else status.textContent = "Use sandbox card details only.";
      } else {
        status.textContent = "Confirming your card with Stripe…";
        const result = await stripe.confirmSetup({elements, redirect: "if_required",
          confirmParams: {return_url: form.action}});
        if (result.error) throw new Error(result.error.message);
        complete(await request("finish"));
      }
    } catch (error) {
      status.className = "text-sm font-medium text-rose-300";
      status.textContent = error.message || "Couldn’t confirm the card. Try again.";
    } finally {
      spinner.hidden = true;
      form.removeAttribute("aria-busy");
      buttons.forEach(button => button.disabled = false);
    }
  });

  if (new URLSearchParams(location.search).has("setup_intent_client_secret")) {
    history.replaceState(null, "", form.action);
    request("finish").then(complete).catch(error => status.textContent = error.message);
  }
}
