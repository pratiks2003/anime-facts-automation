/**
 * The owner's HQ (public site /senpai/): what the bank system is doing right now, and the owner's switches.
 *
 * Owner, 9 Dec 2026: "a site which depicts the new system, so I can check what is going on just by opening it, and an
 * admin panel where I can stop the posting on Instagram / YouTube. Login admin / admin, not my Salesforce login."
 *
 * Security contract (the site guest calls this class):
 *  - state() is read-only and leaves out credentials, tokens, emails and user ids (free text goes through
 *    PublicAdminMirrorController.scrub);
 *  - the only writes are the owner's switches and password, and only with a valid session token. A token is
 *    "<expiry ms>.<HMAC-SHA256 of the expiry with Admin_Session_Key__c>": nothing is stored, a password change
 *    rotates the key and signs every old session out;
 *  - the password is kept as SHA-256(key + ':' + password), never in clear; after MAX_FAILS wrong tries in 15 minutes
 *    logins are refused for the rest of that window;
 *  - no callouts, no jobs, no agent calls.
 * Runs without sharing because the guest has no record access.
 */
public without sharing class SenpaiControlRoom {
    public static final String USERNAME = 'admin';
    public static final Integer SESSION_DAYS = 30;
    public static final Integer MAX_FAILS = 8;
    static final String FAILED = 'HQ login failed';

    /** Switch name -> settings field. */
    public static final Map<String, String> SWITCHES = new Map<String, String>{
        'automation' => 'Automation_Enabled__c',
        'instagram' => 'Post_Instagram__c',
        'youtube' => 'Post_YouTube__c',
        'facebook' => 'Post_Facebook__c',
        'comments' => 'Auto_Reply_Comments__c',
        'copilot' => 'Copilot_Fixes__c'
    };

    // ------------------------------------------------------------------------------------------------ admin

    @AuraEnabled
    public static Map<String, Object> login(String username, String password) {
        Datetime since = Datetime.now().addMinutes(-15);
        Integer fails = [SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = :FAILED AND CreatedDate >= :since];
        if (fails >= MAX_FAILS) {
            throw error('Too many wrong tries. Wait 15 minutes.');
        }
        InstaAgent_Settings__c s = settings();
        if (String.isBlank(s.Admin_Session_Key__c) || String.isBlank(s.Admin_Password_Hash__c)) {
            throw error('Login is not set up yet.');
        }
        if (username == null || username.trim().toLowerCase() != USERNAME || hash(s.Admin_Session_Key__c, password) != s.Admin_Password_Hash__c) {
            note(FAILED, 'Wrong username or password on the HQ page.', 'warning');
            throw error('Wrong username or password.');
        }
        Long expiry = Datetime.now().addDays(SESSION_DAYS).getTime();
        return new Map<String, Object>{ 'token' => sign(s.Admin_Session_Key__c, expiry), 'expires' => expiry };
    }

    /** Turn one switch on or off. Returns the new state of the page. */
    @AuraEnabled
    public static Map<String, Object> setSwitch(String token, String name, Boolean value) {
        requireAdmin(token);
        String field = SWITCHES.get(name);
        if (field == null || value == null) {
            throw error('Unknown switch.');
        }
        InstaAgent_Settings__c s = settings();
        s.put(field, value);
        upsert s;
        note('Owner switch', label(name) + (value ? ' turned ON' : ' turned OFF') + ' by the owner on the HQ page.', 'info');
        return state(token);
    }

    /** One tap: every platform off (the bank keeps filling), or every platform back on. */
    @AuraEnabled
    public static Map<String, Object> setAllPosting(String token, Boolean value) {
        requireAdmin(token);
        if (value == null) {
            throw error('Missing value.');
        }
        InstaAgent_Settings__c s = settings();
        s.Post_Instagram__c = value;
        s.Post_YouTube__c = value;
        s.Post_Facebook__c = value;
        upsert s;
        note('Owner switch', (value ? 'All posting resumed' : 'All posting stopped') + ' by the owner on the HQ page.', 'info');
        return state(token);
    }

    /** Queue a ready bank Reel to post on the next heartbeat (within ten minutes). */
    @AuraEnabled
    public static Map<String, Object> postNow(String token, String reelId) {
        requireAdmin(token);
        List<Anime_Content__c> c = [SELECT Id FROM Anime_Content__c WHERE External_Id__c = :reelId AND Slot__c = :ReelQueue.SLOT
                                    AND Status__c = 'Rendered' AND Approval_Status__c = 'Pending' AND Hold_Reason__c = null LIMIT 1];
        if (String.isBlank(reelId) || c.isEmpty()) {
            throw error('That Reel is not ready in the bank.');
        }
        InstaAgent_Settings__c s = settings();
        if (s.Post_Instagram__c == false && s.Post_YouTube__c == false && s.Post_Facebook__c == false) {
            throw error('Posting is off on every platform. Turn one on first.');
        }
        s.Post_Now_Reel__c = reelId;  // the heartbeat's fallback, if the event below is ever lost
        upsert s;
        EventBus.publish(new Owner_Post_Now__e(Reel_Id__c = reelId));  // posts at once (OwnerPostNowTrigger)
        note('Owner pick', 'The owner chose ' + reelId + ' to post now (HQ page).', 'info');
        return state(token);
    }

    public static final String TEST_PREFIX = 'TEST-';

    /**
     * Make a test Reel (owner, 12 Dec: "generating options in the Test section"). A letter Reel for the show the owner
     * names, rendered as a dry run that waits at Pending: it never posts, the agents never remake it, and it shows in
     * the Test tab. One at a time (each costs Gemini voice requests from the free daily allowance).
     */
    @AuraEnabled
    public static Map<String, Object> makeTest(String token, String anime, String notes) {
        requireAdmin(token);
        anime = anime == null ? '' : anime.normalizeSpace().left(120);
        if (String.isBlank(anime)) {
            throw error('Type the anime first.');
        }
        if ([SELECT COUNT() FROM Anime_Content__c WHERE External_Id__c LIKE 'TEST-%' AND Status__c IN ('Queued', 'Generating')
             AND LastModifiedDate >= :Datetime.now().addMinutes(-40)] > 0) {
            throw error('A test Reel is already being made. Wait for it to finish.');
        }
        List<Anime__c> show = [SELECT Id FROM Anime__c WHERE Name = :anime LIMIT 1];
        if (show.isEmpty()) {
            show.add(new Anime__c(Name = anime));
            insert show;
        }
        Datetime now = Datetime.now();
        String ext = TEST_PREFIX + now.format('yyyyMMdd-HHmmss', InstaAgentConfig.TIMEZONE_ID);
        insert new Anime_Content__c(Name = 'Test · ' + anime.left(60), External_Id__c = ext, Format__c = 'Letter',
            Topic__c = String.isBlank(notes) ? null : notes.normalizeSpace().left(255), Anime__c = show[0].Id,
            Slot__c = 'Manual', Scheduled_For__c = now, Status__c = 'Queued', Approval_Status__c = 'Pending', Dry_Run__c = true);
        EventBus.publish(new Owner_Test_Reel__e(Reel_Id__c = ext));  // renders at once (OwnerTestReelTrigger)
        note('Owner test', 'The owner asked for a test Reel of ' + anime + ' (HQ page): ' + ext, 'info');
        return state(token);
    }

    static final List<String> REEL_SLOTS = new List<String>{ 'Morning', 'Midday', 'Evening', 'Night', 'Extra' };

    /**
     * The owner sets how many Reels go out a day and when (owner, 12 Dec: "control from the HQ number of schedule and
     * time"). The times become the schedule; the safety limit stays 6 per 24 h ("keep limit 6 but we post 2") so a late
     * Reel can still catch up. The agents cannot move the times until the owner hands the schedule back
     * (releaseSchedule). The carousel is switched off: the owner's times are every post of the day.
     */
    @AuraEnabled
    public static Map<String, Object> setSchedule(String token, List<String> times) {
        requireAdmin(token);
        List<String> clean = new List<String>();
        for (String t : times == null ? new List<String>() : times) {
            t = t == null ? '' : t.trim().left(5);
            if (String.isBlank(t)) continue;
            if (!Pattern.matches('([01][0-9]|2[0-3]):[0-5][0-9]', t)) throw error(t + ' is not a time like 18:00.');
            if (!clean.contains(t)) clean.add(t);
        }
        if (clean.isEmpty()) throw error('Add at least one time. To stop posting, use the posting switches.');
        if (clean.size() > REEL_SLOTS.size()) throw error('At most ' + REEL_SLOTS.size() + ' Reels a day.');
        clean.sort();
        Map<String, Object> slots = new Map<String, Object>{ 'Carousel' => 'off' };
        for (Integer i = 0; i < REEL_SLOTS.size(); i++) slots.put(REEL_SLOTS[i], i < clean.size() ? clean[i] : 'off');
        InstaAgent_Settings__c s = settings();   // the safety limit (6 a day) stays: the times alone decide how many post
        String problem = Playbook.validate('slot_times', slots);
        if (problem != null) throw error(problem.capitalize());
        List<Agent_Playbook__c> rows = [SELECT Id, Value__c FROM Agent_Playbook__c WHERE Key__c = 'slot_times' LIMIT 1];
        Agent_Playbook__c row = rows.isEmpty() ? new Agent_Playbook__c(Name = 'slot_times', Key__c = 'slot_times') : rows[0];
        String old = row.Value__c;
        row.Value__c = JSON.serialize(slots);
        upsert row;
        s.Morning_Slot_IST__c = clean.size() > 0 ? clean[0] : null;
        s.Midday_Slot_IST__c = clean.size() > 1 ? clean[1] : null;
        s.Evening_Slot_IST__c = clean.size() > 2 ? clean[2] : null;
        s.Night_Slot_IST__c = clean.size() > 3 ? clean[3] : null;
        s.Extra_Slot_IST__c = clean.size() > 4 ? clean[4] : null;
        s.Owner_Schedule__c = true;
        upsert s;
        InstaAgentConfig.refresh();
        insert new Strategy_Change__c(Name = 'Owner: slot_times', Setting__c = 'slot_times', Old_Value__c = old, New_Value__c = row.Value__c,
            Reason__c = 'The owner set the posting schedule on the HQ page: ' + String.join(clean, ', ') + ' IST.',
            Changed_By__c = Playbook.OWNER, Status__c = 'Active', Reels_Since__c = 0);
        note('Owner schedule', 'The owner set the schedule on the HQ page: ' + clean.size() + ' a day at ' + String.join(clean, ', ') + ' IST. The agents keep it until the owner hands it back.', 'info');
        return state(token);
    }

    /** How many finished Reels the bank keeps ready (1-12). Fewer = fewer Reels made and fewer free quotas spent. */
    @AuraEnabled
    public static Map<String, Object> setBankSize(String token, Integer size) {
        requireAdmin(token);
        if (size == null || size < 1 || size > ReelQueue.MAX_DEPTH) throw error('Bank size is 1 to ' + ReelQueue.MAX_DEPTH + '.');
        InstaAgent_Settings__c s = settings();
        Integer old = ReelQueue.target();
        s.Bank_Size__c = size;
        upsert s;
        InstaAgentConfig.refresh();
        note('Bank size', 'The owner set the bank to ' + size + ' Reels (was ' + old + ') on the HQ page.', 'info');
        return state(token);
    }

    /** Give the posting times back to the agents (they may move them again, within the owner's daily limit). */
    @AuraEnabled
    public static Map<String, Object> releaseSchedule(String token) {
        requireAdmin(token);
        InstaAgent_Settings__c s = settings();
        s.Owner_Schedule__c = false;
        upsert s;
        InstaAgentConfig.refresh();
        note('Owner schedule', 'The owner handed the posting times back to the agents (still at most ' + Playbook.maxPerDay() + ' a day).', 'info');
        return state(token);
    }

    static Map<String, Object> postingTimes() {
        InstaAgent_Settings__c s = settings();
        List<String> times = new List<String>();
        for (String t : new List<String>{ s.Morning_Slot_IST__c, s.Midday_Slot_IST__c, s.Evening_Slot_IST__c, s.Night_Slot_IST__c, s.Extra_Slot_IST__c }) {
            if (String.isNotBlank(t)) times.add(t);
        }
        times.sort();
        return new Map<String, Object>{ 'times' => times, 'owner' => s.Owner_Schedule__c == true };
    }

    public static final String REMOVED = 'Removed by the owner on the HQ page';

    /**
     * Throw a Reel out of the bank (ready, held or still being made). Its place frees up at once and the next heartbeat
     * starts a replacement. A Reel still rendering stays out: ReelGuard keeps it Rejected when the pipeline finishes.
     */
    @AuraEnabled
    public static Map<String, Object> removeFromBank(String token, String reelId) {
        requireAdmin(token);
        List<Anime_Content__c> c = [SELECT Id FROM Anime_Content__c WHERE External_Id__c = :reelId AND Slot__c = :ReelQueue.SLOT
                                    AND Approval_Status__c = 'Pending' LIMIT 1];
        if (String.isBlank(reelId) || c.isEmpty()) {
            throw error('That Reel is not in the bank any more.');
        }
        update new Anime_Content__c(Id = c[0].Id, Approval_Status__c = 'Rejected', Hold_Reason__c = REMOVED);
        InstaAgent_Settings__c s = settings();
        if (s.Post_Now_Reel__c == reelId) {
            s.Post_Now_Reel__c = null;
            upsert s;
        }
        note('Owner removed', 'The owner removed ' + reelId + ' from the bank (HQ page). The bank makes a replacement.', 'info');
        return state(token);
    }

    /** Take back a "Post now" that has not gone out yet. */
    @AuraEnabled
    public static Map<String, Object> cancelPostNow(String token) {
        requireAdmin(token);
        InstaAgent_Settings__c s = settings();
        s.Post_Now_Reel__c = null;
        upsert s;
        return state(token);
    }

    @AuraEnabled
    public static Map<String, Object> changePassword(String token, String newPassword) {
        requireAdmin(token);
        if (String.isBlank(newPassword) || newPassword.length() < 5 || newPassword.length() > 100) {
            throw error('Use 5 to 100 characters.');
        }
        setPassword(newPassword);  // new key: every other session is signed out
        note('Owner switch', 'HQ password changed.', 'info');
        return login(USERNAME, newPassword);
    }

    /** Sets the password and a fresh signing key (also used once from anonymous Apex to set admin / admin). */
    public static void setPassword(String password) {
        InstaAgent_Settings__c s = settings();
        s.Admin_Session_Key__c = EncodingUtil.convertToHex(Crypto.generateAesKey(256));
        s.Admin_Password_Hash__c = hash(s.Admin_Session_Key__c, password);
        upsert s;
    }

    @TestVisible
    static String hash(String key, String password) {
        return EncodingUtil.convertToHex(Crypto.generateDigest('SHA-256', Blob.valueOf(key + ':' + (password == null ? '' : password))));
    }

    @TestVisible
    static String sign(String key, Long expiry) {
        Blob mac = Crypto.generateMac('hmacSHA256', Blob.valueOf(String.valueOf(expiry)), Blob.valueOf(key));
        return expiry + '.' + EncodingUtil.convertToHex(mac);
    }

    @TestVisible
    static Boolean isAdmin(String token) {
        if (String.isBlank(token) || !token.contains('.')) return false;
        InstaAgent_Settings__c s = settings();
        if (String.isBlank(s.Admin_Session_Key__c)) return false;
        Long expiry;
        try {
            expiry = Long.valueOf(token.substringBefore('.'));
        } catch (Exception e) {
            return false;
        }
        return expiry > Datetime.now().getTime() && sign(s.Admin_Session_Key__c, expiry) == token;
    }

    static void requireAdmin(String token) {
        if (!isAdmin(token)) {
            throw error('Please log in again.');
        }
    }

    static InstaAgent_Settings__c settings() {
        InstaAgent_Settings__c s = InstaAgent_Settings__c.getOrgDefaults();
        if (s == null || s.Id == null) {
            s = InstaAgentConfig.get();
        }
        return s;
    }

    static String label(String name) {
        return new Map<String, String>{ 'automation' => 'Making and posting (everything)', 'instagram' => 'Instagram posting',
            'youtube' => 'YouTube posting', 'facebook' => 'Facebook posting', 'comments' => 'Comment replies',
            'copilot' => 'Copilot code fixes' }.get(name);
    }

    static void note(String action, String text, String severity) {
        try {
            ShowrunnerSupport.log('Owner', action, null, text, false, severity);
        } catch (Exception e) {
            System.debug(LoggingLevel.WARN, 'HQ note not saved: ' + e.getMessage());
        }
    }

    static AuraHandledException error(String message) {
        AuraHandledException e = new AuraHandledException(message);
        e.setMessage(message);
        return e;
    }

    // ------------------------------------------------------------------------------------------------ state

    /** Everything the page shows, in one call. `token` only decides whether the switches can be changed. */
    @AuraEnabled
    public static Map<String, Object> state(String token) {
        Datetime now = Datetime.now();
        Map<String, Object> out = new Map<String, Object>{ 'now' => now, 'admin' => isAdmin(token) };
        try { out.put('switches', switches()); } catch (Exception e) { out.put('switches', new Map<String, Object>()); }
        try { out.put('bank', bank(now)); } catch (Exception e) { out.put('bank', new Map<String, Object>{ 'error' => e.getMessage() }); }
        try { out.put('tests', tests(now)); } catch (Exception e) { out.put('tests', new List<Object>()); }
        try { out.put('slots', slots(now)); } catch (Exception e) { out.put('slots', new List<Object>()); }
        try { out.put('making', making()); } catch (Exception e) { out.put('making', new List<Object>()); }
        try { out.put('posts', posts()); } catch (Exception e) { out.put('posts', new List<Object>()); }
        try { out.put('schedule', postingTimes()); } catch (Exception e) { out.put('schedule', new Map<String, Object>()); }
        try { out.put('limit', limits(now)); } catch (Exception e) { out.put('limit', new Map<String, Object>()); }
        try { out.put('heartbeat', heartbeat()); } catch (Exception e) { out.put('heartbeat', new Map<String, Object>()); }
        try { out.put('problems', problems(now)); } catch (Exception e) { out.put('problems', new List<Object>()); }
        try { out.put('feed', feed()); } catch (Exception e) { out.put('feed', new List<Object>()); }
        try { out.put('journal', HqController.journal()); } catch (Exception e) { out.put('journal', new List<Object>()); }
        try { out.put('season', HqController.seasonShare(now)); } catch (Exception e) { out.put('season', new Map<String, Object>()); }
        out.put('verdict', verdict(out));
        return out;
    }

    static Map<String, Object> switches() {
        InstaAgent_Settings__c s = settings();
        return new Map<String, Object>{
            'automation' => s.Automation_Enabled__c == true,
            'instagram' => s.Post_Instagram__c != false,
            'youtube' => s.Post_YouTube__c != false,
            'facebook' => s.Post_Facebook__c != false,
            'comments' => s.Auto_Reply_Comments__c != false,
            'copilot' => s.Copilot_Fixes__c == true,
            'dryRun' => s.Dry_Run__c == true,
            'postNow' => s.Post_Now_Reel__c
        };
    }

    static String clean(Object value, Integer max) {
        return value == null ? null : PublicAdminMirrorController.scrub(String.valueOf(value), max);
    }

    /** The bank: every alive Reel with what it is about, where it is, and how good our checks think it is. */
    static Map<String, Object> bank(Datetime now) {
        List<Anime_Content__c> pool = [SELECT Id, External_Id__c, Name, Topic__c, Format__c, Status__c, Approval_Status__c,
                                              Hold_Reason__c, Edit_Score__c, Quality_Score__c, CreatedDate, Showrunner_Directive__c,
                                              Anime__r.Name, Cover_URL__c, Video_URL__c
                                       FROM Anime_Content__c
                                       WHERE Slot__c = :ReelQueue.SLOT AND Approval_Status__c = 'Pending' AND Status__c != 'Failed'
                                       AND CreatedDate >= :now.addHours(-ReelQueue.TTL_HOURS)
                                       ORDER BY CreatedDate DESC LIMIT 50];
        Map<Id, Video_Job__c> jobs = new Map<Id, Video_Job__c>();
        for (Video_Job__c j : [SELECT Content__c, Stage__c, Status__c, Started_At__c, Run_URL__c FROM Video_Job__c
                               WHERE Content__c IN :pool ORDER BY CreatedDate ASC]) {
            jobs.put(j.Content__c, j);  // the latest job wins
        }
        List<Map<String, Object>> items = new List<Map<String, Object>>();
        Integer readyCount = 0, building = 0, held = 0;
        for (Anime_Content__c c : pool) {
            String st = ReelQueue.stateOf(c);
            if (st == 'ready') readyCount++;
            else if (st == 'being made') building++;
            else if (st == 'held for the Editor') held++;
            Video_Job__c j = jobs.get(c.Id);
            Long ageMin = (now.getTime() - c.CreatedDate.getTime()) / 60000;
            items.add(new Map<String, Object>{
                'id' => c.External_Id__c, 'show' => clean(ReelQueue.showOf(c), 80), 'topic' => clean(c.Topic__c, 200),
                'format' => c.Format__c, 'state' => st, 'status' => c.Status__c,
                'stage' => j == null ? null : clean(j.Stage__c, 120), 'jobStatus' => j == null ? null : j.Status__c,
                'run' => j == null ? null : j.Run_URL__c,
                'hold' => clean(c.Hold_Reason__c, 300), 'edit' => c.Edit_Score__c, 'quality' => c.Quality_Score__c,
                'ageMin' => ageMin, 'expiresInMin' => ReelQueue.TTL_HOURS * 60 - ageMin,
                'cover' => c.Cover_URL__c, 'video' => (st == 'ready' || st == 'held') ? c.Video_URL__c : null
            });
        }
        return new Map<String, Object>{ 'items' => items, 'target' => ReelQueue.target(), 'ready' => readyCount,
            'building' => building, 'held' => held, 'maxBuilding' => ReelQueue.MAX_BUILDING, 'ttlHours' => ReelQueue.TTL_HOURS,
            'lateHours' => ReelQueue.LATE_HOURS };
    }

    /**
     * Test Reels (owner, 12 Dec: "a Test section in HQ where I can preview this test like in the bank"): Reels made by
     * hand, outside the bank and the slots (Slot blank or Manual), from the last 7 days. Read-only: a test never posts.
     */
    public static List<Map<String, Object>> tests(Datetime now) {
        List<Anime_Content__c> pool = [SELECT Id, External_Id__c, Topic__c, Hook__c, Format__c, Status__c, Approval_Status__c,
                                              Hold_Reason__c, Edit_Score__c, Quality_Score__c, CreatedDate, LastModifiedDate,
                                              Anime__r.Name, Cover_URL__c, Video_URL__c, Script_JSON__c, Render_Report__c, Error_Message__c
                                       FROM Anime_Content__c
                                       WHERE (Slot__c = null OR Slot__c = 'Manual') AND Format__c = 'Letter'
                                       AND LastModifiedDate >= :now.addDays(-7)
                                       ORDER BY LastModifiedDate DESC LIMIT 12];
        Map<Id, Video_Job__c> jobs = new Map<Id, Video_Job__c>();
        for (Video_Job__c j : [SELECT Content__c, Stage__c, Status__c, Run_URL__c FROM Video_Job__c
                               WHERE Content__c IN :pool ORDER BY CreatedDate ASC]) {
            jobs.put(j.Content__c, j);  // the latest job wins
        }
        List<Map<String, Object>> items = new List<Map<String, Object>>();
        for (Anime_Content__c c : pool) {
            Map<String, Object> letter = new Map<String, Object>();
            Map<String, Object> report = new Map<String, Object>();
            try { letter = (Map<String, Object>) JSON.deserializeUntyped(c.Script_JSON__c); } catch (Exception e) { letter = new Map<String, Object>(); }
            try { report = (Map<String, Object>) JSON.deserializeUntyped(c.Render_Report__c); } catch (Exception e) { report = new Map<String, Object>(); }
            Map<String, Object> voice = letter.get('voice') instanceof Map<String, Object> ? (Map<String, Object>) letter.get('voice') : new Map<String, Object>();
            Map<String, Object> look = report.get('visual_check') instanceof Map<String, Object> ? (Map<String, Object>) report.get('visual_check') : new Map<String, Object>();
            String lookNote = null;
            if (look.get('problems') instanceof List<Object> && !((List<Object>) look.get('problems')).isEmpty()) {
                Object first = ((List<Object>) look.get('problems'))[0];
                lookNote = first instanceof Map<String, Object> ? String.valueOf(((Map<String, Object>) first).get('issue')) : String.valueOf(first);
            }
            Video_Job__c j = jobs.get(c.Id);
            // a remake started straight from GitHub leaves the Reel's own status alone: its running job tells
            Boolean making = c.Status__c == 'Queued' || c.Status__c == 'Generating'
                || (j != null && (j.Status__c == 'Queued' || j.Status__c == 'Dispatched' || j.Status__c == 'Running'));
            items.add(new Map<String, Object>{
                'id' => c.External_Id__c, 'show' => clean(c.Anime__r == null ? letter.get('anime') : c.Anime__r.Name, 80),
                'title' => clean(c.Topic__c, 120), 'hook' => clean(c.Hook__c, 250),
                'who' => clean(letter.get('from') == null ? null : letter.get('from') + ' → ' + letter.get('to'), 120),
                'frame' => clean(report.get('frame'), 40), 'voice' => clean(report.get('voice'), 80),
                'voiceDesign' => clean(voice.get('design'), 300), 'look' => look.get('score'), 'lookNote' => clean(lookNote, 200),
                'status' => c.Status__c, 'approval' => c.Approval_Status__c, 'making' => making,
                'stage' => j == null ? null : clean(j.Stage__c, 120), 'run' => j == null ? null : j.Run_URL__c,
                'hold' => clean(c.Hold_Reason__c, 300), 'error' => c.Status__c == 'Failed' ? clean(c.Error_Message__c, 300) : null,
                'edit' => c.Edit_Score__c, 'quality' => c.Quality_Score__c,
                'ageMin' => (now.getTime() - c.LastModifiedDate.getTime()) / 60000,
                'cover' => making ? null : c.Cover_URL__c, 'video' => making ? null : c.Video_URL__c
            });
        }
        return items;
    }

    /** Slots from 12 h ago (late ones still post) to 24 h ahead, and what each one got. */
    static List<Map<String, Object>> slots(Datetime now) {
        List<ReelSlotPlanner.Slot> due = ReelSlotPlanner.reelSlotsBetween(now.addHours(-ReelQueue.LATE_HOURS), now.addHours(24), InstaAgentConfig.get());
        List<Datetime> times = new List<Datetime>();
        for (ReelSlotPlanner.Slot s : due) times.add(s.scheduledFor);
        Map<String, Anime_Content__c> got = new Map<String, Anime_Content__c>();
        for (Anime_Content__c c : [SELECT Id, External_Id__c, Slot__c, Scheduled_For__c, Status__c, Approval_Status__c, Hold_Reason__c, Topic__c, Anime__r.Name
                                   FROM Anime_Content__c WHERE Scheduled_For__c IN :times AND Approval_Status__c != 'Rejected' AND Status__c != 'Failed']) {
            got.put(c.Slot__c + '@' + c.Scheduled_For__c.getTime(), c);
        }
        Map<Id, String> links = new Map<Id, String>();
        for (Social_Post__c p : [SELECT Content__c, Permalink__c FROM Social_Post__c WHERE Content__c IN :got.values() AND Permalink__c != null]) {
            links.put(p.Content__c, p.Permalink__c);
        }
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (ReelSlotPlanner.Slot s : due) {
            Anime_Content__c c = got.get(s.name + '@' + s.scheduledFor.getTime());
            String st;
            if (c == null) st = s.scheduledFor > now ? 'upcoming' : 'waiting';
            else if (c.Status__c == 'Published') st = 'posted';
            else if (c.Hold_Reason__c != null && c.Hold_Reason__c.startsWith('Posting limit')) st = 'spacing';
            else st = 'posting';
            out.add(new Map<String, Object>{ 'name' => s.name, 'at' => s.scheduledFor,
                'time' => s.scheduledFor.format('HH:mm', InstaAgentConfig.TIMEZONE_ID), 'day' => s.scheduledFor.format('EEE d MMM', InstaAgentConfig.TIMEZONE_ID),
                'state' => st, 'lateMin' => st == 'waiting' ? (now.getTime() - s.scheduledFor.getTime()) / 60000 : null,
                'reel' => c == null ? null : c.External_Id__c, 'topic' => c == null ? null : clean(c.Topic__c, 160),
                'show' => c == null || c.Anime__r == null ? null : clean(c.Anime__r.Name, 80),
                'hold' => c == null ? null : clean(c.Hold_Reason__c, 200), 'link' => c == null ? null : links.get(c.Id) });
        }
        return out;
    }

    /** GitHub jobs running now. */
    static List<Map<String, Object>> making() {
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (Video_Job__c j : [SELECT Job_Type__c, Stage__c, Status__c, Started_At__c, Dispatched_At__c, Run_URL__c, Content__r.External_Id__c, Content__r.Topic__c
                               FROM Video_Job__c WHERE Status__c IN ('Dispatched', 'Running') AND CreatedDate = LAST_N_DAYS:1
                               ORDER BY CreatedDate DESC LIMIT 6]) {
            out.add(new Map<String, Object>{ 'reel' => j.Content__r == null ? null : j.Content__r.External_Id__c,
                'topic' => j.Content__r == null ? null : clean(j.Content__r.Topic__c, 160), 'type' => j.Job_Type__c,
                'stage' => clean(j.Stage__c, 160), 'status' => j.Status__c, 'since' => j.Started_At__c == null ? j.Dispatched_At__c : j.Started_At__c,
                'run' => j.Run_URL__c });
        }
        return out;
    }

    /** The last posted Reels with their numbers on each platform. */
    static List<Map<String, Object>> posts() {
        List<Anime_Content__c> reels = [SELECT Id, External_Id__c, Topic__c, Slot__c, Scheduled_For__c, Cover_URL__c, Edit_Score__c,
                                               YouTube_Video_Id__c, YouTube_Views__c, Anime__r.Name, LastModifiedDate
                                        FROM Anime_Content__c WHERE Status__c = 'Published' AND Slot__c != 'Carousel'
                                        ORDER BY Scheduled_For__c DESC NULLS LAST LIMIT 12];
        Map<Id, Social_Post__c> ig = new Map<Id, Social_Post__c>();
        for (Social_Post__c p : [SELECT Content__c, Permalink__c, Views__c, Likes__c, Shares__c, Saves__c, Published_At__c
                                 FROM Social_Post__c WHERE Content__c IN :reels]) {
            ig.put(p.Content__c, p);
        }
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (Anime_Content__c c : reels) {
            Social_Post__c p = ig.get(c.Id);
            out.add(new Map<String, Object>{ 'id' => c.External_Id__c, 'topic' => clean(c.Topic__c, 160),
                'show' => c.Anime__r == null ? null : clean(c.Anime__r.Name, 80), 'slot' => c.Slot__c,
                'at' => p != null && p.Published_At__c != null ? p.Published_At__c : c.Scheduled_For__c, 'cover' => c.Cover_URL__c,
                'edit' => c.Edit_Score__c, 'igLink' => p == null ? null : p.Permalink__c, 'igViews' => p == null ? null : p.Views__c,
                'igLikes' => p == null ? null : p.Likes__c, 'igShares' => p == null ? null : p.Shares__c,
                'ytId' => c.YouTube_Video_Id__c, 'ytViews' => c.YouTube_Views__c });
        }
        return out;
    }

    /** The posting ceiling and how much of it the last 24 h used (counted here: InstaAgentConfig is with sharing). */
    static Map<String, Object> limits(Datetime now) {
        InstaAgent_Settings__c s = settings();
        Datetime since = now.addHours(-24);
        return new Map<String, Object>{
            'max_per_day' => s.Daily_Post_Limit__c == null ? 6 : s.Daily_Post_Limit__c.intValue(),
            'min_gap_minutes' => s.Min_Post_Gap_Minutes__c == null ? 90 : s.Min_Post_Gap_Minutes__c.intValue(),
            'posts_last_24h' => [SELECT COUNT() FROM Social_Post__c WHERE Status__c = 'Published' AND Published_At__c >= :since]
        };
    }

    /** Is the ten-minute bank heartbeat alive? It stamps Bank_Heartbeat_At__c on every run. */
    static Map<String, Object> heartbeat() {
        Datetime beat = settings().Bank_Heartbeat_At__c;
        Boolean alive = beat != null && beat > Datetime.now().addMinutes(-25);
        return new Map<String, Object>{ 'jobs' => alive ? 1 : 0, 'last' => beat, 'next' => beat == null ? null : beat.addMinutes(10),
            'known' => beat != null };
    }

    /** Is the ten-minute bank heartbeat still scheduled? (Admin context only: the guest cannot see scheduled jobs.) */
    @TestVisible
    static Map<String, Object> schedule() {
        Datetime last, next;
        Integer jobs = 0;
        for (CronTrigger t : [SELECT PreviousFireTime, NextFireTime FROM CronTrigger
                              WHERE CronJobDetail.Name LIKE 'InstaAgent Queue Release%' AND State IN ('WAITING', 'ACQUIRED', 'EXECUTING')]) {
            jobs++;
            if (t.PreviousFireTime != null && (last == null || t.PreviousFireTime > last)) last = t.PreviousFireTime;
            if (t.NextFireTime != null && (next == null || t.NextFireTime < next)) next = t.NextFireTime;
        }
        return new Map<String, Object>{ 'jobs' => jobs, 'last' => last, 'next' => next };
    }

    /** Things that went wrong in the last 24 h, newest first. */
    static List<Map<String, Object>> problems(Datetime now) {
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (Agent_Activity__c a : [SELECT Agent__c, Action__c, Reel__c, Details__c, CreatedDate FROM Agent_Activity__c
                                    WHERE (Action__c IN ('Bank error', 'Bank empty') OR Severity__c = 'error')
                                    AND CreatedDate = LAST_N_DAYS:1 ORDER BY CreatedDate DESC LIMIT 8]) {
            if (a.CreatedDate < now.addHours(-24)) continue;
            out.add(new Map<String, Object>{ 'what' => clean(a.Action__c, 80), 'reel' => a.Reel__c, 'when' => a.CreatedDate,
                'text' => clean(a.Details__c, 300) });
        }
        for (Map<String, Object> f : HqController.failures()) {
            out.add(new Map<String, Object>{ 'what' => 'Job failed: ' + f.get('type'), 'reel' => f.get('reel'), 'when' => f.get('when'),
                'text' => f.get('error') });
        }
        return out;
    }

    /** What the system and the agents did lately: the bank's own notes first-class. */
    static List<Map<String, Object>> feed() {
        List<Map<String, Object>> out = new List<Map<String, Object>>();
        for (Map<String, Object> a : HqController.activity()) {
            if (out.size() >= 30) break;
            out.add(a);
        }
        return out;
    }

    /** One line at the top: is everything fine, and if not, what. */
    @TestVisible
    static Map<String, Object> verdict(Map<String, Object> s) {
        Map<String, Object> sw = (Map<String, Object>) s.get('switches');
        Map<String, Object> hb = (Map<String, Object>) s.get('heartbeat');
        Map<String, Object> bank = (Map<String, Object>) s.get('bank');
        List<String> issues = new List<String>();
        String level = 'good';
        if (sw != null && sw.get('automation') == false) {
            return new Map<String, Object>{ 'level' => 'stopped', 'title' => 'Everything is stopped',
                'text' => 'No Reels are being made or posted. Turn "Making and posting" back on to restart.' };
        }
        if (sw != null && sw.get('instagram') == false && sw.get('youtube') == false && sw.get('facebook') == false) {
            level = 'paused';
            issues.add('Posting is stopped on every platform. The bank keeps filling.');
        } else if (sw != null) {
            List<String> off = new List<String>();
            if (sw.get('instagram') == false) off.add('Instagram');
            if (sw.get('youtube') == false) off.add('YouTube');
            if (sw.get('facebook') == false) off.add('Facebook');
            if (!off.isEmpty()) {
                level = 'paused';
                issues.add('Not posting to ' + String.join(off, ', ') + ' (your switch).');
            }
        }
        if (hb != null && hb.get('jobs') == 0 && hb.get('known') != false) {
            level = 'bad';
            issues.add('The bank heartbeat has not run for over 25 minutes: nothing fills or posts until it does.');
        }
        Object slotsObj = s.get('slots');
        if (slotsObj instanceof List<Object>) {
            for (Object o : (List<Object>) slotsObj) {
                Map<String, Object> slot = (Map<String, Object>) o;
                if (slot.get('state') == 'waiting' && slot.get('lateMin') != null && (Long) slot.get('lateMin') > 15) {
                    if (level == 'good') level = 'warn';
                    issues.add(slot.get('name') + ' slot (' + slot.get('time') + ') is ' + slot.get('lateMin') + ' min late, waiting for a ready Reel.');
                }
            }
        }
        Integer unseen = 0;
        try {
            for (Anime_Content__c c : [SELECT QA_Issues__c FROM Anime_Content__c WHERE Status__c IN ('Rendered', 'Queued', 'Generating')
                                       AND Approval_Status__c = 'Pending' AND CreatedDate = LAST_N_DAYS:3 LIMIT 50]) {
                if (ReelRecheck.waitingForChecker(c.QA_Issues__c)) unseen++;
            }
        } catch (Exception e) {
        }
        if (unseen > 0) {
            if (level == 'good') level = 'warn';
            issues.add(unseen + ' Reel(s) are waiting for the quality checker (Gemini was busy). They are checked again '
                + 'automatically and never posted unchecked.');
        }
        if (bank != null && bank.get('ready') == 0 && level == 'good') {
            level = 'warn';
            issues.add('No Reel is ready yet; ' + bank.get('building') + ' being made.');
        }
        String title = level == 'good' ? 'All good' : level == 'warn' ? 'Running, one thing to watch' : level == 'paused' ? 'Running, posting partly off' : 'Needs attention';
        return new Map<String, Object>{ 'level' => level, 'title' => title, 'text' => String.join(issues, ' ') };
    }
}
