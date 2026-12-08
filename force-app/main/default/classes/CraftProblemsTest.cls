/**
 * The loop that was missing until 8 Dec: a viewer tells us the voice butchered a name, and that reaches the team as
 * evidence instead of dying inside a witty reply.
 */
@IsTest
private class CraftProblemsTest {
    @IsTest
    static void aViewerComplaintBecomesEvidenceTheTeamCanRead() {
        List<Object> reported = new List<Object>{
            new Map<String, Object>{ 'area' => 'voice', 'problem' => 'The voice mispronounces Japanese names',
                'evidence' => 'u definitely butchered that name' },
            new Map<String, Object>{ 'area' => 'quiz', 'problem' => 'The quiz answered itself in the title',
                'evidence' => 'it was written in the title of the video' }
        };
        Test.startTest();
        Integer logged = CommunityResource.logCraftProblems(reported, 'R-1', 'YouTube');
        Test.stopTest();
        Assert.areEqual(2, logged);
        List<Agent_Activity__c> rows = [SELECT Agent__c, Details__c, Severity__c, Needs_Owner__c, Resolved__c
                                        FROM Agent_Activity__c WHERE Action__c = :CommunityResource.CRAFT_ACTION];
        Assert.areEqual(2, rows.size());
        for (Agent_Activity__c a : rows) {
            Assert.areEqual('Audience', a.Agent__c);
            Assert.areEqual('warning', a.Severity__c);
            Assert.isFalse(a.Needs_Owner__c, 'the team fixes craft, not the owner');
            Assert.isFalse(a.Resolved__c);
            Assert.isTrue(a.Details__c.contains('A viewer said:'), a.Details__c);
        }
        String voice = ShowrunnerAudienceVoice.run(new List<ShowrunnerAudienceVoice.Request>{ null })[0].voiceJson;
        Assert.isTrue(voice.contains('craft_problems'), 'the team must see it in get_audience_voice');
        Assert.isTrue(voice.contains('butchered that name'), voice.left(500));
    }

    @IsTest
    static void theSameProblemTwiceStaysOneOpenItem() {
        List<Object> once = new List<Object>{
            new Map<String, Object>{ 'area' => 'voice', 'problem' => 'The voice mispronounces Japanese names', 'evidence' => 'a' } };
        Assert.areEqual(1, CommunityResource.logCraftProblems(once, 'R-1', 'YouTube'));
        Assert.areEqual(0, CommunityResource.logCraftProblems(once, 'R-2', 'YouTube'), 'already open');
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = :CommunityResource.CRAFT_ACTION]);
    }

    @IsTest
    static void nonsenseAndEmptyReportsAreIgnored() {
        Assert.areEqual(0, CommunityResource.logCraftProblems(null, 'R-1', 'YouTube'));
        Assert.areEqual(0, CommunityResource.logCraftProblems('not a list', 'R-1', 'YouTube'));
        Assert.areEqual(0, CommunityResource.logCraftProblems(
            new List<Object>{ new Map<String, Object>{ 'area' => 'voice', 'problem' => '  ' } }, 'R-1', 'YouTube'));
    }

    @IsTest
    static void anUnknownAreaIsFiledRatherThanLost() {
        CommunityResource.logCraftProblems(
            new List<Object>{ new Map<String, Object>{ 'area' => 'vibes', 'problem' => 'something feels off' } }, 'R-1', 'YouTube');
        Assert.isTrue([SELECT Details__c FROM Agent_Activity__c WHERE Action__c = :CommunityResource.CRAFT_ACTION LIMIT 1]
            .Details__c.startsWith('other:'));
    }

    @IsTest
    static void theTeamClosesItOnlyBySayingWhatChanged() {
        CommunityResource.logCraftProblems(
            new List<Object>{ new Map<String, Object>{ 'area' => 'voice', 'problem' => 'names are mangled' } }, 'R-1', 'YouTube');
        ShowrunnerResolveCraftProblem.Request q = new ShowrunnerResolveCraftProblem.Request();
        q.area = 'voice'; q.whatWeDid = 'no';
        Assert.isTrue(ShowrunnerResolveCraftProblem.run(new List<ShowrunnerResolveCraftProblem.Request>{ q })[0]
            .outcome.startsWith('Refused'), 'a one-word answer is not a fix');
        q.area = 'made_up'; q.whatWeDid = 'English words are no longer respelled by the voice.';
        Assert.isTrue(ShowrunnerResolveCraftProblem.run(new List<ShowrunnerResolveCraftProblem.Request>{ q })[0]
            .outcome.startsWith('Refused'));
        q.area = 'voice';
        Test.startTest();
        String outcome = ShowrunnerResolveCraftProblem.run(new List<ShowrunnerResolveCraftProblem.Request>{ q })[0].outcome;
        Test.stopTest();
        Assert.isTrue(outcome.startsWith('Resolved 1'), outcome);
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = :CommunityResource.CRAFT_ACTION
                            AND Resolved__c = true]);
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Craft problem fixed']);
    }

    @IsTest
    static void resolvingSomethingNobodyReportedSaysSo() {
        ShowrunnerResolveCraftProblem.Request q = new ShowrunnerResolveCraftProblem.Request();
        q.area = 'cover'; q.whatWeDid = 'We rebuilt the cover designer from scratch.';
        Assert.isTrue(ShowrunnerResolveCraftProblem.run(new List<ShowrunnerResolveCraftProblem.Request>{ q })[0]
            .outcome.startsWith('Nothing open'));
    }
}
