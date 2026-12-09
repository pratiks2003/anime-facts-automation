/**
 * Runs Prompt Builder templates (Einstein, GPT-4.1 via the Trust Layer) that take one
 * JSON "request" input and reply with JSON. Tests inject canned replies via `mock`.
 */
public with sharing class PromptRunner {
    @TestVisible
    private static Map<String, List<String>> mock;
    /** Test only: every request JSON sent, keyed by template, so a test can assert what an agent was actually told. */
    @TestVisible
    private static Map<String, List<String>> sent = new Map<String, List<String>>();
    public static Integer calls = 0;

    public class PromptException extends Exception {
    }

    /** How many times one agent is asked again when its reply is not valid JSON. */
    public static final Integer JSON_TRIES = 3;

    public static Map<String, Object> runJson(String templateName, Map<String, Object> request) {
        // An LLM drops a quote or a colon now and then. Asking once and giving up cost us the whole agent team:
        // on 9 Dec the Script Writer returned malformed JSON, ScriptStudio threw, and the pipeline fell back to a
        // single-pass writer - no Creative Director score, no brief check, no Visual Director shot list, so the
        // Reel was assembled from fetched pictures and nobody was told. Two of five runs that day lost the team
        // this way. A bad reply is a reason to ask again, not to run the channel without its agents.
        String requestJson = JSON.serialize(request);
        PromptException last;
        for (Integer attempt = 0; attempt < JSON_TRIES; attempt++) {
            String text = run(templateName, requestJson);
            try {
                return parseJson(text, templateName);
            } catch (PromptException e) {
                last = e;
                System.debug(LoggingLevel.WARN, templateName + ': unusable reply on try ' + (attempt + 1)
                    + ' of ' + JSON_TRIES + ' - ' + e.getMessage());
            }
        }
        throw last;
    }

    public static String run(String templateName, String requestJson) {
        String category = AiBudget.categoryOf(templateName);
        AiBudget.check(category);  // comments have a daily cap; Reels are never blocked
        try {
            String text = generate(templateName, requestJson);
            AiBudget.note(category);
            return text;
        } catch (AiBudget.ExhaustedException e) {
            throw e;
        } catch (Exception e) {
            AiBudget.fail(category, e.getMessage());
            throw e;
        }
    }

    private static String generate(String templateName, String requestJson) {
        calls++;
        if (Test.isRunningTest()) {
            if (!sent.containsKey(templateName)) {
                sent.put(templateName, new List<String>());
            }
            sent.get(templateName).add(requestJson);
            if (mock == null || !mock.containsKey(templateName) || mock.get(templateName).isEmpty()) {
                throw new PromptException('No mock reply for ' + templateName);
            }
            return mock.get(templateName).remove(0);
        }
        return firstText(templateName, ConnectApi.EinsteinLLM.generateMessagesForPromptTemplate(templateName, buildInput(requestJson)));
    }

    @TestVisible
    private static ConnectApi.EinsteinPromptTemplateGenerationsInput buildInput(String requestJson) {
        ConnectApi.EinsteinPromptTemplateGenerationsInput input = new ConnectApi.EinsteinPromptTemplateGenerationsInput();
        ConnectApi.WrappedValue value = new ConnectApi.WrappedValue();
        value.value = requestJson;
        input.inputParams = new Map<String, ConnectApi.WrappedValue>{ 'Input:request' => value };
        input.additionalConfig = new ConnectApi.EinsteinLlmAdditionalConfigInput();
        input.additionalConfig.applicationName = 'PromptBuilderPreview';
        input.isPreview = false;
        return input;
    }

    @TestVisible
    private static String firstText(String templateName, ConnectApi.EinsteinPromptTemplateGenerationsRepresentation out) {
        if (out == null || out.generations == null || out.generations.isEmpty()) {
            throw new PromptException(templateName + ' returned no generation');
        }
        return out.generations[0].text;
    }

    /** Tolerates ```json fences and prose around the JSON object. */
    public static Map<String, Object> parseJson(String text, String source) {
        if (String.isBlank(text)) {
            throw new PromptException(source + ': empty reply');
        }
        Integer startIdx = text.indexOf('{');
        Integer endIdx = text.lastIndexOf('}');
        if (startIdx < 0 || endIdx <= startIdx) {
            throw new PromptException(source + ': reply had no JSON object');
        }
        try {
            return (Map<String, Object>) JSON.deserializeUntyped(text.substring(startIdx, endIdx + 1));
        } catch (Exception e) {
            throw new PromptException(source + ': invalid JSON (' + e.getMessage() + ')');
        }
    }
}
