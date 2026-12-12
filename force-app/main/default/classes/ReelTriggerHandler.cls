/**
 * Publishing path: when a Rendered Reel becomes Approved (a bank Reel given its slot, or a person approving one),
 * start publish.yml. Auto-approved Reels are published inside the generate workflow and never hit this.
 */
public with sharing class ReelTriggerHandler {
    public static void afterUpdate(List<Anime_Content__c> records, Map<Id, Anime_Content__c> oldMap) {
        List<Id> toPublish = new List<Id>();
        Boolean automation = InstaAgentConfig.get().Automation_Enabled__c == true;
        for (Anime_Content__c c : records) {
            Anime_Content__c old = oldMap.get(c.Id);
            Boolean newlyApproved = c.Approval_Status__c == 'Approved' && old.Approval_Status__c != 'Approved';
            if (automation && newlyApproved && c.Status__c == 'Rendered' && String.isBlank(c.Hold_Reason__c)) {
                toPublish.add(c.Id);
            }
        }
        if (!toPublish.isEmpty() && Limits.getQueueableJobs() < Limits.getLimitQueueableJobs()) {
            System.enqueueJob(new ReelDispatchQueueable(toPublish, ReelDispatchQueueable.PUBLISH));
        }
    }
}
