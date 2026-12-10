"""Automatic Commons discovery regressions: licenses, relevance, fallback, integration."""
import os
import re
import shutil
import tempfile
import unittest

import bootstrap  # noqa: F401
import images
import website

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _page(title="File:Audio Waveform and Close-up.jpg",
          mime="image/jpeg", size=188248, width=911, height=667,
          url="https://upload.wikimedia.org/wikipedia/commons/b/b3/Audio_Waveform_and_Close-up.jpg",
          page_url="https://commons.wikimedia.org/wiki/File:Audio_Waveform_and_Close-up.jpg",
          lic="CC BY 4.0", usage="Creative Commons Attribution 4.0",
          artist='<a href="//commons.wikimedia.org/wiki/User:Ktmartin">Ktmartin</a>',
          credit="", desc="Top: Full audio waveform; Bottom: Close-up view of the audio waveform"):
    return {"title": title, "index": 1, "imageinfo": [{
        "url": url, "descriptionurl": page_url, "size": size,
        "width": width, "height": height, "mime": mime,
        "extmetadata": {
            "LicenseShortName": {"value": lic},
            "UsageTerms": {"value": usage},
            "Artist": {"value": artist},
            "Credit": {"value": credit},
            "ImageDescription": {"value": desc}}} ]}


def _stories():
    return [
        {"title": "Sovereignty is now a procurement feature",
         "url": "https://www.anthropic.com/news/announcements",
         "content": "In-region inference runs on server racks in data centers."},
        {"title": "The agent stack moves to retrieval and audio",
         "url": "https://mistral.ai/news/rss",
         "content": "Voxtral transcription turns meeting audio into waveform diarization."},
    ]


class LicenseGateTest(unittest.TestCase):
    def test_missing_license_rejected(self):
        with self.assertRaises(ValueError):
            images.parse_commons_page(
                _page(lic="", usage=""), "audio waveform",
                "The agent stack moves to retrieval and audio",
                "https://mistral.ai/news/rss")

    def test_unsafe_licenses_rejected(self):
        unsafe = ["CC BY-NC 4.0", "CC BY-ND 4.0", "CC BY-NC-SA 4.0",
                  "All rights reserved", "Copyrighted", "Fair use",
                  "Unknown", "GPL", "GFDL"]
        for lic in unsafe:
            with self.assertRaises(ValueError, msg=lic):
                images.parse_commons_page(
                    _page(lic=lic), "audio waveform",
                    "The agent stack moves to retrieval and audio",
                    "https://mistral.ai/news/rss")

    def test_allowed_licenses_accepted(self):
        allowed = [("CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/"),
                   ("CC BY-SA 3.0", "https://creativecommons.org/licenses/by-sa/3.0/"),
                   ("CC0", "https://creativecommons.org/publicdomain/zero/1.0/"),
                   ("Public domain",
                    "https://creativecommons.org/publicdomain/mark/1.0/")]
        for lic, url in allowed:
            entry = images.parse_commons_page(
                _page(lic=lic), "audio waveform",
                "The agent stack moves to retrieval and audio",
                "https://mistral.ai/news/rss")
            self.assertEqual(entry["license_url"], url)

    def test_license_guessing_refused(self):
        # Version-less BY strings must not be mapped to a guessed version.
        with self.assertRaises(ValueError):
            images.parse_commons_page(
                _page(lic="CC BY"), "audio waveform", "S", "https://example.test/s")


class GenericRelevanceTest(unittest.TestCase):
    def test_generic_queries_refused(self):
        for q in ("AI", "report", "update", "system", "audio", "data",
                  "what changed", "new", ""):
            self.assertTrue(images.is_generic_query(q), q)
        for q in ("server rack", "audio waveform", "punched card"):
            self.assertFalse(images.is_generic_query(q), q)

    def test_search_refuses_generic(self):
        with self.assertRaises(ValueError):
            images.search_commons("AI", limit=1)

    def test_irrelevant_match_rejected(self):
        bad = _page(title="File:Cats playing piano.jpg",
                    desc="Three cats playing a piano in a living room")
        with self.assertRaises(ValueError):
            images.parse_commons_page(bad, "server rack",
                                      "Sovereignty story", "https://example.test/s")

    def test_generic_stories_yield_no_queries(self):
        stories = [{"title": "Daily AI update", "url": "https://example.test/a",
                    "content": "AI report with new updates on systems."}]
        self.assertEqual(images.extract_queries(stories), [])

    def test_queries_grounded_in_stories(self):
        qs = images.extract_queries(_stories())
        by_q = {q["query"]: q for q in qs}
        self.assertIn("server rack", by_q)
        self.assertIn("audio waveform", by_q)
        self.assertEqual(by_q["server rack"]["story_url"],
                         "https://www.anthropic.com/news/announcements")


class UnavailableApiTest(unittest.TestCase):
    def test_search_failure_falls_back_to_text_only(self):
        def _boom(query, limit):
            raise RuntimeError("network down")
        self.assertEqual(images.discover_figures(_stories(), search_fn=_boom), [])

    def test_no_eligible_match_returns_empty(self):
        def _irrelevant(query, limit):
            return [_page(title="File:Unrelated cats.jpg",
                          desc="Cats napping in sunlight")]
        self.assertEqual(images.discover_figures(_stories(),
                                                 search_fn=_irrelevant), [])


class SafeHostsTest(unittest.TestCase):
    def test_offsite_download_hosts_rejected(self):
        for url in ("http://upload.wikimedia.org/wikipedia/commons/x.jpg",
                    "https://example.com/x.jpg",
                    "https://thumb.wikimedia.org/wikipedia/commons/x.jpg",
                    "https://evil.example/x.jpg"):
            with self.assertRaises(ValueError, msg=url):
                images._check_safe_download_host(url)

    def test_parse_rejects_offsite_urls(self):
        bad = _page(url="https://example.com/x.jpg")
        with self.assertRaises(ValueError):
            images.parse_commons_page(bad, "audio waveform", "S",
                                      "https://example.test/s")
        bad2 = _page(page_url="https://example.com/wiki/File:X.jpg")
        with self.assertRaises(ValueError):
            images.parse_commons_page(bad2, "audio waveform", "S",
                                      "https://example.test/s")

    def test_raster_and_size_gates(self):
        with self.assertRaises(ValueError):
            images.parse_commons_page(
                _page(mime="image/svg+xml", size=20000, width=300, height=300,
                      url="https://upload.wikimedia.org/wikipedia/commons/x.svg"),
                "audio waveform", "S", "https://example.test/s")
        with self.assertRaises(ValueError):
            images.parse_commons_page(
                _page(size=images.MAX_BYTES + 1), "audio waveform",
                "S", "https://example.test/s")
        with self.assertRaises(ValueError):
            images.parse_commons_page(
                _page(width=50, height=50), "audio waveform",
                "S", "https://example.test/s")
        with self.assertRaises(ValueError):
            images.parse_commons_page(
                _page(artist="", credit=""), "audio waveform",
                "S", "https://example.test/s")


class AttributionTest(unittest.TestCase):
    def test_credits_normalized_to_text(self):
        entry = images.parse_commons_page(
            _page(), "audio waveform",
            "The agent stack moves to retrieval and audio",
            "https://mistral.ai/news/rss")
        self.assertNotIn("<", entry["creator"])
        self.assertIn("Ktmartin", entry["creator"])
        self.assertTrue(entry["page_url"].startswith(
            "https://commons.wikimedia.org/wiki/File:"))
        self.assertIn("creativecommons.org", entry["license_url"])
        # Hedged caption: illustrative, never the specific reported event.
        self.assertIn("Illustrative", entry["caption"])
        self.assertIn("not a photo of the specific reported event",
                      entry["caption"])
        self.assertNotIn("Voxtral meeting", entry["caption"])
        # Alt text is concise and visual.
        self.assertTrue(5 <= len(entry["alt"].split()) <= 30, entry["alt"])
        fig = images.render_figure(entry, "../assets/x.jpg")
        for needle in (entry["creator"], entry["license"],
                       entry["page_url"], entry["license_url"],
                       entry["caption"], entry["story_url"], 'loading="lazy"',
                       "onerror="):
            self.assertIn(needle, fig)


class FreshEditionIntegrationTest(unittest.TestCase):
    def _saved_entries(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        png = (b"\x89PNG\r\n\x1a\n" + b"\x00" * 2000)
        saved = []
        for key, story_url in (("server-rack",
                                "https://www.anthropic.com/news/announcements"),
                               ("audio-waveform", "https://mistral.ai/news/rss")):
            dest = os.path.join(tmp, key + ".png")
            with open(dest, "wb") as f:
                f.write(png)
            saved.append({
                "key": key,
                "image_url": "https://upload.wikimedia.org/wikipedia/commons/x/%s.png" % key,
                "page_url": "https://commons.wikimedia.org/wiki/File:%s.png" % key,
                "creator": "Test Creator", "creator_url": "",
                "license": "CC BY 4.0",
                "license_url": "https://creativecommons.org/licenses/by/4.0/",
                "caption": ("Illustrative %s related to story — generic subject "
                            "example, not a photo of the specific reported event." % key),
                "alt": "Illustrative %s related to test story visual example" % key,
                "story_title": "Test story", "story_url": story_url,
                "width": 800, "height": 600, "local_file": dest})
        return saved

    def test_attach_preserves_citations_no_remote_images(self):
        md = ("# Title\n\n## Theme one\n\nClaim with citation "
              "[details](https://www.anthropic.com/news/announcements).\n\n"
              "## Sources\n\n- https://www.anthropic.com/news/announcements\n")
        out = images.attach_figures_to_markdown(md, self._saved_entries())
        self.assertIn("https://www.anthropic.com/news/announcements", out)
        self.assertEqual(images.find_remote_images(out), [])
        self.assertIn("../assets/server-rack.png", out)
        self.assertIn("Test Creator", out)
        self.assertIn("creativecommons.org/licenses/by/4.0", out)
        self.assertIn("commons.wikimedia.org/wiki/File:", out)
        self.assertIn("## Sources", out)
        # Figures sit before Sources, never inside it.
        self.assertLess(out.index("../assets/server-rack.png"),
                        out.index("## Sources"))

    def test_manual_registry_optional(self):
        self.assertEqual(images.load_registry("/nonexistent/images.json"), [])
        # Empty manual + mocked auto still yields figures (no registry needed).
        def _ok(query, limit):
            if "server rack" in query:
                return [_page(title="File:Servers in a Rack.jpg",
                              url="https://upload.wikimedia.org/wikipedia/commons/7/74/Servers_in_a_Rack.jpg",
                              page_url="https://commons.wikimedia.org/wiki/File:Servers_in_a_Rack.jpg",
                              lic="CC BY-SA 3.0", usage="Creative Commons Attribution-Share Alike 3.0",
                              artist="Abigor",
                              desc="Servers mounted in a data center server rack unit")]
            return []
        figs = images.discover_figures(_stories(), max_figures=2, search_fn=_ok)
        self.assertTrue(figs)
        self.assertTrue(all(f["story_url"] for f in figs))

    def test_discovery_bounded_to_three(self):
        def _ok(query, limit):
            slug = re.sub(r"[^a-z0-9]+", "-", query).strip("-")
            return [_page(title="File:%s view.jpg" % query.title(),
                          url="https://upload.wikimedia.org/wikipedia/commons/x/%s.jpg" % slug,
                          page_url="https://commons.wikimedia.org/wiki/File:%s.jpg" % slug,
                          desc="%s showing the subject clearly" % query)]
        figs = images.discover_figures(_stories(), max_figures=3, search_fn=_ok)
        self.assertLessEqual(len(figs), 3)


class NoLeakageTest(unittest.TestCase):
    def test_preview_absent_from_homepage_archive_feed(self):
        for path in (os.path.join(ROOT, "docs", "index.html"),
                     os.path.join(ROOT, "docs", "archive.html"),
                     os.path.join(ROOT, "docs", "feed.xml")):
            with open(path, encoding="utf-8") as f:
                blob = f.read()
            self.assertNotIn("preview/", blob, path)
            self.assertNotIn("auto-server-rack", blob, path)

    def test_auto_asset_loads_and_mobile_css(self):
        auto = os.path.join(ROOT, "docs", "assets", "auto-server-rack.jpg")
        self.assertTrue(os.path.exists(auto), "missing live auto asset")
        with open(auto, "rb") as f:
            kind = images.validate_raster(f.read(), "image/jpeg")
        self.assertIn(kind, ("png", "jpg", "gif", "webp"))
        self.assertLessEqual(os.path.getsize(auto), images.MAX_BYTES)
        with open(os.path.join(ROOT, "docs", "preview",
                               "test-edition.html"), encoding="utf-8") as f:
            html = f.read()
        self.assertIn('name="viewport"', html)
        self.assertIn("../assets/auto-server-rack.jpg", html)
        self.assertIn('loading="lazy"', html)
        self.assertIn("onerror=", html)
        self.assertIn("max-width:100%", website.EXTRA_CSS)
        self.assertIn("@media(max-width:37.5rem)", website.EXTRA_CSS)


if __name__ == "__main__":
    unittest.main()
