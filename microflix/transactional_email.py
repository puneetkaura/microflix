"""Compose Microflix transactional messages for the configured Django mail backend."""

from decimal import Decimal
from urllib.parse import urlsplit

from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import reverse


def _message(template, recipient, subject, context):
    context = {**context, "subject": subject}
    name = f"account/email/{template}"
    message = EmailMultiAlternatives(
        subject=subject,
        body=render_to_string(f"{name}.txt", context).strip(),
        to=[recipient],
    )
    message.attach_alternative(render_to_string(f"{name}.html", context), "text/html")
    return message


def sign_in_code(*, recipient, code, lifetime_minutes, receipt_url):
    return _message(
        "viewer_code",
        recipient,
        "Your Microflix sign-in code",
        {
            "code": code,
            "lifetime_minutes": lifetime_minutes,
            "receipt_url": receipt_url,
        },
    )


def _usd(cents):
    return f"${Decimal(cents).scaleb(-2):,.2f}"


def _stripe_invoice_link(value):
    if not value:
        return ""
    try:
        url = urlsplit(value)
    except ValueError:
        return ""
    if (
        url.scheme == "https"
        and url.netloc == "invoice.stripe.com"
        and url.path.startswith("/i/")
        and not any(char.isspace() or char == "\\" for char in value)
    ):
        return value
    return ""


def paid_usage_receipt(  # noqa: PLR0913
    *,
    recipient,
    invoice_number,
    amount_paid_cents,
    usage_url,
    usage_lines=(),
    usage_period="",
    stripe_invoice_url="",
    currency="usd",
    test_mode=False,
):
    """Compose a receipt using the verified paid invoice and its line items."""
    if currency.lower() != "usd":
        msg = "Microflix viewing rates are denominated in USD."
        raise ValueError(msg)
    if usage_url != "https://microflix.site" + reverse("viewer_usage"):
        msg = "Use the canonical Microflix usage dashboard link."
        raise ValueError(msg)
    kind = "test usage receipt" if test_mode else "usage receipt"
    return _message(
        "paid_usage_receipt",
        recipient,
        f"Your Microflix {kind}",
        {
            "invoice_number": invoice_number,
            "amount": f"{_usd(amount_paid_cents)} USD",
            "usage_url": usage_url,
            "usage_period": usage_period,
            "usage_lines": [
                {
                    "film_title": line["film_title"],
                    "billable_seconds": line["billable_seconds"],
                    "rate": _usd(line["rate_cents"]),
                    "amount": _usd(line["amount_cents"]),
                }
                for line in usage_lines
            ],
            "stripe_invoice_url": _stripe_invoice_link(stripe_invoice_url),
            "test_mode": test_mode,
        },
    )
