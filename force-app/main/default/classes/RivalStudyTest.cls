@IsTest
private class RivalStudyTest {
    static void topPosts(String json) {
        insert new Agent_Playbook__c(Name = 'competitor_top_posts', Key__c = 'competitor_top_posts', Value__c = json);
    }

    @IsTest
    static void theStrongestUnstudiedRivalPostIsQueued() {
        InstaAgentTestUtil.settings(true, true);
        topPosts('{"posts":[' +
            '{"page":"a","times_normal":2.2,"views":9000,"permalink":"https://www.instagram.com/reel/AAA111/","hook":"weaker"},' +
            '{"page":"b","times_normal":6.4,"views":40000,"audio":"original_sound","permalink":"https://www.instagram.com/reel/BBB222/","hook":"the best one"},' +
            '{"page":"c","times_normal":1.1,"permalink":"https://www.instagram.com/reel/CCC333/","hook":"normal day"},' +
            '{"page":"d","times_normal":9.9,"permalink":null,"hook":"no link"}]}');

        // no startTest/stopTest: the trigger's dispatch queueable would try a real GitHub callout
        String url = RivalStudy.run(Datetime.now());

        Assert.areEqual('https://www.instagram.com/reel/BBB222/', url, 'the biggest breakout with a link wins');
        Reference_Reel__c r = [SELECT URL__c, Status__c, Notes__c FROM Reference_Reel__c];
        Assert.areEqual('Queued', r.Status__c, 'queued for GitHub to measure');
        Assert.isTrue(r.Notes__c.contains('6.4x its own normal') && r.Notes__c.contains('original_sound'), r.Notes__c);
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Studying a rival']);
    }

    @IsTest
    static void oneStudyADayAndNeverTheSameReelTwice() {
        InstaAgentTestUtil.settings(true, true);
        topPosts('{"posts":[{"page":"b","times_normal":6.4,"permalink":"https://www.instagram.com/reel/BBB222/","hook":"h"}]}');
        insert new Reference_Reel__c(Name = 'done', URL__c = 'https://www.instagram.com/reel/BBB222/', Status__c = 'Done');

        Assert.isNull(RivalStudy.run(Datetime.now()), 'a study ran within the last day');
        Assert.isNull(RivalStudy.run(Datetime.now().addDays(2)), 'that Reel was already studied');
    }

    @IsTest
    static void nothingWorthStudyingIsFine() {
        InstaAgentTestUtil.settings(true, true);
        topPosts('{"posts":[{"page":"c","times_normal":1.2,"permalink":"https://www.instagram.com/reel/CCC333/"}]}');
        Assert.isNull(RivalStudy.run(Datetime.now()));
        Assert.areEqual(0, [SELECT COUNT() FROM Reference_Reel__c]);
    }
}
