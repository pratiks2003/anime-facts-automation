"""Never pay twice for a picture we have already thrown away."""

import shutil
import tempfile
import unittest
from pathlib import Path

from video import reject_list, wiki_art

class SkipTheDownloadTests(unittest.TestCase):
    """A picture judged wrong for every Reel must not be fetched again.

    The dHash alone cannot stop that: it needs the bytes the download already paid for. On 9 Dec six wiki
    covers were downloaded and CLIP-scored four and five times each, all of them already on the list.
    """

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_a_global_rejection_remembers_where_it_came_from(self):
        rl = reject_list.RejectList(root=self.dir, run_id="r1")
        rl.add(path=Path("/tmp/wiki_abc123def4567890.jpg"), reason="cover / poster with big title text",
               anime="Bleach", h=0x1111222233334444)
        self.assertEqual(rl.dead_sources(), {"wiki_abc123def4567890"})

    def test_a_wrong_person_stays_fetchable_for_their_own_scenes(self):
        rl = reject_list.RejectList(root=self.dir, run_id="r1")
        rl.add(path=Path("/tmp/wiki_abc123def4567890.jpg"), reason="shows Nami", subject="Zoro",
               anime="One Piece", h=0x1111222233334444)
        self.assertEqual(rl.dead_sources(), set(), "a Nami picture is still right for a Nami scene")

    def test_an_old_entry_learns_its_source_the_next_time_we_see_it(self):
        rl = reject_list.RejectList(root=self.dir, run_id="r1")
        rl.add(reason="cover / poster with big title text", anime="Bleach", h=0x1111222233334444)
        self.assertEqual(rl.dead_sources(), set(), "written before we kept sources")
        rl.note_source(0x1111222233334444, Path("/tmp/wiki_abc123def4567890.jpg"))
        self.assertEqual(rl.dead_sources(), {"wiki_abc123def4567890"})

    def test_it_is_recorded_once_however_often_we_meet_it(self):
        rl = reject_list.RejectList(root=self.dir, run_id="r1")
        rl.add(reason="cover / poster with big title text", anime="Bleach", h=0x1111222233334444)
        before = len(rl.entries)
        for _ in range(5):
            rl.note_source(0x1111222233334444, Path("/tmp/wiki_abc123def4567890.jpg"))
        self.assertEqual(len(rl.entries), before + 1)

    def test_a_file_name_that_says_nothing_about_its_source_is_not_invented(self):
        self.assertEqual(reject_list.source_key(Path("/tmp/scene-3.jpg")), "")
        self.assertEqual(reject_list.source_key(Path("/tmp/wiki_abc123def4567890.jpg")), "wiki_abc123def4567890")

    def test_the_fetcher_skips_a_dead_url_before_downloading_it(self):
        url = "https://static.wikia.nocookie.net/bleach/cover.png"
        key = wiki_art.cache_key(url)
        rl = reject_list.RejectList(root=self.dir, run_id="r1")
        rl.add(path=Path(f"/tmp/{key}.jpg"), reason="cover / poster with big title text", h=0x55556666)
        self.assertIn(key, rl.dead_sources())

    def test_the_name_a_download_gets_is_the_name_the_list_remembers(self):
        url = "https://static.wikia.nocookie.net/bleach/cover.png"
        self.assertEqual(reject_list.source_key(Path(f"{wiki_art.cache_key(url)}.jpg")), wiki_art.cache_key(url))
