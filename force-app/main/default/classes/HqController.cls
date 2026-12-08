/**
 * The owner's HQ page (public site, no login, READ-ONLY): one call returns everything the page shows.
 *
 * Security contract (the site guest can call it):
 *  - cacheable (Salesforce refuses DML in cacheable methods), no callouts, no jobs, no agent / AI calls;
 *  - reuses the read-only PublicAdminMirrorController (which already leaves out commenters' text, credentials, tokens,
 *    user names / ids) and adds the agents' journal, check-ins, activity and YouTube numbers per Short;
 *  - all free text passes through PublicAdminMirrorController.scrub (emails, tokens, ids) and is truncated.
 * Runs without sharing because the guest has no record access.
 */
public without sharing class HqController {
    private static final Integer TEXT = 600;

    @AuraEnabled(cacheable=true)
    public static Map<String, Object> dashboard(Long bucket) {
        Map<String, Object> out = new Map<String, Object>{ 'generatedAt' => Datetime.now() };
        try { out.put('overview', PublicAdminMirrorController.overview(bucket)); } catch (Exception e) { out.put('overview', new Map<String, Object>()); }
        try { out.put('growth', PublicAdminMirrorController.growth(bucket)); } catch (Exception e) { out.put('growth', new Map<String, Object>()); }
        try { out.put('health', PublicAdminMirrorController.health(bucket)); } catch (Exception e) { out.put('health', new Map<String, Object>()); }
        try { out.put('journal', journal()); } catch (Exception e) { out.put('journal', new List<Object>()); }
        try { out.put('checkins', checkins()); } catch (Exception e) { out.put('checkins', new List<Object>()); }
        try { out.put('activity', activity()); } catch (Exception e) { out.put('activity', new List<Object>()); }
        try { out.put('youtube', youtube()); } catch (Exception e) { out.put('youtube', new Map<String, Object>()); }
        try { out.put('audienceHours', audienceHours()); } catch (Exception e) { out.put('audienceHours', new Map<String, Object>()); }
        try { out.put('prs', pullRequests()); } catch (Exception e) { out.put('prs', new Map<String, Object>()); }
        try { out.put('failures', failures()); } catch (Exception e) { out.put('failures', new List<Object>()); }
        return out;
    }

    static String clean(Object value, Integer max) {
        return value == null ? null : PublicAdminMirrorController.scrub(String.valueOf(value), max);
    }

    public static List<Map<String, Object>> journal() {
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (Agent_Playbook__c row : [SELECT Value__c FROM Agent_Playbook__c WHERE Key__c = 'journal' LIMIT 1]) {
            Object parsed = ShowrunnerSupport.parse(row.Value__c);
            if (!(parsed instanceof List<Object>)) continue;
            for (Object o : (List<Object>) parsed) {
                if (out.size() >= 25 || !(o instanceof Map<String, Object>)) break;
                Map<String, Object> e = (Map<String, Object>) o;
                out.add(new Map<String, Object>{ 'at' => e.get('at'), 'agent' => clean(e.get('agent'), 40), 'kind' => clean(e.get('kind'), 20),
                    'reel' => clean(e.get('reel'), 40), 'entry' => clean(e.get('entry'), 1500) });
            }
        }
        return out;
    }

    public static List<Map<String, Object>> checkins() {
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (Agent_Activity__c a : [SELECT Agent__c, Reel__c, Details__c FROM Agent_Activity__c
                                    WHERE Action__c = 'Check-in' AND Resolved__c = false ORDER BY CreatedDate ASC LIMIT 20]) {
            Object parsed = ShowrunnerSupport.parse(a.Details__c);
            Map<String, Object> d = parsed instanceof Map<String, Object> ? (Map<String, Object>) parsed : new Map<String, Object>();
            out.add(new Map<String, Object>{ 'agent' => clean(a.Agent__c, 40), 'reel' => clean(a.Reel__c, 40), 'due' => d.get('due'),
                'reason' => clean(d.get('reason'), TEXT) });
        }
        return out;
    }

    /** What the agents did lately, in one line each (their own answer, not the prompt). */
    public static List<Map<String, Object>> activity() {
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (Agent_Activity__c a : [SELECT Agent__c, Action__c, Reel__c, Details__c, Severity__c, CreatedDate FROM Agent_Activity__c
                                    WHERE Action__c != 'Check-in' ORDER BY CreatedDate DESC LIMIT 40]) {
            out.add(new Map<String, Object>{ 'agent' => clean(a.Agent__c, 40), 'action' => clean(a.Action__c, 80), 'reel' => clean(a.Reel__c, 40),
                'severity' => a.Severity__c, 'when' => a.CreatedDate, 'text' => clean(summary(a.Action__c, a.Details__c), TEXT) });
        }
        return out;
    }

    @TestVisible
    static String summary(String action, String details) {
        if (String.isBlank(details)) return null;
        if (details.contains('\n\nShowrunner: ')) return details.substringAfter('\n\nShowrunner: ').trim();
        Object parsed = ShowrunnerSupport.parse(details);
        if (action == 'Submit Plan' && parsed instanceof Map<String, Object>) {
            Map<String, Object> p = (Map<String, Object>) parsed;
            String s = p.get('show') + ' · ' + p.get('format') + ' · ' + p.get('topic');
            if (p.get('prediction') != null) s += '\nPrediction: ' + p.get('prediction');
            if (p.get('youtube') instanceof Map<String, Object> && ((Map<String, Object>) p.get('youtube')).get('title') != null) {
                s += '\nYouTube title: ' + ((Map<String, Object>) p.get('youtube')).get('title');
            }
            return s;
        }
        return details.trim();
    }

    /** Jobs that failed in the last 24 h, with their Reel and what became of it (so the HQ can open that Reel's flow). */
    public static List<Map<String, Object>> failures() {
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (Video_Job__c j : [SELECT Job_Type__c, Error_Message__c, Stage__c, CreatedDate, Content__r.External_Id__c, Content__r.Status__c
                               FROM Video_Job__c WHERE Status__c = 'Failed' AND CreatedDate = LAST_N_DAYS:1
                               ORDER BY CreatedDate DESC LIMIT 5]) {
            if (j.CreatedDate < Datetime.now().addHours(-24)) continue;
            out.add(new Map<String, Object>{ 'reel' => j.Content__r == null ? null : clean(j.Content__r.External_Id__c, 40),
                'reelStatus' => j.Content__r == null ? null : j.Content__r.Status__c, 'type' => clean(j.Job_Type__c, 40),
                'error' => clean(String.isBlank(j.Error_Message__c) ? j.Stage__c : j.Error_Message__c, 300), 'when' => j.CreatedDate });
        }
        return out;
    }

    /** Open pull requests waiting for the owner (pipeline.pull_requests). Links only: approving happens on GitHub. */
    public static Map<String, Object> pullRequests() {
        for (Agent_Playbook__c row : [SELECT Value__c FROM Agent_Playbook__c WHERE Key__c = 'open_prs' LIMIT 1]) {
            Object v = ShowrunnerSupport.parse(row.Value__c);
            if (v instanceof Map<String, Object>) {
                return (Map<String, Object>) v;
            }
        }
        return new Map<String, Object>();
    }

    /** When the audience watches (pipeline.audience_hours), without the raw readings. */
    public static Map<String, Object> audienceHours() {
        for (Agent_Playbook__c row : [SELECT Value__c FROM Agent_Playbook__c WHERE Key__c = 'audience_hours' LIMIT 1]) {
            Object v = ShowrunnerSupport.parse(row.Value__c);
            if (v instanceof Map<String, Object>) {
                Map<String, Object> m = (Map<String, Object>) v;
                m.remove('state');
                return m;
            }
        }
        return new Map<String, Object>();
    }

    /** YouTube numbers per Short, keyed by Reel id. */
    public static Map<String, Object> youtube() {
        Map<String, Object> out = new Map<String, Object>();
        for (Anime_Content__c c : [SELECT External_Id__c, YouTube_Video_Id__c, YouTube_Views__c, YouTube_Index__c, YouTube_Avg_View_Pct__c
                                   FROM Anime_Content__c WHERE YouTube_Video_Id__c != null ORDER BY CreatedDate DESC LIMIT 40]) {
            out.put(c.External_Id__c, new Map<String, Object>{ 'id' => c.YouTube_Video_Id__c, 'views' => c.YouTube_Views__c,
                'index' => c.YouTube_Index__c, 'pct' => c.YouTube_Avg_View_Pct__c });
        }
        return out;
    }
}
