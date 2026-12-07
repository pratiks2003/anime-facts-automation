import { LightningElement } from 'lwc';
import getGrowth from '@salesforce/apex/PublicAdminMirrorController.growth';
import { ago, errorText, indexBar, parseJson } from 'c/mcUtils';

const VIEWS = [
    { id: 'mission', label: 'Mission' },
    { id: 'score', label: 'Scoreboard' },
    { id: 'strategy', label: 'Strategy' },
    { id: 'requests', label: 'Agent requests' },
    { id: 'trends', label: 'Trends' }
];
const GROUPS = [
    { key: 'by_show', title: 'Shows' },
    { key: 'by_format', title: 'Formats' },
    { key: 'by_slot', title: 'Posting slots' },
    { key: 'by_effect', title: 'Edit effects' },
    { key: 'by_audio', title: 'Audio' },
    { key: 'by_style', title: 'Style' },
    { key: 'by_planner', title: 'Who planned it' }
];

function fmt(n) {
    if (n === null || n === undefined || n === '') return '-';
    const v = Number(n);
    if (Number.isNaN(v)) return String(n);
    if (v >= 1000000) return `${(v / 1000000).toFixed(v >= 10000000 ? 0 : 1)}M`;
    if (v >= 10000) return `${Math.round(v / 1000)}k`;
    return v.toLocaleString('en-IN');
}

export default class PmGrowth extends LightningElement {
    data;
    error;
    view = 'mission';
    open = {};

    connectedCallback() {
        this.load();
    }
    async load() {
        try {
            this.data = await getGrowth({ bucket: Math.floor(Date.now() / 60000) });
            this.error = undefined;
        } catch (e) {
            this.error = errorText(e);
        }
    }

    get ready() { return !!this.data; }
    get views() { return VIEWS.map((v) => ({ ...v, cls: v.id === this.view ? 'chip on' : 'chip' })); }
    pick(event) { this.view = event.currentTarget.dataset.id; }
    get isScore() { return this.view === 'score'; }
    // ---- Mission: where the channel stands (pipeline.mission -> ShowrunnerMissionProgress.summary)
    // ---- the agents' journal + their self-booked check-ins (ShowrunnerJournal / ShowrunnerCheckIn)
    get journalRows() {
        return ((this.data && this.data.journal) || []).map((j, i) => ({
            key: `j${i}`, kind: j.kind || 'thought', who: j.agent || 'Agent', when: j.at ? ago(j.at) : '',
            entry: (j.reel ? `${j.reel}: ` : '') + (j.entry || '')
        }));
    }
    get hasJournal() { return this.journalRows.length > 0; }
    get checkinRows() {
        return ((this.data && this.data.checkins) || []).map((c, i) => ({
            key: `c${i}`, agent: c.agent || 'Agent', reason: c.reason || '',
            when: c.due ? new Date(c.due).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) + ' IST' : ''
        }));
    }
    get hasCheckins() { return this.checkinRows.length > 0; }
    get isMission() { return this.view === 'mission'; }
    get mission() { return (this.data && this.data.mission) || {}; }
    get hasMission() { return !!this.mission.hasData; }
    get missionUpdated() { return this.mission.updatedAt ? `Updated ${ago(this.mission.updatedAt)}` : ''; }
    get milestones() {
        return (this.mission.milestones || []).map((m, i) => ({
            key: `m${i}`, label: m.label, pct: m.pct || 0,
            text: `${fmt(m.current)} / ${fmt(m.target)}`,
            barStyle: `width:${Math.max(1, m.pct || 0)}%`
        }));
    }
    get statRows() {
        const m = this.mission;
        return [
            { key: 'f', label: 'Instagram followers', value: fmt(m.igFollowers) },
            { key: 'v', label: 'YouTube Shorts', value: fmt(m.ytVideos) },
            { key: 'e', label: 'YouTube engaged views (90 days)', value: fmt(m.ytEngagedViews90d) }
        ];
    }
    get weekRows() {
        const w = this.mission.igWeek || {};
        return ['views', 'reach', 'shares', 'saves', 'comments'].filter((k) => w[k]).map((k) => {
            const c = w[k].change_pct;
            return { key: k, label: k, last: fmt(w[k].last_7_days), prev: fmt(w[k].previous_7_days),
                change: c === null || c === undefined ? '' : `${c > 0 ? '+' : ''}${c}%`,
                cls: c === null || c === undefined ? 'pill' : c >= 0 ? 'pill good' : 'pill warn' };
        });
    }
    get hasWeek() { return this.weekRows.length > 0; }
    get scheduleRows() {
        return (this.mission.schedule || []).slice().sort((a, b) => (a.at > b.at ? 1 : -1))
            .map((s) => ({ key: s.name, name: s.name === 'Carousel' ? 'Carousel (images)' : `${s.name} Reel`, at: s.at }));
    }

    get isStrategy() { return this.view === 'strategy'; }
    get isRequests() { return this.view === 'requests'; }
    get isTrends() { return this.view === 'trends'; }

    get sb() { return (this.data && this.data.scoreboard) || {}; }
    get freshness() {
        const h = this.sb.metrics_freshness_hours;
        if (h === null || h === undefined) return 'No metrics yet';
        return `Views updated ${h} h ago`;
    }
    get freshCls() {
        const h = this.sb.metrics_freshness_hours;
        return h === null || h === undefined ? 'pill' : h <= 8 ? 'pill good' : 'pill warn';
    }
    get scored() { return this.sb.scored_reels || 0; }
    get tooYoung() { return (this.sb.too_young_to_judge || []).join(', '); }
    get groups() {
        return GROUPS.map((g) => {
            const rows = (this.sb[g.key] || []).map((r, i) => {
                const bar = indexBar(r.avg_index);
                const status = r.status && r.status !== 'open' ? r.status : null;
                return {
                    key: g.key + i, name: r.name, n: r.n, avg: r.avg_index, wins: r.wins || 0, losses: r.losses || 0,
                    barCls: bar.cls, barStyle: bar.width, status,
                    statusCls: status && status.startsWith('DROPPED') ? 'pill bad' : 'pill good',
                    facts: r.verified_facts !== undefined ? `${r.verified_facts} facts` : null
                };
            });
            return { ...g, rows, has: rows.length > 0 };
        }).filter((g) => g.has);
    }
    get hasGroups() { return this.groups.length > 0; }
    get inventory() {
        return (this.sb.fact_inventory || []).map((f, i) => ({
            key: 'f' + i, show: f.show, facts: f.verified_facts, recent: f.reels_last_3_days, risk: f.risk,
            cls: f.risk === 'ok' ? 'pill good' : String(f.risk).startsWith('THIN') ? 'pill bad' : 'pill warn',
            riskLabel: f.risk === 'ok' ? 'ok' : String(f.risk).split(':')[0]
        }));
    }
    get hasInventory() { return this.inventory.length > 0; }

    get playbook() {
        return ((this.data && this.data.playbook) || []).map((p) => ({ ...p, label: String(p.key).replace(/_/g, ' '), pretty: pretty(p.value) }));
    }
    get hours() {
        const d = this.data && this.data.data && this.data.data.audience_online_hours;
        const by = d && d.followers_online_by_hour;
        if (!by) return null;
        const vals = Array.from({ length: 24 }, (_, h) => Number(by[String(h)] || 0));
        const max = Math.max(1, ...vals);
        return vals.map((v, h) => ({ key: 'h' + h, h, style: `height:${Math.max(4, Math.round((v / max) * 100))}%`, label: h % 6 === 0 ? String(h) : '' }));
    }
    get hasHours() { return !!this.hours; }
    get trendingAudio() {
        const t = this.data && this.data.data && this.data.data.trending_audio;
        return t ? `${t.tracks_available || 0} licensed trending tracks · updated ${ago(t.fetched_at)}` : 'Trending audio list arrives with the next morning sync.';
    }
    get changes() {
        return ((this.data && this.data.changes) || []).map((c, i) => ({
            ...c, key: 'c' + i, when: ago(c.when), label: String(c.setting || '').replace(/_/g, ' '),
            cls: c.status === 'Kept' ? 'pill good' : c.status === 'Rolled back' ? 'pill bad' : 'pill live',
            fromP: pretty(c.from), toP: pretty(c.to),
            result: c.result !== null && c.result !== undefined ? `${c.baseline !== null && c.baseline !== undefined ? c.baseline : '–'}× → ${c.result}× over ${c.reelsSince || 0} Reels` : `baseline ${c.baseline !== null && c.baseline !== undefined ? c.baseline : '–'}× · measuring`
        }));
    }
    get hasChanges() { return this.changes.length > 0; }
    get review() { return this.data && this.data.dailyReview; }
    get reviewWhen() { return this.review ? ago(this.review.when) : ''; }

    get requests() {
        return ((this.data && this.data.requests) || []).map((r, i) => ({
            ...r, key: 'r' + i, when: ago(r.when), cls: r.type === 'Feature request' ? 'pill accent' : 'pill live',
            short: String(r.detail || '').slice(0, 400)
        }));
    }
    get hasRequests() { return this.requests.length > 0; }

    get trends() {
        return ((this.data && this.data.trends) || []).map((t, i) => {
            const heat = Math.max(0, Math.min(10, Number(t.heat) || 0));
            return { key: 't' + i, topic: t.topic, anime: t.anime, heat, style: `width:${heat * 10}%` };
        });
    }
    get hasTrends() { return this.trends.length > 0; }
    get trendsWhen() { return this.data && this.data.trendsAt ? 'updated ' + ago(this.data.trendsAt) : ''; }
}

function pretty(v) {
    const p = parseJson(v);
    if (p === null || p === undefined) return v === undefined || v === null ? '–' : String(v);
    if (Array.isArray(p)) return p.length ? p.join(', ') : '(none)';
    if (typeof p === 'object') {
        const keys = Object.keys(p);
        return keys.length ? keys.map((k) => `${k}: ${typeof p[k] === 'object' ? JSON.stringify(p[k]) : p[k]}`).join(' · ') : '(default)';
    }
    return String(p);
}
