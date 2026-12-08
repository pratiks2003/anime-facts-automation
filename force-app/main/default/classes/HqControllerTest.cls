@IsTest
private class HqControllerTest {
    @IsTest
    static void dashboardHasEverySection() {
        InstaAgentTestUtil.settings(true, true);
        insert new Anime_Content__c(Name = 'R1', External_Id__c = 'HQ-1', Format__c = 'Fact', Status__c = 'Published',
            Approval_Status__c = 'Approved', YouTube_Video_Id__c = 'yt1', YouTube_Views__c = 900);
        ShowrunnerJournal.write('Planner', 'plan', 'Zoro Short, mail me at a@b.com', 'HQ-1');
        ShowrunnerCheckIn.book('Planner', 5, 'check it', 'HQ-1');
        ShowrunnerSupport.log('Planner', 'Handled event', 'HQ-1', 'EVENT plan_due ...\n\nShowrunner: Planned a Zoro Short.', false, 'info');
        ShowrunnerSupport.log('Planner', 'Submit Plan', 'HQ-1', '{"show":"One Piece","format":"Fact","topic":"Zoro","prediction":"2k","youtube":{"title":"Zoro lost"}}', false, 'info');
        insert new Agent_Playbook__c(Name = 'audience_hours', Key__c = 'audience_hours',
            Value__c = '{"instagram":{"settled":{"peak_hours_ist":["21"]}},"state":{"snapshots":{}}}');
        insert new Agent_Playbook__c(Name = 'open_prs', Key__c = 'open_prs',
            Value__c = '{"open":[{"number":2,"title":"Copilot fix: replies","url":"https://github.com/o/r/pull/2","salesforce":true}]}');
        Anime_Content__c reel = [SELECT Id FROM Anime_Content__c WHERE External_Id__c = 'HQ-1'];
        insert new Video_Job__c(Content__c = reel.Id, Job_Type__c = 'Generate', Status__c = 'Failed', Error_Message__c = 'render crashed');
        Map<String, Object> d = HqController.dashboard(1);
        List<Map<String, Object>> fails = (List<Map<String, Object>>) d.get('failures');
        Assert.areEqual(1, fails.size());
        Assert.areEqual('HQ-1', fails[0].get('reel'));
        String hours = JSON.serialize(d.get('audienceHours'));
        Assert.isTrue(hours.contains('"21"') && !hours.contains('snapshots'), hours);
        Assert.isFalse(JSON.serialize(Playbook.data()).contains('snapshots'));
        for (String k : new List<String>{ 'overview', 'growth', 'health', 'journal', 'checkins', 'activity', 'youtube' }) Assert.isTrue(d.containsKey(k), k);
        String journal = JSON.serialize(d.get('journal'));
        Assert.isTrue(journal.contains('Zoro') && !journal.contains('a@b.com'), journal);
        Assert.areEqual(1, ((List<Object>) d.get('checkins')).size());
        String act = JSON.serialize(d.get('activity'));
        Assert.isTrue(act.contains('Planned a Zoro Short.') && act.contains('Prediction: 2k') && act.contains('YouTube title: Zoro lost'), act);
        Assert.isTrue(JSON.serialize(d.get('youtube')).contains('"views":900'));
        Assert.isTrue(JSON.serialize(d.get('prs')).contains('pull/2'), JSON.serialize(d.get('prs')));
    }
}
