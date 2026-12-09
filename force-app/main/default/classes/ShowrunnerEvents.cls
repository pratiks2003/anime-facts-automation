/**
 * Events -> Showrunner. Due slots go to the Planner; when a Reel is held by the quality gate or fails, the Showrunner agent is woken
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
            Boolean ownHold = c.Hold_Reason__c != null && c.Hold_Reason__c.startsWith('Showrunner:');
            Boolean newlyHeld = c.Status__c == 'Rendered' && c.Approval_Status__c == 'Pending' && c.Hold_Reason__c != null
                && !ownHold && c.Hold_Reason__c != old.Hold_Reason__c;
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
            List<String> just = new List<String>();
            for (Anime_Content__c c : [SELECT Anime__r.Name, Topic__c FROM Anime_Content__c
                                       WHERE Status__c = 'Published' AND Slot__c != null
                                       ORDER BY CreatedDate DESC LIMIT 4]) {
                just.add((c.Anime__r == null ? '?' : c.Anime__r.Name) + ' - ' + String.valueOf(c.Topic__c).abbreviate(60));
            }
            if (!just.isEmpty()) {
                parts.add('JUST POSTED (do not repeat these): ' + String.join(just, '; '));
            }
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
        try {
            parts.add(ReelQueue.summary() + ' A banked Reel is made with no deadline, so research, pictures and the '
                + 'edit get as long as they need - the 135-minute slot window is the only reason to rush.');
        } catch (Exception e) {
        }
        return parts.isEmpty() ? '' : '\n\n' + String.join(parts, '\n');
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
        String intro = c.Slot__c == ReelQueue.SLOT
            ? ' is for the QUEUE: no slot and no deadline. It posts when a due slot draws it, so take the time to '
              + 'make it properly - research it, pick pictures that fit, and only submit a plan our verified facts support.'
            : ' is the ' + c.Slot__c + ' slot' + what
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
            // "Never miss a slot because the agent was busy" is why an unplanned Reel renders anyway. A banked
            // Reel has no slot to miss, so the same fallback just spends Neurons on a Reel nobody chose - which
            // is exactly what it did: topic null, the default plan, a second render of a Reel already held.
            List<Anime_Content__c> unplanned = new List<Anime_Content__c>();
            List<Id> slotsToRender = new List<Id>();
            for (Anime_Content__c c : [SELECT Id, External_Id__c, Slot__c FROM Anime_Content__c WHERE Id IN :fallback]) {
                if (c.Slot__c == ReelQueue.SLOT) {
                    unplanned.add(new Anime_Content__c(Id = c.Id, Approval_Status__c = 'Rejected',
                        Hold_Reason__c = 'Dropped from the queue: no plan was submitted, and a banked Reel has no slot to save.'));
                } else {
                    slotsToRender.add(c.Id);
                }
            }
            if (!unplanned.isEmpty()) {
                update unplanned;
            }
            if (!slotsToRender.isEmpty() && !Test.isRunningTest()) {
                System.enqueueJob(new ReelDispatchQueueable(slotsToRender, ReelDispatchQueueable.GENERATE));
            }
            for (String reelId : answers.keySet()) {
                String note = slotsToRender.isEmpty() ? '' : '\n(No plan submitted for some slots: rendered with the default plan.)';
                if (!unplanned.isEmpty()) {
                    note += '\n(No plan submitted for a banked Reel: dropped from the queue rather than rendered unplanned.)';
                }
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
            for (String event : events) {
                String reelId = event.substringBetween('Reel ', ' ');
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
     * A held Reel with no remakes left is decided in code right after the Editor's turn (agents sometimes say
     * "I approved it" without calling decide_reel): post the best version, unless the fact checker flagged it.
     */
    public static void finishOutOfRemakes(List<String> events) {
        Set<String> ids = new Set<String>();
        for (String event : events) {
            if (event.startsWith('EVENT reel_held')) ids.add(event.substringBetween('Reel ', ' '));
        }
        if (ids.isEmpty()) return;
        for (Anime_Content__c c : [SELECT Id, External_Id__c, Hold_Reason__c, QA_Issues__c, Render_Report__c, Remakes__c
                                   FROM Anime_Content__c WHERE External_Id__c IN :ids AND Status__c = 'Rendered'
                                   AND Approval_Status__c = 'Pending' AND Hold_Reason__c != null]) {
            if (c.Hold_Reason__c.startsWith('Posting limit') || c.Hold_Reason__c.startsWith('Showrunner:')) continue;
            if (c.Remakes__c == null || c.Remakes__c < ShowrunnerSupport.MAX_REMAKES) continue;
            Boolean factProblem = (c.QA_Issues__c != null && c.QA_Issues__c.containsIgnoreCase('fact checker flagged'))
                || (c.Render_Report__c != null && c.Render_Report__c.replace(' ', '').contains('"pass":false'));
            if (factProblem) {
                // This version cannot go out - a claim is wrong and there are no remakes left to fix it. That is a
                // verdict on the Reel, never on the slot: on 8 Dec this branch left the Midday slot dead on the board
                // for an hour, until the hourly net happened to tick. The slot starts over in the same breath now.
                update new Anime_Content__c(Id = c.Id, Approval_Status__c = 'Rejected', Hold_Reason__c = 'Skipped: fact problem, no remakes left');
                Boolean restarted = !ReelRescue.rescueNow(new Set<Id>{ c.Id }, Datetime.now()).isEmpty();
                ShowrunnerSupport.log('Ops', 'Skipped Reel', c.External_Id__c, 'No remakes left and the fact checker flagged it: this version cannot be posted. '
                    + (restarted ? 'The slot has been started over and goes back to the Planner.' : 'The slot could not be started over (already restarted, or a job is still running).'),
                    !restarted, 'info');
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
