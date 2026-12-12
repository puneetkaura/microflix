from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import uuid4

from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.shortcuts import redirect
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from django.views.generic import DetailView
from django.views.generic import RedirectView
from django.views.generic import UpdateView

from microflix.metronome.history import usage_context
from microflix.stripe_billing.card_setup import viewing_threshold
from microflix.users.models import User

if TYPE_CHECKING:
    from django.db.models import QuerySet


class UserDetailView(LoginRequiredMixin, DetailView):
    model = User
    slug_field = "username"
    slug_url_kwarg = "username"


user_detail_view = UserDetailView.as_view()


class UserUpdateView(LoginRequiredMixin, SuccessMessageMixin, UpdateView):
    model = User
    fields = ["name"]
    success_message = _("Information successfully updated")

    def get_success_url(self) -> str:
        assert self.request.user.is_authenticated  # type guard
        return self.request.user.get_absolute_url()

    def get_object(self, queryset: QuerySet | None = None) -> User:
        assert self.request.user.is_authenticated  # type guard
        return self.request.user


user_update_view = UserUpdateView.as_view()


class UserRedirectView(LoginRequiredMixin, RedirectView):
    permanent = False

    def get_redirect_url(self) -> str:
        return reverse("users:detail", kwargs={"username": self.request.user.username})


user_redirect_view = UserRedirectView.as_view()


class NameForm(forms.Form):
    name = forms.CharField(max_length=255, required=False)


@never_cache
@login_required(login_url="home", redirect_field_name=None)
@require_http_methods(["GET", "POST"])
def viewer_profile(request):
    form = NameForm(
        request.POST if request.method == "POST" else None,
        initial={"name": request.user.name},
    )
    if request.method == "POST" and form.is_valid():
        request.user.name = form.cleaned_data["name"]
        request.user.save(update_fields=["name"])
        return redirect(f"{reverse('viewer_profile')}?saved=1")
    setup = getattr(request.user, "viewercardsetup", None)
    return render(
        request,
        "pages/profile.html",
        {
            "setup": setup,
            "generation": setup.generation if setup else uuid4(),
            "public_key": settings.STRIPE_PUBLISHABLE_KEY,
            "viewing_threshold": viewing_threshold(),
            "endpoint": reverse("viewer_card_setup"),
            "name_form": form, "saved": request.GET.get("saved") == "1",
            "billing_feedback": request.session.pop("billing_feedback", ""),
            **usage_context(request.user, request.GET.get("page")),
        },
    )
