/**
 * The bank: every Reel is made ahead of time, kept here, and posted when a slot comes.
 *
 * Owner, 9 Dec 2026: "I just want a bank which keeps filling with Reels about different anime topics; when the
 * slot comes we post any of the Reels." Three numbers are the owner's, not the agents': keep TARGET Reels in the
 * bank, never two on the same anime, and never skip a slot - if the bank is empty when a slot comes, that slot
 * posts late, the moment a Reel is ready. What each Reel is about stays the agents' call.
 *
 * The whole loop, all from the ten-minute heartbeat (ReelQueueRelease):
 *   expire()     - drop Reels that failed or went stale, so they stop taking a place.
 *   serveSlots() - a slot whose time has come takes a ready Reel and publishes it (late if it has to wait).
 *   fill()       - below TARGET, start one more Reel: the Planner plans it, or the pipeline picks a topic itself.
 * There is no rescue and no retry: a Reel that fails is dropped and fill() makes another.
 *
 * A Reel in the bank: Slot__c = 'Queue', Scheduled_For__c = null, Approval_Status__c = 'Pending'.
 * Ready = Status__c 'Rendered' with no Hold_Reason__c. A hold means the quality gate wants the Editor first.
 * Nothing publishes a bank Reel except serveSlots(), which gives it a slot and approves it.
 */
public with sharing class ReelQueue {
    public static final String SLOT = 'Queue';

    /** Reels the bank keeps: the owner's HQ setting (Bank_Size__c, 1..MAX_DEPTH); 13 Dec: 4, for 2 posts a day. */
    public static final Integer DEFAULT_TARGET = 4;

    public static Integer target() {
        Decimal size = InstaAgentConfig.get().Bank_Size__c;
        return size == null ? DEFAULT_TARGET : Math.max(1, Math.min(MAX_DEPTH, size.intValue()));
    }

    /** Storage ceiling, not a content rule: a full org refuses new records and the channel stops. */
    public static final Integer MAX_DEPTH = 12;

    /** A bank Reel older than this is dropped: anime news goes stale fast. */
    public static final Integer TTL_HOURS = 72;

    /** How many Reels may be built at once. GitHub runs them side by side; more would race for the day's drawing budget. */
    public static final Integer MAX_BUILDING = 2;

    /** How long a slot keeps waiting for a Reel before it is given up (owner: post late rather than skip). */
    public static final Integer LATE_HOURS = 12;

    /** A Reel this close to its shelf life goes out first, so a Reel we paid for is not thrown away. */
    public static final Integer EXPIRING_HOURS = 12;

    /** A Reel the Planner was asked about but has not planned yet; after this long the pipeline plans it itself. */
    public static final Integer PLAN_WAIT_MINUTES = 20;

    /** Kept for anything still reading it; a bank Reel no longer waits with a hold. */
    public static final String WAITING = 'Waiting for its slot';

    /** Ready to post: best first (our own QA verdict), oldest as tiebreak. */
    public static List<Anime_Content__c> ready() {
        return [SELECT Id, External_Id__c, Name, Topic__c, Format__c, Edit_Score__c, Quality_Score__c, CreatedDate,
                       Anime__r.Name, Script_JSON__c
                FROM Anime_Content__c
                WHERE Slot__c = :SLOT AND Status__c = 'Rendered' AND Approval_Status__c = 'Pending'
                AND Hold_Reason__c = null AND CreatedDate >= :Datetime.now().addHours(-TTL_HOURS)
                ORDER BY Edit_Score__c DESC NULLS LAST, Quality_Score__c DESC NULLS LAST, CreatedDate ASC
                LIMIT :MAX_DEPTH];
    }

    /** How many Reels are ready to post right now. */
    public static Integer depth() {
        return ready().size();
    }

    /** Everything in the bank that is still alive: ready, being made, or held for the Editor. Newest first. */
    public static List<Anime_Content__c> all() {
        return [SELECT Id, External_Id__c, Name, Topic__c, Format__c, Status__c, Approval_Status__c,
                       Hold_Reason__c, Edit_Score__c, Quality_Score__c, CreatedDate, Showrunner_Directive__c, Anime__r.Name
                FROM Anime_Content__c
                WHERE Slot__c = :SLOT AND Approval_Status__c = 'Pending' AND Status__c != 'Failed'
                AND CreatedDate >= :Datetime.now().addHours(-TTL_HOURS)
                ORDER BY CreatedDate DESC LIMIT 50];
    }

    /** What state a bank Reel is in, in the team's words. */
    public static String stateOf(Anime_Content__c c) {
        if (c.Status__c == 'Failed') return 'failed';
        if (c.Status__c != 'Rendered') return 'being made';
        if (c.Hold_Reason__c != null) return 'held for the Editor';
        return 'ready';
    }

    /** The anime a bank Reel covers: the linked show, else the show in its plan. */
    public static String showOf(Anime_Content__c c) {
        if (c.Anime__r != null && String.isNotBlank(c.Anime__r.Name)) return c.Anime__r.Name;
        Object plan = ShowrunnerSupport.parse(c.Showrunner_Directive__c);
        if (plan instanceof Map<String, Object>) {
            Object show = ((Map<String, Object>) plan).get('show');
            if (show != null && String.isNotBlank(String.valueOf(show))) return String.valueOf(show).trim();
        }
        return null;
    }

    /** The anime already in the bank (owner: one Reel per anime), leaving out `exceptId`. */
    public static List<String> shows(Id exceptId) {
        List<String> out = new List<String>();
        for (Anime_Content__c c : all()) {
            if (c.Id == exceptId) continue;
            String show = showOf(c);
            if (show != null && !out.contains(show)) out.add(show);
        }
        return out;
    }

    /** The bank show `show` would repeat, or null. Loose on purpose: "Bleach" and "Bleach: Thousand-Year Blood War" are one anime. */
    public static String duplicateShow(String show, Id exceptId) {
        if (String.isBlank(show)) return null;
        String a = show.trim().toLowerCase();
        for (String s : shows(exceptId)) {
            String b = s.toLowerCase();
            if (a == b || a.contains(b) || b.contains(a)) return s;
        }
        return null;
    }

    /** What is in the bank, for the agents. */
    public static String summary() {
        List<Anime_Content__c> pool = all();
        if (pool.isEmpty()) {
            return 'BANK: empty. Every slot posts from the bank, so the next slot waits until a Reel is ready.';
        }
        Integer readyCount = 0;
        List<String> items = new List<String>();
        for (Anime_Content__c c : pool) {
            String state = stateOf(c);
            if (state == 'ready') readyCount++;
            items.add(c.External_Id__c + ' ' + (showOf(c) == null ? '?' : showOf(c)) + ' / '
                + (c.Format__c == null ? '?' : c.Format__c) + ' "' + (c.Topic__c == null ? '(not planned yet)' : c.Topic__c.abbreviate(50))
                + '" - ' + state + (c.Edit_Score__c == null ? '' : ' (edit ' + c.Edit_Score__c + ')'));
        }
        return 'BANK: ' + pool.size() + ' of ' + target() + ', ' + readyCount + ' ready to post. ' + String.join(items, '; ')
            + '. Each slot posts a ready Reel; one Reel per anime in the bank.';
    }

    /** The ten-minute loop (ReelQueueRelease). Each step is independent: one failing never stops the others. */
    public static void heartbeat(Datetime now) {
        String step = 'beat';
        try {  // only this field: a whole-record save could undo a switch the owner flipped a moment ago
            InstaAgent_Settings__c s = InstaAgent_Settings__c.getOrgDefaults();
            if (s != null && s.Id != null) update new InstaAgent_Settings__c(Id = s.Id, Bank_Heartbeat_At__c = now);
        } catch (Exception e) {
            heartbeatError(step, e);
        }
        step = 'expire';
        try {
            expire(now);
        } catch (Exception e) {
            heartbeatError(step, e);
        }
        step = 'post';
        try {
            if (serveOwnerPick(now) == null) serveSlots(now);  // one post per beat: the owner's pick goes first
            ReelScheduler.releasePostingLimitHolds(now);  // a Reel that waited on the 90-minute gap goes out within ten
        } catch (Exception e) {
            heartbeatError(step, e);
        }
        step = 'recheck';
        try {  // a Reel held only because the quality checker was down gets looked at again (never posted unchecked)
            ReelRecheck.run(now);
        } catch (Exception e) {
            heartbeatError(step, e);
        }
        step = 'fill';
        try {
            fill(now);
        } catch (Exception e) {
            heartbeatError(step, e);
        }
    }

    @TestVisible
    static void heartbeatError(String step, Exception e) {
        ShowrunnerSupport.log('Ops', 'Bank error', null, step + ': ' + e.getMessage(), false, 'warning');
    }

    // ------------------------------------------------------------------------------------------------ serve

    /**
     * Post a ready Reel for the oldest slot that has come and has no Reel yet. One per run: the next run (ten
     * minutes later) takes the next slot, which keeps two late slots from going out back to back. With an empty
     * bank the slot simply waits - it is still unserved on the next run - until LATE_HOURS have passed.
     */
    public static Anime_Content__c serveSlots(Datetime now) {
        if (!postingOn()) return null;  // the owner stopped every platform on the HQ page: keep the bank, post nothing
        List<ReelSlotPlanner.Slot> due = ReelSlotPlanner.reelSlotsBetween(now.addHours(-LATE_HOURS), now, InstaAgentConfig.get());
        if (due.isEmpty()) {
            return null;
        }
        List<Datetime> times = new List<Datetime>();
        for (ReelSlotPlanner.Slot s : due) times.add(s.scheduledFor);
        Set<String> served = new Set<String>();
        for (Anime_Content__c c : [SELECT Slot__c, Scheduled_For__c FROM Anime_Content__c
                                   WHERE Scheduled_For__c IN :times AND Approval_Status__c != 'Rejected'
                                   AND Status__c != 'Failed']) {
            served.add(c.Slot__c + '@' + c.Scheduled_For__c.getTime());
        }
        for (ReelSlotPlanner.Slot s : due) {  // oldest first
            if (served.contains(s.name + '@' + s.scheduledFor.getTime())) continue;
            Anime_Content__c pick = choose(ready(), now);
            if (pick == null) {
                waitingNote(s, now);
                return null;
            }
            pick.Slot__c = s.name;
            pick.Scheduled_For__c = s.scheduledFor;
            pick.Approval_Status__c = 'Approved';  // ReelTriggerHandler publishes on this (the posting limit still applies)
            pick.Hold_Reason__c = null;
            update pick;
            Long late = (now.getTime() - s.scheduledFor.getTime()) / 60000;
            ShowrunnerSupport.log('Ops', 'Bank posted', pick.External_Id__c,
                'The ' + s.name + ' slot (' + s.scheduledFor.format('HH:mm', InstaAgentConfig.TIMEZONE_ID) + ' IST) posts '
                + pick.External_Id__c + (late > 15 ? ', ' + late + ' minutes late' : '') + '. ' + summary(), false, 'info');
            ShowrunnerCheckIn.book('Planner', 26, 'Post-mortem for ' + pick.External_Id__c + ' (posted in the ' + s.name
                + ' slot from the bank): compare the prediction in its plan with the real numbers (get_reel_report). '
                + 'Save what you learned (add_knowledge to Senpai_Learnings) and journal it.', pick.External_Id__c);
            return pick;
        }
        return null;
    }

    /**
     * The Reel the owner tapped "Post now" on (HQ page): posted on this beat as an extra post, outside the slots.
     * The page cannot start the publish itself (the site guest cannot call GitHub); this job runs as a real user.
     * The posting limit still applies in the publish step. Returns the Reel, or null.
     */
    public static Anime_Content__c serveOwnerPick(Datetime now) {
        InstaAgent_Settings__c s = InstaAgent_Settings__c.getOrgDefaults();
        if (s == null || s.Id == null || String.isBlank(s.Post_Now_Reel__c)) return null;
        return serveOwnerPick(now, s.Post_Now_Reel__c);
    }

    /**
     * Post `ext` now. Called at once by OwnerPostNowTrigger (a platform event the HQ page publishes; the trigger runs as
     * the admin user, so it may start the GitHub publish the site guest cannot), and by the heartbeat as a fallback.
     * The owner's pick ignores the posting limit (owner, 10 Dec: "post now means post now") - see run_reel.publish.
     */
    public static Anime_Content__c serveOwnerPick(Datetime now, String ext) {
        if (String.isBlank(ext)) return null;
        InstaAgent_Settings__c s = InstaAgent_Settings__c.getOrgDefaults();
        if (s != null && s.Id != null && s.Post_Now_Reel__c == ext) {
            update new InstaAgent_Settings__c(Id = s.Id, Post_Now_Reel__c = null);
        }
        List<Anime_Content__c> pick = [SELECT Id, External_Id__c FROM Anime_Content__c
                                       WHERE External_Id__c = :ext AND Slot__c = :SLOT AND Status__c = 'Rendered'
                                       AND Approval_Status__c = 'Pending' LIMIT 1];
        if (pick.isEmpty() || !postingOn()) {
            Boolean alreadyGoing = [SELECT COUNT() FROM Anime_Content__c WHERE External_Id__c = :ext AND Slot__c = 'Manual'] > 0;
            if (!alreadyGoing) {
                ShowrunnerSupport.log('Ops', 'Owner pick', ext, 'The owner asked to post ' + ext + ' now, but it is no '
                    + 'longer ready in the bank' + (postingOn() ? '' : ' (posting is off on every platform)') + '. Nothing posted.',
                    false, 'warning');
            }
            return null;
        }
        Anime_Content__c c = pick[0];
        c.Slot__c = 'Manual';
        c.Scheduled_For__c = now;
        c.Approval_Status__c = 'Approved';  // ReelTriggerHandler publishes on this
        c.Hold_Reason__c = null;
        update c;
        ShowrunnerSupport.log('Ops', 'Bank posted', ext, 'The owner chose ' + ext + ' on the HQ page: posting it now, as an '
            + 'extra post outside the slots and the posting limit. ' + summary(), false, 'info');
        return c;
    }

    /** False when the owner switched off posting on every platform (HQ page). */
    public static Boolean postingOn() {
        InstaAgent_Settings__c s = InstaAgentConfig.get();
        return s.Post_Instagram__c != false || s.Post_YouTube__c != false || s.Post_Facebook__c != false;
    }

    /**
     * When a Reel's news goes old: the pipeline writes "fresh_until_utc" into an episode Reel's script (the next
     * episode's air time). Null for evergreen Reels. Script_JSON__c is long text, so this is read here, not filtered.
     */
    @TestVisible
    static Datetime freshUntil(String scriptJson) {
        if (String.isBlank(scriptJson) || !scriptJson.contains('fresh_until_utc')) return null;
        try {
            Object v = ((Map<String, Object>) JSON.deserializeUntyped(scriptJson)).get('fresh_until_utc');
            return v == null ? null : Datetime.valueOfGmt(String.valueOf(v));
        } catch (Exception e) {
            return null;
        }
    }

    /**
     * Any ready Reel will do (owner). A Reel about this week's episode is worth most before the next one airs, so the
     * one whose news goes old soonest goes first; then one about to expire; otherwise the best.
     */
    @TestVisible
    static Anime_Content__c choose(List<Anime_Content__c> pool, Datetime now) {
        if (pool.isEmpty()) return null;
        Anime_Content__c soonest = null;
        Datetime soonestAt = null;
        for (Anime_Content__c c : pool) {
            Datetime f = freshUntil(c.Script_JSON__c);
            if (f != null && f > now && (soonestAt == null || f < soonestAt)) {
                soonest = c;
                soonestAt = f;
            }
        }
        if (soonest != null) return soonest;
        Datetime expiring = now.addHours(EXPIRING_HOURS - TTL_HOURS);
        for (Anime_Content__c c : pool) {
            if (c.CreatedDate < expiring) return c;
        }
        return pool[0];
    }

    /** One note per late slot, not one every ten minutes. */
    static void waitingNote(ReelSlotPlanner.Slot s, Datetime now) {
        String key = s.name + ' ' + s.scheduledFor.format('yyyy-MM-dd HH:mm', InstaAgentConfig.TIMEZONE_ID);
        for (Agent_Activity__c a : [SELECT Details__c FROM Agent_Activity__c WHERE Action__c = 'Bank empty'
                                    AND CreatedDate >= :Datetime.now().addHours(-LATE_HOURS) LIMIT 50]) {
            if (a.Details__c != null && a.Details__c.contains(key)) return;  // (Details__c is long text: no SOQL filter)
        }
        ShowrunnerSupport.log('Ops', 'Bank empty', null, 'Slot ' + key + ' IST has come and the bank has no ready Reel. '
            + 'It posts the moment one is ready. ' + summary(), false, 'warning');
    }

    // ------------------------------------------------------------------------------------------------- fill

    /**
     * Below TARGET and fewer than MAX_BUILDING being made: start one more. The Planner is asked what it should be
     * (with the anime already in the bank); if it has not planned it within PLAN_WAIT_MINUTES, ShowrunnerEvents.Plan
     * renders it anyway and the pipeline picks a topic itself, avoiding the bank's anime. Returns the new Reel or null.
     */
    public static Anime_Content__c fill(Datetime now) {
        InstaAgent_Settings__c settings = InstaAgentConfig.get();
        if (!settings.Automation_Enabled__c) return null;
        if (unstick(now)) return null;  // one queueable per run: the stuck Reel goes first
        List<Anime_Content__c> pool = all();
        if (pool.size() >= target()) return null;
        Integer building = 0;
        for (Anime_Content__c c : pool) {
            if (c.Status__c == 'Queued' || c.Status__c == 'Generating' || c.Status__c == 'Planned') building++;
        }
        if (building >= MAX_BUILDING) return null;
        if (Limits.getQueueableJobs() >= Limits.getLimitQueueableJobs()) return null;  // next run, ten minutes on
        if (failingNow(now)) return null;
        Anime_Content__c c = newReel(now, settings);
        insert c;
        ShowrunnerEvents.planSlots(new List<Id>{ c.Id });
        ShowrunnerSupport.log('Ops', 'Bank fill', c.External_Id__c, 'The bank has ' + pool.size() + ' of ' + target()
            + ': starting one more. The Planner chooses what it is.', false, 'info');
        return c;
    }

    /** Failed bank Reels in FAIL_WINDOW_HOURS that pause the filling. */
    public static final Integer FAIL_LIMIT = 4;
    public static final Integer FAIL_WINDOW_HOURS = 2;
    public static final Integer FAIL_PAUSE_MINUTES = 60;
    public static final String PAUSED = 'Bank paused';

    /**
     * Circuit breaker. 12-13 Dec: one broken step failed 83 Reels in 30 hours, a new one every ten minutes all night,
     * and each spent the free Gemini quota the next good Reel needed. After FAIL_LIMIT failures in FAIL_WINDOW_HOURS the
     * bank waits FAIL_PAUSE_MINUTES after the latest one, then tries again (one Reel; a success clears it). The owner
     * gets one note per pause with the most common error. True while paused.
     */
    @TestVisible
    static Boolean failingNow(Datetime now) {
        List<Anime_Content__c> failed = [SELECT Error_Message__c, LastModifiedDate FROM Anime_Content__c
                                         WHERE Slot__c = :SLOT AND Status__c = 'Failed'
                                         AND LastModifiedDate >= :now.addHours(-FAIL_WINDOW_HOURS)
                                         ORDER BY LastModifiedDate DESC LIMIT 50];
        if (failed.size() < FAIL_LIMIT) return false;
        Datetime lastFail = failed[0].LastModifiedDate;
        Integer since = [SELECT COUNT() FROM Anime_Content__c WHERE Slot__c = :SLOT AND Status__c = 'Rendered'
                         AND LastModifiedDate > :lastFail];
        if (since > 0 || lastFail < now.addMinutes(-FAIL_PAUSE_MINUTES)) return false;
        if ([SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = :PAUSED AND CreatedDate >= :lastFail] == 0) {
            Map<String, Integer> causes = new Map<String, Integer>();
            String top = '';
            for (Anime_Content__c c : failed) {
                String e = String.isBlank(c.Error_Message__c) ? 'no error recorded' : c.Error_Message__c.left(120);
                causes.put(e, (causes.containsKey(e) ? causes.get(e) : 0) + 1);
                if (top == '' || causes.get(e) > causes.get(top)) top = e;
            }
            ShowrunnerSupport.log('Ops', PAUSED, null, failed.size() + ' bank Reels failed in the last ' + FAIL_WINDOW_HOURS
                + ' hours, so the bank waits ' + FAIL_PAUSE_MINUTES + ' minutes before the next try instead of spending the '
                + 'free quotas. Most common error (' + causes.get(top) + 'x): ' + top, true, 'warning');
        }
        return true;
    }

    /**
     * A bank Reel still Queued PLAN_WAIT_MINUTES after it was created or last changed, with no job running, never got
     * started: the Planner's call failed before it could fall back, or a dispatch was lost. Left alone it would count as
     * "being made" forever and stall the bank. Start it; the pipeline plans it if nobody did. True when one was started.
     */
    @TestVisible
    static Boolean unstick(Datetime now) {
        List<Anime_Content__c> stuck = [SELECT Id, External_Id__c FROM Anime_Content__c
                                        WHERE Slot__c = :SLOT AND Status__c IN ('Queued', 'Planned') AND Approval_Status__c = 'Pending'
                                        AND LastModifiedDate < :now.addMinutes(-PLAN_WAIT_MINUTES)
                                        AND Id NOT IN (SELECT Content__c FROM Video_Job__c WHERE Status__c IN ('Dispatched', 'Running'))
                                        ORDER BY CreatedDate ASC LIMIT 1];
        if (stuck.isEmpty() || Limits.getQueueableJobs() >= Limits.getLimitQueueableJobs()) return false;
        System.enqueueJob(new ReelDispatchQueueable(new List<Id>{ stuck[0].Id }, ReelDispatchQueueable.GENERATE));
        ShowrunnerSupport.log('Ops', 'Bank fill', stuck[0].External_Id__c, 'Waited ' + PLAN_WAIT_MINUTES
            + ' minutes without starting: making it now (the pipeline picks the topic if it has no plan).', false, 'info');
        return true;
    }

    /** A new, unplanned bank Reel. */
    public static Anime_Content__c newReel(Datetime now, InstaAgent_Settings__c settings) {
        return new Anime_Content__c(
            Name = 'Bank · ' + now.format('d MMM HH:mm', InstaAgentConfig.TIMEZONE_ID),
            External_Id__c = 'Q-' + now.format('yyyyMMdd-HHmmss', InstaAgentConfig.TIMEZONE_ID),
            Format__c = 'Letter',   // every Reel is a letter since 12 Dec ('Fact' was left over and mislabelled them)
            Slot__c = SLOT,
            Status__c = 'Queued',
            Approval_Status__c = 'Pending',
            Dry_Run__c = settings.Dry_Run__c
        );
    }

    // ----------------------------------------------------------------------------------------------- expire

    /** A held bank Reel nobody approved within this many hours leaves the bank, and fill() makes another. */
    public static final Integer HELD_HOURS = 6;

    /** Drop bank Reels no slot will take: past their shelf life, held and not approved, or failed. fill() replaces them. */
    public static void expire(Datetime now) {
        Map<Id, Anime_Content__c> drop = new Map<Id, Anime_Content__c>();
        List<Anime_Content__c> banked = [SELECT Id, External_Id__c, Status__c, CreatedDate, LastModifiedDate, Hold_Reason__c,
                                                Script_JSON__c FROM Anime_Content__c
                                         WHERE Slot__c = :SLOT AND Approval_Status__c = 'Pending' LIMIT 50];
        Set<Id> busy = new Set<Id>();
        for (Video_Job__c j : [SELECT Content__c FROM Video_Job__c
                               WHERE Content__c IN :banked AND Status__c IN ('Dispatched', 'Running')]) {
            busy.add(j.Content__c);
        }
        for (Anime_Content__c c : banked) {
            if (busy.contains(c.Id)) continue;
            if (c.CreatedDate < now.addHours(-TTL_HOURS)) {
                drop.put(c.Id, new Anime_Content__c(Id = c.Id, Approval_Status__c = 'Rejected',
                    Hold_Reason__c = 'Expired in the bank after ' + TTL_HOURS + ' hours.'));
            } else if (c.Status__c == 'Rendered' && freshUntil(c.Script_JSON__c) != null && freshUntil(c.Script_JSON__c) <= now) {
                drop.put(c.Id, new Anime_Content__c(Id = c.Id, Approval_Status__c = 'Rejected',
                    Hold_Reason__c = 'Out of date: the next episode has aired, so this Reel\'s news is old. The bank makes another.'));
            } else if (c.Status__c == 'Rendered' && String.isNotBlank(c.Hold_Reason__c)
                       && c.LastModifiedDate < now.addHours(-HELD_HOURS)) {
                // 13 Dec: held Reels kept their bank place for 72 h (the agents' "let it go" dropped nothing), so the
                // bank ran empty with 2 of 7 places taken by Reels nobody would approve
                drop.put(c.Id, new Anime_Content__c(Id = c.Id, Approval_Status__c = 'Rejected',
                    Hold_Reason__c = ('Let go after ' + HELD_HOURS + ' h held without approval. ' + c.Hold_Reason__c).left(255)));
            } else if (c.Status__c == 'Failed') {
                drop.put(c.Id, new Anime_Content__c(Id = c.Id, Approval_Status__c = 'Rejected',
                    Hold_Reason__c = 'Dropped from the bank: it failed. The bank makes another.'));
            }
        }
        if (drop.isEmpty()) {
            return;
        }
        update drop.values();
        ShowrunnerSupport.log('Ops', 'Bank cleared', null, drop.size() + ' Reel(s) left the bank (stale or failed). '
            + summary(), false, 'info');
    }
}
