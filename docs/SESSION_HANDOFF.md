# Session handoff: 12 Dec 2026, overnight (Unsent build; read this first)

**Owner approved the plan and gave "all permissions for this project" (11 Dec night).** The channel is now
**Unsent (@unsent.anime)**: letters anime characters never sent, Kon the fox courier carries each one off.
Commit daac801 (+ CI Chromium). Agent Senpai_Showrunner **v60** active (Unsent mission).

**Built and live in code:** see SYSTEM_PROCESS section 0b. 23 forms x 3 layouts (owner's list), sound per form,
LetterStudioResource + Insta_Letter_Writer / Insta_Letter_Critic (_4: only quoted "invented" facts block) /
Insta_Song_Scout, song scout + Instagram licensed match, picture chooser (title cards and burned-in text dropped),
rebrand (sites published, admin, Community Manager, capabilities manifest = letter editor). Old renderer, Edit
Director, Senpai eyes/sticker, local drawing and their tests/workflows removed (565 tests green; CI renders all 69 layouts).

**Posting:** paused by the owner. Every Reel renders and waits at Approval "Pending" (nothing posted since 23:05 IST
11 Dec). 7 old-style Pending Reels (Q-20261211-232503 ... Q-20261212-021506) must be cleared at the switch, with the owner's OK.

## 12 Dec 2026, late: monetization plan (owner: "make this possible", do everything recommended)
- Earning money is now a goal (YouTube first). Plan: grow for 4-6 weeks, keep every Reel clearly different (not a
  template), keep clips official and short, then **check in around 10 Feb 2027**: subscribers, Shorts views in 90 days,
  and a viewer's read of the last 10 Reels against YouTube's originality policy.
- Official (support.google.com/youtube/answer/12843009): from 1 Feb 2027 new applicants need 1,000 subscribers plus 20M
  Shorts views in 90 days (or 8,000 watch hours). The 500-subscriber stage (3M Shorts views in 90 days) is unchanged:
  that is the realistic first milestone.
- Built: critic "fresh" check against the last 10 letters, six new kinds, side characters, Kon's own line, library facts
  (SYSTEM_PROCESS change log, 12 Dec). Instagram/Facebook money rules not checked (Meta sites stay off the Mac).

## Next session, first things
1. Final check done (12 Dec, after 3 rounds of fixes, last commit 6ff714a): all 3 letter Reels rendered with the
   Gemini voice and wait at Pending. ONE PIECE (bottle/1, Luffy to Shanks, visual 9, run 48903468387),
   Apothecary (diary/0, visual 8, run 48901018920), Blue Box (phone/2, visual 10, run 48901023541). Critic scores
   7.0-7.5, so the gate may hold Reels. Instagram's licensed search rarely finds scouted songs; fallback is mood-only.
   Owner reviews them; posting resumes only on the owner's OK.
   INCIDENT: UNSENT-CHECK-2 was posted at 05:46 IST 12 Dec (IG + story, FB, YouTube pTgguD25kdY) by the
   "no remakes left" rule while automation was off. Hole closed (see change log). Owner deleted it (12 Dec); YouTube pTgguD25kdY was still public when checked afterwards.
2. Owner decided (12 Dec): profile picture B (output/unsent/profile_picture.png, owner uploads it); rename the
   existing IG account to @unsent.anime (no new account). Still open:
   rename YouTube/Facebook channels (owner does it); the Google OAuth app name is still "Senpai Secrets Uploader";
   Carousel still has the old look (rebrand or drop?).
3. Not committed on purpose: ShowrunnerRunJob.cls (org's older copy), aiAgentDefinition-meta.xml, agent version folders.
4. Gemini: 4 ListVoices calls were made on 12 Dec to build assets/voices/gemini_catalog.json (report to the owner).

# Session handoff: 11 Dec 2026, evening (Edit Director + 32 scene types; read this first)

**What happened this evening (owner OK'd: "configure our agent with detailed steps no mistakes", "yes do all",
then "do whatever seems fit"):**
- The Edit Director (template Insta_Edit_Director, Apex insta/studio/edit) plans built scenes; Senpai is now glowing
  eyes in a shadow corner that gobble the last frame (sticker retired). See SYSTEM_PROCESS 2.6b / 2.7.
- Writing whole scenes blind failed in live tests (0-1 of 2-3 scenes clean: empty halves, covered faces; fixes broke
  other things). Owner chose "option 1" (screen maps) then the hybrid: **32 scene types** in video/webkit/types.js
  that the agent fills with a short brief (House.use('board', {...})); custom code still allowed. Template _4 (maps,
  fill rule) and _5 (types) are live in the org.
- Types are tested across 13 layouts (caption_y 0.3/0.5/0.7 x 4 corners + FOLLOW pill): no visual faults; only
  "make it shorter / leave it out" brief messages in the tightest layouts (the agent fixes them in revise).
- Real-agent local runs (EDIT_DIRECTOR_SF_ORG=InstaAgent, Aristocrat twist Reel): before types 0-1 built; with types
  2 built (board, manga) + 1 fallback on a checker false alarm (label still typing) -> fixed: stills are taken at
  rest (web_scene.Recorder.inspect steps past anything moving).
- Lessons: CSS `font:` shorthand resets line-height (Poppins text was 1.5x tall); text inside a panel needs
  `.card > * {position:absolute}`; the checker must never judge a frame mid-animation; labels/stamps must avoid
  faces AND each other.

## Next session, first things
1. Read the first live Reel's render report `edit_director` (built / fallback + type + why). If types fall back on
   brief limits often, raise the room or lower the limits in that type; if Gemini notes are false alarms, tune
   CHECK_PROMPT.
2. Owner decisions still open: publish the site, EpisodeDeskDispatch deploy (e2a64ca), the per-Reel AI label, one
   fixed Senpai voice; possibly more than 4 built scenes per Reel (MAX_BUILT in edit_director.py + template Step 2).
3. ShowrunnerRunJob.cls in the working tree is the org's OLDER copy (sf agent publish retrieved it; it drops the
   episode_desk job). Never commit or deploy it; restoring it with git checkout needs the owner's OK.

# Earlier: 11 Dec 2026, afternoon (SENPAI narrator, script quality, 4 ideas)

**State now:** automation is ON (the owner turned it on this morning: "keep monitoring the reel been created").
Posting limit ON (6 / 24 h, 90 min gap). Agent Senpai_Showrunner v58 active. Everything below is pushed to main
(last commit 7df3620) and the Salesforce parts are deployed, except where marked NOT DEPLOYED.

## Next session, first things
1. **Watch the first live Reel made with Senpai** (every Reel after 38936b0; the 11:55/12:35/12:45 ones started
   before it). Pull frames from its GitHub artifact: Senpai on every frame, never over a character's face, text on
   top, faces changing per scene, mouth moving with the voice. Fix anything you see before the owner does.
2. **Judge the first script written under the new rules** (Script Writer rule 10 + PAY IT OFF / NEWCOMER TEST /
   SHARE REASON; Creative Director PAYOFF / NEWCOMER / SHARE LINE tests): every scene must carry "face"; twists must
   state the reveal. Read Script_JSON__c (Anime_Content__c; long text, cannot be filtered in SOQL: order by
   CreatedDate and skip empty rows in code).
3. **Owner decisions still open:** (a) publish the "Senpai Secrets" site so the HQ current-season tile shows
   (`sf community publish -n "Senpai Secrets" -o InstaAgent`); (b) deploy commit e2a64ca (EpisodeDeskDispatch: the
   recap desk every ~3 h from ReelScheduler + an `episode_desk` job) - it changes the hourly scheduler; the code is on
   main, the org does not have it; (c) the per-Reel Instagram `is_ai_generated` label (asked earlier today, no answer;
   the profile-level "AI-generated" checkbox should stay unticked); (d) one fixed Senpai voice? (Reels still pick
   their narrator voice per Reel; a single signature voice would make the character more consistent - not raised yet).
4. The owner uploads the new profile picture + bio himself (no Instagram calls from the Mac).

## Senpai, the narrator character (video/senpai_host.py, tests/test_senpai_host.py)
**Owner direction (don't re-argue):** "something no one has done - oh, it's him again"; "let him have a face narrating
the whole thing, gives expression"; "complete makeover of bio, profile pic, persona, same shown in Reels; nothing half
hearted"; the first-frame mock covered the main character's face -> placement must be "dynamic and smart".
He picked host design **2a** (tools/host_designs.py round 3: black horned shadow creature, glowing pink eyes, toothy
grin, hot-pink outline). Rejected on the way: design rounds 1-2 (not unique, off-theme) and my first code-drawn
"Shadow" (glow eyes + crescent smoke) that ignored 2a: "cartoon popping and leaving in an instant", "does not look
good". Lesson: build the character he chose, judge real rendered frames honestly before showing him.

- Drawn in code (body spline, horns, animated smoke, eyes, mouth; supersampled, cached layers): clean at any size.
  Cutting the 2a JPEG out failed (black body on near-black background, broken outline) - do not go back to that.
- 7 faces (FACES): grin, sly, excited, shocked, sad, angry, whisper; each = eyes (scale, pupil, lid, tilt, sparkle) +
  mouth shape + body acting (bob, sway, bounce, jolt, droop, tremble, lean). default_face(role, mood) when missing.
- Talks: lip_envelope() = narration loudness per frame (fast open, slow close). Blinks every 2-4 s; pupils look at
  the subject.
- Placement per shot (spot_for, chosen when the shot is first drawn): homes top_left / top_right / low_left /
  mid_left / mid_right. Score = never the library's subject box (picture library "focus" from the vision labels),
  then least hidden skin + detail (cover_cost: anime skin hues + edge detail), avoid caption band and the hook band,
  prefer staying put. If the best home still hides > 0.3 (TUCK_COST) or touches the subject: smaller and half off the
  edge ("tuck"). Tested on the One Piece test Reel's 17 pictures: no face covered.
- Drawn in CinematicRenderer.finish() after effects, BEFORE scene_effects / captions: hook text, labels, captions and
  the watermark stay on top. Only when captions=True: the clean frames Visual QA and the cover use have no Senpai, so
  the picture checkers and the edit score never judge it.
- Moments: opening big (INTRO_LEN 1.4 s) then settles; twist grows (TWIST_LEN); ending: ducks out of its corner, the
  frame dims, pops up big at the bottom middle (no glide across faces; eyes below the watermark line). psst() sting at
  0 s and the twist, mixed into sfx.wav in render.py.
- style "host": "senpai", choices ("senpai",) only: on every Reel by the owner's wish. EditorCapabilities regenerated.
- Writers: Insta_Script_Writer rule 10 (deployed) + Python fallback rule 11: every scene gets "face" next to
  "delivery"; pipeline/writer.SENPAI_FACES == senpai_host.FACES (tested); normalise drops unknown faces.
- Cost: ~70 ms/frame locally for a 47 s Reel (1428 frames, encode 105 s).
- Makeover kit (local only, output/ is gitignored): output/senpai/profile_picture.png (profile_picture(): grin face
  on navy, horns in the circle), faces.png, test_reel_one_piece.mp4, bio_options.txt (3 bios in Senpai's voice).
- Old video/shadow_host.py deleted (never committed).

## Script quality (owner: "check the recent generated script and judge it", then "yes")
Judged Q-20261211-115506 (Tougen Anki, CD 8.3 -> my 5), -114505 (Tokyo Revengers ep 10 -> 5), -104504 (Detective
Conan 1222, CD 8.4 -> 6.5): twists that only promised a reveal, a hook that gave the answer away, unexplained names
and pronouns, a lesson ending, 6-word headlines, the same "send this to a fan" outro on all three - all approved.
Fixed (7df3620, both templates deployed, 39 Apex tests pass): Script Writer PAY IT OFF / NEWCOMER TEST / SHARE REASON;
Creative Director PAYOFF TEST (caps payoff_order 5), NEWCOMER TEST (caps why_care 5), SHARE LINE TEST (caps cta 6),
and it keeps delivery + face on rewrites; Python fallback rule 12. Kept as the agents' own choices: short 20-30 s
Reels (their "len" experiment) and a share ask (their hook_rule: IG shares were 0) - only the stock wording goes.

## Other findings today
- **MyAnimeList pictures = 0 everywhere:** Jikan (api.jikan.moe, the unofficial MAL relay) times out from the Mac and
  from GitHub (Detective Conan run 05:23 UTC); myanimelist.net itself is up. Reels still got 116 pictures (Shikimori
  35, Kitsu 21, Bangumi 60); the renderer moves on. MAL's official API was checked and NOT recommended: its agreement
  limits use to "internal business purposes", bars "distribute, publish...", and commercial use needs written OK
  (https://myanimelist.net/static/apiagreement.html). Nothing to do unless Jikan stays down for days.
- **lbpcascade_animeface** (anime face detector) has no licence file -> not put in this public repo.
- Earlier today (see the sections below): web recap search (Exa + Tavily), material-first formats, URL_Redacted fix
  (v57 "source: <site> - <title>", v58 #DisableURLRedaction#), engine_text reads 403 pages through Exa, official
  stills + no-repeat pictures. Owner asked several times for frames/clips from pirated episodes: refused each time
  (copyright), legal routes offered; rule 6 in CLAUDE.md keeps video strict.

---

# Session handoff: 11 Dec 2026, late night (recap rotation, Anime vs Manga, bridges, HQ share)

**Why only 13 of ~40 airing shows had episode facts (found in season.json + the run logs):**
1. episodes.yml's GitHub cron never fired: every desk run in its history was started by hand or inside a Reel job.
2. Each run's 3 searches went to the most popular untold shows, in order, and the previous episode of the same show
   took a search too. Shows lower down were never reached (searched_at empty on all 27).
3. An episode tried on Wikipedia/fan wiki got tried_at and was locked for 6 h, searched or not.

**Built (pipeline/episodes.py run_desk):** free sources first, then a fair search queue (`search_queue`): shows never
told first, then the show searched longest ago, then popularity. One search per show per run, 4 per run, 24 per day
(`search_budget` in season.json, UTC day; ~720/month), 3 per episode, not before 3 h after the broadcast; the episode
before is searched when the newest is resting. Each episode keeps `searches` + `search_result`; `last_run` keeps the run.
AniList season pages raised to 6 (8 days of broadcasts already needed 3 of 3).

**Anime vs Manga (pipeline/adaptation.py):** for shows AniList says adapt a manga / light novel: the fan wiki episode
page (by air date) gives the infobox chapters ("| manga chapter = ...") and any "Manga and Anime Differences"-style
section; else Tavily/Exa "<show> episode N anime vs manga differences" (1 per run, inside the day budget, after recaps;
the page must name the show, the episode and the source and read as a comparison). Chapters are read by code; changes
are LLM-proposed and quote-checked. Facts tagged adaptation / ep-N / cut|added|changed|expanded|reordered|chapters
(no "episode" tag, so they never mix into Episode Breakdown). Offered only with >= 2 changes: airing_now line
"anime vs manga: N verified changes for ep E, chapters A-B". Live check: Tokyo Revengers ep 60 page has chapters
229-233 + a differences section; Black Clover ep 178 has chapters only (not offered); Blue Box no page.

**Loved X? Watch This (pipeline/bridge.py):** AniList only. A pair needs a real link (>= 3 users' recommendation votes,
or the same main studio, or the same person in a key role) plus >= 2 shared genres / non-spoiler, non-generic tags;
same franchise excluded. The older show: >= 150k AniList list-adds, aired >= 2 years ago. Facts are written by code
from the data (recommendation votes, studio, staff, genres, tags, premise, first air year, schedule). The desk
refreshes pairs once a day (2 batched AniList calls) into airing_now ("bridge: loved Naruto? (27 AniList
recommendation votes; same studio Studio Pierrot; ...)"). Live: 12 of the top 12 airing shows got a pair. The team
names the airing show, or "Loved <older show>?" in the topic, or nothing (strongest pair).

**Salesforce (deployed 11 Dec, 54 tests passing):** HqController.seasonShare + HQ Now-tab tile (posted and made, last
7 days: current / bridge / older; invented formats count as current when the script carries the episode; carousels,
dry runs, R-TEST left out). Live: 2 of 28 posted were current season (7%), 5 of 51 made. ShowrunnerEvents.airingNow
offers both formats. "InstaAgent Admin" published.

**Open:**
- **"Senpai Secrets" site NOT published** (the HQ page lives there, /senpai/): the tile appears after
  `sf community publish -n "Senpai Secrets" -o InstaAgent` (my publish was blocked by the session's permission check).
- **Commit c579de2 NOT deployed** (owner's OK needed: it changes the hourly scheduler): EpisodeDeskDispatch starts
  episodes.yml every ~3 h from ReelScheduler while automation is on, and ShowrunnerRunJob gets an `episode_desk` job.
  Validated with --dry-run (57 tests pass). Without it the desk still runs only by hand or inside Reel jobs.
- Neither new format has been through a real Reel yet. The agent bundle's format lists were not touched (the formats
  reach the Planner through airingNow, like the other current-season formats); no agent republish.
- The adaptation search has not been live-tested with the keys (unit tests mock Tavily/Exa).

---

# Session handoff: 11 Dec 2026, night (CURRENT SEASON build; read this first)

**State:** the owner switched making + posting OFF ("we make all the final fixes then we start"). Automation stays OFF
until the owner turns it on. Posting limit ON. Owner went to sleep and said: build it all, stop at a clean point.

**Owner direction (11 Dec, don't re-argue):** Reels mostly about the CURRENT season - the latest episodes, what fans are
saying, curiosity about airing shows - "that is how we get the latest crowd". Old stories once in a while (also as a
bridge: "loved Bleach? watch this airing show"). Use the agents' Google search to the fullest. Spoiler warning on screen
+ caption for episode Reels (proposed, owner did not object). Agents choose the mix (goal, not a number); HQ shows the share.

**Fixed tonight before the build (eaab48e):** a writer pivot (plan had no facts) kept the old brief/hook text, so the
checker judged a Reel that did not exist (pipeline/run_reel.py story_changed); a script narrating our process ("We
checked the fact pack. OP-038 confirms...") is refused before render (ProcessTalk). Script Writer prompt v17 live.

**Why everything was big-show lore (code map, 11 Dec):** no source of what happened in an aired episode (only next air
time); knowledge/*.jsonl is Wikipedia lore of old shonen; choose_anime needs popularity > 150k; fallback = best-covered
show; Trend Analyst prompt "prefer shows with lots of established lore" + stale main_show; search_the_web text "is not a
verified fact" so the agents' search findings never reach scripts.

**Verified sources (live tests 11 Dec):**
- AniList GraphQL, keyless, header x-ratelimit-limit: 30. season/seasonYear (FALL 2026), RELEASING, nextAiringEpisode,
  airingSchedule(notYetAired:false). Docs site returned 403 to our fetcher; behaviour tested live.
- Wikipedia "List of X episodes" / "X season N" pages: {{Episode list}} rows with OriginalAirDate + ShortSummary.
  Apothecary ep 58 (aired 4 Dec) 844 chars; Blue Box ep 34 (6 Dec) 1048; Black Clover S2 (5 Dec) 1515. Not every show
  has one (Overgeared: no page) -> fan wiki (Fandom api.php works; active daily) next.
- Jikan/MAL unreachable from the Mac (test from Actions before relying on it). TMDB episode overview exists but its
  terms bar AI use and need logo attribution -> NOT used. ANN RSS = news only.
- Not yet verified: Salesforce search_the_web return shape; Reddit access terms (keep Reddit out until checked).

**Build status (night of 11 Dec):**
1. [x] Season list: pipeline/episodes.py season_snapshot (AniList, airing in last 8 days or RELEASING, popularity >= 8000,
       top 40) -> knowledge/season.json; episodes.yml every 3 h (+ reel.yml runs the desk for the show it makes).
2. [x] Episode desk: Wikipedia {{Episode list}} ShortSummary (matched by Japanese air date) -> fan wiki page found by its
       air date (Summary/Synopsis/Plot/Premise sections) -> previous episode if the newest is not written up. Quote-verified
       facts tagged episode / ep-N / aired-DATE, stable ids (e.g. BCS-001). First live run: 8 shows, 42 facts, 0 errors.
       Coverage ~8 of 40 shows (smaller shows have no written summary yet) - the agents' links cover the rest.
3. [x] Formats (planner.EPISODE_FORMATS + writer.FORMAT_GUIDE): Episode Breakdown, Fans Are Asking, Before Next Episode,
       Predictions, Season So Far, Hidden Gem, Week In Anime. Spoiler label (new 'label' fx) + caption line. Bank:
       script fresh_until_utc = next episode's air time -> posts first while fresh, dropped when stale (ReelQueue).
4. [x] Pictures: the library's first stream is the episode's own fan wiki page + gallery (few stills the first days).
5. [x] Agents: Planner evidence = owner's direction + AIRING NOW + FANS ARE SAYING (playbook airing_now). Agent v55:
       search_the_web links put in the plan's brief become quote-verified facts (pipeline.episodes.ingest_url; streaming/social
       sites blocked). Trend Analyst v7 prefers airing shows, Script Writer v18
       (spoilers OK on current-season Reels, no process talk). No-plan fallback = newest told episode not in the bank.
6. [x] Fan talk: AniList episode discussion threads, most-liked comments, crude filtered, no names (evidence only).
       Desk run 48634978463 published it: 8 shows in playbook airing_now.fan_talk (checked in Salesforce).
7. [x] Dry-run test Reels. R-TEST-20261211-1 FAILED the brief: with no Planner directive the Strategist still ran,
       swapped Episode Breakdown -> Fact and brought a One Piece hot topic, and the planner told that instead.
       Fixed in 9400c09 (a caller-named show + episode format stay; planner ignores another show's hot topic).
       R-TEST-20261211-2 (run 48646244552) PASSED: "Black Clover S2 Ep 10: They Saved Yami. It Didn't Last.", 44 s,
       script 8.1 (facts pass), edit 7-8/10, EP 10 SPOILERS label, spoiler caption, fresh_until 2026-12-12 14:00 UTC,
       episode page 'Episode 178' gave 1 still. Weak spot: the same Lucifero shot 3x at the end + some manga panels
       (few episode stills in the first days). Test records have no Slot, so the bank never posts them.
Live state: agent v55, Script Writer v18, Trend Analyst v7, episodes.yml every 3 h. Automation stays OFF until the
owner switches it on.
8. [x] Web search for recaps (owner, 11 Dec: "use both Exa and Tavily, it's a fun project, I can take the risk").
       pipeline.episodes.web_episode: when Wikipedia + fan wiki have no summary, Tavily then Exa search
       "<show> episode N recap" (published since air date); we open the page ourselves (engine's copy only if the site
       refuses us), it must name the show + episode N, then the usual quote check. Max 3 searches a run, one per episode
       a day (~720/month max). Keys TAVILY_API_KEY / EXA_API_KEY (GitHub secrets, owner adds; no key = skipped).
       Terms read 11 Dec: Tavily = internal business use, API automation allowed; Exa 4.2(a) bars publishing info
       obtained through it - owner accepted that risk. Gemini Google-search grounding: not on free tier (429 tested).
       NOT live-tested yet: needs the keys. Test: gh workflow run episodes.yml -f only="<show>" and read the log.
9. [x] Search live (11 Dec, keys added): Overgeared ep 11 (Exa podcast transcript, 6 facts), Detective Conan 1222
       (conannews.org), Exiled Heavy Knight 24 (allsnsrank.com), Firefly Wedding 9 (indiatimes.com). 13 shows have
       episode facts now. Owner: "don't block anything" - only streaming/piracy hosts are blocked (rule 6).
       Weak case kept by owner's choice: Reincarnated as a Sword S2 ep 11 = 3 vague review facts (ANN /views).
10. [x] Material first (267c4ba): airing_now lines carry "what happens: <beats>"; owner's direction tells the
       Planner to let the material choose the format or name a new one (shape in the brief). Invented formats on an
       airing show use that episode's facts + spoiler label + fresh_until. Not yet seen: a Planner plan that invents one.
11. [x] No repeated shots (4284496): video/official_stills.py (official site story page -> 16:9 frames; live 11 of
       30 shows, misses are JS-built story pages) leads the episode pictures; picture_catalogue.no_repeats removes any
       picture already shown (same file or dhash copy) and refills an emptied scene from the library.
       Owner asked twice for frames/clips from pirated episodes: refused (copyright infringement), legal route built.
Not built (next session): JS-rendered official story pages (tenken, aonohako, tokyo-revengers, korinojoheki...);
Anime vs Manga (fan wiki chapter-correspondence pages); Bridge format ("loved Bleach? watch this"); HQ "current
season share" tile; Reddit (access terms not checked - keep out); verify Salesforce search_the_web output shape.
Finales this season: 12-17 Dec. Late Dec - early Jan: Winter 2027 previews + Fall recaps.

---

# Session handoff: 10 Dec 2026, night (picture library + motivated camera; read this first)

Owner (10 Dec): "use every source, describe the pictures by looking at them not their titles; the corner-to-corner pan is
not the only cinematography; 3 Gemini keys for 6 Reels a day; plan it bulletproof."
- **Picture library** (video/picture_catalogue.py): harvest every source round-robin (fan wiki galleries + event pages,
  AniList, MyAnimeList, Kitsu, Shikimori, Bangumi, TMDB, keyed Google Images for moments), fingerprint-dedupe, Gemini
  describes each NEW picture once on contact sheets (who, what is happening, period, shot type, mood, focus x/y, quality),
  stored in assets/picture_memory (save_details). One text call matches scenes to the library; matches lead each scene's
  pool (resolve_shots preferred=), the ranker still checks them. Any failure -> None -> the old scene-by-scene search.
  Live test 10 Dec: 106 distinct pictures for a crow script incl. 6 crow and 4 Shisui pictures; 212 s on the Mac.
- **Camera** (video/camera.py, style.camera = motivated | classic): push_in / pull_out / snap_in / pan_to / tilt_up /
  drift, aimed at the library's focus point, no repeats back to back, roll on tense moods, sub-pixel EXTENT sampling.
  Crops keep the face (cover_with_focus). New transitions: whip, zoom, mix (cuts in a scene, whip between scenes).
- **Gemini vision uses all 3 keys** (best model on each key before a weaker model). Limits are per project
  (aistudio.google.com/docs/rate-limits); the per-model free numbers are behind a sign-in.
- Also today: keep the best QA round; Director/checker judge only what the facts/narration carry; plan-named fact ids
  pass the spoiler cap; PAN_MIN_HEIGHT 540; 9:16 fills; colour grade fixed.
Watch: "[library] harvested / described / matched" lines, gemini_calls in the render report, job length.

---

# Session handoff: 10 Dec 2026, late (Shikamaru Reel review; read this first)

The owner asked me to watch the posted Midday Reel (Q-20261210-152505, Naruto: Shikamaru promoted after forfeiting) and fix what I saw. Fixed:
- **Washed-out faces / colour bands / jagged lines**: cinematic grade no longer brightens highlights (was up to 1.3x -> pale skin clipped to white); senpai house art uses 64 colours at a 60% mix (was 32 at 85%) and feathered ink. House look kept.
- **Wrong-era pictures** (adult Shikamaru and Temari on a teen-exam Reel): ranker and final checker treat same characters in a later period as a poor fit; the checker may tag washed-out/banded frames "lowres" (swapped automatically); a filler or wrong-era first/last shot caps the edit at 6.
- **Director notes cut at 400 chars**: the hook note never reached the rewrite. All notes now go.
- **Owner's 9 Dec "9:16 fills the screen" decision (388f7ea) never reached the renderer**: cinematic.prepare boxed 480x864. Fixed; the "boxed" label now matches what renders (wide >= 900 px tall pans full screen).
Not changed: the watermark (sits above IG's bottom UI on purpose); the Planner's brief asked for a Tayuya-rescue beat that no fact (nor Wikipedia) supports - the Director already flags this; no fixed rule added.
Watch: the next renders' faces and the "shots_boxed" number (should drop).

---

# Session handoff: 10 Dec 2026, evening (latest; read this first)

**State:** automation is OFF (the owner turns it on) and the posting limit is ON. main is at b627845 with 646 tests green.

**Owner decisions today (don't re-argue them):**
- **Pictures:** REAL fetched show pictures first (ranked, house-style edits on top). Drawing (Cloudflare, then local CPU) only fills shots still empty after every fetched source; it never draws named characters. Commit 00ab6f5. Script Writer _15 and Visual Director _6 prompts are live with this.
- **Voice (late 10 Dec, owner):** Gemini 3.8 Flash TTS leads (Fenrir male / Kore female; style voice_name lets agents pick). Whole Reel in ONE request, each scene a turn with its own `delivery` note (Script Writer v16 writes it; style voice_instruct is the whole-Reel default), cut back into scenes by the recogniser. Keys GEMINI_API_KEY -> _2 -> _3, three Google accounts; free tier per project = 3 RPM, 10K TPM, 10 RPD -> ~30 Reels/day, resets midnight Pacific (13:30 IST). Then Qwen Ryan -> Pocket stuart_bell -> Chatterbox -> Kokoro. IndexTTS-2 tested on the runner and dropped (27x slower than real time, 14.5/16 GB RAM). Edge, Aura off.
- Names: Gemini gets plain text (says names itself); other engines get joined respellings. check_take re-voices a garbled take (found < 75% or > 1.35x words). Watch "[tts] Reel voiced by gemini ... key N of 3".
- All 5 prompt templates are live (deploy via tools/deploy_prompts.py, never a plain deploy). EditorCapabilities deployed.

**Watch after automation goes on:** "[tts] Reel voiced by" (gemini expected), "[tts] gemini take", how many frames are drawn vs fetched, the job length (reel.yml timeout 75 min), and the Actions cache near GitHub's 10 GB limit (evictions mean slower runs, not failures).

---

# Session handoff — 9 Dec 2026, InstaAgent / @senpai.secrets.official

## The problem we were on
The owner doesn't like how our AI-drawn character art looks.

**Root cause, confirmed in code:** `video/imagegen.py:36-41` — anime characters are drawn with
`@cf/black-forest-labs/flux-1-schnell`, the weakest model on Cloudflare, because FLUX.2's output
filter refuses to draw recognisable characters. So the most important frames come from the worst
tool we have. It isn't bad luck or bad prompts.

## Image sources investigated — don't redo this
| Source | Verdict |
|---|---|
| **Cloudflare Workers AI** (current) | 10,000 Neurons/day free, confirmed current. ~154 portraits/day at schnell rates (65 neurons each). Still the best free deal found anywhere. |
| **raphael.app** (owner's suggestion) | **No public API** — their FAQ: *"we don't have a public API at the moment."* Free output is 480×864 only, Resolution locked to `0.5K`, Quality locked to `Low`. Terms §4: free output is *"personal and other non-commercial purposes only."* No watermark observed in practice despite their FAQ. **Not being automated** — see Open decisions. |
| **ImageRouter.io** | Dead. Their own source (`src/middleware/freeTierLimiter.js`): `dailyFreeLimit = 3`, and `:free` models return 403 over the API until you deposit. Limit also applies per IP, which GH Actions shares. |
| **gen.pollinations.ai** | **Live option.** New API, not the old `image.pollinations.ai`. 92 image models incl. Seedream 5.x, Nano Banana 3, GPT-Image. Keyless access is gone (401). `pollen` = USD. FLUX.1-schnell $0.002/img, Z-Image-Turbo $0.004, Seedream 5.0 Flash $0.019, Seedream 5.0 Pro $0.035. Free money = one-time "quest" rewards, ~$3-4 for signup tasks (~1,600 schnell images or ~180 Seedream-Flash). Watch for `QUEST_POLLEN_RESTRICTED` ("unlock with a first purchase") — unresolved. |
| Together AI | Free FLUX endpoint **gone** — *"not available on Together's Serverless API."* |
| Nebius / GitHub Models / Chutes | Free tiers all removed in 2026. |
| Gemini image gen / HF Inference | Free tier = "Not available" / "None". Confirmed current. |

## The raphael.app thread — what the owner is trying to build
This is the live thread. The owner found raphael.app, generated Luffy+Sanji and Luffy+Robin on
**Seedream 3.5**, and those pictures are visibly better than anything FLUX.1-schnell gives us. The
goal is to get that quality into the Reels.

**The shape of what the owner wants built:**
1. One batch job early in the day draws **every picture for every Reel** up front, instead of drawing
   inside each render. The owner is right that this is better regardless of source: it lets the pictures be
   checked *before* a 15-minute render, a retry costs one image instead of a whole rebuild, and the
   image source becomes swappable.
2. Ask for **3-4 variants per shot and keep the best** (raphael's `Output Number` does this natively;
   the two different Robins the owner saw were that setting, not the model drifting).
3. Then render and bank Reels all day on different topics, filling the queue.
4. "Just use whatever image we are getting from raphael" — don't gate on resolution.

**What we established about the site (all first-hand, from their pages and the owner's own generations):**
- **13 aspect ratios including 9:16.** My first objection, that it was square-only, was wrong.
- Free tier: `Resolution` has exactly one option, `0.5K`; `Quality` is greyed out on `Low`.
  A 9:16 generation comes out **480×864**. Output format WebP or PNG. Output Number 1-4.
- **No watermark** on the actual downloads, despite their FAQ saying free output carries one.
  My watermark objection was wrong in practice.
- No login needed. Their FAQ claims signed-in accounts get models "up to 2K" — **never verified**,
  and it's the one thing that would lift the resolution. Worth checking.
- The result toolbar has an `HD` button. It would push 480×864 past any pixel check, but it's
  interpolation — it would satisfy our check while the art stays soft. Don't use it as a fix.

**What we changed to accept it:** `388f7ea`. `full_bleed_ok` used to box anything needing more than
1.6× enlargement, so 480×864 would have been a postage stamp on a blurred background on every shot.
The owner looked at the frames on their phone and overruled it — correctly; it's our constant, not a
law, and a 9:16 picture has nothing cropped away by filling a 9:16 frame. Now any picture already
cut to the output's shape fills the screen whatever its pixel count.

**What is still blocking, and it isn't technical:**
- raphael has **no API**, so using it from GitHub Actions means driving their website with Playwright.
- Their terms §4: free output is *"personal and other non-commercial purposes only"*, and this channel
  is aiming at monetization. I declined to build the scraper on that, four asks in, and said so as a
  settled position rather than a new objection. **A paid plan removes it** — their terms say paid
  subscribers may use output commercially — and then the automation can be built.
- Offered instead, not yet answered: a **drop folder**. The owner generates frames by hand on raphael, drops
  them in, the pipeline uses them for that Reel instead of drawing its own. No automation, no terms
  problem, and the owner picks every frame — which may be what they actually want for the first few Reels.

**If you pick this up:** don't re-argue the aspect ratio or the watermark, both of those objections
were mine and both were wrong. The resolution question is settled in the owner's favour too, by `388f7ea`.
The only open question is the licence, and it's the owner's to answer, not ours to re-litigate.

## Shipped tonight (all committed, all green)
- `ac5c59d` Stop re-downloading already-rejected pictures (`video/reject_list.py` source keys)
- `f685831` Fact checker: only `major` severity stops a Reel; build cap added
- `7fcdbb3` Gemini vision fallback so one provider can't decide quality
- `a4189e3` Judge the shot list before rendering, not the video after
- `790c74b` Drop repeated sentences; fix "Love-Love" → "lu lu" mispronunciation
- `82f1686` **Build cap no longer bins a finished Reel.** It was marking `Failed`/`Rejected` on the 6th build regardless of score — it threw away Q-20261209-192705 at **edit 8 / quality 7.5**, the best Reel of the day. Now a `Rendered` Reel keeps its status, approval and score, and is only held for the Editor.
- `388f7ea` **`full_bleed_ok` rewritten.** A picture already cut to 9:16 now fills the screen whatever its pixel count (480×864 included). The upscale limit now guards only wrong-shape pictures, where filling the frame means cropping most of it away. Owner's call, made looking at the real frames.

Tests: 465 Python, 11 Apex in `ReelDispatchTest`. Working tree clean.

## State right now (updated late 9 Dec, after the bank rebuild)
**The bank system is live** (PROJECT_CONTEXT §12e, agent v51). Owner's rules: 7 Reels in the bank, one per anime,
every slot posts from the bank, late rather than skipped. Rescue and per-slot rendering are gone.
- The first bank Reel, Q-20261209-233505 (Naruto, Itachi's crow), started 18:05 UTC. It will post for tonight's
  Night slot (22:30 IST), which the old system had silently skipped (same R-id as the old 03:00 Night slot).
- The bank fills ~2 at a time. Expect 7 by morning unless the Cloudflare drawing budget runs out.
- **Owner decision 9 Dec: AI-image work (raphael, Pollinations, paying) is PARKED.** The owner also said the channel
  is a fun, non-commercial project. The agents' mission still mentions monetization; that was not changed.
- Q-20261209-192705 (edit 8) was not restored: its topic changed during rebuilds, so the video at its URL is uncertain.

## Open decisions (owner's, not ours)
1. **raphael automation.** Owner asked four times; I declined and stated it as final: free output is
   licensed non-commercial and the channel aims at monetization, and they have no API so it means
   driving their UI with Playwright. **A paid raphael plan settles it** and then it can be built.
   Offered instead and not yet answered: a **drop folder** — owner generates frames by hand on
   raphael, drops them in, pipeline uses them. No automation, no terms problem.
2. **Pollinations key.** Free signup would show the real quest balance and let us A/B Seedream
   against FLUX-schnell on our own prompts before spending anything. Not done.
3. **Paying for better art.** ~10 character images/day: Z-Image-Turbo ≈ ₹105/mo,
   Seedream 5.0 Flash ≈ ₹500/mo, Seedream 5.0 Pro ≈ ₹925/mo. Breaks zero-paid-APIs.

## Also unresolved from earlier tonight
- **Instagram collapsed 3 Dec** (1349 views → 1, pinned 110-160 since) with **zero commits** in the
  02-04 Dec window. Not caused by anything we shipped. Both IG and YouTube have reused-content
  policies aimed at accounts posting mostly other people's media — that's the likely shared cause,
  and it's a policy, not a commit.
- **YouTube fall is NOT established.** Only the Night slot is age-matched and it's flat (336 → 342).
  The other two Reels were 11 and 14 hours old against 24-hour numbers. Channel variance is huge
  (3 views on 6 Dec between Reels that got 1205 and 1182). Clean read ~18:00 on 10 Dec.
- Offered, never started: widen the `JUST POSTED (do not repeat these)` list in
  `ShowrunnerEvents.cls:77` from 4 truncated topics to 20-30 full ones.

## Standing rules that bit us this session
- Hands-off: no code/agent/settings change and no Reel triggered without the owner's OK in-conversation.
- Verify platform facts against current official docs and cite them. Never from memory.
- Instagram/Meta calls only from GitHub Actions, never from the Mac.
- Posting limit stays: 6/24h, 90-min gap.
- No fixed strategy rules in code or agents — the agents own schedule, shows, formats. A constant
  that judges content (like the old build cap, like `UPSCALE_FULL`) is a rule in disguise.
- Commit as pratiks2003 with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Owner reads on an iPhone 13 mini: plain words, short answers, no essays.

## Suggested next step
Watch the bank fill overnight: `SELECT External_Id__c, Status__c, Anime__r.Name, Edit_Score__c FROM Anime_Content__c
WHERE Slot__c = 'Queue' AND Approval_Status__c = 'Pending'` and Agent_Activity__c actions starting "Bank".
Not done yet: the Strategist files ~60 improvement requests a day that nothing reads (Copilot fix runs 2 a day at most);
the agents report that facts found by find_facts don't reach the writer (unverified); Instagram 24 h snapshots
look wrong (0 views with 13.8 s watch time).
