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
        @InvocableVariable(label='Prediction' description='Your prediction before it posts: views after 24 h on Instagram and on YouTube, and why (checked against reality in the post-mortem)')
        public String prediction;
        @InvocableVariable(label='YouTube title' description='Title written for YouTube Shorts viewers and search (max ~90 characters; #Shorts is added). Empty = taken from the caption.')
        public String youtubeTitle;
        @InvocableVariable(label='YouTube description' description='Description for YouTube (first line matters most; can include a question for comments and a few hashtags). Empty = the caption.')
        public String youtubeDescription;
        @InvocableVariable(label='YouTube tags' description='Optional comma-separated tags for YouTube, e.g. one piece, zoro, anime theory')
        public String youtubeTags;
        @InvocableVariable(label='Cover style' description='The cover layout people see before they tap: bottom (title over a fade at the bottom), top (title at the top, clear of YouTube\'s own Shorts title) or block (picture on top, a solid colour block carrying the title). Empty = your "cover" experiment decides, or our usual look.')
        public String coverStyle;
    }
    public class Result {
        @InvocableVariable(label='Outcome' description='Whether rendering started')
        public String outcome;
    }

    /** The cover layouts the editor can build (video/cover.py COVER_STYLES). */
    static final Set<String> COVER_STYLES = new Set<String>{ 'bottom', 'top', 'block' };

    @InvocableMethod(label='Submit Plan' description='Locks in the plan for a new Reel (a bank Reel or the carousel) and starts rendering it.')
    public static List<Result> run(List<Request> requests) {
        Request q = requests[0];
        Result r = new Result();
        Anime_Content__c c = ShowrunnerSupport.reel(q.reelId);
        if (c.Status__c != 'Queued' && c.Status__c != 'Planned') {
            r.outcome = 'Refused: ' + q.reelId + ' is already ' + c.Status__c + '.';
            return new List<Result>{ r };
        }
        r.outcome = startPlan(q, c, c.Slot__c == ReelQueue.SLOT);
        return new List<Result>{ r };
    }

    /**
     * Turn a plan into a rendering Reel. Shared by submit_plan (a slot that is due) and bank_reel
     * (a Reel made ahead of time for the queue); `banked` is the only difference, and it only changes
     * what is said back and when the post-mortem is booked - a banked Reel books its own when it posts.
     * Returns what the agent is told.
     */
    public static String startPlan(Request q, Anime_Content__c c, Boolean banked) {
        Result r = new Result();
        // A plan with no show is not a plan. The field is marked required on the invocable, but the
        // generated action schema carries required: [], so nothing ever told the model it had to
        // choose. A blank show used to pass straight through to the renderer, which then picked one
        // itself - from whichever show we happened to hold the most facts about. That is how an
        // underdog pick quietly became Black Clover. Ask again rather than decide for them.
        if (String.isBlank(q.show)) {
            return 'Refused: no show. Name the anime this Reel covers - any show, not only ones we have '
                + 'covered before (get_trends lists what is hot today including shows new to us, get_scoreboard '
                + 'has our own record, search_the_web is live). If we hold few facts on it the pipeline researches '
                + 'it before writing. Call it again with show set.';
        }
        // Owner, 9 Dec: one Reel per anime in the bank.
        String dup = c.Slot__c == ReelQueue.SLOT ? ReelQueue.duplicateShow(q.show, c.Id) : null;
        if (dup != null) {
            return 'Refused: the bank already has a Reel on ' + dup + ' (one Reel per anime - owner\'s rule). Choose a '
                + 'different anime and call it again. In the bank now: ' + String.join(ReelQueue.shows(c.Id), ', ') + '.';
        }
        // the evidence, from code (agents can misread it): the show's real record and the best alternative
        Map<String, Object> record = showRecord(q.show);
        // no refusal on DROPPED: the label is evidence for the agent, the call is the agent's (owner, 7 Dec)
        Set<String> formats = new Set<String>();
        for (Schema.PicklistEntry e : Anime_Content__c.Format__c.getDescribe().getPicklistValues()) {
            formats.add(e.getValue());
        }
        Map<String, Object> plan = new Map<String, Object>{
            'show' => q.show == null ? null : q.show.trim(), 'topic' => q.topic, 'notes' => q.brief,
            'by' => 'Showrunner Planner', 'at' => Datetime.now()
        };
        // Formats are not a fixed list (owner, 8 Dec): a format we have never used is allowed - the picklist is only
        // the ones we know. A new one is recorded and measured on the scoreboard like any other.
        String newFormat;
        if (q.format != null && String.isNotBlank(q.format.trim())) {
            String f = q.format.trim();
            if (f.length() <= 40 && Pattern.matches('[A-Za-z0-9][A-Za-z0-9 \\-\'&/]*', f)) {
                plan.put('format', f);
                c.Format__c = f;
                if (!formats.contains(f)) newFormat = f;
            } else {
                plan.put('format_refused', 'format must be a short name, up to 40 characters');
            }
        }
        ShowrunnerEditorCapabilities.addEditing(plan, q.style, q.edits);
        Map<String, Object> hooks = new Map<String, Object>();
        if (String.isNotBlank(q.hookVisual)) hooks.put('visual', q.hookVisual.abbreviate(200));
        if (String.isNotBlank(q.hookText)) hooks.put('text', q.hookText.abbreviate(40));
        if (String.isNotBlank(q.hookSpoken)) hooks.put('spoken', q.hookSpoken.abbreviate(200));
        if (!hooks.isEmpty()) plan.put('hooks', hooks);
        if (String.isNotBlank(q.shareReason)) plan.put('share_reason', q.shareReason.abbreviate(200));
        if (String.isNotBlank(q.prediction)) plan.put('prediction', q.prediction.trim().abbreviate(500));
        Map<String, Object> youtube = new Map<String, Object>();
        if (String.isNotBlank(q.youtubeTitle)) youtube.put('title', q.youtubeTitle.trim().abbreviate(90));
        if (String.isNotBlank(q.youtubeDescription)) youtube.put('description', q.youtubeDescription.trim().abbreviate(1500));
        if (String.isNotBlank(q.youtubeTags)) {
            List<String> tags = new List<String>();
            for (String t : q.youtubeTags.split(',')) if (String.isNotBlank(t) && tags.size() < 15) tags.add(t.trim().abbreviate(30));
            youtube.put('tags', tags);
        }
        if (!youtube.isEmpty()) plan.put('youtube', youtube);
        if (String.isNotBlank(q.coverStyle)) {
            String cs = q.coverStyle.trim().toLowerCase();
            if (COVER_STYLES.contains(cs)) {
                plan.put('cover_style', cs);
            } else {
                plan.put('cover_style_refused', 'cover style must be one of ' + String.join(new List<String>(COVER_STYLES), ', '));
            }
        }
        plan.put('scoreboard_at_plan', record);  // what the evidence really said, for the Strategist's audit
        c.Showrunner_Directive__c = JSON.serialize(plan).abbreviate(5000);
        c.Topic__c = q.topic == null ? c.Topic__c : q.topic.abbreviate(255);
        List<Anime__c> anime = [SELECT Id FROM Anime__c WHERE Name = :(String) plan.get('show') LIMIT 1];
        if (!anime.isEmpty()) {
            c.Anime__c = anime[0].Id;
        }
        update c;
        System.enqueueJob(new ReelDispatchQueueable(new List<Id>{ c.Id }, ReelDispatchQueueable.GENERATE));
        ShowrunnerSupport.log('Planner', banked ? 'Bank Reel' : 'Submit Plan', c.External_Id__c, JSON.serialize(plan), false, 'info');
        // the post-mortem: the Planner is woken a day after the slot to compare its prediction with what happened.
        // A banked Reel has no slot yet, so ReelQueue books it when the Reel is released into one.
        String booked = '';
        if (!banked) {
            Datetime slotAt = [SELECT Scheduled_For__c FROM Anime_Content__c WHERE Id = :c.Id].Scheduled_For__c;
            Integer hours = slotAt == null ? 26 : Math.max(1, (Integer) ((slotAt.getTime() - Datetime.now().getTime()) / 3600000) + 26);
            booked = ShowrunnerCheckIn.book('Planner', hours, 'Post-mortem for ' + c.External_Id__c + ': compare your prediction ('
                + (String.isBlank(q.prediction) ? 'none given' : q.prediction.trim().abbreviate(300)) + ') with the real numbers on Instagram and YouTube '
                + '(get_reel_report). Why was it right or wrong? Save what you learned (add_knowledge to Senpai_Learnings) and journal it.', c.External_Id__c);
        }
        r.outcome = (banked ? 'Banked and rendering (it posts at a slot once it is ready): '
                            : 'Planned and rendering: ') + q.show + ' / ' + q.format + ' / ' + q.topic + '. Scoreboard fact check: '
            + (record == null ? q.show + ' has no scored Reels yet (this is an exploration slot)'
               : q.show + ' avg index ' + record.get('avg_index') + ' over ' + record.get('n') + ' Reels, status ' + record.get('status') + ', last verdicts (newest first) '
                 + record.get('last_verdicts')) + '. Best shows on this account: ' + best() + '. '
            + (newFormat == null ? '' : 'NEW FORMAT: we have never posted a "' + newFormat + '" before, so there is no record to compare it with - '
               + 'say in the journal what made you try it and what would make it a keeper. ') + booked;
        return r.outcome;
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