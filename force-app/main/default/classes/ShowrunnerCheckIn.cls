/**
 * Showrunner action: an agent books its own follow-up ("wake me in 6 hours to check how this Short is doing").
 * Stored as an Agent_Activity__c "Check-in" (Resolved__c = false); the hourly ReelScheduler wakes the agent when due.
 * Guards only protect the org's AI budget (Developer Edition: limited LLM requests per hour), not strategy.
 */
public with sharing class ShowrunnerCheckIn {
    public static final String ACTION = 'Check-in';
    public static final Integer MAX_OPEN = 30;      // open check-ins at once (runaway guard)
    public static final Integer MAX_PER_TICK = 3;   // woken per hourly tick (AI request budget)
    public static final Integer MAX_HOURS = 336;    // two weeks ahead at most

    public class Request {
        @InvocableVariable(label='Agent' description='Who should be woken: Planner, Strategist, Editor or Insights' required=true)
        public String agent;
        @InvocableVariable(label='Hours from now' description='When to wake you, in hours from now (1 or more)' required=true)
        public Integer hours;
        @InvocableVariable(label='Reason' description='What to look at when you wake up and why, e.g. "check R-20261208-PM views vs my prediction of 2,000"' required=true)
        public String reason;
        @InvocableVariable(label='Reel ID' description='Optional Reel this is about')
        public String reelId;
    }
    public class Result {
        @InvocableVariable(label='Outcome' description='When you will be woken')
        public String outcome;
    }

    @InvocableMethod(label='Schedule Check-in' description='Book your own follow-up: you are woken up after the given hours with your reason, to check results, finish an experiment or revisit a decision.')
    public static List<Result> run(List<Request> requests) {
        Request q = requests[0];
        Result r = new Result();
        r.outcome = book(q.agent, q.hours, q.reason, q.reelId);
        return new List<Result>{ r };
    }

    public static String book(String agent, Integer hours, String reason, String reelId) {
        if (String.isBlank(reason)) return 'Not booked: give a reason.';
        if ([SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = :ACTION AND Resolved__c = false] >= MAX_OPEN) {
            return 'Not booked: ' + MAX_OPEN + ' check-ins are already open. Let some fire first.';
        }
        Integer h = hours == null || hours < 1 ? 1 : Math.min(hours, MAX_HOURS);
        Datetime due = Datetime.now().addHours(h);
        String who = String.isBlank(agent) ? 'Strategist' : agent.trim().abbreviate(40);
        insert new Agent_Activity__c(Name = (ACTION + ' · ' + who).abbreviate(80), Agent__c = who, Action__c = ACTION,
            Reel__c = reelId, Resolved__c = false, Severity__c = 'info', Needs_Owner__c = false,
            Details__c = JSON.serialize(new Map<String, Object>{ 'due' => due, 'agent' => who, 'reason' => reason.abbreviate(1500), 'reel' => reelId }));
        return 'Booked: ' + who + ' will be woken around ' + due.format('d MMM HH:mm', InstaAgentConfig.TIMEZONE_ID) + ' IST.';
    }

    /** Called by the hourly tick: wake the agents whose check-ins are due (oldest first, a few per tick). */
    public static Integer fireDue(Datetime now) {
        List<Agent_Activity__c> fire = new List<Agent_Activity__c>();
        List<String> events = new List<String>();
        for (Agent_Activity__c a : [SELECT Id, Agent__c, Reel__c, Details__c FROM Agent_Activity__c
                                    WHERE Action__c = :ACTION AND Resolved__c = false ORDER BY CreatedDate ASC LIMIT 100]) {
            if (fire.size() >= MAX_PER_TICK) break;
            Object parsed = ShowrunnerSupport.parse(a.Details__c);
            Map<String, Object> d = parsed instanceof Map<String, Object> ? (Map<String, Object>) parsed : new Map<String, Object>();
            Datetime due = d.get('due') == null ? null : (Datetime) JSON.deserialize('"' + String.valueOf(d.get('due')) + '"', Datetime.class);
            if (due != null && due > now) continue;
            fire.add(new Agent_Activity__c(Id = a.Id, Resolved__c = true));
            events.add('EVENT check_in for the ' + a.Agent__c + (String.isBlank(a.Reel__c) ? '' : ' about Reel ' + a.Reel__c + ' ')
                + ': you asked to be woken now. Your note: ' + d.get('reason')
                + ' Look at the evidence with your tools, act on it, and write what you found to your journal.');
        }
        if (fire.isEmpty()) return 0;
        update fire;
        System.enqueueJob(new ShowrunnerEvents.Wake(events, 'Showrunner', 'Check-in fired'));
        return fire.size();
    }

    /** Open check-ins for the website. */
    public static List<Map<String, Object>> upcoming() {
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (Agent_Activity__c a : [SELECT Agent__c, Reel__c, Details__c FROM Agent_Activity__c
                                    WHERE Action__c = :ACTION AND Resolved__c = false ORDER BY CreatedDate ASC LIMIT 20]) {
            Object parsed = ShowrunnerSupport.parse(a.Details__c);
            Map<String, Object> d = parsed instanceof Map<String, Object> ? (Map<String, Object>) parsed : new Map<String, Object>();
            out.add(new Map<String, Object>{ 'agent' => a.Agent__c, 'reel' => a.Reel__c, 'due' => d.get('due'), 'reason' => d.get('reason') });
        }
        return out;
    }
}