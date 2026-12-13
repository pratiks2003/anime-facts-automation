@IsTest
private class ReelQueueTest {
    static Anime__c show(String name) {
        Anime__c a = new Anime__c(Name = name);
        insert a;
        return a;
    }

    /** A Reel that has been made, passed the gate and is ready in the bank. */
    static Anime_Content__c banked(Decimal editScore, Id animeId) {
        Anime_Content__c c = new Anime_Content__c(
            Name = 'Banked', External_Id__c = 'Q-' + Crypto.getRandomInteger(),
            Format__c = 'Fan Theory', Topic__c = 'Zoro never got lost', Slot__c = ReelQueue.SLOT, Anime__c = animeId,
            Status__c = 'Rendered', Approval_Status__c = 'Pending', Edit_Score__c = editScore, Dry_Run__c = true);
        insert c;
        return c;
    }

    @IsTest
    static void reelSlotsNoLongerMakeTheirOwnReels() {
        InstaAgentTestUtil.settings(true, false);
        Assert.areEqual(0, ReelSlotPlanner.planDue(InstaAgentTestUtil.morningSlotGmt().addMinutes(-20)).size(),
            'every Reel comes from the bank');
    }

    @IsTest
    static void aSlotThatHasComePostsTheBestReadyReel() {
        InstaAgentTestUtil.settings(true, false);
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Anime_Content__c weak = banked(6, null);
        Anime_Content__c strong = banked(8.5, null);
        Test.startTest();
        Anime_Content__c posted = ReelQueue.serveSlots(InstaAgentTestUtil.morningSlotGmt().addMinutes(3));
        Test.stopTest();
        Assert.areEqual(strong.Id, posted.Id);
        Anime_Content__c after = [SELECT Slot__c, Scheduled_For__c, Approval_Status__c, Hold_Reason__c FROM Anime_Content__c WHERE Id = :strong.Id];
        Assert.areEqual('Morning', after.Slot__c);
        Assert.areEqual(InstaAgentTestUtil.morningSlotGmt(), after.Scheduled_For__c);
        Assert.areEqual('Approved', after.Approval_Status__c, 'approval is what publishes it');
        Assert.areEqual('Pending', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :weak.Id].Approval_Status__c);
    }

    @IsTest
    static void aSlotIsServedOnce() {
        InstaAgentTestUtil.settings(true, false);
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        banked(8, null);
        Anime_Content__c second = banked(7, null);
        Datetime now = InstaAgentTestUtil.morningSlotGmt().addMinutes(3);
        Test.startTest();
        ReelQueue.serveSlots(now);
        Assert.isNull(ReelQueue.serveSlots(now.addMinutes(10)), 'the Morning slot already has its Reel');
        Test.stopTest();
        Assert.areEqual('Pending', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :second.Id].Approval_Status__c);
    }

    @IsTest
    static void anEmptyBankMakesTheSlotWaitNotSkip() {
        InstaAgentTestUtil.settings(true, false);
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Datetime slot = InstaAgentTestUtil.morningSlotGmt();
        Assert.isNull(ReelQueue.serveSlots(slot.addMinutes(5)));
        Assert.isNull(ReelQueue.serveSlots(slot.addMinutes(15)));
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Bank empty'], 'one note, not one every ten minutes');
        Anime_Content__c late = banked(7, null);
        Test.startTest();
        Anime_Content__c posted = ReelQueue.serveSlots(slot.addHours(2));
        Test.stopTest();
        Assert.areEqual(late.Id, posted.Id, 'the slot posts late, as soon as a Reel is ready');
        Assert.areEqual(slot, [SELECT Scheduled_For__c FROM Anime_Content__c WHERE Id = :late.Id].Scheduled_For__c);
    }

    @IsTest
    static void aSlotPastTheLateWindowIsLeftAlone() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c c = banked(8, null);
        Assert.isNull(ReelQueue.serveSlots(InstaAgentTestUtil.morningSlotGmt().addHours(ReelQueue.LATE_HOURS + 1)));
        Assert.areEqual('Pending', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :c.Id].Approval_Status__c);
    }

    @IsTest
    static void aFailedPostFreesTheSlotForAnotherReel() {
        InstaAgentTestUtil.settings(true, false);
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Anime_Content__c first = banked(8, null);
        Anime_Content__c spare = banked(7, null);
        Datetime now = InstaAgentTestUtil.morningSlotGmt().addMinutes(3);
        Test.startTest();
        ReelQueue.serveSlots(now);
        update new Anime_Content__c(Id = first.Id, Status__c = 'Failed');
        Anime_Content__c posted = ReelQueue.serveSlots(now.addMinutes(10));
        Test.stopTest();
        Assert.areEqual(spare.Id, posted.Id);
    }

    @IsTest
    static void heldReelsAreNotPosted() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c held = banked(9, null);
        update new Anime_Content__c(Id = held.Id, Hold_Reason__c = 'Quality score 6 is below the bar of 8');
        Assert.isNull(ReelQueue.serveSlots(InstaAgentTestUtil.morningSlotGmt().addMinutes(3)));
    }

    @IsTest
    static void anEpisodeReelPostsWhileFreshAndLeavesWhenTheNextEpisodeAirs() {
        Anime_Content__c evergreen = banked(9, null);
        Anime_Content__c episode = banked(7, null);
        String fresh = Datetime.now().addHours(30).formatGmt('yyyy-MM-dd HH:mm:ss');
        update new Anime_Content__c(Id = episode.Id, Format__c = 'Episode Breakdown',
            Script_JSON__c = '{"title":"Ep 10","fresh_until_utc":"' + fresh + '"}');
        List<Anime_Content__c> pool = [SELECT Id, CreatedDate, Script_JSON__c FROM Anime_Content__c
                                       WHERE Id IN (:evergreen.Id, :episode.Id) ORDER BY Edit_Score__c DESC];
        Assert.areEqual(episode.Id, ReelQueue.choose(pool, Datetime.now()).Id, 'news that goes old soonest goes first');
        ReelQueue.expire(Datetime.now());
        Assert.areEqual('Pending', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :episode.Id].Approval_Status__c);
        ReelQueue.expire(Datetime.now().addHours(31));
        Anime_Content__c gone = [SELECT Approval_Status__c, Hold_Reason__c FROM Anime_Content__c WHERE Id = :episode.Id];
        Assert.areEqual('Rejected', gone.Approval_Status__c, 'the next episode has aired');
        Assert.isTrue(gone.Hold_Reason__c.startsWith('Out of date'));
        Assert.areEqual('Pending', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :evergreen.Id].Approval_Status__c);
        Assert.isNull(ReelQueue.freshUntil('{"title":"no deadline"}'));
        Assert.isNull(ReelQueue.freshUntil('not json fresh_until_utc'));
    }

    @IsTest
    static void aReelAboutToExpireGoesFirst() {
        Anime_Content__c best = banked(9, null);
        Anime_Content__c old = banked(5, null);
        List<Anime_Content__c> pool = [SELECT Id, CreatedDate, Script_JSON__c FROM Anime_Content__c WHERE Id IN (:best.Id, :old.Id)
                                       ORDER BY Edit_Score__c DESC];
        Assert.areEqual(best.Id, ReelQueue.choose(pool, Datetime.now()).Id, 'otherwise the best goes first');
        Test.setCreatedDate(old.Id, Datetime.now().addHours(-(ReelQueue.TTL_HOURS - ReelQueue.EXPIRING_HOURS + 1)));
        pool = [SELECT Id, CreatedDate, Script_JSON__c FROM Anime_Content__c WHERE Id IN (:best.Id, :old.Id) ORDER BY Edit_Score__c DESC];
        Assert.areEqual(old.Id, ReelQueue.choose(pool, Datetime.now()).Id, 'a Reel about to expire is not thrown away');
        Assert.isNull(ReelQueue.choose(new List<Anime_Content__c>(), Datetime.now()));
    }

    @IsTest
    static void fillStartsOneReelAndAsksThePlanner() {
        InstaAgentTestUtil.settings(true, false);
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Test.startTest();
        Anime_Content__c c = ReelQueue.fill(Datetime.now());
        Test.stopTest();
        Assert.isNotNull(c);
        Anime_Content__c row = [SELECT Slot__c, Status__c, Approval_Status__c, External_Id__c FROM Anime_Content__c WHERE Id = :c.Id];
        Assert.areEqual(ReelQueue.SLOT, row.Slot__c);
        Assert.isTrue(row.External_Id__c.startsWith('Q-'));
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Handled event' AND Reel__c = :row.External_Id__c],
            'the Planner was asked what it becomes');
    }

    @IsTest
    static void manyFailuresPauseTheBankThenItTriesAgain() {
        InstaAgentTestUtil.settings(true, false);
        List<Anime_Content__c> failed = new List<Anime_Content__c>();
        for (Integer i = 0; i < ReelQueue.FAIL_LIMIT; i++) {
            failed.add(new Anime_Content__c(Name = 'f' + i, External_Id__c = 'Q-FAIL-' + i, Slot__c = ReelQueue.SLOT,
                Status__c = 'Failed', Approval_Status__c = 'Rejected', Error_Message__c = 'RuntimeError: same thing'));
        }
        insert failed;
        Assert.isNull(ReelQueue.fill(Datetime.now()), 'paused');
        Assert.isNull(ReelQueue.fill(Datetime.now()), 'still paused');
        Agent_Activity__c note = [SELECT Details__c, Needs_Owner__c FROM Agent_Activity__c WHERE Action__c = :ReelQueue.PAUSED];
        Assert.isTrue(note.Details__c.contains('RuntimeError: same thing'), note.Details__c);
        Assert.isFalse(ReelQueue.failingNow(Datetime.now().addMinutes(ReelQueue.FAIL_PAUSE_MINUTES + 1)), 'one more try after the pause');
    }

    @IsTest
    static void aHeldReelNobodyApprovesLeavesTheBank() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c held = new Anime_Content__c(Name = 'h', External_Id__c = 'Q-HELD-1', Slot__c = ReelQueue.SLOT,
            Status__c = 'Rendered', Approval_Status__c = 'Pending', Hold_Reason__c = 'Quality gates: visual check: wrong person');
        insert held;
        ReelQueue.expire(Datetime.now());
        Assert.areEqual('Pending', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :held.Id].Approval_Status__c, 'too early');
        ReelQueue.expire(Datetime.now().addHours(ReelQueue.HELD_HOURS + 1));
        Anime_Content__c after = [SELECT Approval_Status__c, Hold_Reason__c FROM Anime_Content__c WHERE Id = :held.Id];
        Assert.areEqual('Rejected', after.Approval_Status__c);
        Assert.isTrue(after.Hold_Reason__c.startsWith('Let go after'), after.Hold_Reason__c);
    }

    @IsTest
    static void aNewBankReelIsALetter() {
        Assert.areEqual('Letter', ReelQueue.newReel(Datetime.now(), new InstaAgent_Settings__c()).Format__c);
    }

    @IsTest
    static void fillStopsAtTheTarget() {
        InstaAgentTestUtil.settings(true, false);
        for (Integer i = 0; i < ReelQueue.target(); i++) banked(7, null);
        Assert.isNull(ReelQueue.fill(Datetime.now()));
    }

    @IsTest
    static void fillBuildsAtMostTwoAtOnce() {
        InstaAgentTestUtil.settings(true, false);
        for (Integer i = 0; i < ReelQueue.MAX_BUILDING; i++) {
            insert new Anime_Content__c(Name = 'b' + i, External_Id__c = 'Q-b' + i, Slot__c = ReelQueue.SLOT,
                Status__c = 'Generating', Approval_Status__c = 'Pending');
        }
        Assert.isNull(ReelQueue.fill(Datetime.now()));
    }

    @IsTest
    static void fillDoesNothingWithAutomationOff() {
        InstaAgentTestUtil.settings(false, false);
        Assert.isNull(ReelQueue.fill(Datetime.now()));
    }

    @IsTest
    static void aStuckUnplannedReelIsStartedAnyway() {
        InstaAgentTestUtil.settings(true, false);
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Anime_Content__c c = new Anime_Content__c(Name = 'stuck', External_Id__c = 'Q-stuck', Slot__c = ReelQueue.SLOT,
            Status__c = 'Queued', Approval_Status__c = 'Pending');
        insert c;
        Test.startTest();
        Boolean started = ReelQueue.unstick(Datetime.now().addMinutes(ReelQueue.PLAN_WAIT_MINUTES + 1));
        Test.stopTest();
        Assert.isTrue(started);
        Assert.areEqual('Generating', [SELECT Status__c FROM Anime_Content__c WHERE Id = :c.Id].Status__c);
    }

    @IsTest
    static void oneReelPerAnime() {
        Anime__c op = show('One Piece');
        banked(8, op.Id);
        Assert.areEqual('One Piece', ReelQueue.duplicateShow('one piece', null));
        Assert.areEqual('One Piece', ReelQueue.duplicateShow('One Piece Film Red', null), 'one anime, whatever the subtitle');
        Assert.isNull(ReelQueue.duplicateShow('Bleach', null));
        Assert.isNull(ReelQueue.duplicateShow('', null));
        Assert.isTrue(ReelQueue.summary().contains('One Piece'));
    }

    @IsTest
    static void bankReelRefusesAnAnimeAlreadyBanked() {
        InstaAgentTestUtil.settings(true, false);
        banked(8, show('One Piece').Id);
        ShowrunnerBankReel.Request q = new ShowrunnerBankReel.Request();
        q.show = 'One Piece'; q.topic = 'Shanks'; q.format = 'Backstory'; q.brief = 'b';
        String outcome = ShowrunnerBankReel.run(new List<ShowrunnerBankReel.Request>{ q })[0].outcome;
        Assert.isTrue(outcome.startsWith('Refused') && outcome.contains('one Reel per anime'), outcome);
    }

    @IsTest
    static void bankReelMakesANewReelOnAFreshAnime() {
        InstaAgentTestUtil.settings(true, false);
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        banked(8, show('One Piece').Id);
        ShowrunnerBankReel.Request q = new ShowrunnerBankReel.Request();
        q.show = 'Bleach'; q.topic = 'Why Ichigo'; q.format = 'Backstory'; q.brief = 'b'; q.prediction = '1k';
        q.hookText = 'He lied'; q.youtubeTitle = 't';
        Test.startTest();
        String outcome = ShowrunnerBankReel.run(new List<ShowrunnerBankReel.Request>{ q })[0].outcome;
        Test.stopTest();
        Assert.isTrue(outcome.startsWith('Banked'), outcome);
        Assert.areEqual(2, [SELECT COUNT() FROM Anime_Content__c WHERE Slot__c = :ReelQueue.SLOT]);
    }

    @IsTest
    static void bankReelRefusedWhenFullOrOff() {
        InstaAgentTestUtil.settings(false, false);
        ShowrunnerBankReel.Request q = new ShowrunnerBankReel.Request();
        q.show = 'Bleach'; q.topic = 't'; q.format = 'Fact'; q.brief = 'b';
        Assert.isTrue(ShowrunnerBankReel.run(new List<ShowrunnerBankReel.Request>{ q })[0].outcome.contains('switched off'));
        for (Integer i = 0; i < ReelQueue.MAX_DEPTH; i++) banked(7, null);
        Assert.isTrue(ShowrunnerBankReel.run(new List<ShowrunnerBankReel.Request>{ q })[0].outcome.contains('ceiling'));
    }

    @IsTest
    static void aHeartbeatErrorIsLoggedNotThrown() {
        ReelQueue.heartbeatError('fill', new DmlException('boom'));
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Bank error']);
    }

    @IsTest
    static void theHeartbeatSchedulesItself() {
        Test.startTest();
        List<Id> ids = ReelQueueRelease.scheduleEveryTenMinutes();
        Test.stopTest();
        Assert.areEqual(ReelQueueRelease.MINUTES.size(), ids.size());
        InstaAgentTestUtil.settings(false, false);
        ReelQueueRelease.run(Datetime.now());  // automation off: does nothing
    }

    @IsTest
    static void submitPlanRefusesAnAnimeAlreadyBanked() {
        InstaAgentTestUtil.settings(true, false);
        banked(8, show('One Piece').Id);
        insert new Anime_Content__c(Name = 'new', External_Id__c = 'Q-new', Slot__c = ReelQueue.SLOT,
            Status__c = 'Queued', Approval_Status__c = 'Pending');
        ShowrunnerSubmitPlan.Request q = new ShowrunnerSubmitPlan.Request();
        q.reelId = 'Q-new'; q.show = 'One Piece'; q.topic = 'Shanks'; q.format = 'Backstory'; q.brief = 'b';
        String outcome = ShowrunnerSubmitPlan.run(new List<ShowrunnerSubmitPlan.Request>{ q })[0].outcome;
        Assert.isTrue(outcome.startsWith('Refused') && outcome.contains('One Piece'), outcome);
        Assert.areEqual('Queued', [SELECT Status__c FROM Anime_Content__c WHERE External_Id__c = 'Q-new'].Status__c);
    }

    @IsTest
    static void thePlannerIsToldWhichAnimeAreTaken() {
        banked(8, show('Bleach').Id);
        Anime_Content__c c = new Anime_Content__c(Name = 'new', External_Id__c = 'Q-p', Slot__c = ReelQueue.SLOT,
            Status__c = 'Queued', Approval_Status__c = 'Pending');
        insert c;
        String prompt = ShowrunnerEvents.planPrompt([SELECT Id, External_Id__c, Slot__c, Scheduled_For__c, Format__c
                                                     FROM Anime_Content__c WHERE Id = :c.Id], '');
        Assert.isTrue(prompt.contains('BANK') && prompt.contains('Bleach'), prompt);
    }

    @IsTest
    static void expireDropsFailedAndStaleReels() {
        Anime_Content__c failed = banked(5, null);
        update new Anime_Content__c(Id = failed.Id, Status__c = 'Failed');
        Anime_Content__c fine = banked(8, null);
        ReelQueue.expire(Datetime.now());
        Assert.areEqual('Rejected', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :failed.Id].Approval_Status__c);
        Assert.areEqual('Pending', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :fine.Id].Approval_Status__c);
        ReelQueue.expire(Datetime.now().addHours(ReelQueue.TTL_HOURS + 1));
        Assert.areEqual('Rejected', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :fine.Id].Approval_Status__c);
    }

    @IsTest
    static void theHeartbeatRunsTheWholeLoop() {
        InstaAgentTestUtil.settings(true, false);
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Test.startTest();
        ReelQueueRelease.run(Datetime.now());
        Test.stopTest();
        Assert.areEqual(1, [SELECT COUNT() FROM Anime_Content__c WHERE Slot__c = :ReelQueue.SLOT], 'an empty bank starts filling');
        Assert.areEqual(0, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Bank error']);
    }

    @IsTest
    static void outOfRemakesBankReelStaysInTheBank() {
        InstaAgentTestUtil.settings(true, false);
        Anime_Content__c c = banked(7, null);
        update new Anime_Content__c(Id = c.Id, Remakes__c = ShowrunnerSupport.MAX_REMAKES, Hold_Reason__c = 'Quality score 7.2 is below the bar of 8');
        ShowrunnerEvents.finishOutOfRemakes(new List<String>{ 'EVENT reel_held: Reel ' + [SELECT External_Id__c FROM Anime_Content__c WHERE Id = :c.Id].External_Id__c + ' was rendered but held.' });
        Anime_Content__c after = [SELECT Approval_Status__c, Hold_Reason__c FROM Anime_Content__c WHERE Id = :c.Id];
        Assert.areEqual('Pending', after.Approval_Status__c, 'never published outside a slot');
        Assert.isNull(after.Hold_Reason__c, 'ready in the bank');
    }

    @IsTest
    static void aDuplicateWakeUpIsSkipped() {
        Anime_Content__c c = banked(7, null);
        String id = [SELECT External_Id__c FROM Anime_Content__c WHERE Id = :c.Id].External_Id__c;
        update new Anime_Content__c(Id = c.Id, Hold_Reason__c = 'Quality score 7 is below the bar of 8');
        String event = 'EVENT reel_held: Reel ' + id + ' was rendered but held.';
        Assert.isTrue(ShowrunnerEvents.stillNeedsAgent(event, id));
        insert new Video_Job__c(Content__c = c.Id, Status__c = 'Running');
        Assert.isFalse(ShowrunnerEvents.stillNeedsAgent(event, id), 'a remake is already running');
    }
}
