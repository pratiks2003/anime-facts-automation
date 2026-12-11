/**
 * Starts the episode desk (episodes.yml) every few hours from the hourly ReelScheduler tick.
 *
 * 11 Dec 2026: the desk's GitHub cron ("23 star/3") never fired once - every run so far was started by hand or inside a
 * Reel job - so shows were only searched when someone happened to run it, and 27 of 40 airing shows had no told
 * episode. Like research and comments, anything that must run on time is started from Salesforce.
 * The desk calls AniList, Wikipedia, Fandom and the free recap search engines only (never Instagram); its own daily
 * search cap (pipeline/episodes.py SEARCHES_PER_DAY) bounds what each run spends.
 */
public with sharing class EpisodeDeskDispatch implements Queueable, Database.AllowsCallouts {
    public static final String WORKFLOW = 'episodes.yml';
    public static final String ACTION = 'Episode desk started';
    public static final Integer EVERY_MINUTES = 170;  // the hourly tick lands ~every 3 h

    /** Called by the hourly ReelScheduler tick. Returns true when a desk run was queued. */
    public static Boolean maybe(Datetime now) {
        if ([SELECT COUNT() FROM Agent_Activity__c WHERE Action__c = :ACTION AND CreatedDate > :now.addMinutes(-EVERY_MINUTES)] > 0) {
            return false;
        }
        System.enqueueJob(new EpisodeDeskDispatch());
        return true;
    }

    public void execute(QueueableContext context) {
        String outcome;
        try {
            GitHubService.dispatchWorkflow(InstaAgentConfig.repository(), WORKFLOW, new Map<String, String>());
            outcome = 'Episode desk started: the season list, newest episode recaps, anime vs manga comparisons and bridges.';
        } catch (Exception e) {
            outcome = 'Could not start the episode desk: ' + e.getMessage();
        }
        ShowrunnerSupport.log('Ops', ACTION, null, outcome, false, 'info');
    }
}
