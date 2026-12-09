/**
 * Retired 9 Dec 2026: every Reel comes from the bank, so there is no slot to start over. The live agent no longer has
 * this action; the class stays only because old, inactive agent versions still reference it and Salesforce refuses
 * to delete a class they use.
 */
public with sharing class ShowrunnerStartSlotOver {
    public class Request {
        @InvocableVariable(label='Reel ID' description='External id of the Reel' required=true)
        public String reelId;
        @InvocableVariable(label='Reason' description='Why' required=true)
        public String reason;
    }
    public class Result {
        @InvocableVariable(label='Outcome' description='What happened')
        public String outcome;
    }
    @InvocableMethod(label='Start Slot Over' description='Retired: the bank replaces slot restarts.')
    public static List<Result> run(List<Request> requests) {
        Result r = new Result();
        r.outcome = 'Retired: slots no longer have their own Reels - every post comes from the bank, which refills itself. '
            + 'Approve this Reel if it is good enough, or let it go.';
        return new List<Result>{ r };
    }
}
