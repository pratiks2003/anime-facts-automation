/**
 * The queue: Reels made ahead of time, kept until a slot needs one.
 *
 * Until now a Reel was born 135 minutes before it had to be live, and everything - research, the
 * script, the pictures, the edit, the fact check, two possible remakes - had to fit in that window.
 * The window, not the idea, decided how good the Reel could be. The queue breaks that link: the team
 * can make a Reel whenever it has something worth making, as carefully as it likes, and bank it.
 * When a slot comes due the best banked Reel takes it instead of a blank one being rushed through.
 *
 * It is a buffer, not a schedule. Nothing here decides what to make, how often, or when to post -
 * the team banks what it wants with bank_reel, and an empty queue means the channel behaves exactly
 * as it did before: the slot is planned and rendered live.
 *
 * A banked Reel is: Slot__c = 'Queue', Status__c = 'Rendered', Approval_Status__c = 'Pending',
 * Hold_Reason__c = null, Scheduled_For__c = null. It has already been through the quality gate
 * (the gate's own hold leaves Hold_Reason__c set, which keeps it out of the pool until the Editor
 * decides). Nothing publishes it, because every publish path needs 'Approved' or 'Auto-Approved'.
 */
public with sharing class ReelQueue {
    public static final String SLOT = 'Queue';

    /** Storage ceiling, not a content rule: a full org refuses new records and the channel stops. */
    public static final Integer MAX_DEPTH = 12;

    /** A banked Reel older than this is dropped unrendered-fresh: anime news goes stale fast. */
    public static final Integer TTL_HOURS = 72;

    /** Hold text on a Reel that has a slot and is waiting for its minute to arrive. */
    public static final String WAITING = 'Waiting for its slot';

    /** Banked and ready to take a slot: best first (the team's own QA verdict decides), oldest as tiebreak. */
    public static List<Anime_Content__c> ready() {
        return [SELECT Id, External_Id__c, Name, Topic__c, Format__c, Edit_Score__c, Quality_Score__c, CreatedDate
                FROM Anime_Content__c
                WHERE Slot__c = :SLOT AND Status__c = 'Rendered' AND Approval_Status__c = 'Pending'
                AND Hold_Reason__c = null AND CreatedDate >= :Datetime.now().addHours(-TTL_HOURS)
                ORDER BY Edit_Score__c DESC NULLS LAST, Quality_Score__c DESC NULLS LAST, CreatedDate ASC
                LIMIT :MAX_DEPTH];
    }

    /** How many Reels are banked and ready right now. */
    public static Integer depth() {
        return ready().size();
    }

    /**
     * Everything with a foot in the bank, whatever state it is in, newest first. `ready()` is the subset a
     * slot can actually draw; this is what the team needs to see. Reporting only the ready ones is what made
     * bank_reel answer "Banked and rendering" and "QUEUE: empty" in the same breath (the Strategist filed it
     * as a defect within the minute, and was right): a Reel still rendering is in the bank, not missing.
     */
    public static List<Anime_Content__c> all() {
        return [SELECT Id, External_Id__c, Name, Topic__c, Format__c, Status__c, Approval_Status__c,
                       Hold_Reason__c, Edit_Score__c, Quality_Score__c, CreatedDate
                FROM Anime_Content__c
                WHERE Slot__c = :SLOT AND Approval_Status__c != 'Rejected'
                AND CreatedDate >= :Datetime.now().addHours(-TTL_HOURS)
                ORDER BY CreatedDate DESC LIMIT 50];
    }

    /** What state a banked Reel is in, in the team's words. */
    public static String stateOf(Anime_Content__c c) {
        if (c.Status__c == 'Failed') return 'failed';
        if (c.Status__c != 'Rendered') return 'rendering';
        if (c.Hold_Reason__c != null) return 'held by the quality gate';
        return 'ready';
    }

    /** What is in the bank and what state each one is in - ready, rendering, held or failed. */
    public static String summary() {
        List<Anime_Content__c> pool = all();
        if (pool.isEmpty()) {
            return 'QUEUE: empty. Nothing is banked, so each slot is planned and rendered in its 135-minute window. '
                + 'bank_reel makes a Reel with no deadline and keeps it here until a slot needs it.';
        }
        Integer readyCount = 0;
        List<String> items = new List<String>();
        for (Anime_Content__c c : pool) {
            String state = stateOf(c);
            if (state == 'ready') readyCount++;
            if (items.size() < 6) {
                items.add(c.External_Id__c + ' ' + (c.Format__c == null ? '?' : c.Format__c) + ' "'
                    + (c.Topic__c == null ? c.Name : c.Topic__c.abbreviate(50)) + '" - ' + state
                    + (c.Edit_Score__c == null ? '' : ' (edit ' + c.Edit_Score__c + ')')
                    + (state == 'held by the quality gate' ? ': ' + c.Hold_Reason__c.abbreviate(80) : ''));
            }
        }
        return 'QUEUE: ' + pool.size() + ' in the bank, ' + readyCount + ' ready for a slot (room for '
            + Math.max(0, MAX_DEPTH - pool.size()) + ' more). ' + String.join(items, '; ')
            + '. Only a ready one can be drawn: a held one is waiting on the Editor, and nothing is drawn while it renders. '
            + 'The next due slot takes the best ready Reel unless you bank a better.';
    }

    /**
     * Give the best banked Reel this slot, to publish when the slot's minute arrives.
     * Returns null when the bank is empty, and the caller creates a blank slot Reel as before.
     */
    public static Anime_Content__c reserve(String slotName, Datetime scheduledFor) {
        List<Anime_Content__c> pool = ready();
        if (pool.isEmpty()) {
            return null;
        }
        Anime_Content__c pick = pool[0];
        pick.Slot__c = slotName;
        pick.Scheduled_For__c = scheduledFor;
        pick.Hold_Reason__c = WAITING + ' at ' + scheduledFor.format('HH:mm', InstaAgentConfig.TIMEZONE_ID) + ' IST.';
        update pick;
        ShowrunnerSupport.log('Ops', 'Queue reserved', pick.External_Id__c,
            'Banked Reel takes the ' + slotName + ' slot (' + pick.Hold_Reason__c + ') instead of one being made from scratch. '
            + (pool.size() - 1) + ' left in the bank.', false, 'info');
        return pick;
    }

    /**
     * Publish the Reels whose slot has arrived. Approving a Rendered Reel is what ReelTriggerHandler
     * publishes on, so this is the whole act: set it Approved and the dispatch follows.
     */
    public static void release(Datetime now) {
        List<Anime_Content__c> due = [SELECT Id, External_Id__c, Slot__c, Scheduled_For__c FROM Anime_Content__c
                                      WHERE Status__c = 'Rendered' AND Approval_Status__c = 'Pending'
                                      AND Hold_Reason__c LIKE :(WAITING + '%') AND Scheduled_For__c <= :now
                                      ORDER BY Scheduled_For__c ASC LIMIT 5];
        if (due.isEmpty()) {
            return;
        }
        Datetime tooLate = now.addMinutes(-ReelSlotPlanner.CATCH_UP_MINUTES);
        List<Anime_Content__c> changed = new List<Anime_Content__c>();
        for (Anime_Content__c c : due) {
            if (c.Scheduled_For__c < tooLate) {
                // the slot came and went while we were down: post it at a random hour, or put it back in the bank
                // for the next slot? Back in the bank. The time of day was the team's choice, not an accident.
                c.Slot__c = SLOT;
                c.Scheduled_For__c = null;
                c.Hold_Reason__c = null;
                ShowrunnerSupport.log('Ops', 'Queue returned', c.External_Id__c,
                    'Its slot passed more than ' + ReelSlotPlanner.CATCH_UP_MINUTES + ' minutes ago, so it goes back in the bank '
                    + 'rather than posting at the wrong time.', false, 'info');
            } else {
                c.Approval_Status__c = 'Approved';
                c.Hold_Reason__c = null;
                ShowrunnerSupport.log('Ops', 'Queue released', c.External_Id__c,
                    'Its ' + c.Slot__c + ' slot is here: publishing the banked Reel.', false, 'info');
                // the post-mortem waits for the post, not the plan: a banked Reel is written days early
                ShowrunnerCheckIn.book('Planner', 26, 'Post-mortem for ' + c.External_Id__c + ' (banked, posted in the '
                    + c.Slot__c + ' slot): compare the prediction you made when you banked it with the real numbers '
                    + '(get_reel_report). Was the extra time worth it? Save what you learned (add_knowledge to '
                    + 'Senpai_Learnings) and journal it.', c.External_Id__c);
            }
            changed.add(c);
        }
        update changed;
    }

    /**
     * Clear the bank of Reels no slot will ever take: ones past their shelf life, and ones whose render
     * failed. Without this a failed bank sat at Failed/Pending forever - `ready()` skips it because it is
     * not Rendered and the old expire() only looked at Rendered ones, so it was invisible to both while
     * still filling a place in the bank and showing up in the team's summary as a Reel they have.
     */
    public static void expire(Datetime now) {
        Map<Id, Anime_Content__c> drop = new Map<Id, Anime_Content__c>();
        List<Anime_Content__c> banked = [SELECT Id, External_Id__c, Status__c, CreatedDate FROM Anime_Content__c
                                         WHERE Slot__c = :SLOT AND Approval_Status__c = 'Pending' LIMIT 50];
        Set<Id> busy = new Set<Id>();
        for (Video_Job__c j : [SELECT Content__c FROM Video_Job__c
                               WHERE Content__c IN :banked AND Status__c IN ('Dispatched', 'Running')]) {
            busy.add(j.Content__c);  // a remake is in flight: it is not finished failing yet
        }
        for (Anime_Content__c c : banked) {
            if (busy.contains(c.Id)) continue;
            if (c.CreatedDate < now.addHours(-TTL_HOURS)) {
                drop.put(c.Id, new Anime_Content__c(Id = c.Id, Approval_Status__c = 'Rejected',
                    Hold_Reason__c = 'Expired in the queue after ' + TTL_HOURS + ' hours without a slot.'));
            } else if (c.Status__c == 'Failed') {
                // nothing is at stake: a banked Reel holds no slot, so there is nothing to rescue
                drop.put(c.Id, new Anime_Content__c(Id = c.Id, Approval_Status__c = 'Rejected',
                    Hold_Reason__c = 'Dropped from the queue: the render failed and a banked Reel has no slot to save.'));
            }
        }
        if (drop.isEmpty()) {
            return;
        }
        update drop.values();
        ShowrunnerSupport.log('Ops', 'Queue cleared', null, drop.size() + ' Reel(s) left the bank: stale or failed. '
            + summary(), false, 'info');
    }
}
