@IsTest
private class CopilotFixDispatchTest {
    @IsTest
    static void improvementRequestStartsCopilotFix() {
        InstaAgentTestUtil.settings(true, true);
        copilotOn();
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

    static void copilotOn() {
        InstaAgent_Settings__c s = InstaAgent_Settings__c.getOrgDefaults();
        s.Copilot_Fixes__c = true;
        upsert s;
    }

    @IsTest
    static void theHqSwitchStopsCopilot() {
        InstaAgentTestUtil.settings(true, true);
        ShowrunnerRequestImprovement.Request q = new ShowrunnerRequestImprovement.Request();
        q.title = 'Something broke'; q.details = 'd';
        String outcome = ShowrunnerRequestImprovement.run(new List<ShowrunnerRequestImprovement.Request>{ q })[0].outcome;
        Assert.isTrue(outcome.contains('switched off'), outcome);
        Assert.isNull(CopilotFixDispatch.sendMostReported(Datetime.now()));
        Assert.areEqual(0, Limits.getQueueableJobs());
    }

    @IsTest
    static void cappedPerDayAndReportsFailures() {
        copilotOn();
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

    @IsTest
    static void aRepeatIsAddedToTheOpenRequestNotFiledAgain() {
        InstaAgentTestUtil.settings(true, true);
        copilotOn();
        for (Integer i = 0; i < CopilotFixDispatch.MAX_PER_DAY; i++) {
            insert new Agent_Activity__c(Name = 'x' + i, Agent__c = 'Ops', Action__c = 'Copilot fix started', Severity__c = 'info');
        }
        ShowrunnerRequestImprovement.Request q = new ShowrunnerRequestImprovement.Request();
        q.title = 'Verified crow facts missing from writer context'; q.details = 'NAR-011 found but not given to the writer';
        ShowrunnerRequestImprovement.run(new List<ShowrunnerRequestImprovement.Request>{ q });
        q.title = 'Writer context missing verified facts'; q.details = 'again';
        String outcome = ShowrunnerRequestImprovement.run(new List<ShowrunnerRequestImprovement.Request>{ q })[0].outcome;
        Assert.isTrue(outcome.startsWith('Already open'), outcome);
        List<Agent_Activity__c> open = [SELECT Details__c FROM Agent_Activity__c WHERE Action__c = 'Improvement request'];
        Assert.areEqual(1, open.size());
        Assert.areEqual(2, ShowrunnerRequestImprovement.reports(open[0]));
    }

    @IsTest
    static void theMostReportedRequestGoesToCopilotNext() {
        InstaAgentTestUtil.settings(true, true);
        copilotOn();
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Agent_Activity__c once = new Agent_Activity__c(Name = 'Rare thing', Agent__c = 'Strategist', Action__c = 'Improvement request', Details__c = 'a');
        Agent_Activity__c often = new Agent_Activity__c(Name = 'Common thing', Agent__c = 'Strategist', Action__c = 'Improvement request',
            Details__c = 'b' + ShowrunnerRequestImprovement.AGAIN + 'x' + ShowrunnerRequestImprovement.AGAIN + 'y');
        insert new List<Agent_Activity__c>{ once, often };
        Test.startTest();
        Id sent = CopilotFixDispatch.sendMostReported(Datetime.now());
        Test.stopTest();
        Assert.areEqual(often.Id, sent);
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Copilot fix started' AND Reel__c = :String.valueOf(often.Id)]);
    }

    @IsTest
    static void openDuplicatesAreFoldedTogether() {
        insert new List<Agent_Activity__c>{
            new Agent_Activity__c(Name = 'Instagram 24h snapshot wrong', Agent__c = 'Strategist', Action__c = 'Improvement request', Details__c = '1'),
            new Agent_Activity__c(Name = 'Wrong Instagram 24h snapshot values', Agent__c = 'Strategist', Action__c = 'Improvement request', Details__c = '2'),
            new Agent_Activity__c(Name = 'Bank empty', Agent__c = 'Strategist', Action__c = 'Improvement request', Details__c = '3') };
        Assert.areEqual(1, ShowrunnerRequestImprovement.mergeOpen());
        Assert.areEqual(2, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Improvement request' AND Resolved__c = false]);
    }
}
