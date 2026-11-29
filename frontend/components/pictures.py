"""Destination pictures for pages.

A photo is looked up and downloaded on the Streamlit server in a background thread, then embedded in the page, so:
- the page never waits for it (a soft placeholder shows, then the photo fades in),
- a hot-link block or broken URL cannot leave a broken-image icon (we only show what we downloaded),
- the same photo is reused for every visitor for a day (it is public data) and can be prefetched before the page opens.
"""

from __future__ import annotations

import base64
import ipaddress
import socket
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
import streamlit as st

from services.api_client import ApiClient, PlaceImage
from services.config import get_frontend_settings
from services.session import Session
from utils.templates import macro

TTL_SECONDS = 24 * 3600
MAX_BYTES = 3_000_000
DOWNLOAD_TIMEOUT = 8.0
_POOL = ThreadPoolExecutor(max_workers=6, thread_name_prefix="pictures")
_LOCK = threading.Lock()
_DONE: dict[str, tuple[float, Photo | None]] = {}
_RUNNING: dict[str, Future[Photo | None]] = {}


@dataclass(frozen=True)
class Photo:
    data_uri: str
    page_url: str
    credit: str


def public_host(url: str) -> bool:
    """True only for https URLs whose host resolves to public addresses (web-search URLs are untrusted)."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        return False
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    return bool(infos) and all(ipaddress.ip_address(i[4][0]).is_global for i in infos)


def download_data_uri(url: str) -> str:
    """Fetch one https image as a data URI ('' if unusable). Every redirect hop is checked."""
    headers = {"User-Agent": "TravelMateAI/1.0 (travel planner)"}
    try:
        with httpx.Client(timeout=DOWNLOAD_TIMEOUT, follow_redirects=False, headers=headers) as client:
            for _ in range(4):
                if not public_host(url):
                    return ""
                res = client.get(url)
                if res.is_redirect and (loc := res.headers.get("location")):
                    url = str(httpx.URL(url).join(loc))
                    continue
                break
            else:
                return ""
        kind = res.headers.get("content-type", "").split(";")[0].strip().lower()
        if (res.status_code != 200 or not kind.startswith("image/") or kind == "image/svg+xml"
                or len(res.content) > MAX_BYTES):
            return ""
        return f"data:{kind};base64,{base64.b64encode(res.content).decode()}"
    except httpx.HTTPError:
        return ""


def photo_from(image: PlaceImage | None) -> Photo | None:
    if image is None:
        return None
    for url in (image.image_url, getattr(image, "fallback_url", "")):
        if url and (uri := download_data_uri(url)):
            return Photo(uri, image.page_url, image.credit)
    return None


def _lookup(base_url: str, timeout: float, token: str | None, name: str, near: str = "",
            hint: str = "") -> Photo | None:
    client = ApiClient(base_url, timeout, token=token)
    try:
        image = client.destination_image(name, timeout=20.0, near=near, hint=hint)
    except Exception:  # noqa: BLE001 - a missing photo must never break a page
        return None
    finally:
        client.close()
    return photo_from(image)


def _key(name: str, near: str, hint: str) -> str:
    return f"{name.strip()}|{near.strip()}|{hint.strip()}".lower()


def prefetch(name: str, near: str = "", hint: str = "") -> None:
    """Start fetching the photo for a place (no-op when it is fresh or already being fetched).

    With `near` the photo is kept only if its source text is about that destination (see the API)."""
    key = _key(name, near, hint)
    now = time.time()
    with _LOCK:
        done = _DONE.get(key)
        if (done and now - done[0] < TTL_SECONDS and done[1] is not None) or key in _RUNNING:
            return
        if done and done[1] is None and now - done[0] < 120:      # failed a moment ago: do not hammer
            return
        settings = get_frontend_settings()
        future = _POOL.submit(_lookup, settings.api_base_url, settings.request_timeout_seconds, Session().token,
                              name, near, hint)
        _RUNNING[key] = future

    def finish(f: Future[Photo | None]) -> None:
        with _LOCK:
            _RUNNING.pop(key, None)
            _DONE[key] = (time.time(), f.result() if not f.exception() else None)

    future.add_done_callback(finish)


def state(name: str, near: str = "", hint: str = "") -> tuple[str, Photo | None]:
    """('ready', photo) | ('pending', None) | ('missing', None)."""
    key = _key(name, near, hint)
    prefetch(name, near, hint)
    with _LOCK:
        if key in _RUNNING:
            return "pending", None
        done = _DONE.get(key)
    if done is None:
        return "pending", None
    return ("ready", done[1]) if done[1] else ("missing", None)


def _render(name: str, kicker: str, poll: bool) -> None:
    status, photo = state(name)
    if status == "pending":
        st.html(f'<section class="sk-story sk-story--loading"><div class="sk-story-shade"><span>{kicker}</span>'
                f"<h1>{_esc(name)}</h1></div></section>")
        return
    if poll:
        st.rerun()                      # photo arrived: redraw the whole page once, without polling
    st.html(macro("story_hero", name, kicker, photo.data_uri if photo else ""))
    if photo:
        st.caption(f"{photo.credit}")


def _esc(text: str) -> str:
    import html

    return html.escape(text)


def hero(name: str, kicker: str) -> None:
    """Destination banner. Shows at once with a soft placeholder; the photo fades in when it has been fetched."""
    status, _ = state(name)
    st.fragment(run_every=1.0 if status == "pending" else None)(_render)(name, kicker, status == "pending")


_CARDS: dict[str, Future[Photo | None]] = {}


def card_photos(images: dict[str, PlaceImage | None]) -> tuple[dict[str, str], bool]:
    """Catalogue pictures as data URIs, downloaded in the background and kept for a day.

    Returns (slug -> data URI for the ones that are ready, whether any are still downloading)."""
    out: dict[str, str] = {}
    pending = False
    now = time.time()
    for slug, image in images.items():
        if image is None:
            continue
        key = f"card:{image.image_url}"
        with _LOCK:
            hit = _DONE.get(key)
            if hit and now - hit[0] < TTL_SECONDS:
                if hit[1] is not None:
                    out[slug] = hit[1].data_uri
                continue                                        # failed pictures stay empty for a day
            future = _CARDS.get(key)
            if future is None:
                future = _CARDS[key] = _POOL.submit(photo_from, image)
        if future.done():
            photo = None if future.exception() else future.result()
            with _LOCK:
                _DONE[key] = (time.time(), photo)
                _CARDS.pop(key, None)
            if photo:
                out[slug] = photo.data_uri
        else:
            pending = True
    return out, pending


def trip_picture(name: str) -> Photo | None:      # kept for pages that just want the photo if it is ready
    status, photo = state(name)
    return photo if status == "ready" else None


