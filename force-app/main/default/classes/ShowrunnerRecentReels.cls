/**
 * Showrunner action: the last N Reels (show, format, topic, status, quality, metrics) so the agent can judge
 * variety and performance before deciding anything.
 */
public with sharing class ShowrunnerRecentReels {
    public class Request {
        @InvocableVariable(label='How many' description='Number of recent Reels to return (default 6)')
        public Integer count;
    }

    public class Result {
        @InvocableVariable(label='Recent Reels' description='JSON list: id, when, slot, show, format, topic, status, director score, hold reason, views, avg watch seconds, look (style, effects, hook text, YouTube title)')
        public String reelsJson;
    }

    static Decimal hours(Datetime t) {
        return (Decimal.valueOf(Datetime.now().getTime() - t.getTime()) / 3600000).setScale(1);
    }

    /** Published is shown only when Salesforce also has an approval and a confirmed platform post. */
    @TestVisible
    static String effectiveStatus(Anime_Content__c c, Social_Post__c p) {
        if (c.Status__c != 'Published') return c.Status__c;
        Boolean confirmed = p != null && p.Status__c == 'Published'
            && String.isNotBlank(p.Instagram_Media_Id__c);
        Boolean approved = c.Approval_Status__c == 'Approved' || c.Approval_Status__c == 'Auto-Approved';
        if (!approved) return 'Misreported Published';
        if (!confirmed) return 'Published (unconfirmed)';
        return 'Published';
    }

    /** How the Reel looked and was titled (from its plan), so the agents can see when posts start to look alike. */
    @TestVisible
    static Map<String, Object> look(String directive) {
        Object parsed = ShowrunnerSupport.parse(directive);
        if (!(parsed instanceof Map<String, Object>)) return null;
        Map<String, Object> d = (Map<String, Object>) parsed;
        Set<String> effects = new Set<String>();
        if (d.get('edits') instanceof Map<String, Object>) {
            for (Object v : ((Map<String, Object>) d.get('edits')).values()) {
                for (Object e : v instanceof List<Object> ? (List<Object>) v : new List<Object>{ v }) {
                    Object name = e instanceof Map<String, Object> ? ((Map<String, Object>) e).get('fx') : e;
                    if (name != null) effects.add(String.valueOf(name));
                }
            }
        }
        Map<String, Object> hooks = d.get('hooks') instanceof Map<String, Object> ? (Map<String, Object>) d.get('hooks') : new Map<String, Object>();
        Map<String, Object> yt = d.get('youtube') instanceof Map<String, Object> ? (Map<String, Object>) d.get('youtube') : new Map<String, Object>();
        return new Map<String, Object>{ 'style' => d.get('style'), 'effects' => new List<String>(effects),
            'hook_text' => hooks.get('text'), 'youtube_title' => yt.get('title') };
    }

    @InvocableMethod(label='Get Recent Reels' description='Returns the most recent Reels with show, format, status, quality scores and Instagram metrics.')
    public static List<Result> run(List<Request> requests) {
        Integer n = requests.isEmpty() || requests[0].count == null ? 6 : Math.min(20, requests[0].count);
        List<Map<String, Object>> rows = new List<Map<String, Object>>();
        for (Anime_Content__c c : [
            SELECT External_Id__c, CreatedDate, Slot__c, Anime__r.Name, Format__c, Topic__c, Status__c, Quality_Score__c, Performance_Index__c, Verdict__c,
                Approval_Status__c,
                YouTube_Views__c, YouTube_Shares__c, YouTube_Video_Id__c, YouTube_Avg_View_Pct__c, YouTube_Avg_View_Seconds__c,
                YouTube_Views_24h__c, YouTube_Shares_24h__c, YouTube_Metrics_Updated_At__c, YouTube_Index__c,
                Hold_Reason__c, Showrunner_Directive__c, (SELECT Views__c, Reach__c, Shares__c, Saves__c, Avg_Watch_Time_Ms__c,
                    Views_24h__c, Reach_24h__c, Shares_24h__c, Saves_24h__c, Avg_Watch_Time_24h_Ms__c,
                    Published_At__c, Metrics_Updated_At__c, Metrics_24h_At__c,
                    Status__c, Instagram_Media_Id__c, Platform__c FROM Social_Posts__r LIMIT 1)
            FROM Anime_Content__c ORDER BY CreatedDate DESC LIMIT :n
        ]) {
            Social_Post__c p = c.Social_Posts__r.isEmpty() ? null : c.Social_Posts__r[0];
            rows.add(new Map<String, Object>{
                'id' => c.External_Id__c, 'when' => c.CreatedDate, 'slot' => c.Slot__c,
                'show' => c.Anime__r == null ? null : c.Anime__r.Name, 'format' => c.Format__c, 'topic' => c.Topic__c,
                'status' => effectiveStatus(c, p), 'raw_status' => c.Status__c,
                'approval_status' => c.Approval_Status__c, 'director_score' => c.Quality_Score__c, 'hold_reason' => c.Hold_Reason__c,
                'platform_status' => p == null ? 'No confirmed Instagram post'
                    : (p.Status__c == 'Published' && String.isNotBlank(p.Instagram_Media_Id__c) ? 'Published' : p.Status__c),
                'views' => p == null ? null : p.Views__c, 'reach' => p == null ? null : p.Reach__c,
                'shares' => p == null ? null : p.Shares__c, 'saves' => p == null ? null : p.Saves__c,
                'avg_watch_seconds' => p == null || p.Avg_Watch_Time_Ms__c == null ? null : p.Avg_Watch_Time_Ms__c / 1000,
                'instagram_24h' => p == null ? null : new Map<String, Object>{
                    'views' => p.Views_24h__c, 'reach' => p.Reach_24h__c, 'shares' => p.Shares_24h__c,
                    'saves' => p.Saves_24h__c,
                    'avg_watch_seconds' => p.Avg_Watch_Time_24h_Ms__c == null ? null : p.Avg_Watch_Time_24h_Ms__c / 1000,
                    'captured_at' => p.Metrics_24h_At__c
                },
                'performance_index' => c.Performance_Index__c, 'verdict' => c.Verdict__c,
                'youtube_views' => c.YouTube_Video_Id__c == null ? null : c.YouTube_Views__c,
                'youtube_shares' => c.YouTube_Shares__c,
                'youtube_avg_view_pct' => c.YouTube_Avg_View_Pct__c, 'youtube_avg_view_seconds' => c.YouTube_Avg_View_Seconds__c,
                'youtube_views_24h' => c.YouTube_Views_24h__c, 'youtube_shares_24h' => c.YouTube_Shares_24h__c,
                'youtube_metrics_updated_at' => c.YouTube_Metrics_Updated_At__c, 'youtube_index' => c.YouTube_Index__c,
                'post_age_hours' => p == null || p.Published_At__c == null ? null : hours(p.Published_At__c),
                'metrics_age_hours' => p == null || p.Metrics_Updated_At__c == null ? null : hours(p.Metrics_Updated_At__c),
                'look' => look(c.Showrunner_Directive__c)
            });
        }
        Result r = new Result();
        r.reelsJson = JSON.serialize(new Map<String, Object>{
            'note' => 'performance_index 1.00 = normal for this account; verdict "Too young" = under 12 h, do not judge it. '
                + 'metrics_age_hours = how stale the numbers are. youtube_views = the same Reel as a YouTube Short (not in the index).', 'reels' => rows });
        return new List<Result>{ r };
    }
}