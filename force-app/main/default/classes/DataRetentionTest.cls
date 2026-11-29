@IsTest
private class DataRetentionTest {
    @IsTest
    static void purgesOldKeepsRecentAndOwnerItems() {
        InstaAgentTestUtil.settings(true, true);
        Datetime old = Datetime.now().addDays(-200);
        Anime_Content__c oldReel = new Anime_Content__c(Name = 'old', External_Id__c = 'DR-1', Format__c = 'Fact', Status__c = 'Published');
        Anime_Content__c newReel = new Anime_Content__c(Name = 'new', External_Id__c = 'DR-2', Format__c = 'Fact', Status__c = 'Published');
        insert new List<Anime_Content__c>{ oldReel, newReel };
        Agent_Activity__c routine = new Agent_Activity__c(Name = 'r', Action__c = 'x', Needs_Owner__c = false);
        Agent_Activity__c ownerItem = new Agent_Activity__c(Name = 'o', Action__c = 'y', Needs_Owner__c = true);
        insert new List<Agent_Activity__c>{ routine, ownerItem };
        List<Trend_Brief__c> briefs = new List<Trend_Brief__c>();
        for (Integer i = 0; i < 16; i++) briefs.add(new Trend_Brief__c(Name = 'b' + i, Brief_Date__c = Date.today(), Summary__c = 's'));
        insert briefs;
        insert new AI_Usage__c(Name = 'u', Key__c = '2026-01-01|reels', Day__c = Date.today().addDays(-90), Category__c = 'reels', Calls__c = 1);
        Test.setCreatedDate(oldReel.Id, old);
        Test.setCreatedDate(routine.Id, old);
        Test.setCreatedDate(ownerItem.Id, old);
        Test.startTest();
        Map<String, Integer> d = DataRetention.run(Datetime.now());
        DataRetention.schedule();
        Test.stopTest();
        Assert.areEqual(1, d.get('reels'));
        Assert.areEqual(1, [SELECT COUNT() FROM Anime_Content__c]);
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Id = :ownerItem.Id], 'unresolved owner items are kept');
        Assert.areEqual(0, [SELECT COUNT() FROM Agent_Activity__c WHERE Id = :routine.Id]);
        Assert.areEqual(14, [SELECT COUNT() FROM Trend_Brief__c]);
        Assert.areEqual(1, d.get('ai_usage'));
        Assert.isTrue(DataRetention.storage().containsKey('max_mb') || DataRetention.storage().containsKey('error'));
        Assert.areEqual(1, [SELECT COUNT() FROM CronTrigger WHERE CronJobDetail.Name = :DataRetention.JOB_NAME]);
    }
}
