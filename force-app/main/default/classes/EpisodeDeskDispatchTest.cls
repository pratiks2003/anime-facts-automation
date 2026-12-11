@IsTest
private class EpisodeDeskDispatchTest {
    @IsTest
    static void startsTheDeskThenWaitsItsTurn() {
        InstaAgentTestUtil.settings(true, true);
        InstaAgentTestUtil.GitHubMock mock = new InstaAgentTestUtil.GitHubMock(204);
        Test.setMock(HttpCalloutMock.class, mock);
        Test.startTest();
        Assert.isTrue(EpisodeDeskDispatch.maybe(Datetime.now()), 'no desk run yet');
        Test.stopTest();
        Agent_Activity__c a = [SELECT Details__c FROM Agent_Activity__c WHERE Action__c = :EpisodeDeskDispatch.ACTION];
        Assert.isTrue(a.Details__c.startsWith('Episode desk started'), a.Details__c);
        Assert.areEqual(1, mock.requests.size());
        Assert.isTrue(mock.requests[0].getEndpoint().contains('episodes.yml'), mock.requests[0].getEndpoint());
        Assert.isFalse(EpisodeDeskDispatch.maybe(Datetime.now().addHours(1)), 'not again within three hours');
    }

    @IsTest
    static void theAgentsCanStartItToo() {
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Test.startTest();
        String out = ShowrunnerRunJob.start('episode_desk', 'Overgeared ep 12 has no recap yet', null, 'Planner', Datetime.now());
        Test.stopTest();
        Assert.isTrue(out.startsWith('Started: episode_desk'), out);
    }

    @IsTest
    static void aFailedStartIsReported() {
        InstaAgentTestUtil.settings(true, true);
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(401));
        Test.startTest();
        System.enqueueJob(new EpisodeDeskDispatch());
        Test.stopTest();
        Assert.isTrue([SELECT Details__c FROM Agent_Activity__c WHERE Action__c = :EpisodeDeskDispatch.ACTION].Details__c
            .startsWith('Could not start'));
    }
}
