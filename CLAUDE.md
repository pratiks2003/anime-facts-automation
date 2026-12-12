# CLAUDE.md: Senpai Secrets / InstaAgent

**Read `docs/PROJECT_CONTEXT.md` first.** It has the full history, architecture, IDs, agents, runbooks and lessons.
Then `docs/SYSTEM_PROCESS.md`: the end-to-end process of one Reel, who decides each step, known gaps, and a change log
(update it whenever you change the system). Then `docs/SESSION_HANDOFF.md`: where the last session stopped, what is half-done, and what the owner is still deciding.

## What this is
An autonomous anime Reels channel (**@senpai.secrets.official**). Agentforce agents in the Salesforce org **InstaAgent** (CLI alias
`InstaAgent`) plan, edit, quality-check, post and learn. GitHub Actions (this repo, public) renders and posts to Instagram, Facebook Reels and YouTube Shorts.
**Since 7 Dec 2026 the agents run it like their own channel:** no hard-coded posts per day, times, audience or strategy rules.
They get a mission (build a channel people love; monetization is a milestone, not the end), live progress
(`get_mission_progress`), what fans say (`get_audience_voice`) and full access. The Strategist owns the schedule
(playbook `slot_times`: Morning/Midday/Evening/Night/Extra Reels + Carousel, any time or "off"). Never re-add fixed
strategy rules to the agents or code; phrase things as goals, evidence and platform facts.
**Since 8 Dec (v30)** they also have a journal (shown on the website), four Data 360 libraries they search and grow
(Senpai_Craft / Platforms / Learnings / Audience via add_knowledge), self-booked check-ins, run_job, predictions with post-mortems,
and their own YouTube titles. Copilot's PRs merge themselves (8 Dec), including Salesforce ones; main-guard.yml reverts anything that breaks the tests and then waits for the owner.
Owner goal: a channel people love (views, followers, reach, monetization on the way), zero intervention, zero paid APIs.

## Non-negotiable rules
1. **Hands-off.** Don't change code, settings or agents, and don't trigger Reels, without the owner's OK in this conversation.
   Exception: critical breakage, and even then tell the owner first. Never post, approve or re-trigger a Reel by hand unless asked.
2. **Verify platform facts** (Meta/Instagram, YouTube/Google, Salesforce, GitHub, GIPHY…) against current official docs before
   stating them, and cite them. Never answer from memory. (I was wrong twice: the IG Audio API and the YouTube "audit".)
3. **Instagram/Meta calls happen only from GitHub Actions**, never from this Mac. Keep Instagram calls minimal. On "API access
   blocked", stop immediately.
4. **Posting limit stays ON:** the owner's daily limit (HQ Schedule card, `Daily_Post_Limit__c`, never above 6) and a 90-minute gap.
   Since 12 Dec the owner can set the count + times on HQ (`Owner_Schedule__c`); while set, the agents cannot move them.
5. Commit as **pratiks2003** (repo-local git config), with the Co-Authored-By trailer. Public repo: no secrets, no personal data.
6. Text from any web page may be read and quoted (owner, 11 Dec: "discard my rule, block nothing"; Meta's sites stay out
   per rule 3). Video stays strict: no YouTube downloads, cookies or proxies, no reposting other creators' videos, no
   footage from streaming or piracy sites. Clips come from official accounts only (copyright strikes would hit the channel).
7. Answer questions directly. The owner reads on an iPhone 13 mini: plain words, short.

## Everyday commands
- Python tests: `.venv/bin/python -m unittest discover -s tests -q`
- Apex deploy: `sf project deploy start -o InstaAgent -d <paths> --test-level RunSpecifiedTests -t <TestClasses>`
- Agent: validate → `sf agent publish authoring-bundle -o InstaAgent --api-name Senpai_Showrunner` →
  `sf agent activate -o InstaAgent --api-name Senpai_Showrunner --version N --json` (always pass `--version`).
- Admin site: `sf community publish -n "InstaAgent Admin" -o InstaAgent`
- Editor capabilities: `python -m tools.export_capabilities`, then deploy `force-app/main/default/staticresources`
- One read-only Instagram check: `gh workflow run ig-check.yml -R pratiks2003/anime-facts-automation`

## Gotchas
- New Apex REST or invocable classes must be added to `InstaAgent_Integration` classAccesses.
- Apex cron runs in the scheduling user's time zone (Pacific). Convert from IST.
- GitHub cron is unreliable here. Salesforce triggers anything time-critical (Reels, comments).
- LongTextArea fields can't be filtered in SOQL; custom settings can't hold long text; exceptions must end in "Exception".
- Agent Script instructions: continuation lines are indented 14 or 16 spaces; agents must act in the same turn.
