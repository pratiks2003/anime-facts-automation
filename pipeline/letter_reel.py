"""One Unsent Reel, end to end: a letter an anime character never sent.

    python -m pipeline.run_reel generate ...   (run_reel.generate hands every video slot to generate() here)

Who decides what (owner, 11 Dec: "agents think, pipeline executes"):
  Showrunner (plan, show, topic, notes) -> verified facts (planner) -> Letter Writer agent (the whole letter: who to
  whom, form, lines, voice brief, pictures wanted, songs, caption) <-> Letter Critic agent (story facts strict, craft)
  -> voice (Gemini, cast from the writer's brief; Kokoro if Gemini is down) -> pictures (library: story fit, then
  quality, never repeated) -> the letter page recorded frame by frame + Kon's ending -> a visual check of the finished
  frames (Gemini) -> upload -> the Salesforce quality gate -> bank or publish.
Instagram gets the Reel with the first of the writer's songs that Instagram can license (searched by exact name, on
GitHub Actions only); YouTube and Facebook get the free-music cut.
"""

from __future__ import annotations

import json
import time
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional

MAX_REVISIONS = 3
# the free music under a letter (owner, 12 Dec: "make sure the bg music is nice and gives the feel"): moods made for
# letters first (tools/build_audio_library.LETTER_QUERIES), then the older ones for a loud or funny letter
LIBRARY_MOODS = ["tender", "bittersweet", "sad", "warm", "nostalgic", "hopeful", "tense", "emotional", "playful", "mystery",
                 "epic", "battle"]
MOOD_TO_LIBRARY = {"romantic": "tender", "calm": "tender", "gentle": "tender", "melancholic": "bittersweet",
                   "wistful": "bittersweet", "grief": "sad", "heartwarming": "warm", "funny": "playful", "dark": "tense",
                   "suspense": "tense", "uplifting": "hopeful"}
# when every track of a mood was used lately: the nearest feeling, never a silent letter or a battle drum under a goodbye
NEAR_MOODS = {"tender": ["warm", "nostalgic", "bittersweet"], "bittersweet": ["nostalgic", "sad", "emotional"],
              "sad": ["bittersweet", "emotional"], "warm": ["tender", "hopeful"], "nostalgic": ["bittersweet", "tender"],
              "hopeful": ["warm", "emotional"], "tense": ["mystery"], "emotional": ["bittersweet", "sad"],
              "playful": ["warm"], "mystery": ["tense"], "epic": ["hopeful"], "battle": ["epic"]}
SONG_VOLUME = {"audio_volume": 32, "video_volume": 100}   # the letter is the point: the song sits under the voice


def log(msg: str) -> None:
    print(f"[letter] {msg}", file=sys.stderr, flush=True)


# ------------------------------------------------------------------ agents
STUDIO_WAIT = 30.0     # seconds between tries while a prompt template has no active version
STUDIO_TRIES = 5


def studio(sf, payload: dict) -> str:
    # 13 Dec: a prompt deploy leaves the template without an active version for a moment, and a Reel that called the
    # writer in that moment failed ("No active template version"). Wait it out instead (about 2 minutes at most).
    for attempt in range(STUDIO_TRIES):
        try:
            reply = sf.apex_post("insta/studio/letter", payload)
            break
        except Exception as exc:
            if "No active template version" not in str(exc) or attempt == STUDIO_TRIES - 1:
                raise
            log(f"the prompt template is being updated (no active version); trying again in {STUDIO_WAIT:.0f} s")
            time.sleep(STUDIO_WAIT)
    if not isinstance(reply, dict) or "error" in reply or not reply.get("text"):
        raise RuntimeError(f"letter studio unavailable: {str(reply)[:300]}")
    return reply["text"]


def youtube_meta(letter: dict) -> dict:
    """The Short's title, description and tags from the writer's search fields. YouTube: "the video's title, thumbnail,
    and description are more important pieces of metadata for your video's discovery", tags "play a minimal role"
    (support.google.com/youtube/answer/146402); up to three hashtags show by the title (answer/6390658)."""
    out = {}
    if letter.get("youtube_title"):
        out["title"] = letter["youtube_title"]
    desc = str(letter.get("youtube_description") or "").strip()
    if desc:
        tags = [t for t in letter.get("hashtags") or [] if t.startswith("#")][:3]
        out["description"] = desc + ("\n\n" + " ".join(tags) if tags else "")
    keys = [k for k in letter.get("keywords") or [] if k]
    if keys:
        out["tags"] = keys
    return out


def recent_letters(sf, exclude: str = "", limit: int = 10) -> List[dict]:
    """The last letters (newest first) with how they did, and what each one was: who to whom, kind, form, how it opened,
    its first and last lines, the feelings it moved through, Kon's line. The writer varies from them and the critic
    sends back a letter a viewer would find the same as one of them (YouTube reviews the channel as a whole: "content
    that looks like it's made with a template, or that may feel repetitive to viewers after watching several videos in
    a row" is not monetized, support.google.com/youtube/answer/1311392; owner, 12 Dec)."""
    try:
        rows = sf.query("SELECT External_Id__c, Script_JSON__c, Performance_Index__c, YouTube_Views__c, YouTube_Likes__c, "
                        "YouTube_Comments__c, YouTube_Shares__c, YouTube_Avg_View_Pct__c, Status__c FROM Anime_Content__c "
                        "WHERE Format__c = 'Letter' "
                        "AND Status__c IN ('Rendered','Approved','Publishing','Published') "
                        f"ORDER BY CreatedDate DESC LIMIT {int(limit) + 1}") or []
    except Exception as exc:
        log(f"recent letters unavailable ({type(exc).__name__}); writing without them")
        return []
    out = []
    for r in rows:
        if r.get("External_Id__c") == exclude:
            continue
        try:
            s = json.loads(r.get("Script_JSON__c") or "{}")
        except ValueError:
            continue
        lines = [l for l in (s.get("lines") or []) if isinstance(l, dict)]
        out.append({"from": s.get("from"), "to": s.get("to"), "title": s.get("title"), "form": s.get("form"),
                    "layout": s.get("layout"), "kind": s.get("kind"), "anime": s.get("anime"), "status": r.get("Status__c"),
                    "opening": s.get("opening") or "", "first_line": (lines[0].get("text") if lines else "") or "",
                    "last_line": (lines[-1].get("text") if lines else "") or "",
                    "feelings": [str(l.get("emotion") or "")[:60] for l in lines][:6], "kon": s.get("kon") or "",
                    "results": {k: r.get(f) for k, f in (("performance_index", "Performance_Index__c"),
                                                         ("yt_views", "YouTube_Views__c"), ("yt_likes", "YouTube_Likes__c"),
                                                         ("yt_comments", "YouTube_Comments__c"), ("yt_shares", "YouTube_Shares__c"),
                                                         ("yt_avg_view_pct", "YouTube_Avg_View_Pct__c"))
                                if r.get(f) is not None}})
    return out[:limit]


from video.letters.spec import MAX_WORDS  # noqa: E402


def spec_words(letter: dict) -> int:
    from video.letters.spec import spoken_words

    return spoken_words(letter)


class LetterReviewError(RuntimeError):
    def __init__(self, message: str, report: dict):
        super().__init__(message)
        self.report = report


def critic_facts_ok(feedback: dict) -> bool:
    """A fact problem blocks only when the critic quotes words the facts do not hold ("unsupported") and calls it
    invented; a stretch, a feeling or an interpretation is a note. (13 Dec: Copilot fix #15 also blocked every fact
    note whose wording lacked "supports this", and the live critic writes "TADS-002 supports ...": 14 Reels failed with
    "no critic-confirmed factual version". Dry run 12 Dec: four true letters were refused the same way.)"""
    raw_problems = feedback.get("problems")
    if not isinstance(raw_problems, list):
        return False   # no problems list: the facts were not checked
    flagged = [p for p in raw_problems if isinstance(p, dict) and p.get("kind") == "fact"]
    says_wrong = ("not supported", "does not support", "doesn't support", "unsupported", "not hold", "does not match",
                  "contradict", "invented")

    def blocks(p: dict) -> bool:
        if str(p.get("severity") or "invented").strip().lower() == "stretch":
            return False
        if str(p.get("claim_type") or "fact").strip().lower() in ("feeling", "interpretation"):
            return False
        quoted = " ".join(str(p.get("unsupported") or "").split())
        return bool(quoted) or any(t in str(p.get("issue") or "").lower() for t in says_wrong)

    blocking = [p for p in flagged if blocks(p)]
    if blocking:
        return False
    if flagged:
        return True
    return feedback.get("facts_ok") is True


def write_letter(sf, request: dict, fact_ids: List[str], avoid: List[str], research=None) -> tuple:
    """(letter, critic review, calls). The writer writes, the critic reads, the writer revises up to MAX_REVISIONS.

    research(from, to) -> {"file", "facts"} or None (pipeline.characters): after the first draft names the pair, the
    two characters are researched and the writer rewrites the draft in their real voice before the critic reads it
    (owner, 12 Dec: "do a proper research ... to get the essence of that anime or its character")."""
    from video.letters.catalog import offered
    from video.letters.spec import LetterError, normalise

    request = dict(request)
    calls = 0
    writer_attempts = 0
    critic_attempts = 0
    history = []
    previous, notes = None, None
    best = None
    researched = research is None
    limit = MAX_REVISIONS + 1   # one more when the draft is rewritten with the character file
    attempt = -1
    while attempt + 1 < limit:
        attempt += 1
        payload = dict(request, task="write" if previous is None else "revise")
        if previous is not None:
            payload.update(previous=previous, notes=notes)
        try:
            text = studio(sf, payload)
        except (OSError, RuntimeError) as exc:   # TimeoutError is an OSError (Actions, 12 Dec: a revise call hung 600 s)
            if attempt == 0:
                raise
            log(f"the writer did not answer revision {attempt} ({type(exc).__name__}: {str(exc)[:120]}); "
                "stopping with the letters already written")
            break
        calls += 1
        writer_attempts += 1
        try:
            letter, repairs = normalise(text, fact_ids, avoid)
        except LetterError as exc:
            log(f"letter {attempt + 1} cannot be used: {exc} (reply began: {' '.join(str(text).split())[:160]!r})")
            previous, notes = text[:6000], {"pass": False, "problems": [{"line": 0, "kind": "format", "issue": str(exc),
                                                                         "fix": "return the whole letter again, fixed"}]}
            continue
        for r in repairs:
            log(f"repaired: {r}")
        if not researched:
            researched = "tried"
            found = None
            try:
                found = research(letter["from"], letter["to"])
            except Exception as exc:
                log(f"character research unavailable ({type(exc).__name__}: {str(exc)[:120]}); writing from the episode facts")
            if found and found.get("pictures"):
                request["pictures"] = found["pictures"]   # the shelf now holds the two characters' own pictures too
            if found and found.get("facts"):
                researched = True
                request["facts"] = list(request.get("facts") or []) + found["facts"]
                request["character_file"] = found["file"]
                fact_ids.extend(f["id"] for f in found["facts"])
                previous, notes = letter, {"pass": False, "problems": [{
                    "line": 0, "kind": "craft",
                    "issue": f"the character file on {letter['from']} and {letter['to']} is now in the request "
                             f"(character_file; its points are facts CHR-n): who they really are",
                    "fix": "rewrite the letter in their real voice: how they speak, what they carry, what they would "
                           "never say aloud, what the two of them share. Cite the CHR facts you use. Keep it 30-45 s."}]}
                log(f"rewriting the draft with the character file ({len(found['facts'])} quoted points)")
                limit += 1
                continue
        try:
            review_text = studio(sf, {"task": "review", "anime": request["anime"], "facts": request["facts"],
                                      "episode": request.get("episode"), "context": request.get("context"),
                                      "recent": request.get("recent"), "letter": letter,
                                      "forms": offered(), "character_file": request.get("character_file")})
        except (OSError, RuntimeError) as exc:
            if best is None:
                raise
            log(f"the critic did not answer ({type(exc).__name__}); stopping with the letters already reviewed")
            break
        calls += 1
        critic_attempts += 1
        from video.letters.spec import parse

        try:
            feedback = parse(review_text)
        except LetterError:
            feedback = {"pass": False, "facts_ok": False, "score": 0,
                        "notes": "the critic's reply was unreadable"}
        score = _num(feedback.get("score"))
        facts_ok = critic_facts_ok(feedback)
        words = spec_words(letter)
        raw_problems = feedback.get("problems")
        revision_problems = list(raw_problems) if isinstance(raw_problems, list) else []
        # owner, 13 Dec: no word limit, only pace: a long letter is read faster (voice.MAX_PACE); the critic judges
        # whether it drags
        passed = facts_ok and feedback.get("pass") is True
        history.append({"attempt": critic_attempts, "writer_attempt": writer_attempts, "spoken_words": words,
                        "facts_ok": facts_ok, "pass": passed, "feedback": feedback, "raw": review_text})
        review = dict(feedback, facts_ok=facts_ok, **{"pass": passed}, critic_feedback=feedback,
                      attempts={"writer": writer_attempts, "critic": critic_attempts,
                                "revisions": max(0, writer_attempts - 1)},
                      history=list(history))
        if revision_problems != (raw_problems if isinstance(raw_problems, list) else []):
            review["revision_notes"] = revision_problems
        log(f"letter {attempt + 1}: {letter['form']}/{letter['layout']} '{letter['title']}' - critic {score} "
            f"facts_ok={facts_ok} pass={passed} words={words}")
        for prob in revision_problems[:6]:
            if isinstance(prob, dict):
                log(f"  critic, line {prob.get('line')} ({prob.get('kind')}): {str(prob.get('issue'))[:200]}")
        # the letter used when none passes: the best-scored fact-checked one (length is not judged, only pace)
        if facts_ok and (best is None or score > _num(best[1].get("score"))):
            best = (letter, review)
        if passed:
            return letter, review, calls
        previous = letter
        notes = dict(review, problems=revision_problems)
    if best is not None:
        report = dict(best[1], attempts={"writer": writer_attempts, "critic": critic_attempts,
                                         "revisions": max(0, writer_attempts - 1)}, history=history)
        log(f"no letter passed outright; using the best fact-checked version ({spec_words(best[0])} words; the gate decides)")
        return best[0], report, calls
    trimmed = drop_invented_lines(previous, notes)
    if trimmed is not None:
        log(f"no letter came back clean; the critic's invented lines were cut ({len(previous['lines']) - len(trimmed['lines'])}),"
            f" {len(trimmed['lines'])} lines kept (the gate decides)")
        report = dict(notes or {}, facts_ok=True, **{"pass": False},
                      notes=str((notes or {}).get("notes") or "") + " | lines cut for invented facts",
                      attempts={"writer": writer_attempts, "critic": critic_attempts,
                                "revisions": max(0, writer_attempts - 1)}, history=history)
        return trimmed, report, calls
    last = history[-1] if history else {}
    reason = ("no critic-confirmed factual version after revisions" if not last.get("facts_ok") else
              "the critic did not approve any revised version")
    report = {"pass": False, "facts_ok": bool(last.get("facts_ok")),
              "attempts": {"writer": writer_attempts, "critic": critic_attempts,
                           "revisions": max(0, writer_attempts - 1)},
              "history": history, "critic_feedback": last.get("feedback"), "gate_reason": reason}
    raise LetterReviewError(reason, report)


def drop_invented_lines(letter, review) -> Optional[dict]:
    """The last letter without the lines the critic found invented: the critic decides, the code only cuts. None when
    a problem is outside the lines (title, caption) or fewer than 3 lines, or no cited fact, would be left."""
    if not isinstance(letter, dict) or not isinstance(review, dict) or not letter.get("lines"):
        return None
    lines = letter["lines"]
    blocking = [p for p in (review.get("problems") or []) if isinstance(p, dict) and p.get("kind") == "fact"
                and str(p.get("unsupported") or "").strip() and str(p.get("severity") or "invented").lower() != "stretch"]
    if not blocking:
        return None
    cut = set()
    for p in blocking:
        quote = " ".join(str(p["unsupported"]).split()).casefold()[:60]
        hit = [i for i, l in enumerate(lines) if quote and quote in " ".join(str(l.get("text") or "").split()).casefold()]
        if not hit:
            try:
                k = int(p.get("line"))
            except (TypeError, ValueError):
                return None
            if not 1 <= k <= len(lines):
                return None   # the title, caption or another field: cutting lines cannot fix it
            hit = [k - 1]
        cut.update(hit)
    kept = [l for i, l in enumerate(lines) if i not in cut]
    if len(kept) < 3 or not any(l.get("fact_ids") for l in kept):
        return None
    return dict(letter, lines=kept)


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


# ------------------------------------------------------------------ the finished Reel, looked at
LOOK_PROMPT = """You are the last pair of eyes on an Instagram Reel before it is posted: "{title}", a letter {who} never sent,
read aloud while the words appear over stills from {anime}. Below: frames from the finished video, in order, each
labelled with the line being read and the moment the writer wanted the picture to show.
Kon, the channel's masked fox courier with a lantern, may appear: his presence is not itself a problem, but he must not
overlap the letter text, obscure a character's face, or cover another important part of the picture.
Judge only what a viewer would notice:
- Is every word readable (size, contrast) and is no text over a face?
- Does each picture show the right character for its line? That matters most. The exact moment is a wish: another
  moment of the right character is fine; a different character, an empty scene for a line about someone, or a moment
  that contradicts the line is a problem.
- No other creator's watermark, logo, title card or burned-in subtitles, and no awkward crop (a face cut in half, the
  subject out of frame)?
- Does anything look broken (overlapping elements, empty boxes, text cut off, doubled or ghosted imagery that stays)?
  A soft crossfade between two pictures is the normal transition between lines, not a fault.
Also say when a picture is not a drawn still from the anime at all: a real photo, the live-action version, cosplay,
a figure, or another creator's art (kind "not_anime"), or carries a watermark, logo or title card (kind "branded").
Return ONLY JSON: {{"score": 0-10, "problems": [{{"frame": n, "kind": "not_anime"|"branded"|"wrong_character"|"text"|"other", "issue": str}}], "ok": bool}}
Frames:
{frames}"""


FADE = .5         # a picture change fades over 0.5 s (video/letters/engine.js draw)
NEXT_LEAD = .25   # and starts 0.25 s before the next line's first word (forms.js cutsFor)
CUT_LEAD = .12    # a mid-line cut starts 0.12 s before its word


def look_moment(cfg_lines: List[dict], i: int, take: float) -> float:
    """When to grab line i's frame: just after the line is written (mid-line it looks "cut off"), never inside a picture
    fade (13 Dec: at 1.25x pace the next line's fade had begun 0.35 s after a line ended, and the check failed Reels for
    "doubled / ghosted imagery" that no viewer sees as a fault), and before Kon walks in."""
    words = cfg_lines[i]["words"]
    want = words[-1]["e"] + .35
    cuts = [words[c["at"]]["s"] - CUT_LEAD for c in cfg_lines[i].get("cuts") or [] if 0 <= int(c.get("at", -1)) < len(words)]
    settled = max([words[0]["s"] - NEXT_LEAD] + cuts) + FADE + .05          # this line's last picture has faded in
    nxt = cfg_lines[i + 1]["words"][0]["s"] - NEXT_LEAD - .05 if i + 1 < len(cfg_lines) and cfg_lines[i + 1].get("words") else None
    t = min(want, nxt) if nxt is not None else want
    t = max(t, settled, words[-1]["e"] + .1)   # the whole line is on screen (13 Dec: "cut off mid-word" when lines ran close)
    return max(min(t, take - 2.3), 0.0)


def look(video: str, letter: dict, config: dict, anime: str, gemini) -> Optional[dict]:
    """Gemini looks at the finished frames. None when it is not available (never blocks: the gate reads the score)."""
    if gemini is None:
        return None
    import subprocess
    from io import BytesIO

    from PIL import Image

    from video.visual_qa import jpeg_part

    moments, labels = [], []
    cfg_lines = config["lines"]
    for i, (line, cfg_line) in enumerate(zip(letter["lines"], cfg_lines)):
        moments.append(look_moment(cfg_lines, i, config["take"]))
        ends_on = line["cuts"][-1]["who"] if line.get("cuts") else (line.get("character") or "")
        labels.append(f"{len(moments)}: line \"{line['text'][:80]}\" - should show: {ends_on} "
                      f"{'' if line.get('cuts') else line.get('moment') or ''}".strip())
    moments.append(config["sign_at"][1] + .2)
    labels.append(f"{len(moments)}: the signed letter")
    parts = []
    try:
        for t in moments:
            png = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1", "-f", "image2pipe",
                                  "-vcodec", "png", "-"], capture_output=True, check=True).stdout
            parts.append(jpeg_part(Image.open(BytesIO(png)), width=540))
    except Exception as exc:
        log(f"could not grab frames to check ({type(exc).__name__})")
        return None
    prompt = LOOK_PROMPT.format(title=letter["title"], who=letter.get("from") or "a character", anime=anime,
                                frames="\n".join(labels))
    result = gemini.json([{"text": prompt}] + parts)
    if not isinstance(result, dict) or "score" not in result:
        log("the visual check is unavailable (Gemini busy); the gate decides on the critic's score")
        return None
    log(f"visual check: {result.get('score')} - " + "; ".join(str(p.get('issue'))[:80] for p in result.get("problems") or [])[:400])
    return result


def remember_bad_pictures(checked: Optional[dict], pictures: List[dict], anime: str, lines: Optional[List[dict]] = None) -> int:
    """A picture the visual check calls not-anime (photo, live action, cosplay) or branded goes on the shared reject
    list (assets/rejected_pictures, committed by reel.yml), so no later Reel picks it. Frame n = what line n ends on
    (its last cut, else its own picture), the moment look() takes it."""
    from video.reject_list import shared

    n = 0
    for p in (checked or {}).get("problems") or []:
        kind = str(p.get("kind") or "")
        if kind not in ("not_anime", "branded"):
            continue
        try:
            line = (lines or [])[int(p.get("frame")) - 1] if lines else None
            idx = (line["cuts"][-1]["pic"] if line and line.get("cuts") else line.get("pic", 0)) if line else int(p.get("frame")) - 1
            pic = pictures[idx]
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        reason = ("not an anime still (photo / live action / cosplay)" if kind == "not_anime" else "watermark / logo / title card")
        if pic and pic.get("path") and shared().add(pic["path"], reason=f"{reason}: {str(p.get('issue'))[:60]}", anime=anime):
            n += 1
    if n:
        log(f"{n} picture(s) the visual check caught are never used again")
    return n


SERIOUS_VISUAL = ("not_anime", "branded", "wrong_character")
MIN_VISUAL_SCORE = 5


def visual_gate(checked: Optional[dict]) -> dict:
    if not isinstance(checked, dict):
        return {"passed": False, "reason": "visual check unavailable", "problems": []}
    raw_problems = checked.get("problems")
    problems = [p for p in raw_problems if isinstance(p, dict)] if isinstance(raw_problems, list) else []
    score = checked.get("score")
    valid_score = isinstance(score, (int, float)) and not isinstance(score, bool) and 0 <= score <= 10
    valid = valid_score and isinstance(raw_problems, list) and all(isinstance(p, dict) for p in raw_problems)
    # Only what a viewer would call wrong holds a Reel: not anime, another creator's mark, the wrong person, or a score
    # under 5. Every check lists small notes (13 Dec: a held Reel for "the deletion popup overlays the text", which is
    # the voicemail form's own ending); those stay in QA_Issues for the agents to learn from.
    serious = [p for p in problems if str(p.get("kind") or "") in SERIOUS_VISUAL]
    passed = valid and not serious and score >= MIN_VISUAL_SCORE
    reason = "" if passed else ("; ".join(str(p.get("issue") or p.get("kind") or "visual issue") for p in serious)
                                or (f"visual score {score}" if valid else "visual check returned no valid result"))
    return {"passed": passed, "score": score, "reason": reason, "problems": problems}


def shot_report(shots: List[dict], pictures: List[dict], letter: dict, facts: List[dict]) -> List[dict]:
    from video.picture_catalogue import source_for

    facts_by_id = {str(f.get("id")): f for f in facts if f.get("id")}
    out = []
    for i, shot in enumerate(shots):
        line_no = int(shot.get("line", -1))
        line = (letter.get("lines") or [])[line_no] if 0 <= line_no < len(letter.get("lines") or []) else {}
        picture = pictures[i] if i < len(pictures) else {}
        cited = []
        for fact_id in line.get("fact_ids") or []:
            fact = facts_by_id.get(str(fact_id))
            if fact:
                cited.append({k: fact.get(k) for k in ("id", "title", "source_type", "source_url", "verified")})
        out.append({"shot": i + 1, "line": line_no + 1, "word": shot.get("word"), "who": shot.get("who"),
                    "picture": picture.get("path"), "picture_source": source_for(picture.get("path")),
                    "verified_facts": cited})
    return out


def hold_text(text: str) -> str:
    """Hold_Reason__c is Text(255): a longer reason failed the whole Reel with HTTP 400 (13 Dec, 3 Reels)."""
    text = " ".join(str(text).split())
    return text if len(text) <= 255 else text[:252].rstrip() + "..."


def quality_gates(review: dict, checked: Optional[dict]) -> dict:
    # the critic's craft score goes to the Salesforce gate (gate_decision), as before; here only the facts hold a Reel
    critic_passed = review.get("facts_ok") is True
    visual = visual_gate(checked)
    critic_reason = "" if critic_passed else (
        "critic did not confirm all facts")
    return {"passed": critic_passed and visual["passed"],
            "critic": {"passed": critic_passed, "facts_ok": review.get("facts_ok") is True,
                       "reason": critic_reason, "attempts": review.get("attempts") or {}},
            "visual": visual}


# ------------------------------------------------------------------ music
def library_music(mood: str, seed: str, cache: Path, recent: List[str]):
    from video.audio_library import pick_music

    from video.audio_library import load_index, music_candidates

    lib = MOOD_TO_LIBRARY.get(mood, mood if mood in LIBRARY_MOODS else "bittersweet")
    index = load_index()
    for m in [lib] + NEAR_MOODS.get(lib, []):   # a fresh track of a near feeling beats a track heard last week
        if music_candidates("Letter", m, recent, index):
            if m != lib:
                log(f"music: every {lib} track was used lately; a {m} one instead")
            return pick_music("Letter", m, seed, cache, recent, index=index)
    return pick_music("Letter", lib, seed, cache, recent, index=index)


NARRATOR_KEY = "narrator_voice"


def narrators(sf) -> Dict[str, str]:
    """The channel's two narrators, {"male": voice id, "female": voice id}: a man's letter is read by the male narrator,
    a woman's by the female one (owner, 12 Dec). Each is chosen once by the Letter Writer and kept."""
    from pipeline.growth import _get

    kept = _get(sf, NARRATOR_KEY) or {}
    return {g: str(kept[g]) for g in ("male", "female") if isinstance(kept, dict) and kept.get(g)}


def keep_narrator(sf, gender: str, voice_id: str) -> None:
    from pipeline.growth import _put

    if gender not in ("male", "female"):
        return
    try:
        kept = dict(narrators(sf), **{gender: voice_id})
        _put(sf, NARRATOR_KEY, kept)
        log(f"the {gender} narrator is {voice_id} from now on")
    except Exception as exc:
        log(f"could not keep the {gender} narrator ({type(exc).__name__})")


def instagram_song(letter: dict, sf, cid: str) -> Optional[dict]:
    """The writer's songs, then the scout's other songs of the letter's mood, by exact name in Instagram's licensed
    catalogue (GitHub Actions only, rule 3). Never the trending list (owner, 12 Dec). None = the free-music cut."""
    if not os.environ.get("GITHUB_ACTIONS"):
        log("not on GitHub Actions: no Instagram calls from here; the free-music cut is used")
        return None
    try:
        from integrations.instagram import client_from_env
        from pipeline.songs import licensed, stored

        mood = letter.get("music_mood")
        more = [s for s in stored(sf).get("songs") or [] if not mood or mood in (s.get("moods") or [])]
        hit = licensed(client_from_env(), letter.get("songs") or [], more)
        return dict(hit, **SONG_VOLUME) if hit else None
    except Exception as exc:
        log(f"song search unavailable ({type(exc).__name__}: {str(exc)[:120]})")
        return None


# ------------------------------------------------------------------ the run
def generate(args, sf) -> int:
    from pipeline.github_release import ReleaseStore
    from pipeline.llm import AgentforceLLM, ChainLLM, LLM
    from pipeline.planner import named_fact_ids, plan_reel
    from pipeline.run_reel import (OUTPUT, QUEUE_SLOT, SpacingHold, TrialNotAvailable, bank_in_queue, bank_shows,
                                   current_season_pick, ensure_anime, gate_decision, now_iso, post_first_comment,
                                   publish_to_instagram, recent_pictures, recent_usage, run_url, showrunner_directive,
                                   sync_facts, truthy, wait_for_posting_window)
    from pipeline.songs import scout
    from video.letters import spec
    from video.letters.catalog import INTRO, KIND_NOTES, KINDS, offered
    from video.letters.pictures import choose
    from video.letters.render import render_letter
    from video.letters.voice import classic_voices, voice_letter
    from video.visual_qa import Gemini
    from integrations.salesforce import NullSalesforce

    cid, job = args.content_id, args.job_id
    os.environ["REEL_ID"] = job or cid
    from pipeline.live_log import install

    live = install(sf, job)

    def stage(name: str, detail: str = "") -> None:
        sf.job_update(job, Stage__c=name)
        if live:
            live.add("stage", name, detail)

    sf.job_update(job, Status__c="Running", Started_At__c=now_iso(), Run_URL__c=run_url(),
                  GitHub_Run_Id__c=os.environ.get("GITHUB_RUN_ID"), Stage__c="Planning")
    sf.reel_update(cid, Status__c="Generating")
    stage("Planning", "Reading the Showrunner's plan and the verified facts")

    # 1. what this letter is about: the Showrunner's plan, else the newest told episode of an airing show
    directive = showrunner_directive(sf, cid)
    in_bank = bank_shows(sf, exclude=cid) if args.slot == QUEUE_SLOT else []
    anime_hint = directive.get("show") or args.anime or ""
    topic = directive.get("topic") or args.topic or ""
    if not anime_hint and not topic:
        anime_hint = current_season_pick(in_bank) or ""
        if anime_hint:
            log(f"no plan for this slot: the newest told episode of an airing show, {anime_hint}")
    try:
        cloudflare = LLM.from_env()
    except ValueError:
        cloudflare = None
    llm = ChainLLM([None if isinstance(sf, NullSalesforce) else AgentforceLLM(sf), cloudflare])
    recent_ids, recent_anime = recent_usage(sf, exclude=cid)
    wanted = named_fact_ids(" ".join(str(directive.get(k) or "") for k in ("topic", "notes", "fix_notes"))) if directive else set()
    plan = plan_reel(llm, "Letter", anime_hint=anime_hint, topic=topic, recent_ids=recent_ids, recent_anime=recent_anime,
                     slot_seed=cid, avoid_anime=in_bank, wanted_ids=wanted)
    log(f"plan: a letter about {plan.anime} from {len(plan.facts)} verified facts")

    # 2. the letter (agents)
    try:
        songs = scout(sf)
    except Exception as exc:
        log(f"song scout unavailable ({type(exc).__name__}: {str(exc)[:160]}); the writer picks a mood only")
        songs = []
    recent = recent_letters(sf, exclude=cid)
    avoid = spec.recent_frames([{"Script_JSON__c": json.dumps(r)} for r in recent[:1]])
    facts = [{"id": f["id"], "title": f.get("title") or "", "text": f.get("content") or f.get("fact") or f.get("text") or "",
              "characters": f.get("characters") or [], "spoiler": f.get("spoiler_level") or "",
              "source_type": f.get("source_type"), "source_url": f.get("source_url"),
              "verified": f.get("verified")} for f in plan.facts]
    # pictures first (owner, 13 Dec): the show's shelf is stocked before the letter, and the writer pictures each line
    # with a picture we really have, instead of a moment the render then has to hunt for
    from video.letters import shelf as picture_shelf
    from video.reject_list import shared as rejected

    stage("Pictures", "Stocking the show's picture shelf before the letter is written")
    gemini = Gemini.from_env()
    episode_no = plan.episode.get("number") if isinstance(plan.episode, dict) else None
    named = list(dict.fromkeys(c for f in plan.facts for c in (f.get("characters") or []) if c))
    recent_pics = recent_pictures(sf, limit=20, exclude=cid)
    try:
        shelf = picture_shelf.stock(plan.anime, OUTPUT / cid / "shelf", gemini, people=named,
                                    episode=plan.episode if isinstance(plan.episode, dict) else None)
    except Exception as exc:
        log(f"picture shelf unavailable ({type(exc).__name__}: {str(exc)[:160]})")
        shelf = picture_shelf.load(plan.anime)
    bad_pictures = rejected()
    shelf_menu = picture_shelf.menu(shelf, named, episode_no, recent_pics, bad_pictures)
    log(f"picture shelf: {len(shelf.get('pictures') or [])} pictures, {len(shelf_menu)} offered to the writer")
    stage("Writing the letter", f"{plan.anime}: the Letter Writer and the Critic")
    request = {"anime": plan.anime, "plan": {k: directive.get(k) for k in ("topic", "notes", "fix_notes", "hooks", "share_reason") if directive.get(k)},
               "facts": facts, "episode": plan.episode, "context": (plan.context or "")[:3000], "recent": recent,
               "forms": offered(), "kinds": [{"kind": k, "what": KIND_NOTES.get(k, "")} for k in KINDS], "songs": songs[:40], "music_moods": LIBRARY_MOODS,
               "voices": classic_voices(), "narrators": narrators(sf), "pictures": shelf_menu}

    researched: dict = {}

    def research(a: str, b: str):
        from pipeline.characters import research as character_research

        stage("Researching the characters", f"{a} and {b}: fan wiki, AniList, articles")
        found = character_research(sf, plan.anime, a, b, episode_no)
        researched["file"] = (found or {}).get("file") or {}
        researched["facts"] = (found or {}).get("facts") or []
        nonlocal shelf
        try:
            shelf = picture_shelf.stock(plan.anime, OUTPUT / cid / "shelf", gemini, people=[a, b])
            if found is not None:
                found = dict(found, pictures=picture_shelf.menu(shelf, [a, b] + named, episode_no, recent_pics, bad_pictures))
        except Exception as exc:
            log(f"pictures of {a} and {b} unavailable ({type(exc).__name__}: {str(exc)[:120]})")
        return found

    try:
        letter, review, calls = write_letter(sf, request, [f["id"] for f in facts], avoid, research=research)
    except LetterReviewError as exc:
        reason = exc.report.get("gate_reason") or str(exc)
        report = {"format": "Letter", "critic": exc.report,
                  "quality_gates": {"passed": False, "critic": {"passed": False,
                                                               "facts_ok": exc.report.get("facts_ok") is True,
                                                               "attempts": exc.report.get("attempts") or {},
                                                               "reason": reason},
                                    "visual": {"passed": False, "reason": "not rendered; visual check not run"}}}
        sf.reel_update(cid, QA_Issues__c=f"Letter critic gate: {reason}.",
                       Render_Report__c=json.dumps(report, ensure_ascii=False)[:131000])
        raise
    letter["anime"] = plan.anime
    if isinstance(plan.episode, dict) and plan.episode.get("number"):
        letter["episode_no"] = plan.episode["number"]   # the first screen says which episode (owner, 12 Dec)
    log(f"letter: {letter['from']} to {letter['to']} as {spec.frame_of(letter)}, {len(letter['lines'])} lines, "
        f"{spec.spoken_words(letter)} words ({calls} agent calls)")

    # 3. voice, pictures, render
    work = OUTPUT / cid
    work.mkdir(parents=True, exist_ok=True)
    stage("Voicing", "Casting a voice from the writer's brief")
    gender = letter["voice"]["gender"]
    same = narrators(sf).get(gender)
    if same:   # the channel's narrator for this writer's gender: always the same voice
        letter["voice"]["voice_id"] = same
    voice = voice_letter([{"text": l["text"], "say": l["say"], "emotion": l["emotion"]} for l in letter["lines"]],
                         spec.brief_of(letter), INTRO[letter["form"]], work, seed=int(cid[-6:], 36) if cid[-6:].isalnum() else 0,
                         opening=letter.get("opening"), closing=letter.get("closing"))
    log(f"voice: {voice.engine} {voice.voice}" + (f" (after: {' | '.join(voice.notes)})" if voice.notes else ""))
    if voice.engine == "gemini" and not same:
        keep_narrator(sf, gender, voice.voice)
    stage("Pictures", "The pictures the writer chose from the shelf")
    # like a story: each line shows who it is about, and cuts to a person as their name is spoken (owner, 12 Dec)
    from video.letters.pictures import beats

    cast = [letter.get("from"), letter.get("to")] + [c for f in plan.facts for c in (f.get("characters") or [])]
    cast += [c.get("name") for c in (researched.get("file") or {}).get("characters") or []]
    shots = beats(letter, [c for c in cast if c])
    log("pictures: " + " | ".join(f"line {b['line'] + 1}{'@' + str(b['word']) if b['word'] else ''} {b['who']}" for b in shots))
    try:
        pictures, shots = picture_shelf.pick(letter, shots, shelf, work / "pictures", recent_pics, bad_pictures)
        log("pictures from the shelf: " + " | ".join(f"{p['shelf_id']} {p['what'][:50]}" for p in pictures))
    except LookupError as exc:   # the shelf is empty or used up: the old search over every source, once
        log(f"{exc}; searching every source instead")
        pictures = choose(letter, plan.anime, work / "pictures", gemini, recent_pics,
                          extra_records=plan.extra_records, shots=shots)
    for line in letter["lines"]:
        line["cuts"] = []
    for k, b in enumerate(shots):
        line = letter["lines"][b["line"]]
        if b["word"] == 0:
            line["pic"], line["character"] = k, b["who"]
        else:
            line["cuts"].append({"pic": k, "at": b["word"], "who": b["who"]})
    try:   # one official clip under the first screen (owner, 12 Dec); none found -> the still stays
        from video.letters.hook import find as find_hook

        letter["hook_frames"] = find_hook(plan.anime, plan.anilist_id, [letter.get("from") or "", letter.get("to") or ""],
                                          work / "hook")
    except Exception as exc:
        log(f"hook clip unavailable ({type(exc).__name__}: {str(exc)[:120]})")
        letter["hook_frames"] = []
    stage("Rendering", f"{spec.frame_of(letter)} with Kon's ending")
    from pipeline.run_reel import recent_music

    music = library_music(letter["music_mood"], cid, work / "music", recent_music(sf))
    seed = sum(map(ord, cid)) % 997
    result = render_letter(letter, pictures, voice, work / "render", music=Path(music.path) if music else None,
                           seed=seed, avoid=avoid)
    letter["layout"] = result["config"]["layout"]
    checked = look(result["video"], letter, result["config"], plan.anime, gemini)
    remember_bad_pictures(checked, pictures, plan.anime, letter["lines"])

    # 4. caption, song, upload
    caption = spec.caption_text(letter)
    if music and music.license.upper().startswith("CC BY"):
        caption = f"{caption}\n\nMusic: {music.credit()}"[:2200]
    song = instagram_song(letter, sf, cid)
    stage("Uploading preview")
    urls: Dict[str, str] = {}
    store = ReleaseStore.from_env()
    if store:
        try:
            assets = {f"{cid}.mp4": Path(result["video"]), f"{cid}.jpg": Path(result["cover"])}
            if song:
                assets[f"{cid}-voice.mp4"] = Path(result["voice_cut"])
            from pipeline.growth import story_teaser_cut

            teaser = work / "story.mp4"
            if story_teaser_cut(result["video"], str(teaser)):
                assets[f"{cid}-story.mp4"] = teaser
            urls = store.upload(assets)
            store.prune()
        except Exception as exc:
            log(f"warning: preview upload failed ({type(exc).__name__}: {str(exc)[:160]})")
    if song and not urls.get(f"{cid}-voice.mp4"):
        song = None   # Instagram needs the voice cut at a public URL to lay its track under

    # 5. record it in Salesforce
    used_ids = sorted({i for l in letter["lines"] for i in l["fact_ids"]})
    linked = ensure_anime(sf, plan.anime, plan.anilist_id)
    sync_facts(sf, [f for f in plan.facts if f["id"] in used_ids], plan.anilist_id if linked else None)
    letter["picture_hashes"] = [p["hash"] for p in pictures if p.get("hash")]
    letter["voice_engine"] = f"{voice.engine}:{voice.voice}"
    planned_yt = directive.get("youtube") if isinstance(directive.get("youtube"), dict) else {}
    letter["youtube"] = dict(planned_yt, **youtube_meta(letter)) or None
    gates = quality_gates(review, checked)
    gate_issues = []
    if not gates["critic"]["passed"]:
        gate_issues.append(gates["critic"]["reason"])
    if not gates["visual"]["passed"]:
        gate_issues.append("visual check: " + gates["visual"]["reason"])
    if getattr(voice, "weak", ""):
        gate_issues.append(voice.weak)   # usable but unclear narration: the owner listens before it posts
    report = {"format": "Letter", "frame": spec.frame_of(letter), "duration": result["duration"], "voice": letter["voice_engine"],
              "voice_notes": voice.notes, "critic": review, "visual_check": checked, "songs_wanted": letter["songs"],
              "quality_gates": gates, "shots": shot_report(shots, pictures, letter, facts + researched.get("facts", [])),
              "music": music.credit() if music else None, "pictures": [{k: p.get(k) for k in ("path", "size", "focus")} for p in pictures],
              "urls": {"video": urls.get(f"{cid}.mp4"), "cover": urls.get(f"{cid}.jpg"), "voice": urls.get(f"{cid}-voice.mp4")},
              "trending_audio": dict(song, video_url=urls.get(f"{cid}-voice.mp4")) if song else None}
    hook = letter["lines"][0]["text"]
    fields = {
        "Name": letter["title"][:80], "Topic__c": letter["title"][:255], "Hook__c": hook[:250], "Format__c": "Letter",
        "Script_JSON__c": json.dumps(letter, ensure_ascii=False)[:131000], "Caption__c": caption[:5000],
        "Hashtags__c": " ".join(letter["hashtags"])[:255], "Knowledge_Ids__c": ",".join(used_ids)[:255],
        "Cover_URL__c": urls.get(f"{cid}.jpg"), "Video_URL__c": urls.get(f"{cid}.mp4"),
        "Duration_Seconds__c": result["duration"], "Status__c": "Rendered", "Error_Message__c": None,
        "Script_Source__c": "Agentforce", "Music_Choice__c": (music.credit() if music else None),
        "Quality_Score__c": _num(review.get("score")) or None,
        "Edit_Score__c": _num(checked.get("score")) if checked else None,
        "QA_Issues__c": "; ".join(gate_issues)[:1000] or None,
        "Hold_Reason__c": hold_text("Quality gates: " + "; ".join(gate_issues)) if gate_issues else None,
        "Render_Report__c": json.dumps(report, ensure_ascii=False)[:131000],
        "Features__c": json.dumps({"form": letter["form"], "layout": letter["layout"], "kind": letter["kind"],
                                   "voice": voice.engine, "song": bool(song), "lines": len(letter["lines"])})[:255],
    }
    if linked:
        fields["Anime__r"] = {"AniList_Id__c": plan.anilist_id}

    # 6. approval, the gate, the bank or publishing (same rules as every Reel)
    if not truthy(args.auto_approve):
        fields["Approval_Status__c"] = "Pending"
        if gate_issues:
            fields["Hold_Reason__c"] = hold_text("Quality gates: " + "; ".join(gate_issues))
        sf.reel_update(cid, **fields)
        sf.job_update(job, Status__c="Succeeded", Stage__c="Waiting for approval", Completed_At__c=now_iso())
        log("rendered; waiting for approval")
        return 0
    if not gates["passed"] or getattr(voice, "weak", ""):
        reason = hold_text("Quality gates: " + "; ".join(gate_issues))
        fields["Approval_Status__c"] = "Pending"
        fields["Hold_Reason__c"] = reason
        sf.reel_update(cid, **fields)
        sf.job_update(job, Status__c="Succeeded", Stage__c="Held: letter quality gates", Completed_At__c=now_iso())
        log(reason)
        return 0
    fields["Approval_Status__c"] = "Auto-Approved"
    if truthy(args.dry_run):
        fields["Error_Message__c"] = "Dry run: rendered, not posted."
    sf.reel_update(cid, **fields)
    hold, trial = gate_decision(sf, cid)
    if hold:
        sf.job_update(job, Status__c="Succeeded", Stage__c="Held for review by the quality gate", Completed_At__c=now_iso())
        log("held by the quality gate (the Showrunner takes it from here)")
        return 0
    if args.slot == QUEUE_SLOT:
        return bank_in_queue(sf, cid, job)
    if truthy(args.dry_run):
        sf.job_update(job, Status__c="Succeeded", Stage__c="Dry run complete", Completed_At__c=now_iso())
        return 0
    try:
        wait_for_posting_window(sf)
    except SpacingHold as exc:
        reason = f"Posting limit: {exc}. Posts automatically when the window opens."
        sf.reel_update(cid, Status__c="Rendered", Approval_Status__c="Pending", Hold_Reason__c=reason)
        sf.job_update(job, Status__c="Succeeded", Stage__c="Waiting: post spacing", Completed_At__c=now_iso())
        log(reason)
        return 0
    stage("Publishing to Instagram" + (" as a Trial Reel" if trial else ""))
    sf.reel_update(cid, Status__c="Publishing")
    args_pub = dict(cover_url=urls.get(f"{cid}.jpg"), audio=song, audio_video_url=urls.get(f"{cid}-voice.mp4"))
    try:
        media_id, permalink, audio_used = publish_to_instagram(Path(result["video"]), caption, result["thumb_offset_ms"],
                                                               urls.get(f"{cid}.mp4"), trial=trial, **args_pub)
    except TrialNotAvailable as exc:
        log(f"Trial Reels not available ({exc}); posting as a normal Reel")
        sf.reel_update(cid, Publish_As_Trial__c=False)
        media_id, permalink, audio_used = publish_to_instagram(Path(result["video"]), caption, result["thumb_offset_ms"],
                                                               urls.get(f"{cid}.mp4"), trial=False, **args_pub)
    sf.record_post(cid, media_id, permalink, trial=trial)
    sf.reel_update(cid, Status__c="Published", **({"Music_Choice__c": (f"Instagram: {song.get('title')} - {song.get('artist')} "
                                                                       f"[{song['audio_id']}]")[:255]} if audio_used else {}))
    from pipeline.growth import first_comment, post_story_teaser

    post_first_comment(media_id, first_comment(letter, "Letter"))
    post_story_teaser(urls.get(f"{cid}-story.mp4"))
    from integrations.facebook import cross_post_reel

    cross_post_reel(urls.get(f"{cid}.mp4"), caption)
    from integrations.youtube import set_thumbnail, upload_short

    video_id = upload_short(Path(result["video"]), caption, plan.anime, youtube=letter.get("youtube"))
    sf.record_youtube(cid, video_id)
    if video_id:
        from pipeline.youtube_covers import mark as mark_cover

        log(f"YouTube cover {mark_cover(sf, cid, set_thumbnail(video_id, Path(result['cover'])))}")
    sf.job_update(job, Status__c="Succeeded", Stage__c="Published", Completed_At__c=now_iso())
    log(f"published: {permalink}")
    return 0
