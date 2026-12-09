/**
 * Keeps the 5 MB Developer Edition org from filling up (most records count 2 KB each, so the whole org is about 2,500
 * records). Runs nightly at 01:20 IST. Keeps what the agents learn from; deletes routine history.
 *
 * TWO RULES PER OBJECT, because age alone does not hold (8 Dec: the org sat at 60% with fan ideas growing 44 a day and
 * almost never used, which fills it in about a month):
 *   1. AGE - Reels + posts older than 120 days, agent notes older than 30 days (never unresolved "Needs you" items),
 *      jobs older than 14 days, comment replies older than 30 days, AI usage older than 60 days, facts untouched for
 *      30 days, used / rejected fan ideas older than 30 days.
 *   2. A HARD CAP on how many of each may exist at all (KEEP below), newest first. This is what actually bounds the org:
 *      however much the agents post, comment or collect, the record count cannot run away.
 * Agent notes (lessons) are trimmed to the newest LESSONS_KEEP only after GitHub has saved them (see trimNotes), and strategy
 * changes are capped (judged ones go after 60 days); the agents read only the newest ones and search the rest in the libraries.
 * NEVER DELETED, because the team learns or acts from them: the playbook (which holds the journal), shows and styles,
 * active strategy changes inside the cap; and any agent activity that is still work - an owner item, a booked check-in, an experiment
 * waiting to be judged, a craft problem a viewer reported (KEEPS_ACTIVITY). Everything durable also lives outside the org:
 * the four Data 360 libraries, facts in GitHub, and this repo.
 * Warns the owner (once a day) when storage passes 70%.
 *
 * Schedule once:  DataRetention.schedule();
 */
public with sharing class DataRetention implements Schedulable {
    public static final String JOB_NAME = 'InstaAgent Data Cleanup';
    // 70%, not 80%: a Developer Edition org refuses new records when it fills, which would stop the channel posting,
    // and at ~2,500 records total the last 30% is only a few days of history.
    public static final Decimal WARN_AT = 0.7;

    /**
     * How many of each may exist at all, newest first. The budget adds up to well under the ~2,500 records the org holds,
     * so there is always room for a day's work. Raise one only by lowering another.
     */
    public static final Map<String, Integer> KEEP = new Map<String, Integer>{
        'Anime_Content__c' => 260,      // Reels: the scoreboard learns from 30 days, so a month at 6 a day plus the failures
        'Social_Post__c' => 220,        // one per published Reel: must cover the same 30 days
        'Agent_Activity__c' => 250,     // the team's notes: ~6 days at 39 a day (see KEEPS_ACTIVITY for what is never cut)
        'Video_Job__c' => 100,          // plumbing, not learning
        'Anime_Knowledge__c' => 180,    // facts: every one of them also lives in Data 360 and GitHub
        'Comment_Reply__c' => 150,      // comments are the only sense we have for craft - keep them generous
        'Topic_Idea__c' => 80,          // fan ideas: the Planner cannot use 428 of them, and only one was ever used
        'AI_Usage__c' => 45,
        'Reference_Reel__c' => 60,      // rival studies: one a day, so two months
        'Performance_Review__c' => 30,
        'Trend_Brief__c' => 14,
        'Strategy_Change__c' => 120     // the agents read the newest 10-20; judged ones also go after 60 days
    };

    /**
     * Agent notes (Agent_Lesson__c) the org keeps, newest first. Older ones are deleted ONLY once the GitHub knowledge job
     * has saved them in the repo (InstaAgent_Settings__c.Notes_Archived_Through__c, set by NotesArchivedResource): the
     * libraries are rebuilt from that copy, so the agents can still search every note. If the archive job ever stops,
     * nothing is deleted and the 70% warning says so. 10 Dec: notes grew ~100 a week with no limit - full in months.
     */
    public static final Integer LESSONS_KEEP = 150;
    // The caps add up to about 1,300 records - roughly half the org at its fullest, so a normal day always has room and
    // the 70% warning means something without a cap is growing, which is worth looking at.

    /** Above this, the hourly scheduler cleans up without waiting for the nightly job (a runaway loop fills 5 MB fast). */
    public static final Decimal URGENT_AT = 0.85;

    /**
     * Agent notes that are still work, not history: anything the owner must see, a check-in the team booked for later, an
     * experiment waiting to be judged, and a craft problem a viewer reported that nobody has fixed yet. Deleting one of
     * these loses something the team was going to act on, so neither the age rule nor the cap may touch it.
     */
    public static final String KEEPS_ACTIVITY =
        '(Needs_Owner__c = false OR Resolved__c = true) AND (Resolved__c = true OR Action__c NOT IN (\'Check-in\', '
        + '\'Experiment ready\', \'Craft problem\'))';

    public void execute(SchedulableContext context) {
        run(Datetime.now());
    }

    public static Map<String, Integer> run(Datetime now) {
        Map<String, Integer> deleted = new Map<String, Integer>();
        Date today = now.date();
        Datetime cutoff = now.addDays(-30);  // bound in the agent-notes query below
        deleted.put('reels', purge([SELECT Id FROM Anime_Content__c WHERE CreatedDate < :now.addDays(-120) LIMIT 2000]));
        deleted.put('posts', purge([SELECT Id FROM Social_Post__c WHERE CreatedDate < :now.addDays(-120) LIMIT 2000]));
        deleted.put('agent_notes', purge(Database.query('SELECT Id FROM Agent_Activity__c WHERE CreatedDate < :cutoff AND '
                                                        + KEEPS_ACTIVITY + ' LIMIT 2000')));
        deleted.put('jobs', purge([SELECT Id FROM Video_Job__c WHERE CreatedDate < :now.addDays(-14) LIMIT 2000]));
        deleted.put('comment_replies', purge([SELECT Id FROM Comment_Reply__c WHERE CreatedDate < :now.addDays(-30) LIMIT 2000]));
        deleted.put('ai_usage', purge([SELECT Id FROM AI_Usage__c WHERE Day__c < :today.addDays(-60) LIMIT 2000]));
        // facts: Data 360 + GitHub keep all of them; the org keeps only facts refreshed in the last 30 days (newest 300)
        deleted.put('facts', purge([SELECT Id FROM Anime_Knowledge__c WHERE LastModifiedDate < :now.addDays(-30) LIMIT 2000]));
        deleted.put('ideas', purge([SELECT Id FROM Topic_Idea__c WHERE Status__c IN ('Used', 'Rejected') AND CreatedDate < :now.addDays(-30) LIMIT 2000]));
        deleted.put('strategy_changes', purge([SELECT Id FROM Strategy_Change__c WHERE Status__c != 'Active' AND CreatedDate < :now.addDays(-60) LIMIT 2000]));
        deleted.put('retired_notes', purge([SELECT Id FROM Agent_Lesson__c WHERE Active__c = false AND CreatedDate < :cutoff LIMIT 2000]));
        deleted.put('archived_notes', trimNotes());
        // then the caps, so nothing can grow past its budget whatever the agents do
        for (String objectName : KEEP.keySet()) {
            Integer n = cap(objectName, KEEP.get(objectName),
                objectName == 'Agent_Activity__c' ? KEEPS_ACTIVITY : null);
            if (n > 0) {
                deleted.put('capped_' + objectName.removeEnd('__c').toLowerCase(), n);
            }
        }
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

    /** Active notes past the newest LESSONS_KEEP, but only those already saved in the repo. */
    @TestVisible
    static Integer trimNotes() {
        InstaAgent_Settings__c s = InstaAgent_Settings__c.getOrgDefaults();
        Datetime through = s == null ? null : s.Notes_Archived_Through__c;
        if (through == null) return 0;
        List<Agent_Lesson__c> rows = [SELECT Id, CreatedDate FROM Agent_Lesson__c WHERE Active__c = true
                                      ORDER BY CreatedDate DESC LIMIT :(LESSONS_KEEP + 2000)];
        List<Agent_Lesson__c> surplus = new List<Agent_Lesson__c>();
        for (Integer i = LESSONS_KEEP; i < rows.size(); i++) {
            if (rows[i].CreatedDate <= through) surplus.add(rows[i]);
        }
        return purge(surplus);
    }

    /** Deletes everything past the newest `keep` of one object. Returns how many went. */
    @TestVisible
    static Integer cap(String objectName, Integer keep, String extraWhere) {
        try {
            String soql = 'SELECT Id FROM ' + objectName
                + (String.isBlank(extraWhere) ? '' : ' WHERE ' + extraWhere)
                + ' ORDER BY CreatedDate DESC LIMIT ' + (keep + 2000);
            List<SObject> rows = Database.query(soql);
            if (rows.size() <= keep) {
                return 0;
            }
            List<SObject> surplus = new List<SObject>();
            for (Integer i = keep; i < rows.size(); i++) {
                surplus.add(rows[i]);
            }
            return purge(surplus);
        } catch (Exception e) {  // one object's problem must never stop the rest of the cleanup
            ShowrunnerSupport.log('Ops', 'Data cleanup', null, 'Could not cap ' + objectName + ': ' + e.getMessage(), false, 'warning');
            return 0;
        }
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
            + st.get('used_mb') + ' of ' + st.get('max_mb') + ' MB). Every object with a cap is already inside it, so '
            + 'something without one is growing: ' + biggestUncapped() + '. Fix that rather than shortening history - '
            + 'the org refuses new records when it fills, which stops the channel posting.', true, 'warning');
    }

    /** The object growing without a cap, for a warning that says what to do. */
    static String biggestUncapped() {
        List<String> names = new List<String>{ 'Agent_Lesson__c', 'Strategy_Change__c', 'Anime__c', 'Style__c',
            'Agent_Playbook__c', 'Topic_Idea__c', 'Agent_Activity__c' };
        String worst = 'nothing obvious - check Setup > Storage Usage';
        Integer most = 0;
        for (String name : names) {
            try {
                Integer n = Database.countQuery('SELECT COUNT() FROM ' + name);
                if (n > most) {
                    most = n;
                    worst = name + ' has ' + n + ' records';
                }
            } catch (Exception ignored) {
                continue;
            }
        }
        return worst;
    }

    /** Hourly guard: clean up now if the org is nearly full, instead of waiting for tonight. */
    public static Boolean cleanIfUrgent(Datetime now) {
        Map<String, Object> st = storage();
        if (st.get('percent') == null || (Decimal) st.get('percent') < URGENT_AT * 100) {
            return false;
        }
        run(now);
        return true;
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
