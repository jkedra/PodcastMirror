import io
import os
import tempfile
from unittest import TestCase
from unittest.mock import patch


FIXTURE = os.path.join(
    os.path.dirname(__file__), "..", "html", "item.html"
)


class TestPodcastItem(TestCase):
    def test_initFileNamingScheme(self):
        from Podcast import PodcastItem
        from bs4 import BeautifulSoup
        # Podcast item not properly initialized,
        # looks like Tag has wrong __repr__

        with open(FIXTURE) as f:
            soup = BeautifulSoup(f, 'lxml')
            item = soup.find('item')
        pi = PodcastItem(item)
        self.assertIsNotNone(pi.myname)
        self.assertIsNotNone(pi.file)
        self.assertIsNotNone(pi.file_data)
        self.assertIsNotNone(pi.file_temp)
        self.assertIsNotNone(pi.file_txt)

    def test_download(self):
        from Podcast import PodcastItem
        from bs4 import BeautifulSoup

        class FakeResp(io.BytesIO):
            def __init__(self, data):
                super().__init__(data)
                self.headers = {"Content-Length": str(len(data))}

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                self.close()
                return False

        with open(FIXTURE) as f:
            item = BeautifulSoup(f, 'lxml').find('item')

        with tempfile.TemporaryDirectory() as tmpdir:
            pi = PodcastItem(item)
            pi.size = 5
            pi.file_data = os.path.join(tmpdir, "ep.m4a")
            pi.file_temp = pi.file_data + ".part"

            with patch(
                "urllib.request.urlopen", return_value=FakeResp(b"12345")
            ):
                pi.download()

            self.assertTrue(os.path.exists(pi.file_data))
            self.assertFalse(os.path.exists(pi.file_temp))
            with open(pi.file_data, "rb") as f:
                self.assertEqual(f.read(), b"12345")
