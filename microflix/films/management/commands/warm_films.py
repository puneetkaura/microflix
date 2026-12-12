"""Warm Mux startup segments without opening viewer sessions."""

import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin

import requests
from django.core.management.base import BaseCommand
from django.core.management.base import CommandError

from microflix.films.models import Film
from microflix.playback import manifest_url
from microflix.playback import playback_media


def warm(manifest):
    with requests.Session() as client:

        def playlist(url):
            result = client.get(url, timeout=(4, 12))
            result.raise_for_status()
            return result.text.splitlines()

        master = playlist(manifest)
        variants = []
        for index, line in enumerate(master[:-1]):
            if line.startswith("#EXT-X-STREAM-INF:"):
                rate = re.search(r"\bBANDWIDTH=(\d+)", line)
                if rate:
                    variants.append((int(rate[1]), master[index + 1]))
        if not variants:
            return False
        # Pick the startup variant nearest 1 Mbps for a mobile rehearsal.
        _, path = min(variants, key=lambda variant: abs(variant[0] - 1_000_000))
        url = urljoin(manifest, path)
        segment = next(
            line for line in playlist(url) if line and not line.startswith("#")
        )
        with client.get(urljoin(url, segment), stream=True, timeout=(4, 12)) as result:
            result.raise_for_status()
            for _chunk in result.iter_content(65536):
                pass
        return True


def warm_one(item):
    title, media = item
    try:
        ok = bool(media) and warm(manifest_url(media))
    except requests.RequestException, StopIteration:
        ok = False
    return title, ok


class Command(BaseCommand):
    help = "Warm the first video segment for published films from this server's region."

    def handle(self, *args, **options):
        items = [
            (
                film.title,
                playback_media(
                    playback_id=film.playback_id,
                    duration_seconds=film.duration_seconds,
                ),
            )
            for film in Film.objects.filter(published=True)
        ]
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(warm_one, items))
        for title, success in results:
            self.stdout.write(f"{title} — {'ready' if success else 'unavailable'}")
        if not all(ok for _, ok in results):
            msg = "Some Mux startup segments could not be warmed."
            raise CommandError(msg)
