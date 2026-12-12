from base64 import b64decode
from datetime import timedelta
from functools import lru_cache
from urllib.parse import urlencode

import jwt
from django.conf import settings
from django.utils import timezone


@lru_cache(maxsize=1)
def _signing_key(encoded):
    return jwt.get_algorithm_by_name("RS256").prepare_key(b64decode(encoded))


def player_url(*, playback_id, duration_seconds, autoplay=False):
    if not (
        playback_id and settings.MUX_SIGNING_KEY_ID and settings.MUX_SIGNING_PRIVATE_KEY
    ):
        return None
    key = _signing_key(settings.MUX_SIGNING_PRIVATE_KEY)
    claims = {
        "sub": playback_id,
        "exp": timezone.now() + timedelta(seconds=max(600, duration_seconds + 300)),
    }
    tokens = {
        f"{name}-token": jwt.encode(
            {**claims, "aud": audience},
            key,
            algorithm="RS256",
            headers={"kid": settings.MUX_SIGNING_KEY_ID},
        )
        for name, audience in (
            ("playback", "v"),
            ("thumbnail", "t"),
            ("storyboard", "s"),
        )
    }
    params = {"player": "mux-player", **tokens}
    if autoplay:
        params["autoplay"] = "any"
    return f"https://player.mux.com/{playback_id}?{urlencode(params)}"
