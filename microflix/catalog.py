"""Demo collection of open films from Blender Studio and the Blender Foundation."""

from django.db import transaction
from django.shortcuts import render

FILMS = (
    {
        "slug": "charge",
        "title": "Charge",
        "genre": "Sci-fi",
        "year": 2022,
        "minutes": 4,
        "cover": "images/films/charge.webp",
        "stream": "https://video.blender.org/object-storage/web_videos/70528f27-fd51-479f-8146-abb5a7a81fff-720.mp4",
    },
    {
        "slug": "sintel",
        "title": "Sintel",
        "genre": "Fantasy",
        "year": 2010,
        "minutes": 15,
        "cover": "images/films/sintel.webp",
        "stream": "https://video.blender.org/object-storage/web_videos/0eb052d0-fd51-43e6-aa33-ecdbf77a5d40-720.mp4",
    },
    {
        "slug": "cosmos-laundromat",
        "title": "Cosmos Laundromat",
        "genre": "Sci-fi",
        "year": 2015,
        "minutes": 12,
        "cover": "images/films/cosmos-laundromat.webp",
        "stream": "https://video.blender.org/object-storage/web_videos/f507dfdc-e73e-45a4-9778-d758cbe1ce96-720.mp4",
    },
    {
        "slug": "elephants-dream",
        "title": "Elephants Dream",
        "genre": "Surreal",
        "year": 2006,
        "minutes": 11,
        "cover": "images/films/elephants-dream.webp",
        "stream": "https://video.blender.org/object-storage/web_videos/cccc3e60-0291-4ecc-aa56-39b2e2c7d0d5-720.mp4",
    },
    {
        "slug": "sprite-fright",
        "title": "Sprite Fright",
        "genre": "Dark comedy",
        "year": 2021,
        "minutes": 10,
        "cover": "images/films/sprite-fright.webp",
        "stream": "https://video.blender.org/object-storage/web_videos/a69d68a5-a0e0-4a80-9d66-49f093c97aaf-720.mp4",
    },
    {
        "slug": "wing-it",
        "title": "Wing It!",
        "genre": "Comedy",
        "year": 2023,
        "minutes": 4,
        "cover": "images/films/wing-it.webp",
        "stream": "https://video.blender.org/object-storage/web_videos/1be4c93c-1fd2-498d-adc7-50126823033e-480.mp4",
    },
    {
        "slug": "big-buck-bunny",
        "title": "Big Buck Bunny",
        "genre": "Comedy",
        "year": 2008,
        "minutes": 10,
        "cover": "images/films/big-buck-bunny.webp",
        "stream": "https://video.blender.org/object-storage/web_videos/bf1f3fb5-b119-4f9f-9930-8e20e892b898-720.mp4",
    },
    {
        "slug": "spring",
        "title": "Spring",
        "genre": "Fantasy",
        "year": 2019,
        "minutes": 8,
        "cover": "images/films/spring.webp",
        "stream": "https://video.blender.org/object-storage/web_videos/3d95fb3d-c866-42c8-9db1-fe82f48ccb95-720.mp4",
    },
)

FEATURED = FILMS[-1]
COLLECTIONS = (
    ("Other worlds", FILMS[:4]),
    ("Animation spotlight", FILMS[4:]),
)


@transaction.non_atomic_requests
def home(request):
    return render(
        request,
        "pages/home.html",
        {"featured": FEATURED, "collections": COLLECTIONS},
    )


@transaction.non_atomic_requests
def manifest(request):
    return render(
        request,
        "manifest.webmanifest",
        content_type="application/manifest+json",
    )
