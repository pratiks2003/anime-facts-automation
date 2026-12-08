/**
 * Showrunner action: what the audience is actually saying - recent comments on our posts (with the reply we gave and
 * its category) and fan ideas collected from comments. Raw evidence for "what do they like / dislike"; no scoring here.
 */
public with sharing class ShowrunnerAudienceVoice {
    public class Request {
        @InvocableVariable(label='Count' description='How many recent comments (default 40, max 200)')
        public Integer count;
    }
    public class Result {
        @InvocableVariable(label='Audience voice' description='Comments, our replies and fan ideas as JSON')
        public String voiceJson;
    }

    @InvocableMethod(label='Get Audience Voice' description='Recent comments on our posts (text, our reply, category, which Reel / show) and fan ideas from comments.')
    public static List<Result> run(List<Request> requests) {
        Integer n = requests == null || requests.isEmpty() || requests[0] == null || requests[0].count == null ? 40 : requests[0].count;
        n = Math.max(1, Math.min(n, 200));
        List<Map<String, Object>> comments = new List<Map<String, Object>>();
        for (Comment_Reply__c c : [SELECT CreatedDate, Comment_Text__c, Reply_Text__c, Category__c, Status__c, Platform__c,
                                   Social_Post__r.Content__r.External_Id__c, Social_Post__r.Content__r.Format__c,
                                   Social_Post__r.Content__r.Anime__r.Name, Social_Post__r.Content__r.Topic__c,
                                   Content__r.External_Id__c, Content__r.Format__c, Content__r.Anime__r.Name, Content__r.Topic__c
                                   FROM Comment_Reply__c ORDER BY CreatedDate DESC LIMIT :n]) {
            Anime_Content__c reel = c.Content__r != null ? c.Content__r : (c.Social_Post__r == null ? null : c.Social_Post__r.Content__r);
            comments.add(new Map<String, Object>{ 'when' => c.CreatedDate, 'comment' => c.Comment_Text__c, 'our_reply' => c.Reply_Text__c,
                'category' => c.Category__c, 'status' => c.Status__c,
                'platform' => String.isBlank(c.Platform__c) ? 'Instagram' : c.Platform__c, 'reel' => reel == null ? null : reel.External_Id__c,
                'show' => reel == null || reel.Anime__r == null ? null : reel.Anime__r.Name,
                'format' => reel == null ? null : reel.Format__c, 'topic' => reel == null ? null : reel.Topic__c });
        }
        List<Map<String, Object>> ideas = new List<Map<String, Object>>();
        for (Topic_Idea__c t : [SELECT Name, Anime__c, Format__c, Source__c, Status__c, Votes__c, CreatedDate FROM Topic_Idea__c
                                ORDER BY CreatedDate DESC LIMIT 30]) {
            ideas.add(new Map<String, Object>{ 'idea' => t.Name, 'show' => t.Anime__c, 'format' => t.Format__c, 'source' => t.Source__c,
                'status' => t.Status__c, 'votes' => t.Votes__c, 'when' => t.CreatedDate });
        }
        // What viewers told us is WRONG with how we make them - the one kind of feedback no number of ours can show
        List<Map<String, Object>> craft = new List<Map<String, Object>>();
        for (Agent_Activity__c a : [SELECT CreatedDate, Details__c, Reel__c FROM Agent_Activity__c
                                    WHERE Action__c = :CommunityResource.CRAFT_ACTION AND Resolved__c = false
                                    ORDER BY CreatedDate DESC LIMIT 20]) {
            craft.add(new Map<String, Object>{ 'when' => a.CreatedDate, 'reel' => a.Reel__c, 'problem' => a.Details__c });
        }
        Result r = new Result();
        r.voiceJson = JSON.serialize(new Map<String, Object>{ 'comments' => comments, 'fan_ideas' => ideas,
            'craft_problems' => craft,
            'craft_problems_mean' => 'Viewers telling us how we got it wrong - a name the voice mangles, a quiz that answers '
                + 'itself, text nobody can read. These outrank our own taste and they never show up in views: a Reel with a '
                + 'butchered name still gets views, it just gets fewer of them for a reason nothing else can see. Fix the cause '
                + '(ask for a code change with request_improvement if it is the machine, not the writing), say so in the journal, '
                + 'and resolve it. An open one that keeps coming back is the most expensive thing on this list.',
            'note' => 'Instagram and YouTube comments. On YouTube, replies under our replies are included (in_reply_to); on Instagram only top-level comments are collected so far.' });
        return new List<Result>{ r };
    }
}