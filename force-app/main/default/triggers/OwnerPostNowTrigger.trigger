trigger OwnerPostNowTrigger on Owner_Post_Now__e(after insert) {
    for (Owner_Post_Now__e e : Trigger.new) {
        ReelQueue.serveOwnerPick(Datetime.now(), e.Reel_Id__c);
    }
}
