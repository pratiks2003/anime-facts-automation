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
        try { out.put('season', seasonShare(Datetime.now())); } catch (Exception e) { out.put('season', new Map<String, Object>()); }
        return out;
    }

    // ------------------------------------------------------------------------------------------------ current season

    /** Formats told from an airing show's newest episode (pipeline/planner.py EPISODE_FORMATS). */
    public static final Set<String> CURRENT_FORMATS = new Set<String>{ 'Episode Breakdown', 'Fans Are Asking',
        'Before Next Episode', 'Predictions', 'Season So Far', 'Hidden Gem', 'Week In Anime', 'Anime vs Manga' };
    /** An older story as the way into an airing show (pipeline/planner.py BRIDGE_FORMAT). */
    public static final String BRIDGE_FORMAT = 'Loved X? Watch This';
    /** Evergreen / news formats: never about an episode, so their script need not be read. */
    static final Set<String> OLDER_FORMATS = new Set<String>{ 'Fact', 'Hidden Details', 'Backstory', 'Fan Theory',
        'What If', 'Who Would Win', 'Ranking', 'Quiz', 'Behind the Scenes', 'This Week\'s Drops', 'Why It\'s Trending',
        'Hype Check', 'Season Preview', 'Just Announced' };
    public static final Integer SEASON_DAYS = 7;
    static final Set<String> MADE_STATUSES = new Set<String>{ 'Rendered', 'Approved', 'Publishing', 'Published' };

    /**
     * Owner, 11 Dec: the agents choose the mix (a goal, not a number); HQ shows it. Of the Reels posted and made in the
     * last 7 days, how many were about an airing show's latest episodes ("current"), how many bridged an older show to
     * an airing one ("bridge"), and how many were older stories. A format the team invented for an airing episode
     * counts as current: its script carries the episode (pipeline/run_reel.py writes "episode" / "fresh_until_utc").
     * Carousels, dry runs and test Reels are left out.
     */
    public static Map<String, Object> seasonShare(Datetime now) {
        Datetime since = now.addDays(-SEASON_DAYS);
        Map<Id, Anime_Content__c> made = new Map<Id, Anime_Content__c>([
            SELECT Id, External_Id__c, Format__c, Status__c, Topic__c, Anime__r.Name FROM Anime_Content__c
            WHERE CreatedDate >= :since AND Status__c IN :MADE_STATUSES AND Dry_Run__c = false
            AND (Slot__c = null OR Slot__c != :ReelSlotPlanner.CAROUSEL) AND (NOT External_Id__c LIKE 'R-TEST%')
            ORDER BY CreatedDate DESC LIMIT 200]);
        Set<Id> posted = new Set<Id>();
        Map<Id, Datetime> postedAt = new Map<Id, Datetime>();
        for (Social_Post__c p : [SELECT Content__c, Content__r.Slot__c, Content__r.Dry_Run__c, Content__r.External_Id__c, Published_At__c
                                 FROM Social_Post__c WHERE Published_At__c >= :since AND Content__c != null
                                 ORDER BY Published_At__c DESC LIMIT 300]) {
            if (p.Content__r.Slot__c == ReelSlotPlanner.CAROUSEL || p.Content__r.Dry_Run__c == true
                || String.valueOf(p.Content__r.External_Id__c).startsWith('R-TEST')) continue;
            posted.add(p.Content__c);
            if (!postedAt.containsKey(p.Content__c)) postedAt.put(p.Content__c, p.Published_At__c);
        }
        Set<Id> missing = posted.clone();
        missing.removeAll(made.keySet());
        if (!missing.isEmpty()) {  // posted this week, made before it
            made.putAll([SELECT Id, External_Id__c, Format__c, Status__c, Topic__c, Anime__r.Name FROM Anime_Content__c WHERE Id IN :missing]);
        }
        Set<Id> unknown = new Set<Id>();
        for (Anime_Content__c c : made.values()) {
            if (c.Format__c != BRIDGE_FORMAT && !CURRENT_FORMATS.contains(c.Format__c) && !OLDER_FORMATS.contains(c.Format__c)) unknown.add(c.Id);
        }
        Set<Id> episodeScripts = new Set<Id>();
        if (!unknown.isEmpty()) {  // a format the team invented: was it told from an airing episode?
            for (Anime_Content__c c : [SELECT Id, Script_JSON__c FROM Anime_Content__c WHERE Id IN :unknown LIMIT 50]) {
                String s = c.Script_JSON__c;
                if (s != null && (s.contains('"fresh_until_utc"') || s.contains('"episode": {') || s.contains('"episode":{'))) {
                    episodeScripts.add(c.Id);
                }
            }
        }
        Map<String, Integer> madeCounts = new Map<String, Integer>{ 'current' => 0, 'bridge' => 0, 'older' => 0 };
        Map<String, Integer> postedCounts = new Map<String, Integer>{ 'current' => 0, 'bridge' => 0, 'older' => 0 };
        List<Map<String, Object>> recent = new List<Map<String, Object>>();
        for (Anime_Content__c c : made.values()) {
            String k = seasonKind(c.Format__c, episodeScripts.contains(c.Id));
            if (MADE_STATUSES.contains(c.Status__c) && !missing.contains(c.Id)) madeCounts.put(k, madeCounts.get(k) + 1);
            if (posted.contains(c.Id)) {
                postedCounts.put(k, postedCounts.get(k) + 1);
                recent.add(new Map<String, Object>{ 'id' => c.External_Id__c, 'kind' => k, 'format' => c.Format__c,
                    'show' => clean(c.Anime__r == null ? c.Topic__c : c.Anime__r.Name, 80), 'at' => postedAt.get(c.Id) });
            }
        }
        return new Map<String, Object>{ 'days' => SEASON_DAYS, 'made' => shareOf(madeCounts), 'posted' => shareOf(postedCounts),
            'recent' => recent };
    }

    @TestVisible
    static String seasonKind(String format, Boolean episodeScript) {
        if (format == BRIDGE_FORMAT) return 'bridge';
        if (CURRENT_FORMATS.contains(format) || episodeScript == true) return 'current';
        return 'older';
    }

    static Map<String, Object> shareOf(Map<String, Integer> counts) {
        Integer total = counts.get('current') + counts.get('bridge') + counts.get('older');
        return new Map<String, Object>{ 'total' => total, 'current' => counts.get('current'), 'bridge' => counts.get('bridge'),
            'older' => counts.get('older'), 'pct' => total == 0 ? null : Math.round(100.0 * counts.get('current') / total) };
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
