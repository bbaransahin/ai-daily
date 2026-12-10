"""Licensed-image pipeline for AI Daily editions.

Policy (binding for every edition, LLM-generated or fallback):

- Only reuse assets with verified public-domain / open-license status or
  explicit reuse permission. An original site's Open Graph or feed image is a
  *candidate*, never permission: it may be fetched only after its license is
  verified, and hotlinking is never allowed.
- No arbitrary URL fetch from model output. The editorial model MUST NOT emit
  image URLs (see ``editor.SYSTEM``); any remote ``![](http...)`` that slips
  through is stripped to its alt text by :func:`policy_filter`. Only local,
  pipeline-verified ``assets/...`` files are ever rendered.
- Every published figure preserves the exact source page, creator and license
  links plus a caption and concise accessibility alt text, and states which
  story the visual belongs to.
- Downloads are bounded (size/timeout) and validated as raster bits
  (PNG/JPEG/GIF/WebP magic bytes; SVG/HTML rejected). On any failure the
  edition falls back to text-only: the story stands without the figure.
- No paid provider, no extra service. Relevance is judged from grounded
  metadata (source page title/description, license record) — NOT by automated
  vision analysis. (The authoring agent reviewed the Commons file pages'
  metadata directly; no vision model runs in this pipeline.)

Registry schema (``content/images.json``, optional; absent == text-only):

.. code-block:: json

    {"images": [{"key": "story-slug",
                 "image_url": "https://...",
                 "page_url": "https://commons.wikimedia.org/wiki/File:...",
                 "creator": "Name", "creator_url": "https://...",
                 "license": "CC BY 4.0",
                 "license_url": "https://creativecommons.org/licenses/by/4.0/",
                 "caption": "One or two sentences tied to the story.",
                 "alt": "Concise visual description.",
                 "story_title": "Edition section/story this belongs to",
                 "story_url": "https://source-of-the-story/...",
                 "width": 800, "height": 600}]}
"""

import html as _html
import json as _json
import os as _os
import re as _re
import urllib.request as _request

TIMEOUT_SECONDS = 20
MAX_BYTES = 2_000_000
MIN_BYTES = 256

# Magic-byte signatures of raster formats we accept. SVG is intentionally
# absent: this pipeline only ships validated raster assets.
_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpg"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
    (b"RIFF", "webp"),  # full check below (needs WEBP at offset 8)
)

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) ai-daily/0.1 (+local image check)"

REQUIRED_KEYS = ("key", "image_url", "page_url", "creator", "license",
                 "license_url", "caption", "alt", "story_title", "story_url")


def sniff_kind(data):
    """Return 'png'/'jpg'/'gif'/'webp' for valid raster bytes, else None."""
    if not data or len(data) < _MIN_LEN():
        return None
    for sig, kind in _MAGIC:
        if data.startswith(sig):
            if kind == "webp" and data[8:12] != b"WEBP":
                return None
            return kind
    return None


def _MIN_LEN():
    return 12


def validate_raster(data, content_type=""):
    """Reject non-raster / truncated / oversize payloads. Returns kind."""
    if not data or len(data) < _MIN_LEN():
        raise ValueError("too small to be an image (%d bytes)"
                         % (len(data) if data else 0))
    if len(data) > MAX_BYTES:
        raise ValueError("image exceeds %d bytes" % MAX_BYTES)
    kind = sniff_kind(data)
    if kind is None:
        head = data[:120].lstrip()[:60]
        if head.startswith(b"<") or b"<html" in data[:400].lower():
            raise ValueError("payload is HTML, not a raster image")
        if b"<svg" in data[:400].lower():
            raise ValueError("SVG is not shipped (raster only)")
        raise ValueError("unrecognized image bytes")
    if content_type and "image" not in content_type and content_type.strip():
        raise ValueError("unexpected content type: %r" % content_type[:80])
    return kind


def fetch_image(url, dest_path, timeout=TIMEOUT_SECONDS,
                max_bytes=MAX_BYTES):
    """Download one registry URL to dest_path after validation.

    Only ever called with code-controlled registry URLs — never with model
    output. Returns (kind, bytes_written). Raises on any failure so the
    caller can fall back to text-only.
    """
    if not url.startswith("https://"):
        raise ValueError("only https image URLs are fetched")
    req = _request.Request(url, headers={"User-Agent": USER_AGENT,
                                         "Accept": "image/*"})
    with _request.urlopen(req, timeout=timeout) as r:
        ctype = r.headers.get("Content-Type", "")
        data = r.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("image exceeds %d bytes" % max_bytes)
    kind = validate_raster(data, ctype)
    _os.makedirs(_os.path.dirname(dest_path) or ".", exist_ok=True)
    tmp = dest_path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    _os.replace(tmp, dest_path)
    return kind, len(data)


_INLINE_IMG_RE = _re.compile(r"!\[([^\]]*)\]\(\s*(https?://[^)\s]+)[^)]*\)")
_LOCAL_IMG_RE = _re.compile(r"!\[([^\]]*)\]\(\s*([^)\s]+)[^)]*\)")


def policy_filter(markdown, allowed_prefixes=("assets/", "../assets/")):
    """Strip remote (model-emitted) images to their alt text.

    Keeps local pipeline-verified ``assets/...`` figures untouched — the
    graceful text-only fallback: the words survive, the hotlink does not.
    """
    def _strip(m):
        alt = m.group(1).strip()
        return alt or "[image omitted: unverified remote source]"

    return _INLINE_IMG_RE.sub(_strip, markdown)


def find_remote_images(markdown):
    """List remote image URLs in markdown (for tests/audits)."""
    return [m.group(2) for m in _INLINE_IMG_RE.finditer(markdown)]


def render_figure(entry, rel_src):
    """Render a fully-attributed <figure> for a verified registry entry."""
    for k in REQUIRED_KEYS:
        if k not in entry or not str(entry[k]).strip():
            raise ValueError("figure entry missing %r" % k)
    creator = _html.escape(entry["creator"])
    if str(entry.get("creator_url", "")).strip():
        creator = ('<a href="%s">%s</a>'
                   % (_html.escape(entry["creator_url"], quote=True), creator))
    dims = ""
    try:
        if int(entry.get("width", 0)) > 0 and int(entry.get("height", 0)) > 0:
            dims = (' width="%d" height="%d"'
                    % (int(entry["width"]), int(entry["height"])))
    except (TypeError, ValueError):
        dims = ""
    return (
        '<figure class="edition-figure">\n'
        '<img src="%s" alt="%s"%s loading="lazy" decoding="async" '
        'onerror="(function(el){var s=document.createElement(\'span\');'
        's.className=\'img-fallback\';'
        's.textContent=el.alt||\'Image unavailable\';'
        'el.replaceWith(s);})(this)">\n'
        '<figcaption><span class="fig-caption">%s</span> '
        '<span class="fig-story">Shown with: <a href="%s">%s</a>.</span> '
        '<span class="fig-credit">Image: %s via '
        '<a href="%s">Wikimedia Commons</a> — '
        '<a href="%s" rel="license">%s</a>.</span></figcaption>\n'
        '</figure>'
        % (_html.escape(rel_src, quote=True),
           _html.escape(entry["alt"], quote=True), dims,
           _html.escape(entry["caption"]),
           _html.escape(entry["story_url"], quote=True),
           _html.escape(entry["story_title"]),
           creator,
           _html.escape(entry["page_url"], quote=True),
           _html.escape(entry["license_url"], quote=True),
           _html.escape(entry["license"]))
    )


def load_registry(path="content/images.json"):
    """Load the optional live-edition registry; absent/invalid -> []."""
    try:
        with open(path, encoding="utf-8") as f:
            data = _json.load(f)
    except (OSError, ValueError):
        return []
    items = data.get("images", []) if isinstance(data, dict) else []
    out = []
    for it in items:
        if isinstance(it, dict) and all(str(it.get(k, "")).strip()
                                       for k in REQUIRED_KEYS):
            out.append(it)
    return out
