@IsTest
private class LetterStudioResourceTest {
    private static void call(String body) {
        RestContext.response = new RestResponse();
        RestContext.request = new RestRequest();
        RestContext.request.requestBody = Blob.valueOf(body);
        LetterStudioResource.run();
    }

    @IsTest
    static void eachTaskGoesToItsAgent() {
        PromptRunner.mock = new Map<String, List<String>>{
            'Insta_Letter_Writer' => new List<String>{ '{"title":"a"}', '{"title":"b"}' },
            'Insta_Letter_Critic' => new List<String>{ '{"pass":true}' },
            'Insta_Song_Scout' => new List<String>{ '{"songs":[]}' },
            'Insta_Character_Researcher' => new List<String>{ '{"characters":[]}' }
        };
        call('{"task":"write","anime":"Naruto"}');
        Assert.areEqual(200, RestContext.response.statusCode);
        Map<String, Object> out = (Map<String, Object>) JSON.deserializeUntyped(RestContext.response.responseBody.toString());
        Assert.areEqual('write', out.get('task'));
        Assert.areEqual('{"title":"a"}', out.get('text'));
        call('{"task":"revise"}');
        call('{"task":"review"}');
        call('{"task":"songs"}');
        Assert.areEqual(2, PromptRunner.sent.get('Insta_Letter_Writer').size());
        Assert.isTrue(PromptRunner.sent.get('Insta_Letter_Writer')[0].contains('"anime":"Naruto"'));
        Assert.areEqual(1, PromptRunner.sent.get('Insta_Letter_Critic').size());
        Assert.areEqual(1, PromptRunner.sent.get('Insta_Song_Scout').size());
        call('{"task":"research","from":"Himmel"}');
        Assert.areEqual(1, PromptRunner.sent.get('Insta_Character_Researcher').size());
    }

    @IsTest
    static void refusesUnknownTasks() {
        call('{"task":"render"}');
        Assert.areEqual(400, RestContext.response.statusCode);
        call('{}');
        Assert.areEqual(400, RestContext.response.statusCode);
    }

    @IsTest
    static void reportsAgentFailure() {
        PromptRunner.mock = new Map<String, List<String>>{ 'Insta_Letter_Writer' => new List<String>() };
        call('{"task":"write"}');
        Assert.areEqual(500, RestContext.response.statusCode);
        Assert.isTrue(RestContext.response.responseBody.toString().contains('error'));
    }
}
