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
import http.client
import logging
from logging import Logger
import os
import textwrap
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import urlparse

from bs4 import BeautifulSoup, Tag


def human_bytes(value):
    if value < 1024 * 1024:
        return '%dkB' % (value /1024)
    elif value > 1024 * 1024:
        return '%dMB' % (value /1024/1024)


class PodcastItem:
    """ Parse and store BeautifulSoup.Tag information.

    Fields:
        url   - Item URL to download.
        name  - Original item name.
        date  - Item publication date.
        descr - Item description.

    You might need to override init_filenaming_scheme method.
    """

    def __init__(self, item):
        if type(item) is not Tag:
            return
        self.item = item
        self.log: Logger = logging.getLogger("__main__")
        self.name = item.title.string.strip()
        self.url = item.find('enclosure')['url']
        self.date = datetime.datetime(*eut.parsedate(item.pubDate.string)[:6])
        self.descr = (
            item.description.string.strip()
            if item.description and item.description.string
            else ""
        )

        self.remote_file_name = os.path.basename(self.url)
        (self.remote_file_base,
         self.remote_file_suffix) = os.path.splitext(self.remote_file_name)

        self.size = 0
        self._sizesofar = 0
        self._verbose = False  # helper used in self.download

        # initialized by init_filenaming_scheme
        self.myname = None
        self.file = None
        self.file_data = None
        self.file_temp = None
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
        :file_temp: filename for storing temporary media file
        :file_txt: filename for storing text description for matching media
        """
        self.myname = self.name
        self.file = self.remote_file_base
        self.file_data = self.remote_file_name
        self.file_temp = self.file_data + '.part'
        self.file_txt = self.file + '.txt'

    def reporthook(self, blocks_read, block_size, total_size):
        """Print progress. Used by urllib.urlretrieve."""

        if not self._verbose:
            return

        total_size = self.size
        if not blocks_read:
            return
        if total_size < 0:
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
        with open(self.file_txt, mode="w") as f:
            f.write(descr)

    def getsize(self, url=None):
        """Return Content-Length value for given URL. Follow redirs.

        :param url: http url
        :returns: Size of object in bytes.
        """
        o = urlparse(url or self.url)
        conn_cls = (
            http.client.HTTPSConnection
            if o.scheme == "https"
            else http.client.HTTPConnection
        )
        conn = conn_cls(o.netloc)
        conn.request("HEAD", o.path)
        res = conn.getresponse()

        # https://docs.python.org/2/library/httplib.html
        statuses = (http.client.MOVED_PERMANENTLY, http.client.FOUND)
        if res.status in statuses:
            # print res.reason, ": ", res.getheader('location')
            # recurrent!
            return self.getsize(res.getheader('location'))
        elif res.status == http.client.OK:
            # inne interesujace tagi: etag
            self.size = int(res.getheader('content-length'))
            return self.size
        else:
            self.log.warning("getsize() UNKNOWN PROBLEM")
            print("{}: {} ".format(res.reason, res.getheader('location')))
            print(res.getheaders())
            raise IOError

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

    def download_full(self):
        """Download the complete file from the beginning.

        Erase if the file exists.
        Return True on success, False otherwise.
        """
        l: Logger = self.log
        file_data = self.file_data
        retrieve = urllib.request.urlretrieve

        self.remove_file(self.file_data)
        self.remove_file(self.file_temp)

        l.info(f"Downloading {file_data}")
        try:
            retrieve(self.url, file_data, reporthook=self.reporthook)
            return True
        except urllib.error.ContentTooShortError:
            self.remove_file(file_data, self.url)
            # do not cleanup - will be continued later
            l.info(f"Failed downloading {file_data}")
            return False

    def download_continue(self):
        l: Logger = self.log
        file_data = self.file_data
        url = self.url
        sizesofar = os.stat(file_data).st_size
        size = self.size
        bs = 1024 * 8

        l.info(f"{file_data} partially retrieved - resuming")
        l.debug(f"only {sizesofar:d}<{size:d} received")
        req = urllib.request.Request(
            url, headers={"Range": f"bytes={sizesofar}-"}
        )
        try:
            with urllib.request.urlopen(req) as fp:
                if fp.status == http.client.PARTIAL_CONTENT:
                    mode = "ab"
                    self._sizesofar = sizesofar
                else:
                    l.warning(
                        f"{file_data} server ignored Range "
                        f"(status {fp.status}), restarting"
                    )
                    mode = "wb"
                    self._sizesofar = 0

                cl = fp.headers.get("Content-Length")
                expected = int(cl) if cl is not None else -1
                read = 0
                blocknum = 0
                if self._verbose:
                    self.reporthook(blocknum, bs, expected)

                with open(file_data, mode) as f:
                    while block := fp.read(bs):
                        read += len(block)
                        f.write(block)
                        blocknum += 1
                        if self._verbose:
                            self.reporthook(blocknum, bs, expected)

                if expected >= 0 and read < expected:
                    l.info(
                        f"Failed resuming {file_data} "
                        f"({read}/{expected} bytes)"
                    )
                    return False
            return True
        except urllib.error.URLError as e:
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

    def __init__(self, url, podcastitem_cls=PodcastItem):
        self.index = 0
        self.url = url
        self._pi_cls = podcastitem_cls
        try:
            self.soup = BeautifulSoup(urllib.request.urlopen(url), features="xml")
            self.podcasts = self.soup.findAll('item')
            self.index = len(self.podcasts)
        except urllib.error.URLError as e:
            print("%s" % e.strerror)

    def __iter__(self):
        return self

    def __next__(self):
        if self.index == 0:
            raise StopIteration
        self.index -= 1
        return self._pi_cls(self.podcasts[self.index])

    def __repr__(self):
        return f"{self.__class__.__name__}('{self.url}')"


def test_podcast():
    return Podcast('http://feeds.feedburner.com/dailyaudiobible/')


def test_podcastitem():
    p = test_podcast()
    return next(p)


def test_podcastitems():
    for pi in test_podcast():
        print(textwrap.dedent(f"""
                myname:{pi.myname}
                        date:{pi.date}
                    filename:{pi.file_data}
                        base: {pi.file_base}
                        sufx: {pi.file_suffix}
                """))
