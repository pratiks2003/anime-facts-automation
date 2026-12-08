@IsTest
private class ReelRescueTest {
    static Anime_Content__c reel(String id, String status, String approval, String hold) {
        Anime_Content__c c = new Anime_Content__c(Name = id, External_Id__c = id, Format__c = 'Fact', Slot__c = 'Morning',
            Scheduled_For__c = Datetime.now().addHours(-1), Status__c = status, Approval_Status__c = approval, Hold_Reason__c = hold,
            Topic__c = 'Sanji feeds Gin', Showrunner_Directive__c = '{"show":"One Piece"}', Error_Message__c = 'boom');
        insert c;
        return c;
    }

    @IsTest
    static void failedAndSkippedSlotsGetOneFreshReel() {
        InstaAgentTestUtil.settings(true, true);
        Anime_Content__c failed = reel('R-RESCUE-1', 'Failed', 'Pending', null);
        Anime_Content__c skipped = reel('R-RESCUE-2', 'Rendered', 'Rejected', 'Skipped: fact problem, no remakes left');
        Anime_Content__c agentRejected = reel('R-RESCUE-3', 'Rendered', 'Rejected', 'Showrunner: off-brand');
        Datetime later = Datetime.now().addMinutes(ReelRescue.WAIT_MINUTES + 1);

        List<Id> rescued = ReelRescue.run(later);
        Assert.areEqual(2, rescued.size());
        Anime_Content__c f = [SELECT Status__c, Approval_Status__c, Showrunner_Directive__c, Topic__c, Remakes__c FROM Anime_Content__c WHERE Id = :failed.Id];
        Assert.areEqual('Queued', f.Status__c);
        Assert.isNull(f.Showrunner_Directive__c);
        Assert.isNull(f.Topic__c);
        Assert.areEqual('Rejected', [SELECT Approval_Status__c FROM Anime_Content__c WHERE Id = :agentRejected.Id].Approval_Status__c, 'agent decisions stand');
        Assert.areEqual(2, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = :ReelRescue.ACTION]);

        // the rescue fails too: no second rescue, the owner is told once
        update new Anime_Content__c(Id = failed.Id, Status__c = 'Failed', Error_Message__c = 'again');
        Assert.areEqual(0, ReelRescue.run(later).size());
        Assert.areEqual('Skipped: rescue failed', [SELECT Hold_Reason__c FROM Anime_Content__c WHERE Id = :failed.Id].Hold_Reason__c);
        Assert.areEqual(0, ReelRescue.run(later).size());
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Rescue failed']);
    }

    @IsTest
    static void waitsForTheAgentsFirst() {
        InstaAgentTestUtil.settings(true, true);
        reel('R-RESCUE-4', 'Failed', 'Pending', null);
        Assert.areEqual(0, ReelRescue.run(Datetime.now()).size(), 'agents get ' + ReelRescue.WAIT_MINUTES + ' min to act first');
    }
}
