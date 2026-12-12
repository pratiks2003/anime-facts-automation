/**
 * Showrunner action: where the channel stands on the mission - YouTube channel + analytics (subscribers, Shorts views
 * and retention per Short), Instagram followers, Instagram views / reach / shares per day, and the daily history
 * (written by GitHub pipeline.mission into Agent_Playbook__c "mission_progress"), plus the current posting schedule.
 * Measurements only: what to do about them is the agents' call.
 */
public with sharing class ShowrunnerMissionProgress {
    public class Request {
        @InvocableVariable(label='Part' description='Optional: youtube, instagram, instagram_daily or history. Empty = everything.')
        public String part;
    }
    public class Result {
        @InvocableVariable(label='Progress' description='Mission progress as JSON')
        public String progressJson;
    }

    @InvocableMethod(label='Get Mission Progress' description='Where the channel stands: YouTube subscribers, Shorts views (90 / 365 days), retention per Short, Instagram followers, daily views / reach / shares, history, and the posting schedule.')
    public static List<Result> run(List<Request> requests) {
        Request q = requests == null || requests.isEmpty() || requests[0] == null ? new Request() : requests[0];
        Result r = new Result();
        r.progressJson = JSON.serialize(progress(q.part));
        return new List<Result>{ r };
    }

    public static Map<String, Object> progress(String part) {
        Map<String, Object> out = new Map<String, Object>();
        List<Agent_Playbook__c> rows = [SELECT Value__c, LastModifiedDate FROM Agent_Playbook__c WHERE Key__c = 'mission_progress' LIMIT 1];
        Object stored = rows.isEmpty() ? null : ShowrunnerSupport.parse(rows[0].Value__c);
        Map<String, Object> m = stored instanceof Map<String, Object> ? (Map<String, Object>) stored : new Map<String, Object>();
        if (String.isNotBlank(part) && m.containsKey(part.trim())) {
            out.put(part.trim(), m.get(part.trim()));
        } else {
            out.putAll(m);
        }
        if (m.isEmpty()) {
            out.put('note', 'No measurements yet: GitHub writes them on every metrics run.');
        }
        out.put('instagram_week_over_week', weekOverWeek(m.get('instagram_daily')));
        out.put('schedule_ist', ReelSlotPlanner.postingSlots(InstaAgentConfig.get()));
        out.put('posting_ceiling', Playbook.maxPerDay() + ' posts a day (owner\'s limit), at least ' + Playbook.POST_GAP_MINUTES + ' min apart');
        return out;
    }

    /** YouTube Partner Program first stage (support.google.com/youtube/answer/13429240, checked 7 Dec 2026) - shown to the owner
     *  as a milestone; the agents read the same facts in their instructions. Not a rule for anything. */
    public static final Integer YPP_SUBSCRIBERS = 500;
    public static final Long YPP_SHORTS_VIEWS_90D = 3000000;

    /** Small, display-ready view of the stored progress (admin site + public mirror; no SOQL here). */
    public static Map<String, Object> summary(String storedJson, Map<String, String> schedule) {
        Object stored = String.isBlank(storedJson) ? null : ShowrunnerSupport.parse(storedJson);
        Map<String, Object> m = stored instanceof Map<String, Object> ? (Map<String, Object>) stored : new Map<String, Object>();
        Map<String, Object> yt = m.get('youtube') instanceof Map<String, Object> ? (Map<String, Object>) m.get('youtube') : new Map<String, Object>();
        Map<String, Object> channel = yt.get('channel') instanceof Map<String, Object> ? (Map<String, Object>) yt.get('channel') : new Map<String, Object>();
        Map<String, Object> d90 = yt.get('last_90_days') instanceof Map<String, Object> ? (Map<String, Object>) yt.get('last_90_days') : new Map<String, Object>();
        Map<String, Object> shorts = d90.get('shorts') instanceof Map<String, Object> ? (Map<String, Object>) d90.get('shorts') : new Map<String, Object>();
        Map<String, Object> ig = m.get('instagram') instanceof Map<String, Object> ? (Map<String, Object>) m.get('instagram') : new Map<String, Object>();
        Decimal subs = num(channel.get('subscriberCount'));
        Decimal views90 = num(shorts.get('views'));
        List<Map<String, Object>> milestones = new List<Map<String, Object>>{
            milestone('YouTube subscribers', subs, YPP_SUBSCRIBERS),
            milestone('YouTube Shorts views (90 days)', views90, YPP_SHORTS_VIEWS_90D) };
        List<Map<String, Object>> slots = new List<Map<String, Object>>();
        List<String> names = new List<String>(schedule == null ? new Set<String>() : schedule.keySet());
        for (String name : names) slots.add(new Map<String, Object>{ 'name' => name, 'at' => schedule.get(name) });
        return new Map<String, Object>{ 'updatedAt' => m.get('updated_at'), 'milestones' => milestones,
            'ytSubscribers' => subs, 'ytShortsViews90d' => views90, 'ytEngagedViews90d' => num(shorts.get('engagedViews')),
            'ytVideos' => num(channel.get('videoCount')), 'igFollowers' => num(ig.get('followers_count')),
            'igWeek' => weekOverWeek(m.get('instagram_daily')), 'schedule' => slots, 'hasData' => !m.isEmpty() };
    }

    static Map<String, Object> milestone(String label, Decimal current, Decimal target) {
        Decimal pct = current == null ? 0 : Math.min(100, (current * 100 / target).setScale(1));
        return new Map<String, Object>{ 'label' => label, 'current' => current, 'target' => target, 'pct' => pct };
    }

    static Decimal num(Object v) {
        try {
            return v == null ? null : Decimal.valueOf(String.valueOf(v));
        } catch (Exception e) {
            return null;
        }
    }

    /** Instagram views / reach / shares of the last 7 publish days vs the 7 before (null when there is no data). */
    @TestVisible
    static Map<String, Object> weekOverWeek(Object daily) {
        if (!(daily instanceof List<Object>)) return null;
        List<Object> days = (List<Object>) daily;
        Map<String, Object> out = new Map<String, Object>();
        for (String k : new List<String>{ 'views', 'reach', 'shares', 'saves', 'comments' }) {
            Decimal last = 0, prev = 0;
            for (Integer i = 0; i < days.size(); i++) {
                Map<String, Object> d = (Map<String, Object>) days[i];
                Decimal v = d.get(k) == null ? 0 : Decimal.valueOf(String.valueOf(d.get(k)));
                Integer fromEnd = days.size() - 1 - i;
                if (fromEnd < 7) last += v; else if (fromEnd < 14) prev += v;
            }
            out.put(k, new Map<String, Object>{ 'last_7_days' => last, 'previous_7_days' => prev,
                'change_pct' => prev == 0 ? null : ((last - prev) * 100 / prev).setScale(0) });
        }
        return out;
    }
}