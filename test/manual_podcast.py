import textwrap

from Podcast import Podcast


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
                        base: {pi.remote_file_base}
                        sufx: {pi.remote_file_suffix}
                """))
