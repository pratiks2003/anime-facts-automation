/**
 * A Reel held ONLY because the quality checker (Gemini, with Cloudflare vision as backup) was unavailable has nothing
 * wrong with it that anyone could fix - it just was never looked at. Until 10 Dec nothing ever looked again: such a Reel
 * sat in the bank until it expired (Q-20261210-020503, -022505), and two other paths could even post it unchecked.
 *
 * Owner rule: every Reel passes the quality checker, never post unchecked. So:
 *  - run() (bank heartbeat, every 10 minutes) sends one such Reel back with directive mode "recheck": the pipeline asks the
 *    checker first (one tiny request) and, if it answers, renders the SAME script and shots again so it can look. If it
 *    is still down, the Reel goes straight back to held with no render. Spaced 45 min, 2 h, 4 h, 8 h, 12 h - Gemini's
 *    free quota resets at midnight Pacific, so the later tries land after a reset. Not a remake: Remakes__c is untouched.
 *  - waitingForChecker() lets the approve / keep-as-ready paths refuse such a Reel.
 * A Reel that also has a real problem (missing pictures, wrong character, facts) is left to the Editor as before.
 */
public without sharing class ReelRecheck {
    public static final String CHECKER = 'quality checker (Gemini) unavailable';
    public static final String MODE = 'recheck';
    public static final List<Integer> WAIT_MINUTES = new List<Integer>{ 45, 120, 240, 480, 720 };

    /** True when the checker never saw this Reel (whatever else is wrong with it). */
    public static Boolean waitingForChecker(String qaIssues) {
        return qaIssues != null && qaIssues.containsIgnoreCase(CHECKER);
    }

    /** True when the ONLY issue is that the checker was unavailable. */
    public static Boolean onlyChecker(String qaIssues) {
        if (String.isBlank(qaIssues)) return false;
        Boolean found = false;
        for (String line : qaIssues.split('\n')) {
            if (String.isBlank(line)) continue;
            if (!line.containsIgnoreCase(CHECKER)) return false;
            found = true;
        }
        return found;
    }

    /** Is this Reel due for another try at `now`? */
    @TestVisible
    static Boolean due(Anime_Content__c c, Datetime now) {
        Integer done = c.Checker_Retries__c == null ? 0 : c.Checker_Retries__c.intValue();
        if (done >= WAIT_MINUTES.size()) return false;
        Datetime since = c.Checker_Retry_At__c != null ? c.Checker_Retry_At__c : c.LastModifiedDate;
        return since == null || since <= now.addMinutes(-WAIT_MINUTES[done]);
    }

    /** Send back at most one waiting Reel. Returns it, or null. */
    public static Anime_Content__c run(Datetime now) {
        List<Anime_Content__c> held = [SELECT Id, External_Id__c, QA_Issues__c, Hold_Reason__c, Showrunner_Directive__c,
                                       Checker_Retries__c, Checker_Retry_At__c, LastModifiedDate, Script_JSON__c
                                       FROM Anime_Content__c
                                       WHERE Status__c = 'Rendered' AND Approval_Status__c = 'Pending' AND Hold_Reason__c != null
                                       AND Slot__c != null AND Slot__c != 'Manual'
                                       AND CreatedDate >= :now.addHours(-ReelQueue.TTL_HOURS)
                                       ORDER BY CreatedDate ASC LIMIT 20];
        Set<Id> busy = new Set<Id>();
        for (Video_Job__c j : [SELECT Content__c FROM Video_Job__c WHERE Content__c IN :held AND Status__c IN ('Dispatched', 'Running')]) {
            busy.add(j.Content__c);
        }
        for (Anime_Content__c c : held) {
            if (busy.contains(c.Id) || !onlyChecker(c.QA_Issues__c) || String.isBlank(c.Script_JSON__c) || !due(c, now)) continue;
            if (Limits.getQueueableJobs() >= Limits.getLimitQueueableJobs()) return null;
            Object old = ShowrunnerSupport.parse(c.Showrunner_Directive__c);
            Map<String, Object> directive = old instanceof Map<String, Object>
                ? new Map<String, Object>((Map<String, Object>) old) : new Map<String, Object>();
            directive.put('mode', MODE);
            directive.put('held_reason', c.Hold_Reason__c);
            Integer attempt = (c.Checker_Retries__c == null ? 0 : c.Checker_Retries__c.intValue()) + 1;
            update new Anime_Content__c(Id = c.Id, Showrunner_Directive__c = JSON.serialize(directive).abbreviate(5000),
                Status__c = 'Queued', Hold_Reason__c = null, Checker_Retries__c = attempt, Checker_Retry_At__c = now);
            System.enqueueJob(new ReelDispatchQueueable(new List<Id>{ c.Id }, ReelDispatchQueueable.GENERATE));
            ShowrunnerSupport.log('Ops', 'Recheck', c.External_Id__c, 'Held only because the quality checker was unavailable: '
                + 'asking it again (try ' + attempt + ' of ' + WAIT_MINUTES.size() + '). Same script and shots; if the checker '
                + 'is still down the Reel goes straight back to held, nothing is posted unchecked.', false, 'info');
            return c;
        }
        return null;
    }
}
