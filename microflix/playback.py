from base64 import b64decode
from datetime import timedelta
from urllib.parse import urlencode

import jwt
from django.conf import settings
from django.utils import timezone


def player_url(*, autoplay=False):
    playback_id = settings.MUX_PLAYBACK_ID
    if not (
        playback_id and settings.MUX_SIGNING_KEY_ID and settings.MUX_SIGNING_PRIVATE_KEY
    ):
        return None
    key = b64decode(settings.MUX_SIGNING_PRIVATE_KEY)
    claims = {"sub": playback_id, "exp": timezone.now() + timedelta(minutes=10)}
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
        params["autoplay"] = "true"
    return f"https://player.mux.com/{playback_id}?{urlencode(params)}"
