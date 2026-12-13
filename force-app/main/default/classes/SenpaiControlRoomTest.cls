@IsTest
private class SenpaiControlRoomTest {
    static String loggedIn() {
        InstaAgentTestUtil.settings(true, true);
        SenpaiControlRoom.setPassword('admin');
        return (String) SenpaiControlRoom.login('admin', 'admin').get('token');
    }

    @IsTest
    static void theRightPasswordGivesASession() {
        String token = loggedIn();
        Assert.isTrue(SenpaiControlRoom.isAdmin(token));
        Assert.isTrue((Boolean) SenpaiControlRoom.state(token).get('admin'));
        Assert.isFalse((Boolean) SenpaiControlRoom.state(null).get('admin'));
        String stored = JSON.serialize(InstaAgent_Settings__c.getOrgDefaults());
        Assert.isFalse(stored.contains('"admin"'), 'the password is never stored in clear');
    }

    @IsTest
    static void aWrongPasswordIsRefusedAndCounted() {
        loggedIn();
        try {
            SenpaiControlRoom.login('admin', 'nope');
            Assert.fail('should refuse');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('Wrong'), e.getMessage());
        }
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'HQ login failed']);
    }

    @IsTest
    static void tooManyWrongTriesLockTheDoor() {
        loggedIn();
        for (Integer i = 0; i < SenpaiControlRoom.MAX_FAILS; i++) {
            ShowrunnerSupport.log('Owner', 'HQ login failed', null, 'x', false, 'warning');
        }
        try {
            SenpaiControlRoom.login('admin', 'admin');
            Assert.fail('should lock');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('Too many'), e.getMessage());
        }
    }

    @IsTest
    static void forgedOrExpiredTokensCannotChangeAnything() {
        loggedIn();
        Assert.isFalse(SenpaiControlRoom.isAdmin('123.abc'));
        Assert.isFalse(SenpaiControlRoom.isAdmin('garbage'));
        String key = InstaAgent_Settings__c.getOrgDefaults().Admin_Session_Key__c;
        Assert.isFalse(SenpaiControlRoom.isAdmin(SenpaiControlRoom.sign(key, Datetime.now().addMinutes(-1).getTime())));
        try {
            SenpaiControlRoom.setSwitch('123.abc', 'instagram', false);
            Assert.fail('should refuse');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('log in'), e.getMessage());
        }
        Assert.isTrue(InstaAgent_Settings__c.getOrgDefaults().Post_Instagram__c);
    }

    @IsTest
    static void theOwnerSetsTheBankSize() {
        String token = loggedIn();
        Map<String, Object> s = SenpaiControlRoom.setBankSize(token, 4);
        Assert.areEqual(4, ((Map<String, Object>) s.get('bank')).get('target'));
        Assert.areEqual(4, ReelQueue.target());
        try {
            SenpaiControlRoom.setBankSize(token, 0);
            Assert.fail('0 is refused');
        } catch (AuraHandledException e) {
            Assert.areEqual(4, ReelQueue.target());
        }
    }

    @IsTest
    static void switchesTurnPlatformsOffAndOn() {
        String token = loggedIn();
        Map<String, Object> s = SenpaiControlRoom.setSwitch(token, 'instagram', false);
        Assert.isFalse((Boolean) ((Map<String, Object>) s.get('switches')).get('instagram'));
        Assert.isFalse(InstaAgent_Settings__c.getOrgDefaults().Post_Instagram__c);
        Assert.isTrue(String.valueOf(((Map<String, Object>) s.get('verdict')).get('text')).contains('Not posting to Instagram'));
        SenpaiControlRoom.setAllPosting(token, false);
        InstaAgentConfig.cached = null;
        Assert.isFalse(ReelQueue.postingOn());
        Assert.isNull(ReelQueue.serveSlots(Datetime.now()));
        SenpaiControlRoom.setAllPosting(token, true);
        InstaAgentConfig.cached = null;
        Assert.isTrue(ReelQueue.postingOn());
        Map<String, Object> policy = InstaAgentConfig.postingPolicy();
        Assert.isTrue((Boolean) policy.get('instagram') && (Boolean) policy.get('youtube') && (Boolean) policy.get('facebook'));
        try {
            SenpaiControlRoom.setSwitch(token, 'nuke', false);
            Assert.fail('unknown switch');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('Unknown'));
        }
        Assert.areEqual(3, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Owner switch']);
    }

    @IsTest
    static void stoppingEverythingSaysSo() {
        String token = loggedIn();
        Map<String, Object> s = SenpaiControlRoom.setSwitch(token, 'automation', false);
        Assert.areEqual('stopped', ((Map<String, Object>) s.get('verdict')).get('level'));
    }

    @IsTest
    static void changingThePasswordSignsOldSessionsOut() {
        String token = loggedIn();
        String fresh = (String) SenpaiControlRoom.changePassword(token, 'senpai-2026').get('token');
        Assert.isFalse(SenpaiControlRoom.isAdmin(token));
        Assert.isTrue(SenpaiControlRoom.isAdmin(fresh));
        try {
            SenpaiControlRoom.changePassword(fresh, 'abc');
            Assert.fail('too short');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('5 to 100'));
        }
    }

    @IsTest
    static void stateShowsTheBankSlotsAndPosts() {
        InstaAgentTestUtil.settings(true, true);
        Datetime now = Datetime.now();
        Anime_Content__c ready = ReelQueue.newReel(now, InstaAgentConfig.get());
        ready.Status__c = 'Rendered';
        ready.Topic__c = 'Itachi and the crows';
        ready.Edit_Score__c = 8.5;
        ready.Video_URL__c = 'https://example.com/v.mp4';
        Anime_Content__c building = ReelQueue.newReel(now.addSeconds(5), InstaAgentConfig.get());
        building.Status__c = 'Generating';
        Anime_Content__c posted = new Anime_Content__c(Name = 'P', External_Id__c = 'R-P', Format__c = 'Fact', Status__c = 'Published',
            Approval_Status__c = 'Approved', Slot__c = 'Evening', Scheduled_For__c = now.addHours(-2), YouTube_Video_Id__c = 'yt', YouTube_Views__c = 50);
        insert new List<Anime_Content__c>{ ready, building, posted };
        insert new Social_Post__c(Content__c = posted.Id, Status__c = 'Published', Permalink__c = 'https://instagram.com/p/x', Views__c = 300,
            Published_At__c = now.addHours(-2));
        insert new Video_Job__c(Content__c = building.Id, Job_Type__c = 'Generate', Status__c = 'Running', Stage__c = 'Drawing pictures');
        ShowrunnerSupport.log('Ops', 'Bank error', null, 'fill: boom', false, 'warning');

        Map<String, Object> s = SenpaiControlRoom.state(null);
        Map<String, Object> bank = (Map<String, Object>) s.get('bank');
        Assert.areEqual(2, ((List<Object>) bank.get('items')).size(), JSON.serialize(bank));
        Assert.areEqual(1, bank.get('ready'));
        Assert.areEqual(1, bank.get('building'));
        String text = JSON.serialize(s);
        Assert.isTrue(text.contains('Drawing pictures') && text.contains('Itachi and the crows'), text);
        Assert.isTrue(text.contains('https://instagram.com/p/x'), 'posted Reel with its link');
        Assert.isTrue(text.contains('fill: boom'), 'problems listed');
        Assert.isFalse(text.contains('Admin_Session_Key') || text.contains('Admin_Password_Hash'));
        Assert.isNotNull(s.get('verdict'));
        Assert.isNotNull(s.get('slots'));
        Assert.areEqual(1, ((List<Object>) s.get('making')).size());
        Assert.areEqual(1, ((Map<String, Object>) s.get('limit')).get('posts_last_24h'));
    }

    @IsTest
    static void theHeartbeatStampsItsTime() {
        InstaAgentTestUtil.settings(true, true);
        Map<String, Object> before = (Map<String, Object>) SenpaiControlRoom.state(null).get('heartbeat');
        Assert.areEqual(false, before.get('known'));
        ReelQueue.heartbeat(Datetime.now());
        Map<String, Object> after = (Map<String, Object>) SenpaiControlRoom.state(null).get('heartbeat');
        Assert.areEqual(1, after.get('jobs'));
        Assert.isNotNull(SenpaiControlRoom.schedule());
    }

    @IsTest
    static void verdictFlagsALateSlotAndAMissingHeartbeat() {
        Map<String, Object> v = SenpaiControlRoom.verdict(new Map<String, Object>{
            'switches' => new Map<String, Object>{ 'automation' => true, 'instagram' => true, 'youtube' => true, 'facebook' => true },
            'heartbeat' => new Map<String, Object>{ 'jobs' => 0 },
            'bank' => new Map<String, Object>{ 'ready' => 0, 'building' => 2 },
            'slots' => new List<Object>{ new Map<String, Object>{ 'state' => 'waiting', 'lateMin' => 40L, 'name' => 'Night', 'time' => '22:30' } }
        });
        Assert.areEqual('bad', v.get('level'));
        Assert.isTrue(String.valueOf(v.get('text')).contains('40 min late'));
    }

    /** The real site guest (the person on the HQ page before and after logging in) can log in and flip a switch. */
    @IsTest
    static void theSiteGuestCanLogInAndFlipASwitch() {
        List<User> guests = [SELECT Id FROM User WHERE UserType = 'Guest' AND IsActive = true
                             AND Id IN (SELECT AssigneeId FROM PermissionSetAssignment WHERE PermissionSet.Name = 'InstaAgent_Public') LIMIT 1];
        if (guests.isEmpty()) return;  // an org without the public site
        InstaAgentTestUtil.settings(true, true);
        SenpaiControlRoom.setPassword('admin');
        System.runAs(guests[0]) {
            String token = (String) SenpaiControlRoom.login('admin', 'admin').get('token');
            Map<String, Object> s = SenpaiControlRoom.setSwitch(token, 'youtube', false);
            Assert.isTrue((Boolean) s.get('admin'));
        }
        Assert.isFalse(InstaAgent_Settings__c.getOrgDefaults().Post_YouTube__c);
    }

    @IsTest
    static void postNowSendsAReadyBankReelOnTheNextBeat() {
        String token = loggedIn();
        Anime_Content__c ready = ReelQueue.newReel(Datetime.now(), InstaAgentConfig.get());
        ready.Status__c = 'Rendered';
        Anime_Content__c making = ReelQueue.newReel(Datetime.now().addSeconds(3), InstaAgentConfig.get());
        insert new List<Anime_Content__c>{ ready, making };
        try {
            SenpaiControlRoom.postNow(token, making.External_Id__c);
            Assert.fail('not ready');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('not ready'));
        }
        Map<String, Object> s = SenpaiControlRoom.postNow(token, ready.External_Id__c);
        Assert.areEqual(ready.External_Id__c, ((Map<String, Object>) s.get('switches')).get('postNow'));
        Test.getEventBus().deliver();  // the platform event posts it at once, no heartbeat needed
        Assert.isNull(ReelQueue.serveOwnerPick(Datetime.now()), 'already gone: the heartbeat finds nothing to do');
        Anime_Content__c after = [SELECT Slot__c, Approval_Status__c FROM Anime_Content__c WHERE Id = :ready.Id];
        Assert.areEqual('Manual', after.Slot__c);
        Assert.areEqual('Approved', after.Approval_Status__c);
        Assert.isNull(InstaAgent_Settings__c.getOrgDefaults().Post_Now_Reel__c, 'one tap, one post');
        Assert.areEqual(0, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Owner pick' AND Severity__c = 'warning']);
    }

    @IsTest
    static void postNowCanBeTakenBackAndRefusesWhenPostingIsOff() {
        String token = loggedIn();
        Anime_Content__c ready = ReelQueue.newReel(Datetime.now(), InstaAgentConfig.get());
        ready.Status__c = 'Rendered';
        insert ready;
        SenpaiControlRoom.postNow(token, ready.External_Id__c);
        SenpaiControlRoom.cancelPostNow(token);
        Assert.isNull(InstaAgent_Settings__c.getOrgDefaults().Post_Now_Reel__c);
        SenpaiControlRoom.setAllPosting(token, false);
        try {
            SenpaiControlRoom.postNow(token, ready.External_Id__c);
            Assert.fail('posting off');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('Posting is off'));
        }
    }

    @IsTest
    static void removeEmptiesTheBankPlaceAndARemovedReelStaysOut() {
        String token = loggedIn();
        Anime_Content__c making = ReelQueue.newReel(Datetime.now(), InstaAgentConfig.get());
        making.Status__c = 'Generating';
        insert making;
        Map<String, Object> s = SenpaiControlRoom.removeFromBank(token, making.External_Id__c);
        Assert.areEqual(0, ((List<Object>) ((Map<String, Object>) s.get('bank')).get('items')).size());
        // the GitHub job finishes afterwards and tries to bank it
        update new Anime_Content__c(Id = making.Id, Status__c = 'Rendered', Approval_Status__c = 'Pending', Hold_Reason__c = null);
        Anime_Content__c after = [SELECT Status__c, Approval_Status__c, Hold_Reason__c FROM Anime_Content__c WHERE Id = :making.Id];
        Assert.areEqual('Rejected', after.Approval_Status__c);
        Assert.areEqual(SenpaiControlRoom.REMOVED, after.Hold_Reason__c);
        Assert.areEqual('Rendered', after.Status__c);
        try {
            SenpaiControlRoom.removeFromBank(token, making.External_Id__c);
            Assert.fail('already gone');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('not in the bank'));
        }
    }

    @IsTest
    static void theSiteGuestCanRemoveAReel() {
        List<User> guests = [SELECT Id FROM User WHERE UserType = 'Guest' AND IsActive = true
                             AND Id IN (SELECT AssigneeId FROM PermissionSetAssignment WHERE PermissionSet.Name = 'InstaAgent_Public') LIMIT 1];
        if (guests.isEmpty()) return;
        String token = loggedIn();
        Anime_Content__c ready = ReelQueue.newReel(Datetime.now(), InstaAgentConfig.get());
        ready.Status__c = 'Rendered';
        insert ready;
        System.runAs(guests[0]) {
            SenpaiControlRoom.removeFromBank(token, ready.External_Id__c);
        }
        Assert.areEqual('Rejected', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :ready.Id].Approval_Status__c);
    }

    @IsTest
    static void testReelsAreListedApartFromTheBank() {
        InstaAgentTestUtil.settings(false, true);
        insert new Anime_Content__c(Name = 'T', External_Id__c = 'UNSENT-CHECK-9', Format__c = 'Letter', Status__c = 'Rendered',
            Approval_Status__c = 'Pending', Slot__c = 'Manual', Hook__c = 'I never told you.', Video_URL__c = 'https://x/v.mp4',
            Script_JSON__c = '{"from":"Luffy","to":"Shanks","voice":{"design":"A loud, bright young man."}}',
            Render_Report__c = '{"frame":"bottle/1","voice":"gemini:voice_x","visual_check":{"score":9,"problems":[{"issue":"fine"}]}}');
        List<Map<String, Object>> items = SenpaiControlRoom.tests(Datetime.now());
        Assert.areEqual(1, items.size());
        Assert.areEqual('Luffy → Shanks', items[0].get('who'));
        Assert.areEqual('A loud, bright young man.', items[0].get('voiceDesign'));
        Assert.areEqual('https://x/v.mp4', items[0].get('video'));
        Assert.isTrue(((List<Object>) SenpaiControlRoom.state(null).get('tests')).size() == 1);
    }

    @IsTest
    static void theOwnerSetsTheScheduleAndTheAgentsKeepIt() {
        String token = loggedIn();
        Map<String, Object> st = SenpaiControlRoom.setSchedule(token, new List<String>{ '21:00', '18:00', '' });
        Map<String, Object> sched = (Map<String, Object>) st.get('schedule');
        Assert.areEqual(new List<Object>{ '18:00', '21:00' }, (List<Object>) sched.get('times'));
        Assert.isTrue((Boolean) sched.get('owner'));
        InstaAgent_Settings__c s = InstaAgentConfig.get();
        Assert.areEqual(6, s.Daily_Post_Limit__c.intValue(), 'the safety limit stays 6; the times decide how many post');
        Assert.areEqual('18:00', s.Morning_Slot_IST__c);
        Assert.isNull(s.Night_Slot_IST__c);
        Assert.areEqual('off', ((Map<String, Object>) Playbook.getAll().get('slot_times')).get('Carousel'));
        Assert.isTrue(Playbook.change('slot_times', '{"Morning":"09:00"}', 'mornings test well', 'Strategist').startsWith('Refused: the owner'));
        try {
            SenpaiControlRoom.setSchedule(token, new List<String>{ '18:00', '18:30' });
            Assert.fail('90 min apart');
        } catch (AuraHandledException e) {
            Assert.areEqual('18:00', InstaAgentConfig.get().Morning_Slot_IST__c);
        }
        try {
            SenpaiControlRoom.setSchedule(null, new List<String>{ '10:00' });
            Assert.fail('admins only');
        } catch (AuraHandledException e) {
            Assert.isTrue(true);
        }
        SenpaiControlRoom.releaseSchedule(token);
        Assert.isTrue(Playbook.change('slot_times', '{"Midday":"14:00"}', 'afternoon test', 'Strategist').startsWith('Changed'));
    }

    @IsTest
    static void aTestReelIsMadeFromHqAndNeverPosts() {
        String token = loggedIn();
        Test.setMock(HttpCalloutMock.class, new InstaAgentTestUtil.GitHubMock(204));
        Test.startTest();
        SenpaiControlRoom.makeTest(token, 'One Piece', 'Luffy to Shanks');
        Test.getEventBus().deliver();   // OwnerTestReelTrigger starts the render
        Test.stopTest();
        Assert.areEqual(1, [SELECT COUNT() FROM Video_Job__c WHERE Correlation_Id__c LIKE 'TEST-%'], 'the render was dispatched');
        Anime_Content__c c = [SELECT External_Id__c, Slot__c, Dry_Run__c, Status__c, Format__c FROM Anime_Content__c WHERE External_Id__c LIKE 'TEST-%'];
        Assert.areEqual('Manual', c.Slot__c);
        Assert.isTrue(c.Dry_Run__c);
        Assert.areEqual('Letter', c.Format__c);
        try {
            SenpaiControlRoom.makeTest(token, 'Naruto', null);
            Assert.fail('one test at a time');
        } catch (AuraHandledException e) {
            Assert.isTrue(true);
        }
        try {
            SenpaiControlRoom.makeTest(null, 'Naruto', null);
            Assert.fail('admins only');
        } catch (AuraHandledException e) {
            Assert.isTrue(true);
        }
    }

    @IsTest
    static void aRemakeShowsAsBeingMade() {
        InstaAgentTestUtil.settings(false, true);
        Anime_Content__c c = new Anime_Content__c(Name = 'T', External_Id__c = 'UNSENT-CHECK-8', Format__c = 'Letter', Status__c = 'Rendered',
            Approval_Status__c = 'Pending', Slot__c = 'Manual', Video_URL__c = 'https://x/old.mp4');
        insert c;
        insert new Video_Job__c(Content__c = c.Id, Job_Type__c = 'Generate', Correlation_Id__c = 'UNSENT-CHECK-8-JOB9', Status__c = 'Running', Stage__c = 'Voicing');
        Map<String, Object> t = SenpaiControlRoom.tests(Datetime.now())[0];
        Assert.isTrue((Boolean) t.get('making'));
        Assert.areEqual('Voicing', t.get('stage'));
        Assert.isNull(t.get('video'), 'the old video is not shown while it is remade');
    }
}
