import { LightningElement } from 'lwc';
import getSettings from '@salesforce/apex/PublicAdminMirrorController.settings';
import { errorText } from 'c/mcUtils';

const TOGGLES = [
    { key: 'automationEnabled', label: 'Automation', help: 'Generate and post Reels on schedule.' },
    { key: 'twoReelsPerDay', label: '2 Reels per day', help: 'Adds the Evening slot.' },
    { key: 'threeReelsPerDay', label: '3 Reels per day', help: 'Adds the Midday slot.' },
    { key: 'autoApprove', label: 'Auto-approve', help: 'Publish as soon as a Reel passes the checks.' },
    { key: 'autoReply', label: 'Auto-reply comments', help: 'The Community Manager answers comments.' },
    { key: 'trialReels', label: 'Trial Reels', help: 'Reels scoring 7-8 go to non-followers first.' },
    { key: 'postLimitEnabled', label: 'Post limit', help: 'Max posts per 24 h + minimum gap.' },
    { key: 'dryRun', label: 'Dry run', help: 'Render everything but never post.' }
];

export default class PmSettings extends LightningElement {
    values;
    error;

    async connectedCallback() {
        try {
            this.values = await getSettings({ bucket: Math.floor(Date.now() / 60000) });
        } catch (e) {
            this.error = errorText(e);
        }
    }

    get ready() { return !!this.values; }
    get toggles() {
        return TOGGLES.map((t) => {
            const on = !!this.values[t.key];
            const good = t.key === 'dryRun' ? !on : on;
            return { ...t, state: on ? 'On' : 'Off', cls: good ? 'pill good' : 'pill' };
        });
    }
    get times() {
        const v = this.values;
        return [
            { key: 'n', label: 'Night (US/UK/DE/AU)', value: v.nightSlot || 'off' },
            { key: 'm', label: 'Morning', value: v.morningSlot || '–' },
            { key: 'd', label: 'Midday', value: v.threeReelsPerDay ? v.middaySlot || '13:30' : 'off' },
            { key: 'e', label: 'Evening', value: v.twoReelsPerDay ? v.eveningSlot || '–' : 'off' },
            { key: 'c', label: 'Image carousel', value: v.carouselSlot || 'off' }
        ];
    }
    get usedLabel() { return `${this.values.postsLast24h || 0} of ${this.values.dailyPostLimit || 6}`; }
    get usedCls() { return (this.values.postsLast24h || 0) >= (this.values.dailyPostLimit || 6) ? 'pill warn' : 'pill good'; }
    get watchlist() { return (this.values.watchlist || '(empty)').split(',').map((x) => x.trim()).filter(Boolean).join(', '); }
}
