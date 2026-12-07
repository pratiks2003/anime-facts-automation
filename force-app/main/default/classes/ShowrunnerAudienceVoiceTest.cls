@IsTest
private class ShowrunnerAudienceVoiceTest {
    @IsTest
    static void returnsCommentsRepliesAndIdeas() {
        Anime__c op = new Anime__c(Name = 'One Piece');
        insert op;
        Anime_Content__c reel = new Anime_Content__c(Name = 'R', External_Id__c = 'AV-1', Format__c = 'Fact', Status__c = 'Published', Anime__c = op.Id);
        insert reel;
        Social_Post__c post = new Social_Post__c(Content__c = reel.Id, Instagram_Media_Id__c = 'm1', Status__c = 'Published');
        insert post;
        insert new Comment_Reply__c(Comment_Id__c = 'c1', Social_Post__c = post.Id, Comment_Text__c = 'Sanji has COC too', Reply_Text__c = 'spicy theory', Status__c = 'Posted');
        insert new Topic_Idea__c(Name = 'Sanji haki explained', Anime__c = 'One Piece');
        ShowrunnerAudienceVoice.Request q = new ShowrunnerAudienceVoice.Request();
        q.count = 5;
        String body = ShowrunnerAudienceVoice.run(new List<ShowrunnerAudienceVoice.Request>{ q })[0].voiceJson;
        Assert.isTrue(body.contains('Sanji has COC too') && body.contains('spicy theory') && body.contains('AV-1') && body.contains('One Piece'), body);
        Assert.isTrue(body.contains('Sanji haki explained'), body);
        Assert.isTrue(ShowrunnerAudienceVoice.run(null)[0].voiceJson.contains('comments'));
    }
}
