/**
 * Fresh trends before every Reel: starts research.yml 61-150 min before each Reel slot (GitHub's own cron ran
 * it up to 8 h late). The first research of the IST day is full (reads competitor pages on Instagram); the rest are
 * light (news, AniList, fan buzz - no Instagram calls).
 */
public with sharing class ResearchDispatch implements Queueable, Database.AllowsCallouts {
    public static final String WORKFLOW = 'research.yml';
    public static final Integer EARLIEST = 150;
    public static final Integer LATEST = 61;
    public static final Integer FRESH_MINUTES = 150;

    private final Boolean light;

    public ResearchDispatch(Boolean light) {
        this.light = light;
    }

    /** Called by the hourly ReelScheduler tick. Returns true when a research run was queued. */
    public static Boolean maybe(Datetime now) {
        InstaAgent_Settings__c s = InstaAgentConfig.get();
        Boolean slotSoon = false;
        Date today = Date.valueOf(now.format('yyyy-MM-dd', InstaAgentConfig.TIMEZONE_ID));
        Map<String, String> slots = ReelSlotPlanner.enabledSlots(s);
        for (Date day : new List<Date>{ today, today.addDays(1) }) {
            for (String name : slots.keySet()) {
                if (String.isBlank(slots.get(name))) continue;
                Long minutes = (ReelSlotPlanner.istToGmt(day, slots.get(name)).getTime() - now.getTime()) / 60000;
                if (minutes >= LATEST && minutes <= EARLIEST) slotSoon = true;
            }
        }
        if (!slotSoon) return false;
        List<Trend_Brief__c> last = [SELECT CreatedDate FROM Trend_Brief__c ORDER BY CreatedDate DESC LIMIT 1];
        if (!last.isEmpty() && last[0].CreatedDate > now.addMinutes(-FRESH_MINUTES)) return false;
        if ([SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Research started' AND CreatedDate > :now.addMinutes(-120)] > 0) {
            return false;  // already running
        }
        Datetime dayStart = ReelSlotPlanner.istToGmt(today, '00:00');
        Boolean light = [SELECT COUNT() FROM Trend_Brief__c WHERE CreatedDate >= :dayStart] > 0;
        System.enqueueJob(new ResearchDispatch(light));
        return true;
    }

    public void execute(QueueableContext context) {
        String outcome;
        try {
            GitHubService.dispatchWorkflow(InstaAgentConfig.repository(), WORKFLOW,
                new Map<String, String>{ 'light' => String.valueOf(light) });
            outcome = (light ? 'Light' : 'Full') + ' trend research started before the next Reel slot.';
        } catch (Exception e) {
            outcome = 'Could not start trend research: ' + e.getMessage();
        }
        ShowrunnerSupport.log('Ops', 'Research started', null, outcome, false, 'info');
    }
}
