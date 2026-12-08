/**
 * Study the pages that beat us, without being told to.
 *
 * Research reads the watched pages every day and writes the posts that beat their own page's normal
 * (Agent_Playbook__c "competitor_top_posts", ranked on views where Meta gives them). This picks the strongest one
 * nobody has studied yet and queues it as a Reference_Reel__c: GitHub measures its real pacing, cuts, on-screen text
 * and audio, deletes the file, and the Style Analyst turns the fingerprint into lessons - which the Planner then reads
 * in its brief. One per day, so it stays one small GitHub run and never floods the team with reference material.
 *
 * Nothing here says what to learn or copy: it only makes sure the best available example reaches the team.
 */
public with sharing class RivalStudy {
    public static final Decimal MIN_TIMES_NORMAL = 2;    // it must have clearly beaten its own page, not just edged it
    public static final Integer EVERY_HOURS = 24;
    public static final String MARKER = 'Picked by the team from the watched pages';

    /** Returns the URL queued, or null when there was nothing worth studying (or one is already running today). */
    public static String run(Datetime now) {
        List<Reference_Reel__c> recent = [SELECT Id, URL__c, CreatedDate FROM Reference_Reel__c
                                          WHERE CreatedDate >= :now.addDays(-30) ORDER BY CreatedDate DESC LIMIT 200];
        Set<String> seen = new Set<String>();
        for (Reference_Reel__c r : recent) {
            if (r.URL__c != null) seen.add(r.URL__c.trim().toLowerCase());
            if (r.CreatedDate >= now.addHours(-EVERY_HOURS)) return null;  // one study at a time
        }
        Map<String, Object> best;
        Decimal bestScore = 0;
        for (Object o : candidates()) {
            if (!(o instanceof Map<String, Object>)) continue;
            Map<String, Object> p = (Map<String, Object>) o;
            String url = String.valueOf(p.get('permalink'));
            Decimal ratio = number(p.get('times_normal'));
            if (String.isBlank(url) || url == 'null' || ratio == null || ratio < MIN_TIMES_NORMAL) continue;
            if (seen.contains(url.trim().toLowerCase()) || !ReferenceReels.validUrl(url.trim())) continue;
            if (ratio > bestScore) {
                bestScore = ratio;
                best = p;
            }
        }
        if (best == null) return null;
        String url = String.valueOf(best.get('permalink')).trim();
        insert new Reference_Reel__c(Name = url.abbreviate(80), URL__c = url, Status__c = 'Queued',
            Notes__c = (MARKER + ': @' + best.get('page') + ' got ' + bestScore + 'x its own normal'
                + (best.get('views') == null ? '' : ' (' + best.get('views') + ' views)')
                + (best.get('audio') == null ? '' : ', audio ' + best.get('audio')) + '.\nHook: ' + best.get('hook')).abbreviate(2000));
        ShowrunnerSupport.log('Insights', 'Studying a rival', null,
            '@' + best.get('page') + ' beat its own normal ' + bestScore + 'x. Measuring its pacing, cuts, text and audio; '
            + 'the lessons reach the Planner\'s brief when it finishes.\n' + url, false, 'info');
        return url;
    }

    static List<Object> candidates() {
        for (Agent_Playbook__c row : [SELECT Value__c FROM Agent_Playbook__c WHERE Key__c = 'competitor_top_posts' LIMIT 1]) {
            Object parsed = ShowrunnerSupport.parse(row.Value__c);
            if (parsed instanceof Map<String, Object>) {
                Object posts = ((Map<String, Object>) parsed).get('posts');
                if (posts instanceof List<Object>) return (List<Object>) posts;
            }
        }
        return new List<Object>();
    }

    static Decimal number(Object value) {
        if (value == null) return null;
        try {
            return Decimal.valueOf(String.valueOf(value));
        } catch (Exception e) {
            return null;
        }
    }
}
