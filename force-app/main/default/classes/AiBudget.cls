/**
 * Daily AI budget. Every Prompt Builder / agent call is counted per day and category:
 *   reels (making Reels - never blocked), agents (Showrunner decisions - never blocked),
 *   comments (Community Manager replies - capped by the playbook's comment_ai_daily_budget, default 60).
 * Counts are kept in memory during a request and saved by flush() at the end (no DML before an AI call).
 * Refused / failed calls are recorded with the error, so the org's real limit can be learned.
 */
public with sharing class AiBudget {
    public class ExhaustedException extends Exception {
    }

    public static final Integer DEFAULT_COMMENT_BUDGET = 60;
    private static Map<String, Integer> calls = new Map<String, Integer>();
    private static Map<String, Integer> failures = new Map<String, Integer>();
    private static Map<String, String> lastError = new Map<String, String>();

    public static String categoryOf(String templateName) {
        return templateName == 'Insta_Community_Manager' ? 'comments' : 'reels';
    }

    public static String today() {
        return Datetime.now().format('yyyy-MM-dd', InstaAgentConfig.TIMEZONE_ID);
    }

    /** Calls already used today in a category (saved + this request). */
    public static Integer usedToday(String category) {
        List<AI_Usage__c> rows = [SELECT Calls__c FROM AI_Usage__c WHERE Key__c = :(today() + '|' + category) LIMIT 1];
        Integer saved = rows.isEmpty() || rows[0].Calls__c == null ? 0 : rows[0].Calls__c.intValue();
        return saved + (calls.containsKey(category) ? calls.get(category) : 0);
    }

    public static Integer commentBudget() {
        return Playbook.intValue('comment_ai_daily_budget', DEFAULT_COMMENT_BUDGET);
    }

    /** Throws Exhausted when a capped category has used its budget today. */
    public static void check(String category) {
        if (category == 'comments' && usedToday('comments') >= commentBudget()) {
            throw new ExhaustedException('Comment AI budget for today is used up (' + commentBudget() + ' calls). Replies resume tomorrow.');
        }
    }

    public static void note(String category) {
        calls.put(category, (calls.containsKey(category) ? calls.get(category) : 0) + 1);
    }

    public static void fail(String category, String error) {
        failures.put(category, (failures.containsKey(category) ? failures.get(category) : 0) + 1);
        lastError.put(category, String.valueOf(error).abbreviate(255));
    }

    /** Saves this request's counts. Call at the end of a request (after its AI calls). Never throws. */
    public static void flush() {
        if (calls.isEmpty() && failures.isEmpty()) return;
        try {
            Set<String> cats = new Set<String>(calls.keySet());
            cats.addAll(failures.keySet());
            Map<String, AI_Usage__c> existing = new Map<String, AI_Usage__c>();
            Set<String> keys = new Set<String>();
            for (String c : cats) keys.add(today() + '|' + c);
            for (AI_Usage__c u : [SELECT Key__c, Calls__c, Failures__c FROM AI_Usage__c WHERE Key__c IN :keys]) existing.put(u.Key__c, u);
            List<AI_Usage__c> rows = new List<AI_Usage__c>();
            for (String c : cats) {
                String key = today() + '|' + c;
                AI_Usage__c u = existing.containsKey(key) ? existing.get(key)
                    : new AI_Usage__c(Name = key, Key__c = key, Day__c = Date.valueOf(today()), Category__c = c, Calls__c = 0, Failures__c = 0);
                u.Calls__c = (u.Calls__c == null ? 0 : u.Calls__c) + (calls.containsKey(c) ? calls.get(c) : 0);
                u.Failures__c = (u.Failures__c == null ? 0 : u.Failures__c) + (failures.containsKey(c) ? failures.get(c) : 0);
                if (lastError.containsKey(c)) u.Last_Error__c = lastError.get(c);
                rows.add(u);
            }
            upsert rows Key__c;
            calls.clear();
            failures.clear();
            lastError.clear();
        } catch (Exception e) {
            System.debug(LoggingLevel.WARN, 'AiBudget.flush failed: ' + e.getMessage());
        }
    }

    /** Saves usage and passes a value through (for one-line use after an AI call). */
    public static String flushAfter(String value) {
        flush();
        return value;
    }

    /** Today's usage for the site / agents. */
    public static Map<String, Object> summary() {
        Map<String, Object> out = new Map<String, Object>{ 'day' => today(), 'comment_budget' => commentBudget() };
        for (AI_Usage__c u : [SELECT Category__c, Calls__c, Failures__c, Last_Error__c FROM AI_Usage__c WHERE Day__c = :Date.valueOf(today())]) {
            out.put(u.Category__c, new Map<String, Object>{ 'calls' => u.Calls__c, 'failures' => u.Failures__c, 'last_error' => u.Last_Error__c });
        }
        return out;
    }
}
