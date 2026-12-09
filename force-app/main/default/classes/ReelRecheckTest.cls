@IsTest
private class ReelRecheckTest {
    static final String UNCHECKED = 'quality checker (Gemini) unavailable: held for review instead of posting unchecked';

    static Anime_Content__c held(String qa) {
        Anime_Content__c c = new Anime_Content__c(Name = 'Held', External_Id__c = 'Q-' + Crypto.getRandomInteger(),
            Format__c = 'Fact', Topic__c = 't', Slot__c = ReelQueue.SLOT, Status__c = 'Rendered', Approval_Status__c = 'Pending',
            Hold_Reason__c = 'QA issues: ' + qa, QA_Issues__c = qa, Script_JSON__c = '{"scenes":[{"role":"hook"}]}', Dry_Run__c = true);
        insert c;
        return c;
    }

    @IsTest
    static void tellsTheCheckerOnlyHoldFromRealProblems() {
        Assert.isTrue(ReelRecheck.onlyChecker(UNCHECKED));
        Assert.isFalse(ReelRecheck.onlyChecker(UNCHECKED + '\npictures: scene(s) 2 had too few fitting pictures'));
        Assert.isTrue(ReelRecheck.waitingForChecker(UNCHECKED + '\n2 of 3 official images missing'));
        Assert.isFalse(ReelRecheck.onlyChecker(null));
        Assert.isFalse(ReelRecheck.waitingForChecker('visual QA: shot 2: wrong character'));
    }

    @IsTest
    static void sendsBackOnlyTheReelNobodyCouldFix() {
        InstaAgentTestUtil.settings(true, false);
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Anime_Content__c only = held(UNCHECKED);
        Anime_Content__c mixed = held(UNCHECKED + '\npictures: scene(s) 2 had too few fitting pictures');
        Datetime now = Datetime.now();
        Assert.isNull(ReelRecheck.run(now), 'not before 45 minutes');
        Test.startTest();
        Anime_Content__c sent = ReelRecheck.run(now.addMinutes(50));
        Test.stopTest();
        Assert.areEqual(only.Id, sent.Id);
        Anime_Content__c after = [SELECT Status__c, Hold_Reason__c, Checker_Retries__c, Showrunner_Directive__c, Approval_Status__c
                                  FROM Anime_Content__c WHERE Id = :only.Id];
        Assert.areNotEqual('Rendered', after.Status__c, 'sent back to be made again (Queued, then Generating once dispatched)');
        Assert.areEqual('Pending', after.Approval_Status__c, 'never approved: the checker must see it first');
        Assert.areEqual(1, after.Checker_Retries__c);
        Map<String, Object> d = (Map<String, Object>) JSON.deserializeUntyped(after.Showrunner_Directive__c);
        Assert.areEqual('recheck', d.get('mode'));
        Assert.isTrue(String.valueOf(d.get('held_reason')).contains('quality checker'));
        Assert.areEqual('Rendered', [SELECT Status__c FROM Anime_Content__c WHERE Id = :mixed.Id].Status__c, 'real problems stay with the Editor');
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Recheck']);
    }

    @IsTest
    static void triesAreSpacedAndLimited() {
        Anime_Content__c c = held(UNCHECKED);
        Datetime now = Datetime.now();
        c.Checker_Retries__c = 1;
        c.Checker_Retry_At__c = now.addMinutes(-60);
        Assert.isFalse(ReelRecheck.due(c, now), 'the second try waits 2 hours');
        c.Checker_Retry_At__c = now.addMinutes(-130);
        Assert.isTrue(ReelRecheck.due(c, now));
        c.Checker_Retries__c = ReelRecheck.WAIT_MINUTES.size();
        Assert.isFalse(ReelRecheck.due(c, now.addDays(1)), 'gives up after the last try; the bank drops it at its shelf life');
    }

    @IsTest
    static void theAgentCannotApproveAnUncheckedReel() {
        Anime_Content__c c = held(UNCHECKED);
        ShowrunnerReelDecision.Request q = new ShowrunnerReelDecision.Request();
        q.reelId = c.External_Id__c;
        q.decision = 'approve';
        q.reason = 'looks fine';
        String outcome = ShowrunnerReelDecision.run(new List<ShowrunnerReelDecision.Request>{ q })[0].outcome;
        Assert.isTrue(outcome.startsWith('Refused'), outcome);
        Assert.isNotNull([SELECT Hold_Reason__c FROM Anime_Content__c WHERE Id = :c.Id].Hold_Reason__c);
    }

    @IsTest
    static void theSafetyNetNeverKeepsAnUncheckedReelAsReady() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c only = held(UNCHECKED);
        Anime_Content__c mixed = held(UNCHECKED + '\n2 of 3 official images missing');
        insert new List<Agent_Activity__c>{
            new Agent_Activity__c(Name = 'n', Action__c = 'Nudge', Reel__c = only.External_Id__c),
            new Agent_Activity__c(Name = 'n', Action__c = 'Nudge', Reel__c = mixed.External_Id__c) };
        Test.startTest();
        ReelScheduler.nudgeUndecidedReels(Datetime.now().addHours(3));
        Test.stopTest();
        Anime_Content__c a = [SELECT Hold_Reason__c, Approval_Status__c FROM Anime_Content__c WHERE Id = :only.Id];
        Assert.isNotNull(a.Hold_Reason__c, 'still held: ReelRecheck asks the checker again');
        Assert.areEqual('Pending', a.Approval_Status__c);
        Assert.areEqual('Rejected', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :mixed.Id].Approval_Status__c,
            'unchecked with other problems: dropped, never posted');
    }
}
