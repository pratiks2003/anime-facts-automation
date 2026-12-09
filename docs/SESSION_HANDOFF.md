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

## Shipped tonight (all committed, all green)
- `ac5c59d` Stop re-downloading already-rejected pictures (`video/reject_list.py` source keys)
- `f685831` Fact checker: only `major` severity stops a Reel; build cap added
- `7fcdbb3` Gemini vision fallback so one provider can't decide quality
- `a4189e3` Judge the shot list before rendering, not the video after
- `790c74b` Drop repeated sentences; fix "Love-Love" → "lu lu" mispronunciation
- `847f2c4` **Build cap no longer bins a finished Reel.** It was marking `Failed`/`Rejected` on the 6th build regardless of score — it threw away Q-20261209-192705 at **edit 8 / quality 7.5**, the best Reel of the day. Now a `Rendered` Reel keeps its status, approval and score, and is only held for the Editor.
- `dc24749` **`full_bleed_ok` rewritten.** A picture already cut to 9:16 now fills the screen whatever its pixel count (480×864 included). The upscale limit now guards only wrong-shape pictures, where filling the frame means cropping most of it away. Owner's call, made looking at the real frames.

Tests: 465 Python, 11 Apex in `ReelDispatchTest`. Working tree clean.

## State right now
**The bank is empty.** All three attempts today failed:
```
Q-20261209-192705  Failed/Rejected  edit 8   "Out of builds"   <- our bug, now fixed in code
Q-20261209-144138  Failed/Rejected  edit 4   "render failed"   <- NOT investigated
Q-20261209-140848  Failed/Rejected  edit 4   "re-rendered..."  <- NOT investigated
```
The bank machinery already exists and does what the owner wants (`ReelQueue`, `MAX_DEPTH = 12`,
72h TTL, agents have `bank_reel`, no deadline on any banked Reel). It doesn't need building —
it needs to stop losing Reels.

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
- Commit as pratiks2003 with `Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>`.
- Owner reads on an iPhone 13 mini: plain words, short answers, no essays.

## Suggested next step
Find out why Q-20261209-144138 and Q-20261209-140848 failed to render, so the bank starts filling.
That blocks everything else the owner asked for.
