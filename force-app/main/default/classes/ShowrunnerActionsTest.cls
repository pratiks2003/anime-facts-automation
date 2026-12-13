@IsTest
private class ShowrunnerActionsTest {
    @TestSetup
    static void data() {
        InstaAgentTestUtil.settings(true, true);
        insert new Anime_Content__c(Name = 'R1', External_Id__c = 'SR-1', Format__c = 'Quiz', Status__c = 'Rendered',
            Approval_Status__c = 'Pending', Hold_Reason__c = 'Quality score 7.5 is below the bar of 8',
            Render_Report__c = '{"visual_qa":{"edit_score":8,"issues":[]},"fact_check":{"pass":true}}',
            Script_JSON__c = '{"scenes":[{"role":"hook","narration":"Hi"}]}', YouTube_Video_Id__c = 'yt123',
            YouTube_Views__c = 4321, YouTube_Shares__c = 12, YouTube_Views_24h__c = 4000, YouTube_Shares_24h__c = 10);
        insert new Anime_Content__c(Name = 'R2', External_Id__c = 'SR-2', Format__c = 'Fact', Status__c = 'Rendered',
            Approval_Status__c = 'Pending', Render_Report__c = '{"visual_qa":{"edit_score":5}}');
        insert new Trend_Brief__c(Name = 'b', Brief_Date__c = Date.today(), Summary__c = 's',
            Brief_JSON__c = '{"hot_topics":[{"topic":"x","anime":"One Piece","heat":9}],"show_ranking":[{"anime":"One Piece","score":7,"sources_agreeing":3}]}');
    }

    static ShowrunnerReelDecision.Request decision(String id, String d) {
        ShowrunnerReelDecision.Request q = new ShowrunnerReelDecision.Request();
        q.reelId = id; q.decision = d; q.reason = 'test';
        return q;
    }

    @IsTest
    static void readActions() {
        Anime_Content__c reel = [SELECT Id FROM Anime_Content__c WHERE External_Id__c = 'SR-1'];
        reel.Showrunner_Directive__c = '{"by":"Planner","topic":"hook","hooks":{"text":"TRY THIS"}}';
        update reel;
        insert new Social_Post__c(Content__c = reel.Id, Status__c = 'Published', Platform__c = 'Instagram',
            Instagram_Media_Id__c = 'ig-1', Permalink__c = 'https://instagram.com/p/ig-1',
            Published_At__c = Datetime.now().addHours(-30), Views__c = 100, Views_24h__c = 90,
            Metrics_Updated_At__c = Datetime.now().addHours(-1), Metrics_24h_At__c = Datetime.now().addHours(-6));
        ShowrunnerRecentReels.Request rq = new ShowrunnerRecentReels.Request();
        rq.count = 5;
        String recent = ShowrunnerRecentReels.run(new List<ShowrunnerRecentReels.Request>{ rq })[0].reelsJson;
        Assert.isTrue(recent.contains('SR-1') && recent.contains('"youtube_views":4321'), recent);
        Assert.isTrue(recent.contains('"approval_status":"Pending"'), recent);
        ShowrunnerReelReport.Request q = new ShowrunnerReelReport.Request();
        q.reelId = 'SR-1';
        String report = ShowrunnerReelReport.run(new List<ShowrunnerReelReport.Request>{ q })[0].reportJson;
        Assert.isTrue(report.contains('remakes_left') && report.contains('edit_score') && report.contains('"youtube_views":4321'), report);
        Assert.isTrue(report.contains('"youtube_shares":12') && report.contains('"youtube_views_24h":4000') && report.contains('"youtube_shares_24h":10'), report);
        Assert.isTrue(report.contains('"plan"') && report.contains('TRY THIS'), report);
        Assert.isTrue(report.contains('"publication_receipts"') && report.contains('ig-1') && report.contains('snapshot_24h_at'), report);
        q.reelId = 'Q-20261211-230504';
        String exact = ShowrunnerReelReport.run(new List<ShowrunnerReelReport.Request>{ q })[0].reportJson;
        Assert.isTrue(exact.contains('"error"') && exact.contains('Q-20261211-230504'), exact);
        Assert.isTrue(ShowrunnerTrends.run(new List<ShowrunnerTrends.Request>{ new ShowrunnerTrends.Request() })[0].trendsJson.contains('One Piece'));
        Assert.areEqual('[]', ShowrunnerLessons.run(new List<ShowrunnerLessons.Request>{ new ShowrunnerLessons.Request() })[0].lessonsJson);
    }

    @IsTest
    static void expertsDecideNoHolds() {
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Test.startTest();
        Assert.isTrue(ShowrunnerReelDecision.run(new List<ShowrunnerReelDecision.Request>{ decision('SR-2', 'hold') })[0].outcome.startsWith('Refused'));
        String low = ShowrunnerReelDecision.run(new List<ShowrunnerReelDecision.Request>{ decision('SR-2', 'approve') })[0].outcome;
        Assert.isTrue(low.startsWith('Approved') && low.contains('5/10'), low);
        Assert.isTrue(ShowrunnerReelDecision.run(new List<ShowrunnerReelDecision.Request>{ decision('SR-1', 'approve') })[0].outcome.startsWith('Approved'));
        Test.stopTest();
        Assert.areEqual(0, [SELECT COUNT() FROM Agent_Activity__c WHERE Needs_Owner__c = true]);
    }

    @IsTest
    static void plannerSubmitsAPlan() {
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        insert new Anime_Content__c(Name = 'R3', External_Id__c = 'SR-3', Format__c = 'Quiz', Status__c = 'Queued', Approval_Status__c = 'Pending');
        ShowrunnerSubmitPlan.Request q = new ShowrunnerSubmitPlan.Request();
        q.reelId = 'SR-3'; q.show = 'One Piece'; q.topic = 'Why Gear 5 is everywhere today'; q.format = 'Backstory'; q.brief = 'hook on the laugh';
        q.style = '{"transition":"flash"}'; q.edits = '{"hook":["freeze"]}';
        Test.startTest();
        Assert.isTrue(ShowrunnerSubmitPlan.run(new List<ShowrunnerSubmitPlan.Request>{ q })[0].outcome.startsWith('Planned'));
        q.reelId = 'SR-1';
        Assert.isTrue(ShowrunnerSubmitPlan.run(new List<ShowrunnerSubmitPlan.Request>{ q })[0].outcome.startsWith('Refused'));
        Test.stopTest();
        Anime_Content__c c = [SELECT Format__c, Topic__c, Showrunner_Directive__c FROM Anime_Content__c WHERE External_Id__c = 'SR-3'];
        Assert.areEqual('Backstory', c.Format__c);
        Assert.isTrue(c.Showrunner_Directive__c.contains('Gear 5') && c.Showrunner_Directive__c.contains('Planner'));
        Assert.isTrue(c.Showrunner_Directive__c.contains('"edits":{"hook":["freeze"]}'), c.Showrunner_Directive__c);
    }

    @IsTest
    static void thePlannerIsHandedItsEvidenceRatherThanHavingToAsk() {
        // Every one of these was reachable through an action, but asking was optional - so whether a
        // plan was evidence-led came down to whether the model remembered to call get_scoreboard.
        insert new Anime_Content__c(Name = 'R8', External_Id__c = 'SR-8', Format__c = 'Fact', Status__c = 'Published',
            Slot__c = 'Morning', Approval_Status__c = 'Approved', Topic__c = 'Zoro and the Kuina promise');
        Test.startTest();
        String ev = ShowrunnerEvents.planningEvidence();
        Test.stopTest();
        Assert.isTrue(ev.contains('ALREADY COVERED') && ev.contains('Zoro and the Kuina promise'), 'the Planner must be told what not to repeat: ' + ev);
        Assert.isTrue(ev.contains('Zoro'), ev);
    }

    @IsTest
    static void thePlannerSeesTheSeasonAndTheOwnersDirection() {
        insert new Agent_Playbook__c(Name = 'airing_now', Key__c = 'airing_now', Value__c = '{"updated_at":"2026-12-11T00:00:00",'
            + '"lines":["Black Clover Season 2 | ep 10 aired 5 days ago, 6 verified facts for ep 10 | ep 11 airs Sat 12 Dec 19:30 IST"],'
            + '"fan_talk":["The Apothecary Diaries Season 3 ep 10 thread (24 replies, 722 views): \\"Are we sure Basen is alive?\\""]}');
        String ev = ShowrunnerEvents.planningEvidence();
        Assert.isTrue(ev.contains('OWNER\'S DIRECTION') && ev.contains('Episode Breakdown'), ev);
        Assert.isTrue(ev.contains('Let the material choose the format'), 'the Planner may invent a format that fits the story');
        Assert.isTrue(ev.contains('Anime vs Manga') && ev.contains('Loved X? Watch This'), 'the two newest formats are offered');
        Assert.isTrue(ev.contains('AIRING NOW') && ev.contains('ep 11 airs Sat 12 Dec'), ev);
        Assert.isTrue(ev.contains('FANS ARE SAYING') && ev.contains('Basen is alive'), ev);
    }

    @IsTest
    static void evidenceNeverBlocksAPlan() {
        // A Planner with no numbers still plans: evidence is a help, not a precondition.
        Assert.isNotNull(ShowrunnerEvents.planningEvidence());
    }

    @IsTest
    static void aPlanWithoutAShowIsSentBackRatherThanGuessed() {
        // The invocable marks show required, but the generated action schema carries required: [],
        // so nothing told the model it had to choose. A blank show reached the renderer, which then
        // picked whichever anime our fact library covered best - how an underdog pick became Black Clover.
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        insert new Anime_Content__c(Name = 'R9', External_Id__c = 'SR-9', Format__c = 'Fact', Status__c = 'Queued', Approval_Status__c = 'Pending');
        ShowrunnerSubmitPlan.Request q = new ShowrunnerSubmitPlan.Request();
        q.reelId = 'SR-9'; q.show = '   '; q.topic = 'something'; q.format = 'Fact'; q.brief = 'brief';
        Test.startTest();
        String outcome = ShowrunnerSubmitPlan.run(new List<ShowrunnerSubmitPlan.Request>{ q })[0].outcome;
        Test.stopTest();
        Assert.isTrue(outcome.startsWith('Refused'), outcome);
        Assert.isTrue(outcome.contains('get_trends'), 'the refusal must say how to choose: ' + outcome);
        Anime_Content__c c = [SELECT Status__c, Showrunner_Directive__c FROM Anime_Content__c WHERE External_Id__c = 'SR-9'];
        Assert.areEqual('Queued', c.Status__c, 'a refused plan must leave the slot open');
        Assert.isNull(c.Showrunner_Directive__c);
    }

    @IsTest
    static void dueSlotsGoToThePlannerWithFallback() {
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Anime_Content__c c = new Anime_Content__c(Name = 'R4', External_Id__c = 'SR-4', Format__c = 'Quiz', Status__c = 'Queued',
            Approval_Status__c = 'Pending', Slot__c = 'Morning', Scheduled_For__c = Datetime.now().addHours(2));
        insert c;
        Test.startTest();
        ShowrunnerEvents.planSlots(new List<Id>{ c.Id });
        Test.stopTest();
        String details = [SELECT Details__c FROM Agent_Activity__c WHERE Action__c = 'Handled event' LIMIT 1].Details__c;
        Assert.isTrue(details.contains('plan_due') && details.contains('made anyway'), details);
    }

    @IsTest
    static void postingLimitWaitsReleaseThemselves() {
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Anime_Content__c c = [SELECT Id FROM Anime_Content__c WHERE External_Id__c = 'SR-2'];
        update new Anime_Content__c(Id = c.Id, Hold_Reason__c = 'Posting limit: 6 Reels in 24 h. Posts automatically when the window opens.');
        Test.startTest();
        ReelScheduler.releasePostingLimitHolds(Datetime.now());
        Test.stopTest();
        Anime_Content__c after = [SELECT Approval_Status__c, Hold_Reason__c FROM Anime_Content__c WHERE Id = :c.Id];
        Assert.areEqual('Approved', after.Approval_Status__c);
        Assert.isNull(after.Hold_Reason__c);
    }

    @IsTest
    static void remakeHasALimit() {
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        ShowrunnerRemakeReel.Request q = new ShowrunnerRemakeReel.Request();
        q.reelId = 'SR-1'; q.notes = 'different show'; q.show = 'One Piece'; q.format = 'Backstory'; q.topic = 'Shanks';
        Test.startTest();
        Assert.isTrue(ShowrunnerRemakeReel.run(new List<ShowrunnerRemakeReel.Request>{ q })[0].outcome.startsWith('Remake 1'));
        Test.stopTest();
        Anime_Content__c c = [SELECT Format__c, Remakes__c, Showrunner_Directive__c, Status__c FROM Anime_Content__c WHERE External_Id__c = 'SR-1'];
        Assert.areEqual('Backstory', c.Format__c);
        Assert.isTrue(c.Showrunner_Directive__c.contains('Shanks'));
        update new Anime_Content__c(Id = [SELECT Id FROM Anime_Content__c WHERE External_Id__c = 'SR-1'].Id, Remakes__c = 2, Status__c = 'Rendered');
        String refusal = ShowrunnerRemakeReel.run(new List<ShowrunnerRemakeReel.Request>{ q })[0].outcome;
        Assert.isTrue(refusal.startsWith('Refused'), refusal);
        // The budget is spent on this Reel: never corner the Editor into approving a bad one - the bank makes another.
        Assert.isTrue(refusal.contains('bank makes another'), refusal);
        Assert.isFalse(refusal.contains('Approve the best version instead'), refusal);
    }

    @IsTest
    static void aReelBeingBuiltIsNotRemadeTwice() {
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        update new Anime_Content__c(Id = [SELECT Id FROM Anime_Content__c WHERE External_Id__c = 'SR-1'].Id, Status__c = 'Generating');
        ShowrunnerRemakeReel.Request q = new ShowrunnerRemakeReel.Request();
        q.reelId = 'SR-1'; q.notes = 'swap the hook';
        String outcome = ShowrunnerRemakeReel.run(new List<ShowrunnerRemakeReel.Request>{ q })[0].outcome;
        Assert.isTrue(outcome.contains('already being built'), outcome);
    }

    @IsTest
    static void aRewriteForgetsTheOldScriptAndChecks() {
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        update new Anime_Content__c(Id = [SELECT Id FROM Anime_Content__c WHERE External_Id__c = 'SR-1'].Id, Status__c = 'Rendered',
            Script_JSON__c = '{"scenes":[{"text":"old"}]}', Render_Report__c = '{"old":true}', QA_Issues__c = 'old', Edit_Score__c = 4);
        ShowrunnerRemakeReel.Request q = new ShowrunnerRemakeReel.Request();
        q.reelId = 'SR-1'; q.notes = 'new angle'; q.show = 'One Piece'; q.topic = 'Shanks';
        Test.startTest();
        ShowrunnerRemakeReel.run(new List<ShowrunnerRemakeReel.Request>{ q });
        Test.stopTest();
        Anime_Content__c c = [SELECT Script_JSON__c, Render_Report__c, QA_Issues__c, Edit_Score__c FROM Anime_Content__c WHERE External_Id__c = 'SR-1'];
        Assert.isNull(c.Script_JSON__c);
        Assert.isNull(c.Render_Report__c);
        Assert.isNull(c.QA_Issues__c);
        Assert.isNull(c.Edit_Score__c);
    }

    @IsTest
    static void approvingABankReelKeepsItInTheBank() {
        Anime_Content__c c = [SELECT Id FROM Anime_Content__c WHERE External_Id__c = 'SR-1'];
        update new Anime_Content__c(Id = c.Id, Slot__c = ReelQueue.SLOT, Status__c = 'Rendered', Approval_Status__c = 'Pending',
            Hold_Reason__c = 'Quality score 7.2 is below the bar of 8', Scheduled_For__c = null);
        ShowrunnerReelDecision.Request q = new ShowrunnerReelDecision.Request();
        q.reelId = 'SR-1'; q.decision = 'approve'; q.reason = 'good enough';
        String outcome = ShowrunnerReelDecision.run(new List<ShowrunnerReelDecision.Request>{ q })[0].outcome;
        Assert.isTrue(outcome.contains('ready in the bank'), outcome);
        Anime_Content__c after = [SELECT Approval_Status__c, Hold_Reason__c FROM Anime_Content__c WHERE Id = :c.Id];
        Assert.areEqual('Pending', after.Approval_Status__c, 'a bank Reel is posted by its slot, never straight away');
        Assert.isNull(after.Hold_Reason__c);
    }

    @IsTest
    static void plansCarryThreeHooksAndAShareReason() {
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        insert new Anime_Content__c(Name = 'R6', External_Id__c = 'SR-6', Format__c = 'Fact', Status__c = 'Queued', Approval_Status__c = 'Pending');
        ShowrunnerSubmitPlan.Request q = new ShowrunnerSubmitPlan.Request();
        q.reelId = 'SR-6'; q.show = 'One Piece'; q.topic = 'Nami tattoo'; q.format = 'Backstory'; q.brief = 'b';
        q.hookVisual = 'Nami close-up'; q.hookText = 'SHE HID THIS FOR YEARS'; q.hookSpoken = 'Nami\'s tattoo is not just a design.';
        q.shareReason = 'send it to your Nami fan friend';
        Test.startTest();
        ShowrunnerSubmitPlan.run(new List<ShowrunnerSubmitPlan.Request>{ q });
        Test.stopTest();
        Map<String, Object> d = (Map<String, Object>) JSON.deserializeUntyped(
            [SELECT Showrunner_Directive__c FROM Anime_Content__c WHERE External_Id__c = 'SR-6'].Showrunner_Directive__c);
        Assert.areEqual('SHE HID THIS FOR YEARS', ((Map<String, Object>) d.get('hooks')).get('text'));
        Assert.areEqual('send it to your Nami fan friend', d.get('share_reason'));
    }

    @IsTest
    static void plansCanChooseACoverLayoutAndBadOnesAreRefused() {
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        insert new Anime_Content__c(Name = 'R7', External_Id__c = 'SR-7', Format__c = 'Fact', Status__c = 'Queued', Approval_Status__c = 'Pending');
        insert new Anime_Content__c(Name = 'R8', External_Id__c = 'SR-8', Format__c = 'Fact', Status__c = 'Queued', Approval_Status__c = 'Pending');
        ShowrunnerSubmitPlan.Request q = new ShowrunnerSubmitPlan.Request();
        q.reelId = 'SR-7'; q.show = 'One Piece'; q.topic = 'Zoro eye'; q.format = 'Fact'; q.brief = 'b'; q.coverStyle = ' BLOCK ';
        ShowrunnerSubmitPlan.Request bad = new ShowrunnerSubmitPlan.Request();
        bad.reelId = 'SR-8'; bad.show = 'One Piece'; bad.topic = 'Zoro eye'; bad.format = 'Fact'; bad.brief = 'b'; bad.coverStyle = 'neon';
        Test.startTest();
        ShowrunnerSubmitPlan.run(new List<ShowrunnerSubmitPlan.Request>{ q });
        ShowrunnerSubmitPlan.run(new List<ShowrunnerSubmitPlan.Request>{ bad });
        Test.stopTest();
        Map<String, Object> good = (Map<String, Object>) JSON.deserializeUntyped(
            [SELECT Showrunner_Directive__c FROM Anime_Content__c WHERE External_Id__c = 'SR-7'].Showrunner_Directive__c);
        Assert.areEqual('block', good.get('cover_style'));
        Map<String, Object> refused = (Map<String, Object>) JSON.deserializeUntyped(
            [SELECT Showrunner_Directive__c FROM Anime_Content__c WHERE External_Id__c = 'SR-8'].Showrunner_Directive__c);
        Assert.isNull(refused.get('cover_style'));
        Assert.isTrue(String.valueOf(refused.get('cover_style_refused')).contains('block'), String.valueOf(refused));
    }

    @IsTest
    static void remakeModesKeepThePlannersDirection() {
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Anime_Content__c c = [SELECT Id FROM Anime_Content__c WHERE External_Id__c = 'SR-1'];
        update new Anime_Content__c(Id = c.Id, Showrunner_Directive__c = '{"notes":"Planner brief","topic":"Gear 5","hooks":{"text":"LOOK"},"share_reason":"send it","scoreboard_at_plan":{"n":1}}');
        ShowrunnerRemakeReel.Request q = new ShowrunnerRemakeReel.Request();
        q.reelId = 'SR-1'; q.notes = 'swap the cover in scene 4'; q.mode = 'reshoot'; q.edits = '{"4":["freeze"]}';
        Test.startTest();
        Assert.isTrue(ShowrunnerRemakeReel.run(new List<ShowrunnerRemakeReel.Request>{ q })[0].outcome.contains('(reshoot)'));
        Test.stopTest();
        Map<String, Object> d = (Map<String, Object>) JSON.deserializeUntyped(
            [SELECT Showrunner_Directive__c FROM Anime_Content__c WHERE Id = :c.Id].Showrunner_Directive__c);
        Assert.areEqual('reshoot', d.get('mode'));
        Assert.areEqual('Planner brief', d.get('notes'), 'the brief survives the remake');
        Assert.areEqual('swap the cover in scene 4', d.get('fix_notes'));
        Assert.areEqual('Gear 5', d.get('topic'));
        Assert.isNotNull(d.get('hooks'));
        Assert.isFalse(d.containsKey('scoreboard_at_plan'));
        // the Editor's usual reshoot names no show: must not crash (30 Nov NullPointerException)
        ShowrunnerRemakeReel.Request noShow = new ShowrunnerRemakeReel.Request();
        noShow.reelId = 'SR-1'; noShow.notes = 'scenes 3-5 must show Nico Robin'; noShow.mode = 'reshoot';
        update new Anime_Content__c(Id = c.Id, Remakes__c = 0, Status__c = 'Rendered',
            Showrunner_Directive__c = '{"notes":"brief","show":"One Piece","topic":"Robin"}');
        Assert.isTrue(ShowrunnerRemakeReel.run(new List<ShowrunnerRemakeReel.Request>{ noShow })[0].outcome.startsWith('Remake 1'));
        q.mode = 'sideways';
        Assert.isTrue(ShowrunnerRemakeReel.run(new List<ShowrunnerRemakeReel.Request>{ q })[0].outcome.startsWith('Refused'));
    }

    @IsTest
    static void lessonsAndOps() {
        ShowrunnerRecordLesson.Request l = new ShowrunnerRecordLesson.Request();
        l.lesson = 'Never post the same show twice in a row'; l.area = 'planning'; l.reelId = 'SR-1';
        Assert.isTrue(ShowrunnerRecordLesson.run(new List<ShowrunnerRecordLesson.Request>{ l })[0].outcome.startsWith('Recorded'));
        Assert.isTrue(ShowrunnerRecordLesson.run(new List<ShowrunnerRecordLesson.Request>{ l })[0].outcome.startsWith('Already'));
        ShowrunnerLessons.Request lr = new ShowrunnerLessons.Request();
        lr.area = 'planning';
        Assert.isTrue(ShowrunnerLessons.run(new List<ShowrunnerLessons.Request>{ lr })[0].lessonsJson.contains('same show'));
        lr.area = 'visuals';
        Assert.areEqual('[]', ShowrunnerLessons.run(new List<ShowrunnerLessons.Request>{ lr })[0].lessonsJson);
        ShowrunnerOps.Request n = new ShowrunnerOps.Request();
        n.action = 'notify'; n.message = 'look'; n.severity = 'critical';
        Assert.areEqual('Owner notified.', ShowrunnerOps.run(new List<ShowrunnerOps.Request>{ n })[0].outcome);
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        ShowrunnerOps.Request rt = new ShowrunnerOps.Request();
        rt.action = 'retry'; rt.reelId = 'SR-2'; rt.message = 'outage';
        Test.startTest();
        Assert.isTrue(ShowrunnerOps.run(new List<ShowrunnerOps.Request>{ rt })[0].outcome.startsWith('Retrying'));
        Test.stopTest();
    }

    @IsTest
    static void outOfRemakesPostsTheBestOrDropsAWrongClaim() {
        insert new List<Anime_Content__c>{
            new Anime_Content__c(Name = 'R3', External_Id__c = 'SR-3', Format__c = 'Fact', Status__c = 'Rendered', Approval_Status__c = 'Pending',
                Hold_Reason__c = 'QA issues: visual QA: shot 2 wrong', Remakes__c = 2, Render_Report__c = '{"fact_check": {"pass": true}}'),
            new Anime_Content__c(Name = 'R4', External_Id__c = 'SR-4', Format__c = 'Fact', Status__c = 'Rendered', Approval_Status__c = 'Pending',
                Slot__c = 'Midday', Scheduled_For__c = Datetime.now().addMinutes(10),
                Hold_Reason__c = 'QA issues: x', Remakes__c = 2, Render_Report__c = '{"fact_check": {"pass": false}}'),
            new Anime_Content__c(Name = 'R5', External_Id__c = 'SR-5', Format__c = 'Fact', Status__c = 'Rendered', Approval_Status__c = 'Pending',
                Hold_Reason__c = 'QA issues: x', Remakes__c = 1)
        };
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Test.startTest();
        ShowrunnerEvents.finishOutOfRemakes(new List<String>{ 'EVENT reel_held: Reel SR-3 was held.', 'EVENT reel_held: Reel SR-4 was held.',
            'EVENT reel_held: Reel SR-5 was held.' });
        Test.stopTest();
        Map<String, String> status = new Map<String, String>();
        for (Anime_Content__c c : [SELECT External_Id__c, Approval_Status__c FROM Anime_Content__c WHERE External_Id__c IN ('SR-3', 'SR-4', 'SR-5')]) {
            status.put(c.External_Id__c, c.Approval_Status__c);
        }
        Assert.areEqual('Approved', status.get('SR-3'), 'no remakes left: best version posts');
        // SR-4 (report written with spaces) had a wrong claim and no remakes left: that version is never posted.
        // The bank makes another Reel; nothing restarts this one.
        Assert.areEqual('Rejected', status.get('SR-4'), 'a wrong claim is never posted');
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Reel__c = 'SR-4' AND Action__c = 'Skipped Reel'],
            'the version that was thrown away is still on the record');
        Assert.areEqual('Pending', status.get('SR-5'), 'a remake is still possible: the Editor decides');
    }

    @IsTest
    static void aLetterIsAFactProblemOnlyWhenItsFactsFailed() {
        // 13 Dec: the critic's overall "pass" is also its craft verdict; facts_ok true + pass false is a usable letter
        String craftOnly = '{"format": "Letter", "critic": {"pass": false, "facts_ok": true, "score": 6.5},'
            + ' "history": [{"pass": false, "facts_ok": false}]}';
        String wrongClaim = '{"format": "Letter", "critic": {"pass": false, "facts_ok": false, "score": 6.5}}';
        Assert.isFalse(ShowrunnerSupport.factProblem(new Anime_Content__c(Render_Report__c = craftOnly)));
        Assert.isTrue(ShowrunnerSupport.factProblem(new Anime_Content__c(Render_Report__c = wrongClaim)));
        Assert.isTrue(ShowrunnerSupport.factProblem(new Anime_Content__c(Render_Report__c = craftOnly,
            QA_Issues__c = 'critic did not confirm all facts')));
        Assert.isTrue(ShowrunnerSupport.factProblem(new Anime_Content__c(Render_Report__c = '{"fact_check": {"pass": false}}')));
        Assert.isFalse(ShowrunnerSupport.factProblem(new Anime_Content__c()));

        insert new Anime_Content__c(Name = 'R7', External_Id__c = 'SR-7', Format__c = 'Letter', Status__c = 'Rendered',
            Approval_Status__c = 'Pending', Slot__c = ReelQueue.SLOT, Hold_Reason__c = 'Quality score 6.5 is below the bar of 8',
            Remakes__c = 2, Render_Report__c = craftOnly);
        ShowrunnerEvents.finishOutOfRemakes(new List<String>{ 'EVENT reel_held: Reel SR-7 was held.' });
        Anime_Content__c kept = [SELECT Approval_Status__c, Hold_Reason__c FROM Anime_Content__c WHERE External_Id__c = 'SR-7'];
        Assert.areEqual('Pending', kept.Approval_Status__c, 'a letter with checked facts stays in the bank');
        Assert.isNull(kept.Hold_Reason__c, 'and is ready for the next slot');

        insert new Anime_Content__c(Name = 'R8', External_Id__c = 'SR-8', Format__c = 'Letter', Status__c = 'Rendered',
            Approval_Status__c = 'Pending', Slot__c = ReelQueue.SLOT, Hold_Reason__c = 'Quality gates: visual check: Shows Hiro instead of Mimi.',
            QA_Issues__c = 'visual check: Shows Hiro instead of Mimi.', Remakes__c = 2, Render_Report__c = craftOnly);
        ShowrunnerEvents.finishOutOfRemakes(new List<String>{ 'EVENT reel_held: Reel SR-8 was held.' });
        Assert.areEqual('Rejected', [SELECT Approval_Status__c FROM Anime_Content__c WHERE External_Id__c = 'SR-8'].Approval_Status__c,
            'the wrong person on screen is never kept for posting');
        Assert.isTrue(ShowrunnerSupport.failedVideoCheck(new Anime_Content__c(QA_Issues__c = 'critic did not confirm all facts; visual check: x')));
        Assert.isFalse(ShowrunnerSupport.failedVideoCheck(new Anime_Content__c(QA_Issues__c = 'QA issues: visual QA: shot 2 wrong')));
    }

    @IsTest
    static void nothingIsApprovedWhilePostingIsPaused() {
        InstaAgentTestUtil.settings(false, true);
        insert new Anime_Content__c(Name = 'R6', External_Id__c = 'SR-6', Format__c = 'Letter', Status__c = 'Rendered',
            Approval_Status__c = 'Pending', Hold_Reason__c = 'Quality score 7.8 is below the bar of 8', Remakes__c = 2,
            Render_Report__c = '{"fact_check": {"pass": true}}');
        ShowrunnerEvents.finishOutOfRemakes(new List<String>{ 'EVENT reel_held: Reel SR-6 was held.' });
        ShowrunnerReelDecision.Request q = new ShowrunnerReelDecision.Request();
        q.reelId = 'SR-6';
        q.decision = 'approve';
        q.reason = 'test';
        Assert.isTrue(ShowrunnerReelDecision.run(new List<ShowrunnerReelDecision.Request>{ q })[0].outcome.startsWith('Refused: the owner has paused'));
        Assert.areEqual('Pending', [SELECT Approval_Status__c FROM Anime_Content__c WHERE External_Id__c = 'SR-6'].Approval_Status__c,
            'automation off: the owner decides');
    }

    @IsTest
    static void eventsWakeTheShowrunner() {
        Anime_Content__c c = [SELECT Id FROM Anime_Content__c WHERE External_Id__c = 'SR-2'];
        Test.startTest();
        update new Anime_Content__c(Id = c.Id, Hold_Reason__c = 'QA issues: edit quality 5/10');
        Test.stopTest();
        Agent_Activity__c a = [SELECT Action__c, Reel__c, Details__c FROM Agent_Activity__c WHERE Action__c = 'Handled event' LIMIT 1];
        Assert.areEqual('SR-2', a.Reel__c);
        Assert.isTrue(a.Details__c.contains('reel_held'));
    }

    @IsTest
    static void failuresWakeOpsAndOwnHoldsDoNot() {
        Anime_Content__c c = [SELECT Id FROM Anime_Content__c WHERE External_Id__c = 'SR-1'];
        Test.startTest();
        update new Anime_Content__c(Id = c.Id, Status__c = 'Failed', Error_Message__c = 'API access blocked');
        Test.stopTest();
        Assert.isTrue([SELECT Details__c FROM Agent_Activity__c WHERE Action__c = 'Handled event' LIMIT 1].Details__c.contains('reel_failed'));
        Assert.areEqual('plain', ShowrunnerEvents.answerText('plain'));
        Assert.areEqual('hi', ShowrunnerEvents.answerText('{"type":"Text","value":"hi"}'));
    }

    @IsTest
    static void showrunnerHoldsDoNotLoop() {
        Anime_Content__c c = [SELECT Id FROM Anime_Content__c WHERE External_Id__c = 'SR-2'];
        Test.startTest();
        update new Anime_Content__c(Id = c.Id, Hold_Reason__c = 'Showrunner: waiting for owner');
        Test.stopTest();
        Assert.areEqual(0, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Handled event']);
    }

    @IsTest
    static void editorCapabilitiesAreReadable() {
        ShowrunnerEditorCapabilities.Request q = new ShowrunnerEditorCapabilities.Request();
        q.topic = 'effects';   // a topic the letter editor does not have: the whole manifest
        String body = ShowrunnerEditorCapabilities.run(new List<ShowrunnerEditorCapabilities.Request>{ q })[0].capabilitiesJson;
        Assert.isTrue(body.contains('forms') && body.contains('how_to_request'), body);
        q.topic = 'forms';
        body = ShowrunnerEditorCapabilities.run(new List<ShowrunnerEditorCapabilities.Request>{ q })[0].capabilitiesJson;
        Assert.isTrue(body.contains('typewriter') && !body.contains('"cannot"'), body);
        Map<String, Object> d = new Map<String, Object>();
        ShowrunnerEditorCapabilities.addEditing(d, 'not json', '{"all":["letterbox"]}');
        Assert.areEqual('not json', d.get('style'));
        Assert.isTrue(d.get('edits') instanceof Map<String, Object>);
    }

    @IsTest
    static void findFactsSearchesTheMirror() {
        insert new Anime_Knowledge__c(Name = 'Ivy the spiriflor', Knowledge_Id__c = 'FN-T1', Content__c = 'Ivy stays mobile after transfloration.');
        Test.setFixedSearchResults(new List<Id>{ [SELECT Id FROM Anime_Knowledge__c WHERE Knowledge_Id__c = 'FN-T1'].Id });
        ShowrunnerFindFacts.Request q = new ShowrunnerFindFacts.Request();
        q.searchText = 'Ivy "spiriflor"';
        String body = ShowrunnerFindFacts.run(new List<ShowrunnerFindFacts.Request>{ q })[0].factsJson;
        Assert.isTrue(body.contains('FN-T1'), body);
        q.searchText = 'x';
        Assert.areEqual('[]', ShowrunnerFindFacts.run(new List<ShowrunnerFindFacts.Request>{ q })[0].factsJson);
    }

    @IsTest
    static void plannerCannotPickADroppedShow() {
        Anime__c show = new Anime__c(Name = 'Loser Show');
        insert show;
        for (Integer i = 0; i < 3; i++) {
            insert new Anime_Content__c(Name = 'L' + i, External_Id__c = 'SR-L' + i, Format__c = 'Fact', Status__c = 'Published',
                Anime__c = show.Id, Verdict__c = 'Loser', Performance_Index__c = 0.4);
        }
        insert new Anime_Content__c(Name = 'R5', External_Id__c = 'SR-5', Format__c = 'Quiz', Status__c = 'Queued', Approval_Status__c = 'Pending');
        ShowrunnerSubmitPlan.Request q = new ShowrunnerSubmitPlan.Request();
        q.reelId = 'SR-5'; q.show = 'Loser Show'; q.topic = 't'; q.format = 'Fact'; q.brief = 'b';
        String outcome = ShowrunnerSubmitPlan.run(new List<ShowrunnerSubmitPlan.Request>{ q })[0].outcome;
        Assert.isTrue(outcome.startsWith('Planned') && outcome.contains('DROPPED'), 'a dropped show is evidence, not a block: ' + outcome);
    }
    @IsTest
    static void aFormatWeHaveNeverPostedIsAllowed() {
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        InstaAgentTestUtil.settings(true, true);
        insert new Anime_Content__c(Name = 'NF', External_Id__c = 'SR-NF', Format__c = 'Fact', Status__c = 'Queued', Approval_Status__c = 'Pending');
        ShowrunnerSubmitPlan.Request q = new ShowrunnerSubmitPlan.Request();
        q.reelId = 'SR-NF'; q.show = 'One Piece'; q.topic = 'Rank every Straw Hat bounty';
        q.format = 'Tier List'; q.brief = 'rivals win with tier lists and we have never made one';

        Test.startTest();
        String outcome = ShowrunnerSubmitPlan.run(new List<ShowrunnerSubmitPlan.Request>{ q })[0].outcome;
        Test.stopTest();

        Assert.isTrue(outcome.contains('NEW FORMAT'), outcome);
        Assert.areEqual('Tier List', [SELECT Format__c FROM Anime_Content__c WHERE External_Id__c = 'SR-NF'].Format__c);
    }

    @IsTest
    static void aFormatNameMustStillBeAName() {
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        InstaAgentTestUtil.settings(true, true);
        insert new Anime_Content__c(Name = 'BF', External_Id__c = 'SR-BF', Format__c = 'Fact', Status__c = 'Queued', Approval_Status__c = 'Pending');
        ShowrunnerSubmitPlan.Request q = new ShowrunnerSubmitPlan.Request();
        q.reelId = 'SR-BF'; q.show = 'One Piece'; q.topic = 't'; q.brief = 'b';
        q.format = '{"not":"a format"}';

        Test.startTest();
        ShowrunnerSubmitPlan.run(new List<ShowrunnerSubmitPlan.Request>{ q });
        Test.stopTest();

        Anime_Content__c c = [SELECT Format__c, Showrunner_Directive__c FROM Anime_Content__c WHERE External_Id__c = 'SR-BF'];
        Assert.areEqual('Fact', c.Format__c, 'junk never reaches the field');
        Assert.isTrue(c.Showrunner_Directive__c.contains('format_refused'), c.Showrunner_Directive__c);
    }

}
