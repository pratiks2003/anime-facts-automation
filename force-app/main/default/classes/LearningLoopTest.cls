@IsTest
private class LearningLoopTest {
    static Anime_Content__c reel(String id, Anime__c show, Datetime published, Decimal views, Decimal watchMs, String directive) {
        Anime_Content__c c = new Anime_Content__c(Name = id, External_Id__c = id, Format__c = 'Fact', Status__c = 'Published',
            Slot__c = 'Evening', Anime__c = show.Id, Showrunner_Directive__c = directive);
        insert c;
        insert new Social_Post__c(Content__c = c.Id, Status__c = 'Published', Published_At__c = published, Views__c = views,
            Avg_Watch_Time_Ms__c = watchMs, Instagram_Media_Id__c = 'm' + id, Metrics_Updated_At__c = Datetime.now().addHours(-2));
        return c;
    }

    @TestSetup
    static void data() {
        InstaAgentTestUtil.settings(true, true);
        Anime__c op = new Anime__c(Name = 'One Piece');
        Anime__c fn = new Anime__c(Name = 'Fool Night');
        insert new List<Anime__c>{ op, fn };
        Datetime now = Datetime.now();
        String planned = '{"by":"Showrunner Planner","style":{"transition":"flash","image_interval":1.6},"edits":{"hook":[{"fx":"impact_text"}],"twist":["freeze"]}}';
        reel('LL-1', op, now.addHours(-60), 2000, 9000, planned);
        reel('LL-2', op, now.addHours(-50), 1800, 8000, planned);
        reel('LL-3', fn, now.addHours(-40), 400, 3000, null);
        reel('LL-4', fn, now.addHours(-30), 300, 2500, null);
        reel('LL-5', op, now.addHours(-20), 1000, 6000, null);
        reel('LL-6', fn, now.addHours(-2), 50, 1000, null);
    }

    @IsTest
    static void carouselsAreScoredAgainstCarousels() {
        Anime__c op = [SELECT Id FROM Anime__c WHERE Name = 'One Piece'];
        Datetime now = Datetime.now();
        List<Anime_Content__c> cs = new List<Anime_Content__c>();
        for (Integer i = 1; i <= 3; i++) {
            cs.add(new Anime_Content__c(Name = 'CR-' + i, External_Id__c = 'CR-' + i, Format__c = 'Ranking', Status__c = 'Published',
                Slot__c = 'Carousel', Anime__c = op.Id));
        }
        insert cs;
        // carousels get far fewer views than the Reels (2000 / 1800 / ...): judged only against each other
        insert new List<Social_Post__c>{
            new Social_Post__c(Content__c = cs[0].Id, Status__c = 'Published', Published_At__c = now.addHours(-30), Views__c = 300,
                Saves__c = 40, Shares__c = 10, Instagram_Media_Id__c = 'mc1'),
            new Social_Post__c(Content__c = cs[1].Id, Status__c = 'Published', Published_At__c = now.addHours(-26), Views__c = 100,
                Saves__c = 5, Shares__c = 0, Instagram_Media_Id__c = 'mc2'),
            new Social_Post__c(Content__c = cs[2].Id, Status__c = 'Published', Published_At__c = now.addHours(-20), Views__c = 150,
                Saves__c = 10, Shares__c = 2, Instagram_Media_Id__c = 'mc3')
        };
        Scoreboard.refresh(now);
        Map<String, Anime_Content__c> byId = new Map<String, Anime_Content__c>();
        for (Anime_Content__c c : [SELECT External_Id__c, Verdict__c, Performance_Index__c FROM Anime_Content__c]) byId.put(c.External_Id__c, c);
        Assert.areEqual('Winner', byId.get('CR-1').Verdict__c, 'best carousel wins although Reels have more views');
        Assert.areEqual('Loser', byId.get('CR-2').Verdict__c);
        Assert.areEqual(1.00, byId.get('CR-3').Performance_Index__c, 'the median carousel is 1.00');
        Assert.areEqual('Winner', byId.get('LL-1').Verdict__c, 'Reel scores unchanged by carousels');
        Assert.isTrue(JSON.serialize(Scoreboard.insights(now, null).get('by_slot')).contains('Carousel'));
    }

    @IsTest
    static void experimentsGetVerdicts() {
        Anime__c op = [SELECT Id FROM Anime__c WHERE Name = 'One Piece'];
        List<Anime_Content__c> rows = new List<Anime_Content__c>();
        for (Integer i = 0; i < 12; i++) {
            Boolean q = Math.mod(i, 2) == 0;
            rows.add(new Anime_Content__c(Name = 'F' + i, External_Id__c = 'F-' + i, Format__c = 'Fact', Status__c = 'Published',
                Slot__c = 'Morning', Anime__c = op.Id, Verdict__c = 'Average', Performance_Index__c = q ? 2.0 : 1.0,
                Features__c = 'hook=' + (q ? 'question' : 'statement') + ';voice=male'));
        }
        insert rows;
        String body = JSON.serialize(Scoreboard.insights(Datetime.now(), null).get('tests'));
        Assert.isTrue(body.contains('WINNER question'), body);
        Assert.isFalse(body.contains('"test":"voice"'), 'one arm only is not a test');
        Assert.isTrue(Playbook.change('active_tests', '["hook","length"]', 'hooks next', 'Strategist').startsWith('Changed'));
        Assert.isTrue(Playbook.change('active_tests', '["hook","length","voice"]', 'three at once is their call', 'Strategist').startsWith('Changed'));
        Assert.isTrue(Playbook.change('active_tests', '[42]', 'x', 'Strategist').startsWith('Refused'), 'still must be strings');
        Assert.isTrue(Playbook.change('edit_aliases', '{"roles":{"backstory":"fact"},"effects":{"versus_split":"versus"}}', 'fix feature requests', 'Strategist').startsWith('Changed'));
        Assert.isTrue(Playbook.change('edit_aliases', '{"roles":{"x":"nope"}}', 'x', 'Strategist').startsWith('Refused'));
        // effects are checked against the editor's manifest when it lists them (the letter editor lists none)
        Boolean listsEffects = ShowrunnerEditorCapabilities.load().get('effects') instanceof Map<String, Object>;
        Assert.isTrue(Playbook.change('edit_aliases', '{"effects":{"y":"teleport"}}', 'x', 'Strategist').startsWith(listsEffects ? 'Refused' : 'Changed'));
    }

    @IsTest
    static void carouselTimeIsTheAgentsCall() {
        Assert.areEqual('21:00', ReelSlotPlanner.carouselTime(), 'default');
        Assert.isTrue(Playbook.change('slot_times', '{"Carousel":"19:30"}', 'x', 'Strategist').contains('90 min'), 'too close to Evening');
        Assert.isTrue(Playbook.change('slot_times', '{"Carousel":"9pm"}', 'x', 'Strategist').startsWith('Refused'));
        Assert.isTrue(Playbook.change('slot_times', '{"Carousel":"22:00"}', 'carousels save best late', 'Strategist').startsWith('Changed'));
        Assert.areEqual('22:00', ReelSlotPlanner.carouselTime());
        Map<String, Object> times = (Map<String, Object>) Playbook.getAll().get('slot_times');
        Assert.areEqual('03:00', times.get('Night'), 'a partial change keeps the other slots');
        Assert.areEqual('19:00', InstaAgentConfig.get().Evening_Slot_IST__c);
        Assert.isTrue(Playbook.change('slot_times', '{"Carousel":"off"}', 'carousels keep losing', 'Strategist').startsWith('Changed'));
        Assert.isNull(ReelSlotPlanner.carouselTime());
        Assert.isFalse(ReelSlotPlanner.postingSlots(InstaAgentConfig.get()).containsKey('Carousel'));
    }

    @IsTest
    static void scoresVerdictsAndEvidence() {
        Datetime now = Datetime.now();
        Assert.isTrue(Scoreboard.refresh(now) >= 6);
        Map<String, String> verdicts = new Map<String, String>();
        for (Anime_Content__c c : [SELECT External_Id__c, Verdict__c FROM Anime_Content__c]) verdicts.put(c.External_Id__c, c.Verdict__c);
        Assert.areEqual('Winner', verdicts.get('LL-1'));
        Assert.areEqual('Loser', verdicts.get('LL-4'));
        Assert.areEqual('Too young', verdicts.get('LL-6'));
        Map<String, Object> ins = Scoreboard.insights(now, null);
        String body = JSON.serialize(ins);
        Assert.isTrue(body.contains('DROPPED') && body.contains('impact_text') && body.contains('pace=fast cuts'), body);
        Assert.isTrue(ShowrunnerScoreboard.run(new List<ShowrunnerScoreboard.Request>{ new ShowrunnerScoreboard.Request() })[0].scoreboardJson.contains('by_show'));
        Assert.areEqual(1.5, Scoreboard.median(new List<Decimal>{ 1, 2 }));
    }

    @IsTest
    static void youtubeIndexPerShort() {
        List<Anime_Content__c> rows = new List<Anime_Content__c>();
        for (Integer i = 0; i < 3; i++) {
            rows.add(new Anime_Content__c(Name = 'Y' + i, External_Id__c = 'YT-' + i, Format__c = 'Fact', Status__c = 'Published',
                YouTube_Video_Id__c = 'v' + i, YouTube_Views__c = 100 * (i + 1), YouTube_Avg_View_Pct__c = 50,
                Scheduled_For__c = Datetime.now().addDays(-2)));
        }
        insert rows;
        Scoreboard.refresh(Datetime.now());
        Map<String, Decimal> idx = new Map<String, Decimal>();
        for (Anime_Content__c c : [SELECT External_Id__c, YouTube_Index__c FROM Anime_Content__c WHERE External_Id__c LIKE 'YT-%']) idx.put(c.External_Id__c, c.YouTube_Index__c);
        Assert.areEqual(1.00, idx.get('YT-1'), 'the median Short is 1.00');
        Assert.areEqual(1.30, idx.get('YT-2'), '0.6 x 1.5 + 0.4 x 1.0 = ' + idx);
        Assert.areEqual(0.70, idx.get('YT-0'), '0.6 x 0.5 + 0.4 x 1.0');
    }

    @IsTest
    static void playbookGuardrailsAndRollback() {
        Scoreboard.refresh(Datetime.now());
        Assert.isTrue(Playbook.change('explore_share', '1.5', 'x', 'Strategist').startsWith('Refused'), 'a share is 0-1');
        Assert.isTrue(Playbook.change('explore_share', '0.9', 'go wide', 'Strategist').startsWith('Changed'), 'no strategy range');
        Assert.isTrue(Playbook.change('nope', '1', 'x', 'Strategist').startsWith('Refused'));
        Assert.isTrue(Playbook.change('trending_audio_share', '1.5', 'x', 'Strategist').startsWith('Refused'));
        Assert.isTrue(Playbook.change('trending_audio_share', '0.5', 'compare trending vs library evenly', 'Strategist').startsWith('Changed'));
        insert new Agent_Playbook__c(Name = 'audience_online_hours', Key__c = 'audience_online_hours', Value__c = '{"followers_online_by_hour":{"21":120}}');
        Assert.isTrue(JSON.serialize(Playbook.data()).contains('followers_online_by_hour'));
        Assert.isTrue(Playbook.change('slot_times', '{"Morning":"09:00","Midday":"10:00"}', 'x', 'Strategist').startsWith('Refused'));
        Assert.isTrue(Playbook.change('format_mix', '{"Not A Format":0.5}', 'x', 'Strategist').startsWith('Refused'));
        Assert.isTrue(Playbook.change('explore_share', '0.3', '', 'Strategist').startsWith('Refused'));
        Assert.isTrue(Playbook.change('slot_times', '{"Morning":"08:30","Midday":"13:30","Evening":"19:30"}', 'evening audience peaks later', 'Strategist').startsWith('Changed'));
        Assert.areEqual('19:30', InstaAgentConfig.get().Evening_Slot_IST__c);
        Assert.isTrue(Playbook.change('hook_rules', '["Open on a question"]', 'winners open with questions', 'Strategist').startsWith('Changed'));
        Assert.isTrue(Playbook.change('hook_rules', '["Open on a question"]', 'same', 'Strategist').startsWith('No change'));

        // a change followed by bad Reels is measured, never reverted by code (the agents decide)
        Strategy_Change__c ch = [SELECT Id FROM Strategy_Change__c WHERE Setting__c = 'slot_times'];
        Test.setCreatedDate(ch.Id, Datetime.now().addDays(-5));
        update new Strategy_Change__c(Id = ch.Id, Baseline_Index__c = 2.0);
        Assert.isTrue(Playbook.review() >= 1);
        Strategy_Change__c after = [SELECT Status__c, Reels_Since__c FROM Strategy_Change__c WHERE Id = :ch.Id];
        Assert.areEqual('Active', after.Status__c);
        Assert.isTrue(after.Reels_Since__c > 0);
        Assert.areEqual('19:30', InstaAgentConfig.get().Evening_Slot_IST__c);
        // the schedule: any slot can go off, Extra adds a post, and the only limit is the posting ceiling
        Assert.isTrue(Playbook.change('slot_times', '{"Morning":"off","Extra":"16:00"}', 'test a 16:00 post', 'Strategist').startsWith('Changed'));
        Assert.isNull(InstaAgentConfig.get().Morning_Slot_IST__c);
        Assert.areEqual('16:00', ReelSlotPlanner.enabledSlots(InstaAgentConfig.get()).get('Extra'));
        Assert.isFalse(ReelSlotPlanner.enabledSlots(InstaAgentConfig.get()).containsKey('Morning'));
        String tooMany = Playbook.change('slot_times', '{"Morning":"06:00","Midday":"10:00","Evening":"13:00","Night":"00:30","Extra":"16:00","Carousel":"22:30"}', 'x', 'Strategist');
        Assert.isTrue(tooMany.startsWith('Changed'), '6 posts, all 90+ min apart: ' + tooMany);
        Assert.isTrue(Playbook.change('slot_times', '{"Carousel":"23:30"}', 'x', 'Strategist').contains('ceiling'), 'carousel 60 min from Night (00:30) across midnight');
        // the owner's daily limit (HQ settings) is the ceiling
        InstaAgent_Settings__c lim = InstaAgentConfig.get();
        lim.Daily_Post_Limit__c = 2;
        upsert lim;
        Assert.areEqual(2, Playbook.maxPerDay());
        Assert.isTrue(Playbook.change('slot_times', '{"Morning":"off","Midday":"off","Evening":"18:00","Night":"21:00","Extra":"off","Carousel":"16:00"}', 'x', 'Strategist').contains('at most 2'));
        Assert.isTrue(Playbook.change('slot_times', '{"Morning":"off","Midday":"off","Evening":"18:00","Night":"21:00","Extra":"off","Carousel":"off"}', 'owner: two a day', 'Owner').startsWith('Changed'));

        ShowrunnerUpdatePlaybook.Request u = new ShowrunnerUpdatePlaybook.Request();
        u.key = 'drop_hours'; u.valueJson = '24'; u.reason = 'losers recover after a day';
        Assert.isTrue(ShowrunnerUpdatePlaybook.run(new List<ShowrunnerUpdatePlaybook.Request>{ u })[0].outcome.startsWith('Changed'));
        Assert.areEqual(24, Playbook.intValue('drop_hours', 48));
        String pb = ShowrunnerGetPlaybook.run(new List<ShowrunnerGetPlaybook.Request>{ new ShowrunnerGetPlaybook.Request() })[0].playbookJson;
        Assert.isTrue(pb.contains('drop_hours') && pb.contains('recent_changes'), pb);
        Object styleCaps = ShowrunnerEditorCapabilities.load().get('style');
        if (styleCaps instanceof Map<String, Object> && ((Map<String, Object>) styleCaps).get('defaults') instanceof Map<String, Object>) {
            String known = new List<String>(((Map<String, Object>) ((Map<String, Object>) styleCaps).get('defaults')).keySet())[0];
            Assert.isNull(Playbook.validate('style_defaults', new Map<String, Object>{ known => 1 }));
        }
        Assert.isNotNull(Playbook.validate('style_defaults', new Map<String, Object>{ 'neon' => true }));
    }

    @IsTest
    static void healthRequestsAndLessons() {
        String h = ShowrunnerSystemHealth.run(new List<ShowrunnerSystemHealth.Request>{ new ShowrunnerSystemHealth.Request() })[0].healthJson;
        Assert.isTrue(h.contains('metrics_hours_old'), h);
        ShowrunnerRequestImprovement.Request q = new ShowrunnerRequestImprovement.Request();
        q.title = 'Views arrive late'; q.details = 'metrics are 20 h old at planning time';
        Assert.isTrue(ShowrunnerRequestImprovement.run(new List<ShowrunnerRequestImprovement.Request>{ q })[0].outcome.startsWith('Filed'));
        Assert.isTrue(ShowrunnerRequestImprovement.run(new List<ShowrunnerRequestImprovement.Request>{ q })[0].outcome.startsWith('Already'));
        insert new Agent_Lesson__c(Lesson__c = 'Never post the same show twice', Area__c = 'planning', Active__c = true);
        ShowrunnerRetireLesson.Request l = new ShowrunnerRetireLesson.Request();
        l.lesson = 'same show twice'; l.reason = 'repeats of hot shows win now';
        Assert.isTrue(ShowrunnerRetireLesson.run(new List<ShowrunnerRetireLesson.Request>{ l })[0].outcome.startsWith('Retired'));
        Assert.isTrue(ShowrunnerRetireLesson.run(new List<ShowrunnerRetireLesson.Request>{ l })[0].outcome.startsWith('Not found'));
        ShowrunnerRecentReels.Request rq = new ShowrunnerRecentReels.Request();
        rq.count = 3;
        Assert.isTrue(ShowrunnerRecentReels.run(new List<ShowrunnerRecentReels.Request>{ rq })[0].reelsJson.contains('post_age_hours'));
    }

    @IsTest
    static void dailyReviewRunsOncePerDay() {
        Test.startTest();
        ShowrunnerEvents.dailyReview(Datetime.now());
        Test.stopTest();
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Daily review' AND Agent__c = 'Strategist']);
        ShowrunnerEvents.dailyReview(Datetime.now());  // already done today: nothing queued
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Daily review']);
    }

    @IsTest
    static void undecidedReelsAreNudgedThenPosted() {
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Anime_Content__c c = new Anime_Content__c(Name = 'U', External_Id__c = 'LL-U', Format__c = 'Fact', Status__c = 'Rendered',
            Approval_Status__c = 'Pending', Hold_Reason__c = 'QA issues: edit quality 6/10', Slot__c = 'Night',
            Scheduled_For__c = Datetime.now().addHours(1));
        insert c;
        Test.setCreatedDate(c.Id, Datetime.now().addHours(-2));
        Datetime later = Datetime.now().addHours(2);  // LastModifiedDate is "now", so judge from 2 h later
        ReelScheduler.nudgeUndecidedReels(later);
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Reel__c = 'LL-U' AND Action__c = 'Nudge']);
        Test.startTest();
        ReelScheduler.nudgeUndecidedReels(later);
        Test.stopTest();
        Assert.areEqual('Approved', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :c.Id].Approval_Status__c);
    }
    @IsTest
    static void anUndecidedBankReelGoesBackInTheBankNotOut() {
        Anime_Content__c c = new Anime_Content__c(Name = 'UB', External_Id__c = 'LL-UB', Format__c = 'Fact', Status__c = 'Rendered',
            Approval_Status__c = 'Pending', Hold_Reason__c = 'Quality score 7.1 is below the bar of 8', Slot__c = ReelQueue.SLOT);
        insert c;
        Datetime later = Datetime.now().addHours(2);
        ReelScheduler.nudgeUndecidedReels(later);
        ReelScheduler.nudgeUndecidedReels(later);
        Anime_Content__c after = [SELECT Approval_Status__c, Hold_Reason__c FROM Anime_Content__c WHERE Id = :c.Id];
        Assert.areEqual('Pending', after.Approval_Status__c, 'only a slot posts a bank Reel');
        Assert.isNull(after.Hold_Reason__c, 'kept in the bank as ready');
    }

    @IsTest
    static void agentsChooseWhoTheyStudy() {
        InstaAgentTestUtil.settings(true, true);
        Assert.areEqual('Refused: "not a handle!" is not a handle (letters, numbers, dot, underscore, dash).',
            Playbook.change('watchlist', '["not a handle!"]', 'they post our kind of Reel', 'Strategist'));
        Assert.isTrue(Playbook.change('watchlist', '["@AnimeRecaps","crunchyroll"]',
            'AnimeRecaps outgrew its own normal 6x on hidden-detail Reels', 'Strategist').startsWith('Changed'));
        Assert.areEqual(2, ((List<Object>) Playbook.getAll().get('watchlist')).size());
        Assert.isTrue(Playbook.change('youtube_watchlist', '["@animetheoryvault","b","c","d","e","f","g","h","i","j","k"]',
            'too many', 'Strategist').contains('at most 10'));
    }

}
