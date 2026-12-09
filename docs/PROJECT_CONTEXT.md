# Senpai Secrets / InstaAgent: full project context

> This is the long-form memory of the project: what was built, why, how it fits together, every important ID and setting,
> the rules the owner set, and every incident and lesson so far. Read it at the start of a new session.
> Last updated: 29 Nov 2026. Public repo: no secrets or personal details here. Secret names only, never values.

---

## 1. What this is

An autonomous anime-facts **short-video channel** called **Senpai Secrets** (Instagram **@senpai.secrets.official**).
AI agents plan, write, edit, quality-check, post and learn from every Reel. It posts to **Instagram + Facebook Reels + YouTube Shorts**.

**The owner's goals, in their words:** "views and nothing else"; **zero intervention** ("I trust the experts"); everything in the cloud
(the Mac is not on 24/7); **zero paid APIs** (free tiers only); the owner checks the admin website once a day on an iPhone 13 mini.

**Target audience (owner, 29 Nov):** English-speaking anime fans in **India first and worldwide** for the Morning, Midday, Evening
and Carousel posts; only the **03:00 IST Night** Reel targets the **US, UK, Germany and Australia** (Western fandom). (On 28 Nov this
was wrongly recorded as US/UK/DE/AU for everything.)

---

## 2. Architecture (three planes)

| Plane | Runs on | Does |
|---|---|---|
| **Brain / control** | Salesforce org **InstaAgent** (Developer Edition, Agentforce + Data Cloud "Data 360") | Agents decide; schedules; stores every Reel, decision, score, lesson; admin website |
| **Execution** | **GitHub Actions** (repo `pratiks2003/anime-facts-automation`, public) | Research, script, pictures/clips, voice, video render, quality checks, publishing |
| **Platforms** | Meta Graph API (Instagram + Facebook), YouTube Data API | Posting, metrics, comments, trending audio |

Flow of one Reel:
1. `ReelScheduler` (Apex, hourly) creates the slot record (`R-yyyyMMdd-AM|MD|PM|NT`) ~60 min before the slot.
2. `ShowrunnerEvents.planSlots` wakes the **Planner** agent ("EVENT plan_due") → it reads the scoreboard/playbook/trends/facts and calls
   `submit_plan` (show, topic, format, brief, style, edits) → `ReelDispatchQueueable` dispatches `reel.yml` on GitHub.
   If the agent doesn't plan in time, the slot renders with the default plan.
3. GitHub `pipeline/run_reel.py generate`: plan → facts (RAG + Wikipedia ingest) → script (Salesforce Prompt Builder via Apex REST
   "studio", Cloudflare Llama fallback, template last) → pronunciations → render (`video/render.py`) → quality checks → upload →
   publish (Instagram, then Story teaser, first comment, Facebook, YouTube).
4. Quality gate holds a weak Reel → **Editor** agent wakes ("EVENT reel_held") → remake (max 2) or approve. Failures → **Ops** agent.
5. Metrics sync → **Scoreboard** scores each Reel → **Strategist** daily review (23:40 IST) tunes the **playbook**.

Older v1 architecture notes: `docs/ARCHITECTURE.md` (partly outdated - slots, writer and agents changed since).

---

## 3. Salesforce org

- **Org:** Developer Edition, My Domain `orgfarm-ddb627c69d-dev-ed.develop.my.salesforce.com` (CLI alias `InstaAgent`).
- **Admin website (LWR, login):** `https://orgfarm-ddb627c69d-dev-ed.develop.my.site.com/admin/` → `adminShell`.
- **Senpai HQ (public, rebuilt 10 Dec):** `https://orgfarm-ddb627c69d-dev-ed.develop.my.site.com/senpai/` → `senpaiHq` LWC
  → `SenpaiControlRoom.state` every 20 s (guest-safe, without sharing; it queries the bank itself because ReelQueue is
  with sharing and the guest would see nothing). Tabs: Now (verdict line, numbers, controls, how it works, schedule,
  being made, problems 24 h) / Bank (7 tiles: ready / being made / with the Editor / empty) / Posts (IG + YT numbers) /
  Agents (activity, journal). Hash URLs `#bank`, `#posts`, `#agents`.
  **Admin login on the page** (owner, 10 Dec: username `admin`; not Salesforce): `SenpaiControlRoom.login` checks
  SHA-256(key:password) in `Admin_Password_Hash__c`, returns an HMAC-signed 30-day token (`Admin_Session_Key__c`);
  8 wrong tries in 15 min lock it; "Change password" on the page rotates the key (signs everyone out).
  Switches: `Automation_Enabled__c` (everything), `Post_Instagram__c`, `Post_YouTube__c`, `Post_Facebook__c`,
  `Auto_Reply_Comments__c`. Platform switches reach `run_reel.publish` via `InstaAgentConfig.postingPolicy()`; each
  platform that is off is skipped. All three off = `ReelQueue.serveSlots` posts nothing (bank keeps filling) and a Reel
  already handed a slot goes back in the bank (`back_to_bank`). The heartbeat stamps `Bank_Heartbeat_At__c` every run
  (the guest cannot see CronTrigger). Every switch change is logged as Owner / "Owner switch".
  The old fan page (`instaPublicSite`) is no longer on the site. Privacy / terms for Google + Meta live on GitHub Pages.
- **Salesforce mobile:** "Mission Control" tab (FlexiPage `Mission_Control`, hosts `adminShell`).
- **Users:**
  - owner admin user;
  - **GitHub integration user** `instaagent.integration…@example.com` (profile "Minimum Access - API Only Integrations", permset
    `InstaAgent_Integration`) behind External Client App **InstaAgent_GitHub** (client credentials);
  - **Agent user** `senpai.showrunner.00dgk00000h7w0quae@example.com` (Einstein Agent User; permsets AgentforceServiceAgentUser,
    InstaAgent_Integration, GenieUserEnhancedSecurity (Data Cloud User), UserExternalCredential read);
  - External Client App **InstaAgent_Knowledge_Sync** (client credentials, **runs as the owner**, API scope only) - used ONLY by the
    Data 360 library sync step (GitHub secrets `SF_KB_CLIENT_ID/SECRET`).
- **Named Credential** `GitHub_API` (Apex → GitHub workflow dispatch). `GitHub_Repository__c` in settings.
- **Storage:** 5 MB data (most records = 2 KB). Nightly `DataRetention` keeps it ~1-2.5 MB (see §9). Since 10 Dec every
  growing object is bounded: agent notes are saved to `knowledge/libraries/*/notes.jsonl` by the daily knowledge job, which then
  sets `Notes_Archived_Through__c` (NotesArchivedResource); only notes up to that point past the newest 150 are deleted, and the
  libraries are built from archive + live notes. Strategy changes: judged ones go after 60 days, cap 120. Playbook is a fixed key set.

### Settings (`InstaAgent_Settings__c`, custom setting)
Automation_Enabled, Dry_Run (false = live), Auto_Approve, Two/Three_Reels_Per_Day, slot times
(`Morning_Slot_IST__c` 09:00, `Midday_Slot_IST__c` 13:30, `Evening_Slot_IST__c` 19:00, `Night_Slot_IST__c` 03:00),
**Post_Limit_Enabled (must stay TRUE)**, Daily_Post_Limit 6, Min_Post_Gap_Minutes 90, Auto_Reply_Comments, Watchlist, Trial_Reels_Enabled.
Incident: the posting limit was found OFF on 28 Nov (a Settings save); it was switched back on. Keep it on.

### Key objects
| Object | Purpose |
|---|---|
| `Anime_Content__c` | One Reel: External_Id (`R-…`), Slot, Status (Queued/Generating/Rendered/Approved/Publishing/Published/Failed), Approval_Status, Hold_Reason, `Showrunner_Directive__c` (plan JSON: show, topic, format, notes/brief, style, edits, scoreboard_at_plan), Script_JSON, Render_Report (visual_qa scores, direction score, effects, trending_audio, cover), Music_Choice, Remakes, **Performance_Index__c, Verdict__c**, Dry_Run |
| `Video_Job__c` | One GitHub run: Correlation_Id, Job_Type, Status, Stage, Run_URL, **Live_Log__c** (JSON lines streamed live) |
| `Social_Post__c` | One published post: Instagram_Media_Id, Permalink, Published_At, Views/Reach/Shares/Saves/Comments/Avg_Watch_Time_Ms, Metrics_Updated_At |
| `Agent_Activity__c` | Every agent decision/note; `Needs_Owner__c` + `Resolved__c` = the "Needs you" inbox |
| `Agent_Lesson__c` | Lessons the agents learned (area, active) |
| `Agent_Playbook__c` | The agents' own strategy settings, one row per Key (see §5) + data rows (trending_audio, audience_online_hours) |
| `Strategy_Change__c` | Every playbook change with baseline/result index; auto **rollback** if 4+ Reels score 20% worse; Kept after 8 |
| `AI_Usage__c` | AI calls per day per category (reels / comments / agents), failures + last error |
| `Anime_Knowledge__c` | Salesforce copy of the newest 300 verified facts (for `find_facts`); full set lives in Data 360 + GitHub |
| `Comment_Reply__c`, `Topic_Idea__c`, `Trend_Brief__c`, `Style__c`, `Reference_Reel__c`, `Anime__c`, `Performance_Review__c` | Comments/replies, fan ideas, research briefs, style library, learn-from-a-Reel, shows, reviews |

### Scheduled Apex jobs (cron runs in the scheduling user's time zone = Pacific; convert IST!)
- **InstaAgent Reel Scheduler** (hourly): stale-job timeouts, Scoreboard.refresh, Playbook.review (rollbacks), plan due slots,
  release posting-limit waits, **nudge undecided Reels** (40 min → re-wake Editor; 40 min later → post best version unless a
  fact problem), daily review at IST hour 23.
- **InstaAgent Queue Release 05/15/25/35/45/55** (`ReelQueueRelease`, 6 jobs - Apex cron takes one integer minute, no lists):
  publishes a banked Reel the moment its slot arrives, so the team's chosen minute is honoured to within ten.
- **InstaAgent Comments :05/:20/:35/:50** (`CommentsScheduler`): "full" comment run every 2 h, "recent" every 15 min while a Reel is < 2 h old.
- **InstaAgent Data Cleanup** (`DataRetention`, 01:20 IST).

---

## 4. The agents (Agentforce "Senpai_Showrunner", Agent Script)

File: `force-app/main/default/aiAuthoringBundles/Senpai_Showrunner/Senpai_Showrunner.agent` (active **v30**, see 12b / 12c).
Router `showrunner` → subagents. Every agent has a long expert-persona playbook of instructions (all scenarios).

| Subagent | Woken by | Owns | Main actions |
|---|---|---|---|
| **Planner** | `EVENT plan_due` | what each slot becomes | get_scoreboard, get_playbook, get_trends, get_recent_reels, get_lessons, search_knowledge, find_facts, get_editor_capabilities, **submit_plan**, request_improvement |
| **Editor** | `EVENT reel_held` (+ nudges) | held Reels | get_reel_report, **remake_reel** (max 2, style+edits), **decide_reel** (approve only - no owner holds), notify_owner, record_lesson |
| **Ops** | `EVENT reel_failed` | failures | get_reel_report, get_system_health, ops_action (retry/notify), remake_reel, request_improvement |
| **Strategist** | `EVENT daily_review` 23:40 IST | playbook + system health | get_scoreboard, get_playbook, **update_playbook**, retire_lesson, request_improvement, notify_owner |
| **Insights** | owner questions (site "Ask the Showrunner") | answers only | read-only tools (cannot change settings) |

Hard-won agent rules (in the instructions): act in the same turn (never "next I will…"); only claim actions actually performed;
keep the Planner's show in remakes unless the show itself is the problem; last remake must change angle on a repeated problem
(the pipeline can't follow "if X then switch"); never call a loser a winner (submit_plan returns the real scoreboard record and refuses
DROPPED shows); quote evidence; day slots + Carousel = India + worldwide, Night slot = prime Western slot; never tell the owner to "add facts" (= exhausted show → switch).

Apex actions live in `classes/Showrunner*.cls` (+ `Scoreboard`, `Playbook`, `AiBudget`, `DataRetention`).
**Every new invocable/REST class must be added to `InstaAgent_Integration` classAccesses** (else 403 / agent can't call it).

**Knowledge:** Data 360 library **Senpai_Knowledge** (id `1JDgK000009eCJpWAM`, SFDRIVE, one .txt per show) → retriever action
target `retriever://File_Senpai_Knowledge_1Cx_W0q17064c29` (source `File_Senpai_Knowledge`, input `searchText`, output `results`).
Refreshed by `tools/sync_knowledge.py` (API v67+ `einstein/data-libraries/{id}/files`) after every render + daily (`knowledge.yml`).

---

## 5. Scoreboard, playbook, self-improvement

- **Performance index** = 0.6 × views/median + 0.4 × watch time/median (30-day medians, posts ≥ 12 h old). 1.00 = normal for this account.
  **Carousels** are scored only against other carousels: 0.6 × views/median + 0.4 × (saves + shares)/median (no watch time for carousels).
  Winner ≥ 1.25, Loser ≤ 0.75, "Too young" < 12 h. Evidence grouped by show/format/slot/effect/style/audio/planner; drop rule;
  fact inventory per show (THIN / RUNNING DRY).
- **Playbook keys** (Strategist-tunable, validated ranges, logged, auto-rollback): explore_share, drop_after_losers, drop_hours,
  slot_times (Morning/Midday/Evening/Night ≥ 3 h apart; Carousel HH:mm or "off", ≥ 90 min from every Reel slot; partial changes
  merge), style_defaults, focus_shows, avoid_shows, format_mix, hook_rules,
  trending_audio_share (0.7), comment_ai_daily_budget (60), clip_accounts.
- As of 29 Nov: Strategist set focus_shows = ["One Piece"], avoid_shows = ["Fool Night"].
- Owner decisions recorded as lessons: India + worldwide on day slots, US/UK/DE/AU on the Night slot, 4 Reels a day. **30 Nov:
  the Strategist may move ANY slot (Night included) to where engagement / active followers are** (n >= 4 per slot or audience
  hours; one slot_times change per 3 days). Night gets a fair test first: 4 Reels in proven formats only.

---

## 6. GitHub side

### Workflows
| Workflow | Trigger | Does |
|---|---|---|
| `reel.yml` | dispatched by Salesforce | generate + render + gate + publish; commits new facts + learned pronunciations; facts/library sync |
| `publish.yml` | dispatched on approval | publishes an already-rendered Reel (+ story, first comment, FB, YT) |
| `metrics.yml` | cron 07:17/12:17/18:17 IST + manual | YouTube Shorts views → Anime_Content__c.YouTube_Views__c (videos.list, needs secret `YT_API_KEY`); Instagram metrics → Social_Post; growth daily (trending audio list, audience hours) when > 20 h old; health check once a day |
| `comments.yml` | **dispatched by Salesforce** (mode full/recent); GitHub cron every 4 h as backup | Community Manager replies |
| `research.yml` | cron ×3/day | trends (AniList, ANN, Crunchyroll news, Bluesky, Wikipedia pageviews, watchlist) → Trend_Brief |
| `knowledge.yml` | daily + manual | facts → Anime_Knowledge__c (newest 300) + Data 360 library |
| `fact-topup.yml` | cron Sunday 11:07 IST + manual | `pipeline.fact_topup`: top 3 shows by avg Performance_Index (≥ 1.0, ≥ 2 scored Reels, 30 days) → up to 2 new quote-verified Wikipedia pages each (max 6 LLM calls), commit knowledge/, sync library |
| `ig-check.yml` | manual only | ONE read-only Instagram call (access check) |
| `analyze.yml`, `render-sample.yml`, `python-tests.yml` | manual / push | learn-from-a-Reel, sample render, tests |

**GitHub cron is unreliable for this repo** (runs skipped or hours late) → anything time-critical is triggered by Salesforce.

### Secrets / variables (names only)
Secrets: `IG_ACCESS_TOKEN` (system user **senpai-publisher**, never expires), `FB_ACCESS_TOKEN` (same system user, Page perms),
`SF_CLIENT_ID/SECRET` (integration user), `SF_KB_CLIENT_ID/SECRET` (knowledge sync, owner), `YT_CLIENT_ID/SECRET/REFRESH_TOKEN`,
`GEMINI_API_KEY`, `CF_ACCOUNT_ID`, `CF_API_TOKEN`, `GOOGLE_CSE_*` (optional). Vars: `SF_DOMAIN`, `IG_USER_ID` (17841471589322732),
`IG_LOGIN` = unified, `FB_PAGE_ID`. Local `.env` has IG/CF/Gemini only (never call Instagram from the Mac).

### Python packages
- `pipeline/`: run_reel (orchestrator), planner, writer, studio (Agentforce prompt calls), news, ingest, metrics, comments, growth
  (trending audio, first comment, story teaser, search captions), health, live_log (streams events to Live_Log__c).
- `video/`: render, cinematic (renderer + 13 per-scene effects + stable 2-3 word captions), editing (capability manifest →
  `EditorCapabilities` static resource via `python -m tools.export_capabilities`, a test enforces sync), style (Style Spec + clamps),
  visual_qa (Gemini: visual QA, **pre-render picture vet**, clip editor, direction score; Cloudflare vision fallback), image_check
  (local CLIP inspector), clips (official-account clips), official_accounts (Wikidata Instagram handles), tts (Kokoro/Aura +
  pronunciations), **align** (faster-whisper word timings), pronounce (Gemini learns name pronunciations), audio_library, cover, etc.
- `integrations/`: instagram (Graph API: publish, Audio API, stories, comments, insights), facebook (Reels cross-post + status),
  youtube (Shorts upload), salesforce (client credentials REST).
- `tools/`: sync_knowledge, export_capabilities, youtube_auth (one-time OAuth → gh secrets), deploy_prompts, build_audio_library.
- Tests: `python -m unittest discover -s tests` (~175).

---

## 7. Platforms - facts verified against official docs

**Meta app** "senpaisecrets Token" (App ID `1120427770900158`), **Development mode**, business portfolio "Senpai Secrets".
System user **senpai-publisher** (ID 61596881286868) has Full control of the app, the Instagram account and the FB Page.
@senpai.secrets.official is an Instagram tester on the app.
- Own-account use needs only **Standard Access**: no Business Verification, no App Review (Meta docs). Meta's AI support claimed
  otherwise - it was wrong.
- **Instagram Audio API** (`GET /ig_audio`, attach via `audio_configuration` with `video_url` only): licensed tracks, no preview,
  no start point; trending list is regional (India) → mood searches preferred.
- **Development mode → Facebook Reels are visible only to app-role users** ("draft"/manual share). Switching the app to **Live**
  would fix it (not done yet; wait for stable days). The status check now logs Facebook's real publish_status.
- Reposting others' videos: Meta policy forbids republishing other users' content; Instagram demotes unoriginal-content accounts
  (Apr 2026). Hashtag search needs App Review and omits video URLs for copyrighted audio. **Clips only from official accounts.**
- Rate limits: IG 100 API posts/24 h; FB Reels 30/24 h. Our own guard: 6/24 h, 90 min gap.
- **Carousels** (Content Publishing docs, checked 29 Nov): child container per image (`image_url`, `is_carousel_item=true`) →
  `media_type=CAROUSEL` + `children` → `media_publish`; max 20 items; **JPEG only**, 8 MB, aspect 4:5-1.91:1, width 320-1440,
  all cropped like the first image; `image_url` must be public (no direct upload for images); a carousel = **1 post**; no audio
  option. The page states the limit as both 50 and 100 posts/24 h. Insights for FEED media: views, reach, saved, shares,
  total_interactions, likes, comments - **no ig_reels_avg_watch_time**; "Insights data is not available for any media within an album".

**YouTube** project **senpai-shorts** (OAuth Desktop client, app "In production"/unverified, scope youtube.upload only).
- **No audit needed** for public uploads; `videos.insert` = 1 unit from a 100 uploads/day bucket (YouTube API team email).
  Studio upload default is Public. Downloading YouTube videos is forbidden by YouTube policy (no Shorts as clip source).

**Gemini** free tier: Flash-Lite is the workhorse (Pro has no free quota, Flash 429s, 503s common). **Cloudflare Workers AI**:
Llama fallback writer, Llama vision fallback, Aura-2 TTS (free daily allocation often exhausted → Kokoro).
**GIPHY/Tenor:** not usable (GIPHY forbids storing/commercial; Tenor closed to new clients Jan 2026).
**Salesforce AI:** no published daily cap for Developer Edition; we count calls ourselves (`AiBudget`).

---

## 8. The video product

- 4 slots/day IST: **03:00 Night** (US/UK/DE/AU prime), 09:00, 13:30, 19:00 (India + worldwide). Formats: Fact, Backstory, Fan Theory, Hidden Details,
  Who Would Win, Ranking, Quiz, What If, Behind the Scenes, Why It's Trending, Just Announced, Hype Check, This Week's Drops, Season Preview.
- Cinematic style: full-bleed shots, beat-synced cuts, grading, transitions; **captions = stable 2-3 word phrases**, spoken word
  highlighted (one-word mode retired by the owner).
- Voice: Kokoro (am_fenrir etc.) at **1.1×** (max 1.15), sentence breaths 0.18 s; Aura first when quota allows; **word timings by
  faster-whisper tiny.en** (fallback: length-based); **dub-style pronunciations** in `assets/pronunciations.json` (Luffy "Loo-fee",
  Asta "Ah-stah"…; Gemini adds new names per script, committed back).
- Pictures: wiki scenes, Fandom galleries, AniList, trailer stills; CLIP inspector (photos/text/logos/merch/game/NSFW, dedupe within +
  across Reels); **Gemini pre-render vet** (wrong character, other main characters in one-character briefs, crossovers, live action).
- Clips: official show accounts (AniList + Wikidata), studios (Wikidata, caption must mention show), 5 distributors, agent list;
  Gemini clip editor rejects game/3D/live action, wrong character, off-brief.
- 13 agent-directed effects: impact_text, versus, freeze, rank_badge, bw, red_tint, blue_tint, letterbox, zoom_punch, glitch,
  flash, shake, slow_zoom. Unsupported asks → "Feature request".
- Music: licensed library (CC) + **trending Instagram audio** for ~70% (voice-only cut `{cid}-voice.mp4` + audio_configuration;
  fallback library cut). Story teaser `{cid}-story.mp4` (8 s hook + banner). First-comment question. Search caption (show name in line 1).
- Quality: Gemini visual QA rounds (edit score, direction score), fact checker, gate; "not publishable" if no cited verified facts.

**First-time-right design (30 Nov, "judge before you render, render once")** - before: ~3 renders per post, 25 of 33 holds were
pictures / polish, and the edit score did not predict views (a 5/10 Reel scored 4.1x).
- Script gate before render (`script_gate`: director < 8 or fact flag -> one in-run revision, better version kept). The flow no
  longer holds on Quality_Score; only QA_Issues hold.
- Pictures: pre-render vet uses the final judge's rules (covers, title posters, chapter pages, repeats, filler); CLIP "cover"
  labels; wiki SKIP for Volume/Chapter/magazine files; the after-render check tags cheap shots (cover/framed/filler/repeat)
  which are swapped in the same run.
- **Reject list** `video/reject_list.py`: dHash fingerprint + reason + scope (global, or per subject for "wrong character"; a
  Nami picture rejected for Zoro stays allowed for Nami; "shows" remembers who is in it). One JSONL per run in
  `assets/rejected_pictures/`, committed by reel.yml; the Inspector checks it first.
- Hard-only holds: facts, wrong show/character/unsafe shots, too short/long (min 80 words), missing images, unchecked. Edit
  score is advisory. Out of remakes -> `ShowrunnerEvents.finishOutOfRemakes` posts the best version (or skips on facts).
- Remake modes (`remake_reel.mode`): reshoot (same script, new pictures), rewrite, replan; the Planner's brief/hooks/share
  reason survive (`fix_notes` on top). Edits can target a scene number ("4"); invented role/effect names are mapped.
- Plans carry **three hooks** (hookVisual, hookText, hookSpoken) + **shareReason**. Quiz = **Guess Who** ("hide" effect on
  clues, flash + zoom on the reveal). Tests judged by the scoreboard: voice (`style.voice_gender`, by_style) and hashtags
  (playbook `hashtag_share` 0.5, by_hashtags). Creative Strategist skipped when a plan exists; `style_defaults` applied in code.
- Planner sees `data.competitor_top_posts` (watchlist breakouts, times_normal >= 1.5) and `data.audience_demographics`.
- Strategist owns ALL slot times (owner, 30 Nov): 4 Reels/day, move any slot by engagement / active followers; Night gets a
  fair test (4 Reels in proven formats).
- No YouTube downloads (trailer download removed; YouTube's thumbnail stills only).
- Public read-only **Status** page: `/senpai/#status` (no login). Since 1 Dec it is a full read-only mirror of the admin
  site (`#admin` too): `PublicAdminMirrorController` (12 cacheable read methods, the only new guest class) + `pm*` LWCs.

**1 Dec additions**
- **Rank-then-pick pictures** (`video/picture_ranker.py`): `resolve_shots(pool=3)` collects ~3 candidates per shot; one
  checker call over numbered contact sheets returns shows / fit 0-10 / cheap per picture; each scene gets its best (nothing
  below 4); picture memory `assets/picture_memory/` (fingerprint -> what it shows) -> playbook data `picture_inventory`.
- Wide pictures >= 900 px tall fill the screen and pan across (`style.landscape` pan | framed); small ones stay framed.
- `Features__c` why-it-won tags (hook type, length, share, voice, tags, hooks3); scoreboard `by_feature` + `tests` with
  verdicts (n >= 6 per arm, winner at +15%). Playbook `active_tests` (max 2) = the Strategist's experiment manager.
- Playbook `edit_aliases`: the Strategist maps new role / effect names itself (no code).
- **Copilot fix** (`copilot-fix.yml`, `CopilotFixDispatch.cls`): every new "Request Improvement" starts GitHub Copilot CLI
  (owner's Copilot Free plan, secret `COPILOT_GITHUB_TOKEN` = fine-grained PAT with Account permission "Copilot Requests").
  Python-only changes (.github/, force-app/, assets/, requirements reverted); our tests run; the PR AUTO-MERGES (owner chose
  this 1 Dec) when tests pass, no test is removed and <= 400 lines changed, else it waits. Max 2 a day. Copilot never sees the repo write token. Proven 1 Dec (PR #1). The cloud
  "assign issue to Copilot" agent is NOT in Free. Setting "Allow GitHub Actions to create and approve pull requests" is ON
  (owner enabled it 1 Dec).
- `ResearchDispatch`: Salesforce starts research.yml 61-150 min before each Reel slot (GitHub cron ran 8 h late); first run
  of the day full, later ones `--light` (no Instagram calls).
- YouTube Shorts views on the Reel record (`YouTube_Video_Id__c`, `YouTube_Views__c`; needs secret `YT_API_KEY`);
  weekly `fact-topup.yml` for the top 3 shows.
- Regressions fixed: remake NullPointerException (no show given), carousel posting needed PIL in publish.yml.

**Daily image carousel** (`pipeline/carousel.py`, slot `Carousel`, id `R-yyyyMMdd-CR`, default 21:00 IST, time = playbook
`slot_times.Carousel`, owned by the Strategist; "off" pauses it). The Planner plans it like a Reel (list formats, India + worldwide).
GitHub `reel.yml` routes slot Carousel to the carousel job: facts (same planner, verified only) → slide text (LLM chain, template
fallback; every slide cites a fact id) → pictures (same sources + CLIP inspector, never reused) → 1080×1350 JPEG slides (cover,
4-6 fact slides, "save + follow" slide) → Gemini checks all slides (score < 7 or unchecked → QA issue → gate holds → Editor; one
automatic picture-swap round for bad slides) → slides uploaded as release assets `{cid}-sNN.jpg` (public URLs) → posting guard →
`publish_carousel` → first-comment question. No Story/Facebook/YouTube for carousels. Editor-approved carousels post via
`publish.yml` from `Render_Report__c.slides`.

---

## 9. Safety nets and limits
- Posting: 6/24 h, 90 min gap (code + settings); Meta "access blocked" → stop immediately, no fallbacks.
- No owner holds: Editor remakes ≤ 2 then approves; nudge safety net covers **all scheduled slots incl. Night**.
- AI budget: comments capped (60 calls/day, playbook), Reels/agents never capped; failures recorded to learn the org's real limit.
- Storage: nightly cleanup (reels/posts > 120 d, notes/replies/ideas > 30 d, jobs > 14 d, AI usage > 60 d, briefs > 14, facts
  not refreshed in 30 d), recycle bin emptied, 80% warning to "Needs you". Health card shows storage + AI usage.
- Health: daily Instagram read; `ig-check.yml` for a manual single read.

---

## 10. Owner rules (follow these)
1. **Hands-off mode:** don't change code/settings/agents or trigger anything without the owner's OK, except critical breakage
   (and then tell them first). Never post/approve/re-trigger Reels by hand unless the owner explicitly asks in that message.
2. **Verify platform facts** (Meta, YouTube, Salesforce, GitHub, Google…) against current official docs before stating them; cite them.
3. **Instagram/Meta calls only from GitHub Actions**, never from the Mac. Minimise extra Instagram calls.
4. Commits as **pratiks2003** (repo-local config) with the `Co-Authored-By` trailer. Don't commit secrets. Public repo.
5. No piracy/streaming-site scraping, no YouTube cookies/proxies, no reposting other creators' content.
6. Answer questions directly; don't start tool work when only asked a question. Explain in plain words; the owner reads on a phone.
7. Brand: fun, catchy, confident; facts must be true; no AI tag / sources on the video.

---

## 11. Runbooks
- **Deploy Apex:** `sf project deploy start -o InstaAgent -d <files> --test-level RunSpecifiedTests -t <Tests…>` (each deployed
  class needs ≥ 75% from the listed tests; PromptRunner needs PromptRunnerTest + ScriptStudioTest etc.).
- **Agent:** edit `.agent` → `sf agent validate authoring-bundle -o InstaAgent --api-name Senpai_Showrunner` → `sf agent publish
  authoring-bundle …` → `sf agent activate -o InstaAgent --api-name Senpai_Showrunner --version N --json` (always pass `--version`,
  otherwise it hangs). Instruction continuation lines: 14/16 spaces.
- **Site:** deploy LWC → `sf community publish -n "InstaAgent Admin" -o InstaAgent` (public site: "Senpai Secrets").
- **Editor capabilities changed:** `python -m tools.export_capabilities` + deploy `staticresources`.
- **Restart a slot (only when the owner asks):** set the Reel Queued / clear directive / Remakes 0, then `ShowrunnerEvents.planSlots`.
- **Scheduled Apex cron:** compute in the scheduling user's time zone (Pacific), see `DataRetention.schedule()`.
- **GitHub Pages** (`gh-pages` branch): homepage, privacy (`#deletion`), terms - used by Google/Meta app settings.
- Meta "API access blocked": check developers.facebook.com app Alerts / Required actions; a fresh system-user token fixed it on 28 Nov.

---

## 12. Timeline of the project
- **24 Nov:** Phase 1 (schema, BM25 RAG, AniList trends); new IG account; video engine (Kokoro, typography); first manual Reel.
- **25 Nov:** v2 renderer (cinematic), Style library, Creative Strategist, research, learn-from-a-Reel, licensed music; Gemini visual QA.
- **26 Nov:** first **Meta block** (test bursts from Mac + GitHub) → rule: IG only from GitHub, spacing guard.
- **27 Nov:** Fool Night ×4 problem → variety rules; posting limit setting; Reddit dropped.
- **28 Nov:** real Agentforce Showrunner (Editor/Ops/Insights) → Data Cloud knowledge → Planner, no holds, booming shows may repeat →
  editor effects + capabilities → scoreboard/playbook/Strategist/rollbacks → Mission Control → growth levers (trending audio,
  first comment, story, FB, YT) → mobile-first admin site + Live "agent brain" → second **Meta block** after FB setup, fixed with a
  system-user token → first full 3-platform Reel (Black Clover, trending audio "Open Air") → Night slot + US/UK/DE/AU targeting.
- **29 Nov:** Night Reel stuck (safety net skipped Night; Editor claimed approval it didn't do) → fixed; pre-render picture vet;
  more official clip sources (Wikidata) + stricter clip editor; comment scheduler on Salesforce; AI budget; voice/caption overhaul
  (whisper timings, 2-3 word captions, 1.1×, pronunciations); storage cleanup; facts kept in Data 360. Audience corrected to India +
  worldwide (Night slot = US/UK/DE/AU). **Daily image carousel** built (agent v22).

## 12b. 7 Dec 2026: the agents own the channel (agent v29)
- Owner direction: no hard-coded strategy. Mission in the agent's system instructions (owner's words): build a channel people
  love and keep coming back to; learn likes / dislikes from comments, shares, saves, watch time, follows, swipe-aways;
  monetization is a milestone, not the finish line. Platform facts (YPP thresholds, originality review, AI disclosure, Meta
  burst blocks) are given as knowledge, not rules. Everything the audience sees must feel fan-made ("stop using ai bro" comment).
- Only fixed: posting ceiling 6/24 h, 90 min apart; stop on Meta "API access blocked"; true facts; no piracy / reposting.
- Code: Playbook validates shape only + the ceiling (no ranges, no max list sizes, any active_tests); **no automatic rollback**
  (review() only measures); submit_plan no longer refuses DROPPED shows (label = evidence). Schedule = playbook slot_times,
  any slot "off", new `Extra` Reel slot (`Extra_Slot_IST__c`, id suffix EX); Two/Three_Reels_Per_Day no longer gate slots.
  Remake cap (2) kept as a runaway guard.
- New: `pipeline/mission.py` (metrics.yml step) -> playbook data row `mission_progress` (YouTube channel + Analytics: subs,
  90/365-day views by content type, daily series, per-Short retention; IG followers = 1 call; IG daily totals from Salesforce;
  120-day history). Agent actions `get_mission_progress` (ShowrunnerMissionProgress) and `get_audience_voice`
  (ShowrunnerAudienceVoice: comments + our replies + fan ideas). Website Growth tab -> "Mission" view (admin + public mirror).
- YouTube token re-issued 7 Dec with youtube.upload + youtube.readonly + yt-analytics.readonly + youtube.force-ssl
  (`tools/youtube_auth.py`); `yt-check.yml` = manual read-only check of scopes + one stats read. YT_API_KEY not needed.
- Prompts (Script Writer, Caption Writer, Community Manager): fan voice, no stock AI phrasing, never call a fan's newer canon
  fact a "theory", never deny AI if sincerely asked.
- **YouTube comment replies** (`pipeline.comments.run_youtube`, full comment runs): commentThreads.list per recent Short (1 unit),
  comments.list for long threads (1 unit), comments.insert under the top-level comment (50 units; quota 10,000/day). Includes
  replies under OUR replies (in_reply_to = what we said) - a conversation. Comment_Reply__c.Platform__c / Content__c (Reel).
- **YouTube index** (`Scoreboard.scoreYouTube`, YouTube_Index__c): 0.6 x views / median + 0.4 x avg view % / median (Shorts,
  30 days, 12 h+). Per-Short avg view % / seconds written by pipeline.mission (YouTube_Avg_View_Pct__c / _Seconds__c).
  Groups show yt_avg_index + yt_n next to avg_index; get_recent_reels / get_reel_report include the YouTube numbers.
- Not built yet: reading replies under our replies on Instagram (Meta docs could not be verified).

## 12c. 8 Dec 2026: self-sufficient agents (agent v30)
- **Four agent libraries in Data 360** (SFDRIVE, ids in `knowledge/libraries/libraries.json`): Senpai_Craft (how to make great
  Shorts/Reels), Senpai_Platforms (verified platform rules, each with URL + date), Senpai_Learnings (what worked/failed for us),
  Senpai_Audience (what fans like/dislike). Seeds = `knowledge/libraries/<Library>/*.txt`. The agents grow them with
  **add_knowledge** (`ShowrunnerAddKnowledge` -> Agent_Lesson__c with `Library__c` + `Topic__c`); `tools/sync_knowledge.py`
  uploads seeds + notes (one `agent-notes-<topic>.txt` per topic; lessons without a library -> Senpai_Learnings; retired notes
  drop out). First upload to an empty library = POST `/indexing` (builds the retriever), later = `/files`. Search actions
  search_craft / search_platforms / search_learnings / search_audience (retriever targets in the .agent file).
  Library notes are excluded from the pipeline's lesson prompts and get_lessons (`Library__c = null` filter).
- **journal** (`ShowrunnerJournal`, playbook row `journal`, newest first, <= 30k chars): the agents' thoughts, plans,
  predictions and results. Shown on the website Mission view (admin + public mirror) with upcoming check-ins.
- **schedule_check_in** (`ShowrunnerCheckIn`): Agent_Activity__c "Check-in" (Resolved = false, Details JSON with due). The
  hourly ReelScheduler wakes due ones (max 3 per tick, max 30 open, <= 14 days ahead: AI-budget guards) with
  "EVENT check_in for the <Agent> ..."; the router sends it to that agent.
- **run_job** (`ShowrunnerRunJob`): research, research_light, metrics, comments, fact_topup, knowledge_sync, analyze_reel (creates
  a Reference_Reel__c -> analyze.yml). Burst guard on Instagram jobs (research, metrics, comments): 120 min apart, max 4 agent-
  started per 24 h.
- **submit_plan** takes prediction, youtubeTitle, youtubeDescription, youtubeTags (directive `prediction`, `youtube`), and books a
  Planner post-mortem check-in ~26 h after the slot. `integrations/youtube.shorts_metadata` uses the directive's YouTube fields.
- Instructions rewritten step by step (Planner 494 -> 873 words, Strategist 321 -> 651, Editor 724 -> 824, Insights 173 -> 215):
  remember (journal) -> measure -> listen -> search libraries -> decide (hook / payoff / share / exploit-explore / prediction) ->
  YouTube metadata -> submit -> journal; post-mortems feed Senpai_Learnings. Backup of v29: none in repo (git history).
- **Trend ranking without a fixed show list** (owner, 8 Dec: "it keeps uploading the same show"): `research/fusion.py` no
  longer has MAIN_SHOWS or the 1.35x fame / 1.2x known-show boosts; score = heat x (1 + 0.15 x sources agreeing). New source
  **youtube**: `research.run_research.youtube_signals` (3 searches + 1 videos.list per run, via YT_API_KEY or our YouTube
  sign-in; search.list has its own 100-calls-a-day allowance per developers.google.com/youtube/v3/determine_quota_cost).
  Agent v31: the Planner is told any anime can be planned (the pipeline tops up facts from AniList + Wikipedia itself).
- **Peak hours** (`pipeline/audience_hours.py`, metrics.yml step, no extra API calls): each metrics run's view counts
  (Instagram Social_Post__c.Views__c, YouTube_Views__c) vs the previous run's; the gain is spread over the IST hours in
  between and divided by post-hours observed -> index per hour ("all" and "settled" = posts > 24 h old), decay 0.98 per
  run. Data row `audience_hours` (agents: get_playbook data.audience_hours, raw `state` stripped); HQ page "When fans
  watch" chart. YouTube APIs have no hour-of-day data (finest = day, Pacific time; checked 8 Dec). Agent v32.
- **Variety / "does it look templated?"** (owner, 8 Dec: agents must try different things; YouTube inauthentic + reused content
  rules, quoted in `knowledge/libraries/Senpai_Platforms/youtube-originality.txt`). Planner step 4 f/g (compare with recent posts,
  change something real, what does it add beyond Wikipedia) and Strategist step 2b (last 10 posts as a reviewer). get_recent_reels
  now returns `look` per Reel (style, effects, hook text, YouTube title). Agent v33.
- **Search the Web** (owner, 8 Dec: open web, no domain limits). Since v40 all five subagents (Planner, Strategist, Editor, Ops,
  Insights) have `search_the_web`, the Salesforce
  standard action (`source: "EmployeeCopilot__WebSearch"`, `target: "standardInvocableAction://webSearchStream"`, input
  `searchQuery`, outputs `webSearchSummary` + `citationSources`; definition copied from Salesforce's forcedotcom/sf-skills
  sales agent). Default provider You.com; no siteFilter. Web text is not a verified fact: scripts still use verified facts.
  It is not exposed in REST `/actions/standard`; publish validation is the only check. Agent v35 (v34 = same action, no
  instruction lines).
- **Models** (owner, 8 Dec: "use Claude where it works best"; chosen from A/B tests, all Standard tier = same cost as GPT-4.1):
  - Agent (v39): default `sfdc_ai__DefaultOpenAIGPT61Terra` (GPT-6.1 Terra: thorough, follows instructions); Strategist
    `sfdc_ai__DefaultBedrockAnthropicClaude55Sonnet` (a second model family audits the GPT agents' work; obeyed read-only,
    checked the scoreboard before suggesting a show, refused to act on bad data).
  - Prompt templates: Script Writer, Caption Writer, Community Manager = Claude Sonnet 5.5 (better fan voice, refuses to
    write without facts); the other 9 = `sfdc_ai__DefaultGPT54` (strict JSON; Fact Checker on another family than the writer).
  - NOT available in this org: every Advanced-tier model (Opus 5.5, GPT-6.1 Sol, GPT-6 Sol/Astra, GPT-5.5, Gemini 4 Carbon)
    fails at runtime ("Live Chat support is currently unavailable" canned reply, LLM step empty in ~30 ms). Templates
    reject GPT-5.6/6.1 at deploy ("Invalid PrimaryModel reference"); GPT-5.4, Claude 4.6-5.5 Sonnet and Gemini 4 Argon deploy.
  - Model names: developer.salesforce.com/docs/ai/agentforce/guide/supported-models.html. The agent validator accepts ANY
    name and traces never show the model; proof = a fake name fails in preview. Test templates with `aiplatform.ModelsAPI`.
  - Speed: the script chain went from 13 calls / 68 s (GPT-4.1) to ~19 calls / 203 s, so Apex REST calls now wait 600 s
    (integrations/salesforce.py; data calls 180 s). tools/deploy_prompts.py now also treats a <primaryModel> change as new content.
- **HQ "Waiting for you"** (8 Dec): open pull requests in the Live tab's "Needs you" card with review state (Needs review /
  Approved → "Merge it" / Changes asked) and a link to GitHub. No approve button on HQ itself: the page is public with no login.
  `pipeline/pull_requests.py` (read-only: PR list + reviews per PR) writes data row `open_prs`. It runs in prs.yml on
  pull_request_target (opened/closed/reopened/draft changes; runs main's file, never PR code) and after every "Copilot fix" run
  (bot-opened PRs fire no PR events), and as the last step of comments.yml.
- **Comment replies check the web** (v40): Community_Manager flags a `research` query (max 3 per batch) for theories or
  questions the Reel doesn't settle; CommunityResource asks the Insights subagent (read-only message) to search_the_web,
  then reruns the template with the `evidence`. Unconfirmed = "debated / fan theory"; "unclear" = no guessing.
- **YouTube covers** (8 Dec, owner spotted it): we never called `thumbnails.set`, so every Short used a frame YouTube chose.
  `integrations/youtube.set_thumbnail` now waits for `processingDetails.processingStatus == "succeeded"` (official Shorts
  requirement) and posts the designed cover as the raw body; `set_thumbnail_from_url` does the same from the release asset
  for the publish-an-approved-Reel path. Max 50 MiB, 9:16 recommended for Shorts.
  Custom thumbnails are an INTERMEDIATE channel feature (support.google.com/youtube/answer/9890437: the "Custom thumbnails"
  row sits under Intermediate, unlocked by phone verification) - enabled on this channel since 8 Dec, so no wait. 403 =
  not verified; 429 = the daily per-channel thumbnail limit (lower on intermediate access, resets in 24 h). ADVANCED access
  (ID verification submitted 8 Dec, review ~24 h) adds: apply for monetization, A/B testing of titles and thumbnails,
  clickable links, Related Video on a Short, pinned comments, chapters, multi-language, and higher daily limits. Note for
  later: thumbnails.set answers 403 while a video has an active thumbnail A/B test running.
  All three tiers are Enabled since 8 Dec. The 27 Shorts published before the fix are backfilled by `pipeline/youtube_covers.py`,
  a step in metrics.yml: five per run, newest first, stops on 429, and a new `YouTube_Cover_Set__c` flag means no Short is
  paid for twice (publish-time covers set it too, via `youtube_covers.mark`).
- **Covers and titles are a test the team runs** (8 Dec). YouTube's own Test & Compare is Studio-only: it is not in the Data
  API resource list (Thumbnails has exactly one method, `set`), and the Analytics API has no thumbnail impressions or CTR
  metric (`impressions` is now `adImpressions`; the only CTR metrics are card/annotation ones). So the test runs across posts
  instead, on the framework that already existed. `video/cover.py` builds three layouts - `bottom` (title over a bottom fade,
  our old and only look), `top` (title at the top, clear of YouTube's own Shorts title overlay) and `block` (picture on the
  upper 68%, a solid themed block carrying the title). Every Reel is tagged `cover=<layout>` and `yttitle=<shape>` in
  `Features__c`, so Scoreboard.tests() turns them into arms with no extra code. The Strategist declares `{"name":"cover",
  "arms":[...]}` or `{"name":"yttitle"}` in the playbook `experiments`; `cover_style_for` then assigns arms from a hash of the
  Reel id (even fill, same Reel always the same arm). The Planner may still set `coverStyle` for one Reel, and with no test
  declared nothing changes. Judge on yt_avg_index - Instagram's signal weight is ~0.17. Agent v45.
- **We draw our own frames now** (owner, 8 Dec: "let's go all out", after asking what would make our Reels count as
  original). On 3 Dec Instagram reach fell from ~1,100 a Reel to our own follower count (128) and stayed flat on every
  Reel since - 114-162 views, 106-136 reach, identical enough to be account-level. That is precisely what Instagram's
  Original Content Guidelines describe: an account posting mostly unoriginal media stops being recommended to
  non-followers but keeps reaching its own. YouTube was untouched (Shorts still 600-1,200), so it was not the content
  failing everywhere. Our Reels were a slideshow of Fandom screenshots and AniList key art with a zoom, a headline and
  a TTS voice over the top - the most duplicated images on the internet for any show, and Instagram only recommends the
  first copy of a duplicate.
  **The cause was a budget bug, not a design choice.** `imagegen.DEFAULT_MODEL` was `flux-2-klein-9b` at ~1,364 Neurons
  a portrait: one ten-shot Reel would have spent 136% of the account's whole free day, so generation silently lost and
  wiki art won nearly every frame. Default is now `flux-2-klein-4b` (~103), which makes a fully drawn Reel cost ~1,030 -
  about nine a day against a posting ceiling of six. schnell dropped from 8 steps to 4 (it is distilled for 1-4).
  What changed: `gather_media` draws first and falls back to fetched key art only when it cannot draw; `draw_extra_art`
  spends the Reel's budget on the Director's own per-shot prompts, so the whole Reel is drawn rather than one frame in
  ten; `resolve_shots` takes an `ai_pool` tried before anything fetched (drawn art still has to pass the inspector -
  original and wrong is not better than fetched and right); the carousel `PicturePicker` draws its slides too, which
  were the worst case we had and the posts sitting at 0 views. Budget is `ai_images_per_reel` in the playbook (default
  10), so the team owns it. Running out mid-Reel never fails a render - a half-drawn Reel ships.
  **Checked, not assumed:** Gemini image models are "Not supported" on the free tier, so Cloudflare is the only free
  source. Black Forest Labs claim no ownership of output and permit commercial use; we must not strip AI content
  markings or present a drawn frame as a real photograph (the caption disclosure stays, and now fires on the pool too).
  **This is a hypothesis under test, not a diagnosis.** Account Status still reads green, which I cannot reconcile from
  official docs. Recovery is a 30-day MAJORITY test, so volume works against us: more half-original Reels hold the share
  at 50% forever. Watch reach per Reel against 128 followers. Four notes went into the libraries
  (Senpai_Platforms/instagram-originality, /image-budget, Senpai_Craft/original-frames,
  Senpai_Learnings/reach-cliff-3dec) with the numbers and the dates, so the team can judge it and retire it if wrong.
  **Then the owner asked the right question - "nothing is hardcoded right?" - and the audit of my own change found
  two.** (a) `imagegen.STYLE` was one string, reachable by nothing, appended to every generated prompt. Harmless
  while AI art was rare; now that every frame is drawn it WAS the channel's whole visual identity, permanently, and
  one look on everything is the mass-produced feel we are trying to escape. Split: `FRAME_RULES` (9:16, no text or
  logos - the editor cannot use a frame without them) stays in code and is declared as not theirs; the look is now
  `art_direction` in the style spec, so the Strategist sets it, invents styles around it and the scoreboard judges
  it like any other style key. (b) Worse, I had told the Writer it could ask for official key art when the fan must
  recognise the character - and then had the code draw anyway. An instruction of ours the code ignores is worse than
  no instruction. The Writer's explicit choice is now answered before we draw, and is not conditional on our budget.
  Also fixed: the budget used to be spent front-to-back, so a short budget drew the opening richly and left the end
  borrowed. It now takes every scene's first shot before any scene's second - the Director's own ranking, not ours.
  **The owner then asked "are we not defining which model to use?" - and we were.** I had kept the model in code and
  justified it with "there is no Neuron tracker yet, it's the next thing I'd build", which is exactly the pattern
  I had been told twice that day to drop. Built instead: `pipeline/neuron_ledger.py` keeps the day's Cloudflare
  spend in `AI_Usage__c` under `"<UTC date>|neurons"` (every Reel runs on a fresh runner, so Salesforce is the only
  place a running total can live), reset at 00:00 UTC like Cloudflare's own. Before each render `run_reel` reads
  what is left and publishes it as the playbook key `image_budget_today` - Neurons left, plus how many portraits
  that buys from each model - and after each render it banks the spend, including a render that failed validation.
  `image_model` is now a style-spec key, so the Creative Strategist picks the model like any other style decision;
  `generate(prefer=...)` honours it whenever the day can pay, and drops to the best affordable model (saying so in
  the log) only when it cannot. `BudgetExhausted` stops us a step before Cloudflare has to refuse us. No ledger
  reading means no budget rather than no drawing. Named characters still fall to flux-1-schnell, because FLUX.2
  refuses recognisable ones - a platform fact, not our preference, and it is written in the limits they read.
  Still ours, and said plainly rather than hidden: the frame rules, the per-day Neuron ceiling (Cloudflare's, not
  ours), and the fallbacks for when no agent answered. Three more notes went to the library:
  Senpai_Craft/art-direction, /drawn-or-fetched, and Senpai_Platforms/image-budget was rewritten to say the model is theirs.

- **Watched the first drawn Reel frame by frame, 9 Dec** (owner: "check the frames, the thing doesn't look like
  Zoro"). They were right, and the Reel showed four separate defects of ours stacked on each other.
  (a) **It was barely drawn at all.** The Visual Director was still briefed for the old world - `"wiki"` was the
  default source and `"ai"` was "only for abstract ideas no wiki page can show" - so it emitted wiki subjects with
  no `prompt`, `draw_extra_art` found nothing to draw, and the Reel was mostly fetched screenshots. The same
  mistake as the QA brief: the pipeline changed and the agent that plans the shots was left on the old
  instructions. Drawing is the default now and every shot carries a prompt.
  (b) **The one drawn Zoro was a generic green-haired man** - no scar, no earrings, no swords. The brief said
  prompts must have NO character names (true: FLUX refuses them) and then said nothing about what to write
  instead. It now says to describe them. Verified against the live template: it returned "short spiky green hair,
  a long scar over his left closed eye, three gold earrings in his left ear, green haramaki sash, three katana at
  his waist", and chose `"official"` by itself for Shimotsuki Ushimaru, where the resemblance is the point.
  (c) **Every drawn frame was shown in a box.** 768x1344 needs 1.657x to cover the overscanned canvas and the
  renderer frames anything over 1.6x. Eight of ten shots came out "framed", which caps the edit score at 6 by the
  editor's own rule - we were paying to draw art and then shrinking it onto a blur. 896x1600 needs 1.40x. Neuron
  prices are computed from Cloudflare's published per-tile rates now, so they follow the size instead of going
  stale: klein-4b 142, schnell 65, four Reels of ten frames plus redraws about 7,000 of the free 10,000.
  (d) **The ledger had never recorded anything.** Salesforce rejects an upsert repeating the external id in the
  body, and `record()` logged only the exception type, so the message was invisible. It also read the spend before
  the redraws ran. Both fixed, 8 Dec's 470 backfilled.
  Also: naming a character needed the weakest model, describing one does not, so the chosen model gets its chance;
  and an explicit `"official"` is no longer drawn over now that every shot has a prompt.
  **Not built, deliberately:** FLUX.2 image-to-image with an official portrait as reference would solve likeness
  properly, and Cloudflare's pricing page charges "per input 512x512 tile", which implies it exists. But the field
  name and encoding are undocumented on every model page and schema, so it stays unbuilt until Cloudflare
  documents it or we can test it against the account. Owner's rule: never from memory, never on a guess.

- **End-to-end scan, 8 Dec evening** (owner: "do a system check from end to end, don't use any memory, flag the
  stuffs"). Live org, GitHub, Apex, Python and the last run's logs, all read fresh. Clean: no Apex drift between
  repo and org, no secrets or personal data in the public repo, no failing workflows, all three platforms
  publishing (Instagram, Facebook Reels, YouTube Shorts all confirmed in the run log), posting 3-5/day against the
  6 cap, `pipeline.health` running daily inside metrics.yml and reporting healthy. Four real defects, all fixed:
  (a) **The Showrunner's brief had no teeth.** It reached the Script Writer as a lesson and stopped there, so the
  Creative Director - the agent that approves or rewrites - scored every script without knowing what it had been
  asked for. A Reel briefed on "why Yami chose Asta for the Black Bulls" shipped about grimoires and devils; the
  post-render check scored it 2/10 for three rounds and nothing downstream could act, because `direction_score` is
  measured, logged, stored and shown on the dashboard but gates nothing. Adherence had quietly collapsed: 2, 4 and
  3 on three of the last four Reels, against 7-9 before. The Director now receives `brief` and scores a `brief`
  criterion, so its own existing rule (any criterion under 7 means rewrite) catches drift in seconds rather than
  after a 15-minute render. No new threshold of ours: the judgment and the bar are the Director's.
  (b) **The repair loop undid the originality fix as it ran.** Every "show this instead" note was inserted as
  `{"source": "wiki"}`, so each QA round traded a drawn frame for a fetched one - and QA ran three rounds on
  nearly every recent Reel. The editor's note is already a shot description, so it is drawn now; fetching is the
  fallback.
  (c) **Half the pictures went in unchecked.** `VisionChecker` parsed the model's answer once and returned "ok" on
  failure. Three of six shots in the last Reel fell through on `JSONDecodeError`, and `max_tokens: 120` was
  truncating the JSON that then failed to parse. Now three tries, 300 tokens, and a parser that tolerates the
  prose and trailing commas an 11B vision model wraps around its verdict.
  (d) **Owner alerts outlived their problem.** The Midday slot raised two "needs the owner" items, recovered half
  an hour later and published at 7.9, and both were still in the queue a day on - nothing ever took them down. A
  recovered slot clears them now; the notes stay, only the demand for attention goes.
  Left as flags, not changed: the Carousel slot is "off" (the Strategist's call, and carousels were scoring 0),
  and `SCRIPT_BAR = 8.0` / carousel `QA_BAR = 7` / `up_to_mark >= 7` are still numbers we picked rather than they
  did - none overrules an agent, they only decide when to ask again. The 8 Dec baseline (Instagram 124-136 views,
  reach at the 128-follower line, **0 shares on every Reel**; quality median 7.6; direction 6.8) is written into
  Senpai_Learnings/baseline-8dec so the team can judge the change rather than take our word for it.

- **A sweep for rules we wrote** (owner, 8 Dec: "check the whole code base and system, I want everything to be handled
  by agents, not something we wrote. No more mistakes now"). Yesterday's fix removed one hardcoded rule; this is the
  search for the rest of them. The test applied to every candidate: a FALLBACK (what runs when no agent decided) stays,
  an OVERRIDE (code changing an answer an agent gave) goes, and a DEAD END (code refusing with no way forward) is a bug.
  What went, and where it was hiding:
  1. `Format_Rotation__mdt` - a weekly day x slot format calendar from November ("Monday morning is This Week's Drops",
     "Saturday morning is Quiz"), 14 custom-metadata records. It survived the 7 Dec autonomy change because it was not
     code. Deleted from the repo and the org; `ReelSlotPlanner` now writes a placeholder on the empty row and the
     `plan_due` event no longer whispers "rotation suggests X".
  2. `Insta_Creative_Strategist` (the prompt template) told the Strategist what each slot was FOR - "Morning: ALWAYS
     today's hottest topic", "Midday: a deep dive", "Evening: variety and fun" - plus "the mode is decided by code,
     obey it", a heat >= 8 threshold for breaking news, and "never the same format as either of the last 2 Reels". The
     bundle was clean; this was invisible from it. Rewritten as evidence, not instructions.
  3. `CreativeStrategist.chooseMode` rolled dice (TEST_RATE 0.35 / INVENT_RATE 0.15) to decide explore vs exploit, and
     the class comment said so. Gone: the agent names the mode and code only declines one the style library cannot
     carry. It now sees `styles_awaiting_trial`, `recent_modes` and the team's own `explore_share` instead.
  4. `CreativeStrategist.validFormat` silently replaced the agent's format with the rotation's when it matched either
     of the last 2 Reels, and `hot = slot == 'Morning'` gave one slot name its own behaviour. Both gone.
  5. `run_reel.generate` did the same thing again on the Python side: `vary_format` over the agent's format, dropping
     the Strategist's show when it matched the last Reel, and running the hot-topic picker on every Morning slot. All
     three now run only when nobody decided the Reel - no directive and no Strategist answer.
  6. `growth.FIRST_COMMENT` - eight canned comments, one per format, that we pinned under our own Reels in our own
     voice. The Script Writer writes it now, about that Reel.
  7. `media.FORMAT_MUSIC` decided the music search pool from the format name before anyone read the script, and the
     Music Supervisor was told to "match music_direction first". The Creative Director's own `music_keywords`,
     `music_mood` and `music_energy` lead now; the per-format shelf is the backstop for when it said nothing.
  8. The Editor's instructions were two lookup tables of mine - "diagnose by hold reason" and "pick the mode by hold
     reason", then a script for remakes_left 2 / 1 / 0. Replaced by what the evidence means and what each tool costs.
  **The dead end, which is what actually cost a slot.** The last line of that table read: out of remakes and a wrong
  claim -> do not approve, notify the owner, "and the system skips it". `ShowrunnerRemakeReel` refused with "Approve the
  best version instead", which is the one thing forbidden when a claim is false; `submit_plan` only accepts a Queued
  slot. So the Editor was cornered: skip. That is how R-20261208-MD died at 08:30 UTC, and it then sat on the board for
  an hour until the hourly `ReelRescue` tick happened to catch it. Three changes: the refusal now names the real
  options; a new action `start_slot_over` lets the team give up on a Reel and reopen its slot with a fresh budget; and
  `finishOutOfRemakes` restarts the slot in the same transaction instead of leaving it dead. `ReelRescue` also hands a
  rescued slot back to the Planner now rather than straight to the renderer (it still renders the default plan if no
  agent answers, so the guarantee does not depend on them being awake). Agent v49.
  **What deliberately stayed:** the posting ceiling (6 a day, 90 min apart) and the no-bursts rule - the owner's; truth,
  no piracy, official clips only; the scoreboard's measurement definitions (winner >= 1.25, 12 h minimum age, n >= 6),
  which are how we count, not what to make, and which the agents can read; cost guards (2 remakes per Reel, the AI
  budget, data retention); and every headless fallback, because something has to run when no agent answers.

- **The angle is the agents' call, and that is not written in our code** (owner, 8 Dec: "they could choose another topic
  if one script fails", then "I don't want this written hardcoded, the agent should know this and do the stuff").
  The Midday loop was never Agentforce reasoning: `ScriptStudio` is a fixed Apex sequence of prompt-template calls
  (Writer → Director → fact check → MAX_FACT_ROUNDS repairs → one remake) and nothing in it asked whether the TOPIC should
  change. The Writer already may drop an idea the facts do not support and explain itself in `topic_note` - but the
  fact-repair remake handed it `previous_script` + "fix these notes", which reads as "defend that sentence".
  **The fix is the removal of a bias, not a new instruction:** that remake no longer passes `previous_script`, so it is a
  fresh write from the same verified facts and the Writer's own standing rule applies. My first attempt added an
  `ANGLE_IS_YOURS` constant to Apex and a wording/replan if-then to the Editor rules - the owner rejected both, rightly:
  that is another fixed guideline. Removed. The Editor's rules no longer answer a fact-checker hold at all; `remake_reel`
  always could change show, topic and format.
  What the team knows instead lives where they read it: a Senpai_Learnings note under `fact-checker-holds` (how to tell a
  wording problem from an unsupportable idea, with R-20261208-MD as the evidence), searchable by `search_learnings`,
  which the Editor's step 2 already does. Knowledge in a library can be argued with and retired; a rule in Apex cannot.
  Agent v48.
- **A flagged script is never rendered** (owner, 8 Dec: "how are the Reels being rendered before checking the fact?").
  `script_gate` already fact-checked BEFORE rendering - but it tried exactly one revision and, if that did not fix it,
  rendered anyway. Post-render QA then flagged the same problem, the Showrunner ordered a remake, and the whole pipeline
  ran again. The Midday slot burned three renders and 50 minutes on one unsupported sentence about how Rukia got her name.
  Now a fact problem gets up to `FACT_TRIES` (3) revisions, because rewriting a sentence costs seconds and a render costs
  about 15 minutes; `_revise_once` keeps a still-flagged revision so the next attempt builds on it rather than restarting.
  If the checker still will not clear it, `run_reel` raises `FactCheckRefused` **before any video is made** - deliberately
  outside the studio try/except so it cannot fall through to another writer and render regardless. The slot is then
  rescued onto a different topic within a minute, with its runway intact. Nothing is lost by failing early: a flagged Reel
  was never going to post (`ShowrunnerEvents.finishOutOfRemakes` rejects it), it just used to take 50 minutes to say so.
- **A slot can no longer be lost to slow reflexes** (owner, 8 Dec: the 13:30 Midday slot was skipped; "I told you this
  should be bulletproof"). Three faults compounded, all now fixed:
  1. *No runway.* `ReelSlotPlanner.LEAD_MINUTES` is a WINDOW, not a lead: the scheduler ticks hourly, so a slot was picked
     up anywhere from 0 to 60 minutes ahead. The Midday Reel was created at 13:10 for a 13:30 slot, spent 50 minutes on
     three fact-checker remakes (07:40 → 08:29 GMT) and died at 14:00. LEAD_MINUTES is now **135**, so the tick before the
     window always lands at least 75 minutes out, whatever the slot time.
  2. *The net was hourly.* `ReelRescue` only ran from the hourly tick and required 30 minutes of quiet, so the replacement
     would not have started until 15:10. `AnimeContentTrigger` → `ReelTriggerHandler` now calls
     `ReelRescue.justLostAndUrgent` and enqueues `ReelRescueQueueable` the moment a slot Reel dies within
     `URGENT_WITHIN_MINUTES` (45) of its time - no wait at all. A `rescuing` static stops the trigger re-entering, and a
     failed rescue only logs, never breaking the update that fired it. The hourly path keeps the 30-minute wait while the
     slot is still ahead (the agents go first) and drops to `DUE_WAIT_MINUTES` (5) once the slot time has passed.
  3. *A latent trigger bug.* `String.valueOf(null)` is null in Apex, so `ShowrunnerEvents.afterUpdate` threw an NPE on a
     Reel that failed with no `Error_Message__c` - which rolled back the very update marking it Failed, leaving it stuck
     in Generating where `ReelRescue` (which looks for Failed/Rejected) never saw it. Found by a new test, not in the wild.
  Still the backstop: `ReelScheduler.timeOutStaleJobs` marks a Reel Failed after 75 minutes of GitHub silence, which now
  trips the immediate rescue too.
- **Storage is bounded now, not just pruned** (owner, 8 Dec: "we have something in place that won't fill the SF storage
  right?"). The org was at 60% of 5 MB (~2,500 records at 2 KB each) with a nightly `DataRetention` that only had age
  rules - and fan ideas were growing 44 a day with almost none ever used (428 "New", 1 "Used"), which fills the org in about
  a month. `DataRetention.KEEP` now also caps how many of each object may exist at all (newest first), adding to ~1,370
  records so a full steady state is near half the org. The nightly job reclaims ~557 records (~1 MB) on its next run, and
  `DataRetention.cleanIfUrgent` runs from the hourly `ReelScheduler` above 85% so a runaway loop cannot fill it between
  nights. The warning moved to 70% and now names the biggest uncapped object instead of suggesting shorter history.
  **Nothing the team learns or acts from is cut:** Reels and posts are capped at 260 / 220, above the 30 days at 6 a day the
  Scoreboard reads (asserted in a test against `Playbook.MAX_POSTS_PER_DAY`); lessons, strategy changes and the playbook
  (which holds the journal) have no cap; and `KEEPS_ACTIVITY` exempts any agent note that is still work - owner items,
  booked check-ins, experiments waiting to be judged, and unfixed craft problems. Everything durable also lives outside the
  org (Data 360 libraries, facts in GitHub, this repo).
- **Viewers can report a defect now** (owner, 8 Dec: "do the smart thing"). Three comments on the Bleach Shorts named three
  real faults, and the system had no way to carry any of them: the Community Manager's output was only `replies` and
  `topic_ideas`, so "u definitely butchered that name" became a witty reply and died there. No agent can hear a Reel and no
  number moves when the voice is wrong, so comments are the only sense we have for craft.
  The template now also returns `craft_problems` (area, problem, evidence); `CommunityResource.logCraftProblems` writes each
  as an `Agent_Activity__c` ('Craft problem', agent Audience, warning, deduped for 14 days while open);
  `get_audience_voice` returns the open ones; and `resolve_craft_problem` (ShowrunnerResolveCraftProblem) closes one only
  with what actually changed. The Strategist's step 4 is now "fix what viewers say is broken, before anything else" and the
  Planner reads them too. Agent v46.
- **What the viewers caught, and the fixes** (8 Dec):
  - *Voice*: `video/pronounce.py` was respelling ordinary English words. "One Piece" was spoken "One Peese" and "Tite Kubo"
    "Teet Koo-boh". New names are now checked against `assets/english_words.txt.gz` (Webster's Second, 1934 copyright
    lapsed, 227k words) via `is_ordinary_english`, with `NAMES_ANYWAY` for names that are also dictionary words (asta,
    maomao, sode, haki). `tools/prune_pronunciations.py` dropped the 55 bad entries; 79 real names remain.
  - *Quiz*: "Guess The Kuchiki" answered itself. `writer.quiz_answer_names` reads the names out of the THE ANSWER scene
    (minus the show name and English words); `quiz_clue_leaks` goes into the writer's revision round; `hide_quiz_answer`
    scrubs the title and on-screen text as a last net in run_reel. Spoken clues are never silently reworded.
  - *Replies*: every YouTube reply was recorded as Failed - they posted, but ids are ~49 chars and
    `Instagram_Reply_Id__c` held 40. Widened to 120, relabelled "Reply ID", and `comments.record_posted` now records a live
    reply as Posted even when the id will not fit. The 16 existing rows were corrected.
- **Formats are open** (owner, 8 Dec: "learn outside our declared format"): `Format__c` is no longer a restricted picklist
  and ShowrunnerSubmitPlan accepts any short format name (<= 40 chars, letters/numbers/space/-/'/&//), telling the Planner
  "NEW FORMAT: we have never posted a ... before". Before this it silently dropped an unknown format. The daily rival study
  now also names the content type: the Style Analyst returns `content_type` (name, how_it_works, we_do_this, worth_trying)
  and ReferenceReels writes it into the lessons the Planner reads. Agent v44.
- **Pull requests merge themselves, and a bad one is reverted** (owner, 8 Dec: "don't wait for my approval, just merge it;
  if something breaks, revert it then wait for approval"). copilot-fix.yml no longer holds force-app/ changes back; the
  remaining guards only cover "we cannot tell whether it works" (our tests failed, a test was deleted, > 400 lines).
  New `main-guard.yml` runs the whole suite after every push to main, reverts the breaking commit ("[guard]" in the message,
  so it does not re-trigger) and opens an issue; a merged Salesforce change cannot be compiled without org credentials, so
  `pipeline/ci_note.py` records one owner item on HQ ("Deploy waiting") instead of guessing.
- **Learning from signal, not noise** (8 Dec PM, after the review below): three changes to Scoreboard.
  (a) Every post is scored against its WINDOW=11 nearest neighbours in time, not a 30-day median, so a drifting reach does
  not make old posts look like winning formats (it did: "Hidden Details 5.4x" was an era artefact).
  (b) The verdict and the group averages use a DECISION INDEX: both platforms blended, each weighted by its own measured
  spread (coefficient of variation, full weight at 0.5+). Instagram's last 20 Reels land 114-162 views, so its weight is
  ~0.17 and YouTube's is 1.0 - decisions follow YouTube by themselves, and reverse if Instagram ever opens up. Reported to
  the agents as get_scoreboard "signal"; ig_avg_index / yt_avg_index keep each platform alone. Nothing is hard-coded.
  (c) Competitor posts are ranked on views (business_discovery `view_count`, "Available for Business Discovery API only"),
  with the old likes+comments as fallback, and the field set degrades if Meta refuses a field.
- **The agents choose who they study** (8 Dec): playbook `watchlist` / `youtube_watchlist` (owner's custom setting is only
  the fallback). `RivalStudy` (ReelScheduler.tick, one per 24 h) queues the strongest unstudied breakout from
  competitor_top_posts as a Reference_Reel__c -> analyze.yml measures it -> Style Analyst lessons -> the Planner's brief.
- **Designed experiments** (8 Dec): playbook `experiments` = [{name (the feature the Planner varies), hypothesis,
  decide_after_n 4-40}]. Scoreboard.tests() uses that n instead of TEST_MIN_N and returns hypothesis + ready_to_decide;
  `ExperimentWatch` (hourly) books a Strategist check-in with the arm numbers when every arm is full, once a week per test.
- **The audio shelf grows on request** (8 Dec): run_job `refresh_audio` -> audio.yml -> tools/build_audio_library.py
  `--only` (moods) / `--only-sfx` (roles) / `--search` (their own words), Openverse CC0 / CC BY only, files to the release
  assets, index committed. Visual effects stay code (15 in video/editing.py, params + `edit_aliases`); genuinely new ones
  go through Copilot as a PR that waits for the owner.
- **Instagram is a cold start, not a penalty** (8 Dec, owner checked Account Status in the app): "You don't have limits to
  your profile reach", recommendations eligible. Yet views ~= reach ~= followers (126/113/128), watch 6-17 s, shares 0,
  saves 0. So the seed audience does not react and nothing expands; YouTube has no such dependency (same Reel: 130 vs
  1,000+ views). Instagram's Original Content Guidelines (creators.instagram.com/original-content-guidelines) are the rule
  to respect, not the current cause. There is no API for account status - only the app shows it.
- **A failure never costs a post** (owner, 8 Dec; v42 system instructions + code): the agents decide how many posts and when,
  and choosing not to post is fine, but a slot lost to a failure gets another interesting Reel. Code safety net
  `ReelRescue` (ReelScheduler.tick, hourly): a slot Reel that is Failed, or Rejected with a code "Skipped…" hold, within 6 h of
  its slot and untouched for 30 min is reset once (no directive/topic, so the pipeline picks another topic the facts support)
  and dispatched. A second failure → "Skipped: rescue failed" + one owner alert. Agent rejections are never overridden.
- **Reel length** belongs to the agents: video/script.py `word_range(length_seconds)` = 70-140% of ~3.3 words/s of the
  Planner's length (style.target_seconds now reaches the writer); 40-300 words only catches broken output; default 80-300.
  A script that misses only on length gets one `studio/revise` round before falling back.
- **Copilot fix** may now change force-app/ (Salesforce). Those pull requests never merge themselves: they wait for the owner,
  who reviews and deploys. Python-only fixes still auto-merge when safe.

## 12d. 9 Dec 2026: the queue (Reels made ahead of time)

The problem it solves: a slot Reel was born 135 minutes before it had to be live, and research, script,
pictures, edit, fact check and up to two remakes all had to fit in that window. The window, not the idea,
decided how good a Reel could be.

- **`bank_reel`** (`ShowrunnerBankReel`, Planner action): same plan as `submit_plan` minus the reel id.
  It creates `Q-yyyyMMdd-HHmmss` with `Slot__c = 'Queue'` and no `Scheduled_For__c`, and renders it.
  Both actions share `ShowrunnerSubmitPlan.startPlan(request, reel, banked)`.
- **Banked state**: `Slot__c='Queue'`, `Status__c='Rendered'`, `Approval_Status__c='Pending'`,
  `Hold_Reason__c=null`, no scheduled time. It has been through the same quality gate as a slot Reel
  (`pipeline/run_reel.bank_in_queue` runs after `gate_decision`); a gate hold leaves `Hold_Reason__c` set,
  which keeps it out of the pool until the Editor decides. Nothing publishes it: every publish path needs
  `Approved` or `Auto-Approved`.
- **Drawing** (`ReelQueue.reserve`, from `ReelSlotPlanner.planDue`): when a slot comes due the best banked
  Reel takes it - highest `Edit_Score__c`, then `Quality_Score__c`, oldest as tiebreak, i.e. our own QA
  verdict, not a rule. It keeps its own external id and gains the slot, the slot's minute and the hold
  "Waiting for its slot at HH:mm IST." `planDue` now treats a slot as taken by external id **or** by
  (slot, scheduled minute), so it is never double-booked.
- **Releasing** (`ReelQueue.release`, every 10 min): sets `Approved`, which is what `ReelTriggerHandler`
  publishes on. A slot missed by more than `CATCH_UP_MINUTES` puts the Reel back in the bank rather than
  posting at a time nobody chose. The post-mortem check-in is booked here, not at bank time.
- **Limits**: `MAX_DEPTH = 12` (storage, not strategy - a full org refuses records and the channel stops),
  `TTL_HOURS = 72` (`ReelQueue.expire` on the hourly tick: anime news goes stale).
- **Safety nets taught about it**: `nudgeUndecidedReels` skips a Reel merely waiting for its slot, now
  reaches banked Reels (which have no scheduled time), and for a banked Reel clears the hold instead of
  approving - approving would publish it at a minute nobody chose.
- **An empty queue changes nothing.** Slots are planned and rendered live exactly as before. How many to
  bank, how often, and whether at all is the team's call; the planning evidence carries `ReelQueue.summary()`.

---

## 12e. 9 Dec 2026 (night): every Reel comes from the bank (agent v51)

Owner: "I just want a bank which keeps filling with Reels about different anime topics; when the slot comes we post
any of the Reels. The rescue was a retry mechanism for the old system - I want a complete new system." The 12d
queue had never held a single Reel (four tries, four losses that day). It is replaced, not patched.

- **Owner's three numbers (code, not agents):** keep **7** Reels in the bank (`ReelQueue.TARGET`), **one per anime**
  (`ReelQueue.duplicateShow`, enforced in submit_plan, bank_reel and the pipeline's own pick), and **a slot is never
  skipped**: with nothing ready it posts late, as soon as a Reel is (`LATE_HOURS` = 12 is the outer limit).
- **The loop** = `ReelQueue.heartbeat`, from the ten-minute `ReelQueueRelease` jobs (:05/:15/.../:55):
  `expire` (failed or > 72 h -> Rejected) -> `serveSlots` (oldest unserved Reel slot in the last 12 h takes a ready
  Reel: sets Slot__c / Scheduled_For__c / Approved -> trigger -> publish.yml; one per run; a Reel about to expire
  goes first, else best edit score) -> `releasePostingLimitHolds` -> `fill` (below 7 and < 2 being made: insert a
  `Q-` Reel and send the Planner "EVENT plan_due ... for the BANK" with the anime already in it; no plan -> made
  anyway, pipeline picks; a bank Reel still Queued 20 min with no job is started by `unstick`).
- A slot is "served" when any non-rejected, non-failed Reel holds (Slot__c, Scheduled_For__c). A failed publish
  frees it and the next run sends another Reel. There is no rescue.
- **Removed:** ReelRescue, ReelRescueQueueable, the urgent trigger rescue, Reel slot records (`planDue` now makes
  only the Carousel), start_slot_over (the class stays as a stub that answers "Retired": old inactive agent
  versions reference it and Salesforce refuses to delete it).
- **Fixed on the way:** decide_reel approve on a bank Reel published it at once (now: ready in the bank); duplicate
  reel_held/reel_failed events each woke the agent and each remade the Reel (Wake now skips a Reel already being
  rebuilt or no longer in that state; remake_reel refuses while one is building); a rewrite/replan kept the old
  Script_JSON / Render_Report / scores, so agents read Naruto scenes on a One Piece Reel (now cleared); the old
  Night slot moved 03:00 -> 22:30 kept the same `R-yyyyMMdd-NT` id, so tonight's slot was silently skipped.
- **Before the render (owner, 9 Dec: "before the Reel gets rendered we know what it is about, the final script, the
  direction, which image is on which line, and all the checks"):** most of this already existed - plan -> script
  studio (Writer, Director with the brief, fact check) -> shot list with a drawing prompt per line -> picture vet /
  rank -> frame-by-frame visual QA on the in-memory renderer with swaps, all before the video is encoded. The gaps
  were convergence: `script_gate` now revises until facts clear AND the Director >= `SCRIPT_BAR` (8 = the gate's
  `Quality_Threshold__c`), up to 3 tries; the picture QA works to the same bar (`script["quality_bar"]`) for 3
  rounds instead of 2; and `Quality_Score__c` is written from the script actually used - each studio revision
  recorded its own score, so a Reel could ship its 8.2 script carrying a discarded rewrite's 7.2 and be held.
- Clean-up: 4 stale owner items resolved; 24 published Reels had "Pending" + an old hold, set Approved.
- **Improvement requests** (same night): a repeat of an open request (3+ shared title words, or half of them) is added
  to it as another report instead of filed again; the Copilot cap counts the last 24 h (it counted yesterday AND
  today, so 8 Dec's two fixes blocked all of 9 Dec); the hourly tick sends Copilot the most-reported open request
  not yet sent (`CopilotFixDispatch.sendMostReported`, request id in the log's Reel__c). 94 open -> 28 folded, 13
  closed as fixed tonight, 53 open.
- **Facts reach the writer:** `usable_facts` withholds facts used by recent Reels only when nobody chose a topic, and
  `recent_usage` leaves out the Reel's own earlier builds (the Itachi-crow Reel lost NAR-011/013/015 this way).
- **24 h numbers:** taken only 24-38 h after the post (`metrics.snapshot_due`) and never frozen at 0 views with a
  real watch time. 54 Instagram "24 h" values written days late by the feature's first run were cleared to unknown.
  YouTube 24 h values have no timestamp, so old wrong ones could not be told apart and were left.

## 13. Open items / ideas not built
- Switch the Meta app to **Live** (fixes FB Reels visibility) - wait for a few calm days; Business Verification not required.
- ~~**Bench of backup Reels**~~ - built 9 Dec as the queue (section 12d).
- Local anime picture models (deepghs imgutils: text/cover detection, aesthetic, character match; RapidOCR text ratio): licences
  and CPU timings not checked yet. One contact-sheet Gemini storyboard call not built yet.

- Midday 13:30 IST is 03:00 US East - Strategist may move it once slot evidence exists.
- Audience-hours (`online_followers`) is not in Meta's current metric list → may never return data (needs 100+ followers anyway).
- Clip sources for shows without official accounts (Black Clover, Fool Night) stay limited by design (legal sources only).

### 10 Dec: names said right, no repeats (agent v52)
- **Names:** the Black Clover Reel (9 Dec) showed "YAH-MEE" and the voice said "Y-A-H mee": a remake note asked to "check
  pronunciation", the writer typed the respelling into the narration, captions copy narration, and Kokoro spells capitals.
  Now `video/pronounce.py`: `restore_names` puts real names back in narration/headlines/title before rendering;
  `adopt` keeps the writer's optional `pronunciation` map for new names; `spoken_form` lower-cases every respelling (the
  table was normalised too, e.g. Sandersonia); `pronunciation_qa` flags a respelling left in narration. Writer + fact-checker
  templates and agent instructions (5) say: real spelling everywhere, pronunciation only in the table, report a wrong name
  with request_improvement.
- **No repeats:** Yami's origin went out 24 Nov, 1 Dec, 9 Dec on BC-012/016/018. The Planner now gets ALREADY COVERED (30
  days, by anime) instead of the last 12 posts; `run_reel.covered_before` raises `RepeatTopic` before rendering when the
  script shares 2+ facts with a Reel published in the last 30 days (agent instructions (6)).
- **Pictures (10 Dec, owner):** drawn frames only for GENERIC shots - `render.shot_shows_character` skips any shot whose
  subject names a character, on top of the scene check. Every fetched still is redrawn in our art style
  (`house_style.senpai`: 32-colour cel shading, ink on strong edges, indigo/sakura tint, shadow dot screen; manga pages
  only get the two-ink tint) in `CinematicRenderer` before frames are composed; drawn `ai_*` frames are untouched; the
  agents' grade still applies on top. `picture_ranker.assign`: 1st, 2nd, 3rd ranked picture per scene, never a repeat;
  short scenes take an unused drawn generic frame, then fewer, longer shots; a repeat only when a scene has nothing.
  Writer + Visual Director templates: characters are "official"/"wiki", "ai" only for places/objects/mood.
- **Looks arsenal (10 Dec, agent v53):** 15 looks in `house_style.LOOKS` (+ none/dark/vivid): cinematic, duotone,
  screentone, neon, pencil, watercolor, pop_art, vhs, bloom, noir, sunset, ink_wash. `LOOK_GUIDE` describes each in words
  (agents cannot see pictures) and what it suits; it is in EditorCapabilities (style.looks), agent instructions (7) and
  Senpai_Craft/picture-looks.txt. `style.scene_looks` = {role or scene number: look} for accents.
- **HQ bank buttons:** Remove (`SenpaiControlRoom.removeFromBank`: Rejected + "Removed by the owner on the HQ page";
  `ReelGuard` before-update trigger keeps it rejected when a still-running job finishes). Post now publishes
  `Owner_Post_Now__e`; `OwnerPostNowTrigger` runs as the admin user (PlatformEventSubscriberConfig, git-ignored because it
  names the admin username - redeploy it from this Mac) and approves the Reel at once as Slot 'Manual'; the publish step
  skips the posting limit for Slot 'Manual' (owner: "post now means post now"). Heartbeat fallback via Post_Now_Reel__c.
