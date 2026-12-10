import io
import logging
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from bs4 import BeautifulSoup

from DAB import DABItem
import Mirror
from Podcast import Podcast, PodcastItem, human_bytes


def make_item(title="DAB: Q&A? January 01, 2026", url="https://ex.com/a.m4a"):
    xml = f"""
    <item>
        <title>{title}</title>
        <enclosure url="{url}" type="audio/mp4"/>
        <pubDate>Thu, 01 Jan 2026 12:00:00 +0000</pubDate>
        <description>Desc</description>
    </item>
    """
    return BeautifulSoup(xml, "xml").find("item")


class TestPodcastUnit(TestCase):
    def test_human_bytes_boundary(self):
        self.assertEqual(human_bytes(1024), "1kB")
        self.assertEqual(human_bytes(1024 * 1024), "1MB")

    def test_podcast_item_strips_query_from_filename(self):
        item = make_item(url="https://cdn.example.com/ep.m4a?token=abc")
        pi = PodcastItem(item)
        self.assertEqual(pi.remote_file_name, "ep.m4a")
        self.assertEqual(pi.remote_file_suffix, ".m4a")

    def test_podcast_item_rejects_non_tag(self):
        with self.assertRaises(TypeError):
            PodcastItem("not a tag")

    def test_dab_item_sanitizes_filename(self):
        item = make_item(title="DAB: Q&amp;A / *Test*? January 02, 2026")
        di = DABItem(item)
        self.assertEqual(di.file_data, "20260101_DAB_QandA_Test.m4a")

    def test_getsize_follows_307_relative_location_and_query(self):
        item = make_item(url="https://example.com/start.m4a?a=1")
        pi = PodcastItem(item)
        calls = []

        class FakeConn:
            def __init__(self, host, timeout=None):
                self.host = host

            def request(self, method, path):
                calls.append((self.host, method, path))

            def getresponse(self):
                if len(calls) == 1:
                    return SimpleNamespace(
                        status=307,
                        reason="Temporary Redirect",
                        getheader=lambda h: (
                            "/cdn/ep.m4a?token=xyz"
                            if h.lower() == "location"
                            else None
                        ),
                    )
                return SimpleNamespace(
                    status=200,
                    reason="OK",
                    getheader=lambda h: (
                        "1234" if h.lower() == "content-length" else None
                    ),
                )

            def close(self):
                pass

        with patch("Podcast.hc.HTTPSConnection", side_effect=FakeConn):
            size = pi.getsize()

        self.assertEqual(size, 1234)
        self.assertEqual(
            calls,
            [
                ("example.com", "HEAD", "/start.m4a?a=1"),
                ("example.com", "HEAD", "/cdn/ep.m4a?token=xyz"),
            ],
        )

    def test_mirror_init_log_handles_vvv(self):
        logger = logging.getLogger("test_mirror_vvv")
        logger.handlers.clear()
        args = SimpleNamespace(verbose=3, silent=True)
        Mirror.initLog(logger, args, logfile=None)
        self.assertEqual(logger.level, logging.DEBUG)

    def test_podcast_skips_invalid_rss_item(self):
        rss = b"""<?xml version="1.0" encoding="UTF-8"?>
        <rss><channel>
            <item><title>Broken without enclosure</title></item>
            <item>
                <title>Valid</title>
                <enclosure url="https://ex.com/ok.m4a" type="audio/mp4"/>
                <pubDate>Thu, 01 Jan 2026 12:00:00 +0000</pubDate>
            </item>
        </channel></rss>"""

        class FakeFeed(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with patch("urllib.request.urlopen", return_value=FakeFeed(rss)):
            items = list(Podcast("https://ex.com/rss"))

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].name, "Valid")
