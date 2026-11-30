/**
 * Showrunner Planner action: decide what a scheduled slot becomes (show, topic, format, creative brief) and
 * start rendering it. The plan is stored as the Reel's Showrunner directive, which the pipeline follows.
 */
public with sharing class ShowrunnerSubmitPlan {
    public class Request {
        @InvocableVariable(label='Reel ID' description='External id of the planned slot, e.g. R-20261129-AM' required=true)
        public String reelId;
        @InvocableVariable(label='Show' description='The anime to cover' required=true)
        public String show;
        @InvocableVariable(label='Topic' description='The exact topic / angle, specific enough to hook in 1.5 seconds' required=true)
        public String topic;
        @InvocableVariable(label='Format' description='One channel format, e.g. Fan Theory, Backstory, Hidden Details, Who Would Win, Ranking, Why It\'s Trending' required=true)
        public String format;
        @InvocableVariable(label='Brief' description='Creative brief for writers and editors: hook idea, what to show, tone, why it will get views' required=true)
        public String brief;
        @InvocableVariable(label='Style' description='Optional JSON object of editor style settings, e.g. {"transition":"flash","grading":"vivid","image_interval":1.8}. See get_editor_capabilities.')
        public String style;
        @InvocableVariable(label='Edits' description='Optional JSON object: scene role -> effects, e.g. {"hook":[{"fx":"impact_text","text":"NOBODY NOTICED"},"freeze"],"twist":["bw"]}. See get_editor_capabilities.')
        public String edits;
        @InvocableVariable(label='Hook visual' description='Hook 1 - what the first shot shows (e.g. "Nami close-up, tattoo visible")')
        public String hookVisual;
        @InvocableVariable(label='Hook text' description='Hook 2 - on-screen text in the first 2 seconds, max 5 words (e.g. "SHE HID THIS FOR YEARS")')
        public String hookText;
        @InvocableVariable(label='Hook spoken' description='Hook 3 - the exact first spoken line (e.g. "Nami\'s tattoo is not just a design.")')
        public String hookSpoken;
        @InvocableVariable(label='Share reason' description='Why a viewer would SEND this Reel to a friend (e.g. "send it to your friend who loves Nami")')
        public String shareReason;
    }
    public class Result {
        @InvocableVariable(label='Outcome' description='Whether rendering started')
        public String outcome;
    }

    @InvocableMethod(label='Submit Plan' description='Locks in the plan for a scheduled Reel slot and starts rendering it.')
    public static List<Result> run(List<Request> requests) {
        Request q = requests[0];
        Result r = new Result();
        Anime_Content__c c = ShowrunnerSupport.reel(q.reelId);
        if (c.Status__c != 'Queued' && c.Status__c != 'Planned') {
            r.outcome = 'Refused: ' + q.reelId + ' is already ' + c.Status__c + '.';
            return new List<Result>{ r };
        }
        // the evidence, from code (agents can misread it): the show's real record and the best alternative
        Map<String, Object> record = showRecord(q.show);
        if (record != null && String.valueOf(record.get('status')).startsWith('DROPPED')) {
            r.outcome = 'Refused: ' + q.show + ' is ' + record.get('status') + '. Pick another show. Best on this account: ' + best();
            return new List<Result>{ r };
        }
        Set<String> formats = new Set<String>();
        for (Schema.PicklistEntry e : Anime_Content__c.Format__c.getDescribe().getPicklistValues()) {
            formats.add(e.getValue());
        }
        Map<String, Object> plan = new Map<String, Object>{
            'show' => q.show == null ? null : q.show.trim(), 'topic' => q.topic, 'notes' => q.brief,
            'by' => 'Showrunner Planner', 'at' => Datetime.now()
        };
        if (q.format != null && formats.contains(q.format.trim())) {
            plan.put('format', q.format.trim());
            c.Format__c = q.format.trim();
        }
        ShowrunnerEditorCapabilities.addEditing(plan, q.style, q.edits);
        Map<String, Object> hooks = new Map<String, Object>();
        if (String.isNotBlank(q.hookVisual)) hooks.put('visual', q.hookVisual.abbreviate(200));
        if (String.isNotBlank(q.hookText)) hooks.put('text', q.hookText.abbreviate(40));
        if (String.isNotBlank(q.hookSpoken)) hooks.put('spoken', q.hookSpoken.abbreviate(200));
        if (!hooks.isEmpty()) plan.put('hooks', hooks);
        if (String.isNotBlank(q.shareReason)) plan.put('share_reason', q.shareReason.abbreviate(200));
        plan.put('scoreboard_at_plan', record);  // what the evidence really said, for the Strategist's audit
        c.Showrunner_Directive__c = JSON.serialize(plan).abbreviate(5000);
        c.Topic__c = q.topic == null ? c.Topic__c : q.topic.abbreviate(255);
        List<Anime__c> anime = [SELECT Id FROM Anime__c WHERE Name = :(String) plan.get('show') LIMIT 1];
        if (!anime.isEmpty()) {
            c.Anime__c = anime[0].Id;
        }
        update c;
        System.enqueueJob(new ReelDispatchQueueable(new List<Id>{ c.Id }, ReelDispatchQueueable.GENERATE));
        ShowrunnerSupport.log('Planner', 'Submit Plan', q.reelId, JSON.serialize(plan), false, 'info');
        r.outcome = 'Planned and rendering: ' + q.show + ' / ' + q.format + ' / ' + q.topic + '. Scoreboard fact check: '
            + (record == null ? q.show + ' has no scored Reels yet (this is an exploration slot)'
               : q.show + ' avg index ' + record.get('avg_index') + ' over ' + record.get('n') + ' Reels, last verdicts (newest first) '
                 + record.get('last_verdicts')) + '. Best shows on this account: ' + best() + '.';
        return new List<Result>{ r };
    }

    static Map<String, Object> showRecord(String show) {
        if (String.isBlank(show)) return null;
        for (Object o : (List<Object>) Scoreboard.insights(Datetime.now(), null).get('by_show')) {
            Map<String, Object> m = (Map<String, Object>) o;
            String name = String.valueOf(m.get('name'));
            if (name.equalsIgnoreCase(show.trim()) || name.containsIgnoreCase(show.trim()) || show.trim().containsIgnoreCase(name)) return m;
        }
        return null;
    }

    static String best() {
        List<String> out = new List<String>();
        for (Object o : (List<Object>) Scoreboard.insights(Datetime.now(), null).get('by_show')) {
            Map<String, Object> m = (Map<String, Object>) o;
            if ((Integer) m.get('n') >= 2 && out.size() < 3) out.add(m.get('name') + ' ' + m.get('avg_index') + 'x (n=' + m.get('n') + ')');
        }
        return out.isEmpty() ? 'not enough data yet' : String.join(out, ', ');
    }
}