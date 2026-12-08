@IsTest
private class ExperimentWatchTest {
    static void scoredReels(Integer each, String feature) {
        Anime__c show = new Anime__c(Name = 'One Piece');
        insert show;
        List<Anime_Content__c> rows = new List<Anime_Content__c>();
        for (Integer i = 0; i < each * 2; i++) {
            Boolean armA = Math.mod(i, 2) == 0;
            rows.add(new Anime_Content__c(Name = 'E' + i, External_Id__c = 'E-' + i, Format__c = 'Fact', Status__c = 'Published',
                Slot__c = 'Morning', Anime__c = show.Id, Verdict__c = 'Average', Performance_Index__c = armA ? 2.0 : 1.0,
                Features__c = feature + '=' + (armA ? 'question' : 'statement')));
        }
        insert rows;
    }

    @IsTest
    static void aFullExperimentWakesTheStrategistOnce() {
        InstaAgentTestUtil.settings(true, true);
        scoredReels(5, 'hook');
        Assert.isTrue(Playbook.change('experiments', '[{"name":"hook","hypothesis":"a question hook holds YouTube viewers longer","decide_after_n":5}]',
            'our best Shorts all opened with a question', 'Strategist').startsWith('Changed'));

        List<String> woken = ExperimentWatch.run(Datetime.now());
        Assert.areEqual(new List<String>{ 'hook' }, woken);
        Agent_Activity__c checkIn = [SELECT Details__c FROM Agent_Activity__c WHERE Action__c = 'Check-in' LIMIT 1];
        Assert.isTrue(checkIn.Details__c.contains('question'), checkIn.Details__c);
        Assert.isTrue(checkIn.Details__c.contains('a question hook holds YouTube viewers longer'), 'the hypothesis comes back to them');

        Assert.areEqual(0, ExperimentWatch.run(Datetime.now()).size(), 'asked once, not every hour');
    }

    @IsTest
    static void anUnfinishedOrUndeclaredTestIsLeftAlone() {
        InstaAgentTestUtil.settings(true, true);
        scoredReels(2, 'hook');
        Playbook.change('experiments', '[{"name":"hook","hypothesis":"questions win","decide_after_n":20}]', 'testing', 'Strategist');
        Assert.areEqual(0, ExperimentWatch.run(Datetime.now()).size(), '2 per arm is not the 20 they asked for');

        Playbook.change('experiments', '[]', 'nothing declared', 'Strategist');
        Assert.areEqual(0, ExperimentWatch.run(Datetime.now()).size(), 'patterns we did not plan do not wake anyone');
    }

    @IsTest
    static void aBadExperimentIsRefused() {
        InstaAgentTestUtil.settings(true, true);
        Assert.isTrue(Playbook.change('experiments', '[{"name":"hook","decide_after_n":6}]', 'x', 'Strategist').contains('needs a hypothesis'));
        Assert.isTrue(Playbook.change('experiments', '[{"name":"hook","hypothesis":"h","decide_after_n":2}]', 'x', 'Strategist').contains('4-40'));
    }
}
