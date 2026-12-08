/**
 * Showrunner action: close a craft problem a viewer reported, once it is actually fixed.
 *
 * Craft problems come from real viewers (CommunityResource.logCraftProblems) and show up in get_audience_voice. Without
 * a way to close them they pile up and stop meaning anything, so the team resolves each one and says what was done -
 * which is also what the journal and Senpai_Learnings get to keep.
 */
public with sharing class ShowrunnerResolveCraftProblem {
    public class Request {
        @InvocableVariable(label='Area' required=true description='Which craft problem: voice, on_screen_text, quiz, facts, pacing, cover, audio, captions or other (as shown in get_audience_voice)')
        public String area;
        @InvocableVariable(label='What we did' required=true description='What actually changed so this stops happening - not a plan, the thing that is now true')
        public String whatWeDid;
    }
    public class Result {
        @InvocableVariable(label='Outcome')
        public String outcome;
    }

    @InvocableMethod(label='Resolve Craft Problem' description='Marks a craft problem viewers reported as fixed, with what was done.')
    public static List<Result> run(List<Request> requests) {
        Request q = requests[0];
        Result r = new Result();
        String area = q.area == null ? '' : q.area.trim().toLowerCase();
        String did = q.whatWeDid == null ? '' : q.whatWeDid.trim();
        if (String.isBlank(area) || !CommunityResource.CRAFT_AREAS.contains(area)) {
            r.outcome = 'Refused: area must be one of ' + String.join(new List<String>(CommunityResource.CRAFT_AREAS), ', ') + '.';
            return new List<Result>{ r };
        }
        if (String.isBlank(did) || did.length() < 15) {
            r.outcome = 'Refused: say what actually changed, so nobody fixes this twice.';
            return new List<Result>{ r };
        }
        String prefix = area + ':';
        List<Agent_Activity__c> open = new List<Agent_Activity__c>();
        for (Agent_Activity__c a : [SELECT Id, Details__c FROM Agent_Activity__c WHERE Action__c = :CommunityResource.CRAFT_ACTION
                                    AND Resolved__c = false ORDER BY CreatedDate ASC LIMIT 50]) {
            if (a.Details__c != null && a.Details__c.startsWith(prefix)) {
                open.add(new Agent_Activity__c(Id = a.Id, Resolved__c = true));
            }
        }
        if (open.isEmpty()) {
            r.outcome = 'Nothing open for "' + area + '". Check get_audience_voice craft_problems for the ones that are.';
            return new List<Result>{ r };
        }
        update open;
        ShowrunnerSupport.log('Strategist', 'Craft problem fixed', null,
            area + ': ' + did.abbreviate(900) + '\nClosed ' + open.size() + ' open report(s) from viewers.', false, 'info');
        r.outcome = 'Resolved ' + open.size() + ' "' + area + '" problem(s). Write the lesson to Senpai_Learnings so it stays fixed.';
        return new List<Result>{ r };
    }
}