"""Build the illustrative Pages preview fixture (docs/preview/).

Reads content/preview/test-edition.md + optional fixture_images.json, attaches
license-verified local figures, runs the same bounded automatic Wikimedia
Commons discovery used for normal fresh editions (with no registry) on the
public sample facts, and writes docs/preview/*.html. Deliberately touches
NOTHING else: no content/posts, no docs index/archive/feed/posts, no state.
Run: python3 tools/build_preview.py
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
ASSETS_DIR = os.path.join(ROOT, "docs", "assets")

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
    """Optional manual registry; absent/invalid -> [] (auto path stands alone)."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    items = data.get("images", []) if isinstance(data, dict) else []
    return [it for it in items if isinstance(it, dict)]


def ensure_assets(entries):
    """Every figure must resolve to a local validated raster file.

    Missing files are fetched once through the bounded, validated fetcher;
    anything still unavailable becomes a text-only fallback (never a hotlink,
    never a misleading substitute image).
    """
    for e in entries:
        local = e.get("local_file", "")
        dest = local if os.path.isabs(local) else os.path.join(ROOT, local)
        if dest and os.path.exists(dest):
            with open(dest, "rb") as f:
                images.validate_raster(f.read())
            continue
        print("  fetching %s ..." % e.get("key", "?"))
        try:
            kind, n = images.fetch_image(e["image_url"], dest)
            print("  fetched %s (%s, %d bytes)" % (e.get("key", "?"), kind, n))
        except Exception as exc:  # noqa: BLE001 - graceful text-only fallback
            print("  WARNING: figure '%s' unavailable (%r); text-only fallback"
                  % (e.get("key", "?"), exc))


def figure_html(entry):
    local = entry.get("local_file", "")
    dest = local if os.path.isabs(local) else os.path.join(ROOT, local)
    if not dest or not os.path.exists(dest):
        return ('<p class="img-fallback">Figure unavailable in this preview '
                '(text-only fallback). Intended visual: %s</p>'
                % images._html.escape(entry.get("alt", "")))
    base = os.path.basename(dest)
    rel = "../assets/" + base
    return images.render_figure(entry, rel)


def run_auto_discovery(md_text, manual_entries):
    """Same discovery path as fresh editions, with no registry.

    Grounds queries in the preview's public sample facts, searches Commons
    via imageinfo+extmetadata, validates licenses/hosts/relevance/raster,
    downloads to docs/assets/auto-*. Returns (saved_entries, note_html,
    evidence_lines). On API shortfall returns ([], fallback_note, [blocker]).
    Never presents a mocked figure as live.
    """
    stories = images.stories_from_markdown(md_text)
    queries = images.extract_queries(stories)
    print("  auto discovery: %d grounded queries" % len(queries))
    for q in queries:
        print("    query %r <- %s" % (q["query"], q["story_title"][:60]))
    try:
        found = images.discover_figures(stories, max_figures=2)
    except Exception as exc:  # noqa: BLE001
        blocker = "automatic Commons discovery failed: %r" % (exc,)
        print("  WARNING: " + blocker)
        note = ('<h3>Automatically discovered illustration</h3>'
                '<p class="img-fallback">Automatic figure unavailable in this '
                'build (text-only fallback). %s No mocked figure is shown '
                'as live.</p>' % images._html.escape(blocker))
        return [], note, [blocker]
    manual_pages = {e.get("page_url", "") for e in manual_entries}
    fresh = [e for e in found if e.get("page_url") not in manual_pages]
    if not found:
        blocker = ("Commons API reachable but no high-confidence eligible "
                   "visual for these queries (licenses/relevance gated); "
                   "text-only fallback.")
        print("  " + blocker)
        note = ('<h3>Automatically discovered illustration</h3>'
                '<p class="img-fallback">No automatically discovered figure '
                'met the license/relevance bar in this build (text-only '
                'fallback). Manual figures above remain. No mocked figure is '
                'shown as live.</p>')
        return [], note, [blocker]
    if not fresh:
        print("  auto discovery: live matches duplicate manual pages; "
              "showing live provenance without duplicate files")
    try:
        saved = images.download_figures(fresh, ASSETS_DIR, date_prefix="auto")
    except Exception as exc:  # noqa: BLE001
        blocker = "automatic figure download failed: %r" % (exc,)
        print("  WARNING: " + blocker)
        note = ('<h3>Automatically discovered illustration</h3>'
                '<p class="img-fallback">%s No mocked figure is shown as '
                'live.</p>' % images._html.escape(blocker))
        return [], note, [blocker]
    for e in saved:
        print("  auto figure: %s | %s | %s | %s"
              % (e.get("key"), e.get("license"), e.get("creator", "")[:40],
                 e.get("page_url")))
    evidence = ["%s | %s | %s | %s" % (e.get("key"), e.get("license"),
                                      e.get("creator", "")[:60],
                                      e.get("page_url")) for e in saved]
    figs = "".join(figure_html(e) for e in saved)
    queries_txt = ", ".join(images._html.escape(q["query"]) for q in queries[:5])
    note = ('<h3>Automatically discovered illustration (same facts)</h3>'
            '<p>Live automatic path, no manual registry: grounded queries '
            '(%s) → Commons imageinfo + reuse metadata (license/creator), '
            'exact safe hosts, raster/size gates. Captions hedge as '
            'illustrative, never the specific reported event.</p>' % queries_txt
            + figs)
    return saved, note, evidence


def build_page(md_text, entries, auto_note_html, title, model):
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
    body_html += ('<h2 id="auto-discovery">Automatic discovery</h2>\n'
                  + auto_note_html + '\n')
    meta = {"date": "preview", "reading_minutes": "5", "sources": "9"}
    article = website._assemble_article(meta, title, body_html, headings)
    banner_wrap = '<div class="prose">' + BANNER + "</div>"
    return website._page(title, "Preview fixture: new editorial framing.",
                         banner_wrap + article, "../", model)


def build_index(model, auto_count):
    body = (
        '<div class="prose"><p class="eyebrow">Preview</p><h1>Preview fixtures</h1>'
        '<p class="meta">Test pages only — not official editions.</p>'
        '<p>Fixture pages below demonstrate site changes before they reach the '
        'daily feed. They are intentionally excluded from the archive, the '
        'homepage, and the Atom feed.</p>'
        '<ul><li><a href="test-edition.html">New editorial framing + licensed '
        'figures (test fixture)</a> — what-changed lede, story connections, '
        'source-backed comparisons, uncertainties, old-vs-new framing on '
        'identical facts, manual figures plus %d automatically discovered '
        'figure(s) via the live Commons path.</li></ul></div>' % auto_count
    )
    return website._page("Preview fixtures", "AI Daily preview fixtures.",
                         body, "../", model)


def main():
    import json as _json
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
        model = _json.load(f)["llm"]["model"]
    with open(MD_PATH, encoding="utf-8") as f:
        md_text = f.read()
    manual = load_manifest(MANIFEST_PATH)
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    os.makedirs(ASSETS_DIR, exist_ok=True)
    ensure_assets(manual)
    saved_auto, auto_note, evidence = run_auto_discovery(md_text, manual)
    title = "AI Daily — Preview: new editorial framing (test fixture)"
    with open(os.path.join(PREVIEW_DIR, "test-edition.html"),
              "w", encoding="utf-8") as f:
        f.write(build_page(md_text, manual, auto_note, title, model))
    with open(os.path.join(PREVIEW_DIR, "index.html"),
              "w", encoding="utf-8") as f:
        f.write(build_index(model, len(saved_auto)))
    print("preview written to %s" % PREVIEW_DIR)
    print("auto evidence: %s" % ("; ".join(evidence) if evidence else "(none)"))


if __name__ == "__main__":
    main()
