/**
 * POST /services/apexrest/insta/studio/edit  {"task": "direct" | "scene" | "revise", ...}
 * The Edit Director agent (prompt template Insta_Edit_Director, Claude Sonnet 5.5) designs the Reel's edit:
 *   direct -> JSON: which scenes are built as animated scenes, Senpai's faces word by word, his corner per scene;
 *   scene  -> one scene written as a small web page with the house kit (between <scene> and </scene>);
 *   revise -> the same scene fixed after the picture checker looked at its frames.
 * The reply is relayed as text: an HTML scene inside JSON is where models slip, so the pipeline parses it
 * (video/edit_director.py). Owner, 11 Dec 2026: the agents do the smart work, the pipeline the manual work.
 */
@RestResource(urlMapping='/insta/studio/edit')
global with sharing class EditStudioResource {
    public static final String TEMPLATE = 'Insta_Edit_Director';
    private static final Set<String> TASKS = new Set<String>{ 'direct', 'scene', 'revise' };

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
            if (String.isBlank(task) || !TASKS.contains(task)) {
                res.statusCode = 400;
                res.responseBody = Blob.valueOf('{"error":"task must be direct, scene or revise"}');
                return;
            }
            String text = PromptRunner.run(TEMPLATE, JSON.serialize(request));
            res.statusCode = 200;
            res.responseBody = Blob.valueOf(JSON.serialize(new Map<String, Object>{ 'task' => task, 'text' => text }));
        } catch (Exception e) {
            res.statusCode = 500;
            res.responseBody = Blob.valueOf(JSON.serialize(new Map<String, Object>{ 'error' => e.getTypeName() + ': ' + e.getMessage() }));
        }
    }
}
