"""Daily image carousel: 6-8 swipeable 4:5 slides, one verified fact per slide.

Runs inside the Reel workflow when the slot is "Carousel" (python -m pipeline.run_reel generate --slot Carousel ...).
Same team and guardrails as a Reel: the Planner's plan, verified facts only, pictures through the Image Inspector,
the quality checker (Gemini) looks at every slide, the Salesforce quality gate can hold it for the Editor agent,
and the posting limit (spacing + max per 24 h) applies. A carousel counts as one post.

Meta's rules (Content Publishing docs): JPEG only, aspect ratio 4:5 to 1.91:1, max 1440 px wide, max 20 items, and
every image must be on a public URL (Meta downloads it). Slides are 1080x1350 JPEGs hosted as GitHub release assets,
like Reel covers.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Dict, List, Optional

try:  # only slide making needs the image library; the posting job (publish.yml) does not install it
    from PIL import Image, ImageDraw, ImageFilter, ImageOps
except ImportError:  # pragma: no cover - exercised by a subprocess test
    Image = ImageDraw = ImageFilter = ImageOps = None

SLIDE_W, SLIDE_H = 1080, 1350  # 4:5, the tallest feed ratio Instagram allows
MIN_FACT_SLIDES, MAX_FACT_SLIDES = 4, 6  # + cover + closing slide = 6-8 slides
HANDLE = "@senpai.secrets.official"
QA_BAR = 7  # slide-set score (0-10) below this is held for the Editor agent

WRITER_SYSTEM = """You are the carousel writer of "Senpai Secrets", an anime facts page for English-speaking fans in India and
worldwide. You write swipeable Instagram carousels that people SAVE and SHARE. Use ONLY the verified facts given; never add
claims, numbers or names that are not in them. Simple, punchy English, no slang. Return ONLY JSON."""

WRITER_TASK = """Show: {anime}
Format: {format}
Topic / angle: {topic}
Brief from the Planner: {brief}

Verified facts (cite their id):
{facts}

Write a carousel of {n_min}-{n_max} fact slides plus a cover. JSON:
{{"cover_headline": "the hook, max 7 words, e.g. 7 THINGS YOU MISSED IN NARUTO",
  "slides": [{{"knowledge_id": "fact id", "headline": "max 6 words", "body": "1-2 short sentences, max 32 words, true to the fact",
              "subject": "main character in the picture, or empty"}}],
  "question": "a short question for the comments",
  "caption": "2-3 short lines for the post caption (no hashtags), first line names the show",
  "hashtags": ["5-8 hashtags with #"]}}
One fact per slide, the strongest first, no spoilers in the cover. The slides show each fact's own title and text, word for
word - you choose which facts and their order; your words appear only on the cover, the question and the caption.
HONESTY RULE: the cover, question and caption must describe the slides you actually wrote. If the facts above do not cover
the topic / angle, do NOT promise it: build the cover around what the facts really show (e.g. a common thread like
"secrets of the Straw Hats' rivals"). A cover that promises something the slides don't deliver is a failed carousel."""

QA_PROMPT = """You are the quality checker of the Instagram page "Senpai Secrets". Below are the {n} slides of an image carousel
about {anime}, in order. Judge it like the best anime pages: would people stop, swipe to the end and save it?
Check every slide: text readable on a phone, no text cut off or covering a face, the picture fits the show ({anime}) and
the character the slide names, nothing blurry / ugly / NSFW / watermarked, the cover hook makes you swipe.
HONESTY (score 4 or lower if broken): the cover, the closing question and the caption must promise only what the slides
show, and every slide must state only what its verified fact says. Verified facts behind the slides:
{facts}
Caption: {caption}
Return ONLY JSON: {{"score": 0-10, "issues": ["short, concrete problems"], "bad_slides": [slide numbers to fix],
"up_to_mark": true/false}}"""


def log(msg: str) -> None:
    print(f"[carousel] {msg}", flush=True)


# ------------------------------------------------------------------ slide text

def _short(text: str, words: int) -> str:
    parts = re.sub(r"\s+", " ", str(text or "")).strip().split(" ")
    return " ".join(parts[:words]).strip()


def _first_sentences(text: str, max_chars: int = 200) -> str:
    sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", str(text or "")).strip())
    out = ""
    for s in sentences:
        if out and len(out) + len(s) + 1 > max_chars:
            break
        out = f"{out} {s}".strip()
    return out[:max_chars].rstrip()


def template_slides(anime: str, facts: List[dict]) -> dict:
    """No LLM available: one slide per verified fact, straight from the knowledge base."""
    slides = [{"knowledge_id": f["id"], "headline": _short(f.get("title") or anime, 6),
               "body": _first_sentences(f.get("content", "")), "subject": (f.get("characters") or [""])[0]}
              for f in facts[:MAX_FACT_SLIDES]]
    return {"cover_headline": f"{len(slides)} {anime} facts you didn't know", "slides": slides,
            "question": f"Which one surprised you most? 👇", "caption": f"{anime}: {len(slides)} facts most fans missed.",
            "hashtags": ["#anime", "#animefacts", "#" + re.sub(r"[^A-Za-z0-9]", "", anime).lower()]}


def clean_slides(draft: dict, facts: List[dict], anime: str) -> dict:
    """Keep only slides that cite a verified fact we gave the writer (each fact once); trim the text to fit."""
    by_id = {f["id"]: f for f in facts}
    seen, slides = set(), []
    for s in draft.get("slides") or []:
        if not isinstance(s, dict):
            continue
        kid = str(s.get("knowledge_id") or "").strip()
        if kid not in by_id or kid in seen:
            continue
        seen.add(kid)
        # the slide text is the verified fact itself: a writer that rephrases can stretch a true fact into a false claim
        # (first live test: "Robin's height matches the mural figures"). The writer only picks, orders and frames facts.
        fact = by_id[kid]
        slides.append({"knowledge_id": kid, "headline": _short(fact.get("title") or s.get("headline"), 7),
                       "body": _first_sentences(fact.get("content", ""), 220),
                       "subject": str(s.get("subject") or (fact.get("characters") or [""])[0]).strip()[:60]})
        if len(slides) >= MAX_FACT_SLIDES:
            break
    tags = [t if str(t).startswith("#") else f"#{t}" for t in (draft.get("hashtags") or []) if str(t).strip()][:8]
    return {"cover_headline": _short(draft.get("cover_headline") or f"{anime} facts you missed", 8),
            "slides": slides,
            "question": str(draft.get("question") or "Which one surprised you most?").strip()[:120],
            "caption": str(draft.get("caption") or "").strip()[:900],
            "hashtags": [re.sub(r"[^#A-Za-z0-9_]", "", t) for t in tags if len(t) > 1]}


def write_slides(llm, anime: str, fmt: str, topic: str, brief: str, facts: List[dict]) -> tuple:
    """(carousel dict, source). The LLM writes from verified facts; the template is the fallback."""
    if llm is not None:
        task = WRITER_TASK.format(
            anime=anime, format=fmt, topic=topic or "-", brief=(brief or "-")[:900], n_min=MIN_FACT_SLIDES, n_max=MAX_FACT_SLIDES,
            facts="\n".join(f"- [{f['id']}] {f.get('title', '')}: {f.get('content', '')}" for f in facts))
        try:
            draft = clean_slides(llm.json(WRITER_SYSTEM, task, max_tokens=2000, temperature=0.7), facts, anime)
            if len(draft["slides"]) >= MIN_FACT_SLIDES:
                return draft, "LLM"
            log(f"writer gave only {len(draft['slides'])} usable slides; using the template")
        except Exception as exc:
            log(f"writer unavailable ({type(exc).__name__}: {str(exc)[:160]}); using the template")
    return clean_slides(template_slides(anime, facts), facts, anime), "Template"


def build_caption(carousel: dict, anime: str) -> str:
    from pipeline.growth import search_caption

    head = carousel.get("caption") or f"{carousel['cover_headline']}"
    caption = search_caption(head, anime)
    caption += f"\n\nSave this for later and follow {HANDLE} for daily anime secrets."
    if carousel.get("hashtags"):
        caption += "\n\n" + " ".join(carousel["hashtags"])
    return caption[:2200]


# ------------------------------------------------------------------ pictures

class PicturePicker:
    """Pictures for the slides: the fetched sources first (fan wiki, AniList, official trailer stills), checked by the
    Image Inspector and never reused from recent posts; a drawn picture only when nothing real is left
    (owner, 10 Dec 2026: real pictures first, drawing where at the end necessary).
    """

    def __init__(self, anime: str, cache: Path, avoid_hashes: List[str], draw_budget: int = 0, look: str = ""):
        from video.shots import ShotSources

        self.anime = anime
        self.cache = cache
        self.sources = ShotSources({"anime": anime}, cache)
        self.draw_budget = int(draw_budget or 0)
        self.look = look  # the team's art direction, same as a Reel's (style spec art_direction)
        self.drawn = 0
        self.generator = None
        if self.draw_budget > 0:
            try:
                from video.imagegen import CloudflareImageGenerator

                self.generator = CloudflareImageGenerator.from_env()
            except Exception as exc:
                log(f"cannot draw slide art ({type(exc).__name__}); fetched pictures only")
        self.inspector = None
        try:
            from video.image_check import Inspector

            self.inspector = Inspector.create()
            self.inspector.preset = [int(h, 16) for h in avoid_hashes if h]
        except Exception as exc:
            log(f"image inspector unavailable ({type(exc).__name__}); basic checks only")
        self.used: List[str] = []
        self.hashes: List[str] = []
        self._general = None
        self.poster: Optional[str] = None
        try:
            from video.official_art import show_art

            art = show_art(anime, cache)
            self.poster = str(art.get("poster") or art.get("banner") or "") or None
        except Exception:
            pass

    def _ok(self, path: str, subject: str) -> bool:
        from video.image_check import dhash, technical

        if path in self.used:
            return False
        try:
            with Image.open(path) as im:
                img = ImageOps.exif_transpose(im).convert("RGB")
        except Exception:
            return False
        if self.inspector is not None:
            if not self.inspector.inspect(Path(path), subject=subject).ok:
                return False
        elif technical(img):
            return False
        self.used.append(path)
        self.hashes.append(format(dhash(img), "016x"))
        return True

    def _draw(self, subject: str) -> Optional[str]:
        """A slide picture drawn for this exact subject. None when we are out of budget, quota or luck."""
        if not self.generator or self.drawn >= self.draw_budget or not subject:
            return None
        from video.imagegen import ImageGenError, QuotaExceeded, build_prompt

        try:
            path, model = self.generator.generate(
                build_prompt(f"{subject}, portrait", self.anime, self.look),
                self.cache, seed=9000 + self.drawn, character=True)
        except QuotaExceeded as exc:
            log(f"{exc}; slides fall back to fetched pictures")
            self.draw_budget = 0
            return None
        except ImageGenError as exc:
            log(f"could not draw {subject} ({exc})")
            return None
        self.drawn += 1
        if self._ok(str(path), subject):
            log(f"drew slide art for {subject} ({model.rsplit('/', 1)[-1]})")
            return str(path)
        return None

    def pick(self, subject: str = "") -> Optional[str]:
        """Best fresh picture of the subject, else of the show. Pictures already used are never picked again,
        so calling it again for a slide is a swap."""
        if subject:
            try:
                for path in self.sources.for_subject(subject):
                    if self._ok(path, subject):
                        return path
            except Exception as exc:
                log(f"pictures of {subject} unavailable ({type(exc).__name__})")
        if self._general is None:
            try:
                self._general = list(self.sources.general())
            except Exception:
                self._general = []
            if self.poster:
                self._general.append(self.poster)
        for path in self._general:
            if self._ok(path, ""):
                return path
        return self._draw(subject)  # nothing real left


# ------------------------------------------------------------------ slide design

def _fit(img: Image.Image, size: tuple, top_bias: float = 0.15) -> Image.Image:
    """Scale to fill `size`, cropping near the top (faces) rather than the centre."""
    tw, th = size
    scale = max(tw / img.width, th / img.height)
    resized = img.resize((max(tw, int(img.width * scale + 0.5)), max(th, int(img.height * scale + 0.5))), Image.LANCZOS)
    left = (resized.width - tw) // 2
    top = int((resized.height - th) * top_bias)
    return resized.crop((left, top, left + tw, top + th))


def _background(theme) -> Image.Image:
    from video.visuals import base_background

    full = base_background(theme)
    top = (full.height - SLIDE_H) // 2
    return full.crop((0, top, SLIDE_W, top + SLIDE_H))


def _shade(canvas: Image.Image, y0: int, y1: int, strength: int = 235) -> None:
    """Dark gradient from transparent at y0 to solid at y1 (text sits on it)."""
    ramp = Image.new("L", (1, 256))
    for y in range(256):
        ramp.putpixel((0, y), int(strength * (y / 255) ** 1.4))
    mask = ramp.resize((SLIDE_W, max(1, y1 - y0)))
    canvas.paste((8, 6, 16), (0, y0, SLIDE_W, y1), mask)
    if y1 < SLIDE_H:
        canvas.paste((8, 6, 16), (0, y1, SLIDE_W, SLIDE_H))


def _text_block(draw: ImageDraw.ImageDraw, text: str, y: int, size: int = 44, max_lines: int = 6, max_width: int = 940) -> int:
    from video.visuals import clean_text, font, wrap

    for s in (size, size - 4, size - 8):
        f = font("Poppins-SemiBold.ttf", s)
        lines = wrap(clean_text(text).split(), f, max_width)
        if len(lines) <= max_lines:
            break
    lines = lines[:max_lines]
    for line in lines:
        draw.text((SLIDE_W // 2, y), " ".join(line), font=f, fill=(240, 240, 245), anchor="ma")
        y += int(s * 1.32)
    return y


def _footer(draw: ImageDraw.ImageDraw, index: int, total: int) -> None:
    from video.visuals import font

    f = font("Poppins-Bold.ttf", 28)
    draw.text((50, SLIDE_H - 50), HANDLE, font=f, fill=(255, 255, 255), anchor="ls")
    draw.text((SLIDE_W - 50, SLIDE_H - 50), f"{index}/{total}", font=f, fill=(255, 255, 255), anchor="rs")


def cover_slide(picture: Optional[str], headline: str, anime: str, total: int) -> Image.Image:
    from video.visuals import font, headline_image, pill, theme_for

    theme = theme_for(anime)
    canvas = _background(theme)
    if picture:
        canvas.paste(_fit(ImageOps.exif_transpose(Image.open(picture)).convert("RGB"), (SLIDE_W, SLIDE_H)), (0, 0))
    _shade(canvas, int(SLIDE_H * 0.38), int(SLIDE_H * 0.80))
    title = headline_image(headline, [w for w in headline.split() if len(w) > 3][-1:], theme, max_width=960,
                           sizes=(150, 132, 116, 100, 88), max_lines=4)
    y = SLIDE_H - title.height - 190
    canvas.paste(title, ((SLIDE_W - title.width) // 2, y), title)
    d = ImageDraw.Draw(canvas)
    pill(d, SLIDE_W // 2, SLIDE_H - 165, "SWIPE FOR MORE", theme.accent, (12, 10, 20), size=34)
    d.text((SLIDE_W // 2, 60), anime.upper(), font=font("Poppins-Bold.ttf", 34), fill=(255, 255, 255), anchor="ma",
           stroke_width=3, stroke_fill=(0, 0, 0))
    _footer(d, 1, total)
    return canvas


def fact_slide(picture: Optional[str], slide: dict, number: int, anime: str, index: int, total: int) -> Image.Image:
    from video.visuals import headline_image, pill, theme_for

    theme = theme_for(anime)
    canvas = _background(theme)
    pic_h = 700
    if picture:
        canvas.paste(_fit(ImageOps.exif_transpose(Image.open(picture)).convert("RGB"), (SLIDE_W, pic_h)), (0, 0))
        _shade(canvas, pic_h - 260, pic_h, strength=255)
    d = ImageDraw.Draw(canvas)
    pill(d, SLIDE_W // 2, pic_h - 60, f"#{number}", theme.accent, (12, 10, 20), size=40)
    title = headline_image(slide["headline"], [w for w in slide["headline"].split() if len(w) > 3][-1:], theme,
                           max_width=960, sizes=(96, 86, 76, 68), max_lines=2)
    canvas.paste(title, ((SLIDE_W - title.width) // 2, pic_h + 20), title)
    _text_block(d, slide["body"], pic_h + 40 + title.height, size=42, max_lines=6)
    _footer(d, index, total)
    return canvas


def closing_slide(question: str, anime: str, total: int) -> Image.Image:
    from video.visuals import clean_text, font, headline_image, theme_for

    theme = theme_for(anime)
    canvas = _background(theme)
    d = ImageDraw.Draw(canvas)
    title = headline_image("SAVE THIS FOR LATER", ["SAVE"], theme, max_width=960, sizes=(130, 116, 100), max_lines=2)
    canvas.paste(title, ((SLIDE_W - title.width) // 2, 300), title)
    d.text((SLIDE_W // 2, 330 + title.height), f"Follow {HANDLE}", font=font("Poppins-Bold.ttf", 46),
           fill=theme.accent, anchor="ma")
    d.text((SLIDE_W // 2, 420 + title.height), "for daily anime secrets", font=font("Poppins-SemiBold.ttf", 40),
           fill=(240, 240, 245), anchor="ma")
    q = clean_text(re.sub(r"[^\x00-ɏ?!.,' ]", "", question)).strip()  # the bundled fonts have no emoji
    if q:
        _text_block(d, q, 600 + title.height, size=44, max_lines=3)
    _footer(d, total, total)
    return canvas


def render_slides(carousel: dict, anime: str, picker: Optional[PicturePicker], out: Path,
                  swaps: Optional[List[int]] = None) -> List[Path]:
    """Writes slide-01.jpg ... into out; returns their paths. swaps: slide numbers that get a new picture."""
    out.mkdir(parents=True, exist_ok=True)
    swaps = set(swaps or [])
    total = len(carousel["slides"]) + 2
    pictures = carousel.setdefault("pictures", {})
    paths: List[Path] = []

    def picture_for(index: int, subject: str) -> Optional[str]:
        key = str(index)
        if key in pictures and index not in swaps:
            return pictures[key]
        pictures[key] = (picker.pick(subject) or pictures.get(key)) if picker else None
        return pictures[key]

    images = [cover_slide(picture_for(1, carousel["slides"][0].get("subject", "")), carousel["cover_headline"], anime, total)]
    for i, slide in enumerate(carousel["slides"]):
        images.append(fact_slide(picture_for(i + 2, slide.get("subject", "")), slide, i + 1, anime, i + 2, total))
    images.append(closing_slide(carousel.get("question", ""), anime, total))
    for i, img in enumerate(images):
        path = out / f"slide-{i + 1:02d}.jpg"
        img.convert("RGB").save(path, "JPEG", quality=90)  # Meta: JPEG only (sRGB)
        paths.append(path)
    return paths


def validate_slides(paths: List[Path]) -> List[str]:
    """Meta's image rules for carousel items."""
    errors = []
    if not 2 <= len(paths) <= 20:
        errors.append(f"{len(paths)} slides (Instagram allows 2-20)")
    for p in paths:
        with Image.open(p) as im:
            if im.format != "JPEG":
                errors.append(f"{p.name} is not a JPEG")
            if not 320 <= im.width <= 1440:
                errors.append(f"{p.name} is {im.width}px wide (320-1440)")
            if not 0.8 - 1e-3 <= im.width / im.height <= 1.91:
                errors.append(f"{p.name} aspect ratio {im.width}x{im.height} is outside 4:5-1.91:1")
        if p.stat().st_size > 8 * 1024 * 1024:
            errors.append(f"{p.name} is over 8 MB")
    return errors


def check_slides(paths: List[Path], anime: str, gemini, facts: Optional[List[dict]] = None, caption: str = "") -> Optional[dict]:
    """The quality checker (Gemini) looks at every slide and the facts behind them. None when it is unavailable."""
    if gemini is None:
        return None
    from video.visual_qa import jpeg_part

    fact_lines = "\n".join(f"- {f.get('title', '')}: {f.get('content', '')}" for f in facts or []) or "-"
    parts = [{"text": QA_PROMPT.format(n=len(paths), anime=anime, facts=fact_lines[:4000], caption=caption[:600] or "-")}]
    for i, p in enumerate(paths):
        parts.append({"text": f"Slide {i + 1}"})
        with Image.open(p) as im:
            parts.append(jpeg_part(im, width=432))
    result = gemini.json(parts)
    if not isinstance(result, dict):
        return None
    try:
        score = float(result.get("score"))
    except (TypeError, ValueError):
        score = None
    bad = []
    for n in result.get("bad_slides") or []:
        try:
            bad.append(int(n))
        except (TypeError, ValueError):
            continue
    return {"score": score, "issues": [str(i)[:200] for i in (result.get("issues") or [])][:8],
            "bad_slides": sorted({n for n in bad if 1 <= n <= len(paths)}), "up_to_mark": result.get("up_to_mark")}


def qa_issues(qa: Optional[dict]) -> List[str]:
    from pipeline.run_reel import UNCHECKED

    if qa is None:
        return [UNCHECKED] if os.environ.get("GEMINI_API_KEY") else []
    issues = []
    if qa.get("score") is not None and qa["score"] < QA_BAR:
        issues.append(f"slide quality {qa['score']:.0f}/10 (quality checker): " + "; ".join(qa.get("issues") or [])[:300])
    elif qa.get("up_to_mark") is False:
        issues.append("quality checker: not up to the mark: " + "; ".join(qa.get("issues") or [])[:300])
    return issues


# ------------------------------------------------------------------ the job

def generate(args, sf) -> int:
    """Plan -> facts -> slide text -> pictures -> slides -> QA -> upload -> gate -> post."""
    from integrations.salesforce import NullSalesforce, now_iso
    from pipeline.github_release import ReleaseStore
    from pipeline.live_log import install
    from pipeline.llm import LLM, AgentforceLLM, ChainLLM
    from pipeline.planner import NEWS_FORMATS, plan_reel
    from pipeline.run_reel import (OUTPUT, ensure_anime, gate_decision, recent_pictures, recent_usage, run_url,
                                   showrunner_directive, sync_facts)

    cid, job = args.content_id, args.job_id
    live = install(sf, job)

    def stage(name, detail=None):
        sf.job_update(job, Stage__c=name)
        if live:
            live.add("stage", name, detail) if detail else live.add("stage", name)

    sf.job_update(job, Status__c="Running", Started_At__c=now_iso(), Run_URL__c=run_url(),
                  GitHub_Run_Id__c=os.environ.get("GITHUB_RUN_ID"), Stage__c="Planning")
    if live:
        live.add("stage", "Planning", "Carousel: reading the Planner's plan and verified facts")
    sf.reel_update(cid, Status__c="Generating")

    directive = showrunner_directive(sf, cid)
    show = directive.get("show") or args.anime or ""
    topic = directive.get("topic") or args.topic or ""
    fmt = directive.get("format") or args.format or "Hidden Details"
    if fmt in NEWS_FORMATS:  # news needs live headlines, not lists of facts: carousels stay evergreen
        log(f"{fmt} is a news format; the carousel uses Hidden Details")
        fmt = "Hidden Details"
    log(f"plan: show={show or '-'} format={fmt} topic={topic or '-'}")
    try:
        cloudflare = LLM.from_env()
    except ValueError:
        cloudflare = None
    try:
        llm = ChainLLM([None if isinstance(sf, NullSalesforce) else AgentforceLLM(sf), cloudflare])
    except ValueError:
        llm = None
    recent_ids, recent_anime = recent_usage(sf)
    plan = plan_reel(llm, fmt, anime_hint=show, topic=topic, recent_ids=recent_ids, recent_anime=recent_anime,
                     slot_seed=cid, strict_anime=bool(show))
    if len(plan.facts) < MIN_FACT_SLIDES:
        raise RuntimeError(f"only {len(plan.facts)} verified facts for {plan.anime}; a carousel needs {MIN_FACT_SLIDES}+. "
                           f"Plan a show with more verified facts (see fact_inventory on the scoreboard).")

    stage("Writing slides")
    carousel, source = write_slides(llm, plan.anime, fmt, topic, str(directive.get("notes") or ""), plan.facts)
    log(f"{len(carousel['slides'])} fact slides ({source}): {carousel['cover_headline']}")

    stage("Designing slides")
    out = OUTPUT / cid
    try:
        from pipeline.run_reel import playbook_value

        slide_budget = playbook_value(sf, "ai_images_per_reel")
        defaults = playbook_value(sf, "style_defaults")
        picker = PicturePicker(plan.anime, out / "cache", recent_pictures(sf),
                               draw_budget=int(slide_budget) if isinstance(slide_budget, (int, float)) else 0,
                               look=str(defaults.get("art_direction", "")) if isinstance(defaults, dict) else "")
    except Exception as exc:
        log(f"picture sources unavailable ({type(exc).__name__}: {str(exc)[:120]}); text-only slides")
        picker = None
    paths = render_slides(carousel, plan.anime, picker, out)
    errors = validate_slides(paths)
    if errors:
        raise RuntimeError("slides break Instagram's image rules: " + "; ".join(errors))

    stage("Quality check")
    from video.visual_qa import Gemini

    gemini = Gemini.from_env()
    used = [f for f in plan.facts if f["id"] in {s["knowledge_id"] for s in carousel["slides"]}]
    caption = build_caption(carousel, plan.anime)
    qa = check_slides(paths, plan.anime, gemini, used, caption)
    issues = qa_issues(qa)
    if issues and qa and qa.get("bad_slides") and picker is not None:  # one repair round: new pictures for the bad slides
        log(f"QA: {issues}; swapping pictures on slides {qa['bad_slides']}")
        paths = render_slides(carousel, plan.anime, picker, out, swaps=qa["bad_slides"])
        qa = check_slides(paths, plan.anime, gemini, used, caption) or qa
        issues = qa_issues(qa)
    log(f"QA: score {qa.get('score') if qa else '-'}; issues: {issues or 'none'}")

    stage("Uploading slides")
    store = ReleaseStore.from_env()
    urls: Dict[str, str] = {}
    if store:
        urls = store.upload({f"{cid}-s{i + 1:02d}.jpg": p for i, p in enumerate(paths)})
        store.prune()
    slide_urls = [urls.get(f"{cid}-s{i + 1:02d}.jpg") for i in range(len(paths))]

    linked = ensure_anime(sf, plan.anime, plan.anilist_id)
    ids = [s["knowledge_id"] for s in carousel["slides"]]
    sync_facts(sf, [f for f in plan.facts if f["id"] in ids], plan.anilist_id if linked else None)
    script = dict(carousel, anime=plan.anime, format=fmt, kind="carousel", source=source,
                  picture_hashes=picker.hashes if picker else [])
    report = {"kind": "carousel", "slides": slide_urls, "slide_count": len(paths),
              "visual_qa": dict(qa or {}, status="checked" if qa else "unchecked"), "qa_issues": issues,
              "pictures_found": sum(1 for v in carousel.get("pictures", {}).values() if v)}
    fields = {
        "Name": carousel["cover_headline"][:80], "Topic__c": (topic or carousel["cover_headline"])[:255],
        "Hook__c": carousel["cover_headline"][:250], "Format__c": fmt,
        "Script_JSON__c": json.dumps(script, ensure_ascii=False)[:131000], "Caption__c": caption[:5000],
        "Hashtags__c": " ".join(carousel.get("hashtags") or [])[:255], "Knowledge_Ids__c": ",".join(ids)[:255],
        "Cover_URL__c": slide_urls[0], "Video_URL__c": None, "Status__c": "Rendered", "Error_Message__c": None,
        "Script_Source__c": "Cloudflare LLM" if source == "LLM" else "Template",
        "QA_Issues__c": "\n".join(issues)[:2000] or None, "Render_Report__c": json.dumps(report, ensure_ascii=False)[:131000],
    }
    if linked:
        fields["Anime__r"] = {"AniList_Id__c": plan.anilist_id}
    if not all(slide_urls):
        fields["Approval_Status__c"] = "Pending"
        sf.reel_update(cid, **fields)
        raise RuntimeError("slides could not be uploaded to a public URL (Instagram downloads them from there)")

    if not str(args.auto_approve).strip().lower() in ("1", "true", "yes", "on"):
        fields["Approval_Status__c"] = "Pending"
        sf.reel_update(cid, **fields)
        sf.job_update(job, Status__c="Succeeded", Stage__c="Waiting for approval", Completed_At__c=now_iso())
        return 0
    fields["Approval_Status__c"] = "Auto-Approved"
    dry = str(args.dry_run).strip().lower() in ("1", "true", "yes", "on")
    if dry:
        fields["Error_Message__c"] = "Dry run: carousel rendered, not posted to Instagram."
    sf.reel_update(cid, **fields)
    hold, _ = gate_decision(sf, cid)  # trial posting is for Reels only
    if hold:
        sf.job_update(job, Status__c="Succeeded", Stage__c="Held for review by the quality gate", Completed_At__c=now_iso())
        log("held for review by the quality gate (the Editor agent takes it from here)")
        return 0
    if dry:
        sf.job_update(job, Status__c="Succeeded", Stage__c="Dry run complete", Completed_At__c=now_iso())
        log("dry run: passed the gate, not publishing")
        return 0
    return post(sf, cid, job, slide_urls, caption, carousel.get("question") or "", stage)


def post(sf, cid: str, job: str, slide_urls: List[str], caption: str, question: str, stage=None) -> int:
    """Posting limit first, then Instagram. Never retried after "API access blocked"."""
    from integrations.instagram import client_from_env
    from integrations.salesforce import now_iso
    from pipeline.run_reel import SpacingHold, post_first_comment, wait_for_posting_window

    try:
        wait_for_posting_window(sf)
    except SpacingHold as exc:
        reason = f"Posting limit: {exc}. Posts automatically when the window opens."
        sf.reel_update(cid, Status__c="Rendered", Approval_Status__c="Pending", Hold_Reason__c=reason)
        sf.job_update(job, Status__c="Succeeded", Stage__c="Waiting: post spacing", Completed_At__c=now_iso())
        log(reason)
        return 0
    if stage:
        stage("Publishing carousel to Instagram")
    else:
        sf.job_update(job, Stage__c="Publishing carousel to Instagram")
    sf.reel_update(cid, Status__c="Publishing")
    result = client_from_env().publish_carousel(slide_urls, caption)
    if not result.published or not result.media_id:
        raise RuntimeError("Instagram did not confirm publication")
    sf.record_post(cid, result.media_id, result.permalink)
    sf.reel_update(cid, Status__c="Published", Error_Message__c=None)
    if question:
        post_first_comment(result.media_id, question if question.rstrip().endswith("👇") else f"{question.rstrip()} 👇")
    sf.job_update(job, Status__c="Succeeded", Stage__c="Published", Completed_At__c=now_iso())
    log(f"published: {result.permalink}")
    return 0


def publish(args, sf, row: dict) -> int:
    """Editor-approved carousel (publish.yml): the slides are already public; post them."""
    from integrations.salesforce import now_iso

    cid, job = args.content_id, args.job_id
    approval = str(row.get("Approval_Status__c") or "")
    hold = str(row.get("Hold_Reason__c") or "")
    if approval != "Approved" or hold:
        reason = "Blocked: publish workflow received an unapproved or held carousel."
        sf.reel_update(cid, Status__c="Rendered", Approval_Status__c="Pending", Hold_Reason__c=reason)
        sf.job_update(job, Status__c="Succeeded", Stage__c="Blocked: approval required", Completed_At__c=now_iso())
        log(reason)
        return 0
    try:
        report = json.loads(row.get("Render_Report__c") or "{}")
        script = json.loads(row.get("Script_JSON__c") or "{}")
    except ValueError:
        report, script = {}, {}
    slide_urls = [u for u in report.get("slides") or [] if u]
    if len(slide_urls) < 2:
        raise RuntimeError(f"carousel {cid} has no uploaded slides to post")
    if str(args.dry_run).strip().lower() in ("1", "true", "yes", "on"):
        sf.reel_update(cid, Status__c="Rendered", Error_Message__c="Dry run: approved but not posted.")
        sf.job_update(job, Status__c="Succeeded", Stage__c="Dry run complete", Completed_At__c=now_iso())
        return 0
    return post(sf, cid, job, slide_urls, row.get("Caption__c") or "", script.get("question") or "")
