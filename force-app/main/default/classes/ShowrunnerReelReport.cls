/** Showrunner action: everything known about one Reel - script, gate decision, quality checker, fact check, errors. */
public with sharing class ShowrunnerReelReport {
    public class Request {
        @InvocableVariable(label='Reel ID' description='External id of the Reel, e.g. R-20261128-AM' required=true)
        public String reelId;
    }
    public class Result {
        @InvocableVariable(label='Report' description='JSON: status, hold reason, scores, QA issues, quality checker findings, fact check, script scenes, error')
        public String reportJson;
    }

    @InvocableMethod(label='Get Reel Report' description='Full report for one Reel: script, scores, quality-checker and fact-check findings, hold reason and errors.')
    public static List<Result> run(List<Request> requests) {
        if (requests.isEmpty() || String.isBlank(requests[0].reelId)) {
            Result missingInput = new Result();
            missingInput.reportJson = JSON.serialize(new Map<String, Object>{ 'error' => 'Reel ID is required' });
            return new List<Result>{ missingInput };
        }
        String reelId = requests[0].reelId.trim();
        Anime_Content__c c;
        try {
            c = ShowrunnerSupport.reel(reelId);
        } catch (Exception e) {
            Result missing = new Result();
            missing.reportJson = JSON.serialize(new Map<String, Object>{ 'id' => reelId, 'error' => 'No Reel with id ' + reelId });
            return new List<Result>{ missing };
        }
        List<Object> scenes = new List<Object>();
        Object script = ShowrunnerSupport.parse(c.Script_JSON__c);
        if (script instanceof Map<String, Object> && ((Map<String, Object>) script).get('scenes') instanceof List<Object>) {
            for (Object o : (List<Object>) ((Map<String, Object>) script).get('scenes')) {
                Map<String, Object> s = (Map<String, Object>) o;
                scenes.add(new Map<String, Object>{ 'scene' => scenes.size() + 1, 'role' => s.get('role'), 'narration' => s.get('narration'),
                    'fx' => s.get('fx') });  // scene numbers: remake edits can target one scene ({"4":["freeze"]})
            }
        }
        List<Video_Job__c> jobs = [SELECT Job_Type__c, Status__c, Stage__c, Error_Message__c, Run_URL__c FROM Video_Job__c
                                   WHERE Content__c = :c.Id ORDER BY CreatedDate DESC LIMIT 1];
        List<Social_Post__c> posts = [SELECT Status__c, Platform__c, Instagram_Media_Id__c, Permalink__c, Published_At__c,
                                             Views__c, Reach__c, Shares__c, Saves__c, Avg_Watch_Time_Ms__c,
                                             Views_24h__c, Reach_24h__c, Shares_24h__c, Saves_24h__c,
                                             Avg_Watch_Time_24h_Ms__c, Metrics_Updated_At__c, Metrics_24h_At__c
                                      FROM Social_Post__c WHERE Content__c = :c.Id
                                      ORDER BY Published_At__c DESC LIMIT 20];
        Social_Post__c p = posts.isEmpty() ? null : posts[0];
        List<Object> publicationReceipts = new List<Object>();
        for (Social_Post__c post : posts) {
            publicationReceipts.add(new Map<String, Object>{
                'status' => post.Status__c, 'platform' => post.Platform__c,
                'instagram_media_id' => post.Instagram_Media_Id__c, 'permalink' => post.Permalink__c,
                'published_at' => post.Published_At__c,
                'metrics_updated_at' => post.Metrics_Updated_At__c,
                'views' => post.Views__c, 'reach' => post.Reach__c, 'shares' => post.Shares__c,
                'saves' => post.Saves__c,
                'avg_watch_seconds' => post.Avg_Watch_Time_Ms__c == null ? null : post.Avg_Watch_Time_Ms__c / 1000,
                'views_24h' => post.Views_24h__c, 'reach_24h' => post.Reach_24h__c,
                'shares_24h' => post.Shares_24h__c, 'saves_24h' => post.Saves_24h__c,
                'avg_watch_seconds_24h' => post.Avg_Watch_Time_24h_Ms__c == null ? null : post.Avg_Watch_Time_24h_Ms__c / 1000,
                'snapshot_24h_at' => post.Metrics_24h_At__c
            });
        }
        Map<String, Object> report = new Map<String, Object>{
            'id' => c.External_Id__c, 'slot' => c.Slot__c, 'show' => c.Anime__r == null ? null : c.Anime__r.Name,
            'format' => c.Format__c, 'topic' => c.Topic__c, 'style' => c.Style__r == null ? null : c.Style__r.Name,
            'status' => c.Status__c, 'approval' => c.Approval_Status__c, 'hold_reason' => c.Hold_Reason__c,
            'created_at' => c.CreatedDate, 'scheduled_for' => c.Scheduled_For__c,
            'plan' => ShowrunnerSupport.parse(c.Showrunner_Directive__c),
            'publication_receipts' => publicationReceipts,
            'director_score' => c.Quality_Score__c, 'qa_issues' => c.QA_Issues__c, 'director_notes' => c.Director_Notes__c,
            'render_report' => ShowrunnerSupport.parse(c.Render_Report__c), 'strategy' => ShowrunnerSupport.parse(c.Strategy__c),
            'scenes' => scenes, 'error' => c.Error_Message__c, 'remakes_so_far' => c.Remakes__c == null ? 0 : c.Remakes__c,
            'instagram' => p == null ? null : new Map<String, Object>{
                'views' => p.Views__c, 'reach' => p.Reach__c, 'shares' => p.Shares__c, 'saves' => p.Saves__c,
                'avg_watch_seconds' => p.Avg_Watch_Time_Ms__c == null ? null : p.Avg_Watch_Time_Ms__c / 1000,
                'views_24h' => p.Views_24h__c, 'reach_24h' => p.Reach_24h__c, 'shares_24h' => p.Shares_24h__c,
                'saves_24h' => p.Saves_24h__c,
                'avg_watch_seconds_24h' => p.Avg_Watch_Time_24h_Ms__c == null ? null : p.Avg_Watch_Time_24h_Ms__c / 1000,
                'metrics_updated_at' => p.Metrics_Updated_At__c, 'snapshot_24h_at' => p.Metrics_24h_At__c
            },
            'youtube_views' => c.YouTube_Video_Id__c == null ? null : c.YouTube_Views__c,
            'youtube_shares' => c.YouTube_Shares__c, 'youtube_likes' => c.YouTube_Likes__c,
            'youtube_comments' => c.YouTube_Comments__c,
            'youtube_avg_view_pct' => c.YouTube_Avg_View_Pct__c, 'youtube_avg_view_seconds' => c.YouTube_Avg_View_Seconds__c,
            'youtube_views_24h' => c.YouTube_Views_24h__c, 'youtube_shares_24h' => c.YouTube_Shares_24h__c,
            'youtube_metrics_updated_at' => c.YouTube_Metrics_Updated_At__c,
            'youtube_snapshot_24h_at' => c.YouTube_Metrics_24h_At__c,
            'youtube_index' => c.YouTube_Index__c,
            'remakes_left' => ShowrunnerSupport.MAX_REMAKES - (c.Remakes__c == null ? 0 : c.Remakes__c.intValue()),
            'last_job' => jobs.isEmpty() ? null : new Map<String, Object>{ 'type' => jobs[0].Job_Type__c, 'status' => jobs[0].Status__c,
                'stage' => jobs[0].Stage__c, 'error' => jobs[0].Error_Message__c }
        };
        Result r = new Result();
        r.reportJson = JSON.serialize(report).abbreviate(60000);
        return new List<Result>{ r };
    }
}