/**
 * A Reel the owner removed from the bank stays removed.
 *
 * Owner, 10 Dec: a Remove button on the HQ page to empty a bank place taken by a bogus Reel. A Reel can be removed
 * while it is still rendering; when its GitHub job finishes, the pipeline writes Approval_Status__c = 'Pending' and
 * the Reel would walk back into the bank. Nothing outside this guard needs to know: once removed, always rejected.
 */
public with sharing class ReelGuard {
    public static void beforeUpdate(List<Anime_Content__c> records, Map<Id, Anime_Content__c> oldMap) {
        for (Anime_Content__c c : records) {
            Anime_Content__c old = oldMap.get(c.Id);
            if (old.Approval_Status__c == 'Rejected' && old.Hold_Reason__c == SenpaiControlRoom.REMOVED) {
                c.Approval_Status__c = 'Rejected';
                c.Hold_Reason__c = SenpaiControlRoom.REMOVED;
            }
        }
    }
}
