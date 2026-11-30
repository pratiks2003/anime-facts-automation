import { LightningElement } from 'lwc';
import getPosts from '@salesforce/apex/PublicAdminMirrorController.posts';
import { dayClock, errorText, num } from 'c/mcUtils';

export default class PmPosts extends LightningElement {
    posts = [];
    loading = true;
    error;

    async connectedCallback() {
        try {
            this.posts = await getPosts({ bucket: Math.floor(Date.now() / 60000) });
        } catch (e) {
            this.error = errorText(e);
        } finally {
            this.loading = false;
        }
    }

    get items() {
        return (this.posts || []).map((p, i) => ({
            ...p,
            key: 'p' + i,
            when: dayClock(p.publishedAt),
            metrics: [
                { key: 'v', label: 'views', value: num(p.views) },
                { key: 'r', label: 'reach', value: num(p.reach) },
                { key: 'l', label: 'likes', value: num(p.likes) },
                { key: 'c', label: 'comments', value: num(p.comments) },
                { key: 's', label: 'shares', value: num(p.shares) },
                { key: 'sv', label: 'saves', value: num(p.saves) },
                { key: 'w', label: 'avg watch', value: p.watchSeconds ? p.watchSeconds + 's' : '–' }
            ],
            updated: p.metricsAt ? 'Metrics ' + dayClock(p.metricsAt) : 'Metrics pending'
        }));
    }

    get hasItems() {
        return this.items.length > 0;
    }
}
