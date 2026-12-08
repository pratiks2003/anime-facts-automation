/**
 * Owner rule: a failure never costs a post. How many posts and when is the agents' decision, but when a scheduled Reel
 * fails to build (Failed) or the code had to skip it (fact problem, no remakes left) and the agents did not act within
 * WAIT_MINUTES, the slot gets one fresh Reel: same row, no directive and no topic, handed back to the Planner to decide
 * what it becomes (and rendered with the default plan if no agent answers). One rescue per slot; if the rescue fails
 * too, the owner is told. The agents can do this themselves, earlier and with a plan, through start_slot_over.
 * Agent decisions (an agent rejected a Reel, or chose not to plan a slot) are never overridden.
 */
public with sharing class ReelRescue {
    /** How long the agents get to act on a dead slot themselves, while there is still time before it. */
    public static final Integer WAIT_MINUTES = 30;
    /** Once the slot time has passed, waiting is pure loss: a few minutes to let any in-flight update settle. */
    public static final Integer DUE_WAIT_MINUTES = 5;
    /**
     * A slot this close has no time to spare, so the trigger rescues it the moment it dies instead of waiting for the
     * next hourly tick. 8 Dec: the Midday Reel was skipped at 14:00 for a 13:30 slot and the hourly net would not have
     * moved until 15:10.
     */
    public static final Integer URGENT_WITHIN_MINUTES = 45;
    public static final Integer WITHIN_HOURS = 6;
    public static final String ACTION = 'Rescue';

    public static List<Id> run(Datetime now) {
        Datetime normalWait = now.addMinutes(-WAIT_MINUTES);
        Datetime dueWait = now.addMinutes(-DUE_WAIT_MINUTES);
        return rescue([
            SELECT Id, External_Id__c, Status__c, Hold_Reason__c, Error_Message__c, Topic__c
            FROM Anime_Content__c
            WHERE Slot__c != null AND Slot__c != 'Manual'
                AND Scheduled_For__c >= :now.addHours(-WITHIN_HOURS) AND Hold_Reason__c != 'Skipped: rescue failed'
                AND (LastModifiedDate < :normalWait OR (Scheduled_For__c <= :now AND LastModifiedDate < :dueWait))
                AND (Status__c = 'Failed' OR (Approval_Status__c = 'Rejected' AND Hold_Reason__c LIKE 'Skipped%'))
            LIMIT 3
        ], now);
    }

    /**
     * The same rescue, with no wait, for Reels we have just watched die close to their slot (ReelRescueQueueable).
     * Every other guard still applies: one rescue per slot, never over a running job, never an agent's own decision.
     */
    public static List<Id> rescueNow(Set<Id> ids, Datetime now) {
        return rescue([
            SELECT Id, External_Id__c, Status__c, Hold_Reason__c, Error_Message__c, Topic__c
            FROM Anime_Content__c
            WHERE Id IN :ids AND Slot__c != null AND Slot__c != 'Manual'
                AND Scheduled_For__c >= :now.addHours(-WITHIN_HOURS) AND Hold_Reason__c != 'Skipped: rescue failed'
                AND (Status__c = 'Failed' OR (Approval_Status__c = 'Rejected' AND Hold_Reason__c LIKE 'Skipped%'))
            LIMIT 3
        ], now);
    }

    /** True when this update is the moment a slot Reel died close enough to its slot to need rescuing at once. */
    public static Boolean justLostAndUrgent(Anime_Content__c c, Anime_Content__c old, Datetime now) {
        if (c.Slot__c == null || c.Slot__c == 'Manual' || c.Scheduled_For__c == null) {
            return false;
        }
        if (c.Scheduled_For__c > now.addMinutes(URGENT_WITHIN_MINUTES) || c.Scheduled_For__c < now.addHours(-WITHIN_HOURS)) {
            return false;  // still time for the agents to act themselves, or far too late to matter
        }
        Boolean dead = c.Status__c == 'Failed'
            || (c.Approval_Status__c == 'Rejected' && c.Hold_Reason__c != null && c.Hold_Reason__c.startsWith('Skipped'));
        if (!dead || c.Hold_Reason__c == 'Skipped: rescue failed') {
            return false;
        }
        Boolean wasDead = old != null && (old.Status__c == 'Failed'
            || (old.Approval_Status__c == 'Rejected' && old.Hold_Reason__c != null && old.Hold_Reason__c.startsWith('Skipped')));
        return !wasDead;  // only the moment it changes, never on every later touch
    }

    static List<Id> rescue(List<Anime_Content__c> lost, Datetime now) {
        List<Id> rescued = new List<Id>();
        if (lost.isEmpty()) {
            return rescued;
        }
        Set<String> reelIds = new Set<String>();
        Set<Id> ids = new Set<Id>();
        for (Anime_Content__c c : lost) {
            reelIds.add(c.External_Id__c);
            ids.add(c.Id);
        }
        Set<String> alreadyRescued = new Set<String>();
        for (Agent_Activity__c a : [SELECT Reel__c FROM Agent_Activity__c WHERE Action__c = :ACTION AND Reel__c IN :reelIds]) {
            alreadyRescued.add(a.Reel__c);
        }
        Set<Id> busy = new Set<Id>();
        for (Video_Job__c j : [SELECT Content__c FROM Video_Job__c WHERE Content__c IN :ids AND Status__c IN ('Dispatched', 'Running')]) {
            busy.add(j.Content__c);
        }
        List<Anime_Content__c> reset = new List<Anime_Content__c>();
        for (Anime_Content__c c : lost) {
            if (busy.contains(c.Id)) {
                continue;
            }
            String why = c.Status__c == 'Failed' ? 'failed: ' + (c.Error_Message__c == null ? 'unknown error' : c.Error_Message__c.abbreviate(300)) : 'was skipped (' + c.Hold_Reason__c + ')';
            if (alreadyRescued.contains(c.External_Id__c)) {
                update new Anime_Content__c(Id = c.Id, Status__c = 'Failed', Approval_Status__c = 'Rejected', Hold_Reason__c = 'Skipped: rescue failed');
                ShowrunnerSupport.log('Ops', 'Rescue failed', c.External_Id__c,
                    'The replacement Reel for this slot failed too (' + why + '). The slot stays empty; please check the logs.', true, 'warning');
                continue;
            }
            reset.add(new Anime_Content__c(Id = c.Id, Status__c = 'Queued', Approval_Status__c = 'Pending', Hold_Reason__c = null,
                Error_Message__c = null, Showrunner_Directive__c = null, Topic__c = null, Remakes__c = 0));
            rescued.add(c.Id);
            ShowrunnerSupport.log('Ops', ACTION, c.External_Id__c, 'This slot ' + why + '. Owner rule: a failure never costs a post, '
                + 'so a fresh Reel on another topic the verified facts support is being made for it' + (String.isBlank(c.Topic__c) ? '.' : ' (not "' + c.Topic__c.abbreviate(80) + '").'),
                false, 'info');
        }
        if (!reset.isEmpty()) {
            update reset;
            closeOwnerItems(reelIds);
            if (!Test.isRunningTest()) {
                // Back to the Planner, not straight to the renderer: a rescued slot is a slot like any other, and the
                // team decides what it becomes. planSlots renders the default plan anyway if no agent answers, so the
                // guarantee (a failure never costs a post) does not depend on them being awake.
                ShowrunnerEvents.planSlots(rescued);
            }
        }
        return rescued;
    }

    /**
     * Clears the "I need the owner" flag on items about a slot that has since recovered.
     *
     * Nothing used to take them down: on 8 Dec the Midday slot raised two ("no remakes left", "developer fix
     * requested"), recovered half an hour later and published at 7.9 - and both were still sitting in the owner's
     * queue the next day. An alert that outlives its problem teaches the owner to ignore alerts, which is the one
     * thing a hands-off channel cannot afford. The note itself stays: it is still what happened, and the team
     * learns from it. Only the demand for attention goes.
     */
    public static void closeOwnerItems(Set<String> reelIds) {
        List<Agent_Activity__c> stale = [SELECT Id FROM Agent_Activity__c
                                         WHERE Reel__c IN :reelIds AND Needs_Owner__c = true AND Resolved__c = false
                                         LIMIT 200];
        for (Agent_Activity__c a : stale) {
            a.Resolved__c = true;
        }
        if (!stale.isEmpty()) {
            update stale;
        }
    }
}
