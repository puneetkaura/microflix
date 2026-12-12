from base64 import b64decode
from functools import lru_cache
from time import time
from urllib.parse import urlencode

import jwt
from django.conf import settings


@lru_cache(maxsize=1)
def _signing_key(encoded):
    return jwt.get_algorithm_by_name("RS256").prepare_key(b64decode(encoded))


@lru_cache(maxsize=256)
def _tokens(playback_id, expires, key_id, key):
    return {
        name: jwt.encode(
            {"sub": playback_id, "exp": expires, "aud": audience},
            key,
            algorithm="RS256",
            headers={"kid": key_id},
        )
        for name, audience in (
            ("playback", "v"),
            ("thumbnail", "t"),
            ("storyboard", "s"),
        )
    }


def playback_media(*, playback_id, duration_seconds):
    if not (
        playback_id and settings.MUX_SIGNING_KEY_ID and settings.MUX_SIGNING_PRIVATE_KEY
    ):
        return None
    # Every viewer gets the same media URL during a five-minute window. The
    # shortest remaining signature lifetime still exceeds the clip duration.
    expires = (int(time()) // 300 + 1) * 300 + max(600, duration_seconds + 300)
    tokens = _tokens(
        playback_id,
        expires,
        settings.MUX_SIGNING_KEY_ID,
        _signing_key(settings.MUX_SIGNING_PRIVATE_KEY),
    )
    return {"playback_id": playback_id, "tokens": tokens}


def manifest_url(media):
    return "https://stream.mux.com/{}.m3u8?{}".format(
        media["playback_id"],
        urlencode({"token": media["tokens"]["playback"]}),
    )
