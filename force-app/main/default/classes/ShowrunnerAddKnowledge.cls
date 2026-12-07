/**
 * Showrunner action: add a note to one of the agents' own Data 360 libraries (Senpai_Craft, Senpai_Platforms,
 * Senpai_Learnings, Senpai_Audience). Notes are stored as Agent_Lesson__c rows (Library__c + Topic__c) and GitHub
 * (tools/sync_knowledge.py) uploads them into the library, so the search_* actions find them next time.
 */
public with sharing class ShowrunnerAddKnowledge {
    public static final Set<String> LIBRARIES = new Set<String>{ 'Senpai_Craft', 'Senpai_Platforms', 'Senpai_Learnings', 'Senpai_Audience' };

    public class Request {
        @InvocableVariable(label='Library' description='Senpai_Craft (how to make great Shorts/Reels), Senpai_Platforms (verified platform rules), Senpai_Learnings (what worked or failed on our channel), Senpai_Audience (what our fans like, dislike, ask for)' required=true)
        public String library;
        @InvocableVariable(label='Topic' description='Short topic name the note belongs to, e.g. hooks, youtube-titles, one-piece-fans' required=true)
        public String topic;
        @InvocableVariable(label='Note' description='The knowledge itself: specific and reusable (what, when it applies, why)' required=true)
        public String note;
        @InvocableVariable(label='Evidence' description='What it is based on: numbers, Reel ids, comments, or the official doc URL for platform rules')
        public String evidence;
        @InvocableVariable(label='Reel ID' description='Optional Reel it came from')
        public String reelId;
        @InvocableVariable(label='Agent' description='Who wrote it, e.g. Strategist')
        public String agent;
    }
    public class Result {
        @InvocableVariable(label='Outcome' description='What was saved')
        public String outcome;
    }

    @InvocableMethod(label='Add Knowledge' description='Adds a note to one of the team libraries in Data 360 (craft, platforms, learnings, audience). It is searchable after the next knowledge sync.')
    public static List<Result> run(List<Request> requests) {
        Request q = requests[0];
        Result r = new Result();
        String lib = normalise(q.library);
        String note = q.note == null ? '' : q.note.trim();
        if (lib == null || String.isBlank(note)) {
            r.outcome = 'Not saved: library must be one of ' + String.join(new List<String>(LIBRARIES), ', ') + ' and the note cannot be empty.';
            return new List<Result>{ r };
        }
        String topic = String.isBlank(q.topic) ? 'general' : q.topic.trim().toLowerCase().replaceAll('[^a-z0-9]+', '-').removeEnd('-').abbreviate(80);
        for (Agent_Lesson__c l : [SELECT Lesson__c FROM Agent_Lesson__c WHERE Library__c = :lib AND Topic__c = :topic AND Active__c = true LIMIT 200]) {
            if (l.Lesson__c != null && l.Lesson__c.startsWithIgnoreCase(note.abbreviate(1500))) {
                r.outcome = 'Already in ' + lib + '/' + topic + '.';
                return new List<Result>{ r };
            }
        }
        String body = note + (String.isBlank(q.evidence) ? '' : '\nEvidence: ' + q.evidence.trim());
        String author = String.isBlank(q.agent) ? 'Showrunner' : q.agent.trim().abbreviate(80);
        insert new Agent_Lesson__c(Name = note.abbreviate(80), Lesson__c = body.abbreviate(2000), Library__c = lib, Topic__c = topic,
            Active__c = true, Source_Reel__c = q.reelId, Recorded_By__c = author);
        ShowrunnerSupport.log(author, 'Add Knowledge', q.reelId, lib + '/' + topic + ': ' + body, false, 'info');
        r.outcome = 'Saved to ' + lib + '/' + topic + '. It becomes searchable after the next knowledge sync (GitHub, a few times a day, or run_job knowledge_sync).';
        return new List<Result>{ r };
    }

    public static String normalise(String library) {
        if (String.isBlank(library)) return null;
        String l = library.trim().toLowerCase().removeStart('senpai_').removeStart('senpai ');
        for (String name : LIBRARIES) {
            if (name.toLowerCase().removeStart('senpai_') == l) return name;
        }
        return null;
    }
}