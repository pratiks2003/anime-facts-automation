@IsTest
private class CommunityResourceTest {
    static String call(Map<String, Object> body) {
        RestRequest req = new RestRequest();
        req.requestURI = '/services/apexrest/insta/studio/comments';
        req.httpMethod = 'POST';
        req.requestBody = Blob.valueOf(JSON.serialize(body));
        RestContext.request = req;
        RestContext.response = new RestResponse();
        CommunityResource.run();
        return RestContext.response.responseBody.toString();
    }

    @IsTest
    static void repliesAndBudget() {
        InstaAgentTestUtil.settings(true, true);
        Map<String, Object> body = new Map<String, Object>{ 'media_id' => 'm1', 'reel' => new Map<String, Object>{ 'anime' => 'One Piece' },
            'comments' => new List<Object>{ new Map<String, Object>{ 'id' => 'c1', 'text' => 'Who wins?', 'likes' => 3 } } };
        PromptRunner.mock = new Map<String, List<String>>{ 'Insta_Community_Manager' => new List<String>{
            '{"replies":[{"comment_id":"c1","reply":"Luffy, obviously!","category":"question"}],"topic_ideas":[]}' } };
        String out = call(body);
        Assert.isTrue(out.contains('Luffy'), out);
        Assert.areEqual(1, [SELECT COUNT() FROM Comment_Reply__c]);
        Assert.isTrue(call(body).contains('"replies":[]'), 'already handled comments are not sent to the AI again');
        Assert.areEqual(1, [SELECT Calls__c FROM AI_Usage__c WHERE Category__c = 'comments'].Calls__c);

        insert new Agent_Playbook__c(Name = 'comment_ai_daily_budget', Key__c = 'comment_ai_daily_budget', Value__c = '1');
        body.put('comments', new List<Object>{ new Map<String, Object>{ 'id' => 'c2', 'text' => 'Nice', 'likes' => 0 } });
        Assert.isTrue(call(body).contains('budget_exhausted'), 'over budget: replies wait');
        Assert.isTrue(call(new Map<String, Object>{ 'media_id' => '' }).contains('required'));
    }
}
