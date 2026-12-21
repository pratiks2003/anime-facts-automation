# Unsent (was Senpai Secrets): end-to-end system process (living document)

> **What this is:** how one Reel is made today, step by step, who decides each step (an agent or code), and what is
> known to be weak. Every session that changes the system updates the step it touched AND adds a line to the
> Change log at the bottom. Read after CLAUDE.md, before SESSION_HANDOFF.md.
> First written 11 Dec 2026 from a full code scan (scripts, pictures/edits, voice, agents, mascot).

## 0. Owner direction (11 Dec 2026, do not re-argue)
- **The Agentforce agents do the smart work. The GitHub pipeline only does the manual work** (fetch, cut, render,
  encode, upload). Any decision still made by Python code or by Gemini inside Python is a gap to move to the agents.
- Wanted: the most detailed, well-told scripts; the best pictures plus small edits; a mascot whose face matches the
  feeling of each line and does NOT look like a sticker; no voice-over breaks; agents that know the whole arsenal and
  can command all of it.
- Standing: hands-off rules, posting limit 6/24 h + 90 min gap, legal video sources only (CLAUDE.md).

**Legend:** `[AGENT]` decided by an Agentforce agent or prompt template. `[CODE]` decided by Python/Apex logic.
`[GEMINI-PY]` decided by a Gemini call inside the Python pipeline (smart work outside Salesforce = migration gap).

---

## 0b. Since 12 Dec 2026: Unsent (@unsent.anime), letter Reels
Every Reel slot except Carousel now runs `pipeline/letter_reel.py` (run_reel.generate dispatches to it). Sections 2.3-2.7
below describe the old fact Reels and stay only until the old code is removed.
1. Direction `[AGENT]`: the Showrunner's directive (show, topic, notes, hooks); else the current-season pick `[CODE]`.
2. Facts `[CODE]`: `plan_reel(..., "Letter")` gathers verified facts with ids.
3. Songs `[AGENT]`: `pipeline/songs.py` searches the web (Tavily/Exa) for songs used in anime edits (anime and normal
   songs); template Insta_Song_Scout keeps only titles found in the cited pages; stored in playbook `edit_songs`, refreshed after 6 days.
4. Letter `[AGENT]`: LetterStudioResource (`/insta/studio/letter`). Insta_Letter_Writer writes (form, layout, lines with
   fact ids, emotion notes, voice brief, signature, caption); Insta_Letter_Critic checks facts strictly (a fact problem
   blocks only when it quotes "invented" words; "stretch" is a note) and craft; up to 3 revisions. The writer and critic
   count 55-85 spoken words including the narrator; context may clarify but cannot prove a claim, and the critic must
   request cited context when a line assumes why someone is absent. `video/letters/spec.py` checks the shape (lengths,
   fact ids, allowed voice tags, frame not the same as the newest letter).
4b. Characters `[CODE]+[AGENT]` (since 12 Dec): the first draft names who writes to whom; `pipeline/characters.py`
   gathers both characters' fan-wiki pages (Personality, Relationships, History, Quotes...; manga sections skipped),
   AniList descriptions (spoiler blocks cut) and one web search; Insta_Character_Researcher (GPT-5.4) writes the
   character file (voice, core, unsaid, quotes, shared moments), every point quoted from a page and nothing past the
   Reel's episode; the code drops points whose quote is not on the page; they become facts CHR-n. The writer rewrites
   the draft in their real voice, then the critic (Claude) reviews against the file. Files cached in
   `knowledge/characters/` for 30 days, reused only for the same or a later episode.
5. Voice `[CODE]`: `video/letters/voice.py`, Gemini TTS with emotion notes (no names/ages/accents in the style, per Google's
   guide); Kokoro locally. One take, every word timed.
6. Pictures `[CODE]` + `[AGENT]`, since 13 Dec PICTURES FIRST: `video/letters/shelf.py`. Each show has a shelf
   (`assets/picture_shelf/<show>.json`: URL, who from the source, Gemini's description) stocked from 4 sources (official
   site, fan wiki incl. each character's gallery, AniList, Shikimori) by the episode desk when an episode airs, and
   topped up at the start of a Reel (named characters; the pair after research). The Letter Writer gets the shelf as
   `pictures` and sets `picture` per line; the render only downloads those. Fallbacks: the line's person's best unused
   picture, then one with nobody named; the old every-source search (`pictures.py`) only if the shelf is empty.
   Originals only, no repeats (fingerprints of recent Reels), never upscaled past 1.6x (a wide still becomes a sharp band). The report records each selected
   shot's picture URL/provider and the cited verified fact sources for that line.
7. Page `[CODE]`: `video/letters/` (engine.js, forms.js, forms_more.js, kon.js): 23 forms x 3 layouts
   (`catalog.py` is what the writer reads), per-form sound (`render.py` foley/sound_events), Kon's ending.
   `python -m video.letters.preview --pics DIR` renders contact sheets of every layout with the page's own checks.
8. Look `[GEMINI-PY]`: Gemini looks at frames of the finished Reel (Edit_Score). A letter is eligible for auto-release
   only when the critic explicitly passes with facts confirmed AND the visual result is valid, `ok=true`, and has no
   problems. Missing or malformed visual checks are held. The report keeps the full critic response and every attempt.
   Then the same gate, bank and publish as before.
   Instagram gets an exact licensed match for a scouted song (Actions only); YouTube/Facebook keep the library music.

## 1. The loop at a glance
```
ReelQueue.heartbeat (Apex, every 10 min)
  ├─ expire / serveSlots (bank Reel -> slot -> Approved -> publish.yml)
  └─ fill (bank < 7) -> new Q-id -> EVENT plan_due -> Planner agent -> bank_reel/submit_plan
                                                                         │
GitHub reel.yml  (pipeline/run_reel.py generate)  <───────────────────────┘
  plan -> facts -> SCRIPT STUDIO (Salesforce templates) -> script gate -> voice -> pictures -> render
  -> visual QA rounds -> cover/mix/encode -> quality gate -> bank (Rendered/Pending/Queue)
Held? -> EVENT reel_held -> Editor agent (remake <= 2 or approve). Failed? -> Ops agent.
Posted -> metrics -> Scoreboard -> Strategist (playbook, schedule, experiments) -> next plans
```

---

## 2. Step by step

### 2.1 Bank and planning
| Step | Who | Where |
|---|---|---|
| Keep 7 Reels in the bank, one per anime, never skip a slot | [CODE] owner's numbers | `ReelQueue.cls` (TARGET, duplicateShow, LATE_HOURS) |
| Slot times, Carousel time | [AGENT] Strategist (playbook `slot_times`) | `Playbook.cls` |
| What the Reel is about: show, topic, format, brief, 3 hooks, share reason, style, edits, prediction | [AGENT] Planner (GPT-6.1 Terra) | `ShowrunnerEvents.cls:37-191`, `ShowrunnerSubmitPlan.cls:94-136` |
| Evidence the Planner sees | scoreboard, playbook, `airing_now` (episode facts, anime-vs-manga, bridges), `fan_talk`, ALREADY COVERED, mission progress, audience voice, libraries | `ShowrunnerEvents.cls:120-154` |
| No plan arrived | [AGENT] Creative Strategist template (fallback), else [CODE] picks a hot topic / current-season / backlog | `run_reel.py:1448-1534` |

### 2.2 Facts
| Step | Who | Where |
|---|---|---|
| Fact pack: RAG over `knowledge/*.jsonl`, drop recently used, cap 14, Wikipedia top-up | [CODE] | `pipeline/planner.py:128-156, 387-484` |
| Episode facts (Wikipedia episode lists, fan wiki, Tavily/Exa recaps), quote-verified | [CODE] episode desk | `pipeline/episodes.py`, `knowledge/season.json` |
| Fan talk | Planner only; never reaches the writer | `episodes.py:353` |

### 2.3 Script (Salesforce "script studio", `ScriptStudio.cls:41-226`)
1. **Script Writer** [AGENT] Claude Sonnet 5.5, `Insta_Script_Writer`: scenes with role, headline, narration,
   `delivery` (how the line is said), `face` (Senpai's expression), shots.
2. **Creative Director** [AGENT] GPT-5.4: scores 9 criteria and usually REWRITES the whole script (up to 3 calls),
   plus up to 2 Writer remakes.
3. **Fact Checker** [AGENT] GPT-5.4: up to 3 repair rounds; then a blank-page rewrite.
4. **Caption Writer** [AGENT] Claude Sonnet 5.5; **Visual Director** [AGENT] GPT-5.4 adds a shot list per line.
5. Python: `normalise` (drops unknown faces), citations, length, `script_gate` (Director revise until >= 8.0 and
   facts pass, 3 tries), ProcessTalk refusal, repeat-topic check (`run_reel.py:848-940, 1616-1722`).
6. Fallback only if the studio throws: `writer.write_script` (Agentforce JSON task, then Cloudflare), then
   `templates.template_script` (no face, no delivery).
- Prompt templates are deployed ONLY with `tools/deploy_prompts.py` (it creates a new version id). A plain deploy
  with an unchanged `versionIdentifier` keeps the OLD text in the org.

### 2.4 Voice (`video/tts.py`)
- Engine chain [CODE]: Gemini TTS (3 keys) -> Qwen -> Pocket -> Chatterbox -> Kokoro. One engine voices the whole Reel
  (no mixed voices). Voice name, gender and default instruction: [AGENT] via style (manifest only).
- Gemini: ONE request, one turn per scene with its `delivery` note (`prepare` :525-552).
- Cut back into scenes with Whisper tiny.en word times (`split_at_scenes` :428-458, `align.py`).
- Each piece trimmed at 4% of its peak, NO fades, joined with fixed gaps 0.18 s / 0.30 s (`_narrate` :1060-1104).
- `check_take`: whole-Reel only (>= 75% words heard, <= 1.35x words).
- Mix (`render.py:93-113`): music ducked (sidechain ratio 10, release 350 ms); SFX NOT ducked; Senpai "psst" + twist
  hit placed AT the twist scene's first word (`render.py:785-798`, `audio_library.py:198-203`); -14 LUFS.

### 2.5 Pictures (`video/render.py:575-869`)
1. AniList character portrait = scene's primary picture [CODE].
2. Picture library [GEMINI-PY]: harvest (official stills, fan wiki episode page, wiki moments, per-subject, show-wide;
   <= 180), Gemini describes each picture once, Gemini text call matches scenes to pictures (`picture_catalogue.py`).
3. `resolve_shots` [CODE]: shots per scene = scene length / `image_interval` (2.6 s); ~3 candidates per shot from
   11 sources in order (`shots.py:232-459`); CLIP inspector + reject list on every picture (`image_check.py`).
4. Ranker [GEMINI-PY]: fit 0-10 per picture, covers/text/wrong character capped, < 4 rejected (`picture_ranker.py`).
5. `no_repeats` [CODE]; render stops if < half the scenes have a picture.
6. Drawing (Cloudflare, then local CPU) only for generic shots, never named characters [CODE].

### 2.6 Edit (`video/cinematic.py`, `camera.py`, `house_style.py`)
- Always on: motivated camera, glitch transition, flash on first shot, beat-snapped cuts, beat punch, shake on key
  words, 2-3 word pop captions, **house art on every fetched picture**, then the grade + vignette.
- Auto-added: impact_text from the plan's hook, spoiler label, Quiz hide/flash/zoom.
- Only when an agent asks [AGENT via style/edits]: zoom_punch, shake, flash, glitch, freeze, impact_text, versus,
  rank_badge, label, tints, letterbox, slow_zoom, hide, whip/zoom/mix transitions, 15 looks, scene_looks.
- Draw order in `finish()`: punch/shake -> **Senpai** -> scene effects -> transition -> watermark -> captions -> CTA.

### 2.6b Built scenes: the Edit Director (`video/edit_director.py`, `video/web_scene.py`, `video/webkit/`) - since 11 Dec
Runs after Visual QA, inside `render.direct_the_edit()`. Agent: prompt template `Insta_Edit_Director` (Claude Sonnet 5.5)
behind Apex REST `insta/studio/edit` (`EditStudioResource.cls`, tasks direct / scene / revise).
1. [CODE] Builds the request: reel (anime, title, format, mood, brief, share_reason, hook), every scene's words with
   scene-relative timings + the Planner's planned effects/emphasis, each scene's pictures with `about` + `focus`
   from the picture library ("unsure" when the checker was not sure who it is), the caption band (+ FOLLOW pill in
   the last scene) and named slots measured from the kit.
2. [AGENT] `direct`: per scene build vs classic (max 4 builds), a scene type per built scene (or "custom"), one
   idea per built scene, Senpai's corner per scene, Senpai's faces at words (`senpai` track). The request carries
   the type catalogue (`House.catalogue()`, fields + limits, no examples).
3. [AGENT] `scene` (parallel): with a type, writes a short brief: `House.use('board', {...})`; the request carries
   only that type + its example. Without one ("custom"), writes HTML/CSS/JS with the House kit (photos, slots, `House.grid`, string, circle,
   stamp, text, camera, punch, shake, flash). Sandboxed: Chromium only, every request outside `http://scene.local/`
   aborted, forbidden APIs refused before the page opens (`web_scene.FORBIDDEN`), no file:// or env.
4. [CODE] Review: the kit measures itself (`House.audit`: caption band, Senpai's corner, faces covered by text/stamps/
   ink/photos, text < 54 px or cut off, > 4 photos, < 40% of the free screen used or < 20% above/below the captions,
   empty first frame; judged at rest, not mid-animation; panels count as filled). When clean, [GEMINI-PY] looks at
   the stills with the words spoken (viewer-visible faults only; text still typing in is not a fault). Notes + text
   screen maps of those moments (`House.map`: 12x20 cells, letters = elements, `=` band, `@` corner) -> [AGENT]
   `revise`, up to 3 rounds. A brief that breaks a limit fails with a message naming the field. Still not clean -> that scene keeps the classic edit ("no mistakes").
5. [CODE] Records clean scenes frame by frame (30 fps, `House.seek(t)`, CSS animations paused at t), checks page
   errors, slow and blank frames. `CompositeRenderer`: built frames or classic frames, then eyes, captions, FOLLOW pill.
6. Result in the manifest + render report (`edit_director`: built, fallback + why, note, calls) -> get_reel_report.
- Scene types (`video/webkit/types.js`, since 11 Dec): 32 finished designs the agent fills with a brief: board, mask,
  redacted, dossier, timeline, web, versus, before_after, ranking, manga, chat, wanted, still, quote, news, power,
  map, action, guess, poll, truefalse, clue, status, tier, family, breaking, bignumber, newspaper, title, comments,
  notebook, rewind. Each lays itself out from the caption band and Senpai's corner (A = bigger free area, B = the
  other, side strips beside the corner), shows something in both halves from frame 0 (face-down "?" cards, empty
  panels), places labels/stamps/bubbles away from faces (tries several spots, else a clear error), and fits text at
  >= 54 px (else an error naming the field). Built after fonts load (first seek). Official clips are not a type:
  they stay in the classic edit. `tests/test_scene_types.py` renders every type (fixture briefs) in a real browser.
- Kit rules: strings run under the photos and attach to the facing sides with pins at both ends; pins vanish with
  their photo. Switch off in an emergency: env `EDIT_DIRECTOR=off` (classic edit, eyes stay).
- CI: `reel.yml` installs Playwright's own Chromium (cached); if that fails the Reel renders classic.
- Live test 11 Dec (Aristocrat twist): v1 template failed the checker 2/2 (pixel boxes, X on a face, empty half);
  after the kit audit + grid + v2 template, 1 note left after 3 rounds, then fixed in the kit (strings).

### 2.7 Senpai, the mascot (`video/senpai_eyes.py`; old sticker `video/senpai_host.py` retired 11 Dec)
- NOW (11 Dec, owner: "not a sticker", "gobble up the last frame"): glowing eyes in a soft shadow pocket in one
  corner; 7 faces; mouth from the voice loudness; blinks; corner from the Edit Director per scene, else away from
  the subject's focus. Faces word by word from the Edit Director's track, else the script's per-scene `face`.
- Ending: after the last word, 1.4 s gobble: the final frame shrinks into toothed jaws, chomp at 0.78 s, gulp.
  Sounds: whisper at 0 s and in the pause before the twist (never on a word), gulp + chomp at the end.
- Only when style `host` = "senpai". The OLD notes below describe the retired sticker.
- Design 2a drawn in code: black horned body, pink eyes, toothy grin; 7 faces (grin, sly, excited, shocked, sad,
  angry, whisper); mouth follows narration loudness; blinks; pupils look at the subject.
- Face per scene from the script's `face`; missing -> `default_face(role, mood)` [CODE], silently.
- Placement: corner farthest from the subject's face; tucks half off-edge when crowded. Opening big, twist grows,
  ending: frame dims, pops up big at the bottom.
- Visual QA and the cover use clean frames: **no checker ever sees Senpai**.
- Owner (11 Dec): does not like it, looks like a sticker. Mock-ups made of replacements: "eyes in the dark" (eyes +
  grin live in each picture's own shadows) and "detective board" (pink marker annotates pinned pictures). Not chosen yet.

### 2.8 Checks and gate
- Visual QA [GEMINI-PY] (`visual_qa.py:175-224`): one middle frame per shot, no durations, no Senpai; up to 3
  re-pick rounds; best round kept -> `Edit_Score__c`. Checker down -> score null -> Reel passes.
- Salesforce gate: hold if under `Quality_Threshold__c` 8 -> Editor agent remakes (reshoot / rewrite / replan, max 2)
  or approves; out of remakes -> best version posts. Hard holds: facts, wrong show/character, unsafe, length.
- Letter gate (`pipeline/letter_reel.py`): critic `pass` and `facts_ok` must both be true; a quoted invented fact
  overrides a contradictory `facts_ok=true`. The writer must revise above 85 words, and no over-limit draft can be
  selected. Visual QA must return a valid score, `ok=true`, and no problems. Either failed or missing gate writes
  `QA_Issues__c`/`Hold_Reason__c` and blocks auto-release. `Render_Report__c` retains every full critic response,
  attempt counts, per-shot image source URLs/providers, and the verified source URLs for each cited fact.

### 2.9 Post and learn
- Publish (IG, Story teaser, first comment, FB, YT) from GitHub only; posting limit in code.
- Metrics -> Scoreboard (performance index) -> Strategist daily review, experiments, rollbacks.
- Agents: Planner, Strategist (Claude Sonnet 5.5), Editor, Ops, Insights (GPT-6.1 Terra); journal, 4 Data 360
  libraries (add_knowledge), predictions + check-ins, run_job.

---

## 3. Known gaps (11 Dec 2026 scan), by owner wish

### A. Scripts
1. ~~CRITICAL: today's script rules are NOT live~~ FIXED 11 Dec (Script Writer _19, Creative Director _9). Org check 11 Dec: active Script Writer `_18` and Creative Director
   `_8` contain none of rule 10 (face), PAY IT OFF, NEWCOMER TEST, SHARE REASON, PAYOFF TEST. Commits 38936b0 and
   7df3620 kept the old version ids. Fix: redeploy both with `tools/deploy_prompts.py`.
2. The Creative Director (GPT-5.4) rewrites the Claude Writer's script almost every time and scores its own rewrite;
   a forced second rewrite note says "below the 8.5 bar" even when it is not (`ScriptStudio.cls:65, 336`).
3. Kept script and stored score can belong to different versions (`ScriptStudio.cls:89-94, 192`).
4. The Director never sees the format guide, spoiler context, hooks, share reason or lessons, so rewrites lose them.
5. Writer is told to use the craft library but cannot reach it; fan talk never reaches the writer.
6. Payoff / newcomer / share / face rules are prompt-only; no code check. Bars differ: Apex 8.5, Python 8.0.
7. Fact repair cuts middle scenes silently (`studio.py:57-58`) and can orphan a setup or twist.

### B. Pictures and edits
1. One picture can stay 10+ s: renderer drops to one picture when candidates run out (`cinematic.py:176-178`);
   no max hold, no re-crop; a hook clip freezes on its last frame (`cinematic.py:435`); QA never sees durations.
2. Pale / white-background art gets a 55% pink tint (`house_style.py:335-369`) -> washed out; QA told the house
   style "is not a fault".
3. White-background full-body character sheets are preferred by wiki ranking (`wiki_art.py:28,168-173`) and nothing
   rejects them (no CLIP label, no ranker tag).
4. Missing small edits: speed ramps, several punch-ins/crops inside one picture, parallax (locked at 0).
5. House art is forced and not a style key: agents cannot see or switch it off; clips only take dark/vivid grades.

### C. Mascot (11 Dec: replaced by the eyes + gobble, see 2.7; items below were about the sticker)
1. Looks like a sticker: opaque body with outline on top of the picture; scene effects tint/blur it.
2. `face` missing on every scene (see A1) -> default faces; one face per whole scene, not per feeling change.
3. No checker sees Senpai.

### D. Voice breaks (evidence: Reels Q-20261211-133902, -124503)
1. Uneven scene gaps (0.6-1.5 s instead of ~0.5 s) with music swelling in each gap (4% trim keeps breaths; fast duck release).
2. "psst" + twist hit land on the twist's first word ("Then" lost at 30.58 s); SFX not ducked.
3. Hard cuts, no fades; soft word endings chopped.
4. Long pauses / dragged words from delivery notes ("Quiet and weighty": 0.9-1.1 s pauses, words 0.7-1.0 s).
5. Added / dropped words not caught (check is whole-Reel only).
6. Blind spot: Gemini key errors dropped from logs; voice.wav and timeline not in the artifact.

### E. Agents and the arsenal
1. Planner post-mortems broken: check-in asks for `get_reel_report`, the Planner does not have it.
2. Episode formats (owner's main direction) only appear in the plan_due event text; not in instructions or
   submit_plan/remake_reel; music moods have none for them (fall back to "epic").
3. Strategist owns style_defaults/format_mix but cannot see editor capabilities or get_trends.
4. run_job: refresh_audio and episode_desk undocumented; `detail` input not wired.
5. Host, voice_name, voice_instruct, sfx palette, camera, art_direction, image_model: 0 mentions in agent instructions.
6. update_playbook key list out of date (watchlist, youtube_watchlist, experiments, ai_images_per_reel).
7. Manifest contradicts itself on audio effects; says "word-by-word captions" (they are 2-3 word chunks).
8. add_knowledge lessons invisible to get_lessons and the pipeline until a knowledge sync.

### F. Smart work still outside Salesforce (owner's 11 Dec direction)
Picture description, scene-picture matching, ranking, picture vet, visual QA and edit score ([GEMINI-PY]);
default faces, shot counts, source order, house art, music mood, voice engine choice ([CODE]). To move: agents decide,
Python executes and reports back.

---

## 4. Change log (newest first; one line per change, with commit)
- 21 Dec 2026: Owner: "no patch job; make it work without us for years". Failures sorted by cause (108 in 10 days) and each kind answered at the root: (1) bad shared data never stops a run: `load_knowledge` skips bad lines and keeps a duplicate id's newest version (strict only in tests and `rag.validate`); (2) a link that is not a public video is recorded Failed with the reason and the run stays green (`analyze_reel.link_problem`); (3) new `pipeline.upkeep`, daily inside `pipeline.health`: a workflow failing 3 runs in a row or a GitHub deprecation warning becomes an improvement request (Copilot path), a dead YouTube login or a Graph API pin over 18 months becomes an owner note; workflows GitHub disabled after 60 quiet days are turned back on (also from every Salesforce-started Episode desk run). Platform expiries checked against official docs: nothing due before mid-2027.
- 20 Dec 2026: Every Reel and desk run failed from 15:06 UTC: two Episode desk runs wrote the same Aoashi S2 ids (AS-013..018) in different words, and `tools/commit_data` merged .jsonl line by line, so both copies landed and the knowledge check refused duplicate ids. Duplicates removed (newer run kept); .jsonl records with an id now merge by id, this run's version wins (`tests/test_commit_data.JsonlMergeTest`).
- 13 Dec 2026: Owner: "a no-fail system first". The sticky form rests (`catalog.RESTING`: not offered to the writer, a draft that picks it becomes notes) after every sticky Reel scored 2-4 (old notes pile up over faces); the visual check waits until a line is fully on screen ("cut off mid-word") and is told a soft crossfade is the normal transition.
- 13 Dec 2026: Letter cover (owner: "we are not setting a cover"): it was set on Instagram and YouTube, but it was the signed letter, small text that reads as no cover. Now a poster (`reveal.js poster`, `window.drawPoster`): the title screen's picture full bleed, the title big in the middle third (inside Instagram's grid crop), the show and episode under it; the signed letter only when there is no picture.
- 13 Dec 2026: A named show stays the show when AniList does not answer (`planner.choose_anime` falls back to our library, then the name itself): on GitHub runners AniList was unreachable and the daily rotation turned named One Piece / Black Clover plans into Naruto / Hunter x Hunter, failing Guard main. The guard cleans the work tree before reverting (its revert had failed on files the tests leave).
- 13 Dec 2026: Fewer lost letters and no false red runs: a line a few characters over 110 is split at a pause instead of discarding the draft (`spec.split_long`); the critic (Critic _12) is told a line's "character"/"moment" are its picture, not its speaker; a critic quality stop (LetterReviewError) still marks the Reel Failed but the GitHub run exits green (`run_reel.QUALITY_STOPS`), so a red run and its email mean real breakage.
- 13 Dec 2026: The visual check grabs each line's frame outside any picture fade (`letter_reel.look_moment`): at the faster pace the next line's 0.5 s fade had begun when the frame was taken, and Reels failed for "doubled / ghosted imagery" no viewer sees.
- 13 Dec 2026: A letter that failed its video check (wrong person, not anime, a mark, score under 5) is dropped when out of remakes, never kept for posting (`ShowrunnerSupport.failedVideoCheck`).
- 13 Dec 2026: No letter reached the bank all day; three causes, all fixed (the quality bar is now 6, owner). (1) Salesforce called any Reel whose report held `"pass":false` a fact problem and dropped it after its remakes; a letter's critic says pass=false for craft too, so every held letter was dropped although facts_ok was true. Now `ShowrunnerSupport.factProblem`: for letters only critic.facts_ok (or "did not confirm all facts" in QA) counts. (2) The picture shelf took character names from Gemini guessing off the cast list (a brown-haired maid tagged "Nia Liston", who has silver hair), so the visual check held nearly every Reel for the wrong person. Now Gemini gets AniList reference portraits (one sheet, up to 12) and may name someone only on a portrait match or the source's gallery; shelves described before this keep only gallery names and are described again (redo, 2 calls a run; the episode desk also takes shelves with pictures to redo). (3) Letters score about 6.5 from the critic and the quality bar was 8, so every letter was held and remade twice; owner set the bar to 6.
- 12 Dec 2026: Letter gates and evidence: the Letter Writer/Critic prompts target 55-85 spoken words and require verified context; the code preserves every full critic response and attempt count, refuses contradictory invented-fact flags, labels feelings separately, reports picture/fact sources per shot, and holds auto-release unless both critic and visual gates pass. Prompt metadata changes are proposed for owner deployment.
- 12 Dec 2026: Approval/status safety: publish dispatches and GitHub publish paths now require an approved, unheld Reel; get_recent_reels exposes approval and platform confirmation and flags an inconsistent "Published" status instead of presenting it as live.
- 12 Dec 2026: Letter text safety: the shared writer reflows text earlier and clamps pagination to the final content page, while render and preview audit every encoded frame before or while recording so rows cannot accumulate below SAFE.y1.
- 12 Dec 2026: Narrator format (owner): a narrator introduces each letter ("Luffy wrote this to Shanks... He never sent it."), reads it with feeling (never acting as the character) and may close it. Two channel narrators, male for men's letters and female for women's, each chosen once by the Letter Writer from the classic expressive voices and kept (Agent_Playbook__c "narrator_voice"). Opening spoken over the form's appearance, closing over the signature and Kon; music rises after the narrator. Writer/critic updated. HQ Test tab: Make a test Reel.
- 12 Dec 2026: Letter reveal (owner): while the narrator says who wrote to whom, the letter comes out of its container (envelope, bottle, scroll case, diary, folded note, phone, hologram...), opens, and grows into the page where writing starts (video/letters/reveal.js). A soft paper/glass sound marks each step.
- 12 Dec 2026: Voice: back to Gemini's classic expressive voices (owner: the new voices sounded AI, no emotion). The Letter Writer casts the voice itself from the voices' descriptions; a character's first voice is kept (Agent_Playbook__c "character_voices") and reused. Voice design and the extended personas removed; line style = feeling + "natural and expressive, never flat"; emotional pauses kept (gap > 1.3 s -> 0.9 s). Writer _7.
- 12 Dec 2026: Pictures: the visual check now names not-anime (photo, live action, cosplay) and branded pictures; those go on the shared reject list and the letter chooser skips them. Describe prompt: live action and cosplay count as "photo". (A cosplay photo reached a One Piece test Reel.)
- 12 Dec 2026: Voice design is blocked by Google for any request that names a character or describes a minor (tested). Adults: designed voice (no name sent). Under 18: library voice + the writer's description in the style (owner's tip). Writer _5. HQ: new Test tab (hand-made Reels, last 7 days: watch, hook, voice, checks; never posts).
- 12 Dec 2026: Voice: each character gets a voice designed from the writer's description (Gemini Voice design, once per character, id kept in Agent_Playbook__c "designed_voices"; library voice as fallback). Every line is read as "their own letter, never sent". Writer _4: hook = the thing never said (no recap opening), talk like the character (contractions, habits), voice.design field.
- 12 Dec 2026: Pause hole closed. Automation off now also stops: finishOutOfRemakes auto-approve, the agents' decide_reel approve, and auto_approve on dispatched (re)makes. (UNSENT-CHECK-2, a test Reel, was remade by the Showrunner and posted by "no remakes left" at 05:46 IST while posting was paused.) Editor capabilities: a topic returns that part of the letter manifest, unknown = all.
- 12 Dec 2026: Songs: the trending list is gone (owner: "search all over the API"). Each song is searched by title, artist and both; every result is checked against all wanted songs; the writer's picks first, then the scout's songs of the letter's mood (max 12 searches). No match = library music. Daily sync now fetches audience data only.
- 12 Dec 2026: Unsent letter Reels (section 0b): letter engine with 23 forms (owner's list) x 3 layouts, Kon ending, sounds per form, letter writer/critic/song scout templates, LetterStudioResource, song scout + Instagram licensed match, picture chooser, Format "Letter", rebrand text (site, admin, Community Manager), Showrunner mission for Unsent. Critic fact rule: only quoted "invented" words block a letter.
- 11 Dec 2026: Scene types: 32 types in video/webkit/types.js (House.use / House.catalogue), audit counts panels and skips motion in face checks, House.map screen maps sent with revise notes, Gemini checker judges viewer-visible faults only, template Insta_Edit_Director _4 (screen maps, fill rule) and _5 (types, briefs), render report records the type per scene, tests/test_scene_types.py. Time budget: 20 min for the whole Edit Director (EDIT_DIRECTOR_BUDGET); past it, no more fix rounds and unclean scenes keep the classic edit (a local test took 62 min; reel.yml allows 75 for everything). Manga panels wait as blurred teasers instead of blank frames.
- 11 Dec 2026: Edit Director live: template Insta_Edit_Director _3, EditStudioResource (+test, permission set), kit audit/grid/strings, recorder, composite renderer, Senpai eyes + gobble ending replace the sticker, reel.yml installs Chromium, EditorCapabilities (edit_director, senpai), render report edit_director, Showrunner v59 (Planner brief steers built scenes; Editor reads edit_director).
- 11 Dec 2026: Script Writer _19 + Creative Director _9 deployed with tools/deploy_prompts.py: face, PAY IT OFF, NEWCOMER, SHARE rules now live (verified by retrieving from the org).
- 11 Dec 2026: document created from the full scan (no code changed).
- 12 Dec 2026: Instagram audience hours: online_followers now averages every day Instagram has data for (the newest day is usually empty, so nothing was ever stored) and logs when it gets nothing. metrics.yml manual run has "refresh_audience" to fetch now.
- 12 Dec 2026: Owner schedule on HQ (owner): the Schedule card sets how many Reels a day (1-5) and when; the count becomes the daily post limit, the carousel goes off, and the agents cannot move the times until the owner taps "Let the agents choose" (they keep the count). The agents' schedule ceiling now follows the owner's daily limit (Playbook.maxPerDay). Set to 2 a day: 18:00 and 21:00 IST. Fixed two stale LearningLoopTest checks (letter editor manifest has no effects/style list).
- 12 Dec 2026: Fixed 3 failed letter renders from the reveal: the checks measured words while the page was still shrunk to its container (window.audit now places the page as frame t shows it), and the phone-type container was a black slab on a dark night (blank-frame check). The phone now glows with a lit rim and a dim lock screen. New test: a 140-word letter with the reveal in 10 forms x 2 layouts.
- 12 Dec 2026: Workflows drop the Microsoft apt source before installing FFmpeg / the browser (we use none of its packages; its mirror returned 403 and failed a Reel).
- 12 Dec 2026: Owner: "keep limit 6 but we post 2". The HQ schedule no longer changes the daily limit (stays 6 per 24 h); the owner's times alone decide how many Reels post, and a late Reel can catch up. (With a limit of exactly 2, one late post held the next slots too.)
- 12 Dec 2026: Music: when every library track of the mood was used in the last 20 Reels, the one used longest ago is reused (was: no music; 9 letter Reels went out silent, 12 Dec).
- 12 Dec 2026: Owner review of a posted Reel: (1) the first screen names the anime in big poster-style type with the hook under it, over a soft copy of the first picture (it was a dark empty screen for ~7 s); (2) a picture shown as a band gets a blurred, darkened copy of itself around it (no empty black space); (3) the narrator's opening starts with the anime's name (writer _9); (4) pauses between lines are cut to 0.5 s when longer than 0.7 s (were up to 1.3 s: sounded artificial); (5) the writer suggests 5-6 real songs, searched on Instagram by title + artist, then title, then artist (12 searches at most).
- 12 Dec 2026: Owner: "manga picture should be our last resort" and "camera moving edits over the still". Black-and-white pictures (manga panels, sketches; under 2% coloured pixels) now go after every colour picture of the same character/line. Each picture gets its own camera move (push in, pan, pull back, tilt, push-and-drift; eased, ending on the face) instead of a 7% push-in. The first screen keeps the containers (ema, scroll, tanabata, letter) under the anime's name.
- 12 Dec 2026: Owner: "use fan uploads if 30s+, else licensed ... out of 6 if any are 30s or longer". Instagram's licensed library lacks most hit songs (Shinunoga E-Wa: none; its users' own uploads have 8 clips). Song order at publish: one of the writer's 5-6 songs in the licensed library; else a fan upload ("original_sound") of one of them, 30 s or longer; else the scout's songs licensed; else the free library music. At most 18 light searches, GitHub Actions only.
- 12 Dec 2026: Owner: "yes" to licensed covers. Between the writer's song in the licensed library and a fan upload, a licensed cover of it is used (title holds the song's title plus piano / cover / instrumental / version... or the original artist; 30 s or longer). Found in the same searches: no extra calls.
- 12 Dec 2026: A writer or critic call that hangs (Salesforce timeout) after the first letter now ends the revisions and the best letter with confirmed facts is used (run 48968532135 failed on a hung 4th call with a 7.4 letter in hand).
- 12 Dec 2026: Owner: Reels of 30 to 45 s, story quality kept, read a little faster. Writer _10 / Critic _6: 4 to 6 lines, 60 to 90 spoken words, every line does a job no other does; the critic names lines that repeat or could be cut. spec.MAX_WORDS = 100 (over it the writer revises); render bounds 20-55 s. The take is read 10% faster (voice.PACE, FFmpeg atempo, same pitch). 12 Dec letters of 100-142 words ran 52-66 s.
- 12 Dec 2026: Owner: the first screen is the show's own picture, sharp (was blurred and dark), with its name, the hook and "EPISODE N" when the Reel tells a new episode. No official logo: no free source has them (AniList has none).
- 12 Dec 2026: The word limit is a note, not a wall: a letter over 100 spoken words goes back to the writer with its count and what to cut, but stays usable; only over 120 (~55 s) is it refused (a Reel failed at 127 -> 112 -> 107 -> 101 words). The 10% faster reading needs FFmpeg; a test runner without it keeps the take's pace.
- 12 Dec 2026: Owner: "use the gpt model in SF to write the script". Letter Writer _11 runs on GPT-5.4 (sfdc_ai__DefaultGPT54); the Letter Critic stays on Claude Sonnet 5.5, so a second model family checks the writer's facts and craft. Live test (Frieren, 2 facts): valid letter in ~10 s, 103 words.
- 12 Dec 2026: A Reel failed with the signature under the side buttons: the signature ignored the side-button margin and the tilted paper's corner reached further right than the straight edge. Both fixed (5 of 20 random letter papers failed before, 0 after; 0 of 69 form layouts). Choosing the layout now runs the page's own checks and skips a layout that would fail, instead of losing the Reel after recording.
- 12 Dec 2026: Owner: "do a proper research on that reel topic to get the essence of that anime or its character, then write the script". New step 4b (character research, see 0b). Live test Himmel -> Frieren: 4 pages, 26 points kept, 2 dropped for quotes not on the page, ~14 s.
- 12 Dec 2026: Test Reel TEST-20261212-184245 (Apothecary Diaries, Maomao -> Lishu, 48.4 s) and the owner's notes. (1) Pictures like a story: each line shows who it is about (a person it names early, else "you" -> the recipient, else the writer) and cuts to a person as their name is spoken (`video/letters/pictures.beats`, line "cuts"). (2) One official clip under the first screen (`video/letters/hook.py`: the show's own Instagram, then channel.json distributors naming the show; business_discovery + no-login download on Actions only; never YouTube); clips of any shape are shown whole over a blurred copy (`clips.cut(fit=True)`). (3) The first screen puts the face between the name and the container. (4) Blurred fill wherever the pictures do not cover the screen (no black space). (5) A fan clip must start with the song's title or name its artist ("Nebula and Iris" was taken for "Iris"). (6) Words: ask to cut over 90, refuse over 115; writer/critic aim 55-85. (7) Phone container moved under the episode tag.
- 12 Dec 2026: Test Reel TEST-20261212-193937 (46.6 s; story pictures and the Crunchyroll hook clip both worked). (1) The hook clip was 1.1 s of Crunchyroll's end title card, a thin strip the ema hid: now ~2.6 s from the middle of the official Reel (`hook.span`), cut to a centred square (`clips.cut(fit="square")`), and the container drops in only after it ends (`reveal.js hookEnd`). (2) Every container hangs 100 px lower on the first screen and a wide picture zooms in (at most 1.6x) so the face sits between the name and the container (the ema covered Maomao's mouth). (3) `tools/deploy_prompts.py`: a deploy that stopped halfway left the Letter Writer and Critic with no active version ("No active template version", two Reels failed) while the tool said "all live"; it now activates such a version and checks after deploying.
- 12 Dec 2026 (owner: "do everything you recommended", the monetization plan). Not a template: YouTube reviews the channel as a whole and refuses content "made with a template" or "repetitive to viewers after watching several videos in a row" (support.google.com/youtube/answer/1311392). (1) `recent_letters` now gives the writer and critic the last 10 letters with the narrator's opening, first and last line, the feelings per line and Kon's line. (2) The critic has a "fresh" check: a letter a viewer would call "the same letter again" is sent back with what it repeats. (3) Six new letter kinds with what each is (`catalog.KIND_NOTES`: apology, thank you, warning, goodbye, future self, confession); side characters may write. (4) Kon's own line (optional, at most 70 characters, `letter["kon"]`): written in his hand above the name as he walks off, signed "— Kon" (`kon.js`). (5) Senpai_Platforms library: the official 1 Feb 2027 YPP change (20M Shorts views in 90 days or 8,000 watch hours, plus 1,000 subscribers; the 500-subscriber stage unchanged, support.google.com/youtube/answer/12843009) and the letter-era originality questions. Writer _14, Critic _9.
- 12 Dec 2026 (owner: "make sure the bg music is nice and gives the feel"; famous songs stay on the licensed Instagram route, a private NCS/Pixabay bank is parked). Letter music: 87 instrumental CC BY tracks in seven letter moods (tender, bittersweet, sad, warm, nostalgic, hopeful, tense; `tools/build_audio_library.LETTER_QUERIES`, vocals filtered, 9 misfits removed by hand incl. a "Godfather's Theme" cover; every opening audible). The writer chooses among letter moods (no phonk/hype under a letter); a used-up mood falls to the nearest feeling (`letter_reel.NEAR_MOODS`), never silence (12 Dec: 9 letters went out silent). Test Reel TEST-20261212-220006: Crunchyroll posts 9:16 Reels with the episode between black bars, so the hook clip now cuts the bars away first (`hook.picture_box`, cropdetect); the first screen zooms only a picture whose face position is known and prefers one (a picture without one was zoomed onto robes). Open: the picture library showed Jinshi for a line to Lahan (the visual check's "wrong_character" is not acted on).
- 12 Dec 2026: Test Reel TEST-20261212-224732 (hook square without bars, visual check 10, pictures follow the story) ran 53.9 s: with no letter passing, the 102-word one (6.5) was kept over a shorter 6.4 one. The fallback letter now counts fitting 30-45 s as worth a point of score. Its song was a fan upload "washing machine heart without Music": uploads that are not the song (without music, a cappella, vocals only, tutorials, reactions, sung in another language) are no longer taken (`songs.NOT_THE_SONG`).
- 12 Dec 2026 (owner: "fix this"): a sharp Jinshi was shown for a line about Maomao/Lahan because the chooser's sharpness bonus could lift a matched still of someone else over a softer still of the right person. Pictures are now chosen in tiers (`pictures.choose`): the line's person, then a picture with no named person, and someone else only after every line had its turn and nothing else is left. A line that opens on "you" with as many "I" words is about the one it is written to (`beats`).
- 12 Dec 2026 (owner: "in description are we using the seo keywords?"; until now the YouTube description was the Instagram caption and the tags were its hashtags). The writer (_15) adds `keywords` (5-8 phrases fans type: English and romaji titles, season/episode, full names; YouTube tags) and `youtube_description` (2-3 sentences, show + season/episode + both names first; YouTube: title and description matter most, tags "play a minimal role", support.google.com/youtube/answer/146402), followed by the first three hashtags, which show by the title. The caption's first line uses the words fans search (Instagram search matches caption text). `letter_reel.youtube_meta`. Kon's line: a "— Kon" the writer added is dropped (the page signs it; test Reel TEST-20261212-232153 showed it twice).
- 13 Dec 2026 (owner: "deploy only if you see fit what Copilot made"): the repo held Apex merged but never deployed: Copilot #12 (publish only an approved, unheld Reel, with automation on), Copilot #16 (24 h YouTube fields in the Reel report; field `YouTube_Metrics_24h_At__c`) and the Salesforce-started episode desk (`EpisodeDeskDispatch`, e2a64ca). Reviewed and deployed with all 233 local tests. #12 had broken `ReelDispatchTest` unseen (GitHub never runs Apex tests), and `DataRetentionTest` failed once storage passed 70% (it counted the real storage warning): both fixed; the old admin panel's approve now clears the hold. GAP before Copilot goes back on: its Salesforce pull requests merge without the Apex tests running; they must wait for a deploy check.
- 13 Dec 2026 (owner: "make bank size configurable to 4 ... keep the check in HQ" and "for the word limit, I don't care as long as the reel is a little fast-paced and no one feels sleepy"): bank size is the owner's HQ setting (`InstaAgent_Settings__c.Bank_Size__c`, `ReelQueue.target()`, HQ "Bank: keep N" + Save), set to 4; the Showrunner's instructions say so (agent v61). No word limit: the voice is sped up from 1.10x to at most 1.25x until the narration fits ~40 s (`voice.VOICE_SECONDS`, `MAX_PACE`); only over 150 words is a letter sent back; the writer (_18) and critic (_11) judge pace (every line moves, nothing drags), not word count; the fallback letter is simply the best-scored one.
- 13 Dec 2026 (owner: "github jobs are failing ... analyse the whole system ... fix the gaps"): 83 of 166 Reel runs failed in 30 h. Causes and system fixes: (1) 16 finished Reels went red in the commit step on a knowledge/season.json clash: every data-committing workflow (reel, episodes, fact-topup, audio, knowledge) now uses `tools/commit_data.py`, a three-way JSON merge with the newest main plus retry. (2) 11 failed on "only N verified facts" for a planned story: letters may now reuse facts and fall back to the show's facts (`planner.py`). (3) After 4 bank failures in 2 h the bank waits 60 min and leaves one owner note (`ReelQueue.failingNow`): the 10-minute retry storm spent the Gemini quota and filled storage (483 notes on 12 Dec). (4) Held bank Reels kept their place 72 h, so the bank ran empty: unapproved after 6 h they leave (`ReelQueue.HELD_HOURS`), as the Editor's "let it go" always said. (5) The last voice (Kokoro) no longer fails a Reel: from 60% heard it is used and the Reel is held (`voice.LAST_HEARD`). (6) FFmpeg install tolerates the Microsoft apt mirror's 403s and retries. (7) New bank Reels are labelled Letter, not Fact. (8) Every workflow file is parsed by the tests. Earlier today: critic gate, hold reason length and missing template (c3a0689), Copilot off (992506b). Still open: the writer often writes 95-120 words (the critic loop then settles on the best over-long letter).
- 13 Dec 2026 (owner: "we have too many picture sources, we have the scripts and we can't find pictures beforehand"): 17 of the last 46 letter Reels scored 5 or less on the visual check, mostly a wrong person or scene, because the writer invented a moment per line and the render then searched ~10 sources for it, and Gemini often could not name the people. Now pictures come first: a per-show shelf (`video/letters/shelf.py`, `assets/picture_shelf/`) from 4 sources, each picture keeping who it is from its source (a character's fan-wiki gallery) plus one Gemini description with the source and cast as hints; stocked ahead by the episode desk (`episodes.yml`, 3 shows a run) and at the start of each Reel; the writer picks a picture id per line (Writer _17); the render only downloads them. Dropped for letters: MyAnimeList (0 pictures on every run), Kitsu, TMDB, Bangumi, AniBG, keyed Google image search. The fan wiki now also reads a character's "Image Gallery" page (Detective Conan: 2 -> 15 pictures of Conan and Ran).
- 13 Dec 2026 (owner: "stop copilot for now, have check box on hq"): new HQ switch "Copilot code fixes" (`InstaAgent_Settings__c.Copilot_Fixes__c`, default OFF, now OFF). Off = `CopilotFixDispatch.allowanceLeft` is false, so neither a new improvement request nor the hourly `sendMostReported` starts copilot-fix.yml; requests are still filed. The owner turns it back on from HQ.
- 13 Dec 2026 (owner: "check failing"): from ~07:15 IST nearly every Reel failed after Copilot fix #15 (merged itself 02:25 IST). (1) Its fact gate blocked any critic fact note whose wording lacked "supports this", and the live critic writes "TADS-002 supports ...": "no critic-confirmed factual version" (10 Reels). Now a note blocks only when it quotes invented words or says the facts do not support it, never a stretch, feeling or interpretation (`critic_facts_ok`). (2) It refused any letter over 85 words ("no 55-85-word version") and dropped the cut-invented-lines last resort: both restored (a letter that fits 30-45 s still wins). (3) It held every Reel whose visual check listed any note, and wrote a reason of up to 900 characters into Hold_Reason__c (Text 255): HTTP 400, the Reel failed after rendering (3 Reels, and their Gemini voice quota was spent). Now only not-anime, branded, wrong-character or a score under 5 holds; the reason is cut to 255 (`hold_text`); craft score stays with the Salesforce gate. Its prompt edits (claim_type, context is not evidence, count the words) deployed: Writer _16, Critic _10.
