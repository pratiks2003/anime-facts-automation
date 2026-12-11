"""The Edit Director (agent-built scenes), Senpai's eyes and the gobble ending (11 Dec 2026)."""

import unittest
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
from PIL import Image

from video import edit_director as ed
from video import web_scene as ws
from video.senpai_eyes import CHOMP_AT, GOBBLE_LEN, SPOTS, SenpaiEyes, chomp, gulp
from video.tts import SceneTiming, Word


def narration(scenes):
    """scenes: [(role, start, end, "words ...")] -> a narration-like object (24 kHz silence)."""
    out = []
    for i, (role, a, b, text) in enumerate(scenes):
        ws_ = text.split()
        step = (b - a) / max(1, len(ws_))
        out.append(SceneTiming(i, role, "", a, b, [Word(w, a + k * step, a + (k + 0.8) * step) for k, w in enumerate(ws_)]))
    dur = scenes[-1][2] + 0.3
    return NS(scenes=out, audio=np.zeros(int(24000 * dur), dtype=np.float32), sample_rate=24000, duration=dur)


class ParsingTest(unittest.TestCase):
    def test_scene_reply_with_fences_and_note(self):
        frag, note = ed.parse_scene("```html\n<scene>\n```\n<script>House.background('board')</script>\n```</scene>\n<note>a board</note>")
        self.assertIn("House.background", frag)
        self.assertNotIn("```", frag)
        self.assertEqual(note, "a board")

    def test_scene_reply_without_block_is_an_error(self):
        with self.assertRaises(ed.DirectorError):
            ed.parse_scene("I would build an evidence board")

    def test_json_reply_in_fences(self):
        self.assertEqual(ed.parse_json('```json\n{"scenes": [], "note": "x"}\n```')["note"], "x")
        with self.assertRaises(ed.DirectorError):
            ed.parse_json("no plan")


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.n = narration([("hook", 0.0, 2.0, "Big mistake here"), ("twist", 2.6, 6.0, "Kief is an assassin in disguise")])

    def test_track_resolves_words_to_reel_seconds(self):
        track = ed.resolve_track({"senpai": [{"scene": 2, "at": "assassin", "face": "shocked"},
                                             {"scene": 1, "at": "Big", "face": "sly"},
                                             {"scene": 2, "at": "nowhere", "face": "sad"},
                                             {"scene": 2, "at": "Kief", "face": "dancing"}]}, self.n)
        self.assertEqual([x["face"] for x in track], ["sly", "shocked"])
        assassin = [w for w in self.n.scenes[1].words if w.text == "assassin"][0]
        self.assertAlmostEqual(track[1]["t"], assassin.start, places=2)

    def test_band_covers_captions_and_the_follow_pill_in_the_last_scene(self):
        style = {"caption_y": 0.5, "caption_size": 118, "outro_cta": True}
        band, last = ed.band_for(style), ed.band_for(style, last_scene=True)
        self.assertLess(band["top"], 960 - 59)
        self.assertGreater(band["bottom"], 960 + 59)
        self.assertGreaterEqual(last["bottom"], 960 + 190 + 30)

    def test_checker_frames_cover_the_scene_end(self):
        words = [{"w": "a", "s": 0.1, "e": 0.3}]
        ts = ed.key_times(words, 4.0)
        self.assertLessEqual(max(ts), 4.0)
        self.assertGreaterEqual(max(ts), 3.8)
        self.assertEqual(ts, sorted(ts))

    def test_no_salesforce_means_classic_edit(self):
        plan = ed.plan_edit({"scenes": [{}, {}]}, self.n, {}, NS(shots=[]), None, None, Path("."))
        self.assertEqual(plan.web, {})
        self.assertIn("skipped", plan.report)

    def test_a_scene_that_never_comes_clean_keeps_the_classic_edit(self):
        replies = iter(['{"scenes":[{"index":2,"treatment":"build","idea":"board","corner":"top-left"}],'
                        '"senpai":[{"scene":2,"at":"assassin","face":"shocked"}],"note":"n"}'] +
                       ["<scene><script>House.background('board')</script></scene><note>v</note>"] * 10)
        calls = []

        def post(path, payload):
            calls.append(payload["task"])
            return {"text": next(replies)}

        class Rec:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def slots(self, spec):
                return {}

            def inspect(self, frag, spec, times):
                return [], ["t=1.00s: photo p1 reaches into the caption band"]

            def record(self, *a):
                raise AssertionError("a scene with open problems must not be recorded")

        plan = ed.plan_edit({"scenes": [{}, {}]}, self.n, {}, NS(shots=[]), ed.EditDirector(post), None, Path("."),
                            recorder_factory=Rec)
        self.assertEqual(plan.web, {})
        self.assertEqual(calls, ["direct", "scene"] + ["revise"] * ed.REVISE_ROUNDS)
        self.assertEqual(plan.report["fallback"][0]["scene"], 2)
        self.assertEqual(plan.spots[1], "top-left")
        self.assertEqual(plan.track[0]["face"], "shocked")

    def test_out_of_time_means_no_more_fix_rounds(self):
        replies = iter(['{"scenes":[{"index":2,"treatment":"build","idea":"board","corner":"top-left"}],"note":"n"}'] +
                       ["<scene><script>House.background('board')</script></scene><note>v</note>"] * 10)
        calls = []

        def post(path, payload):
            calls.append(payload["task"])
            return {"text": next(replies)}

        class Rec:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def slots(self, spec):
                return {}

            def inspect(self, frag, spec, times):
                return [], ["t=1.00s: photo p1 reaches into the caption band"]

            def record(self, *a):
                raise AssertionError("not clean")

        old = ed.BUDGET_SECONDS
        ed.BUDGET_SECONDS = -1
        try:
            plan = ed.plan_edit({"scenes": [{}, {}]}, self.n, {}, NS(shots=[]), ed.EditDirector(post), None, Path("."),
                                recorder_factory=Rec)
        finally:
            ed.BUDGET_SECONDS = old
        self.assertEqual(calls, ["direct", "scene"])
        self.assertEqual(plan.report["fallback"][0]["why"], "out of time")

    def test_a_clean_scene_is_recorded(self):
        replies = iter(['{"scenes":[{"index":1,"treatment":"build","idea":"x","corner":"bottom-right"}],"senpai":[]}',
                        "<scene><script>House.background('board')</script></scene><note>v</note>"])
        out = Path(self._tmp())

        class Rec:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def slots(self, spec):
                return {}

            def inspect(self, frag, spec, times):
                return [], []

            def record(self, frag, spec, d):
                d.mkdir(parents=True, exist_ok=True)
                return [d / "f.jpg"]

        plan = ed.plan_edit({"scenes": [{}, {}]}, self.n, {}, NS(shots=[]),
                            ed.EditDirector(lambda p, x: {"text": next(replies)}), None, out, recorder_factory=Rec)
        self.assertEqual(list(plan.web), [0])
        self.assertEqual(plan.spots[0], "bottom-right")
        self.assertEqual(plan.report["built"][0]["scene"], 1)

    def _tmp(self):
        import tempfile

        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        return d


class SandboxTest(unittest.TestCase):
    def test_refused_features(self):
        for bad in ("setTimeout(f, 10)", "fetch('x')", "Math.random()", "Date.now()", "<iframe src=x>",
                    "new XMLHttpRequest()", "img.src='https://evil.example/a.png'", "localStorage.x=1"):
            with self.assertRaises(ws.SceneError, msg=bad):
                ws.check_fragment(f"<script>{bad}</script>")

    def test_svg_namespace_and_kit_calls_pass(self):
        ws.check_fragment("<svg xmlns='http://www.w3.org/2000/svg'></svg><script>House.background('board'); "
                          "House.text('X', {slot:'upper'})</script>")

    def test_page_loads_the_kit_from_the_scene_origin_only(self):
        page = ws.page_html("<div></div>")
        self.assertIn("house.js", page)
        self.assertNotIn("file://", page)


@unittest.skipUnless(ws.available(), "no headless browser here")
class KitTest(unittest.TestCase):
    """The kit's own measurements, in a real headless browser."""

    @classmethod
    def setUpClass(cls):
        import tempfile

        cls.dir = Path(tempfile.mkdtemp())
        Image.new("RGB", (600, 800), (200, 120, 160)).save(cls.dir / "a.jpg")
        cls.rec = ws.Recorder().__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.rec.__exit__(None, None, None)
        __import__("shutil").rmtree(cls.dir, ignore_errors=True)

    def spec(self):
        return ws.SceneSpec(index=0, duration=3.0, words=[{"w": "hello", "s": 0.1, "e": 0.5}, {"w": "there", "s": 0.6, "e": 1.0}],
                            band={"top": 880, "bottom": 1110}, eyes="bottom-right",
                            pics={"p1": {"path": str(self.dir / "a.jpg"), "w": 600, "h": 800, "focus": [0.5, 0.3], "about": "x"}})

    def test_audit_finds_band_face_and_empty_screen(self):
        frag = ("<script>House.background('board'); const a = House.photo('p1', {box:{x:300,y:700,w:450,h:600}, at:0, how:'cut'});"
                "House.text('BIG X', {x:525, y:880, size:120, at:0, how:'cut'});</script>")
        _, notes = self.rec.inspect(frag, self.spec(), [2.0])
        text = " ".join(notes)
        self.assertIn("caption band", text)
        self.assertIn("covers the face", text)
        self.assertIn("free screen is used", text)

    def test_grid_layout_is_clean(self):
        frag = ("<script>House.background('board'); const [a,b] = House.grid(2, 'upper');"
                "House.photo('p1', {box:a, frame:'polaroid', at:0, how:'cut'}); House.photo('p1', {box:b, at:0, how:'cut'});"
                "const [c] = House.grid(1, 'lower'); House.photo('p1', {box:c, at:0, how:'cut'});</script>")
        _, notes = self.rec.inspect(frag, self.spec(), [2.0])
        self.assertEqual(notes, [])

    def test_screen_map_shows_elements_band_corner_and_empty(self):
        frag = ("<script>House.background('board'); const [a] = House.grid(1, 'upper');"
                "House.photo('p1', {box:a, at:0, how:'cut'});</script>")
        self.rec.inspect(frag, self.spec(), [2.0])
        m = self.rec.maps[2.0]
        rows = [r[5:] for r in m.splitlines()[1:21]]
        self.assertEqual(len(rows), 20)
        self.assertIn("A = photo p1", m)
        self.assertTrue(any("A" in r for r in rows[:9]))           # the photo sits above the captions
        self.assertTrue(all(set(r) == {"="} for r in rows[9:11]))  # band rows 864-1056 px centres 912/1008
        self.assertIn("@", "".join(rows[15:]))                    # Senpai's corner
        self.assertTrue(all(set(r) <= {".", "@"} for r in rows[12:]))  # the lower half is empty and the map says so

    def test_screens_for_picks_the_noted_moments(self):
        maps = {0.5: "m0", 1.2: "m1", 2.0: "m2", 2.8: "m3"}
        self.assertEqual(ed.screens_for(maps, ["t=1.21s: x", "t=2.80s: y", "t=1.2s: z"]), ["m1", "m3"])
        self.assertEqual(ed.screens_for(maps, ["no time"], n=2), ["m0", "m1"])
        self.assertEqual(ed.screens_for({}, ["t=1s: x"]), [])

    def test_slots_keep_clear_of_band_and_corner(self):
        slots = self.rec.slots(self.spec())
        for name, b in slots.items():
            if name == "full":
                continue
            self.assertFalse(b["y"] < 1110 and b["y"] + b["h"] > 880, name)
        lower = slots["lower"]
        self.assertLessEqual(lower["x"] + lower["w"], 1080 - 330)


class EyesAndGobbleTest(unittest.TestCase):
    def test_gobble_runs_to_a_closed_mouth(self):
        last = Image.new("RGB", (1080, 1920), (90, 140, 200))
        frames = [SenpaiEyes.gobble(last, u) for u in (0.0, 0.3, CHOMP_AT - 0.05, CHOMP_AT + 0.1, GOBBLE_LEN - 0.01)]
        self.assertTrue(all(f.size == (1080, 1920) for f in frames))
        # after the chomp the picture is gone: no trace of the last frame's colour left in the middle
        mid = np.asarray(frames[-1])[700:1300, 300:780].reshape(-1, 3).mean(axis=0)
        self.assertLess(abs(mid[2] - 200), 200)
        self.assertGreater(np.abs(np.asarray(frames[0], dtype=float) - np.asarray(frames[-1], dtype=float)).mean(), 10)

    def test_sounds_exist(self):
        self.assertGreater(len(chomp(48000)), 1000)
        self.assertGreater(len(gulp(48000)), 1000)

    def test_eyes_draw_in_the_chosen_corner(self):
        n = narration([("hook", 0.0, 2.0, "Big mistake here")])
        eyes = SenpaiEyes([(s.start, s.end, s.role) for s in n.scenes], n.duration, n.audio, 24000, spots=["top-left"])
        img = eyes.apply(Image.new("RGB", (1080, 1920), (200, 200, 200)), 1.0)
        a = np.asarray(img, dtype=float)
        self.assertGreater(np.abs(a[150:350, 60:320] - 200).mean(), np.abs(a[1550:1750, 760:1020] - 200).mean())
        self.assertIn("top-left", SPOTS)


class CompositeTest(unittest.TestCase):
    def test_duration_adds_the_gobble_only_with_senpai(self):
        n = narration([("hook", 0.0, 2.0, "Big mistake here")])
        base = NS(style={"caption_mode": "none"}, frame=lambda t, captions=True: Image.new("RGB", (1080, 1920)))
        eyes = SenpaiEyes([(0.0, 2.0, "hook")], n.duration, n.audio, 24000)
        self.assertAlmostEqual(ws.CompositeRenderer(base, n, eyes, {}).duration, n.duration + GOBBLE_LEN)
        self.assertAlmostEqual(ws.CompositeRenderer(base, n, None, {}).duration, n.duration)
        r = ws.CompositeRenderer(base, n, eyes, {})
        self.assertEqual(r.frame(n.duration + 0.5).size, (1080, 1920))

    def test_senpai_sounds_sit_in_pauses_and_the_gobble(self):
        from video.render import senpai_sounds

        n = narration([("hook", 0.0, 2.0, "a b c"), ("twist", 3.0, 5.0, "d e f")])
        r = NS(gobble_on=True, spoken=n.duration)
        times = [t for t, _ in senpai_sounds(r, n)]
        self.assertEqual(times[0], 0.0)
        self.assertTrue(2.0 < times[1] < 3.0 - 0.25)  # the twist whisper is in the pause, not on the first word
        self.assertAlmostEqual(times[-1], n.duration + CHOMP_AT)


if __name__ == "__main__":
    unittest.main()
