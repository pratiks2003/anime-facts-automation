@IsTest
private class ShowrunnerToolsTest {
    @TestSetup
    static void data() {
        InstaAgentTestUtil.settings(true, true);
    }

    @IsTest
    static void knowledgeGoesToTheRightLibrary() {
        ShowrunnerAddKnowledge.Request q = new ShowrunnerAddKnowledge.Request();
        q.library = 'craft'; q.topic = 'YouTube Titles'; q.note = 'Questions in titles beat statements for theory Shorts.';
        q.evidence = '3 of 4 Shorts'; q.agent = 'Strategist';
        Assert.isTrue(ShowrunnerAddKnowledge.run(new List<ShowrunnerAddKnowledge.Request>{ q })[0].outcome.startsWith('Saved to Senpai_Craft/youtube-titles'));
        Assert.isTrue(ShowrunnerAddKnowledge.run(new List<ShowrunnerAddKnowledge.Request>{ q })[0].outcome.startsWith('Already'));
        q.library = 'nonsense';
        Assert.isTrue(ShowrunnerAddKnowledge.run(new List<ShowrunnerAddKnowledge.Request>{ q })[0].outcome.startsWith('Not saved'));
        Agent_Lesson__c l = [SELECT Library__c, Topic__c, Lesson__c, Area__c FROM Agent_Lesson__c];
        Assert.areEqual('Senpai_Craft', l.Library__c);
        Assert.areEqual('[]', ShowrunnerLessons.run(new List<ShowrunnerLessons.Request>{ new ShowrunnerLessons.Request() })[0].lessonsJson);  // library notes live in Data 360, not the lesson list
        Assert.isTrue(l.Lesson__c.contains('Evidence: 3 of 4'));
    }

    @IsTest
    static void journalWritesAndReads() {
        ShowrunnerJournal.Request w = new ShowrunnerJournal.Request();
        w.kind = 'prediction'; w.entry = 'Zoro Short gets 2k views on YouTube'; w.agent = 'Planner'; w.reelId = 'R-1';
        ShowrunnerJournal.run(new List<ShowrunnerJournal.Request>{ w });
        w.kind = 'weird'; w.entry = 'second';
        ShowrunnerJournal.run(new List<ShowrunnerJournal.Request>{ w });
        ShowrunnerJournal.Request r = new ShowrunnerJournal.Request();
        r.mode = 'read';
        String out = ShowrunnerJournal.run(new List<ShowrunnerJournal.Request>{ r })[0].journal;
        Assert.isTrue(out.contains('"total":2') && out.contains('"kind":"thought"') && out.indexOf('second') < out.indexOf('Zoro'), out);
        w.entry = 'x'.repeat(1500);
        for (Integer i = 0; i < 25; i++) ShowrunnerJournal.write('Planner', 'thought', w.entry, null);
        Assert.isTrue([SELECT Value__c FROM Agent_Playbook__c WHERE Key__c = 'journal'].Value__c.length() <= ShowrunnerJournal.MAX_CHARS);
    }

    @IsTest
    static void checkInsFireWhenDue() {
        ShowrunnerCheckIn.Request q = new ShowrunnerCheckIn.Request();
        q.agent = 'Insights'; q.hours = 2; q.reason = 'check retention'; q.reelId = 'R-9';
        Assert.isTrue(ShowrunnerCheckIn.run(new List<ShowrunnerCheckIn.Request>{ q })[0].outcome.startsWith('Booked'));
        Assert.areEqual(1, ShowrunnerCheckIn.upcoming().size());
        Test.startTest();
        Assert.areEqual(0, ShowrunnerCheckIn.fireDue(Datetime.now()));
        Assert.areEqual(1, ShowrunnerCheckIn.fireDue(Datetime.now().addHours(3)));
        Test.stopTest();
        Assert.areEqual(0, ShowrunnerCheckIn.upcoming().size());
        Assert.isTrue(ShowrunnerCheckIn.book('Planner', 1, '', null).startsWith('Not booked'));
    }

    @IsTest
    static void jobsStartWithABurstGuard() {
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Test.startTest();
        Assert.isTrue(ShowrunnerRunJob.start('nope', 'x', null, 'Strategist', Datetime.now()).startsWith('Unknown job'));
        Assert.isTrue(ShowrunnerRunJob.start('metrics', 'fresh numbers', null, 'Strategist', Datetime.now()).startsWith('Started'));
        Assert.isTrue(ShowrunnerRunJob.start('research', 'trends', null, 'Strategist', Datetime.now()).startsWith('Not started'));
        Assert.isTrue(ShowrunnerRunJob.start('fact topup', 'more facts', null, 'Strategist', Datetime.now()).startsWith('Started'));
        Assert.isTrue(ShowrunnerRunJob.start('analyze_reel', 'pacing', 'https://example.com/x', 'Editor', Datetime.now()).startsWith('Not started'));
        Assert.isTrue(ShowrunnerRunJob.start('analyze_reel', 'pacing', 'https://www.youtube.com/shorts/abc123', 'Editor', Datetime.now()).startsWith('Started'));
        Test.stopTest();
        Assert.areEqual(1, [SELECT COUNT() FROM Reference_Reel__c]);
        Assert.areEqual(3, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c LIKE 'Job started: %']);
    }

    @IsTest
    static void planCarriesYouTubeMetadataAndBooksAPostMortem() {
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        insert new Anime_Content__c(Name = 'R5', External_Id__c = 'SR-5', Format__c = 'Quiz', Status__c = 'Queued', Approval_Status__c = 'Pending',
            Scheduled_For__c = Datetime.now().addHours(3));
        ShowrunnerSubmitPlan.Request q = new ShowrunnerSubmitPlan.Request();
        q.reelId = 'SR-5'; q.show = 'One Piece'; q.topic = 'Zoro map'; q.format = 'Backstory'; q.brief = 'b';
        q.prediction = '1500 IG / 3000 YT'; q.youtubeTitle = 'Why Zoro is always lost'; q.youtubeDescription = 'Zoro has no map.'; q.youtubeTags = 'zoro, one piece';
        Test.startTest();
        String out = ShowrunnerSubmitPlan.run(new List<ShowrunnerSubmitPlan.Request>{ q })[0].outcome;
        Test.stopTest();
        Assert.isTrue(out.contains('Booked'), out);
        String d = [SELECT Showrunner_Directive__c FROM Anime_Content__c WHERE External_Id__c = 'SR-5'].Showrunner_Directive__c;
        Assert.isTrue(d.contains('"title":"Why Zoro is always lost"') && d.contains('"tags":["zoro","one piece"]') && d.contains('1500 IG'), d);
        Agent_Activity__c a = [SELECT Agent__c, Reel__c, Details__c FROM Agent_Activity__c WHERE Action__c = 'Check-in'];
        Map<String, Object> look = ShowrunnerRecentReels.look('{"style":{"voice_gender":"male"},"edits":{"hook":[{"fx":"impact_text","text":"X"}],"twist":["freeze"]},'
            + '"hooks":{"text":"EVEN FANS MISSED THIS"},"youtube":{"title":"Zoro lost"}}');
        Assert.areEqual('Zoro lost', look.get('youtube_title'));
        Assert.isTrue(JSON.serialize(look).contains('impact_text') && JSON.serialize(look).contains('freeze') && JSON.serialize(look).contains('male'));
        Assert.isNull(ShowrunnerRecentReels.look(null));
        Assert.areEqual('Planner', a.Agent__c);
        Assert.isTrue(a.Details__c.contains('Post-mortem for SR-5'));
    }
    @IsTest
    static void theTeamCanGrowItsOwnAudioShelf() {
        InstaAgentTestUtil.settings(true, true);
        String out = ShowrunnerRunJob.start('refresh_audio', 'Backstory Reels all use the same two sad piano tracks',
            null, 'Editor', Datetime.now(), 'moods=emotional search=lofi sad guitar');
        Assert.isTrue(out.startsWith('Started: refresh_audio'), out);
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c LIKE '%refresh_audio%']);
        Assert.isTrue(ShowrunnerRunJob.start('not_a_job', 'why', null, 'Ops', Datetime.now()).startsWith('Unknown job'));
    }

}
