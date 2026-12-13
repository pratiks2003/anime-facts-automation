/**
 * Agents fix code without the owner or Claude: a new improvement request starts copilot-fix.yml, where GitHub Copilot
 * (the owner's Copilot plan) changes the Python code, our tests run, and the pull request merges itself when safe.
 * Capped per day because the free Copilot allowance is small.
 */
public with sharing class CopilotFixDispatch implements Queueable, Database.AllowsCallouts {
    public static final String WORKFLOW = 'copilot-fix.yml';
    public static final Integer MAX_PER_DAY = 2;

    private final Id activityId;
    private final String title;
    private final String details;

    public CopilotFixDispatch(Id activityId, String title, String details) {
        this.activityId = activityId;
        this.title = title;
        this.details = details;
    }

    /** Returns true when a Copilot fix was queued for this request. */
    public static Boolean maybe(Id activityId, String title, String details) {
        if (!allowanceLeft(Datetime.now()) || Limits.getQueueableJobs() >= Limits.getLimitQueueableJobs()) {
            return false;
        }
        System.enqueueJob(new CopilotFixDispatch(activityId, title, details));
        return true;
    }

    /** The owner's HQ switch (Copilot_Fixes__c). Off = nothing goes to Copilot; requests are only filed. */
    public static Boolean enabled() {
        InstaAgent_Settings__c s = InstaAgent_Settings__c.getOrgDefaults();
        return s != null && s.Copilot_Fixes__c == true;
    }

    /**
     * MAX_PER_DAY in the last 24 hours. It used to count LAST_N_DAYS:1, which is yesterday AND today: two fixes late on
     * 8 Dec used up all of 9 Dec, and none of that day's ~60 requests reached Copilot.
     */
    public static Boolean allowanceLeft(Datetime now) {
        if (!enabled()) return false;
        return [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Copilot fix started'
                AND CreatedDate >= :now.addHours(-24)] < MAX_PER_DAY;
    }

    /**
     * Hourly (ReelScheduler): when allowance is left, send Copilot the open request reported most often that it has not
     * worked on yet - the problem the agents keep hitting, not whichever happened to be filed first. Returns its id.
     */
    public static Id sendMostReported(Datetime now) {
        if (!allowanceLeft(now)) return null;
        Set<String> sent = new Set<String>();
        for (Agent_Activity__c a : [SELECT Reel__c FROM Agent_Activity__c WHERE Action__c = 'Copilot fix started'
                                    AND Reel__c != null AND CreatedDate = LAST_N_DAYS:30]) {
            sent.add(a.Reel__c);
        }
        Agent_Activity__c best = null;
        Integer bestReports = 0;
        for (Agent_Activity__c a : [SELECT Id, Name, Details__c FROM Agent_Activity__c
                                    WHERE Action__c = :ShowrunnerRequestImprovement.ACTION AND Resolved__c = false
                                    ORDER BY CreatedDate ASC LIMIT 300]) {
            if (sent.contains(String.valueOf(a.Id))) continue;
            Integer n = ShowrunnerRequestImprovement.reports(a);
            if (n > bestReports) { best = a; bestReports = n; }
        }
        if (best == null || !maybe(best.Id, best.Name, (best.Details__c == null ? '' : best.Details__c))) return null;
        return best.Id;
    }

    public void execute(QueueableContext context) {
        String outcome;
        try {
            GitHubService.dispatchWorkflow(InstaAgentConfig.repository(), WORKFLOW, new Map<String, String>{
                'title' => title.abbreviate(80), 'details' => details.abbreviate(4000), 'activity_id' => String.valueOf(activityId) });
            outcome = 'GitHub Copilot is working on "' + title + '". The pull request merges itself when our tests pass.';
        } catch (Exception e) {
            outcome = 'Could not start the Copilot fix for "' + title + '": ' + e.getMessage();
        }
        // the request id goes in Reel__c so sendMostReported never sends the same request twice
        ShowrunnerSupport.log('Ops', 'Copilot fix started', activityId == null ? null : String.valueOf(activityId), outcome, false, 'info');
    }
}
