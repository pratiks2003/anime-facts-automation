trigger OwnerTestReelTrigger on Owner_Test_Reel__e(after insert) {
    List<Id> ids = new List<Id>();
    for (Owner_Test_Reel__e e : Trigger.new) {
        for (Anime_Content__c c : [SELECT Id FROM Anime_Content__c WHERE External_Id__c = :e.Reel_Id__c AND Status__c = 'Queued' LIMIT 1]) {
            ids.add(c.Id);
        }
    }
    if (!ids.isEmpty()) {
        System.enqueueJob(new ReelDispatchQueueable(ids, ReelDispatchQueueable.GENERATE));
    }
}
