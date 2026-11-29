/**
 * Keeps the 5 MB Developer Edition org from filling up (most records count 2 KB each).
 * Runs nightly at 01:20 IST. Keeps what the agents learn from; deletes routine history:
 *   Reels + posts older than 120 days, agent notes older than 30 days (never unresolved "Needs you" items),
 *   jobs older than 14 days, comment replies older than 30 days, AI usage older than 60 days,
 *   trend briefs beyond the newest 14, used / rejected fan ideas older than 30 days.
 * Lessons, playbook and strategy changes are kept. Facts live in Data 360 + GitHub; the org keeps recent ones only.
 * Also warns the owner (once a day) when storage passes 80%.
 *
 * Schedule once:  DataRetention.schedule();
 */
public with sharing class DataRetention implements Schedulable {
    public static final String JOB_NAME = 'InstaAgent Data Cleanup';
    public static final Decimal WARN_AT = 0.8;

    public void execute(SchedulableContext context) {
        run(Datetime.now());
    }

    public static Map<String, Integer> run(Datetime now) {
        Map<String, Integer> deleted = new Map<String, Integer>();
        Date today = now.date();
        deleted.put('reels', purge([SELECT Id FROM Anime_Content__c WHERE CreatedDate < :now.addDays(-120) LIMIT 2000]));
        deleted.put('posts', purge([SELECT Id FROM Social_Post__c WHERE CreatedDate < :now.addDays(-120) LIMIT 2000]));
        deleted.put('agent_notes', purge([SELECT Id FROM Agent_Activity__c WHERE CreatedDate < :now.addDays(-30)
                                          AND (Needs_Owner__c = false OR Resolved__c = true) LIMIT 2000]));
        deleted.put('jobs', purge([SELECT Id FROM Video_Job__c WHERE CreatedDate < :now.addDays(-14) LIMIT 2000]));
        deleted.put('comment_replies', purge([SELECT Id FROM Comment_Reply__c WHERE CreatedDate < :now.addDays(-30) LIMIT 2000]));
        deleted.put('ai_usage', purge([SELECT Id FROM AI_Usage__c WHERE Day__c < :today.addDays(-60) LIMIT 2000]));
        // facts: Data 360 + GitHub keep all of them; the org keeps only facts refreshed in the last 30 days (newest 300)
        deleted.put('facts', purge([SELECT Id FROM Anime_Knowledge__c WHERE LastModifiedDate < :now.addDays(-30) LIMIT 2000]));
        deleted.put('ideas', purge([SELECT Id FROM Topic_Idea__c WHERE Status__c IN ('Used', 'Rejected') AND CreatedDate < :now.addDays(-30) LIMIT 2000]));
        List<Trend_Brief__c> briefs = [SELECT Id FROM Trend_Brief__c ORDER BY CreatedDate DESC LIMIT 500];
        List<Trend_Brief__c> oldBriefs = new List<Trend_Brief__c>();
        for (Integer i = 14; i < briefs.size(); i++) oldBriefs.add(briefs[i]);
        deleted.put('trend_briefs', purge(oldBriefs));
        Integer total = 0;
        for (Integer n : deleted.values()) total += n;
        Map<String, Object> st = storage();
        if (total > 0) {
            ShowrunnerSupport.log('Ops', 'Data cleanup', null, 'Deleted ' + total + ' old records ' + JSON.serialize(deleted)
                + '. Storage now ' + st.get('used_mb') + ' of ' + st.get('max_mb') + ' MB.', false, 'info');
        }
        warnIfFull(now, st);
        return deleted;
    }

    static Integer purge(List<SObject> rows) {
        if (rows.isEmpty()) return 0;
        Integer ok = 0;
        for (Database.DeleteResult r : Database.delete(rows, false)) {
            if (r.isSuccess()) ok++;
        }
        if (ok > 0) {
            Database.emptyRecycleBin(rows);  // deleted records still count against storage while in the recycle bin
        }
        return ok;
    }

    /** {used_mb, max_mb, percent} from the org's own limits. */
    public static Map<String, Object> storage() {
        try {
            System.OrgLimit l = OrgLimits.getMap().get('DataStorageMB');
            Integer used = l.getValue(), max = l.getLimit();
            return new Map<String, Object>{ 'used_mb' => used, 'max_mb' => max,
                'percent' => max == 0 ? 0 : (Decimal.valueOf(used) * 100 / max).setScale(0) };
        } catch (Exception e) {
            return new Map<String, Object>{ 'error' => e.getMessage() };
        }
    }

    static void warnIfFull(Datetime now, Map<String, Object> st) {
        if (st.get('percent') == null || (Decimal) st.get('percent') < WARN_AT * 100) return;
        if ([SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Storage warning' AND CreatedDate >= :now.addHours(-24)] > 0) return;
        ShowrunnerSupport.log('Ops', 'Storage warning', null, 'Salesforce data storage is ' + st.get('percent') + '% full ('
            + st.get('used_mb') + ' of ' + st.get('max_mb') + ' MB). The nightly cleanup is running; if this persists, '
            + 'shorten the retention in DataRetention or ask for a fix before the org refuses new records.', true, 'warning');
    }

    public static void schedule() {
        for (CronTrigger t : [SELECT Id FROM CronTrigger WHERE CronJobDetail.Name = :JOB_NAME]) {
            System.abortJob(t.Id);
        }
        // cron runs in the scheduling user's time zone: convert 01:20 IST into it
        Datetime next = ReelSlotPlanner.istToGmt(Date.today().addDays(1), '01:20');
        String tz = UserInfo.getTimeZone().getID();
        String cron = '0 ' + next.format('m', tz) + ' ' + next.format('H', tz) + ' * * ?';
        System.schedule(JOB_NAME, cron, new DataRetention());
    }
}
