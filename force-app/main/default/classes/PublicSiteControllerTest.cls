@IsTest
private class PublicSiteControllerTest {
    class Mock implements HttpCalloutMock {
        public HttpResponse respond(HttpRequest req) {
            HttpResponse res = new HttpResponse();
            res.setStatusCode(200);
            String url = req.getEndpoint();
            if (url.contains('anilist')) {
                Long t = Datetime.now().getTime() / 1000 + 3600;
                res.setBody('{"data":{"Page":{"airingSchedules":[' +
                    '{"episode":10,"airingAt":' + t + ',"media":{"id":1,"isAdult":false,"popularity":900,"averageScore":86,"siteUrl":"u","title":{"english":"JoJo"},"coverImage":{"large":"https://s4.anilist.co/a.jpg"}}},' +
                    '{"episode":11,"airingAt":' + (t + 600000) + ',"media":{"id":1,"isAdult":false,"popularity":900,"title":{"english":"JoJo"},"coverImage":{"large":"x"}}},' +
                    '{"episode":3,"airingAt":' + t + ',"media":{"id":2,"isAdult":true,"popularity":5,"title":{"english":"Nope"},"coverImage":{"large":"x"}}}]}}}');
            } else if (url.endsWith('anime_metadata.json')) {
                res.setBody('{"anime":[{"name":"One Piece","knowledge_file":"one_piece.jsonl"},{"name":"Empty","knowledge_file":"missing.jsonl"}]}');
            } else if (url.endsWith('one_piece.jsonl')) {
                res.setBody('{"id":"OP-1","anime":"One Piece","title":"Rubber","content":"Luffy is rubber.","verified":true,"spoiler_level":"none","canon_status":"canon","source_url":"s","category":"ability"}\n' +
                    '{"id":"OP-2","anime":"One Piece","title":"Secret","content":"Big spoiler.","verified":true,"spoiler_level":"high","canon_status":"canon","source_url":"s"}\n' +
                    '{"id":"OP-3","anime":"One Piece","title":"Unverified","content":"Maybe.","verified":false,"spoiler_level":"none","canon_status":"canon","source_url":"s"}\n');
            } else {
                res.setStatusCode(404);
            }
            return res;
        }
    }

    @IsTest
    static void weeklyDropsDedupesAndHidesAdult() {
        Test.setMock(HttpCalloutMock.class, new Mock());
        List<Map<String, Object>> drops = PublicSiteController.weeklyDrops();
        Assert.areEqual(1, drops.size());
        Assert.areEqual(10, drops[0].get('episode'));
        Assert.isTrue(((String) drops[0].get('airs')).endsWith('IST'));
    }

    @IsTest
    static void factsOnlyVerifiedLowSpoiler() {
        Test.setMock(HttpCalloutMock.class, new Mock());
        List<Map<String, Object>> facts = PublicSiteController.facts();
        Assert.areEqual(1, facts.size());
        Assert.areEqual('OP-1', facts[0].get('id'));
    }

    @IsTest
    static void reelsIdeasVotingAndSuggestions() {
        Anime_Content__c c = new Anime_Content__c(Name = 'Drops', External_Id__c = 'R-P', Format__c = 'Quiz', Status__c = 'Published');
        insert c;
        insert new Social_Post__c(Content__c = c.Id, Instagram_Media_Id__c = 'M', Permalink__c = 'https://www.instagram.com/reel/x/', Status__c = 'Published', Published_At__c = Datetime.now());
        Topic_Idea__c open = new Topic_Idea__c(Name = 'Guess the Stand', Status__c = 'New', Votes__c = 2);
        Topic_Idea__c used = new Topic_Idea__c(Name = 'Old', Status__c = 'Used');
        insert new List<Topic_Idea__c>{ open, used };

        Assert.areEqual(1, PublicSiteController.latestReels(6).size());
        Assert.areEqual(1, PublicSiteController.ideas().size());
        Assert.areEqual(3, PublicSiteController.vote(open.Id));
        for (String bad : new List<String>{ used.Id, 'not-an-id', c.Id }) {
            try {
                PublicSiteController.vote(bad);
                Assert.fail('vote should be rejected for ' + bad);
            } catch (AuraHandledException e) {
                Assert.isNotNull(e.getMessage());
            }
        }
        PublicSiteController.suggest('One Piece', '<b>Zoro</b> gets lost in every arc');
        Topic_Idea__c s = [SELECT Name, Status__c, Source__c FROM Topic_Idea__c WHERE Source__c = 'Public Vote'];
        Assert.areEqual('Suggested', s.Status__c);
        Assert.areEqual('Zoro gets lost in every arc', s.Name);
        try {
            PublicSiteController.suggest('', 'short');
            Assert.fail('too short');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('8+'));
        }
    }

    @IsTest
    static void ownerStatusIsReadOnlyAndSanitized() {
        InstaAgentConfig.cached = new InstaAgent_Settings__c(Automation_Enabled__c = true, Dry_Run__c = false, Two_Reels_Per_Day__c = true,
            Three_Reels_Per_Day__c = true, Morning_Slot_IST__c = '00:00', Midday_Slot_IST__c = '13:30', Evening_Slot_IST__c = '23:59',
            Night_Slot_IST__c = '03:00', Post_Limit_Enabled__c = true, Daily_Post_Limit__c = 6, Min_Post_Gap_Minutes__c = 90);
        insert new Agent_Playbook__c(Name = 'slot_times', Key__c = 'slot_times', Value__c = '{"Carousel":"21:30"}');
        String day = Datetime.now().format('yyyyMMdd', InstaAgentConfig.TIMEZONE_ID);
        Anime_Content__c posted = new Anime_Content__c(Name = 'P', External_Id__c = 'R-' + day + '-AM', Slot__c = 'Morning', Format__c = 'Quiz',
            Status__c = 'Published', Topic__c = 'Zoro', Verdict__c = 'Winner', Performance_Index__c = 1.5,
            Hold_Reason__c = 'Quality score 7 is below the bar of 8');
        Anime_Content__c held = new Anime_Content__c(Name = 'H', External_Id__c = 'R-' + day + '-PM', Slot__c = 'Evening', Format__c = 'Fact',
            Status__c = 'Rendered', Approval_Status__c = 'Pending', Verdict__c = 'Loser', Performance_Index__c = 0.5,
            Hold_Reason__c = 'QA issues: edit quality 6.0/10 (quality checker): secret details owner@example.com');
        insert new List<Anime_Content__c>{ posted, held };
        insert new Social_Post__c(Content__c = posted.Id, Instagram_Media_Id__c = 'M1', Permalink__c = 'https://www.instagram.com/reel/a/',
            Status__c = 'Published', Published_At__c = Datetime.now().addHours(-1), Views__c = 900, Metrics_Updated_At__c = Datetime.now());
        insert new Video_Job__c(Content__c = held.Id, Status__c = 'Running', Stage__c = 'Rendering', Correlation_Id__c = 'PS-1-GEN-1', Job_Type__c = 'Generate');
        insert new List<Agent_Activity__c>{
            new Agent_Activity__c(Agent__c = 'Planner', Action__c = 'Submit Plan', Reel__c = 'R-' + day + '-PM', Details__c = '{"show":"Bleach","format":"Fact","notes":"secret brief"}'),
            new Agent_Activity__c(Agent__c = 'Editor', Action__c = 'Approve Reel', Details__c = 'Looks good, mail a@b.co see https://x.y/z\nsecond line'),
            new Agent_Activity__c(Agent__c = 'Ops', Action__c = 'Note for owner', Details__c = 'private note', Needs_Owner__c = true),
            new Agent_Activity__c(Agent__c = 'Ops', Action__c = 'Handled event', Details__c = 'EVENT raw hold reason')
        };

        Test.startTest();
        Map<String, Object> s = PublicSiteController.ownerStatus(1L);
        Test.stopTest();

        String json = JSON.serialize(s);
        for (String secret : new List<String>{ 'owner@example.com', 'secret brief', 'private note', 'EVENT raw', 'a@b.co', 'https://x.y' }) {
            Assert.isFalse(json.contains(secret), 'leaked: ' + secret);
        }
        Map<String, Object> today = (Map<String, Object>) s.get('today');
        List<Object> slots = (List<Object>) today.get('slots');
        Assert.areEqual(5, slots.size(), 'four Reel slots + carousel');
        Map<String, String> statusByName = new Map<String, String>();
        for (Object o : slots) {
            Map<String, Object> m = (Map<String, Object>) o;
            statusByName.put((String) m.get('name'), (String) m.get('status'));
        }
        Assert.areEqual('Posted', statusByName.get('Morning'));
        Assert.areEqual('Held by quality check', statusByName.get('Evening'));
        Assert.isNotNull(today.get('nextSlotAt'));
        Assert.isTrue(json.contains('quality check: pictures'));
        Assert.isTrue(json.contains('21:30'));

        Assert.areEqual(1, ((List<Object>) s.get('recent')).size());
        Map<String, Object> decisions = (Map<String, Object>) s.get('decisions');
        Assert.areEqual(1, decisions.get('needsOwner'));
        List<Object> items = (List<Object>) decisions.get('items');
        Assert.areEqual(2, items.size());
        Map<String, Object> health = (Map<String, Object>) s.get('health');
        Assert.areEqual(1, health.get('posts24h'));
        Assert.areEqual(true, health.get('automationOn'));
        Assert.isNotNull(health.get('activeJob'));
        Map<String, Object> board = (Map<String, Object>) s.get('scoreboard');
        Assert.areEqual(2, board.get('scored'));
        Assert.areEqual('Morning', ((Map<String, Object>) ((List<Object>) board.get('bySlot'))[0]).get('name'));
    }

    @IsTest
    static void statusHelpers() {
        Assert.areEqual('posting limit', PublicSiteController.holdCategory('Posting limit: 6 posts in the last 24 h'));
        Assert.areEqual('quality check: facts', PublicSiteController.holdCategory('QA issues: fact checker flagged: x'));
        Assert.areEqual('quality check: score', PublicSiteController.holdCategory('Quality score 7.3 is below the bar of 8'));
        Assert.areEqual('quality check: sound', PublicSiteController.holdCategory('voice too quiet'));
        Assert.areEqual('skipped', PublicSiteController.holdCategory('Skipped: no decision'));
        Assert.areEqual('quality check', PublicSiteController.holdCategory('something else'));
        Assert.isNull(PublicSiteController.holdCategory(null));

        Assert.areEqual('Not made', PublicSiteController.slotState(null, true)[0]);
        Assert.areEqual('Planned', PublicSiteController.slotState(null, false)[0]);
        Assert.areEqual('Failed', PublicSiteController.slotState(new Anime_Content__c(Status__c = 'Failed'), true)[0]);
        Assert.areEqual('Making', PublicSiteController.slotState(new Anime_Content__c(Status__c = 'Generating'), false)[0]);
        Assert.areEqual('Posting', PublicSiteController.slotState(new Anime_Content__c(Status__c = 'Publishing'), false)[0]);
        Assert.areEqual('Planned', PublicSiteController.slotState(new Anime_Content__c(Status__c = 'Queued'), false)[0]);
        Assert.areEqual('Skipped', PublicSiteController.slotState(new Anime_Content__c(Status__c = 'Rendered', Approval_Status__c = 'Rejected'), true)[0]);
        Assert.areEqual('Waiting: posting limit', PublicSiteController.slotState(
            new Anime_Content__c(Status__c = 'Rendered', Approval_Status__c = 'Pending', Hold_Reason__c = 'Posting limit: 6'), false)[0]);
        Assert.areEqual('Posting', PublicSiteController.slotState(new Anime_Content__c(Status__c = 'Rendered', Approval_Status__c = 'Approved'), false)[0]);

        Assert.areEqual('Asked for a remake with new edits.', PublicSiteController.summarize('Remake Reel', '{"edits":{}}'));
        Assert.areEqual('Planned the next Reel.', PublicSiteController.summarize('Submit Plan', '{}'));
        Assert.areEqual('Updated its settings.', PublicSiteController.summarize('Changed playbook', '[1]'));
        String tidy = PublicSiteController.summarize('Health check', 'Record a0BgK000001AbCdEAF token abcdefghijklmnopqrstuvwxyz123 ok ' + 'x'.repeat(300));
        Assert.isFalse(tidy.contains('a0BgK000001AbCdEAF'));
        Assert.isFalse(tidy.contains('abcdefghijklmnopqrstuvwxyz123'));
        Assert.isTrue(tidy.length() <= 160);
    }
}
