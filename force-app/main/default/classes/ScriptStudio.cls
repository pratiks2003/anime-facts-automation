/**
 * The agent team that writes a Reel: Script Writer -> Creative Director (score, brief,
 * up to 2 rewrites) -> Fact Checker (+1 Director fix pass) -> Caption Writer.
 * At most 7 Einstein generations per Reel (free tier: 150 outputs/hour).
 */
public with sharing class ScriptStudio {
    public static final String WRITER = 'Insta_Script_Writer';
    public static final String DIRECTOR = 'Insta_Creative_Director';
    public static final String FACT_CHECKER = 'Insta_Fact_Checker';
    public static final String CAPTION = 'Insta_Caption_Writer';
    public static final String VISUAL = 'Insta_Visual_Director';
    public static final Integer MAX_REWRITES = 2;
    public static final Decimal REVISE_BELOW = 8.5;
    public static final Integer MAX_REMAKES = 2;
    public static final Integer MAX_FACT_ROUNDS = 3;

    public class Result {
        public Map<String, Object> script;
        public Decimal overall;
        public Map<String, Object> scores;
        public List<Object> notes = new List<Object>();
        public Map<String, Object> production;
        public Boolean factsPass = true;
        public List<Object> factIssues = new List<Object>();
        public Integer calls = 0;

        public Map<String, Object> toMap() {
            return new Map<String, Object>{
                'script' => script,
                'quality' => new Map<String, Object>{ 'overall' => overall, 'scores' => scores, 'notes' => notes },
                'production' => production,
                'fact_check' => new Map<String, Object>{ 'pass' => factsPass, 'issues' => factIssues },
                'calls' => calls
            };
        }
    }

    /**
     * request: {content_id, format, guide{mode,shape,tone}, anime, context, topic, facts[{id,anime,title,content,characters,spoiler_level}]}
     */
    public static Result run(Map<String, Object> request) {
        Integer startCalls = PromptRunner.calls;
        Result r = new Result();
        Map<String, Object> writerReq = new Map<String, Object>{
            'format' => request.get('format'),
            'anime' => request.get('anime'),
            'context' => request.get('context'),
            'topic' => request.get('topic'),
            'facts' => request.get('facts'),
            'lessons' => request.get('lessons'),
            'angle' => request.get('angle'),
            'length_seconds' => request.get('length_seconds')
        };
        Map<String, Object> guide = (Map<String, Object>) request.get('guide');
        if (guide != null) {
            writerReq.putAll(guide);
        }
        r.script = unwrap(PromptRunner.runJson(WRITER, writerReq));
        // The writer adapts a topic the facts can't carry and says so: keep that note for the team (get_reel_report).
        Object topicNote = r.script == null ? null : r.script.get('topic_note');

        // Creative Director: score + brief; rewrite while the score is under the bar (bounded).
        Map<String, Object> verdict;
        for (Integer i = 0; i <= MAX_REWRITES; i++) {
            verdict = direct(request, r.script, i == 0 ? null : forcedNotes(verdict));
            Object revised = verdict.get('revised_script');
            Boolean belowBar = scoreOf(verdict) < REVISE_BELOW;
            if (revised instanceof Map<String, Object> && i < MAX_REWRITES) {
                r.script = unwrap((Map<String, Object>) revised);
                continue; // re-score the rewrite
            }
            if (!belowBar || i == MAX_REWRITES) {
                break;
            }
            // Director approved its own sub-par script: loop again with its notes as required fixes.
        }
        applyVerdict(r, verdict);

        // Remakes: patches can't fix structure (hook, build-up, payoff order). If still under the bar,
        // the Writer starts over from the Director's notes; the best-scoring version wins.
        Map<String, Object> bestScript = r.script;
        Map<String, Object> bestVerdict = verdict;
        for (Integer i = 0; i < MAX_REMAKES && scoreOf(bestVerdict) < REVISE_BELOW; i++) {
            Map<String, Object> remakeReq = writerReq.clone();
            remakeReq.put('director_notes', bestVerdict.get('notes'));
            remakeReq.put('previous_script', bestScript);
            Map<String, Object> candidate = unwrap(PromptRunner.runJson(WRITER, remakeReq));
            Map<String, Object> candidateVerdict = direct(request, candidate, null);
            if (candidateVerdict.get('revised_script') instanceof Map<String, Object> && scoreOf(candidateVerdict) < REVISE_BELOW) {
                candidate = unwrap((Map<String, Object>) candidateVerdict.get('revised_script'));
            }
            if (scoreOf(candidateVerdict) > scoreOf(bestVerdict)) {
                bestScript = candidate;
                bestVerdict = candidateVerdict;
            }
        }
        r.script = bestScript;
        applyVerdict(r, bestVerdict);

        // Fact accuracy: the team repairs instead of blocking.
        repairFacts(request, r, writerReq);

        // Caption & hashtags written for the final script.
        Map<String, Object> caption = PromptRunner.runJson(
            CAPTION,
            new Map<String, Object>{ 'format' => request.get('format'), 'anime' => request.get('anime'), 'script' => r.script }
        );
        if (caption.get('caption') != null) {
            r.script.put('caption', caption.get('caption'));
        }
        if (caption.get('hashtags') instanceof List<Object>) {
            r.script.put('hashtags', caption.get('hashtags'));
        }
        directVisuals(request, r.script);
        if (topicNote != null && String.isNotBlank(String.valueOf(topicNote))) {
            r.notes.add(0, 'Writer changed the topic: ' + String.valueOf(topicNote).abbreviate(400));
        }
        r.calls = PromptRunner.calls - startCalls;
        return r;
    }

    /**
     * Visual Director: a shot list per scene (one shot per ~image_interval seconds of narration) naming
     * exactly WHO/WHAT is on screen, so every sentence shows what it talks about. Best effort: the
     * renderer derives shots itself if this fails.
     */
    public static void directVisuals(Map<String, Object> request, Map<String, Object> script) {
        if (!(script.get('scenes') instanceof List<Object>)) {
            return;
        }
        Map<String, Object> style = request.get('style') instanceof Map<String, Object>
            ? (Map<String, Object>) request.get('style') : new Map<String, Object>();
        Decimal interval = style.get('image_interval') == null ? 2.6 : Decimal.valueOf(String.valueOf(style.get('image_interval')));
        Decimal speed = style.get('voice_speed') == null ? 1.3 : Decimal.valueOf(String.valueOf(style.get('voice_speed')));
        List<Object> scenes = (List<Object>) script.get('scenes');
        List<Object> brief = new List<Object>();
        Set<String> characters = new Set<String>();
        if (request.get('facts') instanceof List<Object>) {
            for (Object f : (List<Object>) request.get('facts')) {
                Object names = ((Map<String, Object>) f).get('characters');
                if (names instanceof List<Object>) {
                    for (Object n : (List<Object>) names) {
                        characters.add(String.valueOf(n));
                    }
                }
            }
        }
        for (Integer i = 0; i < scenes.size(); i++) {
            Map<String, Object> scene = (Map<String, Object>) scenes[i];
            String narration = String.valueOf(scene.get('narration') == null ? '' : scene.get('narration'));
            Decimal seconds = narration.split('\\s+').size() / (2.85 * speed);
            brief.add(new Map<String, Object>{
                'index' => i, 'role' => scene.get('role'), 'narration' => narration, 'image_subject' => scene.get('image_subject'),
                'shots_wanted' => Math.max(1, (seconds / interval).round(System.RoundingMode.HALF_UP).intValue())
            });
        }
        try {
            Map<String, Object> out = PromptRunner.runJson(VISUAL, new Map<String, Object>{
                'anime' => request.get('anime'), 'characters' => new List<String>(characters), 'scenes' => brief
            });
            if (!(out.get('scenes') instanceof List<Object>)) {
                return;
            }
            for (Object o : (List<Object>) out.get('scenes')) {
                Map<String, Object> plan = (Map<String, Object>) o;
                Integer idx = plan.get('index') == null ? -1 : Integer.valueOf(String.valueOf(plan.get('index')));
                if (idx >= 0 && idx < scenes.size() && plan.get('shots') instanceof List<Object>) {
                    ((Map<String, Object>) scenes[idx]).put('shots', plan.get('shots'));
                }
            }
        } catch (Exception e) {
            System.debug(LoggingLevel.WARN, 'Visual Director failed: ' + e.getMessage());
        }
    }

    /**
     * Fact Checker -> minor issues: apply the checker's corrected sentence; major issues: Director fix pass.
     * Up to MAX_FACT_ROUNDS; if facts still fail, the Writer remakes the script with the problems as its brief.
     */
    public static void repairFacts(Map<String, Object> request, Result r, Map<String, Object> writerReq) {
        Map<String, Object> check;
        for (Integer round = 0; round < MAX_FACT_ROUNDS; round++) {
            check = factCheck(request, r.script);
            if ((Boolean) check.get('pass')) {
                break;
            }
            List<Object> remaining = applyMinorFixes(r.script, (List<Object>) check.get('issues'));
            if (!remaining.isEmpty()) {
                Map<String, Object> fix = direct(request, r.script, remaining);
                if (fix.get('revised_script') instanceof Map<String, Object>) {
                    r.script = unwrap((Map<String, Object>) fix.get('revised_script'));
                    applyVerdict(r, fix);
                }
            }
            check = null; // re-check on the next round
        }
        if (check == null) {
            check = factCheck(request, r.script);
        }
        if (!(Boolean) check.get('pass') && writerReq != null) {
            // Patching the wording has already failed MAX_FACT_ROUNDS times, so this is a fresh write from the same
            // verified facts: the Writer gets what the checker said and NOT its previous script. Handing it back the
            // sentence it just failed to defend is what kept it defending the sentence (8 Dec: three renders and a lost
            // slot over one claim about how Rukia got her name). With a blank page its own standing rule applies - write
            // the strongest Reel these facts support, and say in topic_note if that means another angle. No rule of ours
            // tells it which; that judgement is the whole reason it is an agent.
            Map<String, Object> remakeReq = writerReq.clone();
            remakeReq.put('director_notes', check.get('issues'));
            remakeReq.remove('previous_script');
            Map<String, Object> remade = unwrap(PromptRunner.runJson(WRITER, remakeReq));
            Map<String, Object> verdict = direct(request, remade, null);
            Map<String, Object> recheck = factCheck(request, remade);
            if ((Boolean) recheck.get('pass')) {
                r.script = remade;
                applyVerdict(r, verdict);
                check = recheck;
            }
        }
        r.factIssues = (List<Object>) check.get('issues');
        // Not check.get('pass'): the checker sets that false for ANY finding, including the "minor" wording
        // drift it just handed us a corrected sentence for, which applyMinorFixes has already dropped in. A
        // checker told to be precise finds a fresh nit in each sentence it corrects, so the loop above could
        // never converge and the Reel died after MAX_FACT_ROUNDS. What must stop a Reel is a script that says
        // something untrue, which is what "major" means.
        r.factsPass = !hasMajor((List<Object>) check.get('issues'), (Boolean) check.get('pass'));
    }

    /** Whether anything left makes the script WRONG. An ungraded finding counts as major; with no grades at
     *  all, the checker's own verdict stands (an older Fact Checker version that sends no severities). */
    @TestVisible
    private static Boolean hasMajor(List<Object> issues, Boolean checkerPass) {
        if (issues == null || issues.isEmpty()) {
            return !(checkerPass == true);  // no findings at all: its own verdict stands
        }
        Boolean graded = false;
        for (Object o : issues) {
            if (!(o instanceof Map<String, Object>)) {
                continue;
            }
            Object sev = ((Map<String, Object>) o).get('severity');
            String severity = sev == null ? '' : String.valueOf(sev).trim().toLowerCase();
            if (String.isNotBlank(severity)) {
                graded = true;
                if (severity != 'minor') {
                    return true;
                }
            }
        }
        return graded ? false : !(checkerPass == true);
    }

    /** Applies "minor" fixes in place (exact sentence replacement); returns issues that still need the Director. */
    @TestVisible
    private static List<Object> applyMinorFixes(Map<String, Object> script, List<Object> issues) {
        List<Object> remaining = new List<Object>();
        List<Object> scenes = (List<Object>) script.get('scenes');
        for (Object o : issues) {
            Map<String, Object> issue = (Map<String, Object>) o;
            String sentence = (String) issue.get('sentence');
            String fix = (String) issue.get('fix');
            Boolean applied = false;
            if (issue.get('severity') == 'minor' && String.isNotBlank(sentence) && String.isNotBlank(fix) && scenes != null) {
                for (Object so : scenes) {
                    Map<String, Object> scene = (Map<String, Object>) so;
                    String narration = (String) scene.get('narration');
                    if (narration != null && narration.contains(sentence)) {
                        scene.put('narration', narration.replace(sentence, fix));
                        applied = true;
                        break;
                    }
                }
            }
            if (!applied) {
                remaining.add(issue);
            }
        }
        return remaining;
    }

    /**
     * Post-render revision: QA found problems (length, pacing, facts). Director fixes the script with the
     * issues as notes, facts are repaired, caption rewritten. Used by /insta/studio/revise.
     */
    public static Result revise(Map<String, Object> request) {
        Integer startCalls = PromptRunner.calls;
        Result r = new Result();
        r.script = unwrap((Map<String, Object>) request.get('script'));
        Map<String, Object> fix = direct(request, r.script, (List<Object>) request.get('issues'));
        if (fix.get('revised_script') instanceof Map<String, Object>) {
            r.script = unwrap((Map<String, Object>) fix.get('revised_script'));
        }
        applyVerdict(r, fix);
        repairFacts(request, r, null);
        Map<String, Object> caption = PromptRunner.runJson(
            CAPTION,
            new Map<String, Object>{ 'format' => request.get('format'), 'anime' => request.get('anime'), 'script' => r.script }
        );
        if (caption.get('caption') != null) {
            r.script.put('caption', caption.get('caption'));
        }
        if (caption.get('hashtags') instanceof List<Object>) {
            r.script.put('hashtags', caption.get('hashtags'));
        }
        directVisuals(request, r.script);
        r.calls = PromptRunner.calls - startCalls;
        return r;
    }


    /** Models sometimes wrap the script as {"script": {...}}; return the object that has "scenes". */
    @TestVisible
    private static Map<String, Object> unwrap(Map<String, Object> candidate) {
        Map<String, Object> current = candidate;
        for (Integer depth = 0; depth < 3 && current != null && !current.containsKey('scenes'); depth++) {
            Object nested = current.get('script') != null ? current.get('script') : current.get('revised_script');
            if (!(nested instanceof Map<String, Object>)) {
                break;
            }
            Map<String, Object> next = (Map<String, Object>) nested;
            for (String key : new List<String>{ 'title', 'mood', 'caption', 'hashtags', 'first_comment' }) {
                if (!next.containsKey(key) && current.containsKey(key)) {
                    next.put(key, current.get(key));
                }
            }
            current = next;
        }
        return current;
    }

    private static Decimal scoreOf(Map<String, Object> verdict) {
        Object overall = verdict == null ? null : verdict.get('overall');
        return overall == null ? 0 : Decimal.valueOf(String.valueOf(overall));
    }

    private static List<Object> forcedNotes(Map<String, Object> verdict) {
        List<Object> notes = new List<Object>{ 'Score ' + scoreOf(verdict) + ' is below the 8.5 bar: return verdict "revise" with a full revised_script fixing these notes.' };
        if (verdict != null && verdict.get('notes') instanceof List<Object>) {
            notes.addAll((List<Object>) verdict.get('notes'));
        }
        return notes;
    }

    private static Map<String, Object> direct(Map<String, Object> request, Map<String, Object> script, List<Object> issues) {
        Map<String, Object> req = new Map<String, Object>{
            'format' => request.get('format'),
            'facts' => request.get('facts'),
            'length_seconds' => request.get('length_seconds'),
            'script' => script
        };
        // The Showrunner's brief went to the Writer and stopped there, so the Director approved scripts that had
        // drifted off it: on 8 Dec a Reel briefed on "why Yami chose Asta" shipped about grimoires and devils, and
        // the post-render check scored it 2/10 with nothing left that could act. The Director sees the brief now.
        if (request.get('brief') != null && String.isNotBlank(String.valueOf(request.get('brief')))) {
            req.put('brief', request.get('brief'));
        }
        if (issues != null && !issues.isEmpty()) {
            req.put('issues', issues);
        }
        return PromptRunner.runJson(DIRECTOR, req);
    }

    private static Map<String, Object> factCheck(Map<String, Object> request, Map<String, Object> script) {
        Map<String, Object> check = PromptRunner.runJson(
            FACT_CHECKER,
            new Map<String, Object>{ 'script' => script.get('scenes'), 'facts' => request.get('facts') }
        );
        if (!(check.get('pass') instanceof Boolean)) {
            check.put('pass', false);
        }
        if (!(check.get('issues') instanceof List<Object>)) {
            check.put('issues', new List<Object>());
        }
        return check;
    }

    private static void applyVerdict(Result r, Map<String, Object> verdict) {
        Object overall = verdict.get('overall');
        r.overall = overall == null ? null : Decimal.valueOf(String.valueOf(overall)).setScale(1);
        r.scores = (Map<String, Object>) verdict.get('scores');
        r.notes = verdict.get('notes') instanceof List<Object> ? (List<Object>) verdict.get('notes') : new List<Object>();
        if (verdict.get('production') instanceof Map<String, Object>) {
            r.production = (Map<String, Object>) verdict.get('production');
        }
    }

    /** Persist the quality picture on the Reel (best effort; the REST caller also gets it). */
    public static void record(String contentId, Result r) {
        if (String.isBlank(contentId)) {
            return;
        }
        List<Anime_Content__c> rows = [SELECT Id FROM Anime_Content__c WHERE External_Id__c = :contentId LIMIT 1];
        if (rows.isEmpty()) {
            return;
        }
        List<String> lines = new List<String>();
        for (Object note : r.notes) {
            lines.add(String.valueOf(note));
        }
        String notes = String.join(lines, '\n');
        if (!r.factsPass) {
            notes += '\nFact check issues: ' + JSON.serialize(r.factIssues);
        }
        update new Anime_Content__c(
            Id = rows[0].Id,
            Quality_Score__c = r.overall,
            Director_Notes__c = notes.abbreviate(5000),
            Production_Brief__c = JSON.serialize(r.production == null ? new Map<String, Object>() : r.production).abbreviate(5000),
            Script_Source__c = 'Agentforce'
        );
    }
}
