/**
 * Showrunner action: rebuild a Reel with the Showrunner's instructions (different show / topic / format / notes).
 * Guardrail: at most ShowrunnerSupport.MAX_REMAKES per Reel; published Reels can't be remade.
 */
public with sharing class ShowrunnerRemakeReel {
    public class Request {
        @InvocableVariable(label='Reel ID' description='External id of the Reel to rebuild' required=true)
        public String reelId;
        @InvocableVariable(label='Instructions' description='What to fix, concretely (passed to the writers and editors)' required=true)
        public String notes;
        @InvocableVariable(label='Show' description='Optional: switch to this anime')
        public String show;
        @InvocableVariable(label='Topic' description='Optional: the exact topic / angle to cover')
        public String topic;
        @InvocableVariable(label='Format' description='Optional: one of the channel formats, e.g. Backstory, Fan Theory, Why It\'s Trending')
        public String format;
        @InvocableVariable(label='Style' description='Optional JSON object of editor style settings, e.g. {"transition":"flash","grading":"vivid","image_interval":1.8}. See get_editor_capabilities.')
        public String style;
        @InvocableVariable(label='Edits' description='Optional JSON object: scene role or scene number -> effects, e.g. {"hook":[{"fx":"impact_text","text":"NOBODY NOTICED"}],"4":["freeze"]}. See get_editor_capabilities.')
        public String edits;
        @InvocableVariable(label='Mode' description='reshoot = same script + voice, new pictures (picture problems); rewrite = same plan, new script (script / fact problems); replan = new show / topic / format (thin material). Default: replan if show/topic/format changes, else rewrite.')
        public String mode;
    }
    public class Result {
        @InvocableVariable(label='Outcome' description='Whether the remake started, or why not')
        public String outcome;
    }

    @InvocableMethod(label='Remake Reel' description='Rebuilds a held or failed Reel with new instructions (max 2 remakes per Reel).')
    public static List<Result> run(List<Request> requests) {
        Request q = requests[0];
        Result r = new Result();
        Anime_Content__c c = ShowrunnerSupport.reel(q.reelId);
        Integer done = c.Remakes__c == null ? 0 : c.Remakes__c.intValue();
        if (c.Status__c == 'Published' || c.Status__c == 'Publishing') {
            r.outcome = 'Refused: ' + q.reelId + ' is already published.';
            return new List<Result>{ r };
        }
        if (c.Status__c == 'Queued' || c.Status__c == 'Generating' || c.Status__c == 'Planned') {
            // two wake-ups for one hold used to start two rebuilds of the same Reel in the same second
            r.outcome = 'Refused: ' + q.reelId + ' is already being built (' + c.Status__c + '). Wait for it to finish.';
            return new List<Result>{ r };
        }
        if (done >= ShowrunnerSupport.MAX_REMAKES) {
            r.outcome = 'Refused: ' + q.reelId + ' has used its ' + ShowrunnerSupport.MAX_REMAKES + ' remakes, so this Reel gets no more rebuilds. '
                + 'Approve this version if it is good enough to post; otherwise let it go - the bank makes another Reel by itself.';
            return new List<Result>{ r };
        }
        Set<String> formats = new Set<String>();
        for (Schema.PicklistEntry e : Anime_Content__c.Format__c.getDescribe().getPicklistValues()) {
            formats.add(e.getValue());
        }
        // the Planner's direction (brief, hooks, share reason, style, topic) is kept; the Editor's fix is added on top
        Object old = ShowrunnerSupport.parse(c.Showrunner_Directive__c);
        Map<String, Object> directive = old instanceof Map<String, Object>
            ? new Map<String, Object>((Map<String, Object>) old) : new Map<String, Object>();
        directive.remove('mode');
        directive.remove('scoreboard_at_plan');
        if (!directive.containsKey('notes')) directive.put('notes', q.notes);
        directive.put('fix_notes', q.notes);
        directive.put('by', 'Showrunner');
        directive.put('at', Datetime.now());
        Boolean changesPlan = String.isNotBlank(q.show) || String.isNotBlank(q.topic) || String.isNotBlank(q.format);
        String mode = String.isBlank(q.mode) ? (changesPlan ? 'replan' : 'rewrite') : q.mode.trim().toLowerCase();
        if (mode != 'reshoot' && mode != 'rewrite' && mode != 'replan') {
            r.outcome = 'Refused: mode must be reshoot, rewrite or replan.';
            return new List<Result>{ r };
        }
        if (mode == 'reshoot' && changesPlan) mode = 'replan';  // a new show / topic needs a new script
        if (mode == 'reshoot' && String.isBlank(c.Script_JSON__c)) mode = 'rewrite';  // nothing to reshoot yet
        directive.put('mode', mode);
        if (String.isNotBlank(q.show)) directive.put('show', q.show.trim());
        if (String.isNotBlank(q.topic)) directive.put('topic', q.topic.trim());
        if (String.isNotBlank(q.format) && formats.contains(q.format.trim())) directive.put('format', q.format.trim());
        if (mode == 'replan') {
            directive.remove('hooks');  // the old hooks belong to the old topic
            if (changesPlan) directive.put('notes', q.notes);
        }
        if (String.isNotBlank(q.style) || String.isNotBlank(q.edits)) {
            ShowrunnerEditorCapabilities.addEditing(directive, q.style, q.edits);
        }
        c.Showrunner_Directive__c = JSON.serialize(directive).abbreviate(5000);
        c.Remakes__c = done + 1;
        if (mode != 'reshoot') {
            // A new script means the old one, its scenes and its checks describe a Reel that no longer exists. Left in
            // place they showed the agents Naruto scenes on a Reel already moved to One Piece (9 Dec), and they acted on them.
            c.Script_JSON__c = null;
        }
        c.Render_Report__c = null;
        c.QA_Issues__c = null;
        c.Edit_Score__c = null;
        c.Quality_Score__c = null;
        c.Status__c = 'Queued';
        c.Approval_Status__c = 'Pending';
        c.Hold_Reason__c = null;
        c.Error_Message__c = null;
        if (directive.containsKey('format')) c.Format__c = (String) directive.get('format');
        if (directive.containsKey('topic')) c.Topic__c = ((String) directive.get('topic')).abbreviate(255);
        if (String.isNotBlank(q.show)) {  // only when the Editor switches show (the kept Planner show is already linked)
            List<Anime__c> anime = [SELECT Id FROM Anime__c WHERE Name = :q.show.trim() LIMIT 1];
            c.Anime__c = anime.isEmpty() ? null : anime[0].Id;
        }
        update c;
        System.enqueueJob(new ReelDispatchQueueable(new List<Id>{ c.Id }, ReelDispatchQueueable.GENERATE));
        ShowrunnerSupport.log('Showrunner', 'Remake Reel', q.reelId, JSON.serialize(directive), false, 'info');
        r.outcome = 'Remake ' + (done + 1) + ' of ' + ShowrunnerSupport.MAX_REMAKES + ' (' + mode + ') started for ' + q.reelId + '.';
        return new List<Result>{ r };
    }
}