trigger AnimeContentGuard on Anime_Content__c(before update) {
    ReelGuard.beforeUpdate(Trigger.new, Trigger.oldMap);
}
