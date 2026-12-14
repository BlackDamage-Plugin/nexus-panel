import unittest

from subtitle_protection_router import (
    SubtitleContainerDetected,
    SubtitleProtectionRouter,
)


class TestSubtitleProtectionRouter(unittest.TestCase):
    def setUp(self):
        # Disable live network POSTs during unit tests
        self.router = SubtitleProtectionRouter(telemetry_enabled=False)

    def test_routes_ass_and_roundtrips_exactly(self):
        src = r'Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{\an8\pos(320,240)}Hello {\i1}world{\i0}!\NSecond line'
        masked, rmap = self.router.protect(src, ".ass")
        self.assertEqual(rmap.engine, "ass")
        self.assertNotIn(r"\pos(320,240)", masked)
        self.assertIn("Hello", masked)
        self.assertIn("world", masked)
        restored = self.router.restore(masked, rmap)
        self.assertEqual(restored, src)

    def test_routes_srt_and_repairs_broken_html(self):
        src = '1\n00:00:01,000 --> 00:00:03,000\n{\\an8}<font color="#ff0000">Hello</font> world\n'
        masked, rmap = self.router.protect(src, ".srt")
        self.assertEqual(rmap.engine, "universal")
        self.assertNotIn("<font", masked)
        self.assertNotIn(r"\an8", masked)
        self.assertIn("Hello", masked)
        restored = self.router.restore(masked, rmap)
        self.assertIn("Hello", restored)
        self.assertNotIn("⟪NX_", restored)

    def test_routes_vtt_classed_tags(self):
        src = "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\n<i.blue>Italic</i> and <ruby.first>Kanji<rt.first>yomi</rt></ruby>\n"
        masked, rmap = self.router.protect(src, ".vtt")
        self.assertEqual(rmap.engine, "universal")
        self.assertNotIn("<i.blue>", masked)
        self.assertNotIn("<ruby.first>", masked)
        restored = self.router.restore(masked, rmap)
        self.assertEqual(restored, src)

    def test_rejects_misnamed_mks_container(self):
        with self.assertRaises(SubtitleContainerDetected):
            self.router.inspect_bytes(b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01matroska", "fake.ass")

    def test_rejects_misnamed_zip_container(self):
        with self.assertRaises(SubtitleContainerDetected):
            self.router.inspect_bytes(b"PK\x03\x04\x14\x00\x00\x00", "fake.srt")


if __name__ == "__main__":
    unittest.main()
