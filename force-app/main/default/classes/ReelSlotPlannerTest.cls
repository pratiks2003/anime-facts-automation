@IsTest
private class ReelSlotPlannerTest {
    @IsTest
    static void istConversion() {
        Datetime at = ReelSlotPlanner.istToGmt(Date.newInstance(2026, 11, 25), '09:00');
        Assert.areEqual(Datetime.newInstanceGmt(2026, 11, 25, 3, 30, 0), at);
    }

    @IsTest
    static void morningOnlyWhenTwoPerDayOff() {
        InstaAgent_Settings__c s = InstaAgentTestUtil.settings(true, false);
        // 08:40 IST -> morning slot (09:00) is within the 60 minute lead window
        Datetime now = InstaAgentTestUtil.morningSlotGmt().addMinutes(-20);
        List<ReelSlotPlanner.Slot> due = ReelSlotPlanner.dueSlots(now, s);
        Assert.areEqual(1, due.size());
        Assert.areEqual('R-20261125-AM', due[0].externalId);
        Assert.areEqual('Wed', due[0].dayOfWeek);
    }

    @IsTest
    static void eveningSlotOnlyWhenEnabled() {
        Datetime evening = ReelSlotPlanner.istToGmt(Date.newInstance(2026, 11, 25), '19:00').addMinutes(-20);
        Assert.areEqual(0, ReelSlotPlanner.dueSlots(evening, InstaAgentTestUtil.settings(true, false)).size());
        List<ReelSlotPlanner.Slot> due = ReelSlotPlanner.dueSlots(evening, InstaAgentTestUtil.settings(true, true));
        Assert.areEqual(1, due.size());
        Assert.areEqual('R-20261125-PM', due[0].externalId);
    }

    @IsTest
    static void nothingDueFarFromSlot() {
        Datetime midday = ReelSlotPlanner.istToGmt(Date.newInstance(2026, 11, 25), '14:00');
        Assert.areEqual(0, ReelSlotPlanner.dueSlots(midday, InstaAgentTestUtil.settings(true, true)).size());
    }

    @IsTest
    static void reelSlotsAreListedOldestFirstAndMakeNoRecords() {
        InstaAgent_Settings__c s = InstaAgentTestUtil.settings(true, true);
        Datetime morning = InstaAgentTestUtil.morningSlotGmt();
        List<ReelSlotPlanner.Slot> slots = ReelSlotPlanner.reelSlotsBetween(morning.addHours(-1), morning.addHours(11), s);
        Assert.areEqual(2, slots.size(), 'Morning 09:00 and Evening 19:00: ' + slots);
        Assert.areEqual('Morning', slots[0].name);
        Assert.areEqual('Evening', slots[1].name);
        Assert.areEqual(0, ReelSlotPlanner.planDue(morning.addMinutes(-20)).size(), 'Reels come from the bank');
    }

    @IsTest
    static void dailyCarouselGetsItsOwnSlot() {
        InstaAgentTestUtil.settings(true, true);
        // 20:40 IST -> the carousel (21:00 by default) is due with its own id; the 19:00 Reel slot already exists
        Datetime now = ReelSlotPlanner.istToGmt(Date.newInstance(2026, 11, 25), '21:00').addMinutes(-20);
        insert new Anime_Content__c(Name = 'evening', External_Id__c = 'R-20261125-PM', Slot__c = 'Evening', Status__c = 'Published');
        List<String> due = new List<String>();
        for (ReelSlotPlanner.Slot s : ReelSlotPlanner.dueSlots(now, InstaAgentConfig.get())) due.add(s.externalId);
        Assert.isTrue(due.contains('R-20261125-CR'), 'due: ' + due + ' slots: ' + ReelSlotPlanner.postingSlots(InstaAgentConfig.get()));
        List<Anime_Content__c> created = ReelSlotPlanner.planDue(now);
        Assert.areEqual(1, created.size());
        Anime_Content__c c = [SELECT External_Id__c, Slot__c, Format__c FROM Anime_Content__c WHERE Id = :created[0].Id];
        Assert.areEqual('R-20261125-CR', c.External_Id__c);
        Assert.areEqual('Carousel', c.Slot__c);
        Assert.areEqual(ReelSlotPlanner.CAROUSEL_DEFAULT_FORMAT, c.Format__c);
        Assert.isFalse(ReelSlotPlanner.enabledSlots(InstaAgentConfig.get()).containsKey('Carousel'), 'Reel slots stay Reel slots');
    }

    @IsTest
    static void invalidTimeRejected() {
        try {
            InstaAgentConfig.validTime('9am');
            Assert.fail('expected exception');
        } catch (InstaAgentConfig.InstaAgentException e) {
            Assert.isTrue(e.getMessage().contains('HH:mm'));
        }
    }

    @IsTest
    static void threeReelsPerDayAddsMidday() {
        InstaAgent_Settings__c s = InstaAgentTestUtil.settings(true, true);
        s.Three_Reels_Per_Day__c = true;
        s.Midday_Slot_IST__c = '13:30';
        Map<String, String> slots = ReelSlotPlanner.enabledSlots(s);
        Assert.areEqual(new List<String>{ 'Morning', 'Midday', 'Evening' }, new List<String>(slots.keySet()));
        // 13:30 IST = 08:00 GMT; at 07:30 GMT the Midday slot is due with its own id
        Datetime now = Datetime.newInstanceGmt(2026, 11, 26, 7, 30, 0);
        Boolean found = false;
        for (ReelSlotPlanner.Slot slot : ReelSlotPlanner.dueSlots(now, s)) {
            found = found || (slot.name == 'Midday' && slot.externalId == 'R-20261126-MD');
        }
        Assert.isTrue(found, 'midday slot due');
        s.Two_Reels_Per_Day__c = false;
        s.Midday_Slot_IST__c = null;
        Assert.areEqual(new List<String>{ 'Morning', 'Evening' }, new List<String>(ReelSlotPlanner.enabledSlots(s).keySet()),
            'the schedule is the times the agents set; the old cadence switches no longer gate slots');
    }
}
