# -*- coding: utf-8 -*-
# vim:ts=4:expandtab

"""
(c) Jerzy Kędra 2015-2016
Python 3.5
Created on Tue Feb  3 12:19:07 2015
"""
# TODO: https://www.crummy.com/software/BeautifulSoup/bs4/doc/#method-names
import datetime
import email.utils as eut
import http.client as hc
import logging
from logging import Logger
import os
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag


def human_bytes(value):
    if value < 1024 * 1024:
        return '%dkB' % (value / 1024)
    return '%dMB' % (value / 1024 / 1024)


class PodcastItem:
    """ Parse and store BeautifulSoup.Tag information.

    Fields:
        url   - Item URL to download.
        name  - Original item name.
        date  - Item publication date.
        descr - Item description.

    You might need to override init_filenaming_scheme method.
    """

    def __init__(self, item, log=None):
        if not isinstance(item, Tag):
            raise TypeError(
                f"Expected bs4.element.Tag, got {type(item).__name__}"
            )
        self.item = item
        self.log: Logger = log or logging.getLogger("__main__")

        title_tag = item.find('title')
        if not title_tag or not title_tag.get_text(strip=True):
            raise ValueError("Missing <title> in RSS item")
        self.name = title_tag.get_text(strip=True)

        enclosure = item.find('enclosure')
        if not enclosure or not enclosure.get('url'):
            raise ValueError("Missing <enclosure url=...> in RSS item")
        self.url = enclosure['url']

        pub_tag = item.find('pubDate') or item.find('pubdate')
        if not pub_tag:
            raise ValueError("Missing <pubDate> in RSS item")
        try:
            self.date = eut.parsedate_to_datetime(pub_tag.get_text(strip=True))
        except (TypeError, ValueError) as e:
            raise ValueError(f"Invalid <pubDate>: {e}") from e

        descr_tag = item.find('description')
        self.descr = descr_tag.get_text().strip() if descr_tag else ""

        url_path = urlparse(self.url).path
        self.remote_file_name = os.path.basename(url_path)
        (self.remote_file_base,
         self.remote_file_suffix) = os.path.splitext(self.remote_file_name)

        self.size = 0
        self._sizesofar = 0
        self._verbose = False  # helper used in self.download

        # initialized by init_filenaming_scheme
        self.myname = None
        self.file = None
        self.file_data = None
        self.file_txt = None
        self.init_filenaming_scheme()

    def __repr__(self):
        return f"{self.__class__.__name__}('{self.item}')"

    def init_filenaming_scheme(self):
        """Podcast File Naming Scheme

        Transform current podcast file names or setup a brand new file name
        for ongoing podcast files. This method is expected to be be overridden
        later in a subclass. When overriding this method you are responsible
        for initialization of all "file" fields mentioned below.

        It is responsible for initialization of following fields:
        :myname: customized item name - shall be common for all items)
        :file:   local file basename (no suffix) for txt and audio
        :file_data: filename for storing media
        :file_txt: filename for storing text description for matching media
        """
        self.myname = self.name
        self.file = self.remote_file_base
        self.file_data = self.remote_file_name
        self.file_txt = self.file + '.txt'

    def reporthook(self, blocks_read, block_size, total_size):
        """Print progress. Used by urllib.urlretrieve."""

        if not self._verbose:
            return

        total_size = self.size
        if not blocks_read:
            return
        if total_size <= 0:
            # Unknown size
            print(' Read %d blocks' % blocks_read)
        else:
            amount_read = blocks_read*block_size + self._sizesofar
            print(' Read %s %d%%       \r' %
                  (human_bytes(amount_read), 100*amount_read/total_size),
                  end=' ')
        return

    def download_description(self):
        """Dump the podcast item description into a file."""
        if os.path.exists(self.file_txt):
            return
        bf = BeautifulSoup(self.descr, 'lxml').get_text().strip()
        if not bf:
            self.log.warning(f"{self.name} no description :(")
        descr = f"{self.name}\n{bf}\n" if bf else f"{self.name}\n"
        with open(self.file_txt, mode="w", encoding="utf-8") as f:
            f.write(descr)

    def getsize(self, url=None, _redirects=0, timeout=15):
        """Return Content-Length value for given URL. Follow redirs.

        :param url: http url
        :returns: Size of object in bytes.
        """
        if _redirects > 10:
            raise IOError("Too many redirects")

        target_url = url or self.url
        o = urlparse(target_url)
        path = o.path or "/"
        if o.query:
            path = f"{path}?{o.query}"

        conn_cls = (
            hc.HTTPSConnection
            if o.scheme == "https"
            else hc.HTTPConnection
        )
        conn = conn_cls(o.netloc, timeout=timeout)
        try:
            conn.request("HEAD", path)
            res = conn.getresponse()

            statuses = (
                hc.MOVED_PERMANENTLY,
                hc.FOUND,
                hc.SEE_OTHER,
                hc.TEMPORARY_REDIRECT,
                hc.PERMANENT_REDIRECT,
            )
            if res.status in statuses:
                location = res.getheader('location')
                if not location:
                    raise IOError("Redirect without Location header")
                next_url = urljoin(target_url, location)
                return self.getsize(next_url, _redirects + 1, timeout)
            elif res.status == hc.OK:
                cl = res.getheader('content-length')
                if cl is None:
                    raise IOError("Missing Content-Length header")
                self.size = int(cl)
                return self.size
            else:
                self.log.warning(
                    f"getsize() failed: {res.status} {res.reason}"
                )
                raise IOError(f"HTTP {res.status}: {res.reason}")
        finally:
            conn.close()

    def remove_file(self, path, url=None):
        """Cleanup (unlink path) after an exception.

        Can be due to content too short or invalid MP3.
        """
        if url:
            self.log.warning(f"failed to retrieve {url} ")
        if os.path.exists(path):
            self.log.debug(f"removing {path}")
            os.unlink(path)

    def _file_complete(self):
        size = self.size
        if os.path.exists(self.file_data):
            sizesofar = os.stat(self.file_data).st_size
            return sizesofar == size

    def _stream_to_file(self, fp, path, mode="wb"):
        bs = 1024 * 8
        cl = fp.headers.get("Content-Length")
        expected = int(cl) if cl is not None else -1
        read = 0
        blocknum = 0
        if self._verbose:
            self.reporthook(blocknum, bs, expected)

        with open(path, mode) as f:
            while block := fp.read(bs):
                read += len(block)
                f.write(block)
                blocknum += 1
                if self._verbose:
                    self.reporthook(blocknum, bs, expected)

        return read, expected

    def download_full(self):
        """Download the complete file from the beginning.

        Erase if the file exists.
        Return True on success, False otherwise.
        """
        l: Logger = self.log
        file_data = self.file_data

        self.remove_file(self.file_data)

        l.info(f"Downloading {file_data}")
        try:
            self._sizesofar = 0
            with urllib.request.urlopen(self.url, timeout=30) as fp:
                read, expected = self._stream_to_file(fp, file_data, "wb")
                if expected >= 0 and read < expected:
                    raise urllib.error.ContentTooShortError(
                        f"retrieval incomplete: got {read} of {expected}",
                        (file_data, fp.headers),
                    )
            return True
        except (
            urllib.error.URLError,
            OSError,
            hc.HTTPException,
        ):
            if os.path.exists(file_data) and os.stat(file_data).st_size == 0:
                self.remove_file(file_data, self.url)
            l.info(f"Failed downloading {file_data}")
            return False

    def download_continue(self):
        l: Logger = self.log
        file_data = self.file_data
        url = self.url
        sizesofar = os.stat(file_data).st_size
        size = self.size

        l.info(f"{file_data} partially retrieved - resuming")
        l.debug(f"only {sizesofar:d}<{size:d} received")
        req = urllib.request.Request(
            url, headers={"Range": f"bytes={sizesofar}-"}
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as fp:
                if fp.status == hc.PARTIAL_CONTENT:
                    mode = "ab"
                    self._sizesofar = sizesofar
                else:
                    l.warning(
                        f"{file_data} server ignored Range "
                        f"(status {fp.status}), restarting"
                    )
                    mode = "wb"
                    self._sizesofar = 0

                read, expected = self._stream_to_file(fp, file_data, mode)

                if expected >= 0 and read < expected:
                    l.info(
                        f"Failed resuming {file_data} "
                        f"({read}/{expected} bytes)"
                    )
                    return False
            return True
        except urllib.error.HTTPError as e:
            if e.code == hc.REQUESTED_RANGE_NOT_SATISFIABLE:
                l.warning(f"{file_data} range invalid (416), removing partial")
                self.remove_file(file_data)
                return False
            l.warning(f"failed to resume {url}: {e}")
            return False
        except (
            urllib.error.URLError,
            OSError,
            hc.HTTPException,
        ) as e:
            l.warning(f"failed to resume {url}: {e}")
            return False

    # noinspection PyUnresolvedReferences
    def download(self, verbose=False):
        """Download Podcast Item.

        Handles download continuation.
        Handles file inconsistencies.
        """
        self._verbose = verbose
        file_data = self.file_data
        size = self.size
        l = self.log

        if os.path.exists(file_data):
            sizesofar = os.stat(file_data).st_size
            if self._file_complete():
                l.debug(f"Skipping {file_data}")
                return
            elif sizesofar < size:
                succeed = self.download_continue()
            else:
                succeed = self.download_full()
        else:
            # first time download
            succeed = self.download_full()

        if succeed:
            l.debug(f"stored as {file_data}")


class Podcast:
    """Represents Podcast(url, podcastitem_cls).

    Allows iterating over podcasts returning podcastitem_cls objects.

    url - source of the podcast
    podcastitem_cls -

    channel
        title
        lastBuildDate
        image
            url
        item
            title
            description
            link
            pubdate

    """

    def __init__(self, url, podcastitem_cls=PodcastItem, timeout=30):
        self.index = 0
        self.url = url
        self._pi_cls = podcastitem_cls
        self.podcasts = []
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                self.soup = BeautifulSoup(resp.read(), features="xml")
            self.podcasts = self.soup.find_all('item')
            self.index = len(self.podcasts)
        except (urllib.error.URLError, OSError) as e:
            logging.getLogger("__main__").error(
                f"Failed to fetch feed {url}: {e}"
            )

    def __iter__(self):
        return self

    def __next__(self):
        while self.index > 0:
            self.index -= 1
            try:
                return self._pi_cls(self.podcasts[self.index])
            except (TypeError, ValueError) as e:
                logging.getLogger("__main__").warning(
                    f"Skipping invalid RSS item: {e}"
                )
        raise StopIteration

    def __repr__(self):
        return f"{self.__class__.__name__}('{self.url}')"
