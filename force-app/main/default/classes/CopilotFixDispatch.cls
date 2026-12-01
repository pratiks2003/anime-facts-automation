/**
 * Agents fix code without the owner or Claude: a new improvement request starts copilot-fix.yml, where GitHub Copilot
 * (the owner's Copilot plan) changes the Python code, our tests run, and the pull request merges itself when safe.
 * Capped per day because the free Copilot allowance is small.
 */
public with sharing class CopilotFixDispatch implements Queueable, Database.AllowsCallouts {
    public static final String WORKFLOW = 'copilot-fix.yml';
    public static final Integer MAX_PER_DAY = 2;

    private final Id activityId;
    private final String title;
    private final String details;

    public CopilotFixDispatch(Id activityId, String title, String details) {
        this.activityId = activityId;
        this.title = title;
        this.details = details;
    }

    /** Returns true when a Copilot fix was queued for this request. */
    public static Boolean maybe(Id activityId, String title, String details) {
        if ([SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = 'Copilot fix started' AND CreatedDate = LAST_N_DAYS:1] >= MAX_PER_DAY) {
            return false;
        }
        System.enqueueJob(new CopilotFixDispatch(activityId, title, details));
        return true;
    }

    public void execute(QueueableContext context) {
        String outcome;
        try {
            GitHubService.dispatchWorkflow(InstaAgentConfig.repository(), WORKFLOW, new Map<String, String>{
                'title' => title.abbreviate(80), 'details' => details.abbreviate(4000), 'activity_id' => String.valueOf(activityId) });
            outcome = 'GitHub Copilot is working on "' + title + '". The pull request merges itself when our tests pass.';
        } catch (Exception e) {
            outcome = 'Could not start the Copilot fix for "' + title + '": ' + e.getMessage();
        }
        ShowrunnerSupport.log('Ops', 'Copilot fix started', null, outcome, false, 'info');
    }
}
