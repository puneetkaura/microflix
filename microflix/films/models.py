from decimal import ROUND_HALF_UP
from decimal import Decimal
from secrets import randbelow

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator
from django.core.validators import MinValueValidator
from django.db import models
from django.templatetags.static import static


def initial_rating():
    return Decimal(30 + randbelow(18)).scaleb(-1)


class Category(models.Model):
    name = models.CharField(max_length=80, unique=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name


class Film(models.Model):
    class Genre(models.TextChoices):
        ADVENTURE = "adventure", "Adventure"
        NATURE = "nature", "Nature"
        SCI_FI = "sci-fi", "Sci-fi"

    genre = models.CharField(max_length=12, choices=Genre, default=Genre.ADVENTURE)

    base_rating = models.DecimalField(
        max_digits=2,
        decimal_places=1,
        default=initial_rating,
        validators=[
            MinValueValidator(Decimal("3.0")),
            MaxValueValidator(Decimal("4.7")),
        ],
    )
    categories = models.ManyToManyField(Category, blank=True, related_name="films")
    is_trending = models.BooleanField(default=False)
    is_premium = models.BooleanField(default=False, db_default=False)
    cents_per_second = models.PositiveSmallIntegerField(
        default=1,
        help_text="US cents per full second watched. Set to 0 for a free film.",
    )
    title = models.CharField(max_length=200)
    slug = models.SlugField(unique=True)
    uploader = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        editable=False,
    )
    source_credit = models.CharField(max_length=120, blank=True)
    source_url = models.URLField(blank=True)
    cover_url = models.URLField(blank=True)
    duration_seconds = models.PositiveIntegerField(default=0)
    mux_playback_id = models.CharField(
        "Signed Mux playback ID",
        max_length=128,
        blank=True,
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

    @classmethod
    def rated_films(cls):
        return cls.objects.filter(published=True).annotate(
            votes=models.Count("ratings"),
            points=models.Sum("ratings__score", default=0),
        )

    @property
    def rating(self):
        return ((self.base_rating + self.points) / (1 + self.votes)).quantize(
            Decimal("0.1"),
            rounding=ROUND_HALF_UP,
        )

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
    def rate_label(self):
        if self.cents_per_second >= 100:  # noqa: PLR2004
            return f"${Decimal(self.cents_per_second).scaleb(-2):.2f}"
        return f"{self.cents_per_second}¢"

    @property
    def full_watch_price(self):
        return Decimal(self.duration_seconds * self.cents_per_second).scaleb(-2)

    @property
    def duration(self):
        minutes, seconds = divmod(self.duration_seconds, 60)
        return f"{minutes}m {seconds:02}s" if minutes else f"{seconds} seconds"


STAR_SCORES = tuple(Decimal(n) / 2 for n in range(1, 11))


class FilmRating(models.Model):
    film = models.ForeignKey(Film, on_delete=models.CASCADE, related_name="ratings")
    viewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    score = models.DecimalField(max_digits=2, decimal_places=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["film", "viewer"],
                name="one_rating_per_viewer",
            ),
            models.CheckConstraint(
                condition=models.Q(score__in=STAR_SCORES),
                name="film_rating_half_star_steps",
            ),
        ]

    def __str__(self):
        return f"{self.film_id}: {self.score}/5"
