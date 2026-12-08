/**
 * Showrunner action: give up on a Reel and start its SLOT over - a new Reel for the same slot and time, planned from
 * scratch, with its own remake budget.
 *
 * Why this exists: the remake budget is a cost guard, not a verdict on the slot. Without this action an agent that had
 * spent its remakes on a Reel it must not approve (a wrong claim) had only one move left - skip the slot - which is the
 * opposite of the owner's rule that a failure never costs a post. The same reset already runs automatically as a late
 * safety net (ReelRescue); this is the agents' own hand on it, earlier and with a plan instead of a blind retry.
 *
 * Code refuses only what it can know is wrong (already published, a render in flight). Whether the slot is worth
 * starting over is the agent's call, so the outcome always says how many times it has been started over already.
 */
public with sharing class ShowrunnerStartSlotOver {
    public class Request {
        @InvocableVariable(label='Reel ID' description='External id of the Reel to give up on, e.g. R-20261208-MD' required=true)
        public String reelId;
        @InvocableVariable(label='Reason' description='Why this Reel cannot be saved, in one line (goes in the log and the journal)' required=true)
        public String reason;
    }
    public class Result {
        @InvocableVariable(label='Outcome' description='Whether the slot was started over, or why not')
        public String outcome;
    }

    @InvocableMethod(label='Start Slot Over' description='Gives up on a Reel and starts its slot over as a new Reel, planned from scratch.')
    public static List<Result> run(List<Request> requests) {
        Request q = requests[0];
        Result r = new Result();
        Anime_Content__c c = ShowrunnerSupport.reel(q.reelId);
        if (c.Status__c == 'Published' || c.Status__c == 'Publishing') {
            r.outcome = 'Refused: ' + q.reelId + ' is already ' + c.Status__c.toLowerCase() + '.';
            return new List<Result>{ r };
        }
        if (String.isBlank(c.Slot__c) || c.Slot__c == 'Manual') {
            r.outcome = 'Refused: ' + q.reelId + ' is not a scheduled slot, so there is no slot to start over.';
            return new List<Result>{ r };
        }
        if (String.isBlank(q.reason)) {
            r.outcome = 'Refused: say why this Reel cannot be saved.';
            return new List<Result>{ r };
        }
        if ([SELECT COUNT() FROM Video_Job__c WHERE Content__c = :c.Id AND Status__c IN ('Dispatched', 'Running')] > 0) {
            r.outcome = 'Refused: a job is still building ' + q.reelId + '. Wait for it to finish, then decide.';
            return new List<Result>{ r };
        }
        Integer before = [SELECT COUNT() FROM Agent_Activity__c WHERE Reel__c = :q.reelId AND Action__c = :ReelRescue.ACTION];

        update new Anime_Content__c(Id = c.Id, Status__c = 'Queued', Approval_Status__c = 'Pending', Hold_Reason__c = null,
            Error_Message__c = null, Showrunner_Directive__c = null, Topic__c = null, Remakes__c = 0);
        ShowrunnerSupport.log('Editor-in-Chief', ReelRescue.ACTION, q.reelId,
            'Started the ' + c.Slot__c + ' slot over: ' + q.reason.abbreviate(900)
            + (String.isBlank(c.Topic__c) ? '' : ' (dropping "' + c.Topic__c.abbreviate(120) + '")'), false, 'info');
        ReelRescue.closeOwnerItems(new Set<String>{ q.reelId });  // the slot is open again: stop asking the owner about it
        ShowrunnerEvents.planSlots(new List<Id>{ c.Id });

        r.outcome = 'The ' + c.Slot__c + ' slot is open again as ' + q.reelId + ' (nothing kept: no directive, no topic, '
            + 'remakes back to ' + ShowrunnerSupport.MAX_REMAKES + '). Plan it now - it is yours to decide what it becomes. '
            + 'This slot has been started over ' + (before + 1) + ' time(s) today.';
        return new List<Result>{ r };
    }
}