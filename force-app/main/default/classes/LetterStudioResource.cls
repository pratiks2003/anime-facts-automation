/**
 * POST /services/apexrest/insta/studio/letter  {"task": "write" | "revise" | "review" | "songs" | "research", ...}
 * The agents of the Unsent channel (letters anime characters never sent):
 *   write, revise -> Insta_Letter_Writer: the whole letter Reel as JSON (form, lines, voice, pictures wanted, songs, caption);
 *   review        -> Insta_Letter_Critic: a second agent checks the story facts and the craft, scores it, writes notes;
 *   songs         -> Insta_Song_Scout: from web pages the pipeline found, the songs edits use right now.
 * The reply is relayed as text; the pipeline parses and checks it (pipeline/letter_reel.py).
 */
@RestResource(urlMapping='/insta/studio/letter')
global with sharing class LetterStudioResource {
    public static final Map<String, String> TEMPLATES = new Map<String, String>{
        'write' => 'Insta_Letter_Writer', 'revise' => 'Insta_Letter_Writer',
        'review' => 'Insta_Letter_Critic', 'songs' => 'Insta_Song_Scout',
        'research' => 'Insta_Character_Researcher'   // who the two characters really are (owner, 12 Dec)
    };

    @HttpPost
    global static void run() {
        try {
            runInner();
        } finally {
            AiBudget.flush();
        }
    }

    private static void runInner() {
        RestResponse res = RestContext.response;
        res.addHeader('Content-Type', 'application/json');
        try {
            Map<String, Object> request = (Map<String, Object>) JSON.deserializeUntyped(RestContext.request.requestBody.toString());
            String task = (String) request.get('task');
            if (String.isBlank(task) || !TEMPLATES.containsKey(task)) {
                res.statusCode = 400;
                res.responseBody = Blob.valueOf('{"error":"task must be write, revise, review, songs or research"}');
                return;
            }
            String text = PromptRunner.run(TEMPLATES.get(task), JSON.serialize(request));
            res.statusCode = 200;
            res.responseBody = Blob.valueOf(JSON.serialize(new Map<String, Object>{ 'task' => task, 'text' => text }));
        } catch (Exception e) {
            res.statusCode = 500;
            res.responseBody = Blob.valueOf(JSON.serialize(new Map<String, Object>{ 'error' => e.getTypeName() + ': ' + e.getMessage() }));
        }
    }
}
