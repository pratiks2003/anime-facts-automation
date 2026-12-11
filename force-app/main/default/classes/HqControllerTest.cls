@IsTest
private class HqControllerTest {
    @IsTest
    static void dashboardHasEverySection() {
        InstaAgentTestUtil.settings(true, true);
        insert new Anime_Content__c(Name = 'R1', External_Id__c = 'HQ-1', Format__c = 'Fact', Status__c = 'Published',
            Approval_Status__c = 'Approved', YouTube_Video_Id__c = 'yt1', YouTube_Views__c = 900);
        ShowrunnerJournal.write('Planner', 'plan', 'Zoro Short, mail me at a@b.com', 'HQ-1');
        ShowrunnerCheckIn.book('Planner', 5, 'check it', 'HQ-1');
        ShowrunnerSupport.log('Planner', 'Handled event', 'HQ-1', 'EVENT plan_due ...\n\nShowrunner: Planned a Zoro Short.', false, 'info');
        ShowrunnerSupport.log('Planner', 'Submit Plan', 'HQ-1', '{"show":"One Piece","format":"Fact","topic":"Zoro","prediction":"2k","youtube":{"title":"Zoro lost"}}', false, 'info');
        insert new Agent_Playbook__c(Name = 'audience_hours', Key__c = 'audience_hours',
            Value__c = '{"instagram":{"settled":{"peak_hours_ist":["21"]}},"state":{"snapshots":{}}}');
        insert new Agent_Playbook__c(Name = 'open_prs', Key__c = 'open_prs',
            Value__c = '{"open":[{"number":2,"title":"Copilot fix: replies","url":"https://github.com/o/r/pull/2","salesforce":true}]}');
        Anime_Content__c reel = [SELECT Id FROM Anime_Content__c WHERE External_Id__c = 'HQ-1'];
        insert new Video_Job__c(Content__c = reel.Id, Job_Type__c = 'Generate', Status__c = 'Failed', Error_Message__c = 'render crashed');
        Map<String, Object> d = HqController.dashboard(1);
        List<Map<String, Object>> fails = (List<Map<String, Object>>) d.get('failures');
        Assert.areEqual(1, fails.size());
        Assert.areEqual('HQ-1', fails[0].get('reel'));
        String hours = JSON.serialize(d.get('audienceHours'));
        Assert.isTrue(hours.contains('"21"') && !hours.contains('snapshots'), hours);
        Assert.isFalse(JSON.serialize(Playbook.data()).contains('snapshots'));
        for (String k : new List<String>{ 'overview', 'growth', 'health', 'journal', 'checkins', 'activity', 'youtube' }) Assert.isTrue(d.containsKey(k), k);
        String journal = JSON.serialize(d.get('journal'));
        Assert.isTrue(journal.contains('Zoro') && !journal.contains('a@b.com'), journal);
        Assert.areEqual(1, ((List<Object>) d.get('checkins')).size());
        String act = JSON.serialize(d.get('activity'));
        Assert.isTrue(act.contains('Planned a Zoro Short.') && act.contains('Prediction: 2k') && act.contains('YouTube title: Zoro lost'), act);
        Assert.isTrue(JSON.serialize(d.get('youtube')).contains('"views":900'));
        Assert.isTrue(JSON.serialize(d.get('prs')).contains('pull/2'), JSON.serialize(d.get('prs')));
        Assert.isTrue(d.containsKey('season'));
    }

    @IsTest
    static void seasonShareCountsCurrentBridgeAndOlder() {
        InstaAgentTestUtil.settings(true, true);
        List<Anime_Content__c> reels = new List<Anime_Content__c>{
            new Anime_Content__c(Name = 'a', External_Id__c = 'S-1', Format__c = 'Episode Breakdown', Status__c = 'Published'),
            new Anime_Content__c(Name = 'b', External_Id__c = 'S-2', Format__c = 'Anime vs Manga', Status__c = 'Published'),
            new Anime_Content__c(Name = 'c', External_Id__c = 'S-3', Format__c = 'It Escalated', Status__c = 'Published',
                Script_JSON__c = '{"title": "x", "episode": {"show": "Overgeared", "number": 11}, "fresh_until_utc": "2026-12-12 14:00:00"}'),
            new Anime_Content__c(Name = 'd', External_Id__c = 'S-4', Format__c = 'Loved X? Watch This', Status__c = 'Published'),
            new Anime_Content__c(Name = 'e', External_Id__c = 'S-5', Format__c = 'Backstory', Status__c = 'Published'),
            new Anime_Content__c(Name = 'f', External_Id__c = 'S-6', Format__c = 'Character Study', Status__c = 'Rendered',
                Script_JSON__c = '{"title": "no episode here"}'),
            new Anime_Content__c(Name = 'g', External_Id__c = 'S-7', Format__c = 'Fact', Status__c = 'Failed'),
            new Anime_Content__c(Name = 'h', External_Id__c = 'R-TEST-1', Format__c = 'Fact', Status__c = 'Rendered'),
            new Anime_Content__c(Name = 'i', External_Id__c = 'S-8', Format__c = 'Fact', Status__c = 'Published', Slot__c = 'Carousel')
        };
        insert reels;
        List<Social_Post__c> posts = new List<Social_Post__c>();
        for (Integer i = 0; i < 5; i++) {  // S-1..S-5 posted (S-1 twice: Instagram and YouTube count once)
            posts.add(new Social_Post__c(Content__c = reels[i].Id, Status__c = 'Published', Platform__c = 'Instagram',
                Instagram_Media_Id__c = 'm' + i, Published_At__c = Datetime.now().addHours(-i - 1)));
        }
        posts.add(new Social_Post__c(Content__c = reels[0].Id, Status__c = 'Published', Published_At__c = Datetime.now().addHours(-1)));
        posts.add(new Social_Post__c(Content__c = reels[8].Id, Status__c = 'Published', Platform__c = 'Instagram',
            Instagram_Media_Id__c = 'car', Published_At__c = Datetime.now().addHours(-2)));
        insert posts;

        Map<String, Object> s = HqController.seasonShare(Datetime.now());
        Map<String, Object> posted = (Map<String, Object>) s.get('posted');
        Assert.areEqual(5, posted.get('total'), JSON.serialize(s));
        Assert.areEqual(3, posted.get('current'), 'two episode formats and one invented format told from an episode');
        Assert.areEqual(1, posted.get('bridge'));
        Assert.areEqual(1, posted.get('older'));
        Assert.areEqual(60L, posted.get('pct'));
        Map<String, Object> made = (Map<String, Object>) s.get('made');
        Assert.areEqual(6, made.get('total'), 'failed, test and carousel Reels are left out: ' + JSON.serialize(made));
        Assert.areEqual(2, made.get('older'));
        Assert.areEqual(5, ((List<Object>) s.get('recent')).size());
        Assert.areEqual('bridge', HqController.seasonKind('Loved X? Watch This', false));
        Assert.isTrue(JSON.serialize(SenpaiControlRoom.state(null).get('season')).contains('"pct":60'));
    }
}
