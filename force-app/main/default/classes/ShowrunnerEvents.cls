/**
 * Events -> Showrunner. A new bank Reel goes to the Planner; when a Reel is held by the quality gate or fails, the Showrunner agent is woken
 * (asynchronously) with what happened and decides what to do using its actions.
 * Holds placed by the Showrunner itself ("Showrunner: ...") never re-trigger it.
 */
public with sharing class ShowrunnerEvents {
    public static final String AGENT = 'Senpai_Showrunner';
    @TestVisible
    private static Boolean disabled = false;

    public static void afterUpdate(List<Anime_Content__c> rows, Map<Id, Anime_Content__c> oldMap) {
        if (disabled) {
            return;
        }
        List<String> events = new List<String>();
        for (Anime_Content__c c : rows) {
            Anime_Content__c old = oldMap.get(c.Id);
            if (c.External_Id__c != null && c.External_Id__c.startsWith('TEST-')) continue;  // the owner's tests: agents stay out
            Boolean ownHold = c.Hold_Reason__c != null && c.Hold_Reason__c.startsWith('Showrunner:');
            Boolean newlyHeld = c.Status__c == 'Rendered' && c.Approval_Status__c == 'Pending' && c.Hold_Reason__c != null
                && !ownHold && c.Hold_Reason__c != old.Hold_Reason__c
                && !ReelRecheck.onlyChecker(c.QA_Issues__c);  // nothing to fix: ReelRecheck asks the checker again
            Boolean newlyFailed = c.Status__c == 'Failed' && old.Status__c != 'Failed';
            if (newlyHeld) {
                events.add('EVENT reel_held: Reel ' + c.External_Id__c + ' was rendered but held. Hold reason: ' + c.Hold_Reason__c);
            } else if (newlyFailed) {
                // String.valueOf(null) is null in Apex, and the NPE used to roll back the very update marking it Failed -
                // leaving the Reel stuck in Generating, where nothing rescues it and the slot is lost silently
                String why = c.Error_Message__c == null ? 'not recorded' : c.Error_Message__c.abbreviate(600);
                events.add('EVENT reel_failed: Reel ' + c.External_Id__c + ' failed. Error: ' + why);
            }
        }
        if (!events.isEmpty() && Limits.getQueueableJobs() < Limits.getLimitQueueableJobs()) {
            System.enqueueJob(new Wake(events));
        }
    }

    /** Scheduled slots go to the Showrunner's Planner first; if it does not start rendering, the slot renders anyway. */
    public static void planSlots(List<Id> contentIds) {
        if (contentIds.isEmpty()) {
            return;
        }
        System.enqueueJob(new Plan(contentIds));
    }

    /**
     * The evidence a Planner needs to choose, handed over with the event instead of waiting to be asked.
     *
     * Every one of these was already available through an action (get_scoreboard, get_playbook), but asking
     * was optional, so whether a plan was evidence-led came down to whether the model remembered. The three
     * that change the decision are: what is actually winning, what we have just covered (so we do not repeat),
     * and what the day's Neuron budget can still pay for.
     */
    @TestVisible
    private static String planningEvidence() {
        List<String> parts = new List<String>();
        try {
            Map<String, Object> sb = Scoreboard.insights(Datetime.now(), null);
            Object shows = sb.get('by_show');
            if (shows instanceof List<Object>) {
                List<String> top = new List<String>();
                for (Object o : (List<Object>) shows) {
                    Map<String, Object> m = (Map<String, Object>) o;
                    if (top.size() < 5) {
                        top.add(String.valueOf(m.get('name')) + ' ' + String.valueOf(m.get('avg_index'))
                            + ' (' + String.valueOf(m.get('n')) + ' Reels, ' + String.valueOf(m.get('status')) + ')');
                    }
                }
                if (!top.isEmpty()) {
                    parts.add('OUR RECORD, best first (1.00 = normal for this account): ' + String.join(top, '; ')
                        + '. This only knows shows we have already posted - get_trends covers the rest, and a show new to us is open to you.');
                }
            }
        } catch (Exception e) {
            // evidence is a help, never a blocker: a Planner with no numbers still plans
        }
        try {
            // 30 days, grouped by anime: on 9 Dec "the 12 last posts" (2-3 days) let Yami's origin through a third time
            // in two weeks (24 Nov, 1 Dec, 9 Dec, same three facts).
            Map<String, List<String>> byShow = new Map<String, List<String>>();
            for (Anime_Content__c c : [SELECT Anime__r.Name, Topic__c FROM Anime_Content__c
                                       WHERE Status__c = 'Published' AND Slot__c != null AND Topic__c != null
                                       AND CreatedDate = LAST_N_DAYS:30
                                       ORDER BY CreatedDate DESC LIMIT 80]) {
                String show = c.Anime__r == null ? '?' : c.Anime__r.Name;
                if (!byShow.containsKey(show)) byShow.put(show, new List<String>());
                byShow.get(show).add(String.valueOf(c.Topic__c).abbreviate(70));
            }
            List<String> covered = new List<String>();
            for (String show : byShow.keySet()) covered.add(show + ': ' + String.join(byShow.get(show), ' | '));
            if (!covered.isEmpty()) {
                parts.add('ALREADY COVERED in the last 30 days, newest first (a repeat is the same story or the same facts '
                    + 'under a new title; fans notice, and the pipeline stops a script built on the same facts as one of '
                    + 'these). Older stories, every one we ever posted: search_learnings "already covered <show>" (the pipeline blocks '
                    + 'a script on the same facts as any Reel from the last 365 days): ' + String.join(covered, '; '));
            }
            parts.add('MATERIAL (evidence, 9-10 Dec): Reels briefed on one or two facts came back padded and repetitive; the '
                + 'strongest scripts had 3+ distinct facts and one that surprises a fan. Length now follows the material, so a '
                + 'thin topic makes a short Reel - or pick a richer one, or fetch facts first. Shapes: search_craft "story shapes".');
        } catch (Exception e) {
        }
        try {
            Object budget = Playbook.getAll().get('image_budget_today');
            if (budget != null) {
                parts.add('TODAY\'S IMAGE BUDGET: ' + JSON.serialize(budget).abbreviate(400)
                    + ' Neurons reset at 00:00 UTC. The Aura voice is billed per character and costs more than a whole '
                    + 'Reel of drawn frames; Kokoro is free. Spending is yours to allocate.');
            }
        } catch (Exception e) {
        }
        parts.add(airingNow());
        try {
            parts.add(ReelQueue.summary());
        } catch (Exception e) {
        }
        return parts.isEmpty() ? '' : '\n\n' + String.join(parts, '\n');
    }

    /**
     * The owner's direction (11 Dec) and the season the episode desk sees (pipeline/episodes.py writes the playbook key
     * airing_now every few hours): each airing show, its newest episode, whether its verified facts are ready, the next
     * air time. Without this the Planner only knew shows we had already posted.
     */
    @TestVisible
    static String airingNow() {
        String text = 'OWNER\'S DIRECTION (11 Dec): most Reels are about the CURRENT season - the episode that just aired, '
            + 'what fans are asking about it, what comes next - so the fans watching right now find us. Older stories once '
            + 'in a while, best as a bridge to an airing show. Current-season formats: Episode Breakdown, Fans Are Asking, '
            + 'Before Next Episode, Predictions, Season So Far, Hidden Gem, Week In Anime (format field, exact name). They are '
            + 'built from verified episode facts: pick a show below whose line has facts ready, or search_the_web for a '
            + 'recap of its newest episode and name each page in your plan\'s brief as "source: <site> - <page title>" (links '
            + 'you write arrive as URL_Redacted) - the pipeline finds and reads those pages and keeps '
            + 'only what it can quote. Any site that tells the story in text works (not Instagram or Facebook). '
            + 'Let the material choose the format: read what happens in the episode (the "what happens" part of each line '
            + 'below) and ask what kind of Reel that story makes - a chain that keeps escalating, one big reveal, a '
            + 'question fans will argue about, or something else. Use one of the formats above when it fits; when none '
            + 'does, name a new format for this Reel in the format field and describe its shape in the brief. It is told '
            + 'from the same verified episode facts. Anime vs Manga (format field, exact name): what the newest episode '
            + 'changed, cut or added compared with the manga or light novel - ready for a show whose line below says '
            + '"anime vs manga: N verified changes" (from the fan wiki or a comparison article). Loved X? Watch This (exact '
            + 'name): an older story as a bridge - a well-known older show and an airing show that AniList\'s data links '
            + '(fans\' recommendations, the same studio or people, shared themes). A line\'s "bridge: loved X?" is a pair '
            + 'that is ready; or name the airing show, or put "Loved <older show>?" in the topic, and the pipeline finds '
            + 'the other half from the data.';
        try {
            List<Agent_Playbook__c> rows = [SELECT Value__c FROM Agent_Playbook__c WHERE Key__c = 'airing_now' LIMIT 1];
            Object v = rows.isEmpty() ? null : ShowrunnerSupport.parse(rows[0].Value__c);
            if (v instanceof Map<String, Object> && ((Map<String, Object>) v).get('lines') instanceof List<Object>) {
                List<String> lines = new List<String>();
                for (Object o : (List<Object>) ((Map<String, Object>) v).get('lines')) {
                    if (lines.size() < 15) lines.add(String.valueOf(o));
                }
                text += '\nAIRING NOW (updated ' + String.valueOf(((Map<String, Object>) v).get('updated_at')) + ' UTC): '
                    + String.join(lines, '; ');
                Object talk = ((Map<String, Object>) v).get('fan_talk');
                if (talk instanceof List<Object> && !((List<Object>) talk).isEmpty()) {
                    List<String> said = new List<String>();
                    for (Object o : (List<Object>) talk) {
                        if (said.size() < 6) said.add(String.valueOf(o).abbreviate(600));
                    }
                    text += '\nFANS ARE SAYING (AniList episode threads, most-liked comments - what fans feel and ask, '
                        + 'never a fact for a script, never quote a fan by name): ' + String.join(said, '; ');
                }
            }
        } catch (Exception e) {
            // evidence is a help, never a blocker
        }
        return text;
    }

    /**
     * What the Planner is asked when a Reel needs a plan.
     *
     * A banked Reel has no slot and no Scheduled_For__c, and formatting that null time threw before the agent
     * was ever asked: the first restarted queue Reel came back "Agent unavailable: Attempt to de-reference a
     * null object" and rendered the default plan with no topic at all.
     */
    @TestVisible
    static String planPrompt(Anime_Content__c c, String evidence) {
        String what = c.Slot__c == ReelSlotPlanner.CAROUSEL
            ? ' (an IMAGE CAROUSEL post, not a video: 6-8 swipeable fact slides)' : '';
        String intro;
        if (c.Slot__c == ReelQueue.SLOT) {
            List<String> taken = ReelQueue.shows(c.Id);
            intro = ' is a new Reel for the BANK. Every post comes from the bank: when a slot comes, a ready Reel goes out. '
                + 'There is no deadline, so make it properly - research it, pick pictures that fit, and only plan what our '
                + 'verified facts support. The bank holds one Reel per anime (owner\'s rule), so choose an anime that is NOT '
                + 'already in it' + (taken.isEmpty() ? '' : ' (in the bank now: ' + String.join(taken, ', ') + ')') + '.';
        } else intro = ' is the ' + c.Slot__c + ' slot' + what
              + (c.Scheduled_For__c == null ? '.' : ', posting at '
                 + c.Scheduled_For__c.format('HH:mm', InstaAgentConfig.TIMEZONE_ID) + ' IST.');
        return 'EVENT plan_due: Reel ' + c.External_Id__c + intro
            + ' It goes to Instagram, Facebook and YouTube Shorts. Decide what this ' + (what == '' ? 'Reel' : 'carousel')
            + ' should be for the mission (people who love it, watch it to the end, share it, follow, and come back), '
            + 'including its YouTube title and description and your prediction, then submit_plan in this turn.'
            + evidence;
    }

    public class Plan implements Queueable, Database.AllowsCallouts {
        private final List<Id> ids;

        public Plan(List<Id> ids) {
            this.ids = ids;
        }

        public void execute(QueueableContext context) {
            List<Id> fallback = new List<Id>();
            Map<String, String> answers = new Map<String, String>();  // logged after all callouts (no DML before a callout)
            String evidence = planningEvidence();  // once, before the callouts - not per Reel
            for (Anime_Content__c c : [SELECT Id, External_Id__c, Slot__c, Scheduled_For__c, Format__c FROM Anime_Content__c WHERE Id IN :ids]) {
                String answer;
                try {
                    answer = disabled ? 'disabled' : ask(planPrompt(c, evidence));
                } catch (Exception e) {
                    answer = 'Agent unavailable: ' + e.getMessage();
                }
                answers.put(c.External_Id__c, answer);
                Anime_Content__c now = [SELECT Showrunner_Directive__c, Status__c FROM Anime_Content__c WHERE Id = :c.Id];
                if (String.isBlank(now.Showrunner_Directive__c) && now.Status__c == 'Queued') {
                    fallback.add(c.Id);
                }
            }
            // The bank must keep filling (owner), so a Reel the Planner did not plan is made anyway: the pipeline picks a
            // trending topic itself, avoiding the anime already in the bank. That is a fallback, not a strategy - it only
            // runs when no agent answered.
            if (!fallback.isEmpty() && !Test.isRunningTest()) {
                System.enqueueJob(new ReelDispatchQueueable(fallback, ReelDispatchQueueable.GENERATE));
            }
            for (String reelId : answers.keySet()) {
                String note = fallback.isEmpty() ? '' : '\n(No plan submitted: made anyway, the pipeline picks the topic.)';
                ShowrunnerSupport.log('Planner', 'Handled event', reelId, 'EVENT plan_due ' + reelId + '\n\nShowrunner: '
                    + answers.get(reelId) + note, false, 'info');
            }
            AiBudget.flush();
        }
    }

    /** Once a day: the Strategist audits results, strategy and the system itself. */
    public static void dailyReview(Datetime now) {
        Date today = Date.valueOf(now.format('yyyy-MM-dd', InstaAgentConfig.TIMEZONE_ID));
        if ([SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Daily review' AND CreatedDate >= :now.addHours(-20)] > 0) {
            return;
        }
        System.enqueueJob(new Wake(new List<String>{
            'EVENT daily_review: It is the end of ' + String.valueOf(today) + '. Run your daily review of the channel as its owner: '
            + 'get_mission_progress, get_scoreboard, get_audience_voice, get_playbook, journal read, get_system_health and the libraries. '
            + 'What moved toward the mission today and why? What do fans love or dislike? Decide what to keep, change (playbook, with evidence) '
            + 'or test next; save what you learned (add_knowledge), book check-ins for open questions, request_improvement for anything broken, '
            + 'and write the day in your journal for the owner.'
        }, 'Strategist', 'Daily review'));
    }

    /** Talks to the agent (one message per event) and logs its answer. */
    public class Wake implements Queueable, Database.AllowsCallouts {
        private final List<String> events;
        private final String agent;
        private final String action;

        public Wake(List<String> events) {
            this(events, 'Showrunner', 'Handled event');
        }

        public Wake(List<String> events, String agent, String action) {
            this.events = events;
            this.agent = agent;
            this.action = action;
        }

        public void execute(QueueableContext context) {
            Set<String> seen = new Set<String>();
            for (String event : events) {
                String reelId = event.substringBetween('Reel ', ' ');
                if (reelId != null && (event.startsWith('EVENT reel_held') || event.startsWith('EVENT reel_failed'))) {
                    // One Reel, one wake-up. Several updates in a second each fired an event, each woke the agent, and
                    // each wake-up remade the Reel - Q-20261209-192705 was rebuilt 7 times in 90 minutes that way.
                    if (seen.contains(reelId) || !stillNeedsAgent(event, reelId)) continue;
                    seen.add(reelId);
                }
                String answer;
                try {
                    answer = ask(event + '\nInvestigate with your tools and act now. Finish with a one-paragraph summary of what you decided and why.');
                } catch (Exception e) {
                    answer = 'Agent unavailable: ' + e.getMessage();
                }
                ShowrunnerSupport.log(agent, action, reelId, event + '\n\nShowrunner: ' + answer, false, 'info');
            }
            finishOutOfRemakes(events);
            AiBudget.flush();
        }
    }

    /**
     * Is the Reel still in the state the event describes, with nothing already rebuilding it? If another wake-up got
     * there first (a remake is in flight, or it was approved), this one has nothing to do.
     */
    @TestVisible
    static Boolean stillNeedsAgent(String event, String reelId) {
        List<Anime_Content__c> rows = [SELECT Id, Status__c, Approval_Status__c, Hold_Reason__c FROM Anime_Content__c
                                       WHERE External_Id__c = :reelId LIMIT 1];
        if (rows.isEmpty()) return false;
        Anime_Content__c c = rows[0];
        if ([SELECT COUNT() FROM Video_Job__c WHERE Content__c = :c.Id AND Status__c IN ('Dispatched', 'Running')] > 0) return false;
        if (c.Approval_Status__c == 'Rejected') return false;
        if (event.startsWith('EVENT reel_held')) {
            return c.Status__c == 'Rendered' && c.Approval_Status__c == 'Pending' && c.Hold_Reason__c != null;
        }
        return c.Status__c == 'Failed';
    }

    /**
     * A held Reel with no remakes left is decided in code right after the Editor's turn (agents sometimes say
     * "I approved it" without calling decide_reel): post the best version, unless the fact checker flagged it.
     */
    public static void finishOutOfRemakes(List<String> events) {
        Set<String> ids = new Set<String>();
        for (String event : events) {
            if (event.startsWith('EVENT reel_held')) ids.add(event.substringBetween('Reel ', ' '));
        }
        if (ids.isEmpty()) return;
        // Automation off = the owner paused posting: a held Reel waits for the owner, nothing is approved in code
        // (12 Dec: a test Reel was posted by this rule while posting was paused).
        if (InstaAgentConfig.get().Automation_Enabled__c != true) return;
        for (Anime_Content__c c : [SELECT Id, External_Id__c, Slot__c, Hold_Reason__c, QA_Issues__c, Render_Report__c, Remakes__c
                                   FROM Anime_Content__c WHERE External_Id__c IN :ids AND Status__c = 'Rendered'
                                   AND Approval_Status__c = 'Pending' AND Hold_Reason__c != null]) {
            if (c.Hold_Reason__c.startsWith('Posting limit') || c.Hold_Reason__c.startsWith('Showrunner:')) continue;
            if (c.Remakes__c == null || c.Remakes__c < ShowrunnerSupport.MAX_REMAKES) continue;
            if (ReelRecheck.waitingForChecker(c.QA_Issues__c)) {  // never post a Reel the checker has not seen
                if (!ReelRecheck.onlyChecker(c.QA_Issues__c)) {  // other problems too and no remakes left: let it go
                    update new Anime_Content__c(Id = c.Id, Approval_Status__c = 'Rejected',
                        Hold_Reason__c = 'Dropped: the quality checker never saw it, other problems, no remakes left');
                }
                continue;  // only the checker was missing: ReelRecheck asks it again
            }
            Boolean factProblem = ShowrunnerSupport.factProblem(c);
            Boolean badVideo = ShowrunnerSupport.failedVideoCheck(c);
            if (factProblem || badVideo) {
                // This version cannot go out - a claim is wrong, or the video shows the wrong person / not anime /
                // another creator's mark / scored under 5, and there are no remakes left. The bank simply makes another.
                String why = factProblem ? 'fact problem' : 'failed the video check';
                update new Anime_Content__c(Id = c.Id, Approval_Status__c = 'Rejected', Hold_Reason__c = 'Dropped: ' + why + ', no remakes left');
                ShowrunnerSupport.log('Ops', 'Skipped Reel', c.External_Id__c, 'No remakes left and it ' + why + ': '
                    + 'this version cannot be posted. Dropped; the bank makes another.', false, 'info');
            } else if (c.Slot__c == ReelQueue.SLOT) {
                // the best version stays in the bank as ready; approving it would publish it now, at no slot's minute
                update new Anime_Content__c(Id = c.Id, Hold_Reason__c = null);
                ShowrunnerSupport.log('Ops', 'Bank kept', c.External_Id__c, 'No remakes left: the best version stays in the bank, ready for a slot.', false, 'info');
            } else {
                update new Anime_Content__c(Id = c.Id, Approval_Status__c = 'Approved', Hold_Reason__c = null);
                ShowrunnerSupport.log('Ops', 'Auto-approved', c.External_Id__c, 'No remakes left: posting the best version (owner rule: no empty slots).', false, 'info');
            }
        }
    }

    public static String ask(String message) {
        if (Test.isRunningTest()) {
            return answerText('{"type":"Text","value":"test"}');
        }
        Invocable.Action action = Invocable.Action.createCustomAction('generateAiAgentResponse', AGENT);
        action.setInvocationParameter('userMessage', message);
        Invocable.Action.Result result = action.invoke()[0];
        AiBudget.note('agents');
        if (!result.isSuccess()) {
            return 'Agent error: ' + JSON.serialize(result.getErrors()).abbreviate(500);
        }
        return answerText(String.valueOf(result.getOutputParameters().get('agentResponse')));
    }

    /** The agent replies {"type":"Text","value":"..."}; return the text. */
    @TestVisible
    private static String answerText(String response) {
        Object parsed = ShowrunnerSupport.parse(response);
        if (parsed instanceof Map<String, Object> && ((Map<String, Object>) parsed).get('value') != null) {
            return String.valueOf(((Map<String, Object>) parsed).get('value'));
        }
        return response;
    }
}
