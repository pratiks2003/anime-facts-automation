/**
 * Showrunner action: the agents start GitHub jobs themselves when they want fresh data or tools - research, metrics,
 * fact top-up, knowledge sync, comment replies, or "learn from this Reel" (analyze a public Short / Reel).
 * Jobs that call Instagram have a burst guard: Meta restricted this account twice (26 and 28 Nov 2026) after bursts
 * of API calls, so an agent-started Instagram job must wait for the previous one.
 */
public with sharing class ShowrunnerRunJob implements Queueable, Database.AllowsCallouts {
    public static final String PREFIX = 'Job started: ';
    public static final Integer INSTAGRAM_GAP_MINUTES = 120;
    public static final Integer INSTAGRAM_JOBS_PER_DAY = 4;

    /** job -> [workflow, inputs JSON, calls Instagram?, what it does] */
    public static final Map<String, List<String>> JOBS = new Map<String, List<String>>{
        'research' => new List<String>{ 'research.yml', '{"light":"false"}', 'yes', 'full trend research: news, AniList, fan buzz and the competitor watchlist on Instagram' },
        'research_light' => new List<String>{ 'research.yml', '{"light":"true"}', 'no', 'trend research without Instagram (news, AniList, fan buzz)' },
        'metrics' => new List<String>{ 'metrics.yml', '{}', 'yes', 'fresh Instagram + YouTube numbers, scoreboard and mission progress' },
        'comments' => new List<String>{ 'comments.yml', '{"mode":"recent"}', 'yes', 'read and reply to new comments (Instagram + YouTube)' },
        'fact_topup' => new List<String>{ 'fact-topup.yml', '{}', 'no', 'more verified facts for the top shows (Wikipedia / fandom wikis)' },
        'knowledge_sync' => new List<String>{ 'knowledge.yml', '{}', 'no', 'upload new library notes and facts to Data 360 so search finds them' },
        'analyze_reel' => new List<String>{ 'analyze.yml', '{}', 'no', 'learn from a public Short / Reel (url): its pacing, cuts, text and audio' },
        'refresh_audio' => new List<String>{ 'audio.yml', '{}', 'no', 'add new music / sound effects to your shelf (detail: moods=phonk,emotional roles=whoosh search=lofi sad guitar)' },
        'episode_desk' => new List<String>{ 'episodes.yml', '{}', 'no', 'the episode desk now: what is airing, newest episode recaps (Wikipedia, fan wikis, web search), anime vs manga comparisons and loved-X bridges' }
    };

    public class Request {
        @InvocableVariable(label='Job' description='research, research_light, metrics, comments, fact_topup, knowledge_sync, analyze_reel, refresh_audio or episode_desk' required=true)
        public String job;
        @InvocableVariable(label='Reason' description='Why you want it now (shown to the owner)' required=true)
        public String reason;
        @InvocableVariable(label='URL' description='analyze_reel only: public instagram.com/reel, youtube.com/shorts or tiktok video link')
        public String url;
        @InvocableVariable(label='Agent' description='Who asked, e.g. Strategist')
        public String agent;
        @InvocableVariable(label='Detail' description='refresh_audio only: what you need, e.g. "moods=phonk,emotional roles=whoosh search=lofi sad guitar". Moods: battle, hype, mystery, emotional, playful, news, epic, phonk, trailer. Roles: whoosh, impact, boom, riser, drop, sparkle, glitch, ding. search= adds your own words for anything the shelf lacks.')
        public String detail;
    }
    public class Result {
        @InvocableVariable(label='Outcome' description='Started or why not')
        public String outcome;
    }

    @InvocableMethod(label='Run Job' description='Start a GitHub job yourself: research, research_light, metrics, comments, fact_topup, knowledge_sync, analyze_reel (learn from a public Short/Reel), or refresh_audio (new music / sound effects for your shelf). Instagram jobs are spaced out to avoid Meta burst limits.')
    public static List<Result> run(List<Request> requests) {
        Request q = requests[0];
        Result r = new Result();
        r.outcome = start(q.job, q.reason, q.url, q.agent, Datetime.now(), q.detail);
        return new List<Result>{ r };
    }

    public static String start(String jobName, String reason, String url, String agent, Datetime now) {
        return start(jobName, reason, url, agent, now, null);
    }

    public static String start(String jobName, String reason, String url, String agent, Datetime now, String detail) {
        String job = jobName == null ? '' : jobName.trim().toLowerCase().replace(' ', '_').replace('-', '_');
        if (!JOBS.containsKey(job)) {
            List<String> menu = new List<String>();
            for (String k : JOBS.keySet()) menu.add(k + ' (' + JOBS.get(k)[3] + ')');
            return 'Unknown job. Choose one of: ' + String.join(menu, '; ');
        }
        String who = String.isBlank(agent) ? 'Showrunner' : agent.trim().abbreviate(40);
        if (job == 'analyze_reel') {
            if (!ReferenceReels.validUrl(url)) return 'Not started: analyze_reel needs a public instagram.com/reel, youtube.com/shorts, youtu.be or tiktok video URL.';
            insert new Reference_Reel__c(Name = url.trim().abbreviate(80), URL__c = url.trim(), Status__c = 'Queued',
                Notes__c = ('Asked by ' + who + ': ' + (reason == null ? '' : reason)).abbreviate(255));  // the trigger dispatches analyze.yml
            log(job, who, reason);
            return 'Started: analyze_reel for ' + url.trim() + '. The Style Analyst records lessons when it finishes (about 10 min).';
        }
        if (JOBS.get(job)[2] == 'yes') {
            Set<String> igJobs = new Set<String>();
            for (String k : JOBS.keySet()) if (JOBS.get(k)[2] == 'yes') igJobs.add(PREFIX + k);
            List<Agent_Activity__c> recent = [SELECT CreatedDate, Action__c FROM Agent_Activity__c WHERE Action__c IN :igJobs
                                              AND CreatedDate > :now.addHours(-24) ORDER BY CreatedDate DESC LIMIT 10];
            if (!recent.isEmpty() && recent[0].CreatedDate > now.addMinutes(-INSTAGRAM_GAP_MINUTES)) {
                return 'Not started: ' + recent[0].Action__c.removeStart(PREFIX) + ' already called Instagram at '
                    + recent[0].CreatedDate.format('HH:mm', InstaAgentConfig.TIMEZONE_ID) + ' IST. Instagram jobs need ' + INSTAGRAM_GAP_MINUTES
                    + ' min between them (Meta restricts accounts after bursts of API calls). Use the data you have, or a non-Instagram job.';
            }
            if (recent.size() >= INSTAGRAM_JOBS_PER_DAY) {
                return 'Not started: ' + INSTAGRAM_JOBS_PER_DAY + ' agent-started Instagram jobs already ran in 24 h (burst guard). The scheduled runs keep the numbers fresh.';
            }
        }
        Map<String, String> inputs = (Map<String, String>) JSON.deserialize(JOBS.get(job)[1], Map<String, String>.class);
        if (String.isNotBlank(detail)) {
            inputs.put('detail', detail.trim().abbreviate(200));
            inputs.put('reason', (reason == null ? '' : reason).abbreviate(200));
        }
        System.enqueueJob(new ShowrunnerRunJob(JOBS.get(job)[0], inputs, job, who));
        log(job, who, reason);
        return 'Started: ' + job + ' (' + JOBS.get(job)[3] + '). Results land in Salesforce when GitHub finishes (usually 5-20 min); book a check-in if you want to look then.';
    }

    static void log(String job, String who, String reason) {
        insert new Agent_Activity__c(Name = (PREFIX + job).abbreviate(80), Agent__c = who, Action__c = PREFIX + job,
            Details__c = (reason == null ? '' : reason).abbreviate(5000), Severity__c = 'info', Needs_Owner__c = false);
    }

    private final String workflow;
    private final Map<String, String> inputs;
    private final String job;
    private final String who;

    public ShowrunnerRunJob(String workflow, Map<String, String> inputs, String job, String who) {
        this.workflow = workflow;
        this.inputs = inputs;
        this.job = job;
        this.who = who;
    }

    public void execute(QueueableContext context) {
        try {
            GitHubService.dispatchWorkflow(InstaAgentConfig.repository(), workflow, inputs);
        } catch (Exception e) {
            ShowrunnerSupport.log(who, 'Job failed to start', null, job + ': ' + e.getMessage(), false, 'warning');
        }
    }
}