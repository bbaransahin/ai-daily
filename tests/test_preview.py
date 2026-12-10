"""Preview fixture + existing-edition compatibility regressions."""
import os
import re
import shutil
import tempfile
import unittest

import bootstrap  # noqa: F401
import website

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREVIEW = os.path.join(ROOT, "docs", "preview", "test-edition.html")
INDEX = os.path.join(ROOT, "docs", "index.html")


def _lum(hexcolor):
    c = [int(hexcolor.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    f = lambda v: v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2])


def _ratio(a, b):
    x, y = sorted((_lum(a), _lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


class PreviewPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(PREVIEW, encoding="utf-8") as f:
            cls.html = f.read()

    def test_clearly_marked_preview(self):
        self.assertIn("preview-banner", self.html)
        self.assertIn("not an official edition", self.html)
        self.assertIn("test fixture", self.html.lower())

    def test_manual_plus_auto_figures_no_hotlinks(self):
        n_fig = self.html.count('<figure class="edition-figure">')
        # 3 hand-picked manual figures + at least 1 live auto figure.
        self.assertGreaterEqual(n_fig, 4, "expected manual(3)+auto(>=1), got %d"
                                % n_fig)
        self.assertEqual(self.html.count("<figcaption>"), n_fig)
        self.assertEqual(len(re.findall(r"<img[^>]+>", self.html)), n_fig)
        self.assertEqual(re.findall(r'<img[^>]+src="https?://[^"]+"', self.html),
                         [])
        for src in re.findall(r'<img[^>]+src="([^"]+)"', self.html):
            self.assertTrue(src.startswith("../assets/"), src)
            self.assertTrue(os.path.exists(
                os.path.normpath(os.path.join(ROOT, "docs", "preview", src))),
                src)
        for needle in ("creativecommons.org/licenses/by-sa/2.0",
                       "creativecommons.org/licenses/by/4.0",
                       "Aaron Hall", "Ktmartin", "Gwern",
                       "commons.wikimedia.org/wiki/File:"):
            self.assertIn(needle, self.html)
        # Automatic path provenance on the same page (no registry).
        self.assertIn("Automatically discovered illustration", self.html)
        self.assertIn("no manual registry", self.html)
        self.assertIn("imageinfo", self.html)
        # At least one live auto figure, hedged (never the specific event).
        self.assertIn("auto-server-rack.jpg", self.html)
        self.assertIn("Abigor", self.html)
        self.assertIn("CC BY-SA 3.0", self.html)
        self.assertIn("generic subject example", self.html)
        self.assertIn("not a photo of the specific reported event", self.html)

    def test_alt_text_and_story_linkage(self):
        alts = re.findall(r'alt="([^"]+)"', self.html)
        n_fig = self.html.count('<figure class="edition-figure">')
        self.assertEqual(len(alts), n_fig)
        for alt in alts:
            self.assertTrue(5 <= len(alt.split()) <= 30, alt)
        self.assertEqual(self.html.count("Shown with:"), n_fig)

    def test_missing_image_fallback_present(self):
        self.assertIn("onerror=", self.html)
        self.assertIn("img-fallback", self.html)
        self.assertIn(".img-fallback", website.EXTRA_CSS)

    def test_mobile_and_viewport(self):
        self.assertIn('name="viewport"', self.html)
        self.assertIn("max-width:100%", website.EXTRA_CSS)
        self.assertIn("@media(max-width:37.5rem)", website.EXTRA_CSS)
        self.assertIn("grid-template-columns:1fr", website.EXTRA_CSS)

    def test_readable_contrast(self):
        pairs = [("#211e19", "#fbfaf7"), ("#6f6a60", "#fbfaf7"),
                 ("#0b5fff", "#fbfaf7"), ("#e9e5dc", "#141311"),
                 ("#a39d90", "#141311"), ("#8ab4ff", "#141311")]
        for fg, bg in pairs:
            self.assertGreaterEqual(_ratio(fg, bg), 4.5, "%s on %s" % (fg, bg))

    def test_old_vs_new_comparison_same_facts(self):
        self.assertIn('<div class="compare-old">', self.html)
        self.assertIn('<div class="compare-new">', self.html)
        self.assertIn("mistral.ai/news/rss", self.html)
        old = self.html.split('<div class="compare-old">')[1].split(
            '<div class="compare-new">')[0]
        self.assertIn("Why it matters", old)

    def test_fact_citation_retention(self):
        with open(os.path.join(ROOT, "content", "preview",
                               "test-edition.md"),
                  encoding="utf-8") as f:
            md = f.read()
        md_urls = set(re.findall(r"https?://[^\s)>\]]+", md))
        for u in md_urls:
            u = u.rstrip("/").rstrip(".,;")
            if "commons.wikimedia.org" in u or "creativecommons.org" in u \
                    or "flickr.com" in u:
                continue  # attribution URLs, not story facts
            self.assertIn(u, self.html, "citation lost: " + u)
        with open(os.path.join(ROOT, "content", "posts",
                               "2026-12-09-ai-daily.md"),
                  encoding="utf-8") as f:
            baseline = f.read()
        for u in md_urls:
            if "commons.wikimedia.org" in u or "creativecommons.org" in u \
                    or "flickr.com" in u:
                continue
            self.assertIn(u.rstrip("/"), baseline,
                          "fixture cites a fact outside the baseline: " + u)


class FeedExclusionTest(unittest.TestCase):
    def test_preview_absent_from_homepage_archive_feed(self):
        for path in (os.path.join(ROOT, "docs", "index.html"),
                     os.path.join(ROOT, "docs", "archive.html"),
                     os.path.join(ROOT, "docs", "feed.xml")):
            with open(path, encoding="utf-8") as f:
                self.assertNotIn("preview/", f.read(), path)

    def test_build_site_never_emits_preview(self):
        tmp = tempfile.mkdtemp()
        try:
            posts = os.path.join(tmp, "posts")
            site = os.path.join(tmp, "site")
            os.makedirs(posts)
            shutil.copy(os.path.join(ROOT, "content", "posts",
                                     "2026-12-09-ai-daily.md"), posts)
            cfg = {"site": {"title": "T", "tagline": "t"},
                   "publishing": {"posts_dir": posts, "site_dir": site}}
            info = website.build_site(cfg, "test-model")
            self.assertEqual(info["pages"], 4)
            blob = ""
            for base, _ds, files in os.walk(site):
                for fn in files:
                    with open(os.path.join(base, fn),
                              encoding="utf-8") as f:
                        blob += f.read()
            # No preview links, fixture pages, or fixture banner markup —
            # the shared stylesheet comment mentioning "preview" is fine.
            self.assertNotIn("preview/", blob)
            self.assertNotIn("test-edition", blob)
            self.assertNotIn('<div class="preview-banner"', blob)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class ExistingEditionCompatibilityTest(unittest.TestCase):
    def test_all_editions_still_render(self):
        posts = os.path.join(ROOT, "content", "posts")
        for fn in sorted(os.listdir(posts)):
            if not fn.endswith(".md"):
                continue
            meta, title, body = website.parse_post(os.path.join(posts, fn))
            body_html, headings = website.markdown_to_html(body)
            self.assertTrue(headings, fn)
            # every story link survives as a hyperlink
            md_links = set(re.findall(r"https?://[^\s)>\]]+", body))
            for u in md_links:
                clean = u.rstrip("/").rstrip(".,;")
                self.assertIn(clean, body_html, "%s lost %s" % (fn, clean))

    def test_inline_images_render_with_fallback(self):
        out = website._inline("See ![rack photo](assets/preview-rack.jpg) now.")
        self.assertIn('src="assets/preview-rack.jpg"', out)
        self.assertIn('alt="rack photo"', out)
        self.assertIn('loading="lazy"', out)
        self.assertIn("onerror=", out)


if __name__ == "__main__":
    unittest.main()
