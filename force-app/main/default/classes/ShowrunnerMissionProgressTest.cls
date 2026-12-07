@IsTest
private class ShowrunnerMissionProgressTest {
    @IsTest
    static void returnsStoredProgressScheduleAndTrend() {
        List<Object> daily = new List<Object>();
        for (Integer i = 0; i < 14; i++) {
            daily.add(new Map<String, Object>{ 'day' => 'd' + i, 'views' => i < 7 ? 1000 : 100, 'shares' => 0 });
        }
        insert new Agent_Playbook__c(Name = 'mission_progress', Key__c = 'mission_progress', Value__c = JSON.serialize(new Map<String, Object>{
            'youtube' => new Map<String, Object>{ 'channel' => new Map<String, Object>{ 'subscriberCount' => 42 } },
            'instagram_daily' => daily }));
        String body = ShowrunnerMissionProgress.run(new List<ShowrunnerMissionProgress.Request>{ new ShowrunnerMissionProgress.Request() })[0].progressJson;
        Map<String, Object> m = (Map<String, Object>) JSON.deserializeUntyped(body);
        Assert.isTrue(body.contains('subscriberCount'), body);
        Map<String, Object> views = (Map<String, Object>) ((Map<String, Object>) m.get('instagram_week_over_week')).get('views');
        Assert.areEqual(700, Integer.valueOf(views.get('last_7_days')));
        Assert.areEqual(7000, Integer.valueOf(views.get('previous_7_days')));
        Assert.areEqual(-90, Integer.valueOf(views.get('change_pct')));
        Assert.isTrue(m.containsKey('schedule_ist') && String.valueOf(m.get('posting_ceiling')).contains('6 posts'));

        ShowrunnerMissionProgress.Request q = new ShowrunnerMissionProgress.Request();
        q.part = 'youtube';
        Map<String, Object> one = (Map<String, Object>) JSON.deserializeUntyped(
            ShowrunnerMissionProgress.run(new List<ShowrunnerMissionProgress.Request>{ q })[0].progressJson);
        Assert.isTrue(one.containsKey('youtube') && !one.containsKey('instagram_daily'));
    }

    @IsTest
    static void emptyBeforeTheFirstSync() {
        String body = ShowrunnerMissionProgress.run(null)[0].progressJson;
        Assert.isTrue(body.contains('No measurements yet'), body);
        Assert.isNull(ShowrunnerMissionProgress.weekOverWeek(null));
    }

    @IsTest
    static void summaryForTheWebsite() {
        String stored = JSON.serialize(new Map<String, Object>{ 'updated_at' => '2026-12-07T10:00:00Z',
            'youtube' => new Map<String, Object>{ 'channel' => new Map<String, Object>{ 'subscriberCount' => 50, 'videoCount' => 22 },
                'last_90_days' => new Map<String, Object>{ 'shorts' => new Map<String, Object>{ 'views' => 300000, 'engagedViews' => 200000 } } },
            'instagram' => new Map<String, Object>{ 'followers_count' => 321 } });
        Map<String, Object> s = ShowrunnerMissionProgress.summary(stored, new Map<String, String>{ 'Morning' => '09:00' });
        List<Object> ms = (List<Object>) s.get('milestones');
        Assert.areEqual(10.0, (Decimal) ((Map<String, Object>) ms[0]).get('pct'));
        Assert.areEqual(10.0, (Decimal) ((Map<String, Object>) ms[1]).get('pct'));
        Assert.areEqual(321, Integer.valueOf(s.get('igFollowers')));
        Assert.areEqual(1, ((List<Object>) s.get('schedule')).size());
        Assert.isFalse((Boolean) ShowrunnerMissionProgress.summary(null, null).get('hasData'));
    }
}
