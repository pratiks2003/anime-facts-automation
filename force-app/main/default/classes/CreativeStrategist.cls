/**
 * Creative Strategist agent: before a Reel is written it decides WHAT to make and HOW it should look:
 * format, angle, target length and a Style (pick an existing one, give a Testing style its trial, or invent one).
 *
 * Every one of those is the agent's call, including the explore/exploit balance. Code used to roll dice for the mode and
 * to overrule the agent's format for "variety" - the owner's rule (8 Dec) is that we give the team the evidence and the
 * goal, never the answer. So this class now gathers evidence (which styles are still waiting for a trial, how the last
 * Reels were decided, the team's own explore_share, what we posted lately) and takes what the agent decides.
 * Code only refuses what it can know is unusable (a malformed style spec, a format name the pipeline cannot carry).
 */
public with sharing class CreativeStrategist {
    public static final String TEMPLATE = 'Insta_Creative_Strategist';
    /** Enough Testing styles in flight at once and none of them gets a fair trial; a capacity fact, not a strategy. */
    public static final Integer MAX_TESTING = 3;

    /**
     * request: {content_id, slot, scheduled_format, formats:[{name, about}], anime_hint, topic_hint}
     * returns: {format, angle, topic, anime, length_seconds, mode, style_name, style:{spec}, reasoning}
     */
    public static Map<String, Object> decide(Map<String, Object> request) {
        StyleLibrary.ensureSeeds();
        try {
            StyleLibrary.refreshStats();
        } catch (Exception e) {
            System.debug(LoggingLevel.WARN, 'style stats refresh failed: ' + e.getMessage());
        }
        List<Style__c> styles = StyleLibrary.usable();

        List<Object> library = new List<Object>();
        Integer testing = 0;
        List<Object> awaitingTrial = new List<Object>();
        for (Style__c s : styles) {
            library.add(StyleLibrary.describe(s));
            if (s.Status__c != 'Testing') {
                continue;
            }
            testing++;
            Integer done = s.Reels__c == null ? 0 : s.Reels__c.intValue();
            if (done < StyleLibrary.TRIAL_REELS) {
                awaitingTrial.add(new Map<String, Object>{ 'name' => s.Name, 'reels_so_far' => done,
                    'reels_still_needed' => StyleLibrary.TRIAL_REELS - done, 'last_used' => s.Last_Used__c });
            }
        }
        Map<String, Object> agentReq = new Map<String, Object>{
            'styles_awaiting_trial' => awaitingTrial,
            'invent_room' => testing < MAX_TESTING,
            'explore_share' => Playbook.getAll().get('explore_share'),
            'recent_modes' => recentModes(),
            'slot' => request.get('slot'),
            'scheduled_format' => request.get('scheduled_format'),
            'formats' => request.get('formats'),
            'anime_hint' => request.get('anime_hint'),
            'topic_hint' => request.get('topic_hint'),
            'styles' => library,
            'recent_reels' => recentReels(),
            'trend_brief' => latestBrief(),
            'lessons' => lessons(),
            'style_limits' => request.get('style_limits')
        };
        Map<String, Object> out = PromptRunner.runJson(TEMPLATE, agentReq);

        String mode = chosenMode(out, awaitingTrial, testing);
        Style__c chosen = pickStyle(out, styles, mode);
        Map<String, Object> decision = new Map<String, Object>{
            'format' => allowedFormat(out.get('format'), request),
            'hot_topic' => out.get('hot_topic'),
            'breaking' => out.get('breaking') == true,
            'angle' => out.get('angle'),
            'topic' => out.get('topic'),
            'anime' => out.get('anime'),
            'length_seconds' => out.get('length_seconds'),
            'mode' => mode,
            'style_name' => chosen.Name,
            'style' => JSON.deserializeUntyped(chosen.Spec__c),
            'reasoning' => out.get('reasoning'),
            'needs_trending_sound' => out.get('needs_trending_sound') == true
        };
        record((String) request.get('content_id'), chosen, decision);
        return decision;
    }

    /**
     * The mode the agent chose. Code does not pick it and does not second-guess it; it only declines a mode the library
     * cannot actually carry right now (no style is waiting for a trial, or there is no room for another Testing style),
     * and falls back to exploit when the agent named nothing - a default for silence, not an override.
     */
    @TestVisible
    private static String chosenMode(Map<String, Object> out, List<Object> awaitingTrial, Integer testing) {
        String wanted = out == null || out.get('mode') == null ? '' : String.valueOf(out.get('mode')).trim().toLowerCase();
        if (wanted == 'test') {
            return awaitingTrial.isEmpty() ? 'exploit' : 'test';
        }
        if (wanted == 'invent') {
            return testing < MAX_TESTING ? 'invent' : 'exploit';
        }
        return 'exploit';
    }

    /** How the last Reels were decided, so the agent can see the real explore/exploit balance instead of guessing. */
    private static List<String> recentModes() {
        List<String> modes = new List<String>();
        for (Anime_Content__c c : [
            SELECT Strategy__c FROM Anime_Content__c
            ORDER BY CreatedDate DESC LIMIT 12
        ]) {
            Object parsed = ShowrunnerSupport.parse(c.Strategy__c);
            if (parsed instanceof Map<String, Object> && ((Map<String, Object>) parsed).get('mode') != null) {
                modes.add(String.valueOf(((Map<String, Object>) parsed).get('mode')));
            }
        }
        return modes;
    }

    private static Style__c pickStyle(Map<String, Object> out, List<Style__c> styles, String mode) {
        if (mode == 'invent' && out.get('new_style') instanceof Map<String, Object>) {
            Map<String, Object> ns = (Map<String, Object>) out.get('new_style');
            Object spec = ns.get('spec');
            String name = String.valueOf(ns.get('name') == null ? 'Invented ' + Datetime.now().format('MMdd-HHmm') : ns.get('name')).abbreviate(80);
            if (spec instanceof Map<String, Object>) {
                ((Map<String, Object>) spec).put('name', name);
                for (Style__c s : styles) {
                    if (s.Name == name) {
                        name = (name + ' ' + Datetime.now().format('MMdd')).abbreviate(80);
                    }
                }
                Style__c created = new Style__c(
                    Name = name,
                    Status__c = 'Testing',
                    Origin__c = 'Invented',
                    Description__c = String.valueOf(ns.get('why') == null ? '' : ns.get('why')).abbreviate(2000),
                    Spec__c = JSON.serialize(spec)
                );
                insert created;
                return created;
            }
        }
        String wanted = String.valueOf(out.get('style_name'));
        for (Style__c s : styles) {
            if (s.Name == wanted && (mode != 'test' || s.Status__c == 'Testing')) {
                return s;
            }
        }
        // the agent named nothing usable: code picks per mode
        for (Style__c s : styles) {
            if (mode == 'test' && s.Status__c == 'Testing') {
                return s;
            }
        }
        for (Style__c s : styles) {
            if (s.Status__c == 'Active') {
                return s; // ordered by performance
            }
        }
        return styles[0];
    }

    /**
     * The agent's format, whatever it is. Formats are not a fixed list (owner, 8 Dec) - a name we have never used is
     * allowed and gets measured on the scoreboard like any other, the same rule submit_plan follows. Code only checks
     * that the name is something the pipeline can carry, and falls back to the slot record's placeholder on silence.
     * There is no variety rule here any more: whether repeating a format helps or bores the feed is the agent's read
     * of recent_reels, not a thing code can know.
     */
    @TestVisible
    private static String allowedFormat(Object proposed, Map<String, Object> request) {
        String f = proposed == null ? '' : String.valueOf(proposed).trim();
        if (f.length() > 0 && f.length() <= 40 && Pattern.matches('[A-Za-z0-9][A-Za-z0-9 \\-\'&/]*', f)) {
            return f;
        }
        return (String) request.get('scheduled_format');
    }

    private static List<Object> recentReels() {
        List<Object> rows = new List<Object>();
        for (Anime_Content__c c : [
            SELECT Format__c, Anime__r.Name, Hook__c, Quality_Score__c, Style__r.Name, Topic__c, Slot__c, CreatedDate, Strategy__c,
                (SELECT Views__c, Avg_Watch_Time_Ms__c, Shares__c, Saves__c FROM Social_Posts__r LIMIT 1)
            FROM Anime_Content__c
            WHERE Status__c IN ('Published', 'Rendered', 'Approved')
            ORDER BY CreatedDate DESC
            LIMIT 12
        ]) {
            Map<String, Object> row = new Map<String, Object>{
                'format' => c.Format__c, 'anime' => c.Anime__r == null ? null : c.Anime__r.Name, 'hook' => c.Hook__c,
                'topic' => c.Topic__c, 'style' => c.Style__r == null ? null : c.Style__r.Name, 'score' => c.Quality_Score__c,
                'slot' => c.Slot__c, 'created' => c.CreatedDate,
                'hot' => c.Strategy__c != null && c.Strategy__c.contains('"hot_topic":{')
            };
            if (!c.Social_Posts__r.isEmpty()) {
                Social_Post__c p = c.Social_Posts__r[0];
                row.put('views', p.Views__c);
                row.put('avg_watch_ms', p.Avg_Watch_Time_Ms__c);
                row.put('shares', p.Shares__c);
                row.put('saves', p.Saves__c);
            }
            rows.add(row);
        }
        return rows;
    }

    private static Object latestBrief() {
        List<Trend_Brief__c> briefs = [SELECT Brief_Date__c, Summary__c, Brief_JSON__c FROM Trend_Brief__c ORDER BY Brief_Date__c DESC, CreatedDate DESC LIMIT 1];
        if (briefs.isEmpty()) {
            return null;
        }
        try {
            return JSON.deserializeUntyped(briefs[0].Brief_JSON__c);
        } catch (Exception e) {
            return briefs[0].Summary__c;
        }
    }

    private static List<String> lessons() {
        List<String> out = new List<String>();
        for (Performance_Review__c r : [SELECT Hook_Lessons__c FROM Performance_Review__c ORDER BY Period_End__c DESC LIMIT 1]) {
            if (r.Hook_Lessons__c != null) {
                out.addAll(r.Hook_Lessons__c.split('\n'));
            }
        }
        for (Reference_Reel__c r : [SELECT Lessons__c FROM Reference_Reel__c WHERE Status__c = 'Done' ORDER BY Analyzed_At__c DESC LIMIT 3]) {
            if (r.Lessons__c == null) {
                continue;
            }
            out.addAll(r.Lessons__c.split('\n'));
        }
        return out;
    }

    private static void record(String contentId, Style__c style, Map<String, Object> decision) {
        style.Last_Used__c = Datetime.now();
        update new Style__c(Id = style.Id, Last_Used__c = style.Last_Used__c);
        if (String.isBlank(contentId)) {
            return;
        }
        List<Anime_Content__c> rows = [SELECT Id FROM Anime_Content__c WHERE External_Id__c = :contentId LIMIT 1];
        if (rows.isEmpty()) {
            return;
        }
        Map<String, Object> summary = decision.clone();
        summary.remove('style');
        update new Anime_Content__c(
            Id = rows[0].Id,
            Style__c = style.Id,
            Strategy__c = JSON.serialize(summary).abbreviate(5000),
            Needs_Trending_Sound__c = decision.get('needs_trending_sound') == true
        );
    }
}
