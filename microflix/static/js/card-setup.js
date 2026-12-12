const billingForm = document.querySelector("[data-bill-usage]");
if (billingForm) {
  const button = billingForm.querySelector("button");
  billingForm.addEventListener("submit", () => {
    button.disabled = true;
    button.textContent = "Checking billing…";
  });
  window.addEventListener("pageshow", () => {
    button.disabled = false;
    button.textContent = "Bill eligible usage";
  });
}

const form = document.querySelector("[data-card-setup]");
if (form) {
  const status = form.querySelector("[data-status]");
  const save = form.querySelector("[data-save]");
  const helper = form.querySelector("[data-test-card]");
  const next = form.querySelector("[data-continue]");
  const entry = form.querySelector("[data-entry]");
  const fieldNote = form.querySelector("[data-field-note]");
  const manualNote = fieldNote.textContent;
  const fields = new Map();
  let stripe;
  let ready = false;
  let saving = false;
  let saved = false;

  function message(text, state = "") {
    status.textContent = text;
    status.dataset.state = state;
  }

  function updateButtons() {
    helper.disabled = saving || saved;
    save.disabled = saving || saved || !ready;
  }

  async function request(action) {
    const data = new FormData(form);
    data.set("action", action);
    const response = await fetch(form.action, {method: "POST", body: data});
    if (response.redirected) {
      location.assign(response.url);
      throw new Error("Please sign in again.");
    }
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Something interrupted card setup. Please try again.");
    return result;
  }

  function complete(result, usedHelper) {
    if (!result.next) throw new Error("Stripe is still confirming your card. Please try again.");
    saved = true;
    entry.hidden = !usedHelper;
    save.hidden = true;
    helper.hidden = true;
    next.href = form.hasAttribute("data-inline") ? location.pathname + "#usage" : result.next;
    next.hidden = false;
    message(usedHelper ? "Test Visa ending in 4242 saved. You paid $0." : "Your card is saved. You paid $0.", "success");
    next.focus();
  }

  function mountFields() {
    stripe = window.Stripe(form.dataset.key);
    const elements = stripe.elements();
    const mounted = new Set();
    const slots = form.querySelectorAll("[data-stripe-field]");
    const style = {
      base: {
        color: "#faf8f3", fontFamily: "Arial, sans-serif", fontSize: "16px",
        lineHeight: "22px", "::placeholder": {color: "#8e8b96"},
      },
      invalid: {color: "#ffabb6"},
    };
    for (const slot of slots) {
      const type = slot.dataset.stripeField;
      const options = {style, placeholder: ""};
      if (type === "cardNumber") options.disableLink = true;
      const element = elements.create(type, options);
      fields.set(type, element);
      element.on("ready", () => {
        mounted.add(type);
        if (mounted.size === slots.length) {
          ready = true;
          updateButtons();
          if (!saving && !saved) message("");
        }
      });
      element.on("change", event => {
        if (!saving && !saved) message(event.error?.message || "", event.error ? "error" : "");
      });
      element.mount(slot);
    }
  }

  async function loadFields() {
    const help = "Card fields couldn’t load. Refresh the page or use the Stripe test card.";
    try {
      if (!form.dataset.key.startsWith("pk_test_")) throw new Error(help);
      if (!window.Stripe) {
        await new Promise((resolve, reject) => {
          const script = document.createElement("script");
          script.src = "https://js.stripe.com/clover/stripe.js";
          script.onload = resolve;
          script.onerror = () => reject(new Error(help));
          document.head.append(script);
        });
      }
      if (!saved) mountFields();
    } catch {
      if (!saving && !saved) message(help, "error");
    }
  }

  // Secure Elements stay mounted for manual entry. Only public sandbox examples
  // appear in these read-only slots; Stripe confirms the test Visa server-side.
  function showExampleFields(show) {
    fieldNote.textContent = show ? "Stripe test Visa · Sandbox details" : manualNote;
    for (const slot of form.querySelectorAll("[data-stripe-field]")) {
      slot.hidden = show;
      const example = slot.nextElementSibling;
      example.hidden = !show;
      example.textContent = "";
    }
  }

  async function fillTestVisa() {
    showExampleFields(true);
    entry.scrollIntoView({block: "nearest", behavior: "instant"});
    const examples = [
      ["cardNumber", "4242 4242 4242 4242"],
      ["cardExpiry", "12 / " + String(new Date().getFullYear() + 3).slice(-2)],
      ["cardCvc", "123"],
    ];
    const animate = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    for (const [name, value] of examples) {
      const field = form.querySelector(`[data-test-field="${name}"]`);
      field.setAttribute("data-typing", "");
      if (animate) {
        for (const digit of value) {
          field.textContent += digit;
          await new Promise(resolve => setTimeout(resolve, 48));
        }
      } else {
        field.textContent = value;
      }
      field.removeAttribute("data-typing");
    }
  }

  async function saveCard(usedHelper) {
    if (saving || saved || (!usedHelper && !ready)) return;
    saving = true;
    updateButtons();
    message(usedHelper ? "Filling in the Stripe test card…" : "Saving your card with Stripe…");
    try {
      if (usedHelper) {
        await fillTestVisa();
        message("Saving the test Visa with Stripe…");
        complete(await request("test_visa"), true);
      } else {
        const setup = await request("start");
        if (setup.next) {
          complete(setup, false);
        } else {
          const confirmation = await stripe.confirmCardSetup(setup.client_secret, {
            payment_method: {card: fields.get("cardNumber")},
          });
          if (confirmation.error) throw new Error(confirmation.error.message);
          complete(await request("finish"), false);
        }
      }
    } catch (error) {
      if (usedHelper) showExampleFields(false);
      message(error.message || "Couldn’t save this card. Please try again.", "error");
    } finally {
      saving = false;
      updateButtons();
    }
  }

  form.addEventListener("submit", event => {
    event.preventDefault();
    saveCard(false);
  });
  helper.addEventListener("click", () => saveCard(true));

  if (new URLSearchParams(location.search).has("setup_intent_client_secret")) {
    history.replaceState(null, "", form.action);
    request("finish").then(result => complete(result, false)).catch(async error => {
      await loadFields();
      message(error.message, "error");
    });
  } else {
    loadFields();
  }
}
