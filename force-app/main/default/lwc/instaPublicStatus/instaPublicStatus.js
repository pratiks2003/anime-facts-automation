import { LightningElement } from 'lwc';
import ownerStatus from '@salesforce/apex/PublicSiteController.ownerStatus';
import { compactNumber, errorMessage, formatIst, relativeTime } from 'c/instaUtils';

const TONE = { good: 'badge badge_good', bad: 'badge badge_bad', warn: 'badge badge_warn', info: 'badge badge_info', muted: 'badge badge_muted' };
const VERDICT = { Winner: 'badge badge_good', Loser: 'badge badge_bad', Average: 'badge badge_info' };

function num(v) {
    return v === null || v === undefined ? '—' : compactNumber(v);
}

function ago(value) {
    return value ? relativeTime(value) : 'never';
}

export default class InstaPublicStatus extends LightningElement {
    data;
    error;
    loading = true;
    now = Date.now();
    timer;

    connectedCallback() {
        this.load();
        // eslint-disable-next-line @lwc/lwc/no-async-operation
        this.timer = setInterval(() => {
            this.now = Date.now();
        }, 30000);
    }

    disconnectedCallback() {
        clearInterval(this.timer);
    }

    async load() {
        this.loading = true;
        this.error = undefined;
        try {
            // the minute number keeps any cached copy at most a minute old
            this.data = await ownerStatus({ bucket: Math.floor(Date.now() / 60000) });
            this.now = Date.now();
        } catch (e) {
            this.error = errorMessage(e);
        }
        this.loading = false;
    }

    handleRefresh() {
        this.load();
    }

    get ready() {
        return !!this.data;
    }

    get today() {
        return (this.data && this.data.today) || {};
    }

    get updated() {
        return this.data ? formatIst(this.data.generatedAt, false) : '';
    }

    get nextLine() {
        const t = this.today;
        if (!t.nextSlotAt) {
            return 'No slot scheduled';
        }
        const mins = Math.max(0, Math.round((new Date(t.nextSlotAt).getTime() - this.now) / 60000));
        const h = Math.floor(mins / 60);
        const m = mins % 60;
        return `${t.nextSlot} in ${h ? h + ' h ' : ''}${m} min (${formatIst(t.nextSlotAt, false)})`;
    }

    get slots() {
        return (this.today.slots || []).map((s) => ({
            ...s,
            key: s.name,
            cls: TONE[s.tone] || TONE.muted,
            what: [s.show, s.format].filter(Boolean).join(' · '),
            postedLine: s.postedAt ? 'Posted ' + formatIst(s.postedAt, false) : null
        }));
    }

    get recent() {
        return ((this.data && this.data.recent) || []).map((r, i) => ({
            ...r,
            key: 'r' + i,
            title: [r.show, r.format].filter(Boolean).join(' · ') || 'Post',
            when: formatIst(r.postedAt) + (r.slot ? ' · ' + r.slot : ''),
            stats: `${num(r.views)} views · ${num(r.shares)} shares · ${num(r.saves)} saves`,
            verdictCls: VERDICT[r.verdict] || 'badge badge_muted',
            verdictText: r.verdict ? r.verdict + (r.index !== null && r.index !== undefined ? ' ' + Number(r.index).toFixed(2) : '') : 'Not scored yet'
        }));
    }

    get hasRecent() {
        return this.recent.length > 0;
    }

    get decisions() {
        const d = (this.data && this.data.decisions) || {};
        return (d.items || []).map((a, i) => ({
            ...a,
            key: 'd' + i,
            head: [a.agent, a.action].filter(Boolean).join(' · '),
            meta: [a.reel, ago(a.at)].filter(Boolean).join(' · ')
        }));
    }

    get hasDecisions() {
        return this.decisions.length > 0;
    }

    get needsOwnerLine() {
        const n = ((this.data && this.data.decisions) || {}).needsOwner;
        if (!n) {
            return null;
        }
        return n === 1 ? '1 item needs the owner (open the admin site)' : `${n} items need the owner (open the admin site)`;
    }

    get health() {
        const h = (this.data && this.data.health) || {};
        const rows = [];
        const add = (label, value, tone) => rows.push({ key: label, label, value, cls: TONE[tone] || TONE.muted });
        if (h.automationOn !== undefined) {
            add('Autopilot', h.automationOn ? 'On' : 'Off', h.automationOn ? 'good' : 'bad');
            add('Mode', h.dryRun ? 'Test (dry run)' : 'Live', h.dryRun ? 'warn' : 'good');
            add('Posts last 24 h', `${h.posts24h} of ${h.maxPerDay}`, h.posts24h >= h.maxPerDay ? 'warn' : 'good');
            add('Posting limit', h.postLimitOn ? `On · ${h.minGapMinutes} min gap` : 'Off', h.postLimitOn ? 'good' : 'bad');
            add('Failed jobs 24 h', String(h.failedJobs24h), h.failedJobs24h ? 'bad' : 'good');
            const age = h.metricsUpdatedAt ? (Date.now() - new Date(h.metricsUpdatedAt).getTime()) / 3600000 : null;
            add('Views data', ago(h.metricsUpdatedAt), age === null || age > 26 ? 'warn' : 'good');
            const j = h.activeJob;
            add('GitHub now', j ? `${j.type || 'Job'}: ${j.stage || j.status} (${ago(j.since)})` : 'Idle', j ? 'info' : 'muted');
        }
        return rows;
    }

    get board() {
        const b = (this.data && this.data.scoreboard) || {};
        const fmt = (list) =>
            (list || []).map((g) => ({
                key: g.name,
                name: g.name,
                value: Number(g.avgIndex).toFixed(2),
                n: `${g.n} scored`,
                cls: g.avgIndex >= 1.25 ? 'badge badge_good' : g.avgIndex <= 0.75 ? 'badge badge_bad' : 'badge badge_info'
            }));
        return { scored: b.scored || 0, bySlot: fmt(b.bySlot), byFormat: fmt(b.byFormat) };
    }

    get hasBoard() {
        return this.board.scored > 0;
    }
}
