from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include
from django.urls import path
from django.views import defaults as default_views
from django.views.generic import TemplateView

from microflix import catalog
from microflix.metronome.views import bill_usage
from microflix.metronome.views import metronome_dashboard
from microflix.metronome.views import viewer_usage
from microflix.metronome.views import webhook as metronome_webhook
from microflix.stripe_billing.card_setup import card_setup
from microflix.stripe_billing.card_setup import stripe_portal
from microflix.stripe_billing.views import webhook as stripe_webhook
from microflix.users.views import viewer_profile

urlpatterns = [
    path("", catalog.home, name="home"),
    path("webhooks/stripe/", stripe_webhook, name="stripe_webhook"),
    path("webhooks/metronome/", metronome_webhook, name="metronome_webhook"),
    path("architecture/", catalog.architecture, name="architecture"),
    path(
        "demo/slide-deck",
        TemplateView.as_view(template_name="pitch/deck.html"),
        name="pitch_deck",
    ),
    path("browse/", catalog.browse, name="browse"),
    path("browse/ratings/", catalog.browse_ratings, name="browse_ratings"),
    path("browse/rate/<slug:slug>/", catalog.rate_film, name="rate_film"),
    path("profile/metronome/", metronome_dashboard, name="metronome_dashboard"),
    path("profile/stripe/", stripe_portal, name="stripe_portal"),
    path("profile/bill/", bill_usage, name="bill_usage"),
    path("profile/usage/", viewer_usage, name="viewer_usage"),
    path(
        "profile/receipts/confirm/<str:token>/",
        catalog.confirm_receipt_email,
        name="confirm_receipt_email",
    ),
    path("profile/card/", card_setup, name="viewer_card_setup"),
    path("profile/", viewer_profile, name="viewer_profile"),
    path("films/<slug:slug>/", catalog.film_detail, name="film_detail"),
    path("films/<slug:slug>/play/", catalog.playback, name="playback"),
    path("viewing/<uuid:pk>/usage/", catalog.viewing_usage, name="viewing_usage"),
    path("logout/", catalog.sign_out, name="viewer_logout"),
    path("manifest.webmanifest", catalog.manifest, name="web_manifest"),
    path(
        "about/",
        TemplateView.as_view(template_name="pages/about.html"),
        name="about",
    ),
    # Django Admin, use {% url 'admin:index' %}
    path(settings.ADMIN_URL, admin.site.urls),
    # User management
    path("users/", include("microflix.users.urls", namespace="users")),
    path("accounts/", include("allauth.urls")),
    # Your stuff: custom urls includes go here
    # ...
    # Media files
    *static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT),
]


if settings.DEBUG:
    # This allows the error pages to be debugged during development, just visit
    # these url in browser to see how these error pages look like.
    urlpatterns += [
        path(
            "400/",
            default_views.bad_request,
            kwargs={"exception": Exception("Bad Request!")},
        ),
        path(
            "403/",
            default_views.permission_denied,
            kwargs={"exception": Exception("Permission Denied")},
        ),
        path(
            "404/",
            default_views.page_not_found,
            kwargs={"exception": Exception("Page not Found")},
        ),
        path("500/", default_views.server_error),
    ]
    if "debug_toolbar" in settings.INSTALLED_APPS:
        import debug_toolbar

        urlpatterns = [
            path("__debug__/", include(debug_toolbar.urls)),
            *urlpatterns,
        ]
