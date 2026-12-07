/**
 * PUBLIC, READ-ONLY mirror of the admin app for the "Senpai Secrets" site (/senpai/#status).
 *
 * Security contract (the site guest user can call every entry point of this class):
 *  - every entry point is cacheable (Aura "cacheable=true"): Salesforce refuses DML in cacheable methods, so nothing here can write;
 *  - no callouts, no queueables / jobs, no agent or AI calls, no emails;
 *  - only pure helpers of other classes are used (ShowrunnerSupport.parse, AdminAppController.showOf,
 *    ReelSlotPlanner.enabledSlots / istToGmt / rotation, InstaAgentConfig.get, DataRetention.storage);
 *    everything that queries data is copied here because those classes run "with sharing" (a guest would see nothing);
 *  - left out: commenters' comment text (third-party content), named / external credentials, tokens, user names,
 *    emails, user ids, the integration user. Free text passes through scrub() (emails, tokens, user ids) and is truncated;
 *  - row limits keep responses small (30 Reels, 30 posts, 50 comment replies, Live_Log only for the selected Reel).
 * Runs without sharing because guests have no record access (same model as PublicSiteController).
 * bucket: any number (the page sends a time bucket) so cached responses stay fresh.
 */
public without sharing class PublicAdminMirrorController {
    private static final Set<String> ACTIVE = new Set<String>{ 'Queued', 'Generating', 'Rendered', 'Approved', 'Publishing' };
    private static final Set<String> STATUSES = new Set<String>{ 'Planned', 'Queued', 'Generating', 'Rendered', 'Approved', 'Publishing',
        'Published', 'Failed', 'Rejected', 'Cancelled' };
    private static final List<String> STEPS = new List<String>{ 'Plan', 'Write', 'Edit', 'Quality check', 'Decide', 'Post', 'Live on IG' };
    private static final Integer TEXT_MAX = 4000;
    private static final Integer LOG_CHARS = 60000;
    private static final Integer MAX_EVENTS = 250;

    // ================================================================ Today + Reels (MissionControlController.getOverview)

    @AuraEnabled(cacheable=true)
    public static Map<String, Object> overview(Long bucket) {
        Datetime now = Datetime.now();
        Map<String, Object> out = new Map<String, Object>{ 'generatedAt' => now };
        try { out.put('autopilot', autopilot(now)); } catch (Exception e) { out.put('autopilot', new Map<String, Object>()); }
        try { out.put('inbox', inbox()); } catch (Exception e) { out.put('inbox', new List<Object>()); }
        try { out.put('reels', reels()); } catch (Exception e) { out.put('reels', new List<Object>()); }
        try { out.put('kpis', kpis()); } catch (Exception e) { out.put('kpis', new Map<String, Object>()); }
        try { out.put('postedToday', postedToday(now)); } catch (Exception e) { out.put('postedToday', new List<Object>()); }
        return out;
    }

    private static Map<String, Object> autopilot(Datetime now) {
        InstaAgent_Settings__c s = InstaAgentConfig.get();
        Map<String, Object> a = new Map<String, Object>{
            'automationEnabled' => s.Automation_Enabled__c == true,
            'dryRun' => s.Dry_Run__c == true,
            'reelsPerDay' => (s.Two_Reels_Per_Day__c != true ? 1 : (s.Three_Reels_Per_Day__c == true ? 3 : 2)) + (String.isNotBlank(s.Night_Slot_IST__c) ? 1 : 0)
        };
        Datetime next;
        String nextName;
        Map<String, String> slots = postingSlots(s);
        List<Map<String, Object>> schedule = new List<Map<String, Object>>();
        Date today = Date.valueOf(now.format('yyyy-MM-dd', InstaAgentConfig.TIMEZONE_ID));
        for (Integer d = 0; d < 2; d++) {
            for (String name : slots.keySet()) {
                Datetime at = ReelSlotPlanner.istToGmt(today.addDays(d), slots.get(name));
                if (d == 0) schedule.add(new Map<String, Object>{ 'name' => name, 'time' => slots.get(name), 'at' => at, 'done' => at < now });
                if (at > now && (next == null || at < next)) {
                    next = at;
                    nextName = name;
                }
            }
        }
        a.put('nextSlot', nextName);
        a.put('nextSlotAt', next);
        a.put('schedule', schedule);
        List<Anime_Content__c> active = [
            SELECT Id, External_Id__c, Slot__c, Status__c, Topic__c, Format__c, Anime__r.Name, Script_JSON__c, Showrunner_Directive__c, Cover_URL__c,
                (SELECT Stage__c, Status__c, Run_URL__c, CreatedDate FROM Video_Jobs__r ORDER BY CreatedDate DESC LIMIT 1)
            FROM Anime_Content__c WHERE Dry_Run__c = false AND CreatedDate = LAST_N_DAYS:2
                AND (Status__c IN ('Queued', 'Generating', 'Publishing')
                     OR (Status__c = 'Rendered' AND Approval_Status__c = 'Pending' AND Hold_Reason__c != null))
            ORDER BY CreatedDate DESC LIMIT 1
        ];
        if (!active.isEmpty()) {
            Anime_Content__c c = active[0];
            Video_Job__c job = c.Video_Jobs__r.isEmpty() ? null : c.Video_Jobs__r[0];
            a.put('active', new Map<String, Object>{
                'id' => c.External_Id__c, 'slot' => c.Slot__c, 'status' => c.Status__c, 'topic' => scrub(c.Topic__c, 500),
                'format' => c.Format__c, 'show' => showOf(c),
                'stage' => job == null ? null : scrub(job.Stage__c, 200), 'jobStatus' => job == null ? null : job.Status__c,
                'runUrl' => job == null ? null : job.Run_URL__c, 'cover' => c.Cover_URL__c,
                'step' => overviewStep(c.Status__c, job == null ? null : job.Stage__c)
            });
        }
        return a;
    }

    /** 0 Planned, 1 Rendering, 2 Quality check, 3 Posting, 4 Live (same rules as MissionControlController.step). */
    @TestVisible
    private static Integer overviewStep(String status, String stage) {
        String st = stage == null ? '' : stage.toLowerCase();
        if (status == 'Published') return 4;
        if (status == 'Publishing' || status == 'Approved' || st.contains('publish') || st.contains('post spacing')) return 3;
        if (status == 'Rendered' || st.contains('quality') || st.contains('review') || st.contains('qa')) return 2;
        if (status == 'Generating' || st.contains('render') || st.contains('writ') || st.contains('research') || st.contains('script')) return 1;
        return 0;
    }

    private static List<Map<String, Object>> inbox() {
        List<Map<String, Object>> rows = new List<Map<String, Object>>();
        for (Agent_Activity__c a : [
            SELECT Id, Agent__c, Action__c, Reel__c, Details__c, Severity__c, CreatedDate
            FROM Agent_Activity__c WHERE Needs_Owner__c = true AND Resolved__c = false ORDER BY CreatedDate DESC LIMIT 20
        ]) {
            rows.add(activity(a, 1500));
        }
        return rows;
    }

    private static List<Map<String, Object>> reels() {
        List<Map<String, Object>> rows = new List<Map<String, Object>>();
        for (Anime_Content__c c : [
            SELECT Id, External_Id__c, Slot__c, Anime__r.Name, Script_JSON__c, Format__c, Topic__c, Status__c, Performance_Index__c, Verdict__c,
                Scored_At__c, Remakes__c, Showrunner_Directive__c, Render_Report__c, Cover_URL__c, Video_URL__c, Quality_Score__c,
                Scheduled_For__c, CreatedDate,
                (SELECT Views__c, Reach__c, Shares__c, Saves__c, Likes__c, Comments__c, Avg_Watch_Time_Ms__c, Permalink__c,
                        Published_At__c FROM Social_Posts__r ORDER BY CreatedDate DESC LIMIT 1)
            FROM Anime_Content__c ORDER BY CreatedDate DESC LIMIT 30
        ]) {
            Map<String, Object> directive = asMap(ShowrunnerSupport.parse(c.Showrunner_Directive__c));
            Map<String, Object> report = asMap(ShowrunnerSupport.parse(c.Render_Report__c));
            Map<String, Object> visual = asMap(report.get('visual_qa'));
            Social_Post__c p = c.Social_Posts__r.isEmpty() ? null : c.Social_Posts__r[0];
            rows.add(new Map<String, Object>{
                'id' => c.External_Id__c, 'slot' => c.Slot__c, 'show' => showOf(c),
                'format' => c.Format__c, 'topic' => scrub(c.Topic__c, 500), 'status' => c.Status__c,
                'index' => c.Performance_Index__c, 'verdict' => c.Verdict__c, 'scoredAt' => c.Scored_At__c,
                'remakes' => c.Remakes__c, 'cover' => c.Cover_URL__c, 'video' => c.Video_URL__c,
                'scheduledFor' => c.Scheduled_For__c, 'createdDate' => c.CreatedDate,
                'plannedBy' => str(directive.get('by'), 60),
                'effects' => effects(directive.get('edits'), report.get('effects_used')),
                'editScore' => visual.get('edit_score'), 'directionScore' => visual.get('direction_score'),
                'qualityScore' => c.Quality_Score__c,
                'views' => p == null ? null : p.Views__c, 'reach' => p == null ? null : p.Reach__c,
                'shares' => p == null ? null : p.Shares__c, 'saves' => p == null ? null : p.Saves__c,
                'likes' => p == null ? null : p.Likes__c, 'comments' => p == null ? null : p.Comments__c,
                'watchSeconds' => p == null || p.Avg_Watch_Time_Ms__c == null ? null : (p.Avg_Watch_Time_Ms__c / 1000).setScale(1),
                'permalink' => p == null ? null : p.Permalink__c, 'publishedAt' => p == null ? null : p.Published_At__c
            });
        }
        return rows;
    }

    private static Map<String, Object> kpis() {
        Map<String, Object> k = new Map<String, Object>();
        Decimal views = 0, watch = 0;
        Integer watchN = 0;
        for (Social_Post__c p : [SELECT Views__c, Avg_Watch_Time_Ms__c FROM Social_Post__c
                                 WHERE Status__c = 'Published' AND Published_At__c = LAST_N_DAYS:7 LIMIT 500]) {
            views += p.Views__c == null ? 0 : p.Views__c;
            if (p.Avg_Watch_Time_Ms__c != null) {
                watch += p.Avg_Watch_Time_Ms__c;
                watchN++;
            }
        }
        k.put('views7d', views);
        k.put('avgWatchSeconds', watchN == 0 ? null : (watch / watchN / 1000).setScale(1));
        Integer winners = 0, losers = 0, scored = 0;
        Decimal indexSum = 0;
        for (Anime_Content__c c : [SELECT Verdict__c, Performance_Index__c FROM Anime_Content__c
                                   WHERE Performance_Index__c != null AND CreatedDate = LAST_N_DAYS:30 LIMIT 500]) {
            scored++;
            indexSum += c.Performance_Index__c;
            if (c.Verdict__c == 'Winner') winners++;
            if (c.Verdict__c == 'Loser') losers++;
        }
        k.put('winners', winners);
        k.put('losers', losers);
        k.put('avgIndex', scored == 0 ? null : (indexSum / scored).setScale(2));
        k.put('scored', scored);
        Map<String, Object> policy = postingPolicy();
        k.put('posts24h', policy.get('posts_last_24h'));
        k.put('maxPerDay', policy.get('max_per_day'));
        return k;
    }

    private static List<Map<String, Object>> postedToday(Datetime now) {
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (Social_Post__c p : [SELECT Published_At__c, Permalink__c, Views__c, Content__r.External_Id__c, Content__r.Topic__c,
                                 Content__r.Format__c, Content__r.Verdict__c, Content__r.Cover_URL__c, Content__r.Script_JSON__c,
                                 Content__r.Anime__r.Name, Content__r.Showrunner_Directive__c
                                 FROM Social_Post__c WHERE Status__c = 'Published' AND Published_At__c >= :now.addHours(-24)
                                 ORDER BY Published_At__c LIMIT 30]) {
            Anime_Content__c c = p.Content__r;
            out.add(new Map<String, Object>{
                'id' => c == null ? null : c.External_Id__c, 'publishedAt' => p.Published_At__c, 'permalink' => p.Permalink__c,
                'views' => p.Views__c, 'topic' => c == null ? null : scrub(c.Topic__c, 500), 'format' => c == null ? null : c.Format__c,
                'verdict' => c == null ? null : c.Verdict__c, 'cover' => c == null ? null : c.Cover_URL__c,
                'show' => c == null ? null : showOf(c), 'status' => 'Published'
            });
        }
        return out;
    }

    // ================================================================ Live: the story of one Reel (AdminAppController.getReelStory)

    @AuraEnabled(cacheable=true)
    public static List<Map<String, Object>> storyReels(Long bucket) {
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (Anime_Content__c c : [SELECT External_Id__c, Slot__c, Anime__r.Name, Script_JSON__c, Status__c, Verdict__c, Showrunner_Directive__c, CreatedDate
                                   FROM Anime_Content__c ORDER BY CreatedDate DESC LIMIT 15]) {
            out.add(new Map<String, Object>{ 'id' => c.External_Id__c, 'slot' => c.Slot__c, 'show' => showOf(c), 'status' => c.Status__c,
                'verdict' => c.Verdict__c, 'createdDate' => c.CreatedDate, 'active' => ACTIVE.contains(c.Status__c) });
        }
        return out;
    }

    @AuraEnabled(cacheable=true)
    public static Map<String, Object> reelStory(String externalId, Long bucket) {
        Map<String, Object> out = new Map<String, Object>{ 'steps' => STEPS, 'generatedAt' => Datetime.now() };
        String wanted = externalId == null ? null : externalId.trim();
        if (String.isNotBlank(wanted) && !Pattern.matches('[A-Za-z0-9_-]{1,60}', wanted)) {
            out.put('found', false);
            return out;
        }
        List<Anime_Content__c> rows;
        try {
            rows = String.isBlank(wanted) ? defaultReel() : [
                SELECT Id, External_Id__c, Slot__c, Anime__r.Name, Script_JSON__c, Format__c, Topic__c, Status__c, Approval_Status__c, Hold_Reason__c,
                    Performance_Index__c, Verdict__c, Remakes__c, Showrunner_Directive__c, Render_Report__c, Cover_URL__c, Video_URL__c,
                    Music_Choice__c, Scheduled_For__c, CreatedDate, Error_Message__c,
                    (SELECT Views__c, Reach__c, Shares__c, Saves__c, Likes__c, Comments__c, Avg_Watch_Time_Ms__c, Permalink__c, Published_At__c
                     FROM Social_Posts__r ORDER BY CreatedDate DESC LIMIT 1)
                FROM Anime_Content__c WHERE External_Id__c = :wanted LIMIT 1];
        } catch (Exception e) {
            rows = new List<Anime_Content__c>();
        }
        if (rows.isEmpty()) {
            out.put('found', false);
            return out;
        }
        Anime_Content__c c = rows[0];
        out.put('found', true);
        Object directive = trimDeep(ShowrunnerSupport.parse(c.Showrunner_Directive__c), 0);
        Object report = trimDeep(ShowrunnerSupport.parse(c.Render_Report__c), 0);
        Social_Post__c p = c.Social_Posts__r.isEmpty() ? null : c.Social_Posts__r[0];
        out.put('reel', new Map<String, Object>{
            'id' => c.External_Id__c, 'slot' => c.Slot__c, 'show' => showOf(c),
            'format' => c.Format__c, 'topic' => scrub(c.Topic__c, 500), 'status' => c.Status__c, 'approval' => c.Approval_Status__c,
            'holdReason' => scrub(c.Hold_Reason__c, 1500), 'index' => c.Performance_Index__c, 'verdict' => c.Verdict__c, 'remakes' => c.Remakes__c,
            'cover' => c.Cover_URL__c, 'video' => c.Video_URL__c, 'music' => scrub(c.Music_Choice__c, 300), 'scheduledFor' => c.Scheduled_For__c,
            'createdDate' => c.CreatedDate, 'error' => scrub(c.Error_Message__c, 2000),
            'views' => p == null ? null : p.Views__c, 'reach' => p == null ? null : p.Reach__c, 'shares' => p == null ? null : p.Shares__c,
            'saves' => p == null ? null : p.Saves__c, 'likes' => p == null ? null : p.Likes__c, 'comments' => p == null ? null : p.Comments__c,
            'watchSeconds' => p == null || p.Avg_Watch_Time_Ms__c == null ? null : (p.Avg_Watch_Time_Ms__c / 1000).setScale(1),
            'permalink' => p == null ? null : p.Permalink__c, 'publishedAt' => p == null ? null : p.Published_At__c
        });
        out.put('plan', directive instanceof Map<String, Object> && !((Map<String, Object>) directive).isEmpty() ? directive : null);
        out.put('report', report instanceof Map<String, Object> && !((Map<String, Object>) report).isEmpty() ? report : null);

        List<Map<String, Object>> events = new List<Map<String, Object>>();
        for (Agent_Activity__c a : [SELECT Agent__c, Action__c, Details__c, Severity__c, Needs_Owner__c, CreatedDate
                                    FROM Agent_Activity__c WHERE Reel__c = :c.External_Id__c ORDER BY CreatedDate ASC LIMIT 60]) {
            events.add(new Map<String, Object>{ 'source' => 'agent', 't' => a.CreatedDate, 'agent' => a.Agent__c, 'kind' => 'agent',
                'title' => a.Action__c, 'detail' => scrub(a.Details__c, TEXT_MAX), 'severity' => a.Severity__c, 'needsOwner' => a.Needs_Owner__c });
        }
        List<Video_Job__c> jobRows = [SELECT Job_Type__c, Status__c, Stage__c, Started_At__c, Completed_At__c, Error_Message__c, Run_URL__c,
                                      Live_Log__c, CreatedDate, Correlation_Id__c FROM Video_Job__c WHERE Content__c = :c.Id
                                      ORDER BY CreatedDate DESC LIMIT 8];
        List<Map<String, Object>> jobs = new List<Map<String, Object>>();
        String lastStage;
        Boolean running = false;
        for (Integer i = jobRows.size() - 1; i >= 0; i--) {
            Video_Job__c j = jobRows[i];
            jobs.add(new Map<String, Object>{ 'type' => j.Job_Type__c, 'status' => j.Status__c, 'stage' => scrub(j.Stage__c, 300),
                'startedAt' => j.Started_At__c, 'completedAt' => j.Completed_At__c, 'error' => scrub(j.Error_Message__c, 2000),
                'runUrl' => j.Run_URL__c, 'createdDate' => j.CreatedDate, 'id' => j.Correlation_Id__c });
            events.add(new Map<String, Object>{ 'source' => 'job', 't' => j.CreatedDate, 'kind' => 'stage',
                'title' => (j.Job_Type__c == null ? 'Job' : j.Job_Type__c) + ' job ' + (j.Status__c == null ? '' : j.Status__c.toLowerCase()),
                'detail' => scrub((j.Stage__c == null ? '' : j.Stage__c) + (j.Error_Message__c == null ? '' : '\n' + j.Error_Message__c), 2000),
                'runUrl' => j.Run_URL__c });
            events.addAll(parseLiveLog(j.Live_Log__c));
            if (j.Stage__c != null) lastStage = j.Stage__c;
            if (j.Status__c == 'Running' || j.Status__c == 'Dispatched') running = true;
        }
        out.put('jobs', jobs);
        events = sortByTime(events);
        while (events.size() > MAX_EVENTS) events.remove(0); // keep the newest
        out.put('events', events);
        Boolean inProgress = running || c.Status__c == 'Queued' || c.Status__c == 'Generating' || c.Status__c == 'Publishing'
            || c.Status__c == 'Approved' || (c.Status__c == 'Rendered' && c.Approval_Status__c == 'Pending');
        out.put('inProgress', inProgress);
        out.put('step', storyStep(c.Status__c, lastStage, events));
        out.put('stage', scrub(lastStage, 300));
        return out;
    }

    private static List<Anime_Content__c> defaultReel() {
        List<Anime_Content__c> active = [
            SELECT Id, External_Id__c, Slot__c, Anime__r.Name, Script_JSON__c, Format__c, Topic__c, Status__c, Approval_Status__c, Hold_Reason__c,
                Performance_Index__c, Verdict__c, Remakes__c, Showrunner_Directive__c, Render_Report__c, Cover_URL__c, Video_URL__c,
                Music_Choice__c, Scheduled_For__c, CreatedDate, Error_Message__c,
                (SELECT Views__c, Reach__c, Shares__c, Saves__c, Likes__c, Comments__c, Avg_Watch_Time_Ms__c, Permalink__c, Published_At__c
                 FROM Social_Posts__r ORDER BY CreatedDate DESC LIMIT 1)
            FROM Anime_Content__c WHERE Status__c IN :ACTIVE AND Dry_Run__c = false AND Slot__c IN :LIVE_SLOTS
                AND Scheduled_For__c >= :Datetime.now().addHours(-12)
            ORDER BY Scheduled_For__c DESC LIMIT 1];  // the newest real slot in progress (never old test / dry-run Reels)
        if (!active.isEmpty()) return active;
        return [
            SELECT Id, External_Id__c, Slot__c, Anime__r.Name, Script_JSON__c, Format__c, Topic__c, Status__c, Approval_Status__c, Hold_Reason__c,
                Performance_Index__c, Verdict__c, Remakes__c, Showrunner_Directive__c, Render_Report__c, Cover_URL__c, Video_URL__c,
                Music_Choice__c, Scheduled_For__c, CreatedDate, Error_Message__c,
                (SELECT Views__c, Reach__c, Shares__c, Saves__c, Likes__c, Comments__c, Avg_Watch_Time_Ms__c, Permalink__c, Published_At__c
                 FROM Social_Posts__r ORDER BY CreatedDate DESC LIMIT 1)
            FROM Anime_Content__c WHERE Dry_Run__c = false AND Slot__c IN :LIVE_SLOTS AND Status__c = 'Published'
            ORDER BY Scheduled_For__c DESC NULLS LAST, CreatedDate DESC LIMIT 1];  // else the latest posted Reel
    }
    private static final Set<String> LIVE_SLOTS = new Set<String>{ 'Morning', 'Midday', 'Evening', 'Night', 'Extra', 'Carousel' };

    /** 0 Plan, 1 Write, 2 Edit, 3 Quality check, 4 Decide, 5 Post, 6 Live on IG (same rules as AdminAppController.step). */
    @TestVisible
    private static Integer storyStep(String status, String stage, List<Map<String, Object>> events) {
        String st = stage == null ? '' : stage.toLowerCase();
        if (status == 'Published') return 6;
        if (status == 'Publishing' || status == 'Approved' || st.contains('publish') || st.contains('post spacing') || st.contains('posting')) return 5;
        if (status == 'Rendered') return 4;
        Set<String> kinds = new Set<String>();
        for (Map<String, Object> e : events) kinds.add(String.valueOf(e.get('kind')));
        if (st.contains('quality') || st.contains('review') || kinds.contains('qa') || kinds.contains('cover')) return 3;
        if (st.contains('render') || st.contains('upload') || kinds.contains('shots')) return 2;
        if (st.contains('writ') || st.contains('script') || st.contains('research') || kinds.contains('script')) return 1;
        return 0;
    }

    /** Pipeline events (one JSON object per line). Only the newest LOG_CHARS characters of a log are read. */
    @TestVisible
    private static List<Map<String, Object>> parseLiveLog(String raw) {
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        if (String.isBlank(raw)) return out;
        for (String line : raw.right(LOG_CHARS).split('\n')) {
            line = line.trim();
            if (!line.startsWith('{')) continue;
            try {
                Map<String, Object> e = (Map<String, Object>) JSON.deserializeUntyped(line);
                Map<String, Object> ev = new Map<String, Object>{ 'source' => 'pipeline', 'kind' => e.get('kind') == null ? 'stage' : str(e.get('kind'), 40),
                    'title' => str(e.get('title'), 300), 'detail' => str(e.get('detail'), 2000), 'score' => num(e.get('score')), 'score2' => num(e.get('score2')) };
                Object t = e.get('t');
                if (t != null) {
                    try {
                        ev.put('t', (Datetime) JSON.deserialize('"' + String.valueOf(t) + '"', Datetime.class));
                    } catch (Exception ignored) {
                        ev.put('t', null);
                    }
                }
                out.add(ev);
            } catch (Exception ignored) {
                continue;
            }
        }
        return out;
    }

    private static List<Map<String, Object>> sortByTime(List<Map<String, Object>> events) {
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        Datetime last = Datetime.newInstance(0);
        for (Map<String, Object> e : events) {
            if (e.get('t') == null) e.put('t', last); else last = (Datetime) e.get('t');
        }
        for (Map<String, Object> e : events) {
            Integer i = out.size();
            while (i > 0 && ((Datetime) out[i - 1].get('t')) > (Datetime) e.get('t')) i--;
            if (i == out.size()) out.add(e); else out.add(i, e);
        }
        return out;
    }

    // ================================================================ Growth (AdminAppController.getGrowth)

    @AuraEnabled(cacheable=true)
    public static Map<String, Object> growth(Long bucket) {
        Map<String, Object> out = new Map<String, Object>();
        Datetime now = Datetime.now();
        Map<String, Agent_Playbook__c> pb = playbookRows();
        try { out.put('scoreboard', insights(now, pb)); } catch (Exception e) { out.put('scoreboard', new Map<String, Object>()); }
        try {
            List<Agent_Playbook__c> mp = [SELECT Value__c FROM Agent_Playbook__c WHERE Key__c = 'mission_progress' LIMIT 1];
            out.put('mission', ShowrunnerMissionProgress.summary(mp.isEmpty() ? null : mp[0].Value__c, postingSlots(InstaAgentConfig.get())));
        } catch (Exception e) {
            out.put('mission', new Map<String, Object>{ 'hasData' => false });
        }
        try {
            List<Object> journal = new List<Object>();
            for (Object o : ShowrunnerJournal.read()) { if (journal.size() < 15) journal.add(o); }
            out.put('journal', journal);
            out.put('checkins', ShowrunnerCheckIn.upcoming());
        } catch (Exception e) {
            out.put('journal', new List<Object>());
        }
        try {
            List<Map<String, Object>> rows = new List<Map<String, Object>>();
            for (String k : Playbook.SPEC.keySet()) {
                rows.add(new Map<String, Object>{ 'key' => k, 'value' => JSON.serialize(trimDeep(playbookValue(pb, k), 0)),
                    'explanation' => Playbook.SPEC.get(k)[1] });
            }
            out.put('playbook', rows);
            out.put('data', playbookData());
        } catch (Exception e) {
            out.put('playbook', new List<Object>());
            out.put('data', new Map<String, Object>());
        }
        try {
            List<Map<String, Object>> changes = new List<Map<String, Object>>();
            for (Strategy_Change__c c : [SELECT Setting__c, Old_Value__c, New_Value__c, Reason__c, Status__c, Baseline_Index__c, Result_Index__c,
                                         Reels_Since__c, Changed_By__c, CreatedDate FROM Strategy_Change__c ORDER BY CreatedDate DESC LIMIT 20]) {
                changes.add(new Map<String, Object>{ 'setting' => c.Setting__c, 'from' => scrub(c.Old_Value__c, 2000), 'to' => scrub(c.New_Value__c, 2000),
                    'why' => scrub(c.Reason__c, 2000), 'status' => c.Status__c, 'baseline' => c.Baseline_Index__c, 'result' => c.Result_Index__c,
                    'reelsSince' => c.Reels_Since__c, 'by' => scrub(c.Changed_By__c, 60), 'when' => c.CreatedDate });
            }
            out.put('changes', changes);
        } catch (Exception e) {
            out.put('changes', new List<Object>());
        }
        try {
            List<Map<String, Object>> reqs = new List<Map<String, Object>>();
            for (Agent_Activity__c a : [SELECT Agent__c, Action__c, Details__c, Reel__c, Resolved__c, CreatedDate FROM Agent_Activity__c
                                        WHERE Action__c IN ('Improvement request', 'Feature request') ORDER BY CreatedDate DESC LIMIT 20]) {
                reqs.add(new Map<String, Object>{ 'agent' => a.Agent__c, 'type' => a.Action__c,
                    'detail' => scrub(a.Details__c, 1500), 'reel' => a.Reel__c, 'resolved' => a.Resolved__c, 'when' => a.CreatedDate });
            }
            out.put('requests', reqs);
        } catch (Exception e) {
            out.put('requests', new List<Object>());
        }
        try {
            List<Agent_Activity__c> rv = [SELECT Details__c, CreatedDate FROM Agent_Activity__c WHERE Action__c = 'Daily review'
                                          ORDER BY CreatedDate DESC LIMIT 1];
            out.put('dailyReview', rv.isEmpty() ? null : new Map<String, Object>{ 'when' => rv[0].CreatedDate,
                'text' => scrub(String.valueOf(rv[0].Details__c).substringAfter('Showrunner: '), 6000) });
        } catch (Exception e) {
            out.put('dailyReview', null);
        }
        try {
            List<Trend_Brief__c> b = [SELECT Brief_JSON__c, CreatedDate FROM Trend_Brief__c ORDER BY CreatedDate DESC LIMIT 1];
            List<Object> hot = new List<Object>();
            if (!b.isEmpty()) {
                Object topics = asMap(ShowrunnerSupport.parse(b[0].Brief_JSON__c)).get('hot_topics');
                if (topics instanceof List<Object>) {
                    for (Object t : (List<Object>) topics) {
                        if (hot.size() < 8) hot.add(trimDeep(t, 0));
                    }
                }
                out.put('trendsAt', b[0].CreatedDate);
            }
            out.put('trends', hot);
        } catch (Exception e) {
            out.put('trends', new List<Object>());
        }
        return out;
    }

    /** Copy of Scoreboard.insights (that class runs with sharing, so a guest would see no Reels). */
    @TestVisible
    private static Map<String, Object> insights(Datetime now, Map<String, Agent_Playbook__c> pb) {
        Integer dropAfter = playbookInt(pb, 'drop_after_losers', 2);
        Integer dropHours = playbookInt(pb, 'drop_hours', 48);
        List<Anime_Content__c> reels = [
            SELECT External_Id__c, CreatedDate, Slot__c, Anime__r.Name, Format__c, Verdict__c, Performance_Index__c,
                Showrunner_Directive__c, Music_Choice__c, Hashtags__c,
                (SELECT Metrics_Updated_At__c FROM Social_Posts__r LIMIT 1)
            FROM Anime_Content__c
            WHERE Verdict__c != null AND CreatedDate >= :now.addDays(-30)
            ORDER BY CreatedDate DESC LIMIT 200
        ];
        Map<String, Map<String, Object>> byShow = new Map<String, Map<String, Object>>();
        Map<String, Map<String, Object>> byFormat = new Map<String, Map<String, Object>>();
        Map<String, Map<String, Object>> bySlot = new Map<String, Map<String, Object>>();
        Map<String, Map<String, Object>> byEffect = new Map<String, Map<String, Object>>();
        Map<String, Map<String, Object>> byStyle = new Map<String, Map<String, Object>>();
        Map<String, Map<String, Object>> byPlanner = new Map<String, Map<String, Object>>();
        Map<String, Map<String, Object>> byAudio = new Map<String, Map<String, Object>>();
        Map<String, Map<String, Object>> byHashtags = new Map<String, Map<String, Object>>();
        Map<String, List<Anime_Content__c>> showHistory = new Map<String, List<Anime_Content__c>>();
        List<String> tooYoung = new List<String>();
        Datetime freshest;
        for (Anime_Content__c c : reels) {
            String showName = c.Anime__r == null ? 'Unknown' : c.Anime__r.Name;
            if (!c.Social_Posts__r.isEmpty() && c.Social_Posts__r[0].Metrics_Updated_At__c != null
                    && (freshest == null || c.Social_Posts__r[0].Metrics_Updated_At__c > freshest)) {
                freshest = c.Social_Posts__r[0].Metrics_Updated_At__c;
            }
            if (c.Verdict__c == 'Too young') {
                tooYoung.add(c.External_Id__c + ' (' + showName + ')');
                continue;
            }
            if (c.Performance_Index__c == null) continue;
            if (!showHistory.containsKey(showName)) showHistory.put(showName, new List<Anime_Content__c>());
            showHistory.get(showName).add(c);
            addGroup(byShow, showName, c);
            addGroup(byFormat, c.Format__c, c);
            addGroup(bySlot, c.Slot__c, c);
            addGroup(byAudio, c.Music_Choice__c != null && c.Music_Choice__c.startsWith('Instagram trending audio') ? 'Instagram trending audio' : 'library music', c);
            addGroup(byHashtags, String.isBlank(c.Hashtags__c) ? 'no hashtags' : 'with hashtags', c);
            Map<String, Object> directive = asMap(ShowrunnerSupport.parse(c.Showrunner_Directive__c));
            addGroup(byPlanner, directive.isEmpty() ? 'default plan (no agent)' : String.valueOf(directive.get('by')), c);
            Object style = directive.get('style');
            if (style instanceof Map<String, Object>) {
                for (String k : new List<String>{ 'transition', 'grading', 'caption_mode', 'voice_gender' }) {
                    Object v = ((Map<String, Object>) style).get(k);
                    if (v != null) addGroup(byStyle, k + '=' + v, c);
                }
                Object pace = ((Map<String, Object>) style).get('image_interval');
                if (pace != null) {
                    try {
                        addGroup(byStyle, Decimal.valueOf(String.valueOf(pace)) < 2.2 ? 'pace=fast cuts' : 'pace=slow cuts', c);
                    } catch (Exception ignored) {
                        continue;
                    }
                }
            }
            Object edits = directive.get('edits');
            if (edits instanceof Map<String, Object>) {
                Set<String> used = new Set<String>();
                for (Object items : ((Map<String, Object>) edits).values()) {
                    if (!(items instanceof List<Object>)) continue;
                    for (Object item : (List<Object>) items) {
                        String fx = item instanceof Map<String, Object> ? String.valueOf(((Map<String, Object>) item).get('fx')) : String.valueOf(item);
                        if (fx != null) used.add(fx);
                    }
                }
                for (String fx : used) addGroup(byEffect, fx, c);
            }
        }
        List<Map<String, Object>> shows = finish(byShow);
        for (Map<String, Object> s : shows) {
            List<Anime_Content__c> hist = showHistory.get((String) s.get('name'));
            List<String> last = new List<String>();
            for (Integer i = 0; i < Math.min(3, hist.size()); i++) last.add(hist[i].Verdict__c);
            s.put('last_verdicts', last);
            Boolean dropped = hist.size() >= dropAfter;
            for (Integer i = 0; dropped && i < dropAfter; i++) dropped = hist[i].Verdict__c == 'Loser';
            Datetime until = hist.isEmpty() ? null : hist[0].CreatedDate.addHours(dropHours);
            if (dropped && until > now) {
                s.put('status', 'DROPPED until ' + until.format('EEE HH:mm', InstaAgentConfig.TIMEZONE_ID) + ' IST (last ' + dropAfter + ' were losers)');
            } else if (!last.isEmpty() && last[0] == 'Winner') {
                s.put('status', 'RIDE IT (last Reel was a winner)');
            } else {
                s.put('status', 'open');
            }
        }
        Map<String, Integer> facts = new Map<String, Integer>();
        for (AggregateResult ar : [SELECT Anime__r.Name n, COUNT(Id) c FROM Anime_Knowledge__c WHERE Verified__c = true
                                   AND Anime__c != null GROUP BY Anime__r.Name LIMIT 200]) {
            facts.put(String.valueOf(ar.get('n')).toLowerCase(), (Integer) ar.get('c'));
        }
        Map<String, Integer> recent3d = new Map<String, Integer>();
        for (AggregateResult ar : [SELECT Anime__r.Name n, COUNT(Id) c FROM Anime_Content__c WHERE CreatedDate >= :now.addDays(-3)
                                   AND Anime__c != null GROUP BY Anime__r.Name LIMIT 200]) {
            recent3d.put(String.valueOf(ar.get('n')).toLowerCase(), (Integer) ar.get('c'));
        }
        List<Map<String, Object>> inventory = new List<Map<String, Object>>();
        for (String name : facts.keySet()) {
            Integer f = facts.get(name), used = recent3d.containsKey(name) ? recent3d.get(name) : 0;
            inventory.add(new Map<String, Object>{ 'show' => name, 'verified_facts' => f, 'reels_last_3_days' => used,
                'risk' => f < 6 ? 'THIN: too few facts for most formats - prefer news formats or another show'
                    : (used * 3 >= f ? 'RUNNING DRY: covered a lot lately - new angle needed or rest it' : 'ok') });
        }
        for (Map<String, Object> sh : shows) {
            String key = String.valueOf(sh.get('name')).toLowerCase();
            sh.put('verified_facts', facts.containsKey(key) ? facts.get(key) : 0);
        }
        Decimal freshHours = freshest == null ? null : (Decimal.valueOf(now.getTime() - freshest.getTime()) / 3600000).setScale(1);
        Integer scored = 0;
        for (Map<String, Object> g : byPlanner.values()) scored += (Integer) g.get('n');
        return new Map<String, Object>{
            'scored_reels' => scored,
            'too_young_to_judge' => tooYoung,
            'metrics_freshness_hours' => freshHours,
            'by_show' => shows, 'by_format' => finish(byFormat), 'by_slot' => finish(bySlot),
            'by_effect' => finish(byEffect), 'by_audio' => finish(byAudio), 'by_hashtags' => finish(byHashtags), 'by_style' => finish(byStyle),
            'by_planner' => finish(byPlanner),
            'fact_inventory' => inventory
        };
    }

    private static void addGroup(Map<String, Map<String, Object>> groups, String key, Anime_Content__c c) {
        key = String.isBlank(key) ? 'unknown' : key.abbreviate(120);
        if (!groups.containsKey(key)) {
            groups.put(key, new Map<String, Object>{ 'name' => key, 'n' => 0, 'sum' => 0.0, 'wins' => 0, 'losses' => 0 });
        }
        Map<String, Object> g = groups.get(key);
        g.put('n', (Integer) g.get('n') + 1);
        g.put('sum', (Decimal) g.get('sum') + c.Performance_Index__c);
        if (c.Verdict__c == 'Winner') g.put('wins', (Integer) g.get('wins') + 1);
        if (c.Verdict__c == 'Loser') g.put('losses', (Integer) g.get('losses') + 1);
    }

    private static List<Map<String, Object>> finish(Map<String, Map<String, Object>> groups) {
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (Map<String, Object> g : groups.values()) {
            g.put('avg_index', ((Decimal) g.get('sum') / (Integer) g.get('n')).setScale(2));
            g.remove('sum');
            out.add(g);
        }
        for (Integer i = 1; i < out.size(); i++) {
            Map<String, Object> x = out[i];
            Integer j = i - 1;
            while (j >= 0 && (Decimal) out[j].get('avg_index') < (Decimal) x.get('avg_index')) {
                out[j + 1] = out[j];
                j--;
            }
            out[j + 1] = x;
        }
        return out;
    }

    /** Only what the Growth page draws: followers online by hour + the size of the licensed trending-audio list. */
    private static Map<String, Object> playbookData() {
        Map<String, Object> out = new Map<String, Object>();
        for (Agent_Playbook__c r : [SELECT Key__c, Value__c FROM Agent_Playbook__c WHERE Key__c IN ('audience_online_hours', 'trending_audio') LIMIT 2]) {
            Object v = ShowrunnerSupport.parse(r.Value__c);
            if (r.Key__c == 'trending_audio') {
                Map<String, Object> m = asMap(v);
                Object tracks = m.get('tracks');
                v = new Map<String, Object>{ 'fetched_at' => str(m.get('fetched_at'), 40),
                    'tracks_available' => tracks instanceof List<Object> ? ((List<Object>) tracks).size() : 0 };
            } else {
                Map<String, Object> m = asMap(v);
                Map<String, Object> byHour = new Map<String, Object>();
                Map<String, Object> hourMap = asMap(m.get('followers_online_by_hour'));
                for (String h : hourMap.keySet()) {
                    if (byHour.size() < 24) byHour.put(h.left(2), num(hourMap.get(h)));
                }
                v = new Map<String, Object>{ 'followers_online_by_hour' => hourMap.isEmpty() ? null : byHour };
            }
            out.put(r.Key__c, v);
        }
        return out;
    }

    // ================================================================ More: health, settings, tools

    /** System health (ShowrunnerSystemHealth.report + posting policy): counts and freshness only. */
    @AuraEnabled(cacheable=true)
    public static Map<String, Object> health(Long bucket) {
        Datetime now = Datetime.now();
        Map<String, Object> h = new Map<String, Object>();
        try {
            List<Social_Post__c> m = [SELECT Metrics_Updated_At__c FROM Social_Post__c WHERE Metrics_Updated_At__c != null ORDER BY Metrics_Updated_At__c DESC LIMIT 1];
            h.put('metrics_hours_old', m.isEmpty() ? null : hours(m[0].Metrics_Updated_At__c, now));
            List<Trend_Brief__c> t = [SELECT CreatedDate FROM Trend_Brief__c ORDER BY CreatedDate DESC LIMIT 1];
            h.put('trends_hours_old', t.isEmpty() ? null : hours(t[0].CreatedDate, now));
            h.put('verified_facts', [SELECT COUNT() FROM Anime_Knowledge__c]);
            h.put('failed_jobs_24h', [SELECT COUNT() FROM Video_Job__c WHERE Status__c = 'Failed' AND CreatedDate >= :now.addHours(-24)]);
            h.put('posts_24h', [SELECT COUNT() FROM Social_Post__c WHERE Status__c = 'Published' AND Published_At__c >= :now.addHours(-24)]);
            Integer checked = 0, unchecked = 0, unplanned = 0;
            for (Anime_Content__c c : [SELECT Render_Report__c, Showrunner_Directive__c, Slot__c, CreatedDate FROM Anime_Content__c
                                       WHERE CreatedDate >= :now.addDays(-7) LIMIT 60]) {
                if (c.Slot__c != null && String.isBlank(c.Showrunner_Directive__c)) unplanned++;
                if (c.CreatedDate < now.addDays(-2) || String.isBlank(c.Render_Report__c)) continue;
                if (c.Render_Report__c.replace(' ', '').contains('"status":"checked"')) checked++; else unchecked++;
            }
            h.put('quality_checker_last_2_days', new Map<String, Object>{ 'checked' => checked, 'not_checked' => unchecked });
            h.put('reels_without_agent_plan_7d', unplanned);
            h.put('open_owner_items', [SELECT COUNT() FROM Agent_Activity__c WHERE Needs_Owner__c = true AND Resolved__c = false]);
        } catch (Exception e) {
            h.put('partial', true);
        }
        try { h.put('ai_usage_today', aiUsage()); } catch (Exception e) { h.put('ai_usage_today', new Map<String, Object>()); }
        Map<String, Object> st = DataRetention.storage();
        h.put('data_storage', st.containsKey('error') ? new Map<String, Object>() : st);
        Map<String, Object> posting;
        try { posting = postingPolicy(); } catch (Exception e) { posting = new Map<String, Object>(); }
        return new Map<String, Object>{ 'report' => h, 'posting' => posting };
    }

    /** Calls and failures per category today (no error texts). Copy of AiBudget.summary (with sharing). */
    private static Map<String, Object> aiUsage() {
        String day = Datetime.now().format('yyyy-MM-dd', InstaAgentConfig.TIMEZONE_ID);
        Map<String, Object> out = new Map<String, Object>{ 'day' => day,
            'comment_budget' => playbookInt(playbookRows(), 'comment_ai_daily_budget', AiBudget.DEFAULT_COMMENT_BUDGET) };
        for (AI_Usage__c u : [SELECT Category__c, Calls__c, Failures__c FROM AI_Usage__c WHERE Day__c = :Date.valueOf(day) LIMIT 10]) {
            if (u.Category__c != null) out.put(u.Category__c, new Map<String, Object>{ 'calls' => u.Calls__c, 'failures' => u.Failures__c });
        }
        return out;
    }

    /** Settings VALUES, read-only (no ids, no credentials, no users). */
    @AuraEnabled(cacheable=true)
    public static Map<String, Object> settings(Long bucket) {
        InstaAgent_Settings__c s = InstaAgentConfig.get();
        Map<String, Object> policy = postingPolicy();
        return new Map<String, Object>{
            'automationEnabled' => s.Automation_Enabled__c == true,
            'twoReelsPerDay' => s.Two_Reels_Per_Day__c == true,
            'threeReelsPerDay' => s.Three_Reels_Per_Day__c == true,
            'autoApprove' => s.Auto_Approve__c == true,
            'dryRun' => s.Dry_Run__c == true,
            'trialReels' => s.Trial_Reels_Enabled__c == true,
            'autoReply' => s.Auto_Reply_Comments__c == true,
            'postLimitEnabled' => s.Post_Limit_Enabled__c != false,
            'morningSlot' => s.Morning_Slot_IST__c,
            'middaySlot' => s.Midday_Slot_IST__c,
            'eveningSlot' => s.Evening_Slot_IST__c,
            'nightSlot' => s.Night_Slot_IST__c,
            'carouselSlot' => carouselTime(playbookRows()),
            'repository' => s.GitHub_Repository__c,
            'watchlist' => scrub(s.Watchlist__c, 2000),
            'dailyPostLimit' => policy.get('max_per_day'),
            'minPostGap' => policy.get('min_gap_minutes'),
            'postsLast24h' => policy.get('posts_last_24h')
        };
    }

    /** Reel queue (AdminPanelController.listReels): newest 30, optional status filter. */
    @AuraEnabled(cacheable=true)
    public static List<Map<String, Object>> queue(String status, Long bucket) {
        String st = STATUSES.contains(status) ? status : null;
        List<Anime_Content__c> rows = st == null
            ? [SELECT Name, External_Id__c, Format__c, Slot__c, Status__c, Approval_Status__c, Scheduled_For__c, Topic__c, Hook__c, Caption__c,
                   Hashtags__c, Cover_URL__c, Video_URL__c, Duration_Seconds__c, Dry_Run__c, Error_Message__c, Anime__r.Name, Quality_Score__c,
                   Director_Notes__c, Production_Brief__c, QA_Issues__c, Hold_Reason__c, Script_Source__c, Music_Choice__c, Music_Rating__c,
                   Style__r.Name, Needs_Trending_Sound__c, CreatedDate,
                   (SELECT Permalink__c, Views__c, Likes__c FROM Social_Posts__r ORDER BY CreatedDate DESC LIMIT 1)
               FROM Anime_Content__c ORDER BY Scheduled_For__c DESC NULLS LAST, CreatedDate DESC LIMIT 30]
            : [SELECT Name, External_Id__c, Format__c, Slot__c, Status__c, Approval_Status__c, Scheduled_For__c, Topic__c, Hook__c, Caption__c,
                   Hashtags__c, Cover_URL__c, Video_URL__c, Duration_Seconds__c, Dry_Run__c, Error_Message__c, Anime__r.Name, Quality_Score__c,
                   Director_Notes__c, Production_Brief__c, QA_Issues__c, Hold_Reason__c, Script_Source__c, Music_Choice__c, Music_Rating__c,
                   Style__r.Name, Needs_Trending_Sound__c, CreatedDate,
                   (SELECT Permalink__c, Views__c, Likes__c FROM Social_Posts__r ORDER BY CreatedDate DESC LIMIT 1)
               FROM Anime_Content__c WHERE Status__c = :st ORDER BY Scheduled_For__c DESC NULLS LAST, CreatedDate DESC LIMIT 30];
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (Anime_Content__c c : rows) {
            Social_Post__c p = c.Social_Posts__r.isEmpty() ? null : c.Social_Posts__r[0];
            out.add(new Map<String, Object>{
                'id' => c.External_Id__c, 'name' => c.Name, 'format' => c.Format__c, 'slot' => c.Slot__c, 'status' => c.Status__c,
                'approval' => c.Approval_Status__c, 'scheduledFor' => c.Scheduled_For__c, 'createdDate' => c.CreatedDate,
                'topic' => scrub(c.Topic__c, 500), 'hook' => scrub(c.Hook__c, 500), 'caption' => scrub(c.Caption__c, TEXT_MAX),
                'hashtags' => scrub(c.Hashtags__c, 1000), 'cover' => c.Cover_URL__c, 'video' => c.Video_URL__c,
                'duration' => c.Duration_Seconds__c, 'dryRun' => c.Dry_Run__c == true, 'error' => scrub(c.Error_Message__c, 2000),
                'anime' => c.Anime__r == null ? null : c.Anime__r.Name, 'qualityScore' => c.Quality_Score__c,
                'directorNotes' => scrub(c.Director_Notes__c, TEXT_MAX), 'productionBrief' => scrub(c.Production_Brief__c, 2000),
                'qaIssues' => scrub(c.QA_Issues__c, TEXT_MAX), 'holdReason' => scrub(c.Hold_Reason__c, 1500),
                'scriptSource' => c.Script_Source__c, 'music' => scrub(c.Music_Choice__c, 300), 'musicRating' => c.Music_Rating__c,
                'style' => c.Style__r == null ? null : c.Style__r.Name, 'needsTrendingSound' => c.Needs_Trending_Sound__c == true,
                'permalink' => p == null ? null : p.Permalink__c, 'views' => p == null ? null : p.Views__c, 'likes' => p == null ? null : p.Likes__c
            });
        }
        return out;
    }

    /** Published posts with metrics (AdminPanelController.listPosts), newest 30. */
    @AuraEnabled(cacheable=true)
    public static List<Map<String, Object>> posts(Long bucket) {
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (Social_Post__c p : [SELECT Name, Permalink__c, Published_At__c, Status__c, Views__c, Reach__c, Likes__c, Comments__c, Shares__c,
                                     Saves__c, Avg_Watch_Time_Ms__c, Metrics_Updated_At__c, Content__r.Name, Content__r.Cover_URL__c, Content__r.Format__c
                                 FROM Social_Post__c ORDER BY Published_At__c DESC NULLS LAST LIMIT 30]) {
            out.add(new Map<String, Object>{
                'title' => p.Content__r == null ? p.Name : p.Content__r.Name, 'format' => p.Content__r == null ? null : p.Content__r.Format__c,
                'cover' => p.Content__r == null ? null : p.Content__r.Cover_URL__c, 'permalink' => p.Permalink__c,
                'publishedAt' => p.Published_At__c, 'status' => p.Status__c, 'views' => p.Views__c, 'reach' => p.Reach__c,
                'likes' => p.Likes__c, 'comments' => p.Comments__c, 'shares' => p.Shares__c, 'saves' => p.Saves__c,
                'watchSeconds' => p.Avg_Watch_Time_Ms__c == null ? null : (p.Avg_Watch_Time_Ms__c / 1000).setScale(1),
                'metricsAt' => p.Metrics_Updated_At__c
            });
        }
        return out;
    }

    /** Comment replies: counts, OUR reply text and status only. Never the commenter's text or handle. */
    @AuraEnabled(cacheable=true)
    public static Map<String, Object> comments(Long bucket) {
        Map<String, Integer> byStatus = new Map<String, Integer>();
        for (AggregateResult ar : [SELECT Status__c s, COUNT(Id) n FROM Comment_Reply__c GROUP BY Status__c LIMIT 20]) {
            byStatus.put(ar.get('s') == null ? 'unknown' : String.valueOf(ar.get('s')), (Integer) ar.get('n'));
        }
        Map<String, Integer> byCategory = new Map<String, Integer>();
        for (AggregateResult ar : [SELECT Category__c c, COUNT(Id) n FROM Comment_Reply__c GROUP BY Category__c LIMIT 20]) {
            byCategory.put(ar.get('c') == null ? 'unknown' : String.valueOf(ar.get('c')), (Integer) ar.get('n'));
        }
        List<Map<String, Object>> rows = new List<Map<String, Object>>();
        for (Comment_Reply__c c : [SELECT Reply_Text__c, Category__c, Status__c, Posted_At__c, Error_Message__c, CreatedDate,
                                       Social_Post__r.Permalink__c, Social_Post__r.Content__r.Name
                                   FROM Comment_Reply__c ORDER BY CreatedDate DESC LIMIT 50]) {
            rows.add(new Map<String, Object>{
                'reply' => noHandles(scrub(c.Reply_Text__c, 1000)), 'category' => c.Category__c, 'status' => c.Status__c,
                'when' => c.Posted_At__c != null ? c.Posted_At__c : c.CreatedDate, 'error' => noHandles(scrub(c.Error_Message__c, 300)),
                'reel' => c.Social_Post__r == null || c.Social_Post__r.Content__r == null ? null : c.Social_Post__r.Content__r.Name,
                'link' => c.Social_Post__r == null ? null : c.Social_Post__r.Permalink__c
            });
        }
        return new Map<String, Object>{ 'byStatus' => byStatus, 'byCategory' => byCategory, 'rows' => rows };
    }

    /** Topic backlog + the latest performance review (AdminPanelController.getIdeas). */
    @AuraEnabled(cacheable=true)
    public static Map<String, Object> ideas(Long bucket) {
        List<Map<String, Object>> rows = new List<Map<String, Object>>();
        for (Topic_Idea__c i : [SELECT Name, Anime__c, Format__c, Source__c, Votes__c, Status__c, CreatedDate FROM Topic_Idea__c
                                WHERE Status__c IN ('Suggested', 'New') ORDER BY Status__c DESC, Votes__c DESC NULLS LAST, CreatedDate DESC LIMIT 60]) {
            rows.add(new Map<String, Object>{ 'name' => scrub(i.Name, 200), 'anime' => scrub(i.Anime__c, 120), 'format' => i.Format__c,
                'source' => i.Source__c, 'votes' => i.Votes__c, 'status' => i.Status__c, 'createdDate' => i.CreatedDate });
        }
        Map<String, Object> review;
        for (Performance_Review__c r : [SELECT Name, Period_End__c, Summary__c, Feature_Anime__c, Avoid_Anime__c, Hook_Lessons__c, Reels_Analysed__c
                                        FROM Performance_Review__c ORDER BY CreatedDate DESC LIMIT 1]) {
            review = new Map<String, Object>{ 'name' => r.Name, 'periodEnd' => r.Period_End__c, 'summary' => scrub(r.Summary__c, TEXT_MAX),
                'feature' => scrub(r.Feature_Anime__c, 500), 'avoid' => scrub(r.Avoid_Anime__c, 500),
                'lessons' => scrub(r.Hook_Lessons__c, TEXT_MAX), 'reels' => r.Reels_Analysed__c };
        }
        return new Map<String, Object>{ 'ideas' => rows, 'review' => review };
    }

    /** Reference Reels, style library, today's trend brief (AdminPanelController.getResearch). */
    @AuraEnabled(cacheable=true)
    public static Map<String, Object> research(Long bucket) {
        List<Map<String, Object>> refs = new List<Map<String, Object>>();
        for (Reference_Reel__c r : [SELECT Name, URL__c, Status__c, Notes__c, Lessons__c, Error__c, Analyzed_At__c, Style__r.Name, CreatedDate
                                    FROM Reference_Reel__c ORDER BY CreatedDate DESC LIMIT 30]) {
            refs.add(new Map<String, Object>{ 'name' => scrub(r.Name, 200), 'url' => r.URL__c, 'status' => r.Status__c,
                'notes' => scrub(r.Notes__c, 1000), 'lessons' => scrub(r.Lessons__c, TEXT_MAX), 'error' => scrub(r.Error__c, 500),
                'when' => r.Analyzed_At__c != null ? r.Analyzed_At__c : r.CreatedDate, 'style' => r.Style__r == null ? null : r.Style__r.Name });
        }
        List<Map<String, Object>> styles = new List<Map<String, Object>>();
        for (Style__c s : [SELECT Name, Status__c, Origin__c, Description__c, Reels__c, Avg_Views__c, Avg_Watch_Seconds__c, Performance_Score__c, Last_Used__c
                           FROM Style__c ORDER BY Status__c, Performance_Score__c DESC NULLS LAST LIMIT 50]) {
            styles.add(new Map<String, Object>{ 'name' => s.Name, 'status' => s.Status__c, 'origin' => s.Origin__c,
                'description' => scrub(s.Description__c, 1500), 'reels' => s.Reels__c, 'avgViews' => s.Avg_Views__c,
                'avgWatch' => s.Avg_Watch_Seconds__c, 'score' => s.Performance_Score__c, 'lastUsed' => s.Last_Used__c });
        }
        Map<String, Object> brief;
        for (Trend_Brief__c b : [SELECT Name, Brief_Date__c, Summary__c, Brief_JSON__c, Needs_Trending_Sound__c FROM Trend_Brief__c
                                 ORDER BY Brief_Date__c DESC, CreatedDate DESC LIMIT 1]) {
            Map<String, Object> j = asMap(ShowrunnerSupport.parse(b.Brief_JSON__c));
            brief = new Map<String, Object>{ 'name' => b.Name, 'date' => b.Brief_Date__c, 'summary' => scrub(b.Summary__c, TEXT_MAX),
                'needsTrendingSound' => b.Needs_Trending_Sound__c == true,
                'styleSignals' => trimDeep(j.get('style_signals'), 0), 'gaps' => trimDeep(j.get('our_gaps'), 0) };
        }
        return new Map<String, Object>{ 'references' => refs, 'styles' => styles, 'brief' => brief };
    }

    /** The old overview page (AdminPanelController.getOverview) without its "Make a Reel now" form. */
    @AuraEnabled(cacheable=true)
    public static Map<String, Object> classic(Long bucket) {
        InstaAgent_Settings__c s = InstaAgentConfig.get();
        Map<String, Integer> counts = new Map<String, Integer>();
        for (AggregateResult ar : [SELECT Status__c st, COUNT(Id) n FROM Anime_Content__c GROUP BY Status__c LIMIT 20]) {
            counts.put(ar.get('st') == null ? 'unknown' : String.valueOf(ar.get('st')), (Integer) ar.get('n'));
        }
        List<Map<String, Object>> jobs = new List<Map<String, Object>>();
        for (Video_Job__c j : [SELECT Name, Job_Type__c, Status__c, Stage__c, Run_URL__c, Error_Message__c, Dispatched_At__c, Completed_At__c,
                                   CreatedDate, Content__r.Name FROM Video_Job__c ORDER BY CreatedDate DESC LIMIT 10]) {
            jobs.add(new Map<String, Object>{ 'name' => j.Name, 'type' => j.Job_Type__c, 'status' => j.Status__c, 'stage' => scrub(j.Stage__c, 300),
                'runUrl' => j.Run_URL__c, 'error' => scrub(j.Error_Message__c, 1000), 'dispatchedAt' => j.Dispatched_At__c != null ? j.Dispatched_At__c : j.CreatedDate,
                'completedAt' => j.Completed_At__c, 'reel' => j.Content__r == null ? null : j.Content__r.Name });
        }
        Decimal views = 0;
        for (Social_Post__c p : [SELECT Views__c FROM Social_Post__c ORDER BY Published_At__c DESC NULLS LAST LIMIT 6]) {
            views += p.Views__c == null ? 0 : p.Views__c;
        }
        Map<String, Object> scheduler = new Map<String, Object>{ 'running' => false };
        try {
            List<CronTrigger> cron = [SELECT NextFireTime, State FROM CronTrigger WHERE CronJobDetail.Name = :ReelScheduler.JOB_NAME LIMIT 1];
            if (!cron.isEmpty()) scheduler = new Map<String, Object>{ 'running' => true, 'nextRun' => cron[0].NextFireTime, 'state' => cron[0].State };
        } catch (Exception e) {
            scheduler = new Map<String, Object>{ 'unknown' => true };
        }
        return new Map<String, Object>{
            'counts' => counts,
            'held' => [SELECT COUNT() FROM Anime_Content__c WHERE Status__c = 'Rendered' AND Approval_Status__c = 'Pending'],
            'upcoming' => upcomingSlots(Datetime.now(), s, 4),
            'jobs' => jobs,
            'recentViews' => views,
            'scheduler' => scheduler
        };
    }

    // ================================================================ helpers (all read-only)

    private static List<Map<String, Object>> upcomingSlots(Datetime now, InstaAgent_Settings__c s, Integer howMany) {
        Map<String, String> rotation = ReelSlotPlanner.rotation();
        Map<String, String> slots = postingSlots(s);
        List<Map<String, Object>> result = new List<Map<String, Object>>();
        Date todayIst = Date.valueOf(now.format('yyyy-MM-dd', InstaAgentConfig.TIMEZONE_ID));
        for (Integer d = 0; d < 3; d++) {
            List<Map<String, Object>> day = new List<Map<String, Object>>();
            for (String slot : slots.keySet()) {
                Datetime at = ReelSlotPlanner.istToGmt(todayIst.addDays(d), slots.get(slot));
                if (at > now) {
                    day.add(new Map<String, Object>{ 'slot' => slot, 'at' => at,
                        'format' => rotation.get(at.format('EEE', InstaAgentConfig.TIMEZONE_ID) + '|' + slot) });
                }
            }
            for (Integer i = 1; i < day.size(); i++) {
                Map<String, Object> x = day[i];
                Integer j = i - 1;
                while (j >= 0 && (Datetime) day[j].get('at') > (Datetime) x.get('at')) {
                    day[j + 1] = day[j];
                    j--;
                }
                day[j + 1] = x;
            }
            for (Map<String, Object> m : day) {
                if (result.size() < howMany) result.add(m);
            }
        }
        return result;
    }

    /** Reel slots from settings + the carousel time from the playbook (ReelSlotPlanner.postingSlots reads Playbook with sharing). */
    private static Map<String, String> postingSlots(InstaAgent_Settings__c s) {
        Map<String, String> slots = new Map<String, String>();
        Map<String, String> enabled = ReelSlotPlanner.enabledSlots(s);
        for (String name : enabled.keySet()) {
            if (String.isNotBlank(enabled.get(name))) slots.put(name, enabled.get(name));
        }
        String carouselAt = carouselTime(playbookRows());
        if (carouselAt != null) slots.put(ReelSlotPlanner.CAROUSEL, carouselAt);
        return slots;
    }

    private static String carouselTime(Map<String, Agent_Playbook__c> pb) {
        Object times = playbookValue(pb, 'slot_times');
        Object value = times instanceof Map<String, Object> ? ((Map<String, Object>) times).get(ReelSlotPlanner.CAROUSEL) : null;
        if (value == null) return ReelSlotPlanner.CAROUSEL_DEFAULT_TIME;
        String t = String.valueOf(value).trim();
        if (t.equalsIgnoreCase('off')) return null;
        return Pattern.matches('([01][0-9]|2[0-3]):[0-5][0-9]', t) ? t : ReelSlotPlanner.CAROUSEL_DEFAULT_TIME;
    }

    private static Map<String, Agent_Playbook__c> cachedPlaybook;

    private static Map<String, Agent_Playbook__c> playbookRows() {
        if (cachedPlaybook == null) {
            cachedPlaybook = new Map<String, Agent_Playbook__c>();
            for (Agent_Playbook__c r : [SELECT Key__c, Value__c FROM Agent_Playbook__c WHERE Key__c IN :Playbook.SPEC.keySet() LIMIT 100]) {
                cachedPlaybook.put(r.Key__c, r);
            }
        }
        return cachedPlaybook;
    }

    private static Object playbookValue(Map<String, Agent_Playbook__c> pb, String key) {
        Agent_Playbook__c r = pb.get(key);
        List<String> spec = Playbook.SPEC.get(key);
        String raw = r == null || String.isBlank(r.Value__c) ? (spec == null ? null : spec[0]) : r.Value__c;
        return ShowrunnerSupport.parse(raw);
    }

    private static Integer playbookInt(Map<String, Agent_Playbook__c> pb, String key, Integer fallback) {
        try {
            Object v = playbookValue(pb, key);
            return v == null ? fallback : Integer.valueOf(String.valueOf(v).split('\\.')[0]);
        } catch (Exception e) {
            return fallback;
        }
    }

    private static Map<String, Object> postingPolicy() {
        InstaAgent_Settings__c s = InstaAgentConfig.get();
        Datetime since = Datetime.now().addHours(-24);
        return new Map<String, Object>{
            'enabled' => s.Post_Limit_Enabled__c != false,
            'max_per_day' => s.Daily_Post_Limit__c == null ? 6 : s.Daily_Post_Limit__c.intValue(),
            'min_gap_minutes' => s.Min_Post_Gap_Minutes__c == null ? 90 : s.Min_Post_Gap_Minutes__c.intValue(),
            'posts_last_24h' => [SELECT COUNT() FROM Social_Post__c WHERE Status__c = 'Published' AND Published_At__c >= :since]
        };
    }

    private static Map<String, Object> activity(Agent_Activity__c a, Integer max) {
        return new Map<String, Object>{ 'id' => a.Id, 'agent' => a.Agent__c, 'action' => a.Action__c, 'reel' => a.Reel__c,
            'details' => scrub(a.Details__c, max), 'severity' => a.Severity__c, 'createdDate' => a.CreatedDate };
    }

    private static List<String> effects(Object edits, Object used) {
        Set<String> names = new Set<String>();
        if (used instanceof List<Object>) {
            for (Object o : (List<Object>) used) names.add(str(o, 60));
        }
        Map<String, Object> byRole = asMap(edits);
        for (String role : byRole.keySet()) {
            Object items = byRole.get(role);
            if (!(items instanceof List<Object>)) continue;
            for (Object item : (List<Object>) items) {
                Object fx = item instanceof Map<String, Object> ? ((Map<String, Object>) item).get('fx') : item;
                if (fx != null) names.add(str(fx, 60));
            }
        }
        List<String> out = new List<String>(names);
        out.sort();
        return out;
    }

    private static String showOf(Anime_Content__c c) {
        return str(AdminAppController.showOf(c, ShowrunnerSupport.parse(c.Showrunner_Directive__c)), 120);
    }

    private static Decimal hours(Datetime t, Datetime now) {
        return (Decimal.valueOf(now.getTime() - t.getTime()) / 3600000).setScale(1);
    }

    private static Map<String, Object> asMap(Object o) {
        return o instanceof Map<String, Object> ? (Map<String, Object>) o : new Map<String, Object>();
    }

    private static String str(Object o, Integer max) {
        return o == null ? null : scrub(String.valueOf(o), max);
    }

    private static Object num(Object o) {
        return o instanceof Decimal || o instanceof Integer || o instanceof Long || o instanceof Double ? o : null;
    }

    /** Copies JSON-like data with every string scrubbed and truncated, lists capped at 60 items, depth capped at 8. */
    @TestVisible
    private static Object trimDeep(Object o, Integer depth) {
        if (o == null) return null;
        if (o instanceof String) return scrub((String) o, depth == 0 ? TEXT_MAX : 2000);
        if (depth > 8) return null;
        if (o instanceof List<Object>) {
            List<Object> out = new List<Object>();
            for (Object item : (List<Object>) o) {
                if (out.size() >= 60) break;
                out.add(trimDeep(item, depth + 1));
            }
            return out;
        }
        if (o instanceof Map<String, Object>) {
            Map<String, Object> out = new Map<String, Object>();
            Map<String, Object> m = (Map<String, Object>) o;
            for (String k : m.keySet()) {
                if (SECRET_KEY.matcher(k).find()) continue; // never pass on anything named like a credential
                out.put(k, trimDeep(m.get(k), depth + 1));
            }
            return out;
        }
        return o;
    }

    private static final Pattern SECRET_KEY = Pattern.compile('(?i)(token|secret|password|passwd|credential|api_?key|client_?id|authorization|cookie|session)');

    /** Removes emails, credentials, tokens and user / org ids from free text, then truncates. */
    @TestVisible
    private static String scrub(String value, Integer max) {
        if (value == null) return null;
        String s = value.length() > max * 2 ? value.left(max * 2) : value;
        s = s.replaceAll('[\\w.+-]+@[\\w-]+(\\.[\\w-]+)+', '[hidden]')
            .replaceAll('(?i)bearer\\s+[A-Za-z0-9._~+/=-]+', 'Bearer [hidden]')
            .replaceAll('(?i)\\b(access_token|refresh_token|client_secret|client_id|api_?key|token|secret|password|authorization|sig|signature)(["\']?\\s*[=:]\\s*["\']?)[^\\s&"\',;}]+', '$1$2[hidden]')
            .replaceAll('\\b(EAA[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|AIza[A-Za-z0-9_-]{30,})', '[hidden]')
            .replaceAll('\\b00D[A-Za-z0-9]{12}![A-Za-z0-9._]+', '[hidden]')
            .replaceAll('\\b(005|00D|0PS|0Ha|0pu)[A-Za-z0-9]{12}([A-Za-z0-9]{3})?\\b', '[hidden]');
        return s.abbreviate(max);
    }

    /** Instagram handles (@name) in our replies point at real commenters: replace them. */
    @TestVisible
    private static String noHandles(String value) {
        return value == null ? null : value.replaceAll('@[A-Za-z0-9._]{1,30}', '@fan');
    }
}
