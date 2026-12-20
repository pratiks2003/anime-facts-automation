"""tools/commit_data.py: two runs that both changed knowledge/season.json both land (13 Dec 2026: 16 red Reel runs)."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools import commit_data


def sh(cwd, *args):
    return subprocess.run(list(args), cwd=cwd, check=True, capture_output=True, text=True).stdout


@unittest.skipUnless(shutil.which("git"), "git not installed")
class CommitDataTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        sh(self.tmp, "git", "init", "-q", "--bare", "-b", "main", "remote.git")
        seed = self.tmp / "seed"
        sh(self.tmp, "git", "clone", "-q", str(self.tmp / "remote.git"), "seed")
        (seed / "knowledge").mkdir()
        self.write(seed, {"shows": [{"anilist_id": 1, "told": 1}, {"anilist_id": 2, "told": 1}], "updated_at": "t0"})
        (seed / "knowledge" / "log.jsonl").write_text('{"a": 1}\n')
        self.git_commit(seed, "seed")
        sh(seed, "git", "push", "-q", "origin", "HEAD:main")
        for name in ("run1", "run2"):
            sh(self.tmp, "git", "clone", "-q", str(self.tmp / "remote.git"), name)
        self.cwd = os.getcwd()
        self.addCleanup(os.chdir, self.cwd)

    def write(self, repo, data):
        (repo / "knowledge" / "season.json").write_text(json.dumps(data, indent=2) + "\n")

    def git_commit(self, repo, msg):
        sh(repo, "git", "add", "-A")
        sh(repo, "git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", msg)

    def test_two_runs_changing_the_same_file_both_land(self):
        run1, run2 = self.tmp / "run1", self.tmp / "run2"
        self.write(run1, {"shows": [{"anilist_id": 1, "told": 5}, {"anilist_id": 2, "told": 1}], "updated_at": "t1"})
        (run1 / "knowledge" / "log.jsonl").write_text('{"a": 1}\n{"b": 2}\n')
        self.write(run2, {"shows": [{"anilist_id": 1, "told": 1}, {"anilist_id": 2, "told": 7},
                                    {"anilist_id": 3, "told": 1}], "updated_at": "t2"})
        (run2 / "knowledge" / "log.jsonl").write_text('{"a": 1}\n{"c": 3}\n')
        os.chdir(run1)
        self.assertTrue(commit_data.commit("run 1", ["knowledge/"]))
        os.chdir(run2)   # run 2 still sits on the old main: a plain pull --rebase would stop on the conflict
        self.assertTrue(commit_data.commit("run 2", ["knowledge/", "assets/missing/"]))
        final = self.tmp / "final"
        sh(self.tmp, "git", "clone", "-q", str(self.tmp / "remote.git"), "final")
        data = json.loads((final / "knowledge" / "season.json").read_text())
        told = {s["anilist_id"]: s["told"] for s in data["shows"]}
        self.assertEqual({1: 5, 2: 7, 3: 1}, told)   # each run's own change survives; run 2's stale show 1 does not win
        self.assertEqual("t2", data["updated_at"])
        self.assertEqual('{"a": 1}\n{"b": 2}\n{"c": 3}\n', (final / "knowledge" / "log.jsonl").read_text())

    def test_nothing_changed_is_not_an_error(self):
        os.chdir(self.tmp / "run1")
        self.assertFalse(commit_data.commit("nothing", ["knowledge/"]))


class MergeTest(unittest.TestCase):
    def test_records_merge_by_id_and_keys_merge_deeply(self):
        theirs = {"shows": [{"id": "a", "n": 1}, {"id": "b", "n": 1}], "x": {"p": 1, "q": 1}}
        ours = {"shows": [{"id": "a", "n": 1}, {"id": "b", "n": 2}, {"id": "c", "n": 1}], "x": {"q": 2}}
        base = {"shows": [{"id": "a", "n": 1}, {"id": "b", "n": 1}], "x": {"p": 0, "q": 1}}
        self.assertEqual({"shows": [{"id": "a", "n": 1}, {"id": "b", "n": 2}, {"id": "c", "n": 1}],
                          "x": {"p": 1, "q": 2}}, commit_data.merge(base, dict(theirs, x={"p": 1, "q": 1}),
                                                                   {"shows": ours["shows"], "x": {"p": 0, "q": 2}}))
        # a record this run removed is removed; one main removed and this run did not touch stays removed
        self.assertEqual([{"id": "b", "n": 1}], commit_data.merge(base["shows"], base["shows"][1:], base["shows"]))



class JsonlMergeTest(unittest.TestCase):
    def test_same_id_in_other_words_is_kept_once_and_this_run_wins(self):
        # 20 Dec 2026: two desk runs both wrote AS-013 in different words; both lines landed and every Reel failed.
        theirs = '{"id": "A-1", "t": "x"}\n{"id": "A-2", "t": "old"}\n'
        ours = '{"id": "A-1", "t": "x"}\n{"id": "A-2", "t": "new"}\n{"id": "A-3", "t": "y"}\n'
        merged = commit_data.merge_text("k.jsonl", None, theirs, ours)
        self.assertEqual('{"id": "A-1", "t": "x"}\n{"id": "A-2", "t": "new"}\n{"id": "A-3", "t": "y"}\n', merged)

    def test_lines_without_id_still_merge_as_lines(self):
        merged = commit_data.merge_text("log.jsonl", None, '{"a": 1}\n{"b": 2}\n', '{"a": 1}\n{"c": 3}\n')
        self.assertEqual('{"a": 1}\n{"b": 2}\n{"c": 3}\n', merged)


if __name__ == "__main__":
    unittest.main()
