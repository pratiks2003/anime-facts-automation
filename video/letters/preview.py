"""Contact sheets of every form and layout in seconds: no voice, no video.

Words get synthetic times (2.6 a second), the page is built exactly as for a Reel, and a few moments are captured per
layout: the hook frame, mid-letter, the signed letter, Kon taking it. The page's own checks run too, and any problem
is printed. Used to build and review forms; tests use it to prove every layout builds and passes its checks.

  python -m video.letters.preview [--forms letter,phone] [--pics DIR] [--out DIR]
"""

from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, List, Optional

from .render import KIT, LetterRenderError, browser_channel, check_times, frame_times, page_config, plan_timing, write_page

SAMPLE = {
    "title": "The letter Jiraiya never sent", "to": "Naruto", "signature": "— Jiraiya",
    "lines": [
        {"text": "Dear Naruto,"},
        {"text": "I called you a knucklehead so you wouldn't see how proud I was."},
        {"text": "Your name came from the hero of my first book."},
        {"text": "Quest complete: become Hokage.", "kind": "system"},
        {"text": "I wrote him hoping he'd be real one day."},
        {"text": "He is. He's you."},
    ],
}


def fake_voice(letter: dict, intro: float, rate: float = 2.6) -> SimpleNamespace:
    t, lines = intro, []
    for line in letter["lines"]:
        words = []
        for w in line["text"].split():
            d = max(.18, len(w) * .055) * 2.6 / rate
            words.append({"w": w, "s": round(t, 3), "e": round(t + d, 3)})
            t += d + .06
        lines.append(words)
        t += .45
    return SimpleNamespace(lines=lines, wav=None, end=t)


def sample_letter(form: str, layout: int) -> dict:
    letter = {**SAMPLE, "form": form, "layout": layout,
              "lines": [dict(l, pic=i % 5) for i, l in enumerate(SAMPLE["lines"]) if form == "system" or l.get("kind") != "system"]}
    return letter


def sheet(form: str, layout: int, pictures: List[dict], work: Path, browser) -> tuple:
    """(PIL image of 4 moments, [problems])."""
    from PIL import Image

    from .catalog import INTRO as FORM_INTRO

    letter = sample_letter(form, layout)
    voice = fake_voice(letter, FORM_INTRO.get(form, .6))
    timing = plan_timing(letter, voice)
    config = page_config(letter, pictures, voice, timing, seed=layout * 7 + 3)
    page = write_page(config, work)
    pg = browser.new_page(viewport={"width": 540, "height": 960}, device_scale_factor=1)
    problems: List[str] = []
    pg.on("pageerror", lambda e: problems.append(f"page error: {str(e)[:200]}"))
    try:
        pg.goto(page.as_uri())
        if not pg.evaluate("window.ready"):
            return None, problems + pg.evaluate("window.BUILD_ERRORS")
        for t in check_times(config):
            problems += [f"{t:.2f}s: {x}" for x in pg.evaluate(f"window.audit({t})")]
        for t in frame_times(config):
            problems += [f"{t:.2f}s: {x}" for x in pg.evaluate(f"window.audit({t})")]
        up = float(pg.evaluate("window.pictureUpscale()"))
        if up > 1.6:
            problems.append(f"pictures enlarged {up:.2f}x (soft)")
        take = config["take"]
        moments = [.25, voice.lines[len(voice.lines) // 2][-1]["e"], timing["sign_at"][1] + .2, take + 2.3]
        tiles = []
        for i, t in enumerate(moments):
            if i == 3:
                pg.evaluate(f"window.draw({take}, {{noKon: true}})")
                import base64

                snap = base64.b64encode(pg.screenshot(type="jpeg", quality=80)).decode()
                pg.evaluate(f"window.setSnapshot('data:image/jpeg;base64,{snap}')")
            pg.evaluate(f"window.draw({t})")
            tiles.append(Image.open(io.BytesIO(pg.screenshot(type="jpeg", quality=80))).convert("RGB"))
    finally:
        pg.close()
    out = Image.new("RGB", (540 * 4 + 30, 960), (40, 40, 40))
    for i, im in enumerate(tiles):
        out.paste(im, (i * 550, 0))
    return out, list(dict.fromkeys(problems))


def run(forms: Optional[List[str]] = None, pics_dir: Optional[Path] = None, out: Optional[Path] = None) -> Dict[str, List[str]]:
    import re

    from playwright.sync_api import sync_playwright

    from video.letters.catalog import page_layouts

    layouts = page_layouts()
    forms = forms or list(layouts)
    out = Path(out or "output/letter_preview")
    out.mkdir(parents=True, exist_ok=True)
    pics = sorted(Path(pics_dir).glob("*.jpg"))[:5] if pics_dir else []
    if not pics:
        raise SystemExit("give --pics: a folder with a few .jpg stills")
    pictures = [{"path": str(p), "focus": [.5, .35]} for p in pics]
    report: Dict[str, List[str]] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=browser_channel(), args=["--allow-file-access-from-files"])
        try:
            for form in forms:
                for layout in range(layouts.get(form, 1)):
                    img, problems = sheet(form, layout, pictures, out, browser)
                    name = f"{form}{layout}"
                    if img is not None:
                        img.resize((img.width // 2, img.height // 2)).save(out / f"{name}.jpg", quality=85)
                    report[name] = problems
                    print(f"{name}: {'OK' if not problems else '; '.join(problems)[:400]}")
        finally:
            browser.close()
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--forms", default="")
    ap.add_argument("--pics", required=True)
    ap.add_argument("--out", default="output/letter_preview")
    a = ap.parse_args(argv)
    report = run([f for f in a.forms.split(",") if f] or None, Path(a.pics), Path(a.out))
    return 1 if any(report.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
