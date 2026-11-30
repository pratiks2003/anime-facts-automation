import { LightningElement } from 'lwc';
import getIdeas from '@salesforce/apex/PublicAdminMirrorController.ideas';
import { dayClock, errorText } from 'c/mcUtils';

export default class PmIdeas extends LightningElement {
    data;
    error;

    async connectedCallback() {
        try {
            this.data = await getIdeas({ bucket: Math.floor(Date.now() / 60000) });
        } catch (e) {
            this.error = errorText(e);
        }
    }

    get ready() { return !!this.data; }
    get review() { return this.data && this.data.review; }
    get lessons() {
        const t = this.review && this.review.lessons;
        return t ? t.split('\n').filter((l) => l.trim()).map((text, i) => ({ key: 'l' + i, text })) : [];
    }
    get hasLessons() { return this.lessons.length > 0; }
    get ideas() {
        return ((this.data && this.data.ideas) || []).map((i, n) => ({
            ...i, key: 'i' + n,
            meta: [i.anime, i.format, i.source, `${i.votes || 0} votes`, dayClock(i.createdDate)].filter(Boolean).join(' · '),
            cls: i.status === 'Suggested' ? 'pill warn' : 'pill good'
        }));
    }
    get hasIdeas() { return this.ideas.length > 0; }
}
