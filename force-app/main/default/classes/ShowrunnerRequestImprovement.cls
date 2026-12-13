/**
 * Showrunner action: report a gap in the system itself (stale data, missing tool, editor limit) to the developers.
 *
 * A request that repeats an open one is added to it as another report instead of filed again. Until 9 Dec only an
 * identical title counted as a repeat, and the agents word things differently every time: 94 open requests, ~60 in one
 * day, most of them the same three problems. The number of reports is what CopilotFixDispatch.sendMostReported uses
 * to choose what Copilot works on next.
 */
public with sharing class ShowrunnerRequestImprovement {
    public static final String ACTION = 'Improvement request';
    public static final String AGAIN = '\n\n--- Reported again ';

    public class Request {
        @InvocableVariable(label='Title' description='Short name of the problem or missing capability' required=true)
        public String title;
        @InvocableVariable(label='Details' description='What is wrong or missing, the evidence, and what it costs in views' required=true)
        public String details;
    }
    public class Result {
        @InvocableVariable(label='Outcome' description='Filed or already open')
        public String outcome;
    }

    @InvocableMethod(label='Request Improvement' description='Files an improvement request for the developers when the system (not one Reel) has a gap.')
    public static List<Result> run(List<Request> requests) {
        Request q = requests[0];
        Result r = new Result();
        String title = q.title == null ? 'Improvement' : q.title.trim().abbreviate(80);
        String details = q.details == null ? '' : q.details;
        Agent_Activity__c same = similarOpen(title, null);
        if (same != null) {
            addReport(same, details);
            update same;
            r.outcome = 'Already open, your report was added to it (' + reports(same) + ' reports): ' + same.Name
                + '. The most-reported open problem is the next one GitHub Copilot works on.';
            return new List<Result>{ r };
        }
        Agent_Activity__c filed = new Agent_Activity__c(Name = title, Agent__c = 'Strategist', Action__c = ACTION,
            Severity__c = 'info', Needs_Owner__c = false, Details__c = (title + '\n' + details).abbreviate(5000));
        insert filed;
        r.outcome = 'Filed: ' + title;
        // GitHub Copilot drafts the change: Python fixes merge themselves when tests pass; Salesforce ones wait for the owner
        if (CopilotFixDispatch.maybe(filed.Id, title, details)) {
            r.outcome += '. GitHub Copilot is drafting a fix: Python changes go live by themselves when our tests pass; '
                + 'Salesforce changes (Apex, agent, fields) wait as a pull request for the owner to review and deploy.';
        } else if (!CopilotFixDispatch.enabled()) {
            r.outcome += '. Copilot fixes are switched off on the HQ page; the request stays filed for the owner.';
        } else {
            r.outcome += '. Copilot\'s daily allowance is used; the most-reported open problem goes next.';
        }
        return new List<Result>{ r };
    }

    /** How many times a request has been reported. */
    public static Integer reports(Agent_Activity__c a) {
        return a.Details__c == null ? 1 : a.Details__c.countMatches(AGAIN.trim()) + 1;
    }

    static void addReport(Agent_Activity__c a, String details) {
        String add = AGAIN + Datetime.now().format('d MMM HH:mm', InstaAgentConfig.TIMEZONE_ID) + ' IST: ' + details.abbreviate(600);
        String current = a.Details__c == null ? '' : a.Details__c;
        if (current.length() + add.length() > 5000) {
            add = AGAIN + Datetime.now().format('d MMM HH:mm', InstaAgentConfig.TIMEZONE_ID) + ' IST';  // still counted
        }
        a.Details__c = (current + add).abbreviate(5000);
    }

    /** An open request about the same thing, or null. */
    public static Agent_Activity__c similarOpen(String title, Id exceptId) {
        Set<String> mine = words(title);
        for (Agent_Activity__c a : [SELECT Id, Name, Details__c FROM Agent_Activity__c
                                    WHERE Action__c = :ACTION AND Resolved__c = false AND Id != :exceptId
                                    ORDER BY CreatedDate ASC LIMIT 300]) {
            if (a.Name == title || similar(mine, words(a.Name))) return a;
        }
        return null;
    }

    static final Set<String> STOP = new Set<String>{ 'with', 'from', 'that', 'this', 'when', 'into', 'than', 'have', 'does',
        'still', 'after', 'before', 'about', 'their', 'there', 'which', 'should', 'would', 'could', 'reel', 'reels' };

    @TestVisible
    static Set<String> words(String text) {
        Set<String> out = new Set<String>();
        if (text == null) return out;
        for (String w : text.toLowerCase().split('[^a-z0-9]+')) {
            if (w.length() > 3 && !STOP.contains(w)) out.add(w);
        }
        return out;
    }

    /** Same problem: at least three title words shared, or half of all of them. */
    @TestVisible
    static Boolean similar(Set<String> a, Set<String> b) {
        if (a.isEmpty() || b.isEmpty()) return false;
        Set<String> both = new Set<String>(a);
        both.retainAll(b);
        Set<String> all = new Set<String>(a);
        all.addAll(b);
        return both.size() >= 3 || (both.size() * 2 >= all.size() && both.size() >= 2);
    }

    /** One-off and safe to repeat: fold open requests into the oldest similar one. Returns how many were folded. */
    public static Integer mergeOpen() {
        List<Agent_Activity__c> open = [SELECT Id, Name, Details__c, CreatedDate FROM Agent_Activity__c
                                        WHERE Action__c = :ACTION AND Resolved__c = false ORDER BY CreatedDate ASC LIMIT 300];
        List<Agent_Activity__c> keep = new List<Agent_Activity__c>();
        Map<Id, Agent_Activity__c> changed = new Map<Id, Agent_Activity__c>();
        Integer folded = 0;
        for (Agent_Activity__c a : open) {
            Agent_Activity__c target = null;
            for (Agent_Activity__c k : keep) {
                if (k.Name == a.Name || similar(words(k.Name), words(a.Name))) { target = k; break; }
            }
            if (target == null) {
                keep.add(a);
                continue;
            }
            addReport(target, (a.Details__c == null ? '' : a.Details__c));
            changed.put(target.Id, target);
            changed.put(a.Id, new Agent_Activity__c(Id = a.Id, Resolved__c = true));
            folded++;
        }
        if (!changed.isEmpty()) update changed.values();
        return folded;
    }
}