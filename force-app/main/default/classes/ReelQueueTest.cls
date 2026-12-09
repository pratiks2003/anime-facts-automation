@IsTest
private class ReelQueueTest {
    /** A Reel that has been made, passed the gate and is sitting in the bank. */
    static Anime_Content__c banked(Decimal editScore) {
        Anime_Content__c c = new Anime_Content__c(
            Name = 'Banked', External_Id__c = 'Q-' + Crypto.getRandomInteger(),
            Format__c = 'Fan Theory', Topic__c = 'Zoro never got lost', Slot__c = ReelQueue.SLOT,
            Status__c = 'Rendered', Approval_Status__c = 'Pending', Edit_Score__c = editScore, Dry_Run__c = true);
        insert c;
        return c;
    }

    @IsTest
    static void anEmptyBankLeavesTheSlotExactlyAsItWas() {
        InstaAgentTestUtil.settings(true, false);
        Datetime now = InstaAgentTestUtil.morningSlotGmt().addMinutes(-20);
        List<Anime_Content__c> created = ReelSlotPlanner.planDue(now);
        Assert.areEqual(1, created.size(), 'no queue, no change: the slot is planned live as before');
        Assert.areEqual('R-20261125-AM', [SELECT External_Id__c FROM Anime_Content__c WHERE Id = :created[0].Id].External_Id__c);
    }

    @IsTest
    static void aBankedReelTakesTheSlotInsteadOfABlankOne() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c bank = banked(8.5);
        Datetime now = InstaAgentTestUtil.morningSlotGmt().addMinutes(-20);

        List<Anime_Content__c> created = ReelSlotPlanner.planDue(now);

        Assert.areEqual(0, created.size(), 'the bank filled the slot, so nothing was made from scratch');
        Anime_Content__c after = [SELECT Slot__c, Scheduled_For__c, Approval_Status__c, Hold_Reason__c FROM Anime_Content__c WHERE Id = :bank.Id];
        Assert.areEqual('Morning', after.Slot__c);
        Assert.areEqual(InstaAgentTestUtil.morningSlotGmt(), after.Scheduled_For__c);
        Assert.areEqual('Pending', after.Approval_Status__c, 'it must not publish before its minute');
        Assert.isTrue(after.Hold_Reason__c.startsWith(ReelQueue.WAITING), after.Hold_Reason__c);
        Assert.areEqual(1, [SELECT COUNT() FROM Anime_Content__c], 'no blank slot row was created alongside it');
    }

    @IsTest
    static void aSlotAlreadyFilledFromTheBankIsNotPlannedAgain() {
        InstaAgentTestUtil.settings(true, false);
        banked(8.5);
        Datetime now = InstaAgentTestUtil.morningSlotGmt().addMinutes(-20);
        ReelSlotPlanner.planDue(now);
        Assert.areEqual(0, ReelSlotPlanner.planDue(now).size(), 'the second tick must not double-book the slot');
        Assert.areEqual(1, [SELECT COUNT() FROM Anime_Content__c]);
    }

    @IsTest
    static void theBestBankedReelGoesFirst() {
        InstaAgentTestUtil.settings(true, false);
        banked(6.0);
        Anime_Content__c good = banked(9.0);
        ReelSlotPlanner.planDue(InstaAgentTestUtil.morningSlotGmt().addMinutes(-20));
        Assert.areEqual('Morning', [SELECT Slot__c FROM Anime_Content__c WHERE Id = :good.Id].Slot__c,
            'the slot takes the Reel our own quality check rated highest');
    }

    @IsTest
    static void aReelTheGateHeldIsNotInTheBank() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c held = banked(4.0);
        held.Hold_Reason__c = 'QA issues: the hook is weak';
        update held;
        Assert.areEqual(0, ReelQueue.depth(), 'a held Reel is the Editor\'s problem, not a Reel to post');
        Assert.areEqual(1, ReelSlotPlanner.planDue(InstaAgentTestUtil.morningSlotGmt().addMinutes(-20)).size());
    }

    @IsTest
    static void aBankedReelPublishesWhenItsSlotArrives() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c bank = banked(8.0);
        ReelSlotPlanner.planDue(InstaAgentTestUtil.morningSlotGmt().addMinutes(-20));

        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Test.startTest();
        ReelQueueRelease.run(InstaAgentTestUtil.morningSlotGmt().addMinutes(5));
        Test.stopTest();

        Anime_Content__c after = [SELECT Approval_Status__c, Hold_Reason__c, Status__c FROM Anime_Content__c WHERE Id = :bank.Id];
        Assert.areEqual('Approved', after.Approval_Status__c);
        Assert.isNull(after.Hold_Reason__c);
        Assert.areEqual('Publishing', after.Status__c, 'approving a rendered Reel is what starts the publish');
    }

    @IsTest
    static void aBankedReelSitsStillUntilItsMinute() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c bank = banked(8.0);
        ReelSlotPlanner.planDue(InstaAgentTestUtil.morningSlotGmt().addMinutes(-20));

        ReelQueueRelease.run(InstaAgentTestUtil.morningSlotGmt().addMinutes(-10));

        Assert.areEqual('Pending', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :bank.Id].Approval_Status__c);
    }

    @IsTest
    static void aSlotMissedByHoursPutsTheReelBackInTheBank() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c bank = banked(8.0);
        ReelSlotPlanner.planDue(InstaAgentTestUtil.morningSlotGmt().addMinutes(-20));

        // the org was down all morning: posting now would land at a time nobody chose
        ReelQueueRelease.run(InstaAgentTestUtil.morningSlotGmt().addHours(6));

        Anime_Content__c after = [SELECT Slot__c, Scheduled_For__c, Approval_Status__c, Hold_Reason__c FROM Anime_Content__c WHERE Id = :bank.Id];
        Assert.areEqual(ReelQueue.SLOT, after.Slot__c);
        Assert.isNull(after.Scheduled_For__c);
        Assert.isNull(after.Hold_Reason__c);
        Assert.areEqual('Pending', after.Approval_Status__c);
        Assert.areEqual(1, ReelQueue.depth(), 'it is back in the bank for the next slot');
    }

    @IsTest
    static void theNudgeNeverPostsAReelWaitingForItsSlot() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c bank = banked(8.0);
        ReelSlotPlanner.planDue(InstaAgentTestUtil.morningSlotGmt().addMinutes(-20));

        // the safety net that auto-approves undecided holds must not mistake "not yet" for "undecided"
        ReelScheduler.nudgeUndecidedReels(Datetime.now().addHours(2));

        Assert.areEqual('Pending', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :bank.Id].Approval_Status__c);
    }

    @IsTest
    static void aHeldBankedReelNobodyDecidedOnIsDropped() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c held = banked(4.0);
        held.Hold_Reason__c = 'QA issues: the hook is weak';
        update held;
        insert new Agent_Activity__c(Reel__c = held.External_Id__c, Action__c = 'Nudge', Agent__c = 'Ops');

        ReelScheduler.nudgeUndecidedReels(Datetime.now().addHours(2));

        Anime_Content__c after = [SELECT Approval_Status__c, Hold_Reason__c FROM Anime_Content__c WHERE Id = :held.Id];
        Assert.areEqual('Rejected', after.Approval_Status__c,
            'a banked Reel costs no slot, so a Reel nobody vouched for is dropped rather than promoted');
        Assert.isTrue(after.Hold_Reason__c.startsWith('Dropped from the queue'), after.Hold_Reason__c);
        Assert.areEqual(0, ReelQueue.depth());
    }

    @IsTest
    static void staleBankedReelsAreDropped() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c old = banked(9.0);
        ReelQueue.expire(Datetime.now().addHours(ReelQueue.TTL_HOURS + 1));
        Assert.areEqual('Rejected', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :old.Id].Approval_Status__c);
    }

    @IsTest
    static void bankingMakesAReelWithNoSlot() {
        InstaAgentTestUtil.settings(true, false);
        ShowrunnerBankReel.Request q = new ShowrunnerBankReel.Request();
        q.show = 'One Piece';
        q.topic = 'Why Zoro never admits he is lost';
        q.format = 'Fan Theory';
        q.brief = 'Open on Zoro walking away from the group.';
        q.prediction = '3k views on YouTube in 24 h';

        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Test.startTest();
        String outcome = ShowrunnerBankReel.run(new List<ShowrunnerBankReel.Request>{ q })[0].outcome;
        Test.stopTest();

        Assert.isTrue(outcome.contains('Banked'), outcome);
        Anime_Content__c made = [SELECT Slot__c, Scheduled_For__c, Status__c, Showrunner_Directive__c FROM Anime_Content__c];
        Assert.areEqual(ReelQueue.SLOT, made.Slot__c);
        Assert.isNull(made.Scheduled_For__c, 'a banked Reel has no deadline: that is the whole point');
        Assert.areEqual('Generating', made.Status__c);
        Assert.isTrue(made.Showrunner_Directive__c.contains('One Piece'), made.Showrunner_Directive__c);
    }

    @IsTest
    static void bankingWithoutAShowIsSentBack() {
        InstaAgentTestUtil.settings(true, false);
        ShowrunnerBankReel.Request q = new ShowrunnerBankReel.Request();
        q.topic = 'something';
        q.format = 'Fact';
        q.brief = 'a brief';
        String outcome = ShowrunnerBankReel.run(new List<ShowrunnerBankReel.Request>{ q })[0].outcome;
        Assert.isTrue(outcome.startsWith('Refused: no show'), outcome);
    }

    @IsTest
    static void theBankHasACeiling() {
        InstaAgentTestUtil.settings(true, false);
        List<Anime_Content__c> full = new List<Anime_Content__c>();
        for (Integer i = 0; i < ReelQueue.MAX_DEPTH; i++) {
            full.add(new Anime_Content__c(Name = 'B' + i, External_Id__c = 'Q-full-' + i, Slot__c = ReelQueue.SLOT,
                Status__c = 'Rendered', Approval_Status__c = 'Pending', Edit_Score__c = 8.0));
        }
        insert full;
        ShowrunnerBankReel.Request q = new ShowrunnerBankReel.Request();
        q.show = 'Bleach';
        q.topic = 'x';
        q.format = 'Fact';
        q.brief = 'y';
        String outcome = ShowrunnerBankReel.run(new List<ShowrunnerBankReel.Request>{ q })[0].outcome;
        Assert.isTrue(outcome.startsWith('Refused: the queue already holds'), outcome);
    }

    @IsTest
    static void theSummaryTellsTheTeamWhatIsInTheBank() {
        InstaAgentTestUtil.settings(true, false);
        Assert.isTrue(ReelQueue.summary().contains('empty'), ReelQueue.summary());
        banked(8.5);
        String s = ReelQueue.summary();
        Assert.isTrue(s.contains('1 in the bank, 1 ready'), s);
        Assert.isTrue(s.contains('Zoro never got lost'), s);
    }

    @IsTest
    static void nothingIsReleasedWhileAutomationIsOff() {
        InstaAgentTestUtil.settings(false, false);
        Anime_Content__c bank = banked(8.0);
        bank.Slot__c = 'Morning';
        bank.Scheduled_For__c = Datetime.now().addMinutes(-5);
        bank.Hold_Reason__c = ReelQueue.WAITING + ' at 09:00 IST.';
        update bank;

        ReelQueueRelease.run(Datetime.now());

        Assert.areEqual('Pending', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :bank.Id].Approval_Status__c);
    }

    @IsTest
    static void theReleaseHeartbeatSchedulesItself() {
        InstaAgentTestUtil.settings(true, false);
        Test.startTest();
        List<Id> jobIds = ReelQueueRelease.scheduleEveryTenMinutes();
        Test.stopTest();
        Assert.areEqual(6, jobIds.size(), 'Apex cron takes one minute per job, so ten-minute cover is six jobs');
        Set<String> expressions = new Set<String>();
        for (CronTrigger ct : [SELECT CronExpression FROM CronTrigger WHERE Id IN :jobIds]) expressions.add(ct.CronExpression);
        Assert.isTrue(expressions.contains('0 05 * * * ?'), String.valueOf(expressions));
        Assert.isTrue(expressions.contains('0 55 * * * ?'), String.valueOf(expressions));
    }

    @IsTest
    static void aReelStillRenderingIsInTheBankNotMissing() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c making = banked(null);
        making.Status__c = 'Generating';
        update making;
        String s = ReelQueue.summary();
        Assert.isTrue(s.contains('1 in the bank, 0 ready'), s);
        Assert.isTrue(s.contains('rendering'), s);
        Assert.areEqual(0, ReelQueue.depth(), 'a slot cannot draw a Reel that is not finished');
    }

    @IsTest
    static void theSummaryNamesWhyAHeldReelCannotBeDrawn() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c held = banked(4.0);
        held.Hold_Reason__c = 'The edit scored 4 against a bar of 8';
        update held;
        String s = ReelQueue.summary();
        Assert.isTrue(s.contains('held by the quality gate'), s);
        Assert.isTrue(s.contains('1 in the bank, 0 ready'), s);
    }

    @IsTest
    static void aBankedReelCanBeReplannedWithoutCrashing() {
        // Its Scheduled_For__c is null by design, and formatting that null threw before the Planner was ever
        // asked: the restarted Reel came back "Agent unavailable: Attempt to de-reference a null object".
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c bank = banked(null);
        bank.Status__c = 'Queued';
        update bank;

        Anime_Content__c row = [SELECT External_Id__c, Slot__c, Scheduled_For__c, Format__c FROM Anime_Content__c WHERE Id = :bank.Id];
        String prompt = ShowrunnerEvents.planPrompt(row, '');

        Assert.isTrue(prompt.contains('QUEUE: no slot and no deadline'), prompt);
        Assert.isTrue(prompt.contains('submit_plan'), prompt);
    }

    @IsTest
    static void anUnplannedBankedReelIsDroppedRatherThanRenderedAnyway() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c bank = banked(null);
        bank.Status__c = 'Queued';
        bank.Showrunner_Directive__c = null;
        update bank;

        Test.startTest();
        System.enqueueJob(new ShowrunnerEvents.Plan(new List<Id>{ bank.Id }));
        Test.stopTest();

        Anime_Content__c after = [SELECT Approval_Status__c, Hold_Reason__c FROM Anime_Content__c WHERE Id = :bank.Id];
        Assert.areEqual('Rejected', after.Approval_Status__c,
            'a banked Reel has no slot to save, so rendering it unplanned only spends Neurons');
        Assert.isTrue(after.Hold_Reason__c.contains('no plan was submitted'), after.Hold_Reason__c);
    }

    @IsTest
    static void aSlotReelIsStillToldItsPostingTime() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c slot = new Anime_Content__c(Name = 'slot', External_Id__c = 'R-20261125-AM', Format__c = 'Fact',
            Slot__c = 'Morning', Scheduled_For__c = InstaAgentTestUtil.morningSlotGmt(), Status__c = 'Queued', Approval_Status__c = 'Pending');
        insert slot;
        String prompt = ShowrunnerEvents.planPrompt([SELECT External_Id__c, Slot__c, Scheduled_For__c, Format__c FROM Anime_Content__c WHERE Id = :slot.Id], '');
        Assert.isTrue(prompt.contains('is the Morning slot, posting at 09:00 IST'), prompt);
    }

    @IsTest
    static void aFailedBankIsClearedOutRatherThanLingering() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c dead = banked(null);
        dead.Status__c = 'Failed';
        update dead;

        ReelQueue.expire(Datetime.now());

        Anime_Content__c after = [SELECT Approval_Status__c, Hold_Reason__c FROM Anime_Content__c WHERE Id = :dead.Id];
        Assert.areEqual('Rejected', after.Approval_Status__c,
            'ready() skips it for not being Rendered, so nothing else would ever notice it');
        Assert.isTrue(after.Hold_Reason__c.contains('no slot to save'), after.Hold_Reason__c);
    }

    @IsTest
    static void aRemakeInFlightIsLeftAlone() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c dead = banked(null);
        dead.Status__c = 'Failed';
        update dead;
        insert new Video_Job__c(Content__c = dead.Id, Job_Type__c = 'Generate',
            Correlation_Id__c = 'J-' + Crypto.getRandomInteger(), Status__c = 'Running');

        ReelQueue.expire(Datetime.now());

        Assert.areEqual('Pending', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :dead.Id].Approval_Status__c,
            'it is not finished failing yet');
    }
}
