/**
 * Showrunner action: make a Reel now, with no deadline, and keep it in the queue until a slot needs it.
 *
 * Same plan as submit_plan - show, topic, format, brief, hooks, style, YouTube copy - minus the one
 * thing a slot Reel cannot escape: a clock. Nothing publishes it. When a slot comes due the best
 * banked Reel takes it (ReelQueue), which is how an idea gets hours of work instead of 135 minutes.
 */
public with sharing class ShowrunnerBankReel {
    /**
     * The same plan submit_plan takes, without the slot id: this Reel has no slot yet. The fields are
     * declared here rather than reused so the action schema the model sees never asks for a reel id.
     */
    public class Request {
        @InvocableVariable(label='Show' description='The anime to cover' required=true)
        public String show;
        @InvocableVariable(label='Topic' description='The exact topic / angle, specific enough to hook in 1.5 seconds' required=true)
        public String topic;
        @InvocableVariable(label='Format' description='One channel format, e.g. Fan Theory, Backstory, Hidden Details, Who Would Win, Ranking, Why It\'s Trending' required=true)
        public String format;
        @InvocableVariable(label='Brief' description='Creative brief for writers and editors: hook idea, what to show, tone, why it will get views' required=true)
        public String brief;
        @InvocableVariable(label='Style' description='Optional JSON object of editor style settings. See get_editor_capabilities.')
        public String style;
        @InvocableVariable(label='Edits' description='Optional JSON object: scene role -> effects. See get_editor_capabilities.')
        public String edits;
        @InvocableVariable(label='Hook visual' description='Hook 1 - what the first shot shows')
        public String hookVisual;
        @InvocableVariable(label='Hook text' description='Hook 2 - on-screen text in the first 2 seconds, max 5 words')
        public String hookText;
        @InvocableVariable(label='Hook spoken' description='Hook 3 - the exact first spoken line')
        public String hookSpoken;
        @InvocableVariable(label='Share reason' description='Why a viewer would SEND this Reel to a friend')
        public String shareReason;
        @InvocableVariable(label='Prediction' description='Your prediction for views after 24 h on Instagram and YouTube, and why')
        public String prediction;
        @InvocableVariable(label='YouTube title' description='Title for YouTube Shorts viewers and search (max ~90 characters)')
        public String youtubeTitle;
        @InvocableVariable(label='YouTube description' description='Description for YouTube')
        public String youtubeDescription;
        @InvocableVariable(label='YouTube tags' description='Optional comma-separated tags for YouTube')
        public String youtubeTags;
        @InvocableVariable(label='Cover style' description='bottom, top or block. Empty = our usual look.')
        public String coverStyle;
    }

    /** The banked request as a plan submit_plan understands. */
    static ShowrunnerSubmitPlan.Request asPlan(Request q) {
        ShowrunnerSubmitPlan.Request p = new ShowrunnerSubmitPlan.Request();
        p.show = q.show; p.topic = q.topic; p.format = q.format; p.brief = q.brief;
        p.style = q.style; p.edits = q.edits;
        p.hookVisual = q.hookVisual; p.hookText = q.hookText; p.hookSpoken = q.hookSpoken;
        p.shareReason = q.shareReason; p.prediction = q.prediction;
        p.youtubeTitle = q.youtubeTitle; p.youtubeDescription = q.youtubeDescription; p.youtubeTags = q.youtubeTags;
        p.coverStyle = q.coverStyle;
        return p;
    }

    public class Result {
        @InvocableVariable(label='Outcome' description='Whether the Reel is being made and banked')
        public String outcome;
    }

    @InvocableMethod(label='Bank Reel' description='Makes a Reel with no deadline and keeps it in the queue for the next due slot.')
    public static List<Result> run(List<Request> requests) {
        Request q = requests[0];
        Result r = new Result();
        Integer depth = ReelQueue.depth();
        if (depth >= ReelQueue.MAX_DEPTH) {
            r.outcome = 'Refused: the queue already holds ' + depth + ' Reels, which is the ceiling (' + ReelQueue.MAX_DEPTH
                + '). It is a storage limit, not a judgement on the idea. The next due slots will draw these down; bank again then, '
                + 'or journal the idea so it is not lost.';
            return new List<Result>{ r };
        }
        if (!InstaAgentConfig.get().Automation_Enabled__c) {
            r.outcome = 'Refused: automation is switched off, so nothing can be rendered right now.';
            return new List<Result>{ r };
        }
        Datetime now = Datetime.now();
        Anime_Content__c c = new Anime_Content__c(
            Name = 'Bank · ' + now.format('d MMM HH:mm', InstaAgentConfig.TIMEZONE_ID),
            External_Id__c = 'Q-' + now.format('yyyyMMdd-HHmmss', InstaAgentConfig.TIMEZONE_ID),
            Format__c = 'Fact',
            Slot__c = ReelQueue.SLOT,
            Status__c = 'Queued',
            Approval_Status__c = 'Pending',
            Dry_Run__c = InstaAgentConfig.get().Dry_Run__c
        );
        insert c;
        // startPlan re-reads nothing: it fills in the plan, dispatches the render and reports back.
        r.outcome = ShowrunnerSubmitPlan.startPlan(asPlan(q), c, true) + ' Reel id ' + c.External_Id__c
            + '. ' + ReelQueue.summary();
        return new List<Result>{ r };
    }
}