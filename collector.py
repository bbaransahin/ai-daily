"""Information gathering: source registry, collectors, normalization.

Stdlib only. Prefer official RSS/Atom feeds and public JSON APIs; a small set
of sources without feeds use lightweight HTML list extraction.
"""
import hashlib
import html as _html
import json
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) ai-daily/0.1 (+local research agent)"
AI_KEYWORDS = re.compile(
    r"ai\b|artificial intelligence|machine learning|\bml\b|llm|gpt|claude|"
    r"gemini|deepseek|diffusion|transformer|agent|reasoning model|open weight|"
    r"robot|nvidia|cuda|tpu|gpu|token|embedding|rag\b|fine-?tun|distill|"
    r"alignment|safety|eval|benchmark|robotics|multimodal|video model|"
    r"speech|tts|asr|copilot|anthropic|openai|mistral|qwen|deepmind",
    re.I,
)

# ---------------------------------------------------------------- registry ---
# method: rss | arxiv | hf_papers | openreview | hn | reddit_arctic |
#         github_trending | html_list
SOURCES = [
    # AI laboratories and companies
    {"name": "OpenAI", "category": "lab", "method": "rss",
     "feeds": ["https://openai.com/news/rss.xml"], "backfill": True,
     "notes": "Feed carries title + one-line summary; full text backfilled."},
    {"name": "Anthropic", "category": "lab", "method": "html_list",
     "url": "https://www.anthropic.com/news", "link_re": r"^/news/[^/]+$",
     "notes": "No official RSS; extract news index links."},
    {"name": "Google DeepMind", "category": "lab", "method": "rss",
     "feeds": ["https://deepmind.google/blog/rss.xml"], "backfill": True,
     "notes": "Feed carries titles/dates only; article bodies backfilled."},
    {"name": "Meta AI", "category": "lab", "method": "rss",
     "feeds": ["https://engineering.fb.com/category/ai-research/feed/"],
     "notes": "Engineering at Meta AI-research feed (ai.meta.com blog is JS-only)."},
    {"name": "Mistral AI", "category": "lab", "method": "html_list",
     "url": "https://mistral.ai/news/", "link_re": r"/news/[^/]+/?$",
     "notes": "Astro site, no RSS; extract news links."},
    {"name": "DeepSeek", "category": "lab", "method": "html_list",
     "url": "https://api-docs.deepseek.com/updates", "link_re": r"/updates",
     "detail_pages": False, "single_page": True,
     "notes": "Changelog docs page; sections used as items."},
    {"name": "Qwen", "category": "lab", "method": "hf_models",
     "url": "https://huggingface.co/api/models?author=Qwen",
     "notes": "qwen.ai is JS-only; official Hugging Face API tracks new Qwen "
              "model releases (author=Qwen, by last modified)."},
    {"name": "Microsoft Research", "category": "lab", "method": "rss",
     "feeds": ["https://www.microsoft.com/en-us/research/feed/"]},
    {"name": "NVIDIA", "category": "lab", "method": "rss",
     "feeds": ["https://developer.nvidia.com/blog/feed/",
               "https://blogs.nvidia.com/feed/"]},
    # Podcasts (RSS carries show notes / transcripts; no audio transcription)
    {"name": "Dwarkesh Podcast", "category": "podcast", "method": "rss",
     "feeds": ["https://www.dwarkesh.com/feed"], "content_type": "podcast"},
    {"name": "Latent Space", "category": "podcast", "method": "rss",
     "feeds": ["https://www.latent.space/feed"], "content_type": "podcast"},
    {"name": "The Cognitive Revolution", "category": "podcast", "method": "rss",
     "feeds": ["https://cognitiverevolution.substack.com/feed"],
     "content_type": "podcast"},
    {"name": "Google DeepMind Podcast", "category": "podcast", "method": "html_list",
     "url": "https://deepmind.google/discover/the-podcast/",
     "link_re": r"/discover/.*podcast.*|/podcast.*episode.*",
     "content_type": "podcast",
     "notes": "Episode pages include transcripts; extracted as text."},
    {"name": "Last Week in AI", "category": "podcast", "method": "rss",
     "feeds": ["https://lastweekinai.substack.com/feed"],
     "content_type": "podcast"},
    # Academic research and evaluations
    {"name": "arXiv cs.AI", "category": "academic", "method": "arxiv",
     "query": "cat:cs.AI", "content_type": "paper"},
    {"name": "arXiv cs.LG", "category": "academic", "method": "arxiv",
     "query": "cat:cs.LG", "content_type": "paper"},
    {"name": "Hugging Face Daily Papers", "category": "academic",
     "method": "hf_papers", "url": "https://huggingface.co/api/daily_papers",
     "content_type": "paper"},
    {"name": "OpenReview", "category": "academic", "method": "openreview",
     "url": "https://api2.openreview.net", "content_type": "paper",
     "notes": "api2 notes endpoints are bot-gated from some networks; "
              "attempted each run, failures isolated and reported."},
    {"name": "METR", "category": "academic", "method": "rss",
     "feeds": ["https://metr.org/blog/rss.xml"]},
    {"name": "Epoch AI", "category": "academic", "method": "rss",
     "feeds": ["https://epoch.ai/atom.xml"], "min_chars": 80,
     "notes": "Data-insight summaries are short by design; lower length gate."},
    # Independent technical analysis
    {"name": "Simon Willison", "category": "independent", "method": "rss",
     "feeds": ["https://simonwillison.net/atom/everything/"]},
    {"name": "Lilian Weng", "category": "independent", "method": "rss",
     "feeds": ["https://lilianweng.github.io/index.xml"]},
    {"name": "Interconnects", "category": "independent", "method": "rss",
     "feeds": ["https://www.interconnects.ai/feed"]},
    {"name": "Ahead of AI", "category": "independent", "method": "rss",
     "feeds": ["https://magazine.sebastianraschka.com/feed"]},
    {"name": "Import AI", "category": "independent", "method": "rss",
     "feeds": ["https://importai.substack.com/feed"]},
    {"name": "The Batch", "category": "independent", "method": "html_list",
     "url": "https://www.deeplearning.ai/the-batch/",
     "link_re": r"/the-batch/[^/]+/?$",
     "notes": "No public RSS; extract listing links."},
    # Industry and community
    {"name": "Hacker News", "category": "community", "method": "hn",
     "url": "https://hn.algolia.com/api/v1/search?tags=front_page",
     "keyword_filter": True},
    {"name": "GitHub Trending", "category": "community",
     "method": "github_trending",
     "url": "https://api.github.com/search/repositories",
     "notes": "Trending web page is JS-rendered for bots; official Search API "
              "used (most-starred recent repos, AI-filtered)."},
    {"name": "TechCrunch AI", "category": "industry", "method": "rss",
     "feeds": ["https://techcrunch.com/category/artificial-intelligence/feed/"],
     "backfill": True,
     "notes": "Feed carries excerpts; full text backfilled from articles."},
    {"name": "MIT Technology Review", "category": "industry", "method": "rss",
     "feeds": ["https://www.technologyreview.com/feed/"],
     "keyword_filter": True},
    {"name": "Ars Technica", "category": "industry", "method": "rss",
     "feeds": ["https://feeds.arstechnica.com/arstechnica/technology-lab"],
     "keyword_filter": True},
    {"name": "Reddit LocalLLaMA", "category": "community",
     "method": "reddit_arctic",
     "url": "https://arctic-shift.photon-reddit.com/api/posts/search"
             "?subreddit=LocalLLaMA&limit=25&sort=desc",
     "notes": "Reddit blocks unauthenticated web clients; Arctic Shift "
              "open archive API used instead."},
]

# ------------------------------------------------------------------ http ----

def utcnow_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _cache_path(cache_dir, url):
    h = hashlib.sha1(url.encode()).hexdigest()
    return os.path.join(cache_dir, h + ".bin")


def http_get(url, timeout=20, retries=2, cache_dir=None, max_bytes=3_000_000):
    """GET with bounded retries; optional file cache. Returns (bytes, url)."""
    if cache_dir:
        p = _cache_path(cache_dir, url)
        if os.path.exists(p):
            with open(p, "rb") as f:
                return f.read(), url
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read(max_bytes)
            if cache_dir:
                os.makedirs(cache_dir, exist_ok=True)
                with open(_cache_path(cache_dir, url), "wb") as f:
                    f.write(body)
            return body, url
        except Exception as e:  # noqa: BLE001 - isolate per attempt
            last = e
            time.sleep(min(2 ** attempt, 5))
    raise last


# ---------------------------------------------------------------- parsing ---

def _text_of(elem):
    return "".join(elem.itertext()) if elem is not None else ""


def strip_html(raw):
    if not raw:
        return ""
    t = re.sub(r"(?is)<(script|style|nav|header|footer|noscript)[^>]*>.*?</\1>", " ", raw)
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    t = _html.unescape(t)
    t = re.sub(r"[ \t\xa0]+", " ", t)
    t = re.sub(r"\n\s*\n+", "\n\n", t)
    return t.strip()


def _parse_date(s):
    if not s:
        return None
    s = s.strip()
    fmts = ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z",
            "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z",
            "%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d",
            "%a, %d %b %Y %H:%M %z")
    v = s
    if v.endswith("Z"):
        v = v[:-1] + "+0000"
    elif re.search(r"[+-]\d\d:\d\d$", v):
        v = v[:-3] + v[-2:]
    for f in fmts:
        try:
            d = datetime.strptime(v, f)
            if d.tzinfo is None:
                d = d.replace(tzinfo=timezone.utc)
            return d.astimezone(timezone.utc).isoformat(timespec="seconds")
        except ValueError:
            continue
    return None


ASSET_RE = re.compile(r"\.(js|css|png|jpe?g|gif|svg|ico|woff2?|map|json)(\?|$)", re.I)


def parse_feed(raw):
    """Parse RSS 2.0 / Atom / RDF into item dicts (title, url, published, text)."""
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return _parse_feed_lenient(raw)
    return _parse_feed_root(root)


def _parse_feed_lenient(raw):
    """Regex fallback for malformed feeds (e.g. unclosed CDATA): best effort."""
    try:
        text = raw.decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return []
    text = re.sub(r"<!\[CDATA\[", "", text)
    text = re.sub(r"\]\]>", "", text)
    out = []
    for m in re.finditer(r"(?is)<(?:item|entry)\b[^>]*>(.*?)</(?:item|entry)>", text):
        chunk = m.group(1)
        title = strip_html(re.search(r"(?is)<title[^>]*>(.*?)</title>", chunk).group(1)) \
            if re.search(r"(?is)<title[^>]*>(.*?)</title>", chunk) else ""
        link_m = (re.search(r"""(?i)<link[^>]*href=["']([^"']+)""", chunk)
                  or re.search(r"(?is)<link[^>]*>(.*?)</link>", chunk)
                  or re.search(r"(?is)<guid[^>]*>(.*?)</guid>", chunk))
        url = link_m.group(1).strip() if link_m else ""
        pub_m = re.search(r"(?is)<(?:pubDate|published|updated|date)[^>]*>(.*?)</", chunk)
        out.append({"title": title, "url": url,
                    "published": _parse_date(pub_m.group(1)) if pub_m else None,
                    "text": strip_html(re.search(
                        r"(?is)<(?:content:encoded|content|description|summary)[^>]*>(.*)",
                        chunk).group(1)) if re.search(
                        r"(?is)<(?:content:encoded|content|description|summary)[^>]*>(.*)",
                        chunk) else ""})
    return out


def _parse_feed_root(root):
    out = []
    tag = root.tag
    if tag == "rss" or tag.endswith("}rss") or root.find("channel") is not None:
        for it in root.findall("./channel/item") or root.iter("item"):
            title = _text_of(it.find("title")).strip()
            link = (_text_of(it.find("link")).strip()
                    or (it.find("link").get("href", "") if it.find("link") is not None else ""))
            pub = (_parse_date(_text_of(it.find("pubDate")))
                   or _parse_date(_text_of(it.find("{http://purl.org/dc/elements/1.1/}date"))))
            body = _text_of(it.find(
                "{http://purl.org/rss/1.0/modules/content/}encoded")).strip()
            if not body:
                body = _text_of(it.find("description")).strip()
            out.append({"title": title, "url": link, "published": pub,
                        "text": strip_html(body)})
    else:  # Atom (default namespace) or RDF
        ns = {"a": "http://www.w3.org/2005/Atom"}
        entries = root.findall("a:entry", ns) or root.findall("entry")
        for e in entries:
            title = (_text_of(e.find("a:title", ns)) or _text_of(e.find("title"))).strip()
            link = ""
            for l in list(e.findall("a:link", ns)) + list(e.findall("link")):
                if (l.get("rel") or "alternate") == "alternate" and l.get("href"):
                    link = l.get("href")
                    break
            pub = (_parse_date(_text_of(e.find("a:published", ns)))
                   or _parse_date(_text_of(e.find("a:updated", ns)))
                   or _parse_date(_text_of(e.find("published")))
                   or _parse_date(_text_of(e.find("updated")))
                   or _parse_date(_text_of(e.find("{http://purl.org/dc/elements/1.1/}date"))))
            content = (_text_of(e.find("a:content", ns))
                       or _text_of(e.find("content"))
                       or _text_of(e.find("a:summary", ns))
                       or _text_of(e.find("summary"))).strip()
            # arXiv embeddings
            if not link:
                for l in list(e.findall("a:link", ns)) + list(e.findall("link")):
                    if l.get("href"):
                        link = l.get("href")
                        break
            out.append({"title": title, "url": link, "published": pub,
                        "text": strip_html(content)})
    return out


class _LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self._href = None
        self._buf = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            d = dict(attrs)
            if d.get("href"):
                self._href = d["href"]
                self._buf = []

    def handle_data(self, data):
        if self._href is not None:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
            self.links.append((self._href, text))
            self._href = None


def extract_links(page_html, base_url, link_re=None):
    """Same-host + absolute http links, optionally filtered by regex."""
    rx = re.compile(link_re) if link_re else None
    base_host = urllib.parse.urlparse(base_url).netloc
    out, seen = [], set()
    for href, text in _iter_links(page_html):
        url = urllib.parse.urljoin(base_url, href)
        if not url.startswith("http"):
            continue
        if ASSET_RE.search(urllib.parse.urlparse(url).path):
            continue
        if rx:
            if not rx.search(urllib.parse.urlparse(url).path):
                continue
        else:
            # Without a pattern, keep same-host article-ish links only.
            if urllib.parse.urlparse(url).netloc != base_host:
                continue
            if len(urllib.parse.urlparse(url).path) < 4:
                continue
            continue
        key = url.split("#")[0].rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        out.append({"url": key, "text": text})
    return out


def _iter_links(page_html):
    p = _LinkParser()
    p.feed(page_html)
    return p.links


def extract_main_text(page_html, min_chars=300):
    """Lightweight main-content extraction; drops nav/chrome."""
    soup = page_html
    # Prefer <article> / <main> blocks when present.
    blocks = []
    for tag in ("article", "main"):
        for m in re.finditer(r"(?is)<%s\b[^>]*>(.*?)</%s>" % (tag, tag), soup):
            blocks.append(m.group(1))
    candidates = blocks or [soup]
    best = ""
    for cand in candidates:
        t = strip_html(cand)
        if len(t) > len(best):
            best = t
    if len(best) < min_chars:
        # fall back to whole body minus obvious chrome
        body = re.search(r"(?is)<body\b[^>]*>(.*)</body\s*>", soup)
        t = strip_html(body.group(1) if body else soup)
        if len(t) > len(best):
            best = t
    # Boilerplate guard: reject pages dominated by cookie/nav chatter.
    low = best.lower()
    bad_hits = sum(low.count(w) for w in ("cookie", "subscribe", "newsletter signup",
                                          "accept all", "privacy policy"))
    if best and bad_hits > 15 and len(best) < 1500:
        return ""
    return best


# ---------------------------------------------------------- normalization ---

def canonical_url(url):
    u = (url or "").strip().split("#")[0]
    if u.endswith("/") and len(u) > len("https://x/"):
        u = u[:-1]
    return u


def normalize(raw, source, category, content_type, retrieved_at, excerpt_chars=900):
    """Map a raw record to the common schema."""
    url = canonical_url(raw.get("url", ""))
    title = re.sub(r"\s+", " ", (raw.get("title") or "").strip())
    content = (raw.get("text") or "").strip()[:4000]
    uid = hashlib.sha1(url.encode()).hexdigest()[:16] if url else hashlib.sha1(
        (source + title).encode()).hexdigest()[:16]
    chash = hashlib.sha256(((title or "") + "\n" + content).encode()).hexdigest()[:16]
    return {
        "id": uid,
        "source": source,
        "category": category,
        "title": title or "(untitled)",
        "url": url,
        "published": raw.get("published"),
        "event_date": raw.get("event_date"),
        "retrieved_at": retrieved_at,
        "content": content[:excerpt_chars] if len(content) > excerpt_chars else content,
        "content_type": content_type or "article",
        "hash": chash,
    }


def quality_ok(item, min_chars=300):
    text = (item.get("title") or "") + "\n" + (item.get("content") or "")
    if len(item.get("content") or "") < min_chars and len(text) < min_chars:
        return False
    low = text.lower()
    nav_words = ("navigation", "menu", "footer", "breadcrumb")
    if len(text) < 800 and sum(low.count(w) for w in nav_words) >= 4:
        return False
    return True


# --------------------------------------------------------------- collectors ---

def page_title(phtml):
    m = (re.search(r'(?is)<meta[^>]+property="og:title"[^>]+content="([^"]+)"', phtml)
         or re.search(r"(?is)<title[^>]*>(.*?)</title>", phtml))
    return strip_html(m.group(1))[:200] if m else ""


def fetch_detail(url, ctx):
    """Fetch an article page: title, date, main text. Best effort."""
    praw, _ = http_get(url, ctx["timeout"], 1, ctx["cache_dir"])
    phtml = praw.decode("utf-8", "replace")
    pub = re.search(
        r'(?i)(?:datetime|published|datePublished)["=\s:]+([^"<>\s][^"<>]{4,40})',
        phtml)
    return {"title": page_title(phtml),
            "published": _parse_date(pub.group(1).strip("\"' ")) if pub else None,
            "text": extract_main_text(phtml, ctx["min_chars"])[:4000]}


def _fetch_rss(src, ctx):
    out = []
    for feed in src["feeds"]:
        raw, _ = http_get(feed, ctx["timeout"], ctx["retries"], ctx["cache_dir"])
        for e in parse_feed(raw)[:60]:
            if e["url"]:
                out.append(e)
            elif e["title"]:
                e["url"] = feed + "#" + hashlib.sha1(e["title"].encode()).hexdigest()[:8]
                out.append(e)
    return out


def _fetch_arxiv(src, ctx):
    q = urllib.parse.quote(src["query"], safe=":")
    url = ("https://export.arxiv.org/api/query?search_query=%s"
           "&start=0&max_results=25&sortBy=submittedDate&sortOrder=descending" % q)
    raw, _ = http_get(url, ctx["timeout"], ctx["retries"], ctx["cache_dir"])
    out = []
    for e in parse_feed(raw):
        m = re.search(r"abs/([\d.v]+)", e["url"] or "")
        if m:
            e["url"] = "https://arxiv.org/abs/" + m.group(1)
        e["event_date"] = e["published"]
        out.append(e)
    return out


def _fetch_hf(src, ctx):
    raw, _ = http_get(src["url"], ctx["timeout"], ctx["retries"], ctx["cache_dir"])
    data = json.loads(raw.decode("utf-8", "replace"))
    papers = data if isinstance(data, list) else data.get("papers", data.get("dailyPapers", []))
    out = []
    for p in papers if isinstance(papers, list) else []:
        paper = p.get("paper", p) if isinstance(p, dict) else {}
        pid = (paper.get("id") or p.get("id") or "").strip()
        title = (paper.get("title") or p.get("title") or "").strip()
        summ = (paper.get("summary") or p.get("summary") or "").strip()
        pub = (paper.get("publishedAt") or paper.get("published_at")
               or p.get("publishedAt") or p.get("date"))
        if isinstance(pub, (int, float)):
            pub = datetime.fromtimestamp(pub / 1000, tz=timezone.utc).isoformat(timespec="seconds")
        out.append({"title": title,
                    "url": ("https://huggingface.co/papers/" + pid) if pid else src["url"],
                    "published": _parse_date(str(pub)) if pub else None,
                    "text": summ})
    return out


def _fetch_openreview(src, ctx):
    # Public notes endpoints are bot-gated on some networks; try the
    # documented search API with invitations for recent major venues.
    invitations = [
        "ICLR.cc/2025/Conference/-/Submission",
        "NeurIPS.cc/2025/Conference/-/Submission",
        "ICML.cc/2025/Conference/-/Submission",
    ]
    last_err = None
    for inv in invitations:
        try:
            payload = json.dumps({"invitation": inv, "limit": 10,
                                  "sort": "cdate:desc"}).encode()
            req = urllib.request.Request(
                src["url"] + "/notes/search", data=payload,
                headers={"User-Agent": USER_AGENT, "Content-Type": "application/json",
                         "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=ctx["timeout"]) as r:
                data = json.loads(r.read(1_000_000).decode("utf-8", "replace"))
            notes = data.get("notes", [])
            out = []
            for n in notes:
                content = n.get("content", {}) or {}
                title = (content.get("title", {}) or {}).get("value", "")
                abst = (content.get("abstract", {}) or {}).get("value", "")
                out.append({"title": title,
                            "url": "https://openreview.net/forum?id=" + n.get("id", ""),
                            "published": None, "text": abst})
            if out:
                return out
        except Exception as e:  # noqa: BLE001
            last_err = e
            continue
    raise RuntimeError("OpenReview notes API unreachable (%s)" % (repr(last_err)[:120],))


def _fetch_hn(src, ctx):
    raw, _ = http_get(src["url"] + "&hitsPerPage=30", ctx["timeout"],
                      ctx["retries"], ctx["cache_dir"])
    data = json.loads(raw.decode("utf-8", "replace"))
    out = []
    for h in data.get("hits", []):
        title = h.get("title") or ""
        if src.get("keyword_filter") and not AI_KEYWORDS.search(title):
            continue
        out.append({"title": title,
                    "url": h.get("url") or ("https://news.ycombinator.com/item?id="
                                            + str(h.get("objectID"))),
                    "published": _parse_date(h.get("created_at")),
                    "text": "%d points, %d comments. %s" % (
                        h.get("points") or 0, h.get("num_comments") or 0,
                        (h.get("story_text") or "").strip()[:500])})
    return out


def _fetch_reddit(src, ctx):
    raw, _ = http_get(src["url"], ctx["timeout"], ctx["retries"], ctx["cache_dir"])
    data = json.loads(raw.decode("utf-8", "replace"))
    posts = data.get("data", data if isinstance(data, list) else [])
    out = []
    for p in posts if isinstance(posts, list) else []:
        if not isinstance(p, dict):
            continue
        created = p.get("created_utc")
        pub = None
        if created:
            pub = datetime.fromtimestamp(created, tz=timezone.utc).isoformat(timespec="seconds")
        selftext = (p.get("selftext") or "").strip()[:800]
        link = (p.get("full_link") or p.get("permalink") or "")
        out.append({"title": p.get("title", ""),
                    "url": link,
                    "published": pub,
                    "text": ("score %s, %s comments. %s"
                             % (p.get("score"), p.get("num_comments"), selftext))})
    return out


def _fetch_github_trending(src, ctx):
    # Trending page is JS-rendered for bots; use the official Search API:
    # most-starred recently created repos, filtered for AI relevance.
    since = (datetime.now(timezone.utc) - timedelta(days=14)).strftime("%Y-%m-%d")
    params = urllib.parse.urlencode(
        {"q": "created:>%s stars:>50" % since, "sort": "stars",
         "order": "desc", "per_page": "30"})
    req = urllib.request.Request(
        "https://api.github.com/search/repositories?" + params,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=ctx["timeout"]) as r:
        data = json.loads(r.read(300000).decode("utf-8", "replace"))
    out = []
    for x in data.get("items", []):
        name, desc = x.get("full_name", ""), (x.get("description") or "")
        if not name or not AI_KEYWORDS.search(name + " " + desc):
            continue
        out.append({"title": "%s (★%d)" % (name, x.get("stargazers_count", 0)),
                    "url": x.get("html_url", ""),
                    "published": _parse_date(x.get("created_at")),
                    "text": "Trending AI repository. %s Language: %s. Stars: %s."
                            % (desc[:400], x.get("language"),
                               x.get("stargazers_count"))})
        if len(out) >= 15:
            break
    return out


def _fetch_html_list(src, ctx):
    raw, _ = http_get(src["url"], ctx["timeout"], ctx["retries"], ctx["cache_dir"])
    page = raw.decode("utf-8", "replace")
    if src.get("single_page"):
        # Changelog-style page: split into sections by headings.
        sections = re.split(r"(?i)<h[23][^>]*>", page)
        out = []
        for s in sections[1:]:
            title = strip_html(s[:600]).split("\n")[0][:160]
            text = strip_html(s)[:1500]
            if len(text) >= ctx["min_chars"]:
                out.append({"title": title or src["name"] + " update",
                            "url": src["url"], "published": None, "text": text})
            if len(out) >= 10:
                break
        return out
    links = extract_links(page, src["url"], src.get("link_re"))
    out, fetched = [], 0
    thin_ok = bool(src.get("link_re"))
    links = [l for l in links
             if not re.search(r"/(about|search|contact|careers|privacy|terms)/?$",
                              urllib.parse.urlparse(l["url"]).path, re.I)]
    for link in links:
        if not thin_ok and (not link["text"] or len(link["text"]) < 12):
            continue
        if link["text"] and any(w in link["text"].lower() for w in
               ("sign in", "log in", "subscribe", "privacy", "terms of")):
            continue
        item = {"title": link["text"][:200], "url": link["url"],
                "published": None, "text": ""}
        if src.get("detail_pages", True) is not False and fetched < ctx["max_detail"]:
            try:
                det = fetch_detail(link["url"], ctx)
                if det["published"]:
                    item["published"] = det["published"]
                item["text"] = det["text"]
                if len(item["title"]) < 25 and det["title"]:
                    item["title"] = det["title"][:200]
                fetched += 1
            except Exception:  # noqa: BLE001 - detail fetch is best effort
                pass
        if not item["title"]:
            continue  # card links whose title could not be resolved
        if not item["text"]:
            item["text"] = item["title"]
        out.append(item)
        if len(out) >= ctx["max_items"]:
            break
    return out


def _fetch_hf_models(src, ctx):
    params = urllib.parse.urlencode(
        {"author": "Qwen", "sort": "lastModified", "direction": "-1", "limit": "15"})
    raw, _ = http_get(src["url"].split("?")[0] + "?" + params,
                      ctx["timeout"], ctx["retries"], ctx["cache_dir"])
    data = json.loads(raw.decode("utf-8", "replace"))
    out = []
    for m in data if isinstance(data, list) else []:
        mid = m.get("id", "")
        if not mid:
            continue
        out.append({"title": "Qwen model release: %s (downloads %s, likes %s)"
                             % (mid, m.get("downloads"), m.get("likes")),
                    "url": "https://huggingface.co/" + mid,
                    "published": _parse_date(m.get("lastModified") or m.get("createdAt")),
                    "text": "Model repository %s. Tags: %s." % (
                        mid, ", ".join((m.get("tags") or [])[:8]))})
    return out


_FETCHERS = {"rss": _fetch_rss, "arxiv": _fetch_arxiv, "hf_papers": _fetch_hf,
             "hf_models": _fetch_hf_models,
             "openreview": _fetch_openreview, "hn": _fetch_hn,
             "reddit_arctic": _fetch_reddit, "github_trending": _fetch_github_trending,
             "html_list": _fetch_html_list}


# ------------------------------------------------------------------- driver ---

def collect_all(config, since_iso=None):
    """Run every source with error isolation. Returns (items, report)."""
    ccfg = config["collection"]
    pub = config["publishing"]
    ctx = {"timeout": ccfg.get("timeout_seconds", 20),
           "retries": ccfg.get("retries", 2),
           "max_items": ccfg.get("max_items_per_source", 25),
           "max_detail": ccfg.get("max_detail_pages_per_html_source", 8),
           "min_chars": ccfg.get("min_content_chars", 300),
           "cache_dir": os.path.join(pub.get("cache_dir", ".cache"), "http")}
    now = utcnow_iso()
    items, report = [], {}
    for src in SOURCES:
        name = src["name"]
        min_chars = src.get("min_chars", ctx["min_chars"])
        entry = {"status": "ok", "items": 0, "kept": 0, "error": None,
                 "avg_chars": 0, "with_dates_pct": 0}
        try:
            raw_items = _FETCHERS[src["method"]](src, ctx)
            entry["items"] = len(raw_items)
            staged = []
            for r in raw_items:
                it = normalize(r, name, src["category"],
                               src.get("content_type", "article"), now,
                               ccfg.get("excerpt_chars", 900))
                if src.get("keyword_filter") and not AI_KEYWORDS.search(
                        (it["title"] or "") + " " + (it["content"] or "")):
                    continue
                if since_iso and it["published"] and it["published"] < since_iso:
                    continue
                staged.append(it)
            # Backfill thin items (title/date-only feeds) from article pages.
            backfilled = 0
            if src.get("backfill"):
                for it in staged:
                    if len(it["content"]) >= min_chars:
                        continue
                    if backfilled >= ctx["max_detail"] or not it["url"]:
                        continue
                    try:
                        det = fetch_detail(it["url"], ctx)
                        if det["text"]:
                            it["content"] = det["text"][:ccfg.get("excerpt_chars", 900)]
                        if det["published"]:
                            it["published"] = det["published"]
                        backfilled += 1
                    except Exception:  # noqa: BLE001 - best effort
                        continue
            total_chars, with_dates = 0, 0
            for it in staged:
                if not quality_ok(it, min_chars):
                    # Keep short items from structured APIs (papers, HN, trends)
                    if src["method"] not in ("arxiv", "hf_papers", "hf_models",
                                             "openreview", "hn", "github_trending",
                                             "reddit_arctic"):
                        continue
                total_chars += len(it["content"])
                if it["published"]:
                    with_dates += 1
                items.append(it)
            entry["kept"] = len([i for i in items if i["source"] == name])
            if entry["kept"]:
                entry["avg_chars"] = total_chars // entry["kept"]
                entry["with_dates_pct"] = round(100 * with_dates / entry["kept"])
        except Exception as e:  # noqa: BLE001 - per-source isolation
            entry["status"] = "failed"
            entry["error"] = repr(e)[:200]
        report[name] = entry
    # Deduplicate by URL id, then by content hash.
    seen_ids, seen_hash, deduped = set(), set(), []
    for it in items:
        if it["id"] in seen_ids or (it["hash"] in seen_hash and it["content"]):
            continue
        seen_ids.add(it["id"])
        if it["content"]:
            seen_hash.add(it["hash"])
        deduped.append(it)
    report["_totals"] = {"raw": len(items), "deduped": len(deduped)}
    return deduped, report
