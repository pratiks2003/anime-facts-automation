/**
 * POST /services/apexrest/insta/studio/comments
 * {"media_id": "...", "reel": {...}, "comments": [{"id": "...", "text": "...", "likes": n, "in_reply_to": "..."}],
 *  "platform": "Instagram" | "YouTube" (default Instagram), "reel_id": "R-..." (YouTube: which Reel the Short is)}
 * in_reply_to = what we said before, when the comment answers one of our replies (a conversation).
 * Community Manager agent writes a reply for every NEW comment, logs each one as a Comment_Reply__c
 * (spam / unsafe are logged as Skipped and never answered) and returns what GitHub should post.
 */
@RestResource(urlMapping='/insta/studio/comments')
global with sharing class CommunityResource {
    public static final Set<String> NO_REPLY = new Set<String>{ 'spam', 'unsafe' };

    @HttpPost
    global static void run() {
        try {
            runInner();
        } finally {
            AiBudget.flush();  // save this request's AI usage (after its AI calls)
        }
    }

    private static void runInner() {
        RestResponse res = RestContext.response;
        res.addHeader('Content-Type', 'application/json');
        try {
            Map<String, Object> request = (Map<String, Object>) JSON.deserializeUntyped(RestContext.request.requestBody.toString());
            List<Object> comments = (List<Object>) request.get('comments');
            String mediaId = (String) request.get('media_id');
            if (String.isBlank(mediaId) || comments == null || comments.isEmpty()) {
                res.statusCode = 400;
                res.responseBody = Blob.valueOf('{"error":"media_id and comments are required"}');
                return;
            }
            // only comments we have never handled
            Set<String> ids = new Set<String>();
            for (Object o : comments) {
                ids.add(String.valueOf(((Map<String, Object>) o).get('id')));
            }
            Set<String> handled = new Set<String>();
            for (Comment_Reply__c c : [SELECT Comment_Id__c FROM Comment_Reply__c WHERE Comment_Id__c IN :ids]) {
                handled.add(c.Comment_Id__c);
            }
            List<Object> fresh = new List<Object>();
            Map<String, String> textById = new Map<String, String>();
            for (Object o : comments) {
                Map<String, Object> c = (Map<String, Object>) o;
                String id = String.valueOf(c.get('id'));
                if (!handled.contains(id)) {
                    fresh.add(c);
                    textById.put(id, String.valueOf(c.get('text')));
                }
            }
            String platform = 'YouTube'.equalsIgnoreCase(String.valueOf(request.get('platform'))) ? 'YouTube' : 'Instagram';
            Boolean autoReply = InstaAgentConfig.get().Auto_Reply_Comments__c == true;
            if (fresh.isEmpty()) {
                res.statusCode = 200;
                res.responseBody = Blob.valueOf(JSON.serialize(new Map<String, Object>{ 'auto_reply' => autoReply, 'replies' => new List<Object>(), 'ideas_added' => 0 }));
                return;
            }
            Map<String, Object> out;
            try {
                out = PromptRunner.runJson(
                    'Insta_Community_Manager',
                    new Map<String, Object>{ 'reel' => request.get('reel'), 'platform' => platform, 'comments' => fresh }
                );
            } catch (AiBudget.ExhaustedException e) {  // Reels keep their AI; replies wait until tomorrow
                res.statusCode = 200;
                res.responseBody = Blob.valueOf(JSON.serialize(new Map<String, Object>{ 'auto_reply' => autoReply, 'replies' => new List<Object>(),
                    'ideas_added' => 0, 'budget_exhausted' => true, 'message' => e.getMessage() }));
                return;
            }
            List<String> researchLog = new List<String>();
            out = withResearch(out, request, platform, fresh, researchLog);
            Id postId;
            Id contentId;
            if (platform == 'Instagram') {
                List<Social_Post__c> posts = [SELECT Id, Content__c FROM Social_Post__c WHERE Instagram_Media_Id__c = :mediaId LIMIT 1];
                postId = posts.isEmpty() ? null : posts[0].Id;
                contentId = posts.isEmpty() ? null : posts[0].Content__c;
            } else {
                String reelId = String.valueOf(request.get('reel_id'));
                List<Anime_Content__c> reels = [SELECT Id FROM Anime_Content__c WHERE External_Id__c = :reelId OR YouTube_Video_Id__c = :mediaId LIMIT 1];
                contentId = reels.isEmpty() ? null : reels[0].Id;
            }
            Set<String> categories = new Set<String>();
            for (Schema.PicklistEntry e : Comment_Reply__c.Category__c.getDescribe().getPicklistValues()) {
                categories.add(e.getValue());
            }
            List<Comment_Reply__c> rows = new List<Comment_Reply__c>();
            List<Object> toPost = new List<Object>();
            Set<String> answered = new Set<String>();
            if (out.get('replies') instanceof List<Object>) {
                for (Object o : (List<Object>) out.get('replies')) {
                    Map<String, Object> r = (Map<String, Object>) o;
                    String id = String.valueOf(r.get('comment_id'));
                    if (!textById.containsKey(id) || answered.contains(id)) {
                        continue; // unknown or duplicate id from the model
                    }
                    answered.add(id);
                    String category = categories.contains(String.valueOf(r.get('category'))) ? String.valueOf(r.get('category')) : 'other';
                    String reply = r.get('reply') == null ? '' : String.valueOf(r.get('reply')).normalizeSpace().left(300);
                    Boolean skip = NO_REPLY.contains(category) || String.isBlank(reply);
                    rows.add(new Comment_Reply__c(
                        Comment_Id__c = id, Social_Post__c = postId, Content__c = contentId, Platform__c = platform,
                        Comment_Text__c = textById.get(id).left(2200),
                        Reply_Text__c = reply, Category__c = category, Status__c = skip ? 'Skipped' : 'Drafted'
                    ));
                    if (!skip && autoReply) {
                        toPost.add(new Map<String, Object>{ 'comment_id' => id, 'reply' => reply });
                    }
                }
            }
            upsert rows Comment_Id__c;
            if (postId != null) {
                update new Social_Post__c(Id = postId, Comments_Reviewed_At__c = Datetime.now());
            }
            for (String line : researchLog) {
                ShowrunnerSupport.log('Community', 'Checked the web for a reply', null, line, false, 'info');
            }
            Integer ideas = TopicBacklog.add(out.get('topic_ideas'), 'Comments');
            Integer problems = logCraftProblems(out.get('craft_problems'), contentId, platform);
            res.statusCode = 200;
            res.responseBody = Blob.valueOf(JSON.serialize(new Map<String, Object>{ 'auto_reply' => autoReply, 'replies' => toPost,
                'ideas_added' => ideas, 'craft_problems_logged' => problems }));
        } catch (Exception e) {
            res.statusCode = 500;
            res.responseBody = Blob.valueOf(JSON.serialize(new Map<String, Object>{ 'error' => e.getTypeName() + ': ' + e.getMessage() }));
        }
    }

    public static final Integer MAX_RESEARCH = 3;
    private static final Set<String> NO_RESEARCH = new Set<String>{ 'spam', 'unsafe', 'insult' };

    /**
     * Comments the Community Manager flagged with "research" (a question or claim the Reel does not settle): the agent
     * searches the web (read only), then the Community Manager rewrites only those replies with the evidence.
     * Any failure keeps the first drafts. Runs before any DML (the agent call is a callout).
     */
    @TestVisible
    private static Map<String, Object> withResearch(Map<String, Object> out, Map<String, Object> request, String platform,
                                                    List<Object> fresh, List<String> researchLog) {
        if (!(out.get('replies') instanceof List<Object>)) {
            return out;
        }
        Map<String, Map<String, Object>> commentById = new Map<String, Map<String, Object>>();
        for (Object o : fresh) {
            Map<String, Object> c = (Map<String, Object>) o;
            commentById.put(String.valueOf(c.get('id')), c);
        }
        Object reel = request.get('reel');
        String anime = reel instanceof Map<String, Object> ? String.valueOf(((Map<String, Object>) reel).get('anime')) : '';
        List<Object> researched = new List<Object>();
        for (Object o : (List<Object>) out.get('replies')) {
            if (researched.size() >= MAX_RESEARCH || !(o instanceof Map<String, Object>)) {
                continue;
            }
            Map<String, Object> r = (Map<String, Object>) o;
            String query = r.get('research') == null ? '' : String.valueOf(r.get('research')).normalizeSpace().left(200);
            Map<String, Object> comment = commentById.get(String.valueOf(r.get('comment_id')));
            if (String.isBlank(query) || comment == null || NO_RESEARCH.contains(String.valueOf(r.get('category')))) {
                continue;
            }
            String evidence;
            try {
                evidence = ShowrunnerEvents.ask(researchMessage(anime, String.valueOf(comment.get('text')), query));
            } catch (Exception e) {
                continue;
            }
            if (String.isBlank(evidence) || evidence.startsWith('Agent error')) {
                continue;
            }
            Map<String, Object> withEvidence = comment.clone();
            withEvidence.put('evidence', evidence.left(1200));
            researched.add(withEvidence);
            researchLog.add('Comment: ' + String.valueOf(comment.get('text')).left(200) + '\nSearched: ' + query + '\nFound: ' + evidence.left(600));
        }
        if (researched.isEmpty()) {
            return out;
        }
        try {
            Map<String, Object> second = PromptRunner.runJson(
                'Insta_Community_Manager',
                new Map<String, Object>{ 'reel' => reel, 'platform' => platform, 'comments' => researched }
            );
            Map<String, Object> better = new Map<String, Object>();
            if (second.get('replies') instanceof List<Object>) {
                for (Object o : (List<Object>) second.get('replies')) {
                    Map<String, Object> r = (Map<String, Object>) o;
                    if (r.get('reply') != null && String.isNotBlank(String.valueOf(r.get('reply')))) {
                        better.put(String.valueOf(r.get('comment_id')), r);
                    }
                }
            }
            List<Object> merged = new List<Object>();
            for (Object o : (List<Object>) out.get('replies')) {
                Map<String, Object> r = (Map<String, Object>) o;
                merged.add(better.containsKey(String.valueOf(r.get('comment_id'))) ? better.get(String.valueOf(r.get('comment_id'))) : r);
            }
            out.put('replies', merged);
        } catch (Exception e) {
            researchLog.add('Rewrite with evidence failed, kept the first drafts: ' + e.getMessage().left(200));
        }
        return out;
    }

    @TestVisible
    private static String researchMessage(String anime, String comment, String query) {
        return 'RESEARCH REQUEST for a fan comment reply, for the Insights subagent. Read only: do not update the playbook, '
            + 'submit plans, run jobs, book check-ins, add knowledge or write the journal. A fan on our ' + anime
            + ' Short wrote: "' + comment.left(500) + '". Use search_the_web once for: ' + query
            + '. Answer in at most 3 short lines: the answer, how sure (confirmed / debated / fan theory) and the source site. '
            + 'If the web has no clear answer, say "unclear".';
    }

    /** Areas a viewer can tell us we got wrong. Anything else is filed as 'other'. */
    public static final Set<String> CRAFT_AREAS = new Set<String>{ 'voice', 'on_screen_text', 'quiz', 'facts', 'pacing',
        'cover', 'audio', 'captions', 'other' };

    /**
     * A viewer telling us HOW we got it wrong - a mispronounced name, a quiz that answers itself, text nobody can read.
     * This used to have nowhere to go: the Community Manager could only write a witty reply, so the complaint died with
     * the joke ("Senpai clearly needs to retake pronunciation class", 8 Dec - the voice really was broken for weeks).
     * Now each one becomes evidence the Strategist and the Planner read in get_audience_voice.
     * Deduped for 14 days: the same problem reported twice is one open item, not two.
     */
    @TestVisible
    static Integer logCraftProblems(Object raw, String reelId, String platform) {
        if (!(raw instanceof List<Object>)) {
            return 0;
        }
        Set<String> open = new Set<String>();
        for (Agent_Activity__c a : [SELECT Details__c FROM Agent_Activity__c WHERE Action__c = :CRAFT_ACTION
                                    AND CreatedDate >= LAST_N_DAYS:14 AND Resolved__c = false LIMIT 200]) {
            open.add(key(a.Details__c));
        }
        List<Agent_Activity__c> rows = new List<Agent_Activity__c>();
        for (Object o : (List<Object>) raw) {
            if (!(o instanceof Map<String, Object>) || rows.size() >= 5) {
                continue;
            }
            Map<String, Object> c = (Map<String, Object>) o;
            String problem = c.get('problem') == null ? '' : String.valueOf(c.get('problem')).normalizeSpace();
            if (String.isBlank(problem)) {
                continue;
            }
            String area = CRAFT_AREAS.contains(String.valueOf(c.get('area'))) ? String.valueOf(c.get('area')) : 'other';
            String evidence = c.get('evidence') == null ? '' : String.valueOf(c.get('evidence')).normalizeSpace().left(500);
            String details = area + ': ' + problem.left(600)
                + (String.isBlank(evidence) ? '' : '\nA viewer said: "' + evidence + '"')
                + '\nPlatform: ' + platform + (String.isBlank(reelId) ? '' : ' · Reel: ' + reelId)
                + '\nThis came from a real viewer, not from our own taste. Fix the cause, then resolve it.';
            if (!open.add(key(details))) {
                continue;  // already open
            }
            rows.add(new Agent_Activity__c(Name = ('Craft problem · ' + area).abbreviate(80), Agent__c = 'Audience',
                Action__c = CRAFT_ACTION, Reel__c = reelId, Details__c = details.abbreviate(5000),
                Needs_Owner__c = false, Severity__c = 'warning'));
        }
        insert rows;
        return rows.size();
    }

    public static final String CRAFT_ACTION = 'Craft problem';

    /** Area + the first words of the problem: enough to tell "the voice mangles names" from a new complaint. */
    static String key(String details) {
        String first = String.isBlank(details) ? '' : details.split('\n')[0].toLowerCase();
        return first.left(70);
    }
}
