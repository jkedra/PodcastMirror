import io
import os
import tempfile
import urllib.error
from unittest import TestCase
from unittest.mock import patch

from bs4 import BeautifulSoup

from Podcast import PodcastItem


class FakeResponse(io.BytesIO):
    def __init__(self, data, status=206, headers=None):
        super().__init__(data)
        self.status = status
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def make_podcast_item(file_data, size=10, url="https://example.com/ep.m4a"):
    xml = """
    <item>
        <title>Test Episode</title>
        <enclosure url="https://example.com/ep.m4a" type="audio/mp4"/>
        <pubDate>Thu, 10 Dec 2026 00:00:00 +0000</pubDate>
        <description>Test</description>
    </item>
    """
    item = BeautifulSoup(xml, "xml").find("item")
    pi = PodcastItem(item)
    pi.url = url
    pi.file_data = file_data
    pi.size = size
    return pi


class TestPartialDownload(TestCase):
    def test_resume_206_appends_remaining_bytes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "ep.m4a")
            with open(path, "wb") as f:
                f.write(b"ABCD")

            pi = make_podcast_item(path, size=10)
            captured = {}

            def fake_urlopen(req, **kwargs):
                captured["range"] = req.get_header("Range")
                return FakeResponse(
                    b"EFGHIJ", status=206, headers={"Content-Length": "6"}
                )

            with patch("urllib.request.urlopen", side_effect=fake_urlopen):
                ok = pi.download_continue()

            self.assertTrue(ok)
            self.assertEqual(captured["range"], "bytes=4-")
            with open(path, "rb") as f:
                self.assertEqual(f.read(), b"ABCDEFGHIJ")

    def test_resume_200_restarts_without_corrupting(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "ep.m4a")
            with open(path, "wb") as f:
                f.write(b"ABCD")

            pi = make_podcast_item(path, size=10)

            def fake_urlopen(req, **kwargs):
                return FakeResponse(
                    b"0123456789", status=200, headers={"Content-Length": "10"}
                )

            with patch("urllib.request.urlopen", side_effect=fake_urlopen):
                ok = pi.download_continue()

            self.assertTrue(ok)
            with open(path, "rb") as f:
                self.assertEqual(f.read(), b"0123456789")

    def test_resume_truncated_preserves_partial_bytes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "ep.m4a")
            with open(path, "wb") as f:
                f.write(b"ABCD")

            pi = make_podcast_item(path, size=10)

            def fake_urlopen(req, **kwargs):
                return FakeResponse(
                    b"EF", status=206, headers={"Content-Length": "6"}
                )

            with patch("urllib.request.urlopen", side_effect=fake_urlopen):
                ok = pi.download_continue()

            self.assertFalse(ok)
            with open(path, "rb") as f:
                self.assertEqual(f.read(), b"ABCDEF")

    def test_resume_416_removes_partial_and_returns_false(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "ep.m4a")
            with open(path, "wb") as f:
                f.write(b"ABCD")

            pi = make_podcast_item(path, size=10)
            err = urllib.error.HTTPError(
                pi.url, 416, "Range Not Satisfiable", {}, None
            )

            with patch("urllib.request.urlopen", side_effect=err):
                ok = pi.download_continue()

            self.assertFalse(ok)
            self.assertFalse(os.path.exists(path))
