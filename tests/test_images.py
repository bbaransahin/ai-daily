"""Safe image pipeline: validation, policy filter, figure rendering."""
import os
import unittest

import bootstrap  # noqa: F401
import images

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PNG = (b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
JPG = (b"\xff\xd8\xff\xe0" + b"\x00" * 64)
GIF = (b"GIF89a" + b"\x00" * 64)
WEBP = (b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 64)
HTML = b"<!DOCTYPE html><html><body>Nope</body></html>" + b"x" * 64
SVG = b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"></svg>'


class ValidateTest(unittest.TestCase):
    def test_accepts_raster_kinds(self):
        for blob, kind in ((PNG, "png"), (JPG, "jpg"), (GIF, "gif"),
                           (WEBP, "webp")):
            self.assertEqual(images.sniff_kind(blob), kind)
            self.assertEqual(images.validate_raster(blob, "image/" + kind), kind)

    def test_rejects_html_svg_empty_oversize(self):
        for bad in (b"", b"tiny", HTML, SVG):
            with self.assertRaises(ValueError, msg=repr(bad[:20])):
                images.validate_raster(bad)
        with self.assertRaises(ValueError):
            images.validate_raster(PNG + b"x" * (images.MAX_BYTES + 1))

    def test_fixture_assets_are_valid_raster(self):
        for fn in ("preview-rack.jpg", "preview-waveform.jpg",
                   "preview-punch-card.png"):
            p = os.path.join(ROOT, "docs", "assets", fn)
            self.assertTrue(os.path.exists(p), "missing asset " + fn)
            with open(p, "rb") as f:
                kind = images.validate_raster(f.read(), "")
            self.assertIn(kind, ("png", "jpg", "gif", "webp"))
            self.assertLessEqual(os.path.getsize(p), images.MAX_BYTES)


class PolicyFilterTest(unittest.TestCase):
    def test_strips_remote_images_to_alt_text(self):
        md = ("Look ![a rack photo](https://example.com/rack.jpg) here and "
              "![local](assets/preview-rack.jpg) there.")
        out = images.policy_filter(md)
        self.assertNotIn("example.com/rack.jpg", out)
        self.assertIn("a rack photo", out)
        self.assertIn("![local](assets/preview-rack.jpg)", out)
        self.assertEqual(images.find_remote_images(md),
                         ["https://example.com/rack.jpg"])
        self.assertEqual(images.find_remote_images(out), [])

    def test_empty_alt_gets_placeholder(self):
        out = images.policy_filter("![](https://example.com/x.png)")
        self.assertNotIn("example.com", out)
        self.assertIn("image omitted", out)

    def test_no_images_unchanged(self):
        md = "Just [a link](https://example.com) and text."
        self.assertEqual(images.policy_filter(md), md)


class FigureTest(unittest.TestCase):
    def entry(self):
        return {"key": "k", "image_url": "https://example.com/i.jpg",
                "page_url": "https://commons.wikimedia.org/wiki/File:X.jpg",
                "creator": "Jane Doe", "license": "CC BY 4.0",
                "license_url": "https://creativecommons.org/licenses/by/4.0/",
                "caption": "Why this visual matters.",
                "alt": "Concise description.",
                "story_title": "The story", "story_url": "https://source.example/s"}

    def test_figure_preserves_attribution(self):
        fig = images.render_figure(self.entry(), "../assets/k.jpg")
        for needle in ("../assets/k.jpg", "Concise description.",
                       "Why this visual matters.", "Jane Doe",
                       "commons.wikimedia.org/wiki/File:X.jpg",
                       "creativecommons.org/licenses/by/4.0",
                       "CC BY 4.0", "https://source.example/s",
                       'loading="lazy"', "onerror="):
            self.assertIn(needle, fig)

    def test_figure_rejects_incomplete_entry(self):
        bad = self.entry()
        del bad["license_url"]
        with self.assertRaises(ValueError):
            images.render_figure(bad, "../assets/k.jpg")

    def test_manifest_entries_complete(self):
        import json
        with open(os.path.join(ROOT, "content", "preview",
                               "fixture_images.json"),
                  encoding="utf-8") as f:
            items = json.load(f)["images"]
        self.assertEqual(len(items), 3)
        for e in items:
            for k in images.REQUIRED_KEYS:
                self.assertTrue(str(e.get(k, "")).strip(), k)


if __name__ == "__main__":
    unittest.main()
