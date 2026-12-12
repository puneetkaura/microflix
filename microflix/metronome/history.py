from decimal import Decimal
from uuid import UUID

from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import CharField
from django.db.models import F
from django.db.models import Sum
from django.db.models import Value
from django.db.models.functions import Cast

from microflix.stripe_billing.models import ViewingSession

from .models import BillingAccount
from .models import InvoiceUsage
from .models import PaidInvoice


def activity_index(query, timestamp, kind):
    # A stable, narrow union lets Postgres page both kinds of activity together.
    return query.order_by().values(
        happened=F(timestamp),
        kind=Value(kind),
        row_id=Cast("pk", CharField()),
    )


def usage_context(viewer, page_number):
    sessions = ViewingSession.objects.filter(viewer=viewer)
    invoices = PaidInvoice.objects.filter(
        account__viewer=viewer,
        confirmed_at__isnull=False,
    )
    allocations = InvoiceUsage.objects.filter(
        invoice__in=invoices,
        increment__session__viewer=viewer,
    )
    total = sessions.aggregate(cents=Sum("usage_cents", default=0))["cents"]
    billed = allocations.aggregate(
        cents=Sum(F("seconds") * F("increment__session__rate_cents"), default=0),
    )["cents"]
    activity = (
        activity_index(sessions, "started_at", "watch")
        .union(
            activity_index(invoices, "paid_at", "payment"),
            all=True,
        )
        .order_by("-happened", "kind", "-row_id")
    )
    page = Paginator(activity, 20).get_page(page_number)
    rows = list(page.object_list)
    watches = sessions.select_related("film").in_bulk(
        [row["row_id"] for row in rows if row["kind"] == "watch"],
    )
    payments = invoices.in_bulk(
        [row["row_id"] for row in rows if row["kind"] == "payment"],
    )
    paid_by_watch = dict(
        allocations.filter(increment__session_id__in=watches)
        .values_list("increment__session_id")
        .annotate(total=Sum("seconds")),
    )
    for row in rows:
        if row["kind"] == "payment":
            row["invoice"] = payments[row["row_id"]]
            continue
        watch = watches[UUID(row["row_id"])]
        paid = paid_by_watch.get(watch.pk, 0) * watch.rate_cents
        row.update(
            watch=watch,
            billed=Decimal(paid).scaleb(-2),
            unbilled=Decimal(watch.usage_cents - paid).scaleb(-2),
        )
    return {
        "activity": rows,
        "page": page,
        "billed": Decimal(billed).scaleb(-2),
        "unbilled": Decimal(total - billed).scaleb(-2),
        "metro_connected": bool(settings.METRONOME_API_TOKEN)
        and BillingAccount.objects.filter(viewer=viewer).exists(),
    }
