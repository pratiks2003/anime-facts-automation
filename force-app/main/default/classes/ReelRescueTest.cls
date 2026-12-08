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

    static Anime_Content__c slotReel(String id, Datetime at) {
        Anime_Content__c c = new Anime_Content__c(Name = id, External_Id__c = id, Format__c = 'Fact', Slot__c = 'Midday',
            Scheduled_For__c = at, Status__c = 'Rendered', Approval_Status__c = 'Pending');
        insert c;
        return c;
    }

    @IsTest
    static void aSlotAlreadyDueIsNotLeftWaitingHalfAnHour() {
        // 8 Dec: the Midday Reel was skipped at 14:00 for a 13:30 slot. Waiting 30 minutes past the slot buys nothing.
        InstaAgentTestUtil.settings(true, true);
        Anime_Content__c c = reel('R-RESCUE-DUE', 'Failed', 'Pending', null);  // slot was an hour ago
        Datetime soon = Datetime.now().addMinutes(ReelRescue.DUE_WAIT_MINUTES + 1);
        Assert.areEqual(1, ReelRescue.run(soon).size(), 'an overdue slot moves after the short wait');
    }

    @IsTest
    static void aSlotStillHoursAwayKeepsTheFullWaitForTheAgents() {
        InstaAgentTestUtil.settings(true, true);
        Anime_Content__c c = slotReel('R-RESCUE-LATER', Datetime.now().addHours(2));
        update new Anime_Content__c(Id = c.Id, Status__c = 'Failed');
        Assert.areEqual(0, ReelRescue.run(Datetime.now().addMinutes(ReelRescue.DUE_WAIT_MINUTES + 1)).size(),
            'the agents get their 30 minutes while there is still time');
    }

    @IsTest
    static void theMomentItDiesIsRecognisedOnlyOnce() {
        Datetime now = Datetime.now();
        Anime_Content__c live = new Anime_Content__c(Slot__c = 'Midday', Scheduled_For__c = now.addMinutes(10),
            Status__c = 'Rendered', Approval_Status__c = 'Pending');
        Anime_Content__c dead = new Anime_Content__c(Slot__c = 'Midday', Scheduled_For__c = now.addMinutes(10),
            Status__c = 'Rendered', Approval_Status__c = 'Rejected', Hold_Reason__c = 'Skipped: fact problem, no remakes left');
        Assert.isTrue(ReelRescue.justLostAndUrgent(dead, live, now), 'it just died, and the slot is minutes away');
        Assert.isFalse(ReelRescue.justLostAndUrgent(dead, dead, now), 'a later touch is not a new death');
        Assert.isFalse(ReelRescue.justLostAndUrgent(live, live, now), 'a healthy Reel is not rescued');

        Anime_Content__c agentCall = dead.clone(false, true);
        agentCall.Hold_Reason__c = 'Showrunner: off-brand';
        Assert.isFalse(ReelRescue.justLostAndUrgent(agentCall, live, now), 'an agent decision is never overridden');

        Anime_Content__c farOff = dead.clone(false, true);
        farOff.Scheduled_For__c = now.addHours(2);
        Assert.isFalse(ReelRescue.justLostAndUrgent(farOff, live, now), 'there is still time: the agents go first');

        Anime_Content__c manual = dead.clone(false, true);
        manual.Slot__c = 'Manual';
        Assert.isFalse(ReelRescue.justLostAndUrgent(manual, live, now), 'manual Reels are nobody\'s slot');

        Anime_Content__c twice = dead.clone(false, true);
        twice.Hold_Reason__c = 'Skipped: rescue failed';
        Assert.isFalse(ReelRescue.justLostAndUrgent(twice, live, now), 'one rescue per slot');
    }

    @IsTest
    static void aDeathNearTheSlotStartsTheReplacementAtOnce() {
        InstaAgentTestUtil.settings(true, true);
        Anime_Content__c c = slotReel('R-RESCUE-NOW', Datetime.now().addMinutes(10));
        Test.startTest();
        // exactly what the quality gate does when it runs out of remakes on a fact problem
        update new Anime_Content__c(Id = c.Id, Approval_Status__c = 'Rejected',
            Hold_Reason__c = 'Skipped: fact problem, no remakes left');
        Test.stopTest();
        Anime_Content__c after = [SELECT Status__c, Approval_Status__c, Hold_Reason__c, Topic__c FROM Anime_Content__c WHERE Id = :c.Id];
        Assert.areEqual('Queued', after.Status__c, 'no wait at all: the replacement is already queued');
        Assert.areEqual('Pending', after.Approval_Status__c);
        Assert.isNull(after.Hold_Reason__c);
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = :ReelRescue.ACTION]);
    }

    @IsTest
    static void everySlotHasRoomToRecoverBeforeItsTime() {
        // three render attempts take about 50 minutes: the window must guarantee more than that, whatever the slot time.
        // The scheduler ticks hourly, so the worst case is a slot picked up (LEAD_MINUTES - 60) minutes before it.
        Assert.isTrue(ReelSlotPlanner.LEAD_MINUTES - 60 >= 60,
            'guaranteed runway is only ' + (ReelSlotPlanner.LEAD_MINUTES - 60) + ' minutes');
    }

    @IsTest
    static void theImmediateRescueNeverBreaksTheThingThatCalledIt() {
        // a rescue that cannot run must not take the quality gate's own update down with it
        ReelRescueQueueable.failOnPurpose = true;
        Test.startTest();
        new ReelRescueQueueable(new Set<Id>()).execute(null);
        Test.stopTest();
        ReelRescueQueueable.failOnPurpose = false;
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Rescue error'],
            'it says so and leaves the hourly net to try again');
    }

    /**
     * An alert that outlives its problem teaches the owner to ignore alerts. On 8 Dec the Midday slot raised two
     * "needs the owner" items, recovered half an hour later and published at 7.9 - and both were still waiting in
     * the queue the next day, because nothing ever took them down. Recovering the slot now clears them.
     */
    @IsTest
    static void rescuingASlotStopsAskingTheOwnerAboutIt() {
        Anime_Content__c c = new Anime_Content__c(Name = 'T', External_Id__c = 'R-STALE-1', Format__c = 'Fact',
            Slot__c = 'Midday', Status__c = 'Failed', Approval_Status__c = 'Rejected', Hold_Reason__c = 'Skipped: out of remakes',
            Error_Message__c = 'fact checker flagged it', Scheduled_For__c = Datetime.now().addMinutes(-10));
        insert c;
        insert new List<Agent_Activity__c>{
            new Agent_Activity__c(Agent__c = 'Ops', Action__c = 'Craft problem', Reel__c = 'R-STALE-1',
                Details__c = 'No remakes left.', Needs_Owner__c = true, Resolved__c = false, Severity__c = 'warning'),
            new Agent_Activity__c(Agent__c = 'Editor', Action__c = 'Craft problem', Reel__c = 'R-STALE-1',
                Details__c = 'Developer fix requested.', Needs_Owner__c = true, Resolved__c = false, Severity__c = 'warning'),
            new Agent_Activity__c(Agent__c = 'Ops', Action__c = 'Craft problem', Reel__c = 'R-OTHER-9',
                Details__c = 'A different slot, still broken.', Needs_Owner__c = true, Resolved__c = false, Severity__c = 'warning')
        };

        Test.startTest();
        ReelRescue.rescueNow(new Set<Id>{ c.Id }, Datetime.now());
        Test.stopTest();

        Assert.areEqual(0, [SELECT COUNT() FROM Agent_Activity__c
                            WHERE Reel__c = 'R-STALE-1' AND Needs_Owner__c = true AND Resolved__c = false],
            'the slot recovered, so it should no longer be waiting on the owner');
        Assert.areEqual(1, [SELECT COUNT() FROM Agent_Activity__c
                            WHERE Reel__c = 'R-OTHER-9' AND Needs_Owner__c = true AND Resolved__c = false],
            'another slot\'s open item must be left alone');
        Assert.areEqual(2, [SELECT COUNT() FROM Agent_Activity__c WHERE Reel__c = 'R-STALE-1' AND Resolved__c = true],
            'the notes themselves stay: they are still what happened');
    }
}
