from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.templatetags.static import static


class Film(models.Model):
    title = models.CharField(max_length=200)
    slug = models.SlugField(unique=True)
    uploader = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, editable=False,
    )
    source_credit = models.CharField(max_length=120, blank=True)
    source_url = models.URLField(blank=True)
    cover_url = models.URLField(blank=True)
    duration_seconds = models.PositiveIntegerField(default=0)
    mux_playback_id = models.CharField(
        "Signed Mux playback ID", max_length=128, blank=True,
    )
    published = models.BooleanField(default=False)

    class Meta:
        ordering = ["-pk"]

    def __str__(self):
        return self.title

    def clean(self):
        if self.published and not (self.playback_id and self.duration_seconds):
            message = "Add a signed playback ID and duration before publishing."
            raise ValidationError(message)

    @property
    def playback_id(self):
        if self.slug == "dummy-movie-1" and not self.mux_playback_id:
            return settings.MUX_PLAYBACK_ID
        return self.mux_playback_id

    @property
    def poster(self):
        if self.slug == "dummy-movie-1" and not self.cover_url:
            return static("images/films/dummy-movie-1.jpg")
        return self.cover_url

    @property
    def duration(self):
        minutes, seconds = divmod(self.duration_seconds, 60)
        return f"{minutes}m {seconds:02}s" if minutes else f"{seconds} seconds"
