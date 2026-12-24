"""Regression checks for the bundled, offline Shunt mascot."""
import unittest
from eidrum.server import ASSETS, WEB


class ShuntAssetTests(unittest.TestCase):
    def test_asset_routes(self):
        for name in ("shunt-idle.webp", "shunt-still.webp"):
            self.assertEqual(ASSETS["/" + name], (name, "image/webp"))
            body = (WEB / name).read_bytes()
            self.assertEqual(body[:4], b"RIFF")
            self.assertEqual(body[8:12], b"WEBP")
        self.assertIn(b"ANIM", (WEB / "shunt-idle.webp").read_bytes())
        self.assertNotIn(b"ANIM", (WEB / "shunt-still.webp").read_bytes())

    def test_reduced_motion_fallback(self):
        page = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('media="(prefers-reduced-motion: reduce)"', page)
        self.assertIn('srcset="/shunt-still.webp"', page)
        self.assertIn('src="/shunt-idle.webp"', page)
