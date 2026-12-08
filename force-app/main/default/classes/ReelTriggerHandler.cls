/**
 * Manual approval path: when a Rendered Reel is approved by a person, start publishing.
 * (Auto-approved Reels are published inside the generate workflow and never hit this.)
 */
public with sharing class ReelTriggerHandler {
    /** One immediate rescue per transaction: the rescue writes to the same rows it was fired by. */
    @TestVisible
    static Boolean rescuing = false;

    public static void afterUpdate(List<Anime_Content__c> records, Map<Id, Anime_Content__c> oldMap) {
        List<Id> toPublish = new List<Id>();
        Set<Id> justLost = new Set<Id>();
        Datetime now = Datetime.now();
        for (Anime_Content__c c : records) {
            Anime_Content__c old = oldMap.get(c.Id);
            Boolean newlyApproved = c.Approval_Status__c == 'Approved' && old.Approval_Status__c != 'Approved';
            if (newlyApproved && c.Status__c == 'Rendered') {
                toPublish.add(c.Id);
            }
            if (ReelRescue.justLostAndUrgent(c, old, now)) {
                justLost.add(c.Id);
            }
        }
        if (!toPublish.isEmpty() && Limits.getQueueableJobs() < Limits.getLimitQueueableJobs()) {
            System.enqueueJob(new ReelDispatchQueueable(toPublish, ReelDispatchQueueable.PUBLISH));
        }
        // a slot Reel that just died with its time nearly on us: start its replacement now, not at the next hourly tick
        if (!justLost.isEmpty() && !rescuing && Limits.getQueueableJobs() < Limits.getLimitQueueableJobs()) {
            rescuing = true;  // the rescue updates these same rows, which fires this trigger again
            System.enqueueJob(new ReelRescueQueueable(justLost));
        }
    }
}
