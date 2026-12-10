"""Build the illustrative Pages preview fixture (docs/preview/).

Reads content/preview/test-edition.md + fixture_images.json, attaches
license-verified local figures, and writes docs/preview/*.html. Deliberately
touches NOTHING else: no content/posts, no docs index/archive/feed/posts,
no state. Run: python3 tools/build_preview.py
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import images
import website

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MD_PATH = os.path.join(ROOT, "content", "preview", "test-edition.md")
MANIFEST_PATH = os.path.join(ROOT, "content", "preview", "fixture_images.json")
PREVIEW_DIR = os.path.join(ROOT, "docs", "preview")

BANNER = (
    '<div class="preview-banner" role="note"><strong>Preview — test fixture, '
    'not an official edition.</strong> This page demonstrates the revised '
    'editorial structure and licensed figures on already-published public '
    'facts. It is excluded from the archive, homepage, and Atom feed.</div>'
)

COMPARE_HTML = (
    '<div class="compare">'
    '<div class="compare-old"><h4>Old-style framing (illustrative baseline)</h4>'
    '<p><strong>Why it matters:</strong> Transcription is game-changing for '
    'global teams. With state-of-the-art AI, businesses everywhere can unlock '
    'new productivity and transform how they work. '
    '<a href="https://mistral.ai/news/rss">details</a>.</p>'
    '<p><em>Generic takeaway, hype adjective, no decision, no caveat.</em></p>'
    '</div>'
    '<div class="compare-new"><h4>New framing (same facts)</h4>'
    '<p><strong>What to do:</strong> defer volume pricing until diarization '
    'error rates on <em>your own</em> overlapping speech are measured: the '
    'Dec 1, 2026 listing claims state-of-the-art quality across 50+ languages '
    'but carries no error rates in evidence '
    '(<a href="https://mistral.ai/news/rss">details</a>). Pilot on meetings '
    'audio first; watch for the deep-dive metrics.</p>'
    '<p><em>Specific decision, named missing evidence, dated claim.</em></p>'
    '</div></div>'
)


def load_manifest(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("images", [])


def ensure_assets(entries):
    """Every figure must resolve to a local validated raster file.

    Missing files are fetched once through the bounded, validated fetcher;
    anything still unavailable becomes a text-only fallback (never a hotlink,
    never a misleading substitute image).
    """
    for e in entries:
        dest = os.path.join(ROOT, e["local_file"])
        if os.path.exists(dest):
            with open(dest, "rb") as f:
                images.validate_raster(f.read())
            continue
        print("  fetching %s ..." % e["key"])
        try:
            kind, n = images.fetch_image(e["image_url"], dest)
            print("  fetched %s (%s, %d bytes)" % (e["key"], kind, n))
        except Exception as exc:  # noqa: BLE001 - graceful text-only fallback
            print("  WARNING: figure '%s' unavailable (%r); text-only fallback"
                  % (e["key"], exc))


def figure_html(entry):
    dest = os.path.join(ROOT, entry["local_file"])
    if not os.path.exists(dest):
        return ('<p class="img-fallback">Figure unavailable in this preview '
                '(text-only fallback). Intended visual: %s</p>'
                % images._html.escape(entry.get("alt", "")))
    rel = "../" + entry["local_file"].replace(os.path.join("docs", ""),
                                              "").lstrip("/")
    return images.render_figure(entry, rel)


def build_page(md_text, entries, title, model):
    by_key = {e["key"]: e for e in entries}
    # Swap markers for tokens that survive markdown conversion untouched.
    text = md_text
    for key in by_key:
        text = text.replace("<!--figure:%s-->" % key, "\n\nFIGURE::%s\n\n" % key)
    text = text.replace("<!--compare:framing-->", "\n\nCOMPARE::FRAMING\n\n")
    body_html, headings = website.markdown_to_html(images.policy_filter(text))
    for key, e in by_key.items():
        body_html = body_html.replace("<p>FIGURE::%s</p>" % key, figure_html(e))
    n_left = len(re.findall(r"FIGURE::\w+", body_html))
    if n_left:
        raise RuntimeError("unresolved figure markers: %d" % n_left)
    body_html = body_html.replace("<p>COMPARE::FRAMING</p>", COMPARE_HTML)
    meta = {"date": "preview", "reading_minutes": "5", "sources": "9"}
    article = website._assemble_article(meta, title, body_html, headings)
    banner_wrap = '<div class="prose">' + BANNER + "</div>"
    return website._page(title, "Preview fixture: new editorial framing.",
                         banner_wrap + article, "../", model)


def build_index(model):
    body = (
        '<div class="prose"><p class="eyebrow">Preview</p><h1>Preview fixtures</h1>'
        '<p class="meta">Test pages only — not official editions.</p>'
        '<p>Fixture pages below demonstrate site changes before they reach the '
        'daily feed. They are intentionally excluded from the archive, the '
        'homepage, and the Atom feed.</p>'
        '<ul><li><a href="test-edition.html">New editorial framing + licensed '
        'figures (test fixture)</a> — what-changed lede, story connections, '
        'source-backed comparisons, uncertainties, old-vs-new framing on '
        'identical facts, three attributed figures.</li></ul></div>'
    )
    return website._page("Preview fixtures", "AI Daily preview fixtures.",
                         body, "../", model)


def main():
    import json as _json
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
        model = _json.load(f)["llm"]["model"]
    with open(MD_PATH, encoding="utf-8") as f:
        md_text = f.read()
    entries = load_manifest(MANIFEST_PATH)
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    ensure_assets(entries)
    title = "AI Daily — Preview: new editorial framing (test fixture)"
    with open(os.path.join(PREVIEW_DIR, "test-edition.html"),
              "w", encoding="utf-8") as f:
        f.write(build_page(md_text, entries, title, model))
    with open(os.path.join(PREVIEW_DIR, "index.html"),
              "w", encoding="utf-8") as f:
        f.write(build_index(model))
    print("preview written to %s" % PREVIEW_DIR)


if __name__ == "__main__":
    main()
