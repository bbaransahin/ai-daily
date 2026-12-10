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
import urllib.parse as _urllib_parse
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

# --- Bounded automatic Wikimedia Commons discovery (MediaWiki imageinfo) ---
# Uses only the Commons Action API with imageinfo + extmetadata (reuse
# metadata), per https://www.mediawiki.org/wiki/API:Imageinfo/en. No opaque
# scraping, no offsite model URLs, no unsafe redirects, no license guessing.

COMMONS_API_URL = "https://commons.wikimedia.org/w/api.php"
COMMONS_API_HOST = "commons.wikimedia.org"
SAFE_DOWNLOAD_HOSTS = ("commons.wikimedia.org", "upload.wikimedia.org")
ALLOWED_MIMES = ("image/jpeg", "image/png", "image/gif", "image/webp")
MAX_DISCOVERY_QUERIES = 5
RESULTS_PER_QUERY = 3
MAX_AUTO_FIGURES = 2

GENERIC_TERMS = frozenset((
    "ai", "artificial", "intelligence", "machine", "learning", "model",
    "models", "report", "reports", "update", "updates", "system", "systems",
    "technology", "technologies", "news", "data", "daily", "edition",
    "story", "stories", "analysis", "company", "companies", "service",
    "services", "feature", "features", "release", "releases", "announcement",
    "announcements", "research", "paper", "papers", "study", "studies",
    "team", "teams", "product", "products", "platform", "framework",
    "tool", "tools", "agent", "agents", "search", "audio", "video",
    "text", "code", "software", "hardware", "business", "market",
    "global", "state", "art", "new", "latest", "today", "overview",
    "introduction", "summary", "discussion", "what", "how", "why",
    "daily", "changed", "connect", "uncertain", "watching", "remains",
    "worth", "comparison", "framing", "old", "preview", "fixture",
    "test",
))

# Concrete visual concepts grounded in story text. Each rule fires only when
# one of its keywords appears in the retained story (title/content/heading),
# so queries stay tied to verified material, never free-floating.
CONCEPT_RULES = (
    (("transcri", "diariz", "waveform", "voxtral", "speech recognition",
       "text-to-speech", "meeting audio"), "audio waveform"),
    (("server rack", "data center", "data centre", "sovereign",
       "in-region", "inference capacity", "server room"), "server rack"),
    (("fortran", "punched card", "punch card", "legacy code", "cobol",
       "mainframe"), "punched card"),
    (("graphics processing unit", "gpu cluster", "cuda core"), "graphics processing unit"),
    (("humanoid robot", "humanoid"), "humanoid robot"),
    (("neural network diagram", "transformer architecture"), "neural network diagram"),
)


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


def _check_safe_download_host(url):
    """Exact safe-host gate for downloads (no offsite hosts, https only)."""
    try:
        parts = _urllib_parse.urlparse(url)
    except Exception:  # noqa: BLE001
        raise ValueError("unparseable image URL")
    if parts.scheme != "https":
        raise ValueError("only https image URLs are fetched")
    if parts.hostname not in SAFE_DOWNLOAD_HOSTS:
        raise ValueError("unsafe download host: %r" % (parts.hostname,))
    return True


def fetch_image(url, dest_path, timeout=TIMEOUT_SECONDS,
                max_bytes=MAX_BYTES):
    """Download one registry URL to dest_path after validation.

    Only ever called with code-controlled registry URLs — never with model
    output. Returns (kind, bytes_written). Raises on any failure so the
    caller can fall back to text-only.
    """
    _check_safe_download_host(url)
    req = _request.Request(url, headers={"User-Agent": USER_AGENT,
                                         "Accept": "image/*"})
    with _request.urlopen(req, timeout=timeout) as r:
        final = getattr(r, "geturl", lambda: url)()
        _check_safe_download_host(final)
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


# ------------------------------------------------- automatic discovery ---
def strip_html_to_text(raw):
    """Normalize Commons reuse HTML (Artist/Credit/Description) to text."""
    if not raw:
        return ""
    text = _re.sub(r"(?is)<[^>]+>", " ", str(raw))
    text = _html.unescape(text)
    text = _re.sub(r"\s+", " ", text).strip()
    return text


def _license_canonical(short_name, usage_terms=""):
    """Map explicit Commons reuse metadata to (name, url) or None.

    No guessing: missing, ambiguous, or restrictive (NC/ND/copyrighted)
    reuse states are rejected so the caller falls back to text-only.
    """
    short = strip_html_to_text(short_name).strip()
    usage = strip_html_to_text(usage_terms).strip()
    if not short:
        return None
    low = (short + " " + usage).lower()
    for bad in ("non-commercial", "noncommercial", "no deriv",
                "no derivatives", "all rights reserved", "copyrighted",
                "fair use", "unknown", "gpl", "gfdl", "general public license",
                "documentation license"):
        if bad in low:
            # GPL/GFDL are software/doc licenses, not verifiable image reuse
            # for this figure policy; treat as unsafe rather than guessing.
            return None
    # NC/ND shorthands: match standalone tokens, not substrings of other words.
    if _re.search(r"(?<![a-z])nc(?![a-z])", low) or \
       _re.search(r"(?<![a-z])nd(?![a-z])", low):
        return None
    slow = short.lower()
    if "cc0" in slow:
        return ("CC0 1.0", "https://creativecommons.org/publicdomain/zero/1.0/")
    if "public domain" in slow or slow.startswith("pd") or slow == "pd":
        return ("Public domain",
                "https://creativecommons.org/publicdomain/mark/1.0/")
    m = _re.search(r"(\d\.\d)", slow)
    ver = m.group(1) if m else ""
    if "by-sa" in slow:
        if ver in ("4.0", "3.0", "2.5", "2.0", "1.0"):
            return ("CC BY-SA %s" % ver,
                    "https://creativecommons.org/licenses/by-sa/%s/" % ver)
        return None
    if _re.search(r"(?<![a-z-])by(?![a-z-])", slow):
        if ver in ("4.0", "3.0", "2.5", "2.0", "1.0"):
            return ("CC BY %s" % ver,
                    "https://creativecommons.org/licenses/by/%s/" % ver)
        return None
    return None


def is_generic_query(query):
    """True when a candidate query is too generic/ambiguous to search."""
    q = (query or "").strip().lower()
    if not q or len(q) < 4:
        return True
    toks = _re.findall(r"[a-z0-9]+", q)
    if not toks:
        return True
    if all(t in GENERIC_TERMS for t in toks):
        return True
    if len(toks) == 1 and toks[0] in GENERIC_TERMS:
        return True
    return False


def _slugify_key(text, max_len=40):
    slug = _re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return (slug[:max_len].strip("-") or "figure")


def stories_from_markdown(markdown):
    """Split an edition/preview markdown into verified stories.

    Each ``##`` section becomes one story: heading as title, first http URL
    in the section as story_url, section text as content. The lede
    (``## What changed`` / ``## How the stories connect``) is skipped
    because it repeats section material; ``## Sources`` and the framing
    comparison are skipped as non-stories.
    """
    stories = []
    parts = _re.split(r"^##\s+(.+)$", markdown or "", flags=_re.M)
    # parts[0] is preface, then (heading, body) pairs.
    for i in range(1, len(parts), 2):
        heading = parts[i].strip()
        body = parts[i + 1] if i + 1 < len(parts) else ""
        low = heading.lower()
        if low.startswith(("what changed", "how the stories connect",
                           "sources", "framing comparison")):
            continue
        m = _re.search(r"https?://[^\s)>\]]+", body)
        if not m:
            continue
        stories.append({"title": heading[:160],
                        "url": m.group(0).rstrip("/").rstrip(".,;"),
                        "content": body[:4000]})
    return stories


def extract_queries(stories, max_queries=MAX_DISCOVERY_QUERIES):
    """Ground concrete Commons queries in verified retained stories.

    Concept rules fire only on story text (title+content); capitalized
    multi-word phrases are a bounded fallback. Generic/ambiguous
    candidates are skipped. Returns a list of
    ``{"query", "story_title", "story_url"}`` in priority order.
    """
    out, seen = [], set()
    stories = [s for s in (stories or [])
               if isinstance(s, dict) and s.get("title") and s.get("url")]
    for story in stories:
        blob = ((story.get("title") or "") + "\n"
                + (story.get("content") or "")).lower()
        for keywords, query in CONCEPT_RULES:
            if query in seen or is_generic_query(query):
                continue
            if any(k.lower() in blob for k in keywords):
                out.append({"query": query,
                            "story_title": story["title"][:160],
                            "story_url": story["url"]})
                seen.add(query)
                if len(out) >= max_queries:
                    return out
    cap_re = _re.compile(r"\b([A-Z][a-z0-9&\-]{2,}"
                         r"(?: [A-Z][a-z0-9&\-]{2,}){1,2})\b")
    for story in stories:
        for m in cap_re.finditer(story.get("title", "") + " "
                                 + story.get("content", "")[:1500]):
            phrase = m.group(1).strip()
            q = phrase.lower()
            if q in seen or is_generic_query(q):
                continue
            # Skip editorial boilerplate headings leaking into titles.
            if any(w in q for w in ("what changed", "how the",
                                    "worth watching", "source-backed")):
                continue
            out.append({"query": q, "story_title": story["title"][:160],
                        "story_url": story["url"]})
            seen.add(q)
            if len(out) >= max_queries:
                return out
    return out


def _commons_get(params, timeout=TIMEOUT_SECONDS):
    """Bounded GET of the Commons Action API (exact host, JSON only)."""
    parts = _urllib_parse.urlparse(COMMONS_API_URL)
    if parts.scheme != "https" or parts.hostname != COMMONS_API_HOST:
        raise ValueError("misconfigured Commons API host")
    qs = _urllib_parse.urlencode(params)
    url = COMMONS_API_URL + "?" + qs
    req = _request.Request(url, headers={"User-Agent": USER_AGENT,
                                        "Accept": "application/json"})
    with _request.urlopen(req, timeout=timeout) as r:
        final = getattr(r, "geturl", lambda: url)()
        fp = _urllib_parse.urlparse(final)
        if fp.hostname != COMMONS_API_HOST:
            raise ValueError("unsafe API redirect: %r" % (fp.hostname,))
        ctype = r.headers.get("Content-Type", "")
        if "json" not in ctype:
            raise ValueError("unexpected API content type: %r" % ctype[:60])
        return _json.loads(r.read(1_000_000).decode("utf-8", "replace"))


def search_commons(query, limit=RESULTS_PER_QUERY,
                   timeout=TIMEOUT_SECONDS):
    """Search Commons files with imageinfo + extmetadata reuse fields."""
    if is_generic_query(query):
        raise ValueError("refusing generic query: %r" % (query,))
    params = {"action": "query", "format": "json",
              "generator": "search", "gsrsearch": query,
              "gsrnamespace": "6", "gsrlimit": str(limit),
              "prop": "imageinfo",
              "iiprop": "url|size|mime|extmetadata",
              "iiextmetadatafilter":
              "ImageDescription|Artist|LicenseShortName|UsageTerms|Credit",
              "iiurlwidth": "800"}
    data = _commons_get(params, timeout=timeout)
    pages = (data.get("query") or {}).get("pages") or {}
    ordered = sorted(pages.values(), key=lambda p: p.get("index", 99))
    return ordered


def _is_relevant(query, title, description):
    toks = [t for t in _re.findall(r"[a-z0-9]+", (query or "").lower())
            if t not in GENERIC_TERMS and len(t) > 2]
    if not toks:
        return False
    hay = ((title or "") + " " + (description or "")).lower()
    return all(t in hay for t in toks)


def parse_commons_page(page, query, story_title, story_url):
    """Validate one API page into a figure entry or raise/return None."""
    title = page.get("title", "")
    infos = page.get("imageinfo") or []
    if not infos:
        raise ValueError("no imageinfo for %r" % title)
    ii = infos[0]
    mime = ii.get("mime", "")
    if mime not in ALLOWED_MIMES:
        raise ValueError("non-raster mime for %r: %r" % (title, mime))
    try:
        size = int(ii.get("size", 0))
        width = int(ii.get("width", 0))
        height = int(ii.get("height", 0))
    except (TypeError, ValueError):
        raise ValueError("bad dimensions for %r" % title)
    if size <= 0 or size > MAX_BYTES:
        raise ValueError("unusable size for %r: %r" % (title, size))
    if width < 200 or height < 200:
        raise ValueError("too small to illustrate: %r" % title)
    raw_url = (ii.get("url") or "").split("?")[0].split("#")[0]
    page_url = ii.get("descriptionurl") or ""
    _check_safe_download_host(raw_url)
    _check_safe_download_host(page_url)
    if not page_url.startswith("https://commons.wikimedia.org/wiki/File:"):
        raise ValueError("unexpected file page for %r" % title)
    ext = ii.get("extmetadata") or {}
    lic = _license_canonical((ext.get("LicenseShortName") or {}).get("value", ""),
                             (ext.get("UsageTerms") or {}).get("value", ""))
    if lic is None:
        raise ValueError("missing/unsafe license for %r" % title)
    license_name, license_url = lic
    creator = (strip_html_to_text((ext.get("Artist") or {}).get("value", ""))
               or strip_html_to_text((ext.get("Credit") or {}).get("value", ""))).strip()
    if not creator:
        raise ValueError("missing attribution for %r" % title)
    creator_url = ""
    for key in ("Artist", "Credit"):
        html_blob = (ext.get(key) or {}).get("value", "")
        m = _re.search(r'href="([^"]+)"', html_blob)
        if m:
            href = _html.unescape(m.group(1)).split("#")[0].strip()
            if href.startswith("//"):
                href = "https:" + href
            try:
                hp = _urllib_parse.urlparse(href)
            except Exception:  # noqa: BLE001
                continue
            # Attribution links are display-only (Commons user pages,
            # Flickr, etc.); only API/download hosts are allow-listed.
            if hp.scheme == "https" and hp.hostname:
                creator_url = href
                break
    desc_text = strip_html_to_text(
        (ext.get("ImageDescription") or {}).get("value", ""))
    if not _is_relevant(query, title, desc_text):
        raise ValueError("irrelevant match for %r: %r" % (query, title))
    alt = desc_text.strip()
    alt_words = alt.split()
    if len(alt_words) < 5 or len(alt_words) > 40:
        alt = "Illustrative %s related to %s" % (query, story_title[:60])
        alt_words = alt.split()
    if len(alt_words) > 30:
        alt = " ".join(alt_words[:30])
    caption = ("Illustrative %s related to %s — generic subject example, "
               "not a photo of the specific reported event."
               % (query, story_title[:90]))
    return {"key": _slugify_key(query), "image_url": raw_url,
            "page_url": page_url, "creator": creator[:160],
            "creator_url": creator_url, "license": license_name,
            "license_url": license_url, "caption": caption,
            "alt": alt[:280], "story_title": story_title[:160],
            "story_url": story_url, "width": width, "height": height}


def discover_figures(stories, max_figures=MAX_AUTO_FIGURES, search_fn=None):
    """Bounded Commons discovery over grounded queries; [] on any shortfall.

    ``stories`` are verified retained stories (title/url/content).
    ``search_fn(query, limit)`` is injectable for tests; the default is the
    live :func:`search_commons`. Every candidate is license-, host-,
    relevance- and raster-gated. Text-only fallback is ``[]``. One valid
    figure per query is preferred first (story coverage), then additional
    matches fill any remaining slots.
    """
    queries = extract_queries(stories, max_queries=MAX_DISCOVERY_QUERIES)
    if not queries:
        return []
    search = search_fn or search_commons
    per_query = []
    for q in queries:
        try:
            pages = search(q["query"], RESULTS_PER_QUERY) or []
        except Exception:  # noqa: BLE001 - per-query isolation, keep going
            per_query.append([])
            continue
        valid = []
        for page in pages:
            try:
                entry = parse_commons_page(page, q["query"],
                                           q["story_title"], q["story_url"])
            except Exception:  # noqa: BLE001 - skip ineligible matches
                continue
            valid.append(entry)
        per_query.append(valid)
    out, seen_pages = [], set()
    for round_idx in range(max(len(v) for v in per_query) if per_query else 0):
        for valid in per_query:
            if round_idx >= len(valid):
                continue
            entry = valid[round_idx]
            if entry["page_url"] in seen_pages:
                continue
            seen_pages.add(entry["page_url"])
            out.append(entry)
            if len(out) >= max_figures:
                return out
    return out


def download_figures(entries, assets_dir, date_prefix=""):
    """Download validated entries to assets_dir; returns saved entries.

    Ineligible downloads raise, so callers keep only fully saved figures
    (text-only fallback otherwise). Filenames are deterministic:
    ``<prefix>-<key>.<ext>``.
    """
    saved = []
    for e in entries:
        for k in REQUIRED_KEYS:
            if k not in e or not str(e[k]).strip():
                raise ValueError("figure entry missing %r" % k)
        kind_hint = ""
        saved_name = "%s%s" % (date_prefix + "-" if date_prefix else "",
                               _slugify_key(e["key"]))
        # Probe extension from the cleaned image URL path.
        path = _urllib_parse.urlparse(e["image_url"]).path.lower()
        if path.endswith(".png"):
            kind_hint = ".png"
        elif path.endswith(".gif"):
            kind_hint = ".gif"
        elif path.endswith(".webp"):
            kind_hint = ".webp"
        else:
            kind_hint = ".jpg"
        _os.makedirs(assets_dir, exist_ok=True)
        dest = _os.path.join(assets_dir, saved_name + kind_hint)
        kind, _n = fetch_image(e["image_url"], dest)
        ext = {"png": ".png", "jpg": ".jpg", "gif": ".gif",
               "webp": ".webp"}.get(kind, kind_hint)
        final = _os.path.join(assets_dir, saved_name + ext)
        if final != dest:
            try:
                _os.replace(dest, final)
            except OSError:
                final = dest
        saved.append(dict(e, local_file=final, _kind=kind))
    return saved


def attach_figures_to_markdown(markdown, saved_entries, rel_prefix="../assets/"):
    """Insert local figure markdown + visible credits before ``## Sources``.

    Each figure keeps alt text, a hedged caption naming its story, and
    explicit source/creator/license links. Returns the new markdown.
    Remote images are never introduced (local ``assets/...`` only).
    """
    blocks = []
    for e in saved_entries:
        try:
            fname = _os.path.basename(e.get("local_file", ""))
            if not fname:
                continue
            alt = str(e.get("alt", "")).replace("]", "").replace("\n", " ").strip()
            rel = rel_prefix + fname
            if not (rel.startswith("assets/") or rel.startswith("../assets/")):
                continue
            creator = str(e.get("creator", "")).strip()
            blocks.append(
                "![%s](%s)\n\n*%s Shown with: [%s](%s). "
                "Image: %s via [Wikimedia Commons](%s) — [%s](%s).*"
                % (alt, rel, str(e.get("caption", "")).strip(),
                   str(e.get("story_title", ""))[:120],
                   str(e.get("story_url", "")),
                   creator[:120], str(e.get("page_url", "")),
                   str(e.get("license", "")), str(e.get("license_url", ""))))
        except Exception:  # noqa: BLE001 - skip unrenderable entries
            continue
    if not blocks:
        return markdown
    addition = "\n\n".join(blocks)
    marker = "\n## Sources"
    if marker in markdown:
        return markdown.replace(marker, "\n" + addition + "\n" + marker, 1)
    return markdown.rstrip() + "\n\n" + addition + "\n"

