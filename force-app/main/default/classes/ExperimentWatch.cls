/**
 * Closes the loop on the team's own experiments: when every arm of a declared test (playbook "experiments") has the
 * number of posts the team said it wanted, it wakes the Strategist to decide - keep it, drop it, or run it longer.
 *
 * Without this a test fills up and nobody looks; with it, trial and error finishes by itself. The decision stays the
 * team's: this only says "your test is ready, here are the numbers".
 */
public with sharing class ExperimentWatch {
    public static final String ACTION = 'Experiment ready';

    /** Returns the tests we woke someone up for. */
    public static List<String> run(Datetime now) {
        List<String> woken = new List<String>();
        Map<String, Object> insights;
        try {
            insights = Scoreboard.insights(now, null);
        } catch (Exception e) {
            return woken;
        }
        Object tests = insights.get('tests');
        if (!(tests instanceof List<Object>)) return woken;
        Set<String> alreadyAsked = new Set<String>();
        for (Agent_Activity__c a : [SELECT Details__c FROM Agent_Activity__c
                                    WHERE Action__c = :ACTION AND CreatedDate >= :now.addDays(-7) LIMIT 50]) {
            if (a.Details__c != null) alreadyAsked.add(a.Details__c.substringBefore('\n').toLowerCase());
        }
        for (Object o : (List<Object>) tests) {
            if (!(o instanceof Map<String, Object>)) continue;
            Map<String, Object> t = (Map<String, Object>) o;
            if (t.get('yours') != true || t.get('ready_to_decide') != true) continue;
            String name = String.valueOf(t.get('test'));
            if (alreadyAsked.contains(name.toLowerCase())) continue;  // asked in the last week: let them finish
            String numbers = '';
            if (t.get('arms') instanceof List<Object>) {
                for (Object armObj : (List<Object>) t.get('arms')) {
                    Map<String, Object> arm = (Map<String, Object>) armObj;
                    numbers += '\n- ' + arm.get('arm') + ': index ' + arm.get('avg_index') + ' over ' + arm.get('n') + ' posts';
                }
            }
            String reason = 'Your experiment "' + name + '" has the posts you asked for (' + t.get('decide_after_n')
                + ' per arm).\nHypothesis: ' + t.get('hypothesis') + '\nResult so far: ' + t.get('verdict') + numbers
                + '\nDecide: keep the winning arm (update the playbook or tell the Planner), run it longer, or drop the idea - '
                + 'and write what you learned in the journal and add_knowledge so it is not retested.';
            ShowrunnerCheckIn.book('Strategist', 1, reason, null);
            ShowrunnerSupport.log('Strategist', ACTION, null, name + '\n' + reason, false, 'info');
            woken.add(name);
        }
        return woken;
    }
}
