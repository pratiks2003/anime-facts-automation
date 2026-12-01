@IsTest
private class CopilotFixDispatchTest {
    @IsTest
    static void improvementRequestStartsCopilotFix() {
        InstaAgentTestUtil.settings(true, true);
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        ShowrunnerRequestImprovement.Request q = new ShowrunnerRequestImprovement.Request();
        q.title = 'Editor alias missing'; q.details = 'role "recap" is not understood';
        Test.startTest();
        String outcome = ShowrunnerRequestImprovement.run(new List<ShowrunnerRequestImprovement.Request>{ q })[0].outcome;
        Test.stopTest();
        Assert.isTrue(outcome.contains('Copilot'), outcome);
        Agent_Activity__c a = [SELECT Details__c FROM Agent_Activity__c WHERE Action__c = 'Copilot fix started'];
        Assert.isTrue(a.Details__c.contains('pull request'), a.Details__c);
    }

    @IsTest
    static void cappedPerDayAndReportsFailures() {
        for (Integer i = 0; i < CopilotFixDispatch.MAX_PER_DAY; i++) {
            insert new Agent_Activity__c(Name = 'x' + i, Agent__c = 'Ops', Action__c = 'Copilot fix started', Severity__c = 'info');
        }
        Assert.isFalse(CopilotFixDispatch.maybe(null, 't', 'd'), 'daily cap reached');
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(500));
        Test.startTest();
        System.enqueueJob(new CopilotFixDispatch(null, 'Broken', 'd'));
        Test.stopTest();
        Integer failed = 0;
        for (Agent_Activity__c a : [SELECT Details__c FROM Agent_Activity__c WHERE Action__c = 'Copilot fix started']) {
            if (a.Details__c != null && a.Details__c.startsWith('Could not')) failed++;
        }
        Assert.areEqual(1, failed);
    }
}
