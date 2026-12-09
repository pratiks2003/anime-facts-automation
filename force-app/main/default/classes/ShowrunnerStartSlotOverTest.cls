@IsTest
private class ShowrunnerStartSlotOverTest {
    @IsTest
    static void retired() {
        ShowrunnerStartSlotOver.Request q = new ShowrunnerStartSlotOver.Request();
        q.reelId = 'Q-1'; q.reason = 'x';
        Assert.isTrue(ShowrunnerStartSlotOver.run(new List<ShowrunnerStartSlotOver.Request>{ q })[0].outcome.startsWith('Retired'));
    }
}
