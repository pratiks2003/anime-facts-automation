"""Official episode stills (video/official_stills.py): the studio's own frames from each episode's story page."""

import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from video import official_stills as o


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def png(size):
    buf = io.BytesIO()
    Image.new("RGB", size, (120, 40, 200)).save(buf, "PNG")
    return buf.getvalue()


SITE = "https://show-anime.example/"
PAGES = {
    SITE: '<a href="/news/1">第10話 挿入歌シーン公開</a><a href="#intro">INTRODUCTION</a><a href="/story/">STORY</a>',
    SITE + "story/": '<a href="/news/1">第10話 news</a><a href="detail.php?id=78">第10話『選ばれなかった者』</a>'
                     '<a href="detail.php?id=77">第9話</a>',
    SITE + "story/detail.php?id=78": '<img src="/img/logo.png"><img src="/img/ep10_01.jpg"><img src="/img/ep10_02.jpg">'
                                     '<img src="/img/poster.jpg">',
    SITE + "img/ep10_01.jpg": png((1280, 720)),
    SITE + "img/ep10_02.jpg": png((1920, 1080)),
    SITE + "img/poster.jpg": png((800, 1200)),
    SITE + "img/logo.png": png((1280, 720)),
}


def opener(req, timeout=0):
    body = PAGES.get(req.full_url, "")
    return Resp(body if isinstance(body, bytes) else body.encode())


class OfficialStillsTests(unittest.TestCase):
    def test_the_episode_page_not_a_news_post(self):
        self.assertEqual(o.episode_page(SITE, 10, opener), SITE + "story/detail.php?id=78")

    def test_only_tv_frames_are_kept(self):
        got = o.stills(SITE, 10, Path(tempfile.mkdtemp()), opener)
        self.assertEqual(len(got), 2, "16:9 episode frames only: no poster, no logo")

    def test_numbered_across_seasons(self):
        site = "https://saga.example/season3/"
        pages = {site: '<a href="/season3/episodes/">Episodes</a>',
                 "https://saga.example/season3/episodes/": "".join(
                     f'<a href="{k}.php">#{k} title</a>' for k in range(59, 48, -1))}
        op = lambda req, timeout=0: Resp(pages.get(req.full_url, "").encode())
        self.assertEqual(o.episode_page(site, 10, op), "https://saga.example/season3/episodes/58.php")

    def test_episode_numbers(self):
        self.assertTrue(o._names_episode(SITE + "story/11.html", "", 11))
        self.assertTrue(o._names_episode(SITE + "episodes/?ep=9", "", 9))
        self.assertTrue(o._names_episode(SITE + "x", "第9話", 9))
        self.assertFalse(o._names_episode(SITE + "story/110.html", "", 11))


if __name__ == "__main__":
    unittest.main()
