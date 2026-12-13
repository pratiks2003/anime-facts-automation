/**
 * Hourly heartbeat (scheduled at minute 40): the learning loop, the daily review, check-ins, the carousel slot,
 * and timing out jobs that never called back. Reels themselves run on the bank's ten-minute heartbeat (ReelQueueRelease).
 *
 * Schedule once from Anonymous Apex:  ReelScheduler.scheduleHourly();
 */
public with sharing class ReelScheduler implements Schedulable {
    public static final String JOB_NAME = 'InstaAgent Reel Scheduler';
    public static final Integer JOB_TIMEOUT_MINUTES = 75;

    public void execute(SchedulableContext context) {
        tick(Datetime.now());
    }

    public static void tick(Datetime now) {
        timeOutStaleJobs(now);
        if (!InstaAgentConfig.get().Automation_Enabled__c) {
            return;
        }
        try {  // the learning loop: score results, judge the agents' strategy changes (rolls back what hurt)
            Scoreboard.refresh(now);
            Playbook.review();
        } catch (Exception e) {
            ShowrunnerSupport.log('Ops', 'Scoreboard error', null, e.getMessage(), false, 'warning');
        }
        if (Integer.valueOf(now.format('H', InstaAgentConfig.TIMEZONE_ID)) == 23) {
            ShowrunnerEvents.dailyReview(now);  // the Strategist audits the whole system once a day
        }
        List<Anime_Content__c> planned = ReelSlotPlanner.planDue(now);  // the carousel only; Reels come from the bank
        if (!planned.isEmpty()) {
            ShowrunnerEvents.planSlots(new List<Id>(new Map<Id, Anime_Content__c>(planned).keySet()));
        }
        try {
            ShowrunnerCheckIn.fireDue(now);  // the agents' own follow-ups
        } catch (Exception e) {
            ShowrunnerSupport.log('Ops', 'Check-in error', null, e.getMessage(), false, 'warning');
        }
        releasePostingLimitHolds(now);
        nudgeUndecidedReels(now);
        try {
            CopilotFixDispatch.sendMostReported(now);  // the problem the agents report most goes to Copilot next
        } catch (Exception e) {
            ShowrunnerSupport.log('Ops', 'Copilot triage error', null, e.getMessage(), false, 'warning');
        }
        try {
            RivalStudy.run(now);  // one rival post a day is measured, and its lessons reach the Planner
        } catch (Exception e) {
            ShowrunnerSupport.log('Insights', 'Rival study error', null, e.getMessage(), false, 'warning');
        }
        try {
            ExperimentWatch.run(now);  // a finished experiment wakes its owner to decide
        } catch (Exception e) {
            ShowrunnerSupport.log('Strategist', 'Experiment watch error', null, e.getMessage(), false, 'warning');
        }
        try {
            // a full org refuses new records, which would stop the channel posting: do not wait for tonight's cleanup
            DataRetention.cleanIfUrgent(now);
        } catch (Exception e) {
            ShowrunnerSupport.log('Ops', 'Storage guard error', null, e.getMessage(), false, 'warning');
        }
        try {
            ResearchDispatch.maybe(now);  // fresh trends 1-2 h before each Reel slot
        } catch (Exception e) {
            ShowrunnerSupport.log('Ops', 'Research error', null, e.getMessage(), false, 'warning');
        }
        try {
            EpisodeDeskDispatch.maybe(now);  // the season and its newest episodes, every ~3 h (GitHub's cron never ran it)
        } catch (Exception e) {
            ShowrunnerSupport.log('Ops', 'Episode desk error', null, e.getMessage(), false, 'warning');
        }
    }

    public static final Integer UNDECIDED_MINUTES = 40;

    /**
     * Safety net for "no owner holds": a Reel held by the quality gate must be decided by the Editor agent.
     * Undecided after 40 min -> wake the agent again (once). Still undecided 40 min later -> post the best version,
     * unless the fact checker flagged it (then it is skipped and the owner gets an FYI).
     */
    public static void nudgeUndecidedReels(Datetime now) {
        List<Anime_Content__c> stuck = [SELECT Id, External_Id__c, Slot__c, Hold_Reason__c, Render_Report__c, QA_Issues__c FROM Anime_Content__c
                                        WHERE Status__c = 'Rendered' AND Approval_Status__c = 'Pending' AND Hold_Reason__c != null
                                        AND LastModifiedDate < :now.addMinutes(-UNDECIDED_MINUTES)
                                        AND Slot__c != null AND Slot__c != 'Manual'
                                        AND (Scheduled_For__c >= :now.addHours(-12) OR Slot__c = :ReelQueue.SLOT)
                                        LIMIT 5];  // today's scheduled slots and the bank - never old test / manual Reels
        List<String> wake = new List<String>();
        for (Anime_Content__c c : stuck) {
            if (c.Hold_Reason__c.startsWith('Posting limit')) continue;
            if (c.Hold_Reason__c.startsWith(ReelQueue.WAITING)) continue;  // not undecided: its slot has not come yet
            // never seen by the quality checker: keeping it as ready would post it unchecked (owner rule: never).
            // Only that wrong with it -> ReelRecheck sends it back to the checker. A real problem too -> the Editor is
            // nudged as usual, and if it still does nothing the Reel is dropped so the bank makes another.
            Boolean unseen = ReelRecheck.waitingForChecker(c.QA_Issues__c);
            if (unseen && ReelRecheck.onlyChecker(c.QA_Issues__c)) continue;
            Integer nudges = [SELECT COUNT() FROM Agent_Activity__c WHERE Reel__c = :c.External_Id__c AND Action__c = 'Nudge'];
            if (nudges == 0) {
                ShowrunnerSupport.log('Ops', 'Nudge', c.External_Id__c, 'Held ' + UNDECIDED_MINUTES + '+ min without a decision; asking the Editor again.', false, 'info');
                wake.add('EVENT reel_held: Reel ' + c.External_Id__c + ' is STILL waiting for your decision (held ' + UNDECIDED_MINUTES
                    + '+ min). Hold reason: ' + c.Hold_Reason__c + ' Decide now: call remake_reel with your brief, or decide_reel approve.');
            } else if (unseen) {
                update new Anime_Content__c(Id = c.Id, Approval_Status__c = 'Rejected',
                    Hold_Reason__c = 'Dropped: the quality checker never saw it and it has other problems nobody fixed');
                ShowrunnerSupport.log('Ops', 'Skipped Reel', c.External_Id__c, 'Undecided after a nudge, never seen by the quality '
                    + 'checker and with other problems: dropped instead of posting unchecked. The bank makes another.', false, 'info');
            } else {
                Boolean factProblem = ShowrunnerSupport.factProblem(c);
                Boolean badVideo = ShowrunnerSupport.failedVideoCheck(c);
                if (factProblem || badVideo) {
                    String why = factProblem ? 'fact problem' : 'failed the video check';
                    update new Anime_Content__c(Id = c.Id, Approval_Status__c = 'Rejected', Hold_Reason__c = 'Skipped: ' + why + ' and no agent decision');
                    ShowrunnerSupport.log('Ops', 'Skipped Reel', c.External_Id__c, 'No agent decision and it ' + (factProblem
                        ? 'has a fact the checker flagged' : 'failed the video check (wrong person, not anime, a mark or a low score)')
                        + ': skipped. The bank makes another.', !badVideo || factProblem, 'info');
                } else if (c.Slot__c == ReelQueue.SLOT) {
                    // Nobody decided, and nothing is wrong with its facts: the version we have goes back in the bank as
                    // ready. Approving it here would publish it at once, at a minute no slot chose.
                    update new Anime_Content__c(Id = c.Id, Hold_Reason__c = null);
                    ShowrunnerSupport.log('Ops', 'Bank kept', c.External_Id__c,
                        'Held and undecided after a nudge, with no fact problem: kept in the bank as ready. Hold was: '
                        + c.Hold_Reason__c, false, 'info');
                } else {
                    update new Anime_Content__c(Id = c.Id, Approval_Status__c = 'Approved', Hold_Reason__c = null);
                    ShowrunnerSupport.log('Ops', 'Auto-approved', c.External_Id__c, 'No agent decision after a nudge: posting the best version (owner rule: no holds).', false, 'warning');
                }
            }
        }
        if (!wake.isEmpty()) {
            System.enqueueJob(new ShowrunnerEvents.Wake(wake));
        }
    }

    /** Reels that only waited for the posting limit are posted automatically once the window allows. */
    public static void releasePostingLimitHolds(Datetime now) {
        Map<String, Object> policy = InstaAgentConfig.postingPolicy();
        if ((Boolean) policy.get('enabled') && (Integer) policy.get('posts_last_24h') >= (Integer) policy.get('max_per_day')) {
            return;
        }
        Integer gap = (Integer) policy.get('min_gap_minutes');
        List<Social_Post__c> last = [SELECT Published_At__c FROM Social_Post__c WHERE Status__c = 'Published' AND Published_At__c != null
                                     ORDER BY Published_At__c DESC LIMIT 1];
        if ((Boolean) policy.get('enabled') && !last.isEmpty() && last[0].Published_At__c > now.addMinutes(-gap)) {
            return;
        }
        List<Anime_Content__c> waiting = [SELECT Id FROM Anime_Content__c WHERE Status__c = 'Rendered' AND Approval_Status__c = 'Pending'
                                          AND Hold_Reason__c LIKE 'Posting limit%' ORDER BY CreatedDate ASC LIMIT 1];
        if (!waiting.isEmpty()) {
            update new Anime_Content__c(Id = waiting[0].Id, Approval_Status__c = 'Approved', Hold_Reason__c = null);
            ShowrunnerSupport.log('Ops', 'Released posting-limit wait', null, 'Posting window open again', false, 'info');
        }
    }

    public static void timeOutStaleJobs(Datetime now) {
        Datetime cutoff = now.addMinutes(-JOB_TIMEOUT_MINUTES);
        List<Video_Job__c> stale = [
            SELECT Id, Content__c
            FROM Video_Job__c
            WHERE Status__c IN ('Dispatched', 'Running') AND Dispatched_At__c < :cutoff
        ];
        if (stale.isEmpty()) {
            return;
        }
        Set<Id> contentIds = new Set<Id>();
        for (Video_Job__c j : stale) {
            j.Status__c = 'Timed Out';
            j.Completed_At__c = now;
            j.Error_Message__c = 'No callback from GitHub within ' + JOB_TIMEOUT_MINUTES + ' minutes';
            contentIds.add(j.Content__c);
        }
        update stale;
        List<Anime_Content__c> contents = [
            SELECT Id
            FROM Anime_Content__c
            WHERE Id IN :contentIds AND Status__c IN ('Queued', 'Generating', 'Publishing')
        ];
        for (Anime_Content__c c : contents) {
            c.Status__c = 'Failed';
            c.Error_Message__c = 'GitHub job timed out';
        }
        update contents;
    }

    public static Id scheduleHourly() {
        for (CronTrigger ct : [SELECT Id FROM CronTrigger WHERE CronJobDetail.Name = :JOB_NAME]) {
            System.abortJob(ct.Id);
        }
        return System.schedule(JOB_NAME, '0 40 * * * ?', new ReelScheduler());
    }
}
