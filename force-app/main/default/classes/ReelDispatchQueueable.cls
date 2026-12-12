/**
 * Starts GitHub workflows for Reels (async, because callouts can't run in triggers or
 * after uncommitted DML). Callouts happen first; all DML is done afterwards.
 */
public with sharing class ReelDispatchQueueable implements Queueable, Database.AllowsCallouts {
    public static final String GENERATE = 'Generate';
    /**
     * How many times one Reel may be built before we stop. Not a content rule and not the agents' to set:
     * a runaway guard, like the posting limit. On 9 Dec Q-20261209-162519 reached GEN-10 because the
     * Showrunner remade it on every hold while the Editor-in-Chief independently started the slot over -
     * three restarts inside one minute, 10 of 24 runs that day failing. Both were doing their job; nobody
     * was counting. Every Reel that scored 8 or 9 did it in one to four builds, so nothing good is lost.
     */
    public static final Integer MAX_BUILDS = 5;
    public static final String PUBLISH = 'Publish';
    public static final Map<String, String> WORKFLOWS = new Map<String, String>{ PUBLISH => 'publish.yml' };

    private final List<Id> contentIds;
    private final String jobType;

    public ReelDispatchQueueable(List<Id> contentIds, String jobType) {
        this.contentIds = contentIds;
        this.jobType = jobType;
    }

    public void execute(QueueableContext context) {
        run(contentIds, jobType);
    }

    public static void run(List<Id> contentIds, String jobType) {
        InstaAgent_Settings__c settings = InstaAgentConfig.get();
        String workflow = jobType == GENERATE ? settings.Generate_Workflow__c : WORKFLOWS.get(jobType);
        List<Anime_Content__c> contents = [
            SELECT Id, External_Id__c, Format__c, Slot__c, Topic__c, Anime__r.Name, Scheduled_For__c, Dry_Run__c, Attempts__c,
                   Status__c, Approval_Status__c, Hold_Reason__c, Error_Message__c
            FROM Anime_Content__c
            WHERE Id IN :contentIds
        ];
        List<Video_Job__c> jobs = new List<Video_Job__c>();
        List<Anime_Content__c> spent = new List<Anime_Content__c>();
        for (Anime_Content__c c : contents) {
            if (jobType == PUBLISH
                && (settings.Automation_Enabled__c != true
                    || c.Status__c != 'Rendered'
                    || c.Approval_Status__c != 'Approved'
                    || String.isNotBlank(c.Hold_Reason__c))) {
                ShowrunnerSupport.log('Ops', 'Publish blocked', c.External_Id__c,
                    'Publish workflow blocked: Reel is not currently approved and ready.', false, 'warning');
                continue;
            }
            Integer attempt = (c.Attempts__c == null ? 0 : c.Attempts__c.intValue()) + 1;
            if (jobType == GENERATE && attempt > MAX_BUILDS) {
                // Every GENERATE in the org comes through here, so this is the one place a cap cannot be
                // walked around by a caller that does not know about it.
                //
                // The cap stops more BUILDING. It does not judge what is already built, and on 9 Dec the first
                // version of it did: Q-20261209-192705 was sitting at edit 8 / quality 7.5 - the best Reel of
                // the day - when a sixth build was asked for, and the cap threw it away with "without a Reel
                // worth posting". An 8 is worth posting. Whether a finished Reel is good enough is the Editor's
                // call, never a constant in this class, so a Reel that has already rendered is kept exactly as
                // it is and only held from the pool; the hold is what brings the Editor to it.
                if (c.Status__c == 'Rendered') {
                    c.Hold_Reason__c = 'Out of builds: made ' + MAX_BUILDS + ' times, so no more remakes. The Reel '
                        + 'from the best build is kept as it is - decide whether to post it or plan a different topic.';
                } else {
                    c.Status__c = 'Failed';
                    c.Error_Message__c = 'Built ' + MAX_BUILDS + ' times without finishing a Reel; stopping.';
                    c.Hold_Reason__c = 'Out of builds: this Reel was made ' + MAX_BUILDS + ' times and never '
                        + 'finished. Remaking it again will not help - plan a different topic, or fix what the '
                        + 'Editor keeps objecting to.';
                    if (c.Slot__c == ReelQueue.SLOT) {
                        c.Approval_Status__c = 'Rejected';  // a banked Reel has no deadline, so nothing else frees it
                    }
                }
                spent.add(c);
                continue;
            }
            String correlation = c.External_Id__c + '-' + jobType.left(3).toUpperCase() + '-' + attempt + '-' + String.valueOf(Datetime.now().getTime()).right(5);
            Video_Job__c job = new Video_Job__c(
                Content__c = c.Id,
                Job_Type__c = jobType,
                Correlation_Id__c = correlation,
                Dispatched_At__c = Datetime.now()
            );
            Map<String, String> inputs = new Map<String, String>{
                'content_id' => c.External_Id__c,
                'job_id' => correlation,
                'dry_run' => String.valueOf(c.Dry_Run__c)
            };
            if (jobType == GENERATE) {
                inputs.put('format', c.Format__c);
                inputs.put('slot', c.Slot__c == null ? 'Manual' : c.Slot__c);
                inputs.put('anime', c.Anime__r == null ? '' : c.Anime__r.Name);
                inputs.put('topic', c.Topic__c == null ? '' : c.Topic__c);
                // automation off (owner paused posting): every Reel, remakes included, renders and waits Pending
                Boolean test = c.External_Id__c != null && c.External_Id__c.startsWith('TEST-');  // HQ test Reels never post
                inputs.put('auto_approve', String.valueOf(!test && settings.Auto_Approve__c == true && settings.Automation_Enabled__c == true));
            }
            try {
                GitHubService.dispatchWorkflow(settings.GitHub_Repository__c, workflow, inputs);
                job.Status__c = 'Dispatched';
                c.Status__c = jobType == GENERATE ? 'Generating' : 'Publishing';
                c.Error_Message__c = null;
            } catch (Exception e) {
                job.Status__c = 'Failed';
                job.Error_Message__c = e.getMessage();
                job.Completed_At__c = Datetime.now();
                c.Status__c = 'Failed';
                c.Error_Message__c = e.getMessage();
            }
            c.Attempts__c = attempt;
            jobs.add(job);
        }
        insert jobs;
        update contents;
        for (Anime_Content__c c : spent) {
            ShowrunnerSupport.log('Ops', 'Out of builds', c.External_Id__c, c.Hold_Reason__c, true, 'warning');
        }
    }
}
