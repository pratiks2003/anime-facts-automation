import { LightningElement } from 'lwc';
import getComments from '@salesforce/apex/PublicAdminMirrorController.comments';
import { dayClock, errorText } from 'c/mcUtils';

const TONES = { Posted: 'pill good', Drafted: 'pill live', Skipped: 'pill', Failed: 'pill bad' };

export default class PmComments extends LightningElement {
    data;
    error;

    async connectedCallback() {
        try {
            this.data = await getComments({ bucket: Math.floor(Date.now() / 60000) });
        } catch (e) {
            this.error = errorText(e);
        }
    }

    get ready() { return !!this.data; }
    get statusCounts() {
        const m = (this.data && this.data.byStatus) || {};
        return Object.keys(m).map((k) => ({ key: 's' + k, label: k, n: m[k], cls: TONES[k] || 'pill' }));
    }
    get categoryCounts() {
        const m = (this.data && this.data.byCategory) || {};
        return Object.keys(m).map((k) => ({ key: 'c' + k, label: String(k).replace(/_/g, ' '), n: m[k] }));
    }
    get rows() {
        return ((this.data && this.data.rows) || []).map((c, i) => ({
            ...c, key: 'r' + i, when: dayClock(c.when), cls: TONES[c.status] || 'pill',
            category: c.category ? String(c.category).replace(/_/g, ' ') : 'uncategorised', reel: c.reel || ''
        }));
    }
    get hasRows() { return this.rows.length > 0; }
}
