/**
 * POST /services/apexrest/insta/ops/notes-archived  {"through": "2026-12-10T08:00:00.000+0000"}
 * Called by the GitHub knowledge job after it has pushed the agents' notes to the repo
 * (knowledge/libraries/<Library>/notes.jsonl). From then on DataRetention may delete notes created up to that time:
 * the libraries are rebuilt from the repo copy, so nothing the agents learned is lost when the org lets it go.
 */
@RestResource(urlMapping='/insta/ops/notes-archived')
global without sharing class NotesArchivedResource {
    @HttpPost
    global static String archived() {
        Map<String, Object> body = (Map<String, Object>) JSON.deserializeUntyped(RestContext.request.requestBody.toString());
        return mark(String.valueOf(body.get('through')));
    }

    public static String mark(String through) {
        if (String.isBlank(through)) return 'nothing archived';
        Datetime t = (Datetime) JSON.deserialize('"' + through.trim() + '"', Datetime.class);
        if (t > Datetime.now().addMinutes(5)) return 'refused: a time in the future';
        InstaAgent_Settings__c s = InstaAgent_Settings__c.getOrgDefaults();
        if (s.Notes_Archived_Through__c != null && s.Notes_Archived_Through__c >= t) return 'already archived through ' + s.Notes_Archived_Through__c;
        s.Notes_Archived_Through__c = t;
        upsert s;
        return 'archived through ' + t;
    }
}
