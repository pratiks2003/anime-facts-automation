/**
 * Rescues a slot Reel the moment it dies, out of the trigger's own transaction.
 *
 * The hourly scheduler is the backstop, not the response: on 8 Dec the Midday Reel was skipped at 14:00 for a 13:30 slot
 * and the hourly net would not have acted until 15:10. A slot that close cannot wait an hour for a heartbeat.
 */
public class ReelRescueQueueable implements Queueable {
    public class RescueException extends Exception {}

    /** Set by the test that proves a broken rescue never takes down the update that fired it. */
    @TestVisible
    static Boolean failOnPurpose = false;

    final Set<Id> ids;

    public ReelRescueQueueable(Set<Id> ids) {
        this.ids = ids;
    }

    public void execute(QueueableContext context) {
        try {
            if (failOnPurpose) {
                throw new RescueException('forced failure');
            }
            ReelRescue.rescueNow(ids, Datetime.now());
        } catch (Exception e) {
            ShowrunnerSupport.log('Ops', 'Rescue error', null, 'Immediate rescue failed (' + e.getMessage()
                + '). The hourly scheduler will try again.', false, 'warning');
        }
    }
}
