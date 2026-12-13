/** Shared helpers for the Showrunner's actions: find a Reel, log every agent action. */
public with sharing class ShowrunnerSupport {
    public static final Integer MAX_REMAKES = 2;

    public static Anime_Content__c reel(String externalId) {
        List<Anime_Content__c> rows = [
            SELECT Id, External_Id__c, Name, Slot__c, Format__c, Topic__c, Status__c, Approval_Status__c, Hold_Reason__c,
                Quality_Score__c, QA_Issues__c, Director_Notes__c, Strategy__c, Render_Report__c, Script_JSON__c, Caption__c,
                Video_URL__c, Cover_URL__c, Error_Message__c, Remakes__c, Showrunner_Directive__c, Anime__r.Name, Style__r.Name,
                Scheduled_For__c,
                Dry_Run__c, Attempts__c, CreatedDate, YouTube_Video_Id__c, YouTube_Views__c, YouTube_Shares__c,
                YouTube_Likes__c, YouTube_Comments__c, YouTube_Views_24h__c, YouTube_Shares_24h__c,
                YouTube_Avg_View_Pct__c, YouTube_Avg_View_Seconds__c, YouTube_Metrics_Updated_At__c,
                YouTube_Metrics_24h_At__c, YouTube_Index__c
            FROM Anime_Content__c WHERE External_Id__c = :externalId LIMIT 1
        ];
        if (rows.isEmpty()) {
            throw new InstaAgentConfig.InstaAgentException('No Reel with id ' + externalId);
        }
        return rows[0];
    }

    /**
     * Is a claim in this Reel wrong (so it may never post)? A letter's report carries the critic's own verdict on the
     * facts (critic.facts_ok); its "pass" is the craft verdict too, and false there only means "could be better".
     * 13 Dec: reading any "pass":false as a fact problem dropped every held letter for two days (facts_ok was true).
     */
    public static Boolean factProblem(Anime_Content__c c) {
        String qa = c.QA_Issues__c == null ? '' : c.QA_Issues__c;
        if (qa.containsIgnoreCase('fact checker flagged') || qa.containsIgnoreCase('did not confirm all facts')) return true;
        if (String.isBlank(c.Render_Report__c)) return false;
        try {
            Object parsed = JSON.deserializeUntyped(c.Render_Report__c);
            if (parsed instanceof Map<String, Object>) {
                Map<String, Object> report = (Map<String, Object>) parsed;
                if (report.get('format') == 'Letter') {
                    Object critic = report.get('critic');
                    return !(critic instanceof Map<String, Object>) || ((Map<String, Object>) critic).get('facts_ok') != true;
                }
            }
        } catch (Exception e) {
            // a cut-off report (the field holds 131k): fall through to the older formats' check
        }
        return c.Render_Report__c.replace(' ', '').contains('"pass":false');
    }

    /**
     * Did a letter fail its video check (the wrong person, not anime, another creator's mark, or a score under 5)? The
     * letter pipeline writes "visual check: ..." into QA_Issues only then. Such a version is never kept for posting
     * (13 Dec: once held letters stopped being dropped as "fact problems", a score-2 Reel showing the wrong people
     * went into the bank as ready).
     */
    public static Boolean failedVideoCheck(Anime_Content__c c) {
        return c.QA_Issues__c != null && c.QA_Issues__c.startsWith('visual check:')
            || c.QA_Issues__c != null && c.QA_Issues__c.contains('; visual check:');
    }

    public static void log(String agent, String action, String reelId, String details, Boolean needsOwner, String severity) {
        insert new Agent_Activity__c(
            Name = (action + ' · ' + (reelId == null ? '' : reelId)).abbreviate(80),
            Agent__c = agent, Action__c = action, Reel__c = reelId,
            Details__c = details == null ? null : details.abbreviate(5000),
            Needs_Owner__c = needsOwner == true, Severity__c = severity == null ? 'info' : severity
        );
    }

    public static Object parse(String jsonText) {
        if (String.isBlank(jsonText)) {
            return null;
        }
        try {
            return JSON.deserializeUntyped(jsonText);
        } catch (Exception e) {
            return jsonText.abbreviate(2000);
        }
    }
}
