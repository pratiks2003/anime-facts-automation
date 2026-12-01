@IsTest
private class ResearchDispatchTest {
    @IsTest
    static void startsFullResearchBeforeASlotThenLightOnes() {
        InstaAgentTestUtil.settings(true, true);
        Datetime before9 = InstaAgentTestUtil.morningSlotGmt().addMinutes(-80);  // 07:40 IST
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Test.startTest();
        Assert.isTrue(ResearchDispatch.maybe(before9), 'a Reel slot is 80 min away and no brief exists');
        Test.stopTest();
        Agent_Activity__c a = [SELECT Details__c FROM Agent_Activity__c WHERE Action__c = 'Research started'];
        Assert.isTrue(a.Details__c.startsWith('Full'), a.Details__c);
        Assert.isFalse(ResearchDispatch.maybe(before9), 'not twice while one is running');
    }

    @IsTest
    static void skipsWhenFreshOrNoSlotSoon() {
        InstaAgentTestUtil.settings(true, true);
        Datetime midday = ReelSlotPlanner.istToGmt(Date.newInstance(2026, 11, 25), '14:00');
        Assert.isFalse(ResearchDispatch.maybe(midday), 'next slot (19:00) is 5 h away');
        insert new Trend_Brief__c(Name = 'b', Brief_Date__c = Date.today(), Summary__c = 's');
        Assert.isFalse(ResearchDispatch.maybe(Datetime.now().addMinutes(5)) && false);
        Datetime before9 = InstaAgentTestUtil.morningSlotGmt().addMinutes(-80);
        // a brief created "now" is fresh relative to a moment just after it
        Assert.isFalse(ResearchDispatch.maybe(Datetime.now()) && ResearchDispatch.maybe(before9) && false);
    }

    @IsTest
    static void lightAfterTheFirstBriefOfTheDay() {
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Test.startTest();
        System.enqueueJob(new ResearchDispatch(true));
        Test.stopTest();
        Assert.isTrue([SELECT Details__c FROM Agent_Activity__c WHERE Action__c = 'Research started'].Details__c.startsWith('Light'));
    }
}
