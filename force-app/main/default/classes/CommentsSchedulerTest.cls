@IsTest
private class CommentsSchedulerTest {
    @IsTest
    static void modesAndDispatch() {
        InstaAgentTestUtil.settings(true, true);
        // 10:05 IST (even hour) -> full
        Datetime evenHour = Datetime.newInstanceGmt(2026, 11, 29, 4, 35, 0);
        Assert.areEqual('full', CommentsScheduler.modeFor(evenHour));
        // 11:20 IST with no fresh post -> nothing
        Datetime oddHour = Datetime.newInstanceGmt(2026, 11, 29, 5, 50, 0);
        Assert.isNull(CommentsScheduler.modeFor(oddHour));
        Anime_Content__c c = new Anime_Content__c(Name = 'C', External_Id__c = 'CS-1', Format__c = 'Fact', Status__c = 'Published');
        insert c;
        insert new Social_Post__c(Content__c = c.Id, Status__c = 'Published', Published_At__c = oddHour.addMinutes(-30), Instagram_Media_Id__c = 'cs1');
        Assert.areEqual('recent', CommentsScheduler.modeFor(oddHour));

        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Test.startTest();
        CommentsScheduler.scheduleAll();
        System.enqueueJob(new CommentsScheduler.Dispatch('recent'));
        new CommentsScheduler().execute(null);
        Test.stopTest();
        Assert.areEqual(4, [SELECT COUNT() FROM CronTrigger WHERE CronJobDetail.Name LIKE 'InstaAgent Comments%']);
    }
}
