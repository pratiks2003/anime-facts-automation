@IsTest
private class EditStudioResourceTest {
    private static void call(String body) {
        RestContext.response = new RestResponse();
        RestContext.request = new RestRequest();
        RestContext.request.requestBody = Blob.valueOf(body);
        EditStudioResource.run();
    }

    @IsTest
    static void relaysTheAgentsReplyAsText() {
        String scene = '<scene><script>House.background(\'board\');</script></scene>';
        PromptRunner.mock = new Map<String, List<String>>{ EditStudioResource.TEMPLATE => new List<String>{ scene } };
        call('{"task":"scene","scene":{"index":1}}');
        Assert.areEqual(200, RestContext.response.statusCode);
        Map<String, Object> out = (Map<String, Object>) JSON.deserializeUntyped(RestContext.response.responseBody.toString());
        Assert.areEqual('scene', out.get('task'));
        Assert.areEqual(scene, out.get('text'), 'HTML comes back untouched, quotes and all');
        // the agent was sent the whole request, task included
        String sent = PromptRunner.sent.get(EditStudioResource.TEMPLATE)[0];
        Assert.isTrue(sent.contains('"task":"scene"'), sent);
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
        PromptRunner.mock = new Map<String, List<String>>{ EditStudioResource.TEMPLATE => new List<String>() };
        call('{"task":"direct"}');
        Assert.areEqual(500, RestContext.response.statusCode);
        Assert.isTrue(RestContext.response.responseBody.toString().contains('error'));
    }
}
