import { LightningElement } from 'lwc';
import getHealth from '@salesforce/apex/PublicAdminMirrorController.health';
import { errorText } from 'c/mcUtils';

const TOOLS = [
    { id: 'settings', label: 'Settings', sub: 'Automation, slots, posting limits', icon: '⚙️' },
    { id: 'queue', label: 'Reel queue', sub: 'Every Reel and its job', icon: '🎞️' },
    { id: 'published', label: 'Published posts', sub: 'Instagram posts and metrics', icon: '📤' },
    { id: 'comments', label: 'Comments', sub: 'Replies the Community Manager wrote', icon: '💬' },
    { id: 'ideas', label: 'Ideas & insights', sub: 'Fan ideas, performance reviews', icon: '💡' },
    { id: 'learn', label: 'Learn & trends', sub: 'Reference Reels, styles, research', icon: '🧪' },
    { id: 'classic', label: 'Classic dashboard', sub: 'The old overview page', icon: '🗂️' }
];

export default class PmMore extends LightningElement {
    tool;
    health;
    healthError;

    connectedCallback() {
        this.loadHealth();
    }

    async loadHealth() {
        try {
            this.health = await getHealth({ bucket: Math.floor(Date.now() / 60000) });
            this.healthError = undefined;
        } catch (e) {
            this.healthError = errorText(e);
        }
    }

    // ------------------------------------------------------------ health
    get checks() {
        const r = (this.health && this.health.report) || {};
        const p = (this.health && this.health.posting) || {};
        const qa = r.quality_checker_last_2_days || {};
        const item = (key, label, value, ok) => ({ key, label, value, cls: ok === null ? 'hdot' : ok ? 'hdot ok' : 'hdot bad' });
        const h = (v) => (v === null || v === undefined ? 'never' : v + ' h ago');
        return [
            item('m', 'Instagram metrics', h(r.metrics_hours_old), r.metrics_hours_old === null || r.metrics_hours_old === undefined ? null : r.metrics_hours_old <= 8),
            item('t', 'Trend research', h(r.trends_hours_old), r.trends_hours_old === null || r.trends_hours_old === undefined ? null : r.trends_hours_old <= 8),
            item('f', 'Failed jobs (24 h)', dash(r.failed_jobs_24h), (r.failed_jobs_24h || 0) === 0),
            item('k', 'Verified facts', dash(r.verified_facts), (r.verified_facts || 0) > 50),
            item('p', 'Posts (24 h)', `${dash(p.posts_last_24h !== undefined ? p.posts_last_24h : r.posts_24h)} / ${dash(p.max_per_day)}`, null),
            item('l', 'Posting limit', p.enabled ? `on · ${p.min_gap_minutes} min gap` : 'off', !!p.enabled),
            item('q', 'Quality checker (2 days)', `${qa.checked || 0} checked · ${qa.not_checked || 0} not`, (qa.not_checked || 0) === 0),
            item('u', 'Reels without an agent plan (7 d)', dash(r.reels_without_agent_plan_7d), (r.reels_without_agent_plan_7d || 0) === 0),
            ...this.aiRows(r.ai_usage_today || {}),
            ...this.storageRows(r.data_storage || {})
        ];
    }

    storageRows(st) {
        if (st.max_mb === undefined) return [];
        const pct = Number(st.percent || 0);
        return [{ key: 'st1', label: 'Salesforce data storage', value: `${st.used_mb} / ${st.max_mb} MB (${pct}%)`,
                  cls: pct >= 80 ? 'hdot bad' : 'hdot ok' }];
    }

    aiRows(ai) {
        const n = (c) => (ai[c] && ai[c].calls) || 0;
        const fails = ['reels', 'comments', 'agents'].reduce((t, c) => t + ((ai[c] && ai[c].failures) || 0), 0);
        const budget = ai.comment_budget || 60;
        return [
            { key: 'ai1', label: 'AI calls today (Reels + agents)', value: `${n('reels')} + ${n('agents')}`, cls: 'hdot ok' },
            { key: 'ai2', label: 'AI calls today (comment replies)', value: `${n('comments')} / ${budget}`,
              cls: n('comments') >= budget * 0.8 ? 'hdot bad' : 'hdot ok' },
            { key: 'ai3', label: 'AI calls refused / failed today', value: String(fails), cls: fails ? 'hdot bad' : 'hdot ok' }
        ];
    }

    // ------------------------------------------------------------ tools
    get tools() { return TOOLS; }
    get inTool() { return !!this.tool; }
    get toolTitle() { const t = TOOLS.find((x) => x.id === this.tool); return t ? t.label : ''; }
    get isSettings() { return this.tool === 'settings'; }
    get isQueue() { return this.tool === 'queue'; }
    get isPublished() { return this.tool === 'published'; }
    get isComments() { return this.tool === 'comments'; }
    get isIdeas() { return this.tool === 'ideas'; }
    get isLearn() { return this.tool === 'learn'; }
    get isClassic() { return this.tool === 'classic'; }

    openTool(event) {
        this.tool = event.currentTarget.dataset.id;
        if (window.scrollTo) window.scrollTo({ top: 0 });
    }
    back() { this.tool = undefined; }
}

function dash(v) {
    return v === null || v === undefined ? '–' : String(v);
}
