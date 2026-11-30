import { LightningElement } from 'lwc';
import getResearch from '@salesforce/apex/PublicAdminMirrorController.research';
import { dayClock, errorText } from 'c/mcUtils';

const TONES = { Done: 'pill good', Active: 'pill good', Failed: 'pill bad', Retired: 'pill bad' };

function lines(text, prefix) {
    return (text ? String(text).split('\n') : []).filter((l) => l.trim()).map((t, i) => ({ key: prefix + i, text: t }));
}
function list(value, prefix) {
    return (Array.isArray(value) ? value : []).map((t, i) => ({ key: prefix + i, text: typeof t === 'object' ? JSON.stringify(t) : String(t) }));
}

export default class PmLearn extends LightningElement {
    data;
    error;

    async connectedCallback() {
        try {
            this.data = await getResearch({ bucket: Math.floor(Date.now() / 60000) });
        } catch (e) {
            this.error = errorText(e);
        }
    }

    get ready() { return !!this.data; }
    get brief() { return this.data && this.data.brief; }
    get signals() { return list(this.brief && this.brief.styleSignals, 's'); }
    get hasSignals() { return this.signals.length > 0; }
    get gaps() { return list(this.brief && this.brief.gaps, 'g'); }
    get hasGaps() { return this.gaps.length > 0; }
    get references() {
        return ((this.data && this.data.references) || []).map((r, i) => {
            const lessonList = lines(r.lessons, 'l' + i + '-');
            return { ...r, key: 'r' + i, when: dayClock(r.when), cls: TONES[r.status] || 'pill warn', lessonList, hasLessons: lessonList.length > 0 };
        });
    }
    get hasReferences() { return this.references.length > 0; }
    get styles() {
        return ((this.data && this.data.styles) || []).map((s, i) => ({
            ...s, key: 's' + i, cls: TONES[s.status] || 'pill warn',
            stats: [s.origin, `${s.reels || 0} Reels`, `${s.avgViews === null || s.avgViews === undefined ? '-' : s.avgViews} avg views`,
                `${s.avgWatch === null || s.avgWatch === undefined ? '-' : s.avgWatch + 's'} avg watch`,
                s.score === null || s.score === undefined ? 'not scored yet' : `${s.score}x channel avg`].filter(Boolean).join(' · ')
        }));
    }
}
