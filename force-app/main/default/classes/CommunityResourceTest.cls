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

    @IsTest
    static void youtubeCommentsLinkToTheReel() {
        InstaAgentTestUtil.settings(true, true);
        Anime_Content__c reel = new Anime_Content__c(Name = 'R', External_Id__c = 'R-YT-1', Format__c = 'Fact', Status__c = 'Published', YouTube_Video_Id__c = 'vid1');
        insert reel;
        PromptRunner.mock = new Map<String, List<String>>{ 'Insta_Community_Manager' => new List<String>{
            '{"replies":[{"comment_id":"yt1","reply":"wait he unlocked it? which chapter","category":"opinion"}],"topic_ideas":[]}' } };
        String out = call(new Map<String, Object>{ 'media_id' => 'vid1', 'platform' => 'YouTube', 'reel_id' => 'R-YT-1',
            'reel' => new Map<String, Object>{ 'anime' => 'One Piece' },
            'comments' => new List<Object>{ new Map<String, Object>{ 'id' => 'yt1', 'text' => 'he unlocked it in the manga', 'likes' => 0,
                'in_reply_to' => 'spicy theory!' } } });
        Assert.isTrue(out.contains('which chapter'), out);
        Comment_Reply__c row = [SELECT Platform__c, Content__c, Social_Post__c FROM Comment_Reply__c WHERE Comment_Id__c = 'yt1'];
        Assert.areEqual('YouTube', row.Platform__c);
        Assert.areEqual(reel.Id, row.Content__c);
        Assert.isNull(row.Social_Post__c);
    }

    @IsTest
    static void questionsTheReelDoesNotSettleAreCheckedOnTheWeb() {
        InstaAgentTestUtil.settings(true, true);
        PromptRunner.mock = new Map<String, List<String>>{ 'Insta_Community_Manager' => new List<String>{
            '{"replies":[{"comment_id":"q1","reply":"guess: yes","category":"question","research":"Did Zeff lose his leg saving Sanji"},'
                + '{"comment_id":"q2","reply":"thank you!","category":"compliment"}],"topic_ideas":[]}',
            '{"replies":[{"comment_id":"q1","reply":"Yep, the manga confirms Zeff gave up his leg for little Sanji","category":"question"}]}' } };
        String out = call(new Map<String, Object>{ 'media_id' => 'm9', 'reel' => new Map<String, Object>{ 'anime' => 'One Piece' },
            'comments' => new List<Object>{
                new Map<String, Object>{ 'id' => 'q1', 'text' => 'did zeff really lose his leg for sanji??', 'likes' => 0 },
                new Map<String, Object>{ 'id' => 'q2', 'text' => 'love this', 'likes' => 0 } } });
        Assert.isTrue(out.contains('manga confirms') && !out.contains('guess: yes') && out.contains('thank you'), out);
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Name LIKE 'Checked the web%']);
        Assert.isTrue(CommunityResource.researchMessage('One Piece', 'x', 'q').contains('Read only'));
    }
}
