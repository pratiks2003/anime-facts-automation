/**
 * Showrunner action: the agents' own journal - what they are thinking, testing, predicting and learning, in their
 * own words. Newest first, kept in Agent_Playbook__c "journal" (JSON list) and shown to the owner on the website.
 */
public with sharing class ShowrunnerJournal {
    public static final String KEY = 'journal';
    public static final Integer MAX_CHARS = 30000;
    public static final Set<String> KINDS = new Set<String>{ 'thought', 'plan', 'prediction', 'result', 'lesson', 'question', 'idea' };

    public class Request {
        @InvocableVariable(label='Mode' description='write (add an entry) or read (recent entries). Default write.')
        public String mode;
        @InvocableVariable(label='Kind' description='thought, plan, prediction, result, lesson, question or idea')
        public String kind;
        @InvocableVariable(label='Entry' description='What you think / plan / predict / found, in plain words, with the numbers behind it')
        public String entry;
        @InvocableVariable(label='Agent' description='Who is writing, e.g. Planner, Strategist, Editor, Insights')
        public String agent;
        @InvocableVariable(label='Reel ID' description='Optional Reel this is about')
        public String reelId;
    }
    public class Result {
        @InvocableVariable(label='Journal' description='Outcome, or recent entries as JSON')
        public String journal;
    }

    @InvocableMethod(label='Journal' description='Your team journal: write what you are thinking, testing and predicting (the owner reads it on the website), or read recent entries to remember what you were working on.')
    public static List<Result> run(List<Request> requests) {
        Request q = requests[0];
        Result r = new Result();
        List<Object> entries = read();
        if (q.mode != null && q.mode.trim().equalsIgnoreCase('read')) {
            List<Object> recent = new List<Object>();
            for (Object o : entries) {
                if (recent.size() >= 25) break;
                recent.add(o);
            }
            r.journal = JSON.serialize(new Map<String, Object>{ 'entries' => recent, 'total' => entries.size() });
            return new List<Result>{ r };
        }
        if (String.isBlank(q.entry)) {
            r.journal = 'Nothing written: entry is empty.';
            return new List<Result>{ r };
        }
        String kind = q.kind != null && KINDS.contains(q.kind.trim().toLowerCase()) ? q.kind.trim().toLowerCase() : 'thought';
        write(String.isBlank(q.agent) ? 'Showrunner' : q.agent.trim().abbreviate(40), kind, q.entry.trim(), q.reelId);
        r.journal = 'Written (' + kind + ').';
        return new List<Result>{ r };
    }

    public static List<Object> read() {
        List<Agent_Playbook__c> rows = [SELECT Value__c FROM Agent_Playbook__c WHERE Key__c = :KEY LIMIT 1];
        Object parsed = rows.isEmpty() ? null : ShowrunnerSupport.parse(rows[0].Value__c);
        return parsed instanceof List<Object> ? (List<Object>) parsed : new List<Object>();
    }

    public static void write(String agent, String kind, String entry, String reelId) {
        List<Object> entries = new List<Object>();
        Map<String, Object> e = new Map<String, Object>{ 'at' => Datetime.now(), 'agent' => agent, 'kind' => kind, 'entry' => entry.abbreviate(1500) };
        if (String.isNotBlank(reelId)) e.put('reel', reelId.trim());
        entries.add(e);
        entries.addAll(read());
        String value = JSON.serialize(entries);
        while (value.length() > MAX_CHARS && entries.size() > 1) {
            entries.remove(entries.size() - 1);  // oldest falls off
            value = JSON.serialize(entries);
        }
        List<Agent_Playbook__c> rows = [SELECT Id FROM Agent_Playbook__c WHERE Key__c = :KEY LIMIT 1];
        Agent_Playbook__c row = rows.isEmpty()
            ? new Agent_Playbook__c(Name = KEY, Key__c = KEY, Explanation__c = 'The agents\' own journal (written by them, shown on the website).')
            : rows[0];
        row.Value__c = value;
        upsert row;
    }
}