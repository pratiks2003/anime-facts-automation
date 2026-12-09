@IsTest
private class ScriptStudioTest {
    static final String SCRIPT_V1 = '{"title":"Drops","mood":"hype","scenes":[{"role":"hook","headline":"JoJo is back","narration":"v1"},{"role":"outro","headline":"Your pick?","narration":"Which one?"}],"caption":"x","hashtags":["#a"]}';
    static final String SCRIPT_V2 = '{"title":"Drops","mood":"hype","scenes":[{"role":"hook","headline":"JoJo returns Friday","narration":"v2"},{"role":"outro","headline":"Your pick?","narration":"Which one?"}],"caption":"x","hashtags":["#a"]}';
    static final String SCRIPT_V3 = '{"title":"Drops","mood":"hype","scenes":[{"role":"hook","headline":"JoJo returns Friday","narration":"v3"},{"role":"outro","headline":"Your pick?","narration":"Which one?"}],"caption":"x","hashtags":["#a"]}';
    static final String BRIEF = '"production":{"voice":"am_fenrir","speed":1.1,"music_mood":"hype","music_energy":"high","sfx":"punchy","music_keywords":"epic orchestral"}';

    static Map<String, Object> request() {
        return new Map<String, Object>{
            'content_id' => 'R-TEST-1',
            'format' => 'This Week\'s Drops',
            'guide' => new Map<String, Object>{ 'mode' => 'fact', 'shape' => 'hook -> shows -> outro', 'tone' => 'hype' },
            'anime' => 'Anime',
            'facts' => new List<Object>{ new Map<String, Object>{ 'id' => 'NEWS-001', 'content' => 'Episode 10 airs Friday.' } }
        };
    }

    @IsTest
    static void rewritesUntilApprovedThenFixesFactsAndCaptions() {
        insert new Anime_Content__c(Name = 'T', External_Id__c = 'R-TEST-1', Format__c = 'Fact', Status__c = 'Generating');
        PromptRunner.mock = new Map<String, List<String>>{
            ScriptStudio.WRITER => new List<String>{ '```json\n' + SCRIPT_V1 + '\n```' },
            ScriptStudio.DIRECTOR => new List<String>{
                '{"overall":6.2,"verdict":"revise","scores":{"hook":5},"notes":["Hook is generic"],' + BRIEF + ',"revised_script":' + SCRIPT_V2 + '}',
                '{"overall":8.9,"verdict":"approve","scores":{"hook":9},"notes":["Strong"],' + BRIEF + ',"revised_script":null}',
                '{"overall":9.1,"verdict":"revise","scores":{"hook":9},"notes":["Fixed claim"],' + BRIEF + ',"revised_script":' + SCRIPT_V3 + '}'
            },
            ScriptStudio.FACT_CHECKER => new List<String>{
                '{"pass":false,"issues":[{"scene":1,"sentence":"v2","problem":"unsupported","fix":"cite NEWS-001"}]}',
                '{"pass":true,"issues":[]}'
            },
            ScriptStudio.CAPTION => new List<String>{ '{"caption":"Friday is JoJo day 🔥\\nWhich are you watching?","hashtags":["#anime","#jojo","#steelballrun","#animenews","#otaku"]}' },
            ScriptStudio.VISUAL => new List<String>{ '{"scenes":[{"index":0,"shots":[{"subject":"Jotaro Kujo","source":"wiki"}]},{"index":9,"shots":[]}]}' }
        };
        Test.startTest();
        ScriptStudio.Result r = ScriptStudio.run(request());
        ScriptStudio.record('R-TEST-1', r);
        Test.stopTest();

        Assert.areEqual('v3', (String) ((Map<String, Object>) ((List<Object>) r.script.get('scenes'))[0]).get('narration'));
        Assert.areEqual(9.1, r.overall);
        Assert.isTrue(r.factsPass);
        Assert.areEqual(8, r.calls, 'writer + 3 director + 2 fact checks + caption + visual director');
        List<Object> shots = (List<Object>) ((Map<String, Object>) ((List<Object>) r.script.get('scenes'))[0]).get('shots');
        Assert.areEqual('Jotaro Kujo', ((Map<String, Object>) shots[0]).get('subject'));
        Assert.areEqual(5, ((List<Object>) r.script.get('hashtags')).size());
        Assert.areEqual('am_fenrir', r.production.get('voice'));
        Anime_Content__c c = [SELECT Quality_Score__c, Director_Notes__c, Production_Brief__c, Script_Source__c FROM Anime_Content__c];
        Assert.areEqual(9.1, c.Quality_Score__c);
        Assert.areEqual('Agentforce', c.Script_Source__c);
        Assert.isTrue(c.Production_Brief__c.contains('epic orchestral'));
    }

    @IsTest
    static void writerTopicNoteReachesTheTeam() {
        PromptRunner.mock = new Map<String, List<String>>{
            ScriptStudio.WRITER => new List<String>{ SCRIPT_V1.replaceFirst('\\{', '{"topic_note":"No Gin facts, so I used the Sanji facts",') },
            ScriptStudio.DIRECTOR => new List<String>{ '{"overall":8.9,"verdict":"approve","scores":{"hook":9},"notes":["Strong"],' + BRIEF + ',"revised_script":null}' },
            ScriptStudio.FACT_CHECKER => new List<String>{ '{"pass":true,"issues":[]}' },
            ScriptStudio.CAPTION => new List<String>{ '{"caption":"c","hashtags":["#a","#b","#c","#d","#e"]}' },
            ScriptStudio.VISUAL => new List<String>{ '{"scenes":[]}' }
        };
        ScriptStudio.Result r = ScriptStudio.run(request());
        Assert.areEqual('Writer changed the topic: No Gin facts, so I used the Sanji facts', String.valueOf(r.notes[0]));
    }

    @IsTest
    static void restEndpointReturnsScriptAndValidatesInput() {
        PromptRunner.mock = new Map<String, List<String>>{
            ScriptStudio.WRITER => new List<String>{ SCRIPT_V1 },
            ScriptStudio.DIRECTOR => new List<String>{ '{"overall":9,"verdict":"approve","scores":{},"notes":[],' + BRIEF + '}' },
            ScriptStudio.FACT_CHECKER => new List<String>{ '{"pass":true,"issues":[]}' },
            ScriptStudio.CAPTION => new List<String>{ '{"caption":"c","hashtags":["#a","#b","#c","#d","#e"]}' }
        };
        RestContext.response = new RestResponse();
        RestContext.request = new RestRequest();
        RestContext.request.requestBody = Blob.valueOf(JSON.serialize(request()));
        ScriptStudioResource.run();
        Assert.areEqual(200, RestContext.response.statusCode);
        Map<String, Object> body = (Map<String, Object>) JSON.deserializeUntyped(RestContext.response.responseBody.toString());
        Assert.areEqual(5, (Integer) body.get('calls'), 'includes the (unmocked, tolerated) visual director');

        RestContext.response = new RestResponse();
        RestContext.request.requestBody = Blob.valueOf('{"format":"Fact"}');
        ScriptStudioResource.run();
        Assert.areEqual(400, RestContext.response.statusCode);
    }

    @IsTest
    static void unwrapsNestedScripts() {
        Map<String, Object> wrapped = (Map<String, Object>) JSON.deserializeUntyped('{"caption":"outer","script":{"title":"T","scenes":[]}}');
        Map<String, Object> unwrapped = ScriptStudio.unwrap(wrapped);
        Assert.isTrue(unwrapped.containsKey('scenes'));
        Assert.areEqual('outer', unwrapped.get('caption'));
        Map<String, Object> plain = (Map<String, Object>) JSON.deserializeUntyped('{"title":"T","scenes":[]}');
        Assert.areEqual(plain, ScriptStudio.unwrap(plain));
    }

    @IsTest
    static void agentFailureSurfacesAs500() {
        // One unusable reply is retried now (PromptRunner.JSON_TRIES), because losing the whole agent team to a
        // dropped quote is worse than asking again. It is a 500 only once the writer cannot do it at all.
        List<String> junk = new List<String>();
        for (Integer i = 0; i < PromptRunner.JSON_TRIES; i++) {
            junk.add('not json at all');
        }
        PromptRunner.mock = new Map<String, List<String>>{ ScriptStudio.WRITER => junk };
        RestContext.response = new RestResponse();
        RestContext.request = new RestRequest();
        RestContext.request.requestBody = Blob.valueOf(JSON.serialize(request()));
        ScriptStudioResource.run();
        Assert.areEqual(500, RestContext.response.statusCode);
        Assert.isTrue(RestContext.response.responseBody.toString().contains('no JSON object'));
    }

    @IsTest
    static void remakeKeepsTheBestVersion() {
        String low = '{"overall":6.5,"verdict":"approve","scores":{},"notes":["weak hook"],' + BRIEF + ',"revised_script":null}';
        PromptRunner.mock = new Map<String, List<String>>{
            ScriptStudio.WRITER => new List<String>{ SCRIPT_V1, SCRIPT_V2, SCRIPT_V3 },
            ScriptStudio.DIRECTOR => new List<String>{ low, low, low,
                '{"overall":8.8,"verdict":"approve","scores":{},"notes":["great"],' + BRIEF + ',"revised_script":null}',
                '{"overall":7.0,"verdict":"approve","scores":{},"notes":["meh"],' + BRIEF + ',"revised_script":null}' },
            ScriptStudio.FACT_CHECKER => new List<String>{ '{"pass":true,"issues":[]}' },
            ScriptStudio.CAPTION => new List<String>{ '{"caption":"c","hashtags":["#a","#b","#c","#d","#e"]}' }
        };
        ScriptStudio.Result r = ScriptStudio.run(request());
        Assert.areEqual(8.8, r.overall, 'the remake that scored 8.8 wins');
        Assert.areEqual('v2', (String) ((Map<String, Object>) ((List<Object>) r.script.get('scenes'))[0]).get('narration'));
    }

    @IsTest
    static void minorFactIssueIsFixedInPlaceWithoutDirector() {
        String approve = '{"overall":9,"verdict":"approve","scores":{},"notes":[],' + BRIEF + ',"revised_script":null}';
        PromptRunner.mock = new Map<String, List<String>>{
            ScriptStudio.WRITER => new List<String>{ SCRIPT_V1 },
            ScriptStudio.DIRECTOR => new List<String>{ approve },
            ScriptStudio.FACT_CHECKER => new List<String>{
                '{"pass":false,"issues":[{"scene":1,"sentence":"v1","problem":"every day vs each night","severity":"minor","fix":"v1 fixed"}]}',
                '{"pass":true,"issues":[]}'
            },
            ScriptStudio.CAPTION => new List<String>{ '{"caption":"c","hashtags":["#a","#b","#c","#d","#e"]}' }
        };
        ScriptStudio.Result r = ScriptStudio.run(request());
        Assert.isTrue(r.factsPass);
        Assert.areEqual('v1 fixed', (String) ((Map<String, Object>) ((List<Object>) r.script.get('scenes'))[0]).get('narration'));
        Assert.areEqual(6, r.calls, 'writer + director + 2 fact checks + caption + visual: no director needed for a minor fix');
    }

    @IsTest
    static void reviseEndpointFixesQaIssues() {
        String revised = '{"overall":8.7,"verdict":"revise","scores":{},"notes":["tightened"],' + BRIEF + ',"revised_script":' + SCRIPT_V2 + '}';
        PromptRunner.mock = new Map<String, List<String>>{
            ScriptStudio.DIRECTOR => new List<String>{ revised },
            ScriptStudio.FACT_CHECKER => new List<String>{ '{"pass":true,"issues":[]}' },
            ScriptStudio.CAPTION => new List<String>{ '{"caption":"c2","hashtags":["#a","#b","#c","#d","#e"]}' }
        };
        Map<String, Object> req = request();
        req.put('script', JSON.deserializeUntyped(SCRIPT_V1));
        req.put('issues', new List<Object>{ 'too long (52s; target 28-45s)' });
        RestContext.response = new RestResponse();
        RestContext.request = new RestRequest();
        RestContext.request.requestBody = Blob.valueOf(JSON.serialize(req));
        StudioReviseResource.run();
        Assert.areEqual(200, RestContext.response.statusCode);
        Map<String, Object> body = (Map<String, Object>) JSON.deserializeUntyped(RestContext.response.responseBody.toString());
        Map<String, Object> script = (Map<String, Object>) body.get('script');
        Assert.areEqual('v2', (String) ((Map<String, Object>) ((List<Object>) script.get('scenes'))[0]).get('narration'));

        RestContext.response = new RestResponse();
        RestContext.request.requestBody = Blob.valueOf('{"script":{}}');
        StudioReviseResource.run();
        Assert.areEqual(400, RestContext.response.statusCode);
    }

    /**
     * The Showrunner's brief used to reach the Script Writer and stop there, so the Creative Director - the one
     * who approves or rewrites - judged every script without knowing what it had been asked for. On 8 Dec a Reel
     * briefed on "why Yami chose Asta for the Black Bulls" shipped about grimoires and devils; the post-render
     * check scored it 2/10 and nothing downstream could act on that. The Director sees the brief now.
     */
    @IsTest
    static void theDirectorIsToldTheShowrunnersBrief() {
        insert new Anime_Content__c(Name = 'T', External_Id__c = 'R-TEST-1', Format__c = 'Fact', Status__c = 'Generating');
        PromptRunner.mock = new Map<String, List<String>>{
            ScriptStudio.WRITER => new List<String>{ SCRIPT_V1 },
            ScriptStudio.DIRECTOR => new List<String>{
                '{"overall":9.0,"verdict":"approve","scores":{"hook":9,"brief":9},"notes":[],' + BRIEF + ',"revised_script":null}'
            },
            ScriptStudio.FACT_CHECKER => new List<String>{ '{"pass":true,"issues":[]}' },
            ScriptStudio.CAPTION => new List<String>{ '{"caption":"c","hashtags":["#a"]}' },
            ScriptStudio.VISUAL => new List<String>{ '{"scenes":[]}' }
        };
        Map<String, Object> req = request();
        req.put('brief', 'Why Yami chose Asta for the Black Bulls at the Magic Knights entrance exam.');

        Test.startTest();
        ScriptStudio.run(req);
        Test.stopTest();

        List<String> toDirector = PromptRunner.sent.get(ScriptStudio.DIRECTOR);
        Assert.isNotNull(toDirector, 'the Director was never asked');
        Assert.isTrue(toDirector[0].contains('Yami chose Asta'),
            'the Director must see the brief it is judging the script against: ' + toDirector[0]);
    }

    /** No brief (an ordinary slot nobody directed): nothing extra is sent, and the Director still works. */
    @IsTest
    static void noBriefSendsNoBrief() {
        insert new Anime_Content__c(Name = 'T', External_Id__c = 'R-TEST-1', Format__c = 'Fact', Status__c = 'Generating');
        PromptRunner.mock = new Map<String, List<String>>{
            ScriptStudio.WRITER => new List<String>{ SCRIPT_V1 },
            ScriptStudio.DIRECTOR => new List<String>{
                '{"overall":9.0,"verdict":"approve","scores":{"hook":9},"notes":[],' + BRIEF + ',"revised_script":null}'
            },
            ScriptStudio.FACT_CHECKER => new List<String>{ '{"pass":true,"issues":[]}' },
            ScriptStudio.CAPTION => new List<String>{ '{"caption":"c","hashtags":["#a"]}' },
            ScriptStudio.VISUAL => new List<String>{ '{"scenes":[]}' }
        };
        Map<String, Object> req = request();
        req.put('brief', '   ');

        Test.startTest();
        ScriptStudio.run(req);
        Test.stopTest();

        Assert.isFalse(PromptRunner.sent.get(ScriptStudio.DIRECTOR)[0].contains('"brief"'),
            'a blank brief must not be sent as if it were direction');
    }

    /**
     * The Fact Checker sets pass=false for ANY finding, including the "minor" wording drift it hands back
     * a corrected sentence for - which applyMinorFixes has already dropped in. A checker told to be precise
     * finds a fresh nit in each sentence it corrects, so the repair loop could never converge.
     */
    @IsTest
    static void onlyAWrongScriptFailsTheFactCheck() {
        List<Object> minor = new List<Object>{
            new Map<String, Object>{ 'severity' => 'minor', 'problem' => 'broadens the claim', 'fix' => 'siblings' }
        };
        Assert.isFalse(ScriptStudio.hasMajor(minor, false),
                       'wording we have already corrected is not a reason to throw away a render');

        List<Object> major = new List<Object>{
            new Map<String, Object>{ 'severity' => 'major', 'problem' => 'no fact says this', 'fix' => '' }
        };
        Assert.isTrue(ScriptStudio.hasMajor(major, false), 'an invented claim is why this check exists');

        List<Object> mixed = new List<Object>{ minor[0], major[0] };
        Assert.isTrue(ScriptStudio.hasMajor(mixed, false), 'one major among minors is enough');

        List<Object> unknown = new List<Object>{
            new Map<String, Object>{ 'severity' => 'critical', 'problem' => 'contradicts itself' }
        };
        Assert.isTrue(ScriptStudio.hasMajor(unknown, false), 'a grade we do not know is not waved through');
    }

    @IsTest
    static void acheckerThatGradesNothingStillDecidesForItself() {
        List<Object> ungraded = new List<Object>{ new Map<String, Object>{ 'problem' => 'still wrong' } };
        Assert.isTrue(ScriptStudio.hasMajor(ungraded, false), 'no grades: its own verdict stands');
        Assert.isFalse(ScriptStudio.hasMajor(ungraded, true));
        Assert.isTrue(ScriptStudio.hasMajor(new List<Object>(), false), 'no findings but a refusal is still a refusal');
        Assert.isFalse(ScriptStudio.hasMajor(new List<Object>(), true));
        Assert.isFalse(ScriptStudio.hasMajor(null, true));
    }
}
