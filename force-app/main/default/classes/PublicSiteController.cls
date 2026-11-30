/**
 * Backend for the PUBLIC "Senpai Secrets" site (guest users).
 * Runs without sharing because guests have no record access; every method therefore
 * selects explicit, non-sensitive fields and only published / verified / curated data.
 */
public without sharing class PublicSiteController {
    private static final Integer MAX_IDEA_LENGTH = 140;

    @AuraEnabled(cacheable=true)
    public static List<Map<String, Object>> latestReels(Integer limitSize) {
        Integer n = limitSize == null ? 6 : Math.max(1, Math.min(limitSize, 12));
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (Social_Post__c p : [
            SELECT Permalink__c, Published_At__c, Content__r.Name, Content__r.Format__c, Content__r.Anime__r.Name
            FROM Social_Post__c
            WHERE Status__c = 'Published' AND Permalink__c != null
            ORDER BY Published_At__c DESC
            LIMIT :n
        ]) {
            out.add(new Map<String, Object>{
                'permalink' => p.Permalink__c, 'publishedAt' => p.Published_At__c,
                'title' => p.Content__r == null ? null : p.Content__r.Name,
                'format' => p.Content__r == null ? null : p.Content__r.Format__c,
                'anime' => p.Content__r == null || p.Content__r.Anime__r == null ? null : p.Content__r.Anime__r.Name
            });
        }
        return out;
    }

    /** Popular episodes airing in the next 7 days, from AniList (times in IST). */
    @AuraEnabled(cacheable=true)
    public static List<Map<String, Object>> weeklyDrops() {
        Long nowSec = Datetime.now().getTime() / 1000;
        String query = 'query ($from: Int, $to: Int) { Page(perPage: 50) { airingSchedules(airingAt_greater: $from, airingAt_lesser: $to, sort: TIME) {'
            + ' episode airingAt media { id isAdult popularity averageScore siteUrl title { english romaji } coverImage { large } } } } }';
        HttpRequest req = new HttpRequest();
        req.setEndpoint('https://graphql.anilist.co');
        req.setMethod('POST');
        req.setHeader('Content-Type', 'application/json');
        req.setTimeout(20000);
        req.setBody(JSON.serialize(new Map<String, Object>{
            'query' => query, 'variables' => new Map<String, Object>{ 'from' => nowSec, 'to' => nowSec + 7 * 86400 }
        }));
        HttpResponse res = new Http().send(req);
        if (res.getStatusCode() != 200) {
            throw userError('Anime schedule is unavailable right now.');
        }
        Map<String, Object> data = (Map<String, Object>) ((Map<String, Object>) JSON.deserializeUntyped(res.getBody())).get('data');
        List<Object> schedules = (List<Object>) ((Map<String, Object>) data.get('Page')).get('airingSchedules');
        Map<Integer, Map<String, Object>> byShow = new Map<Integer, Map<String, Object>>();
        for (Object o : schedules) {
            Map<String, Object> s = (Map<String, Object>) o;
            Map<String, Object> m = (Map<String, Object>) s.get('media');
            if (m == null || m.get('isAdult') == true) {
                continue;
            }
            Integer id = (Integer) m.get('id');
            if (byShow.containsKey(id)) {
                continue; // first (earliest) episode this week
            }
            Map<String, Object> t = (Map<String, Object>) m.get('title');
            Datetime airs = Datetime.newInstance(((Long) (Integer) s.get('airingAt')) * 1000);
            byShow.put(id, new Map<String, Object>{
                'title' => t.get('english') != null ? t.get('english') : t.get('romaji'),
                'episode' => s.get('episode'),
                'airs' => airs.format('EEE d MMM, h:mm a', 'Asia/Kolkata') + ' IST',
                'airsAt' => airs,
                'popularity' => m.get('popularity'),
                'score' => m.get('averageScore'),
                'poster' => ((Map<String, Object>) m.get('coverImage')).get('large'),
                'url' => m.get('siteUrl')
            });
        }
        List<Map<String, Object>> shows = byShow.values();
        // top 8 by popularity, then shown in airing order
        List<Integer> pops = new List<Integer>();
        for (Map<String, Object> s : shows) {
            pops.add(s.get('popularity') == null ? 0 : (Integer) s.get('popularity'));
        }
        pops.sort();
        Integer cutoff = pops.size() > 8 ? pops[pops.size() - 8] : 0;
        List<Map<String, Object>> top = new List<Map<String, Object>>();
        for (Map<String, Object> s : shows) {
            if ((s.get('popularity') == null ? 0 : (Integer) s.get('popularity')) >= cutoff && top.size() < 8) {
                top.add(s);
            }
        }
        return top;
    }

    /** Verified, low-spoiler facts from the public GitHub knowledge base. */
    @AuraEnabled(cacheable=true)
    public static List<Map<String, Object>> facts() {
        String base = 'https://raw.githubusercontent.com/' + InstaAgentConfig.repository() + '/main/knowledge/';
        Map<String, Object> meta = (Map<String, Object>) JSON.deserializeUntyped(fetch(base + 'anime_metadata.json'));
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        Integer files = 0;
        for (Object o : (List<Object>) meta.get('anime')) {
            Map<String, Object> entry = (Map<String, Object>) o;
            if (files++ >= 12 || entry.get('knowledge_file') == null) {
                continue;
            }
            String body;
            try {
                body = fetch(base + (String) entry.get('knowledge_file'));
            } catch (Exception e) {
                continue; // anime registered but no facts file yet
            }
            for (String line : body.split('\n')) {
                if (String.isBlank(line)) {
                    continue;
                }
                Map<String, Object> r = (Map<String, Object>) JSON.deserializeUntyped(line);
                String spoiler = (String) r.get('spoiler_level');
                if (r.get('verified') == true && (spoiler == 'none' || spoiler == 'low') && r.get('canon_status') != 'theory') {
                    out.add(new Map<String, Object>{
                        'id' => r.get('id'), 'anime' => r.get('anime'), 'title' => r.get('title'),
                        'content' => r.get('content'), 'source' => r.get('source_url'), 'category' => r.get('category')
                    });
                }
            }
        }
        return out;
    }

    @AuraEnabled(cacheable=true)
    public static List<Map<String, Object>> ideas() {
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (Topic_Idea__c t : [
            SELECT Id, Name, Anime__c, Format__c, Votes__c FROM Topic_Idea__c WHERE Status__c = 'New' ORDER BY Votes__c DESC NULLS LAST, CreatedDate DESC LIMIT 12
        ]) {
            out.add(new Map<String, Object>{ 'id' => t.Id, 'idea' => t.Name, 'anime' => t.Anime__c, 'format' => t.Format__c, 'votes' => t.Votes__c == null ? 0 : t.Votes__c });
        }
        return out;
    }

    @AuraEnabled
    public static Integer vote(String ideaId) {
        Id parsed;
        try {
            parsed = Id.valueOf(ideaId);
        } catch (Exception e) {
            throw userError('Unknown idea.');
        }
        if (parsed.getSobjectType() != Topic_Idea__c.SObjectType) {
            throw userError('Unknown idea.');
        }
        List<Topic_Idea__c> rows = [SELECT Id, Votes__c FROM Topic_Idea__c WHERE Id = :parsed AND Status__c = 'New' LIMIT 1 FOR UPDATE];
        if (rows.isEmpty()) {
            throw userError('This idea is no longer open for votes.');
        }
        rows[0].Votes__c = (rows[0].Votes__c == null ? 0 : rows[0].Votes__c) + 1;
        update rows;
        return rows[0].Votes__c.intValue();
    }

    /** Public suggestions wait as "Suggested" until the admin approves them into the backlog. */
    @AuraEnabled
    public static void suggest(String anime, String idea) {
        String cleanIdea = clean(idea, MAX_IDEA_LENGTH);
        if (cleanIdea.length() < 8) {
            throw userError('Tell us a little more about your idea (8+ characters).');
        }
        if ([SELECT COUNT() FROM Topic_Idea__c WHERE Status__c = 'Suggested' AND CreatedDate = LAST_N_DAYS:1] >= 50) {
            throw userError('Lots of suggestions today - please try again tomorrow!');
        }
        insert new Topic_Idea__c(Name = cleanIdea.abbreviate(80), Anime__c = clean(anime, 120), Source__c = 'Public Vote', Status__c = 'Suggested', Votes__c = 1);
    }

    // ------------------------------------------------------------------ owner status (#status, read-only)

    /**
     * Read-only channel status for the owner on the public site (#status). Guests have no record access and
     * Playbook / Scoreboard / InstaAgentConfig.postingPolicy run "with sharing", so the counts are computed here.
     * Only plain, sanitized values leave this method: no emails, users, raw errors, raw hold reasons, plan JSON,
     * render reports, captions or settings other than the switches and posting limits.
     * bucket: any number (the page sends the current minute) so cached responses stay at most a minute old.
     */
    @AuraEnabled(cacheable=true)
    public static Map<String, Object> ownerStatus(Long bucket) {
        Datetime now = Datetime.now();
        Map<String, Object> out = new Map<String, Object>{ 'generatedAt' => now };
        try { out.put('today', statusToday(now)); } catch (Exception e) { out.put('today', new Map<String, Object>()); }
        try { out.put('recent', statusRecent()); } catch (Exception e) { out.put('recent', new List<Object>()); }
        try { out.put('decisions', statusDecisions()); } catch (Exception e) { out.put('decisions', new Map<String, Object>()); }
        try { out.put('health', statusHealth(now)); } catch (Exception e) { out.put('health', new Map<String, Object>()); }
        try { out.put('scoreboard', statusScoreboard(now)); } catch (Exception e) { out.put('scoreboard', new Map<String, Object>()); }
        return out;
    }

    @TestVisible
    private static Map<String, Object> statusToday(Datetime now) {
        Map<String, String> slots = statusSlots();
        Date today = Date.valueOf(now.format('yyyy-MM-dd', InstaAgentConfig.TIMEZONE_ID));
        String day = now.format('yyyyMMdd', InstaAgentConfig.TIMEZONE_ID);
        Map<String, String> idToSlot = new Map<String, String>();
        for (String name : slots.keySet()) {
            idToSlot.put('R-' + day + '-' + ReelSlotPlanner.SUFFIX.get(name), name);
        }
        Map<String, Anime_Content__c> bySlot = new Map<String, Anime_Content__c>();
        for (Anime_Content__c c : [
            SELECT External_Id__c, Status__c, Approval_Status__c, Hold_Reason__c, Topic__c, Format__c, Anime__r.Name,
                Script_JSON__c, Showrunner_Directive__c,
                (SELECT Permalink__c, Published_At__c FROM Social_Posts__r WHERE Status__c = 'Published' ORDER BY Published_At__c DESC LIMIT 1)
            FROM Anime_Content__c WHERE External_Id__c IN :idToSlot.keySet() AND Dry_Run__c = false
        ]) {
            bySlot.put(idToSlot.get(c.External_Id__c), c);
        }
        List<Map<String, Object>> rows = new List<Map<String, Object>>();
        Datetime next;
        String nextName;
        for (Integer d = 0; d < 2; d++) {
            for (String name : slots.keySet()) {
                Datetime at = ReelSlotPlanner.istToGmt(today.addDays(d), slots.get(name));
                if (at > now && (next == null || at < next)) {
                    next = at;
                    nextName = name;
                }
                if (d == 1) continue;
                Anime_Content__c c = bySlot.get(name);
                Social_Post__c p = c == null || c.Social_Posts__r.isEmpty() ? null : c.Social_Posts__r[0];
                List<String> state = slotState(c, at < now);
                rows.add(new Map<String, Object>{
                    'name' => name, 'time' => slots.get(name), 'at' => at, 'status' => state[0], 'tone' => state[1],
                    'reason' => state[2], 'show' => c == null ? null : AdminAppController.showOf(c, ShowrunnerSupport.parse(c.Showrunner_Directive__c)),
                    'topic' => c == null || c.Topic__c == null ? null : c.Topic__c.abbreviate(120), 'format' => c == null ? null : c.Format__c,
                    'permalink' => p == null ? null : p.Permalink__c, 'postedAt' => p == null ? null : p.Published_At__c
                });
            }
        }
        // time order (Night 03:00 first)
        for (Integer i = 1; i < rows.size(); i++) {
            Map<String, Object> x = rows[i];
            Integer j = i - 1;
            while (j >= 0 && (Datetime) rows[j].get('at') > (Datetime) x.get('at')) {
                rows[j + 1] = rows[j];
                j--;
            }
            rows[j + 1] = x;
        }
        return new Map<String, Object>{ 'slots' => rows, 'nextSlot' => nextName, 'nextSlotAt' => next };
    }

    /** Reel slots (settings) + the carousel time from the playbook, read here because Playbook runs with sharing. */
    private static Map<String, String> statusSlots() {
        Map<String, String> slots = new Map<String, String>();
        Map<String, String> enabled = ReelSlotPlanner.enabledSlots(InstaAgentConfig.get());
        for (String name : enabled.keySet()) {
            if (String.isNotBlank(enabled.get(name))) slots.put(name, enabled.get(name));
        }
        String carouselAt = ReelSlotPlanner.CAROUSEL_DEFAULT_TIME;
        List<Agent_Playbook__c> rows = [SELECT Value__c FROM Agent_Playbook__c WHERE Key__c = 'slot_times' LIMIT 1];
        Object times = rows.isEmpty() ? null : ShowrunnerSupport.parse(rows[0].Value__c);
        Object value = times instanceof Map<String, Object> ? ((Map<String, Object>) times).get(ReelSlotPlanner.CAROUSEL) : null;
        if (value != null) {
            String t = String.valueOf(value).trim();
            carouselAt = t.equalsIgnoreCase('off') ? null
                : (Pattern.matches('([01][0-9]|2[0-3]):[0-5][0-9]', t) ? t : ReelSlotPlanner.CAROUSEL_DEFAULT_TIME);
        }
        if (carouselAt != null) slots.put(ReelSlotPlanner.CAROUSEL, carouselAt);
        return slots;
    }

    /** [plain status, tone, short reason] for one slot. */
    @TestVisible
    private static List<String> slotState(Anime_Content__c c, Boolean slotPassed) {
        if (c == null) return new List<String>{ slotPassed ? 'Not made' : 'Planned', slotPassed ? 'bad' : 'muted', null };
        String hold = holdCategory(c.Hold_Reason__c);
        switch on c.Status__c {
            when 'Published' { return new List<String>{ 'Posted', 'good', null }; }
            when 'Failed' { return new List<String>{ 'Failed', 'bad', null }; }
            when 'Generating' { return new List<String>{ 'Making', 'info', null }; }
            when 'Approved', 'Publishing' { return new List<String>{ 'Posting', 'info', null }; }
            when 'Rendered' {
                if (c.Approval_Status__c == 'Rejected') return new List<String>{ 'Skipped', 'bad', hold };
                if (c.Approval_Status__c == 'Pending' && hold == 'posting limit') return new List<String>{ 'Waiting: posting limit', 'warn', hold };
                if (c.Approval_Status__c == 'Pending' && hold != null) return new List<String>{ 'Held by quality check', 'warn', hold };
                return new List<String>{ 'Posting', 'info', null };
            }
            when else { return new List<String>{ 'Planned', 'muted', null }; }
        }
    }

    /** A short category instead of the raw hold reason. */
    @TestVisible
    private static String holdCategory(String reason) {
        if (String.isBlank(reason)) return null;
        String r = reason.toLowerCase();
        if (r.contains('posting limit') || r.contains('post spacing')) return 'posting limit';
        if (r.contains('fact check') || r.contains('fact problem')) return 'quality check: facts';
        if (r.contains('picture') || r.contains('visual') || r.contains('edit quality') || r.contains('image') || r.contains('shot')) return 'quality check: pictures';
        if (r.contains('audio') || r.contains('music') || r.contains('voice') || r.contains('sound')) return 'quality check: sound';
        if (r.contains('quality score')) return 'quality check: score';
        if (r.startsWith('skipped')) return 'skipped';
        return 'quality check';
    }

    private static List<Map<String, Object>> statusRecent() {
        List<Map<String, Object>> rows = new List<Map<String, Object>>();
        for (Social_Post__c p : [
            SELECT Permalink__c, Published_At__c, Views__c, Shares__c, Saves__c, Platform__c,
                Content__r.Slot__c, Content__r.Format__c, Content__r.Verdict__c, Content__r.Performance_Index__c,
                Content__r.Anime__r.Name, Content__r.Script_JSON__c, Content__r.Showrunner_Directive__c
            FROM Social_Post__c WHERE Status__c = 'Published' AND Published_At__c = LAST_N_DAYS:7
            ORDER BY Published_At__c DESC LIMIT 40
        ]) {
            Anime_Content__c c = p.Content__r;
            rows.add(new Map<String, Object>{
                'show' => c == null ? null : AdminAppController.showOf(c, ShowrunnerSupport.parse(c.Showrunner_Directive__c)),
                'format' => c == null ? null : c.Format__c, 'slot' => c == null ? null : c.Slot__c,
                'postedAt' => p.Published_At__c, 'permalink' => p.Permalink__c, 'platform' => p.Platform__c,
                'views' => p.Views__c, 'shares' => p.Shares__c, 'saves' => p.Saves__c,
                'verdict' => c == null ? null : c.Verdict__c, 'index' => c == null ? null : c.Performance_Index__c
            });
        }
        return rows;
    }

    private static Map<String, Object> statusDecisions() {
        List<Map<String, Object>> rows = new List<Map<String, Object>>();
        for (Agent_Activity__c a : [
            SELECT Agent__c, Action__c, Reel__c, Details__c, CreatedDate FROM Agent_Activity__c
            WHERE Needs_Owner__c = false AND Action__c NOT IN ('Note for owner', 'Handled event')
            ORDER BY CreatedDate DESC LIMIT 10
        ]) {
            rows.add(new Map<String, Object>{ 'agent' => a.Agent__c, 'action' => a.Action__c, 'reel' => a.Reel__c,
                'at' => a.CreatedDate, 'summary' => summarize(a.Action__c, a.Details__c) });
        }
        Integer needsOwner = [SELECT COUNT() FROM Agent_Activity__c
                              WHERE Resolved__c = false AND (Needs_Owner__c = true OR Action__c = 'Note for owner')];
        return new Map<String, Object>{ 'items' => rows, 'needsOwner' => needsOwner };
    }

    /** One short, sanitized line (max 160 chars): never plan JSON, emails, links, record ids or tokens. */
    @TestVisible
    private static String summarize(String action, String details) {
        String d = details == null ? '' : details.trim();
        if (d.startsWith('{') || d.startsWith('[')) {
            Object parsed = ShowrunnerSupport.parse(d);
            Map<String, Object> j = parsed instanceof Map<String, Object> ? (Map<String, Object>) parsed : new Map<String, Object>();
            if (action == 'Submit Plan') {
                String show = j.get('show') == null ? null : clean(String.valueOf(j.get('show')), 60);
                String format = j.get('format') == null ? null : clean(String.valueOf(j.get('format')), 40);
                return 'Planned ' + (show == null ? 'the next Reel' : show) + (format == null ? '' : ' (' + format + ')') + '.';
            }
            if (action == 'Remake Reel') return 'Asked for a remake with new edits.';
            return 'Updated its settings.';
        }
        String line = d.split('\n')[0];
        line = line.replaceAll('[\\w.+-]+@[\\w-]+(\\.[\\w-]+)+', '[hidden]')
            .replaceAll('https?://\\S+', '[link]')
            .replaceAll('\\b(?=[a-zA-Z0-9]*[0-9])[a-zA-Z0-9]{15}(?:[a-zA-Z0-9]{3})?\\b', '')
            .replaceAll('[A-Za-z0-9_\\-]{24,}', '[hidden]')
            .normalizeSpace();
        return line.abbreviate(160);
    }

    private static Map<String, Object> statusHealth(Datetime now) {
        InstaAgent_Settings__c s = InstaAgentConfig.get();
        Map<String, Object> h = new Map<String, Object>{
            'automationOn' => s.Automation_Enabled__c == true, 'dryRun' => s.Dry_Run__c == true,
            'postLimitOn' => s.Post_Limit_Enabled__c != false,
            'maxPerDay' => s.Daily_Post_Limit__c == null ? 6 : s.Daily_Post_Limit__c.intValue(),
            'minGapMinutes' => s.Min_Post_Gap_Minutes__c == null ? 90 : s.Min_Post_Gap_Minutes__c.intValue(),
            'posts24h' => [SELECT COUNT() FROM Social_Post__c WHERE Status__c = 'Published' AND Published_At__c >= :now.addHours(-24)],
            'failedJobs24h' => [SELECT COUNT() FROM Video_Job__c WHERE Status__c IN ('Failed', 'Timed Out') AND CreatedDate >= :now.addHours(-24)]
        };
        List<Social_Post__c> m = [SELECT Metrics_Updated_At__c FROM Social_Post__c WHERE Metrics_Updated_At__c != null
                                  ORDER BY Metrics_Updated_At__c DESC LIMIT 1];
        h.put('metricsUpdatedAt', m.isEmpty() ? null : m[0].Metrics_Updated_At__c);
        List<Video_Job__c> jobs = [SELECT Job_Type__c, Stage__c, Status__c, CreatedDate, Content__r.External_Id__c FROM Video_Job__c
                                   WHERE Status__c IN ('Dispatched', 'Running') ORDER BY CreatedDate DESC LIMIT 1];
        if (!jobs.isEmpty()) {
            Video_Job__c j = jobs[0];
            h.put('activeJob', new Map<String, Object>{ 'type' => j.Job_Type__c, 'status' => j.Status__c,
                'stage' => j.Stage__c == null ? null : clean(j.Stage__c, 60), 'since' => j.CreatedDate,
                'reel' => j.Content__r == null ? null : j.Content__r.External_Id__c });
        }
        return h;
    }

    /** Average performance index by slot and by format, last 30 days (same rules as Scoreboard.insights). */
    private static Map<String, Object> statusScoreboard(Datetime now) {
        Map<String, List<Decimal>> bySlot = new Map<String, List<Decimal>>();
        Map<String, List<Decimal>> byFormat = new Map<String, List<Decimal>>();
        Integer n = 0;
        for (Anime_Content__c c : [SELECT Slot__c, Format__c, Performance_Index__c FROM Anime_Content__c
                                   WHERE Verdict__c != null AND Verdict__c != 'Too young' AND Performance_Index__c != null
                                   AND CreatedDate >= :now.addDays(-30) LIMIT 200]) {
            n++;
            addIndex(bySlot, c.Slot__c, c.Performance_Index__c);
            addIndex(byFormat, c.Format__c, c.Performance_Index__c);
        }
        return new Map<String, Object>{ 'scored' => n, 'bySlot' => ranked(bySlot, 6), 'byFormat' => ranked(byFormat, 6) };
    }

    private static void addIndex(Map<String, List<Decimal>> groups, String key, Decimal value) {
        key = String.isBlank(key) ? 'unknown' : key;
        if (!groups.containsKey(key)) groups.put(key, new List<Decimal>());
        groups.get(key).add(value);
    }

    private static List<Map<String, Object>> ranked(Map<String, List<Decimal>> groups, Integer top) {
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (String key : groups.keySet()) {
            Decimal sum = 0;
            for (Decimal v : groups.get(key)) sum += v;
            Map<String, Object> g = new Map<String, Object>{ 'name' => key, 'n' => groups.get(key).size(),
                'avgIndex' => (sum / groups.get(key).size()).setScale(2) };
            Integer i = 0;
            while (i < out.size() && (Decimal) out[i].get('avgIndex') >= (Decimal) g.get('avgIndex')) i++;
            if (i == out.size()) out.add(g); else out.add(i, g);
        }
        while (out.size() > top) out.remove(out.size() - 1);
        return out;
    }

    private static AuraHandledException userError(String message) {
        AuraHandledException e = new AuraHandledException(message);
        e.setMessage(message); // otherwise Apex-side getMessage() is "Script-thrown exception"
        return e;
    }

    private static String clean(String value, Integer maxLength) {
        String s = value == null ? '' : value.stripHtmlTags().normalizeSpace();
        return s.left(maxLength);
    }

    private static String fetch(String url) {
        HttpRequest req = new HttpRequest();
        req.setEndpoint(url);
        req.setMethod('GET');
        req.setTimeout(15000);
        HttpResponse res = new Http().send(req);
        if (res.getStatusCode() != 200) {
            throw new CalloutException('HTTP ' + res.getStatusCode() + ' for ' + url);
        }
        return res.getBody();
    }
}
