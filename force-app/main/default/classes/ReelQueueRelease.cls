/**
 * Ten-minute heartbeat: publishes banked Reels when their slot arrives.
 *
 * The main scheduler runs once an hour, which is right for planning and far too coarse for posting:
 * a Reel held for a 09:00 slot would go out at 09:40. This job does one query and usually nothing,
 * so the team's chosen minute is honoured to within ten.
 *
 * Schedule once from Anonymous Apex:  ReelQueueRelease.scheduleEveryTenMinutes();
 */
public with sharing class ReelQueueRelease implements Schedulable {
    public static final String JOB_NAME = 'InstaAgent Queue Release';

    public void execute(SchedulableContext context) {
        run(Datetime.now());
    }

    public static void run(Datetime now) {
        if (!InstaAgentConfig.get().Automation_Enabled__c) {
            return;
        }
        try {
            ReelQueue.release(now);
        } catch (Exception e) {
            ShowrunnerSupport.log('Ops', 'Queue release error', null, e.getMessage(), false, 'warning');
        }
    }

    /** Minutes past the hour, kept clear of the hourly scheduler at minute 40. */
    public static final List<String> MINUTES = new List<String>{ '05', '15', '25', '35', '45', '55' };

    /**
     * Apex cron takes one integer minute - no lists - so this is six jobs, not one.
     * Returns their ids. Running it again replaces the existing set.
     */
    public static List<Id> scheduleEveryTenMinutes() {
        for (CronTrigger ct : [SELECT Id FROM CronTrigger WHERE CronJobDetail.Name LIKE :(JOB_NAME + '%')]) {
            System.abortJob(ct.Id);
        }
        List<Id> ids = new List<Id>();
        for (String minute : MINUTES) {
            ids.add(System.schedule(JOB_NAME + ' ' + minute, '0 ' + minute + ' * * * ?', new ReelQueueRelease()));
        }
        return ids;
    }
}
