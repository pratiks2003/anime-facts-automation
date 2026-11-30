import { LightningElement } from 'lwc';
import getClassic from '@salesforce/apex/PublicAdminMirrorController.classic';
import { ago, dayClock, errorText, num, statusClass } from 'c/mcUtils';

const JOB_TONES = { Succeeded: 'pill good', Failed: 'pill bad', 'Timed Out': 'pill bad', Running: 'pill live', Dispatched: 'pill live' };

export default class PmClassic extends LightningElement {
    data;
    error;

    async connectedCallback() {
        try {
            this.data = await getClassic({ bucket: Math.floor(Date.now() / 60000) });
        } catch (e) {
            this.error = errorText(e);
        }
    }

    get ready() { return !!this.data; }
    get kpis() {
        const c = this.data.counts || {};
        const inFlight = (c.Queued || 0) + (c.Generating || 0) + (c.Publishing || 0);
        return [
            { key: 'pub', label: 'Published', value: c.Published || 0, cls: 'big good' },
            { key: 'flight', label: 'In progress', value: inFlight, cls: 'big live' },
            { key: 'review', label: 'Held for review', value: this.data.held || 0, cls: 'big warn' },
            { key: 'fail', label: 'Failed', value: c.Failed || 0, cls: 'big bad' },
            { key: 'views', label: 'Views (last 6 posts)', value: num(this.data.recentViews), cls: 'big' }
        ];
    }
    get upcoming() {
        return (this.data.upcoming || []).map((u, i) => ({
            key: 'u' + i, slot: u.slot, format: u.format || (u.slot === 'Carousel' ? 'Carousel' : 'Fact'), when: dayClock(u.at), relative: ago(u.at)
        }));
    }
    get jobs() {
        return (this.data.jobs || []).map((j, i) => ({
            ...j, key: 'j' + i, reel: j.reel || '—', when: dayClock(j.dispatchedAt), cls: JOB_TONES[j.status] || statusClass(j.status)
        }));
    }
    get hasJobs() { return this.jobs.length > 0; }
    get schedulerText() {
        const s = this.data.scheduler || {};
        if (s.unknown) return 'Scheduler status not available here.';
        if (!s.running) return 'Scheduler not running.';
        return `Scheduler heartbeat next at ${dayClock(s.nextRun)} IST (${ago(s.nextRun)}).`;
    }
}
