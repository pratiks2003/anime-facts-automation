@IsTest
private class PublicAdminMirrorControllerTest {
    private static final String META_TOKEN = 'EAABsbCS1iHgBAKZCZBtestTOKENvalue1234567890';
    private static final String GH_TOKEN = 'ghp_abcdefghijklmnopqrstuvwxyz0123456789';

    @TestSetup
    static void data() {
        String day = Datetime.now().format('yyyyMMdd', InstaAgentConfig.TIMEZONE_ID);
        Anime__c show = new Anime__c(Name = 'One Piece');
        insert show;
        insert new List<Anime_Knowledge__c>{
            new Anime_Knowledge__c(Name = 'f1', Knowledge_Id__c = 'PM-1', Content__c = 'x', Anime__c = show.Id, Verified__c = true),
            new Anime_Knowledge__c(Name = 'f2', Knowledge_Id__c = 'PM-2', Content__c = 'y', Anime__c = show.Id, Verified__c = true)
        };
        insert new List<Agent_Playbook__c>{
            new Agent_Playbook__c(Name = 'slot_times', Key__c = 'slot_times', Value__c = '{"Carousel":"21:30"}'),
            new Agent_Playbook__c(Name = 'audience_online_hours', Key__c = 'audience_online_hours', Value__c = '{"followers_online_by_hour":{"0":5,"9":20}}'),
            new Agent_Playbook__c(Name = 'trending_audio', Key__c = 'trending_audio', Value__c = '{"fetched_at":"2026-11-30T01:00:00Z","tracks":[{"t":1},{"t":2}]}')
        };
        String directive = '{"by":"Planner","show":"One Piece","notes":"brief mail owner@example.com","edits":{"hook":[{"fx":"zoom_punch"}]},'
            + '"style":{"transition":"whip","image_interval":1.8},"access_token":"' + META_TOKEN + '"}';
        String report = '{"visual_qa":{"edit_score":8,"direction_score":7,"issues":["blurry"]},"effects_used":["zoom_punch"],"fact_check":{"pass":true}}';
        Anime_Content__c posted = new Anime_Content__c(Name = 'P', External_Id__c = 'R-' + day + '-AM', Slot__c = 'Morning', Format__c = 'Fact',
            Status__c = 'Published', Topic__c = 'Zoro', Verdict__c = 'Winner', Performance_Index__c = 1.5, Anime__c = show.Id,
            Showrunner_Directive__c = directive, Render_Report__c = report, Caption__c = 'Caption with token=' + GH_TOKEN,
            Hashtags__c = '#anime', Music_Choice__c = 'Instagram trending audio: x', Cover_URL__c = 'https://example.org/c.jpg');
        Anime_Content__c held = new Anime_Content__c(Name = 'H', External_Id__c = 'R-' + day + '-PM', Slot__c = 'Evening', Format__c = 'Fact',
            Status__c = 'Rendered', Approval_Status__c = 'Pending', Hold_Reason__c = 'QA issues: edit quality 6/10', Dry_Run__c = false,
            Verdict__c = 'Loser', Performance_Index__c = 0.5, Anime__c = show.Id, Error_Message__c = 'Bearer abc.def.ghi failed for owner@example.com');
        Anime_Content__c young = new Anime_Content__c(Name = 'Y', External_Id__c = 'R-' + day + '-MD', Slot__c = 'Midday', Format__c = 'Quiz',
            Status__c = 'Published', Verdict__c = 'Too young', Anime__c = show.Id);
        insert new List<Anime_Content__c>{ posted, held, young };
        Social_Post__c post = new Social_Post__c(Content__c = posted.Id, Instagram_Media_Id__c = 'M1', Permalink__c = 'https://www.instagram.com/reel/a/',
            Status__c = 'Published', Published_At__c = Datetime.now().addHours(-1), Views__c = 900, Avg_Watch_Time_Ms__c = 5000,
            Metrics_Updated_At__c = Datetime.now());
        insert post;
        String log = '{"t":"2026-11-30T01:00:00Z","kind":"qa","title":"Checked","detail":"ok","score":8}\nnot json\n{"kind":"script","title":"Wrote"}';
        insert new List<Video_Job__c>{
            new Video_Job__c(Content__c = held.Id, Status__c = 'Running', Stage__c = 'Rendering', Correlation_Id__c = 'PM-1-GEN-1',
                Job_Type__c = 'Generate', Live_Log__c = log, Error_Message__c = 'client_secret=abc123'),
            new Video_Job__c(Content__c = held.Id, Status__c = 'Failed', Stage__c = 'Quality check', Correlation_Id__c = 'PM-1-GEN-0', Job_Type__c = 'Generate')
        };
        insert new List<Agent_Activity__c>{
            new Agent_Activity__c(Agent__c = 'Planner', Action__c = 'Submit Plan', Reel__c = held.External_Id__c, Details__c = 'plan for owner@example.com'),
            new Agent_Activity__c(Agent__c = 'Ops', Action__c = 'Note for owner', Details__c = 'owner item text', Needs_Owner__c = true),
            new Agent_Activity__c(Agent__c = 'Editor', Action__c = 'Feature request', Details__c = 'need a new effect'),
            new Agent_Activity__c(Agent__c = 'Strategist', Action__c = 'Daily review', Details__c = 'Showrunner: review text')
        };
        insert new Strategy_Change__c(Setting__c = 'explore_share', Old_Value__c = '0.2', New_Value__c = '0.3', Reason__c = 'test', Status__c = 'Active');
        insert new Trend_Brief__c(Name = 'b', Brief_Date__c = Date.today(), Summary__c = 'sum',
            Brief_JSON__c = '{"hot_topics":[{"topic":"Gear 5","anime":"One Piece","heat":9}],"style_signals":["fast cuts"],"our_gaps":["slow hooks"]}');
        insert new List<Comment_Reply__c>{
            new Comment_Reply__c(Social_Post__c = post.Id, Comment_Text__c = 'COMMENTER SAYS SOMETHING', Reply_Text__c = '@realuser haha thanks',
                Category__c = 'compliment', Status__c = 'Posted', Posted_At__c = Datetime.now()),
            new Comment_Reply__c(Social_Post__c = post.Id, Comment_Text__c = 'COMMENTER SPAM', Category__c = 'spam', Status__c = 'Skipped')
        };
        insert new Topic_Idea__c(Name = 'Zoro gets lost', Anime__c = 'One Piece', Status__c = 'New', Votes__c = 3, Source__c = 'Public Vote');
        insert new Performance_Review__c(Summary__c = 'ok', Period_End__c = Date.today(), Hook_Lessons__c = 'a\nb');
        insert new Style__c(Name = 'Hype', Status__c = 'Active');
        insert new Reference_Reel__c(Name = 'ref', URL__c = 'https://www.instagram.com/reel/xyz/', Status__c = 'Done', Lessons__c = 'l1');
        insert new AI_Usage__c(Name = 'k', Key__c = 'k', Day__c = Date.valueOf(Datetime.now().format('yyyy-MM-dd', InstaAgentConfig.TIMEZONE_ID)),
            Category__c = 'reels', Calls__c = 3, Failures__c = 0, Last_Error__c = 'secret last error');
    }

    static void settings() {
        InstaAgentConfig.cached = new InstaAgent_Settings__c(Automation_Enabled__c = true, Dry_Run__c = false, Two_Reels_Per_Day__c = true,
            Three_Reels_Per_Day__c = true, Morning_Slot_IST__c = '00:00', Midday_Slot_IST__c = '13:30', Evening_Slot_IST__c = '23:59',
            Night_Slot_IST__c = '03:00', Post_Limit_Enabled__c = true, Daily_Post_Limit__c = 6, Min_Post_Gap_Minutes__c = 90,
            Watchlist__c = 'animepage', GitHub_Repository__c = 'owner/repo');
    }

    @IsTest
    static void everyMethodIsReadOnlyAndSanitized() {
        settings();
        String day = Datetime.now().format('yyyyMMdd', InstaAgentConfig.TIMEZONE_ID);
        Test.startTest();
        List<Object> results = new List<Object>{
            PublicAdminMirrorController.overview(1L),
            PublicAdminMirrorController.storyReels(1L),
            PublicAdminMirrorController.reelStory(null, 1L),
            PublicAdminMirrorController.reelStory('R-' + day + '-PM', 1L),
            PublicAdminMirrorController.reelStory('R-' + day + '-AM', 1L),
            PublicAdminMirrorController.growth(1L),
            PublicAdminMirrorController.health(1L),
            PublicAdminMirrorController.settings(1L),
            PublicAdminMirrorController.queue(null, 1L),
            PublicAdminMirrorController.queue('Rendered', 1L),
            PublicAdminMirrorController.posts(1L),
            PublicAdminMirrorController.comments(1L),
            PublicAdminMirrorController.ideas(1L),
            PublicAdminMirrorController.research(1L),
            PublicAdminMirrorController.classic(1L)
        };
        Assert.areEqual(0, Limits.getDmlStatements(), 'the mirror must never write');
        Assert.areEqual(0, Limits.getDmlRows());
        Assert.areEqual(0, Limits.getCallouts(), 'the mirror must never call out');
        Assert.areEqual(0, Limits.getQueueableJobs(), 'the mirror must never start jobs');
        Assert.areEqual(0, Limits.getFutureCalls());
        Assert.areEqual(0, Limits.getEmailInvocations());
        Test.stopTest();

        String json = JSON.serialize(results);
        List<String> forbidden = new List<String>{ 'owner@example.com', META_TOKEN, GH_TOKEN, 'abc.def.ghi', 'abc123', 'COMMENTER SAYS',
            'COMMENTER SPAM', '@realuser', 'secret last error', UserInfo.getUserName(), UserInfo.getUserEmail(),
            String.valueOf(UserInfo.getUserId()), String.valueOf(UserInfo.getUserId()).left(15), String.valueOf(UserInfo.getOrganizationId()).left(15) };
        for (String secret : forbidden) {
            Assert.isFalse(json.contains(secret), 'leaked: ' + secret);
        }

        Map<String, Object> ov = (Map<String, Object>) results[0];
        Assert.areEqual(3, ((List<Object>) ov.get('reels')).size());
        Assert.areEqual(1, ((List<Object>) ov.get('inbox')).size());
        Assert.isTrue(json.contains('owner item text'), 'owner items are shown');
        Map<String, Object> ap = (Map<String, Object>) ov.get('autopilot');
        Assert.areEqual(true, ap.get('automationEnabled'));
        Assert.isNotNull(ap.get('active'), 'the held Reel counts as active');
        Assert.areEqual(5, ((List<Object>) ap.get('schedule')).size(), 'four Reel slots + carousel');

        Map<String, Object> story = (Map<String, Object>) results[3];
        Assert.areEqual(true, story.get('found'));
        Assert.areEqual(2, ((List<Object>) story.get('jobs')).size());
        Assert.isTrue(((List<Object>) story.get('events')).size() >= 4, 'agent + jobs + live log events');
        Map<String, Object> planned = (Map<String, Object>) results[4];
        Map<String, Object> plan = (Map<String, Object>) planned.get('plan');
        Assert.isFalse(plan.containsKey('access_token'), 'credential-like keys are dropped');
        Assert.isNotNull(planned.get('report'));

        Map<String, Object> growth = (Map<String, Object>) results[5];
        Map<String, Object> board = (Map<String, Object>) growth.get('scoreboard');
        Assert.areEqual(2, board.get('scored_reels'));
        Assert.areEqual(1, ((List<Object>) board.get('too_young_to_judge')).size());
        Assert.isFalse(((List<Object>) growth.get('playbook')).isEmpty());
        Assert.areEqual(1, ((List<Object>) growth.get('requests')).size());
        Assert.isNotNull(growth.get('dailyReview'));
        Assert.areEqual(1, ((List<Object>) growth.get('trends')).size());

        Map<String, Object> health = (Map<String, Object>) ((Map<String, Object>) results[6]).get('report');
        Assert.areEqual(1, health.get('failed_jobs_24h'));
        Assert.isNotNull(health.get('ai_usage_today'));

        Map<String, Object> st = (Map<String, Object>) results[7];
        Assert.areEqual('21:30', st.get('carouselSlot'));
        Assert.areEqual(6, st.get('dailyPostLimit'));

        Assert.areEqual(3, ((List<Object>) results[8]).size());
        Assert.areEqual(1, ((List<Object>) results[9]).size());
        Assert.areEqual(1, ((List<Object>) results[10]).size());
        Map<String, Object> comments = (Map<String, Object>) results[11];
        Assert.areEqual(2, ((List<Object>) comments.get('rows')).size());
        Assert.isTrue(json.contains('@fan haha thanks'), 'our reply is shown without the handle');
        Assert.areEqual(1, ((List<Object>) ((Map<String, Object>) results[12]).get('ideas')).size());
        Map<String, Object> research = (Map<String, Object>) results[13];
        Assert.areEqual(1, ((List<Object>) research.get('references')).size());
        Assert.isNotNull(research.get('brief'));
        Map<String, Object> classic = (Map<String, Object>) results[14];
        Assert.areEqual(2, ((List<Object>) classic.get('jobs')).size());
        Assert.areEqual(4, ((List<Object>) classic.get('upcoming')).size());
    }

    /** Static guarantee: every entry point is cacheable (Salesforce then refuses DML) and nothing writes, calls out or starts jobs. */
    @IsTest
    static void sourceHasNoWritePaths() {
        List<ApexClass> cls = [SELECT Body FROM ApexClass WHERE Name = 'PublicAdminMirrorController' LIMIT 1];
        Assert.areEqual(1, cls.size());
        String body = cls[0].Body;
        Assert.isTrue(body.contains('without sharing class PublicAdminMirrorController'));
        Integer entryPoints = body.countMatches('@AuraEnabled');
        Assert.isTrue(entryPoints >= 12);
        Assert.areEqual(entryPoints, body.countMatches('@AuraEnabled(cacheable=true)'), 'every entry point must be cacheable');
        Assert.areEqual(0, body.countMatches('@InvocableMethod') + body.countMatches('@RestResource') + body.countMatches('webservice '));
        String lower = body.toLowerCase();
        for (String bad : new List<String>{ 'insert ', 'update ', 'upsert ', 'delete ', 'undelete ', 'merge ', 'database.', 'enqueuejob',
                'system.schedule', 'abortjob', 'new http', 'httprequest', 'messaging.', 'eventbus', 'showrunnerevents', 'promptrunner',
                'connectapi', 'aibudget.flush', 'aibudget.record', 'comment_text__c', 'namedcredential', 'externalcredential',
                'userinfo.', 'createdby', 'lastmodifiedby', 'owner.' }) {
            Assert.isFalse(lower.contains(bad), 'forbidden in the public mirror: ' + bad);
        }
    }

    @IsTest
    static void edgeCasesAndHelpers() {
        settings();
        Map<String, Object> bad = PublicAdminMirrorController.reelStory('x\' OR Name != null', 1L);
        Assert.areEqual(false, bad.get('found'));
        Assert.areEqual(false, PublicAdminMirrorController.reelStory('R-NOPE', 1L).get('found'));
        Assert.areEqual(3, PublicAdminMirrorController.queue('Not a status', 1L).size(), 'unknown status = no filter');

        Assert.isNull(PublicAdminMirrorController.scrub(null, 10));
        Assert.areEqual('mail [hidden] now', PublicAdminMirrorController.scrub('mail a.b@c.co now', 100));
        Assert.isTrue(PublicAdminMirrorController.scrub('url?access_token=' + META_TOKEN + '&x=1', 200).contains('access_token=[hidden]'));
        Assert.isFalse(PublicAdminMirrorController.scrub('Authorization: Bearer xyz.abc', 200).contains('xyz.abc'));
        Assert.isFalse(PublicAdminMirrorController.scrub('use ' + GH_TOKEN, 200).contains(GH_TOKEN));
        Assert.isFalse(PublicAdminMirrorController.scrub('user 005000000000001AAA did it', 200).contains('005000000000001'));
        Assert.areEqual(10, PublicAdminMirrorController.scrub('x'.repeat(50), 10).length());
        Assert.areEqual('@fan hi', PublicAdminMirrorController.noHandles('@some.one hi'));
        Assert.isNull(PublicAdminMirrorController.noHandles(null));

        Map<String, Object> deep = (Map<String, Object>) PublicAdminMirrorController.trimDeep(
            JSON.deserializeUntyped('{"a":[1,"b@c.co"],"client_secret":"x","refresh_token":"y","n":{"m":true}}'), 0);
        Assert.isFalse(deep.containsKey('client_secret'));
        Assert.isFalse(deep.containsKey('refresh_token'));
        Assert.areEqual('[hidden]', ((List<Object>) deep.get('a'))[1]);

        Assert.areEqual(4, PublicAdminMirrorController.overviewStep('Published', null));
        Assert.areEqual(3, PublicAdminMirrorController.overviewStep('Approved', null));
        Assert.areEqual(2, PublicAdminMirrorController.overviewStep('Rendered', null));
        Assert.areEqual(1, PublicAdminMirrorController.overviewStep('Generating', null));
        Assert.areEqual(0, PublicAdminMirrorController.overviewStep('Queued', null));
        List<Map<String, Object>> none = new List<Map<String, Object>>();
        Assert.areEqual(6, PublicAdminMirrorController.storyStep('Published', null, none));
        Assert.areEqual(5, PublicAdminMirrorController.storyStep('Approved', null, none));
        Assert.areEqual(4, PublicAdminMirrorController.storyStep('Rendered', null, none));
        Assert.areEqual(3, PublicAdminMirrorController.storyStep('Generating', 'Quality check', none));
        Assert.areEqual(2, PublicAdminMirrorController.storyStep('Generating', 'Rendering', none));
        Assert.areEqual(1, PublicAdminMirrorController.storyStep('Generating', 'Writing script', none));
        Assert.areEqual(0, PublicAdminMirrorController.storyStep('Queued', null, none));
        Assert.areEqual(0, PublicAdminMirrorController.parseLiveLog(null).size());
    }
}
