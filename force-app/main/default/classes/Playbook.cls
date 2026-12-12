/**
 * The agents' own playbook: strategy settings they tune themselves (Agent_Playbook__c, one row per key).
 *
 * The agents own every value. Code only checks that a value is well-formed (JSON shape, HH:mm, a share between 0 and 1)
 * and enforces the one posting-safety ceiling the owner set (Instagram must not see bursts): at most MAX_POSTS_PER_DAY
 * scheduled posts, at least POST_GAP_MINUTES apart. Every change is logged in Strategy_Change__c with the baseline
 * (average performance index of the 10 Reels before); review() only MEASURES the Reels since - the agents decide
 * whether to keep a change (owner, 7 Dec: no automatic rollbacks).
 */
public with sharing class Playbook {
    /** Posting-safety ceiling (owner rule, same as the posting guard): 6 posts per 24 h, 90 min apart. */
    public static final Integer MAX_POSTS_PER_DAY = 6;
    public static final Integer POST_GAP_MINUTES = 90;
    public static final String OWNER = 'Owner';

    /** The owner's daily post limit (HQ settings, Daily_Post_Limit__c); MAX_POSTS_PER_DAY when unset. */
    public static Integer maxPerDay() {
        InstaAgent_Settings__c s = InstaAgentConfig.get();
        return s == null || s.Daily_Post_Limit__c == null ? MAX_POSTS_PER_DAY : Math.min(MAX_POSTS_PER_DAY, s.Daily_Post_Limit__c.intValue());
    }
    /** Schedule names (labels only; the agents decide what each is for). Carousel = image carousel, the rest are Reels. */
    public static final List<String> SLOT_NAMES = new List<String>{ 'Morning', 'Midday', 'Evening', 'Night', 'Extra', 'Carousel' };

    /** key -> [default JSON, explanation] */
    public static final Map<String, List<String>> SPEC = new Map<String, List<String>>{
        'explore_share' => new List<String>{ '0.2', 'Share of slots used to test something new (0-1); the rest repeat what is working.' },
        'drop_after_losers' => new List<String>{ '2', 'The scoreboard marks a show DROPPED after this many weak Reels in a row (0 = never). A label for you, not a block: you may still plan a dropped show.' },
        'drop_hours' => new List<String>{ '48', 'How long the DROPPED label stays on a show, in hours.' },
        'slot_times' => new List<String>{ '{"Morning":"09:00","Midday":"13:30","Evening":"19:00","Night":"03:00","Carousel":"21:00"}',
            'Your posting schedule, IST: Morning, Midday, Evening, Night and Extra are Reels, Carousel is the image carousel. Each is "HH:mm" or "off". '
            + 'The names are only labels - any time, any audience. Only ceiling: the owner\'s daily post limit (posting_ceiling in '
            + 'get_mission_progress, at most ' + MAX_POSTS_PER_DAY + ') and at least ' + POST_GAP_MINUTES + ' min apart. Send only the slots you change. This moves the real schedule.' },
        'ai_images_per_reel' => new List<String>{ '10', 'The most frames a Reel may DRAW. Real show pictures are used first and edited '
            + 'in our house style (owner, 10 Dec 2026: the drawn pictures were not up to the mark); a frame is drawn only for a shot '
            + 'that no real picture covers, and never for a named character, so most Reels draw few or none. The whole account shares '
            + '10,000 free Cloudflare Neurons a day (a drawn frame costs about 103); after that the runner draws on its own CPU, 10-60 s '
            + 'a frame. 0 = never draw.' },
        'style_defaults' => new List<String>{ '{}', 'Default editor style for every Reel (keys from get_editor_capabilities); the Planner can still override per Reel.' },
        'focus_shows' => new List<String>{ '[]', 'Shows to prioritise.' },
        'avoid_shows' => new List<String>{ '[]', 'Shows to avoid.' },
        'format_mix' => new List<String>{ '{}', 'Preferred formats with weights 0-1, e.g. {"Fan Theory":0.4}.' },
        'hook_rules' => new List<String>{ '[]', 'Hook / editing rules you have learned.' },
        'clip_accounts' => new List<String>{ '[]', 'Extra OFFICIAL Instagram accounts (studios / distributors / a show\'s own page) used as clip sources. Never fan or edit pages.' },
        'comment_ai_daily_budget' => new List<String>{ '60', 'AI calls per day for comment replies. One call answers a whole batch of new comments on a Reel; Reels are never limited.' },
        'edit_aliases' => new List<String>{ '{}', 'Names the agents use -> what the editor understands, e.g. {"roles":{"backstory":"fact"},"effects":{"versus_split":"versus"}}. Targets must be real roles / effects (get_editor_capabilities). Fixes "unknown role / effect" feature requests without code.' },
        'active_tests' => new List<String>{ '["hashtags","voice"]', 'The experiments you are running now (names you choose; get_scoreboard tests measures hashtags, voice, length, hook and share).' },
        'hashtag_share' => new List<String>{ '0.5', 'Share of posts that keep hashtags (0-1); the rest post without (a test: compare by_hashtags on the scoreboard).' },
        'trending_audio_share' => new List<String>{ '0.7', 'Share of Reels that get a licensed trending Instagram track (0-1); the rest keep library music so the scoreboard can compare.' },
        'watchlist' => new List<String>{ '[]', 'The Instagram pages you study (handles, no @, up to 20). Research reads their public posts every day and reports what beat their own normal (get_trends competitors). Add a page that is winning in our space, drop one that teaches us nothing - say why in the reason. Empty = the owner\'s original list.' },
        'experiments' => new List<String>{ '[]', 'Tests you are running, as [{"name":"hook","hypothesis":"a question hook beats a claim hook on YouTube","decide_after_n":6}]. '
            + '"name" must be the feature the Planner sets per Reel (get_scoreboard by_feature / tests, e.g. hook, length, voice, cover, yttitle). Plan both arms yourself, '
            + 'then get_scoreboard tests shows each arm\'s n and index; when every arm reaches decide_after_n you are woken up to decide and write the result in the journal.' },
        'youtube_watchlist' => new List<String>{ '[]', 'YouTube channels you study (channel ids or @handles, up to 10). Research reports their recent Shorts and view counts - our strongest signal, since YouTube is where our views are.' }
    };

    public static Map<String, Object> getAll() {
        Map<String, Object> out = new Map<String, Object>();
        Map<String, Agent_Playbook__c> rows = rows();
        for (String key : SPEC.keySet()) {
            Agent_Playbook__c r = rows.get(key);
            out.put(key, ShowrunnerSupport.parse(r == null || String.isBlank(r.Value__c) ? SPEC.get(key)[0] : r.Value__c));
        }
        return out;
    }

    /** Data GitHub writes for the agents (not tunable): trending audio list, followers online by hour, follower demographics. */
    public static Map<String, Object> data() {
        Map<String, Object> out = new Map<String, Object>();
        for (Agent_Playbook__c r : [SELECT Key__c, Value__c FROM Agent_Playbook__c WHERE Key__c IN ('audience_online_hours', 'audience_hours', 'audience_demographics', 'trending_audio', 'competitor_top_posts', 'picture_inventory', 'image_budget_today', 'airing_now')]) {
            Object v = ShowrunnerSupport.parse(r.Value__c);
            if (r.Key__c == 'audience_hours' && v instanceof Map<String, Object>) {
                ((Map<String, Object>) v).remove('state');  // raw readings: only GitHub needs them
            }
            if (r.Key__c == 'trending_audio' && v instanceof Map<String, Object>) {
                List<Object> tracks = (List<Object>) ((Map<String, Object>) v).get('tracks');
                v = new Map<String, Object>{ 'fetched_at' => ((Map<String, Object>) v).get('fetched_at'),
                    'tracks_available' => tracks == null ? 0 : tracks.size() };
            }
            out.put(r.Key__c, v);
        }
        return out;
    }

    public static Map<String, String> explanations() {
        Map<String, String> out = new Map<String, String>();
        for (String key : SPEC.keySet()) out.put(key, SPEC.get(key)[1]);
        return out;
    }

    public static Integer intValue(String key, Integer fallback) {
        try {
            Object v = getAll().get(key);
            return v == null ? fallback : Integer.valueOf(String.valueOf(v).split('\\.')[0]);
        } catch (Exception e) {
            return fallback;
        }
    }

    static Map<String, Agent_Playbook__c> rows() {
        Map<String, Agent_Playbook__c> out = new Map<String, Agent_Playbook__c>();
        for (Agent_Playbook__c r : [SELECT Id, Key__c, Value__c FROM Agent_Playbook__c WHERE Key__c IN :SPEC.keySet()]) {
            out.put(r.Key__c, r);
        }
        return out;
    }

    /** Validates and applies a change; returns a sentence for the agent ("Changed ..." or "Refused: ..."). */
    public static String change(String key, String valueJson, String reason, String agent) {
        if (!SPEC.containsKey(key)) {
            return 'Refused: unknown setting "' + key + '". Settings: ' + String.join(new List<String>(SPEC.keySet()), ', ') + '.';
        }
        Object value;
        try {
            value = JSON.deserializeUntyped(valueJson);
        } catch (Exception e) {
            return 'Refused: value must be JSON (e.g. 0.3, ["One Piece"], {"Morning":"08:30"}).';
        }
        if (key == 'slot_times' && value instanceof Map<String, Object> && getAll().get(key) instanceof Map<String, Object>) {
            Map<String, Object> merged = new Map<String, Object>((Map<String, Object>) getAll().get(key));
            merged.putAll((Map<String, Object>) value);  // a partial change never wipes the other slots
            value = merged;
        }
        String problem = validate(key, value);
        if (problem != null) {
            return 'Refused: ' + problem;
        }
        if (String.isBlank(reason)) {
            return 'Refused: give the reason / hypothesis with evidence from the scoreboard.';
        }
        if (key == 'slot_times' && agent != OWNER && InstaAgentConfig.get().Owner_Schedule__c == true) {
            return 'Refused: the owner sets the posting times on the HQ page now (' + maxPerDay() + ' a day). '
                + 'If you think other times would do better, write why in your journal; the owner decides.';
        }
        Object old = getAll().get(key);
        String oldJson = JSON.serialize(old);
        String newJson = JSON.serialize(value);
        if (oldJson == newJson) {
            return 'No change: ' + key + ' is already ' + newJson + '.';
        }
        apply(key, value);
        insert new Strategy_Change__c(Name = (agent + ': ' + key).abbreviate(80), Setting__c = key, Old_Value__c = oldJson,
            New_Value__c = newJson, Reason__c = reason.abbreviate(5000), Changed_By__c = agent, Status__c = 'Active',
            Baseline_Index__c = Scoreboard.averageIndex(Datetime.now(), 10), Reels_Since__c = 0);
        ShowrunnerSupport.log(agent, 'Changed playbook', null, key + ': ' + oldJson + ' -> ' + newJson + '\nWhy: ' + reason, false, 'info');
        return 'Changed ' + key + ' to ' + newJson + '. Its results are measured on get_playbook recent_changes; you decide whether to keep it.';
    }

    static void apply(String key, Object value) {
        Agent_Playbook__c row = rows().get(key);
        if (row == null) {
            row = new Agent_Playbook__c(Name = key, Key__c = key, Explanation__c = SPEC.get(key)[1]);
        }
        row.Value__c = JSON.serialize(value);
        upsert row;
        if (key == 'slot_times') {
            Map<String, Object> t = (Map<String, Object>) value;
            InstaAgent_Settings__c s = InstaAgentConfig.get();
            if (t.containsKey('Morning')) s.Morning_Slot_IST__c = slotValue(t.get('Morning'));
            if (t.containsKey('Midday')) s.Midday_Slot_IST__c = slotValue(t.get('Midday'));
            if (t.containsKey('Evening')) s.Evening_Slot_IST__c = slotValue(t.get('Evening'));
            if (t.containsKey('Night')) s.Night_Slot_IST__c = slotValue(t.get('Night'));
            if (t.containsKey('Extra')) s.Extra_Slot_IST__c = slotValue(t.get('Extra'));
            upsert s;
        }
    }

    /** "off" -> blank setting (slot paused). */
    static String slotValue(Object v) {
        String t = v == null ? '' : String.valueOf(v).trim();
        return t.equalsIgnoreCase('off') ? null : t;
    }

    public static String validate(String key, Object value) {
        if (key == 'explore_share' || key == 'trending_audio_share' || key == 'hashtag_share') return range(value, 0, 1);
        if (key == 'drop_after_losers' || key == 'drop_hours' || key == 'comment_ai_daily_budget') return range(value, 0, 100000);
        if (key == 'edit_aliases') {
            if (!(value instanceof Map<String, Object>)) return 'edit_aliases must be {"roles":{...},"effects":{...}}.';
            Map<String, Object> m = (Map<String, Object>) value;
            Set<String> roles = new Set<String>{ 'hook', 'fact', 'twist', 'theory', 'what_if', 'rank', 'outro', 'all' };
            Map<String, Object> caps = ShowrunnerEditorCapabilities.load();
            Set<String> effects = caps.get('effects') instanceof Map<String, Object> ? ((Map<String, Object>) caps.get('effects')).keySet() : new Set<String>();
            for (String part : m.keySet()) {
                if (part != 'roles' && part != 'effects') return 'edit_aliases has only "roles" and "effects".';
                if (!(m.get(part) instanceof Map<String, Object>)) return part + ' must be an object: alias -> target.';
                Map<String, Object> aliases = (Map<String, Object>) m.get(part);
                if (aliases.size() > 40) return 'at most 40 ' + part + ' aliases.';
                for (String alias : aliases.keySet()) {
                    String target = String.valueOf(aliases.get(alias));
                    if (part == 'roles' && !roles.contains(target)) return alias + ': "' + target + '" is not a role (' + String.join(new List<String>(roles), ', ') + ').';
                    if (part == 'effects' && !effects.isEmpty() && !effects.contains(target)) return alias + ': "' + target + '" is not an effect the editor has.';
                }
            }
            return null;
        }
        if (key == 'experiments') {
            if (!(value instanceof List<Object>)) return 'experiments must be a JSON list, e.g. [{"name":"hook","hypothesis":"...","decide_after_n":6}].';
            List<Object> items = (List<Object>) value;
            if (items.size() > 6) return 'at most 6 experiments at once (each one needs posts to fill its arms).';
            for (Object o : items) {
                if (!(o instanceof Map<String, Object>)) return 'each experiment is an object with name, hypothesis and decide_after_n.';
                Map<String, Object> e = (Map<String, Object>) o;
                String name = String.valueOf(e.get('name'));
                if (String.isBlank(name) || name == 'null' || name.length() > 40) return 'each experiment needs a short "name" (the feature you vary).';
                if (String.isBlank(String.valueOf(e.get('hypothesis'))) || String.valueOf(e.get('hypothesis')) == 'null') {
                    return '"' + name + '" needs a hypothesis: what you expect to happen and why.';
                }
                Decimal n;
                try {
                    n = Decimal.valueOf(String.valueOf(e.get('decide_after_n')));
                } catch (Exception ignored) {
                    return '"' + name + '" needs decide_after_n: how many posts per arm before you judge it.';
                }
                if (n < 4 || n > 40) return '"' + name + '" decide_after_n must be 4-40 posts per arm (fewer is noise).';
            }
            return null;
        }
        if (key == 'watchlist' || key == 'youtube_watchlist') {
            if (!(value instanceof List<Object>)) return key + ' must be a JSON list of handles, e.g. ["crunchyroll"].';
            List<Object> items = (List<Object>) value;
            Integer most = key == 'watchlist' ? 20 : 10;
            if (items.size() > most) return key + ' takes at most ' + most + ' pages (research reads them every day).';
            for (Object o : items) {
                if (!(o instanceof String)) return key + ' items must be strings.';
                String h = ((String) o).trim().removeStart('@');
                if (h.length() < 2 || h.length() > 80 || !Pattern.matches('[A-Za-z0-9._-]+', h)) {
                    return '"' + h + '" is not a handle (letters, numbers, dot, underscore, dash).';
                }
            }
            return null;
        }
        if (key == 'active_tests' || key == 'focus_shows' || key == 'avoid_shows' || key == 'hook_rules' || key == 'clip_accounts') {
            if (!(value instanceof List<Object>)) return key + ' must be a JSON list of strings.';
            for (Object o : (List<Object>) value) {
                if (!(o instanceof String) || ((String) o).length() > 500) return key + ' items must be strings (up to 500 characters).';
            }
            return null;
        }
        if (!(value instanceof Map<String, Object>)) return key + ' must be a JSON object.';
        Map<String, Object> m = (Map<String, Object>) value;
        if (key == 'format_mix') {
            Set<String> formats = new Set<String>();
            for (Schema.PicklistEntry e : Anime_Content__c.Format__c.getDescribe().getPicklistValues()) formats.add(e.getValue());
            for (String f : m.keySet()) {
                if (!formats.contains(f)) return 'unknown format "' + f + '".';
                String p = range(m.get(f), 0, 1);
                if (p != null) return f + ': ' + p;
            }
            return null;
        }
        if (key == 'slot_times') {
            List<Integer> minutes = new List<Integer>();
            for (String slot : m.keySet()) {
                if (!SLOT_NAMES.contains(slot)) return 'schedule names are ' + String.join(SLOT_NAMES, ', ') + ' (labels only - pick any time for each).';
                String t = String.valueOf(m.get(slot)).trim();
                if (t.equalsIgnoreCase('off') || String.isBlank(t)) continue;
                if (!Pattern.matches('([01][0-9]|2[0-3]):[0-5][0-9]', t)) return slot + ' must be HH:mm (IST) or "off".';
                minutes.add(Integer.valueOf(t.left(2)) * 60 + Integer.valueOf(t.right(2)));
            }
            if (minutes.size() > maxPerDay()) {
                return 'posting ceiling: the owner allows at most ' + maxPerDay() + ' posts a day (you scheduled ' + minutes.size() + ').';
            }
            minutes.sort();
            for (Integer i = 0; i < minutes.size() && minutes.size() > 1; i++) {
                Integer next = i + 1 < minutes.size() ? minutes[i + 1] : minutes[0] + 1440;  // also across midnight
                if (next - minutes[i] < POST_GAP_MINUTES) {
                    return 'posting-safety ceiling: posts must be at least ' + POST_GAP_MINUTES + ' min apart (two of yours are ' + (next - minutes[i]) + ' min apart).';
                }
            }
            return null;
        }
        if (key == 'style_defaults') {
            Map<String, Object> caps = ShowrunnerEditorCapabilities.load();
            Map<String, Object> style = (Map<String, Object>) caps.get('style');
            Map<String, Object> defaults = style == null ? new Map<String, Object>() : (Map<String, Object>) style.get('defaults');
            for (String k : m.keySet()) {
                if (defaults != null && !defaults.containsKey(k)) return 'unknown style setting "' + k + '" (see get_editor_capabilities).';
            }
            return null; // values are clamped by the editor itself
        }
        return null;
    }

    static String range(Object value, Decimal lo, Decimal hi) {
        Decimal d;
        try {
            d = Decimal.valueOf(String.valueOf(value));
        } catch (Exception e) {
            return 'must be a number between ' + lo + ' and ' + hi + '.';
        }
        return d < lo || d > hi ? 'must be between ' + lo + ' and ' + hi + '.' : null;
    }

    /** Measures active changes against their baseline (Reels since + their average index). Never reverts anything. */
    public static Integer review() {
        Integer measured = 0;
        List<Strategy_Change__c> changes = [SELECT Id, CreatedDate, Setting__c, Old_Value__c, New_Value__c, Baseline_Index__c, Changed_By__c
                                            FROM Strategy_Change__c WHERE Status__c = 'Active' ORDER BY CreatedDate DESC LIMIT 20];
        for (Strategy_Change__c ch : changes) {
            List<Anime_Content__c> since = Scoreboard.scoredSince(ch.CreatedDate);
            ch.Reels_Since__c = since.size();
            ch.Result_Index__c = Scoreboard.avg(since);
            measured++;
        }
        if (!changes.isEmpty()) {
            update changes;
        }
        return measured;
    }
}
