import { LightningElement } from 'lwc';
import getQueue from '@salesforce/apex/PublicAdminMirrorController.queue';
import { dayClock, errorText, statusClass } from 'c/mcUtils';

const FILTERS = ['All', 'Rendered', 'Generating', 'Published', 'Failed', 'Queued'];

export default class PmQueue extends LightningElement {
    filter = 'All';
    reels = [];
    openId;
    loading = true;
    error;

    connectedCallback() {
        this.load();
    }

    async load() {
        this.loading = true;
        try {
            this.reels = await getQueue({ status: this.filter === 'All' ? null : this.filter, bucket: Math.floor(Date.now() / 60000) });
            this.error = undefined;
        } catch (e) {
            this.error = errorText(e);
        } finally {
            this.loading = false;
        }
    }

    get filters() {
        return FILTERS.map((f) => ({ value: f, cls: f === this.filter ? 'chip on' : 'chip' }));
    }

    handleFilter(event) {
        this.filter = event.currentTarget.dataset.value;
        this.openId = undefined;
        this.load();
    }

    toggle(event) {
        const id = event.currentTarget.dataset.id;
        this.openId = this.openId === id ? undefined : id;
    }

    get cards() {
        return (this.reels || []).map((r) => ({
            ...r,
            statusCls: statusClass(r.status),
            when: dayClock(r.scheduledFor || r.createdDate),
            hasScore: r.qualityScore !== null && r.qualityScore !== undefined,
            scoreCls: r.qualityScore >= 8.5 ? 'pill good' : r.qualityScore >= 7 ? 'pill warn' : 'pill bad',
            held: r.status === 'Rendered' && r.approval === 'Pending',
            captionPreview: r.caption ? r.caption.split('\n')[0] : r.topic || '',
            captionText: r.caption || '(no caption yet)',
            brief: briefText(r.productionBrief),
            open: this.openId === r.id
        }));
    }

    get hasCards() {
        return this.cards.length > 0;
    }
}

function briefText(json) {
    if (!json) return '';
    try {
        const b = JSON.parse(json);
        return [b.voice && `voice ${b.voice}`, b.speed && `${b.speed}x`, b.music_mood && `${b.music_mood} music`, b.music_energy && `${b.music_energy} energy`, b.sfx && `${b.sfx} sfx`]
            .filter(Boolean)
            .join(' · ');
    } catch (e) {
        return '';
    }
}
