@IsTest
private class DataRetentionTest {
    @IsTest
    static void purgesOldKeepsRecentAndOwnerItems() {
        InstaAgentTestUtil.settings(true, true);
        Datetime old = Datetime.now().addDays(-200);
        Anime_Content__c oldReel = new Anime_Content__c(Name = 'old', External_Id__c = 'DR-1', Format__c = 'Fact', Status__c = 'Published');
        Anime_Content__c newReel = new Anime_Content__c(Name = 'new', External_Id__c = 'DR-2', Format__c = 'Fact', Status__c = 'Published');
        insert new List<Anime_Content__c>{ oldReel, newReel };
        Agent_Activity__c routine = new Agent_Activity__c(Name = 'r', Action__c = 'x', Needs_Owner__c = false);
        Agent_Activity__c ownerItem = new Agent_Activity__c(Name = 'o', Action__c = 'y', Needs_Owner__c = true);
        insert new List<Agent_Activity__c>{ routine, ownerItem };
        List<Trend_Brief__c> briefs = new List<Trend_Brief__c>();
        for (Integer i = 0; i < 16; i++) briefs.add(new Trend_Brief__c(Name = 'b' + i, Brief_Date__c = Date.today(), Summary__c = 's'));
        insert briefs;
        insert new AI_Usage__c(Name = 'u', Key__c = '2026-01-01|reels', Day__c = Date.today().addDays(-90), Category__c = 'reels', Calls__c = 1);
        Test.setCreatedDate(oldReel.Id, old);
        Test.setCreatedDate(routine.Id, old);
        Test.setCreatedDate(ownerItem.Id, old);
        Test.startTest();
        Map<String, Integer> d = DataRetention.run(Datetime.now());
        DataRetention.schedule();
        Test.stopTest();
        Assert.areEqual(1, d.get('reels'));
        Assert.areEqual(1, [SELECT COUNT() FROM Anime_Content__c]);
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Id = :ownerItem.Id], 'unresolved owner items are kept');
        Assert.areEqual(0, [SELECT COUNT() FROM Agent_Activity__c WHERE Id = :routine.Id]);
        Assert.areEqual(14, [SELECT COUNT() FROM Trend_Brief__c]);
        Assert.areEqual(1, d.get('ai_usage'));
        Assert.isTrue(DataRetention.storage().containsKey('max_mb') || DataRetention.storage().containsKey('error'));
        Assert.areEqual(1, [SELECT COUNT() FROM CronTrigger WHERE CronJobDetail.Name = :DataRetention.JOB_NAME]);
    }

    @IsTest
    static void theCapHoldsWhateverTheAgentsDo() {
        // fan ideas were growing 44 a day and almost never used: age alone never deleted them
        List<Topic_Idea__c> ideas = new List<Topic_Idea__c>();
        Integer keep = DataRetention.KEEP.get('Topic_Idea__c');
        for (Integer i = 0; i < keep + 25; i++) {
            ideas.add(new Topic_Idea__c(Name = 'idea ' + i, Status__c = 'New', Source__c = 'Comments', Votes__c = 0));
        }
        insert ideas;
        Test.startTest();
        Map<String, Integer> d = DataRetention.run(Datetime.now());
        Test.stopTest();
        Assert.areEqual(25, d.get('capped_topic_idea'), String.valueOf(d));
        Assert.areEqual(keep, [SELECT COUNT() FROM Topic_Idea__c], 'the cap bounds the object no matter the age');
    }

    @IsTest
    static void theCapNeverTakesAnOwnerItem() {
        List<Agent_Activity__c> notes = new List<Agent_Activity__c>();
        Integer keep = DataRetention.KEEP.get('Agent_Activity__c');
        for (Integer i = 0; i < keep + 10; i++) {
            notes.add(new Agent_Activity__c(Name = 'n' + i, Action__c = 'x', Needs_Owner__c = false));
        }
        notes.add(new Agent_Activity__c(Name = 'needs you', Action__c = 'Blocked', Needs_Owner__c = true));
        insert notes;
        Test.startTest();
        DataRetention.run(Datetime.now());
        Test.stopTest();
        // its own item only: above 70% storage the cleanup also files a real "Storage warning" for the owner
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Needs_Owner__c = true AND Resolved__c = false
                            AND Name = 'needs you'],
            'an unresolved owner item survives the cap');
    }

    @IsTest
    static void workStillWaitingIsNeverDeleted() {
        Datetime old = Datetime.now().addDays(-200);
        Agent_Activity__c checkIn = new Agent_Activity__c(Name = 'c', Action__c = 'Check-in', Resolved__c = false);
        Agent_Activity__c experiment = new Agent_Activity__c(Name = 'e', Action__c = 'Experiment ready', Resolved__c = false);
        Agent_Activity__c craft = new Agent_Activity__c(Name = 'p', Action__c = 'Craft problem', Resolved__c = false);
        Agent_Activity__c done = new Agent_Activity__c(Name = 'd', Action__c = 'Craft problem', Resolved__c = true);
        insert new List<Agent_Activity__c>{ checkIn, experiment, craft, done };
        for (Agent_Activity__c a : new List<Agent_Activity__c>{ checkIn, experiment, craft, done }) {
            Test.setCreatedDate(a.Id, old);
        }
        // and enough routine notes to push the cap, so both rules are exercised at once
        List<Agent_Activity__c> noise = new List<Agent_Activity__c>();
        for (Integer i = 0; i < DataRetention.KEEP.get('Agent_Activity__c') + 20; i++) {
            noise.add(new Agent_Activity__c(Name = 'n' + i, Action__c = 'routine', Resolved__c = true));
        }
        insert noise;
        Test.startTest();
        DataRetention.run(Datetime.now());
        Test.stopTest();
        Assert.areEqual(3, [SELECT COUNT() FROM Agent_Activity__c WHERE Id IN (:checkIn.Id, :experiment.Id, :craft.Id)],
            'a booked check-in, an experiment to judge and an unfixed craft problem all survive');
        Assert.areEqual(0, [SELECT COUNT() FROM Agent_Activity__c WHERE Id = :done.Id],
            'the same note, once resolved, is history and goes');
    }

    @IsTest
    static void theScoreboardKeepsItsThirtyDays() {
        // the whole channel learns from 30 days of Reels and posts: the caps must not cut into that window
        Assert.isTrue(DataRetention.KEEP.get('Anime_Content__c') >= 30 * Playbook.MAX_POSTS_PER_DAY,
            'Reels: ' + DataRetention.KEEP.get('Anime_Content__c'));
        Assert.isTrue(DataRetention.KEEP.get('Social_Post__c') >= 30 * Playbook.MAX_POSTS_PER_DAY,
            'posts: ' + DataRetention.KEEP.get('Social_Post__c'));
    }

    @IsTest
    static void theHourlyGuardOnlyActsWhenTheOrgIsNearlyFull() {
        Test.startTest();
        // a healthy org (this one, in a test context) is nowhere near 85%, so the guard must do nothing
        Assert.isFalse(DataRetention.cleanIfUrgent(Datetime.now()), 'no cleanup until it is urgent');
        Test.stopTest();
        Assert.areEqual(0, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Data cleanup']);
    }

    @IsTest
    static void aCapOnSomethingBrokenDoesNotStopTheCleanup() {
        Test.startTest();
        Assert.areEqual(0, DataRetention.cap('Not_An_Object__c', 5, null));
        Test.stopTest();
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Data cleanup'], 'and it says so');
    }

    @IsTest
    static void notesGoOnlyAfterGitHubSavedThem() {
        InstaAgentTestUtil.settings(true, true);
        Integer keep = DataRetention.LESSONS_KEEP;
        List<Agent_Lesson__c> notes = new List<Agent_Lesson__c>();
        for (Integer i = 0; i < keep + 10; i++) notes.add(new Agent_Lesson__c(Name = 'n' + i, Lesson__c = 'lesson ' + i, Active__c = true));
        insert notes;
        for (Integer i = 0; i < 10; i++) Test.setCreatedDate(notes[i].Id, Datetime.now().addDays(-40));
        Agent_Lesson__c retired = new Agent_Lesson__c(Name = 'r', Lesson__c = 'old idea', Active__c = false);
        insert retired;
        Test.setCreatedDate(retired.Id, Datetime.now().addDays(-40));

        Assert.areEqual(0, DataRetention.trimNotes(), 'nothing saved in the repo yet: nothing deleted');
        Assert.areEqual('refused: a time in the future', NotesArchivedResource.mark(Datetime.now().addDays(1).formatGmt('yyyy-MM-dd\'T\'HH:mm:ss\'Z\'')));
        NotesArchivedResource.mark(Datetime.now().addDays(-30).formatGmt('yyyy-MM-dd\'T\'HH:mm:ss\'Z\''));
        Map<String, Integer> d = DataRetention.run(Datetime.now());
        Assert.areEqual(10, d.get('archived_notes'), 'the old, saved notes past the cap go');
        Assert.areEqual(1, d.get('retired_notes'));
        Assert.areEqual(keep, [SELECT COUNT() FROM Agent_Lesson__c]);
    }

    @IsTest
    static void judgedStrategyChangesAgeOut() {
        Strategy_Change__c judged = new Strategy_Change__c(Name = 'j', Status__c = 'Kept');
        Strategy_Change__c live = new Strategy_Change__c(Name = 'a', Status__c = 'Active');
        insert new List<Strategy_Change__c>{ judged, live };
        Test.setCreatedDate(judged.Id, Datetime.now().addDays(-90));
        Test.setCreatedDate(live.Id, Datetime.now().addDays(-90));
        Map<String, Integer> d = DataRetention.run(Datetime.now());
        Assert.areEqual(1, d.get('strategy_changes'));
        Assert.areEqual(1, [SELECT COUNT() FROM Strategy_Change__c WHERE Id = :live.Id], 'an active change is still work');
    }
}
