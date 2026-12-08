@IsTest
private class CreativeStrategistTest {
    static Map<String, Object> request(String cid) {
        return new Map<String, Object>{
            'content_id' => cid,
            'slot' => 'Morning',
            'scheduled_format' => 'Fact',
            'formats' => new List<Object>{
                new Map<String, Object>{ 'name' => 'Fact', 'about' => 'one surprising fact' },
                new Map<String, Object>{ 'name' => 'Backstory', 'about' => 'origin story' }
            }
        };
    }

    @IsTest
    static void exploitPicksNamedStyleAndRecordsStrategy() {
        insert new Anime_Content__c(Name = 'T', External_Id__c = 'S-1', Format__c = 'Fact', Status__c = 'Generating');
        PromptRunner.mock = new Map<String, List<String>>{
            CreativeStrategist.TEMPLATE => new List<String>{
                '{"mode":"exploit","format":"Backstory","angle":"the tragedy nobody noticed","style_name":"Cinematic Story","length_seconds":50,"reasoning":"stories retain"}'
            }
        };
        Test.startTest();
        Map<String, Object> d = CreativeStrategist.decide(request('S-1'));
        Test.stopTest();
        Assert.areEqual('Backstory', d.get('format'));
        Assert.areEqual('exploit', d.get('mode'));
        Assert.areEqual('Cinematic Story', d.get('style_name'));
        Assert.areEqual('cinematic', ((Map<String, Object>) d.get('style')).get('layout'));
        Anime_Content__c c = [SELECT Style__r.Name, Strategy__c FROM Anime_Content__c WHERE External_Id__c = 'S-1'];
        Assert.areEqual('Cinematic Story', c.Style__r.Name);
        Assert.isTrue(c.Strategy__c.contains('tragedy'));
        Assert.areEqual(4, [SELECT COUNT() FROM Style__c], 'seeds created once');
    }

    @IsTest
    static void aFormatWeHaveNeverUsedIsTheAgentsToPick() {
        PromptRunner.mock = new Map<String, List<String>>{
            CreativeStrategist.TEMPLATE => new List<String>{ '{"mode":"exploit","format":"Dance Break","style_name":"Cinematic Story"}' }
        };
        // "Dance Break" is in no list of ours: formats are not fixed (owner, 8 Dec), so the agent's name stands.
        Assert.areEqual('Dance Break', CreativeStrategist.decide(request(null)).get('format'));
    }

    @IsTest
    static void testModeGivesAWaitingStyleItsTrial() {
        PromptRunner.mock = new Map<String, List<String>>{
            CreativeStrategist.TEMPLATE => new List<String>{ '{"mode":"test","format":"Fact","style_name":"Cinematic Story"}' }
        };
        Map<String, Object> d = CreativeStrategist.decide(request(null));
        Assert.areEqual('test', d.get('mode'));
        Style__c s = [SELECT Status__c FROM Style__c WHERE Name = :(String) d.get('style_name')];
        Assert.areEqual('Testing', s.Status__c);
    }

    @IsTest
    static void modeFallsBackOnlyWhenTheLibraryCannotCarryIt() {
        List<Object> none = new List<Object>();
        List<Object> waiting = new List<Object>{ new Map<String, Object>{ 'name' => 'X' } };
        Assert.areEqual('test', CreativeStrategist.chosenMode(new Map<String, Object>{ 'mode' => 'test' }, waiting, 1));
        Assert.areEqual('exploit', CreativeStrategist.chosenMode(new Map<String, Object>{ 'mode' => 'test' }, none, 1),
            'nothing is waiting for a trial, so there is no trial to give');
        Assert.areEqual('invent', CreativeStrategist.chosenMode(new Map<String, Object>{ 'mode' => 'invent' }, none, 0));
        Assert.areEqual('exploit', CreativeStrategist.chosenMode(new Map<String, Object>{ 'mode' => 'invent' }, none, CreativeStrategist.MAX_TESTING),
            'no room for another Testing style');
        Assert.areEqual('exploit', CreativeStrategist.chosenMode(new Map<String, Object>(), waiting, 0), 'silence defaults, never overrides');
    }

    @IsTest
    static void inventCreatesTestingStyle() {
        PromptRunner.mock = new Map<String, List<String>>{
            CreativeStrategist.TEMPLATE => new List<String>{
                '{"mode":"invent","format":"Fact","new_style":{"name":"Manga Panel Rush","why":"manga panels trend","spec":{"layout":"cinematic","image_interval":1.8,"grading":"none"}}}'
            }
        };
        Map<String, Object> d = CreativeStrategist.decide(request(null));
        Assert.areEqual('Manga Panel Rush', d.get('style_name'));
        Style__c s = [SELECT Status__c, Origin__c, Spec__c FROM Style__c WHERE Name = 'Manga Panel Rush'];
        Assert.areEqual('Invented', s.Origin__c);
        Assert.areEqual('Testing', s.Status__c);
        Assert.isTrue(s.Spec__c.contains('1.8'));
    }

    @IsTest
    static void statsGraduateOrRetireTestingStyles() {
        StyleLibrary.ensureSeeds();
        Style__c good = [SELECT Id FROM Style__c WHERE Name = 'Hype Montage'];
        Style__c bad = [SELECT Id FROM Style__c WHERE Name = 'Lore Slow-Burn'];
        List<Anime_Content__c> reels = new List<Anime_Content__c>();
        for (Integer i = 0; i < 6; i++) {
            reels.add(new Anime_Content__c(Name = 'R' + i, External_Id__c = 'X-' + i, Format__c = 'Fact', Status__c = 'Published',
                Style__c = i < 3 ? good.Id : bad.Id));
        }
        insert reels;
        List<Social_Post__c> posts = new List<Social_Post__c>();
        for (Integer i = 0; i < 6; i++) {
            posts.add(new Social_Post__c(Content__c = reels[i].Id, Instagram_Media_Id__c = 'M' + i, Status__c = 'Published',
                Views__c = i < 3 ? 900 : 100, Avg_Watch_Time_Ms__c = 7000, Shares__c = 2));
        }
        insert posts;
        StyleLibrary.refreshStats();
        Assert.areEqual('Active', [SELECT Status__c FROM Style__c WHERE Id = :good.Id].Status__c);
        Assert.areEqual('Retired', [SELECT Status__c FROM Style__c WHERE Id = :bad.Id].Status__c);
        Assert.areEqual(1.8, [SELECT Performance_Score__c FROM Style__c WHERE Id = :good.Id].Performance_Score__c);
    }

    @IsTest
    static void restEndpointReturnsDecisionOrError() {
        PromptRunner.mock = new Map<String, List<String>>{
            CreativeStrategist.TEMPLATE => new List<String>{ '{"mode":"exploit","format":"Fact","style_name":"Cinematic Story"}' }
        };
        RestContext.request = new RestRequest();
        RestContext.response = new RestResponse();
        RestContext.request.requestBody = Blob.valueOf(JSON.serialize(request(null)));
        StrategyResource.run();
        Assert.areEqual(200, RestContext.response.statusCode);
        StrategyResource.run(); // no mock left -> 500 with an error body
        Assert.areEqual(500, RestContext.response.statusCode);
    }

    @IsTest
    static void codeNeverOverrulesTheAgentsFormatForVariety() {
        // Until 8 Dec, a format matching either of the last 2 Reels was silently swapped for the rotation's. Repeating
        // a format that is earning is a judgement the agent makes from recent_reels; code cannot know it.
        insert new Anime_Content__c(Name = 'R', External_Id__c = 'P-1', Format__c = 'Backstory', Status__c = 'Published');
        PromptRunner.mock = new Map<String, List<String>>{
            CreativeStrategist.TEMPLATE => new List<String>{ '{"mode":"exploit","format":"Backstory"}' }
        };
        Map<String, Object> evening = request(null);
        evening.put('slot', 'Evening');
        Assert.areEqual('Backstory', CreativeStrategist.decide(evening).get('format'), 'the agent repeats a format on purpose');
    }

    @IsTest
    static void noSlotNameChangesHowAReelIsDecided() {
        // "Morning means the hottest topic" was a rule of ours, not the team's. Slot names are labels.
        PromptRunner.mock = new Map<String, List<String>>{
            CreativeStrategist.TEMPLATE => new List<String>{
                '{"mode":"exploit","format":"Backstory","breaking":false}',
                '{"mode":"exploit","format":"Backstory","breaking":false}'
            }
        };
        Map<String, Object> morning = request(null);
        morning.put('slot', 'Morning');
        Map<String, Object> night = request(null);
        night.put('slot', 'Night');
        Assert.areEqual(CreativeStrategist.decide(morning).get('format'), CreativeStrategist.decide(night).get('format'));
    }

    @IsTest
    static void aFormatNameThePipelineCannotCarryFallsBack() {
        Map<String, Object> req = request('S-9');
        Assert.areEqual('Backstory', CreativeStrategist.allowedFormat('Backstory', req));
        Assert.areEqual('Fact', CreativeStrategist.allowedFormat('', req), 'silence -> the slot record placeholder');
        Assert.areEqual('Fact', CreativeStrategist.allowedFormat('{"inject": true}', req), 'not a format name');
    }
}
