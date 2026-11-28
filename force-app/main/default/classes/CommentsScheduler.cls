/**
 * Comment replies on a reliable clock (Salesforce, not GitHub's best-effort cron).
 * Runs 4x an hour (:05 :20 :35 :50):
 *  - "recent" check while a Reel is less than 2 h old (early replies are a ranking signal),
 *  - "full" check every 2 hours (:05 on even IST hours) for the last 14 days of Reels.
 * Nothing is dispatched (no GitHub run, no Instagram call) when neither applies.
 *
 * Schedule once:  CommentsScheduler.scheduleAll();
 */
public with sharing class CommentsScheduler implements Schedulable {
    public static final String WORKFLOW = 'comments.yml';
    public static final List<Integer> MINUTES = new List<Integer>{ 5, 20, 35, 50 };

    public void execute(SchedulableContext context) {
        String mode = modeFor(Datetime.now());
        if (mode != null) {
            System.enqueueJob(new Dispatch(mode));
        }
    }

    /** 'full', 'recent' or null (nothing to do). */
    @TestVisible
    static String modeFor(Datetime now) {
        InstaAgent_Settings__c s = InstaAgentConfig.get();
        if (s.Automation_Enabled__c != true || s.Auto_Reply_Comments__c == false) {
            return null;
        }
        Integer hour = Integer.valueOf(now.format('H', InstaAgentConfig.TIMEZONE_ID));
        Integer minute = Integer.valueOf(now.format('m', InstaAgentConfig.TIMEZONE_ID));
        if (Math.mod(hour, 2) == 0 && minute < 15) {
            return 'full';
        }
        Integer fresh = [SELECT COUNT() FROM Social_Post__c WHERE Status__c = 'Published' AND Published_At__c >= :now.addHours(-2)];
        return fresh > 0 ? 'recent' : null;
    }

    public class Dispatch implements Queueable, Database.AllowsCallouts {
        private final String mode;

        public Dispatch(String mode) {
            this.mode = mode;
        }

        public void execute(QueueableContext context) {
            try {
                GitHubService.dispatchWorkflow(InstaAgentConfig.repository(), WORKFLOW, new Map<String, String>{ 'mode' => mode });
            } catch (Exception e) {
                ShowrunnerSupport.log('Ops', 'Comments dispatch failed', null, e.getMessage(), false, 'warning');
            }
        }
    }

    public static void scheduleAll() {
        Set<String> names = new Set<String>();
        for (Integer m : MINUTES) {
            names.add('InstaAgent Comments :' + String.valueOf(m).leftPad(2, '0'));
        }
        for (CronTrigger t : [SELECT Id FROM CronTrigger WHERE CronJobDetail.Name IN :names]) {
            System.abortJob(t.Id);
        }
        for (Integer m : MINUTES) {
            System.schedule('InstaAgent Comments :' + String.valueOf(m).leftPad(2, '0'), '0 ' + m + ' * * * ?', new CommentsScheduler());
        }
    }
}
