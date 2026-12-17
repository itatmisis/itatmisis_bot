from __future__ import annotations

import tempfile
from io import BytesIO
from pathlib import Path
import unittest

from PIL import Image

from community.media import detect_image_format, store_image
from web.app import cache_control_for_path


class MediaUploadTests(unittest.TestCase):
    def test_supported_formats_are_detected_from_content(self) -> None:
        samples = {
            "png": b"\x89PNG\r\n\x1a\nrest",
            "jpg": b"\xff\xd8\xff\xe0rest",
            "gif": b"GIF89arest",
            "webp": b"RIFF\x04\x00\x00\x00WEBPrest",
        }
        for extension, data in samples.items():
            with self.subTest(extension=extension):
                self.assertEqual(detect_image_format(data).extension, extension)

    def test_active_or_unknown_content_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "JPG, PNG, WebP"):
            detect_image_format(b"<svg><script>alert(1)</script></svg>")

    def test_storage_uses_content_hash_and_deduplicates(self) -> None:
        source = BytesIO()
        Image.new("RGB", (24, 12), (120, 80, 220)).save(source, format="PNG")
        data = source.getvalue()
        with tempfile.TemporaryDirectory() as directory:
            filename, image_format = store_image(data, Path(directory))
            repeated, _ = store_image(data, Path(directory))
            self.assertEqual(filename, repeated)
            self.assertEqual(image_format.content_type, "image/webp")
            self.assertRegex(filename, r"^[a-f0-9]{64}\.webp$")
            with Image.open(Path(directory) / filename) as stored:
                self.assertEqual(stored.size, (24, 12))
            self.assertEqual(len(list(Path(directory).iterdir())), 1)

    def test_large_images_are_downscaled(self) -> None:
        source = BytesIO()
        Image.new("RGB", (2000, 1000), (10, 20, 30)).save(source, format="JPEG")
        with tempfile.TemporaryDirectory() as directory:
            filename, _ = store_image(source.getvalue(), Path(directory))
            with Image.open(Path(directory) / filename) as stored:
                self.assertEqual(stored.size, (1600, 800))

    def test_uploaded_images_are_immutable_assets(self) -> None:
        self.assertEqual(
            cache_control_for_path("/uploads/abc.png"),
            "public, max-age=31536000, immutable",
        )


if __name__ == "__main__":
    unittest.main()
