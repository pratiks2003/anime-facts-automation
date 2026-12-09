/**
 * Decides which Reel slots are due and creates their Anime_Content__c records.
 * Idempotent: every slot has a stable External_Id__c (R-yyyyMMdd-AM/PM), so running
 * the planner twice never creates a second Reel for the same slot.
 */
public with sharing class ReelSlotPlanner {
    public static final String MORNING = 'Morning';
    public static final String MIDDAY = 'Midday';
    public static final String EVENING = 'Evening';
    public static final String NIGHT = 'Night';
    /** One image carousel a day (not a Reel); its time is the agents' playbook value slot_times.Carousel. */
    public static final String CAROUSEL = 'Carousel';
    public static final String CAROUSEL_DEFAULT_TIME = '21:00';
    public static final String CAROUSEL_DEFAULT_FORMAT = 'Hidden Details';
    /** Slot -> External Id suffix (R-yyyyMMdd-AM / -MD / -PM / -NT, carousel -CR). */
    public static final Map<String, String> SUFFIX = new Map<String, String>{ 'Morning' => 'AM', 'Midday' => 'MD', 'Evening' => 'PM', 'Night' => 'NT', 'Extra' => 'EX', 'Carousel' => 'CR' };

    public static final String EXTRA = 'Extra';

    /** Reel slot name -> HH:mm (IST): every Reel slot the agents scheduled (playbook slot_times, mirrored into settings;
     *  blank = off). The names are labels only - how many and when is the agents' call, within the posting ceiling. */
    public static Map<String, String> enabledSlots(InstaAgent_Settings__c settings) {
        Map<String, String> enabled = new Map<String, String>();
        Map<String, String> all = new Map<String, String>{ MORNING => settings.Morning_Slot_IST__c, MIDDAY => settings.Midday_Slot_IST__c,
            EVENING => settings.Evening_Slot_IST__c, NIGHT => settings.Night_Slot_IST__c, EXTRA => settings.Extra_Slot_IST__c };
        for (String name : all.keySet()) {
            String t = all.get(name) == null ? '' : all.get(name).trim();
            if (Pattern.matches('([01][0-9]|2[0-3]):[0-5][0-9]', t)) enabled.put(name, t);
        }
        return enabled;
    }

    /** Every scheduled post: the Reel slots plus the daily carousel (unless the agents switched it off). */
    public static Map<String, String> postingSlots(InstaAgent_Settings__c settings) {
        Map<String, String> all = enabledSlots(settings);
        String carouselAt = carouselTime();  // (Apex names ignore case: a local "carousel" would hide CAROUSEL)
        if (carouselAt != null) {
            all.put(CAROUSEL, carouselAt);
        }
        return all;
    }

    /** HH:mm of the daily carousel from the playbook (slot_times.Carousel), the default when unset, null when "off". */
    public static String carouselTime() {
        Object times = Playbook.getAll().get('slot_times');
        Object value = times instanceof Map<String, Object> ? ((Map<String, Object>) times).get(CAROUSEL) : null;
        if (value == null) {
            return CAROUSEL_DEFAULT_TIME;
        }
        String t = String.valueOf(value).trim();
        if (t.equalsIgnoreCase('off')) {
            return null;
        }
        return Pattern.matches('([01][0-9]|2[0-3]):[0-5][0-9]', t) ? t : CAROUSEL_DEFAULT_TIME;
    }
    /**
     * Dispatch this long before the slot so the Reel is rendered and posted on time.
     *
     * This is a WINDOW, not a lead: the scheduler ticks hourly, so a slot is picked up at the first tick inside the
     * window and the real runway is anywhere from 0 to LEAD_MINUTES. At 60 it was luck. On 8 Dec the Midday Reel was
     * created 20 minutes before its slot, used 50 of them on three fact-checker remakes, and the slot was lost.
     * At 135 the tick before the window always lands at least 75 minutes out - enough for three render attempts and a
     * rescue - whatever the slot time happens to be.
     */
    public static final Integer LEAD_MINUTES = 135;
    /** Missed slots younger than this are still produced (e.g. scheduler outage). */
    public static final Integer CATCH_UP_MINUTES = 180;

    public class Slot {
        public String name;
        public Datetime scheduledFor; // GMT instant
        public String externalId;
        public String dayOfWeek; // Mon..Sun in IST
        public Slot(String name, Datetime scheduledFor, String externalId, String dayOfWeek) {
            this.name = name;
            this.scheduledFor = scheduledFor;
            this.externalId = externalId;
            this.dayOfWeek = dayOfWeek;
        }
    }

    /** Slots (today and tomorrow, IST) whose time falls inside [now - catch-up, now + lead]. */
    public static List<Slot> dueSlots(Datetime now, InstaAgent_Settings__c settings) {
        List<Slot> due = new List<Slot>();
        Map<String, String> enabled = postingSlots(settings);
        Date todayIst = Date.valueOf(now.format('yyyy-MM-dd', InstaAgentConfig.TIMEZONE_ID));
        for (Date day : new List<Date>{ todayIst.addDays(-1), todayIst, todayIst.addDays(1) }) {
            for (String slotName : enabled.keySet()) {
                Datetime at = istToGmt(day, enabled.get(slotName));
                Long minutesUntil = (at.getTime() - now.getTime()) / 60000;
                if (minutesUntil <= LEAD_MINUTES && minutesUntil >= -CATCH_UP_MINUTES) {
                    String ext = 'R-' + at.format('yyyyMMdd', InstaAgentConfig.TIMEZONE_ID) + '-' + SUFFIX.get(slotName);
                    due.add(new Slot(slotName, at, ext, at.format('EEE', InstaAgentConfig.TIMEZONE_ID)));
                }
            }
        }
        return due;
    }

    /** Creates records for due slots that don't exist yet; returns the new records. */
    public static List<Anime_Content__c> planDue(Datetime now) {
        InstaAgent_Settings__c settings = InstaAgentConfig.get();
        List<Slot> slots = dueSlots(now, settings);
        if (slots.isEmpty()) {
            return new List<Anime_Content__c>();
        }
        Set<String> ids = new Set<String>();
        List<Datetime> times = new List<Datetime>();
        for (Slot s : slots) {
            ids.add(s.externalId);
            times.add(s.scheduledFor);
        }
        // A slot is taken either by the blank Reel we create for it (R-yyyyMMdd-AM) or by a Reel drawn
        // from the queue, which keeps its own id and is recognised by the slot and minute it now holds.
        Set<String> existing = new Set<String>();
        for (Anime_Content__c c : [SELECT External_Id__c, Slot__c, Scheduled_For__c FROM Anime_Content__c
                                   WHERE External_Id__c IN :ids OR Scheduled_For__c IN :times]) {
            existing.add(c.External_Id__c);
            if (c.Slot__c != null && c.Scheduled_For__c != null) {
                existing.add(taken(c.Slot__c, c.Scheduled_For__c));
            }
        }
        List<Anime_Content__c> created = new List<Anime_Content__c>();
        for (Slot s : slots) {
            if (existing.contains(s.externalId) || existing.contains(taken(s.name, s.scheduledFor))) {
                continue;
            }
            // The queue first: a Reel the team already made, with all the time in the world, beats one
            // rushed through this slot's window. Empty queue -> nothing changes, we make it from scratch.
            if (s.name != CAROUSEL) {
                Anime_Content__c banked = ReelQueue.reserve(s.name, s.scheduledFor);
                if (banked != null) {
                    existing.add(taken(s.name, s.scheduledFor));
                    continue;
                }
            }
            // A placeholder so the empty row has something in the field, never a suggestion. Until 8 Dec this came from
            // Format_Rotation__mdt - a weekly day|slot calendar the owner never asked for ("Monday morning is This
            // Week's Drops"), written in November and still quietly steering the team. What a slot becomes is decided
            // at plan time, by the Planner or the Strategist, from what is happening that day.
            String format = s.name == CAROUSEL ? CAROUSEL_DEFAULT_FORMAT : 'Fact';
            created.add(
                new Anime_Content__c(
                    Name = format + ' · ' + s.scheduledFor.format('d MMM', InstaAgentConfig.TIMEZONE_ID) + ' ' + s.name,
                    External_Id__c = s.externalId,
                    Format__c = format,
                    Slot__c = s.name,
                    Scheduled_For__c = s.scheduledFor,
                    Status__c = 'Queued',
                    Approval_Status__c = 'Pending',
                    Dry_Run__c = settings.Dry_Run__c
                )
            );
        }
        if (!created.isEmpty()) {
            // allOrNone=false: a concurrent run that already inserted a slot just loses the race.
            Database.insert(created, false);
        }
        List<Anime_Content__c> inserted = new List<Anime_Content__c>();
        for (Anime_Content__c c : created) {
            if (c.Id != null) {
                inserted.add(c);
            }
        }
        return inserted;
    }

    /** The key that says a slot is spoken for, whatever Reel ended up holding it. */
    static String taken(String slotName, Datetime at) {
        return slotName + '@' + at.getTime();
    }

    /** The GMT instant of HH:mm on `day` in India Standard Time. */
    public static Datetime istToGmt(Date day, String hhmm) {
        List<String> parts = InstaAgentConfig.validTime(hhmm).split(':');
        Datetime asIfGmt = Datetime.newInstanceGmt(day, Time.newInstance(Integer.valueOf(parts[0]), Integer.valueOf(parts[1]), 0, 0));
        Integer offsetMs = TimeZone.getTimeZone(InstaAgentConfig.TIMEZONE_ID).getOffset(asIfGmt);
        return Datetime.newInstance(asIfGmt.getTime() - offsetMs);
    }
}
