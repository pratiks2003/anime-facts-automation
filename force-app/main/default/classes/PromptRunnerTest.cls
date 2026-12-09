@IsTest
private class PromptRunnerTest {
    @IsTest
    static void parsesAndCounts() {
        Assert.areEqual(1, PromptRunner.parseJson('```json\n{"a":1}\n```', 't').get('a'));
        for (String bad : new List<String>{ '', 'no json here', '{not: valid' + '}' }) {
            try {
                PromptRunner.parseJson(bad, 't');
                Assert.fail('should throw for ' + bad);
            } catch (PromptRunner.PromptException e) {
                Assert.isTrue(e.getMessage().startsWith('t:'));
            }
        }
        PromptRunner.mock = new Map<String, List<String>>{ 'Insta_Script_Writer' => new List<String>{ 'ok {"x":2}' } };
        Assert.areEqual(2, PromptRunner.runJson('Insta_Script_Writer', new Map<String, Object>()).get('x'));
        try {
            PromptRunner.run('Insta_Script_Writer', '{}');  // no mock left -> failure is recorded
            Assert.fail('should throw');
        } catch (PromptRunner.PromptException e) {
            AiBudget.flush();
        }
        Assert.areEqual('{"q":1}', PromptRunner.buildInput('{"q":1}').inputParams.get('Input:request').value);
        try {
            PromptRunner.firstText('t', new ConnectApi.EinsteinPromptTemplateGenerationsRepresentation());
            Assert.fail('empty generation should throw');
        } catch (PromptRunner.PromptException e) {
            Assert.isTrue(e.getMessage().contains('no generation'));
        }
        ConnectApi.EinsteinPromptTemplateGenerationsRepresentation rep = new ConnectApi.EinsteinPromptTemplateGenerationsRepresentation();
        ConnectApi.EinsteinLLMGenerationItemOutput item = new ConnectApi.EinsteinLLMGenerationItemOutput();
        item.text = 'hi';
        rep.generations = new List<ConnectApi.EinsteinLLMGenerationItemOutput>{ item };
        Assert.areEqual('hi', PromptRunner.firstText('t', rep));
        AI_Usage__c u = [SELECT Calls__c, Failures__c FROM AI_Usage__c WHERE Category__c = 'reels'];
        Assert.areEqual(1, u.Calls__c);
        Assert.areEqual(1, u.Failures__c);
    }

    /**
     * An LLM drops a quote now and then. Asking once and giving up cost us the whole agent team: on 9 Dec the
     * Script Writer returned malformed JSON, ScriptStudio threw, and the Reel was written by the fallback writer
     * with no Director score, no brief check and no shot list. Two of five runs that day lost the team this way.
     */
    @IsTest
    static void aMalformedReplyIsAskedAgainRatherThanLosingTheAgent() {
        PromptRunner.mock = new Map<String, List<String>>{
            'Insta_Script_Writer' => new List<String>{
                '{"title": "Broken" "scenes": []}',          // missing comma: unusable
                '{"title":"Good","scenes":[{"role":"hook"}]}'
            }
        };

        Test.startTest();
        Map<String, Object> out = PromptRunner.runJson('Insta_Script_Writer', new Map<String, Object>{ 'a' => 1 });
        Test.stopTest();

        Assert.areEqual('Good', out.get('title'), 'the second ask should have been used');
    }

    @IsTest
    static void anAgentThatNeverReturnsJsonStillFails() {
        PromptRunner.mock = new Map<String, List<String>>{
            'Insta_Script_Writer' => new List<String>{ '{"a" 1}', '{"a" 2}', '{"a" 3}' }
        };

        Test.startTest();
        try {
            PromptRunner.runJson('Insta_Script_Writer', new Map<String, Object>{ 'a' => 1 });
            Assert.fail('should have given up after ' + PromptRunner.JSON_TRIES + ' tries');
        } catch (PromptRunner.PromptException e) {
            Assert.isTrue(e.getMessage().contains('invalid JSON'), e.getMessage());
        }
        Test.stopTest();
    }
}
