@IsTest
private class AiBudgetTest {
    @IsTest
    static void countsCapsAndRecordsFailures() {
        InstaAgentTestUtil.settings(true, true);
        insert new Agent_Playbook__c(Name = 'comment_ai_daily_budget', Key__c = 'comment_ai_daily_budget', Value__c = '10');
        Assert.areEqual(10, AiBudget.commentBudget());
        Assert.areEqual('comments', AiBudget.categoryOf('Insta_Community_Manager'));
        Assert.areEqual('reels', AiBudget.categoryOf('Insta_Script_Writer'));
        for (Integer i = 0; i < 10; i++) AiBudget.note('comments');
        AiBudget.note('reels');
        AiBudget.fail('reels', 'Einstein request limit exceeded');
        try {
            AiBudget.check('comments');
            Assert.fail('comments should be capped');
        } catch (AiBudget.ExhaustedException e) {
            Assert.isTrue(e.getMessage().contains('used up'));
        }
        AiBudget.check('reels');  // never capped
        Assert.areEqual('x', AiBudget.flushAfter('x'));
        AI_Usage__c c = [SELECT Calls__c FROM AI_Usage__c WHERE Category__c = 'comments'];
        Assert.areEqual(10, c.Calls__c);
        AI_Usage__c r = [SELECT Calls__c, Failures__c, Last_Error__c FROM AI_Usage__c WHERE Category__c = 'reels'];
        Assert.areEqual(1, r.Failures__c);
        Assert.isTrue(r.Last_Error__c.contains('limit'));
        Assert.isTrue(JSON.serialize(AiBudget.summary()).contains('comment_budget'));
        Assert.areEqual(10, AiBudget.usedToday('comments'));
        AiBudget.flush();  // nothing pending: no-op
    }
}
