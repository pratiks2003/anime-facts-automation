/**
 * Owner rule: a failure never costs a post. How many posts and when is the agents' decision, but when a scheduled Reel
 * fails to build (Failed) or the code had to skip it (fact problem, no remakes left) and the agents did not act within
 * WAIT_MINUTES, the slot gets one fresh Reel: same row, no directive and no topic, so the pipeline picks another
 * interesting topic that the verified facts support. One rescue per slot; if the rescue fails too, the owner is told.
 * Agent decisions (an agent rejected a Reel, or chose not to plan a slot) are never overridden.
 */
public with sharing class ReelRescue {
    public static final Integer WAIT_MINUTES = 30;
    public static final Integer WITHIN_HOURS = 6;
    public static final String ACTION = 'Rescue';

    public static List<Id> run(Datetime now) {
        List<Id> rescued = new List<Id>();
        List<Anime_Content__c> lost = [
            SELECT Id, External_Id__c, Status__c, Hold_Reason__c, Error_Message__c, Topic__c
            FROM Anime_Content__c
            WHERE Slot__c != null AND Slot__c != 'Manual'
                AND Scheduled_For__c >= :now.addHours(-WITHIN_HOURS) AND Hold_Reason__c != 'Skipped: rescue failed'
                AND LastModifiedDate < :now.addMinutes(-WAIT_MINUTES)
                AND (Status__c = 'Failed' OR (Approval_Status__c = 'Rejected' AND Hold_Reason__c LIKE 'Skipped%'))
            LIMIT 3
        ];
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
            if (!Test.isRunningTest()) {
                System.enqueueJob(new ReelDispatchQueueable(rescued, ReelDispatchQueueable.GENERATE));
            }
        }
        return rescued;
    }
}
