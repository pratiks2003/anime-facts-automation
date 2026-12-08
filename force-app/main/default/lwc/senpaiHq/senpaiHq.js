import { LightningElement } from 'lwc';
import dashboard from '@salesforce/apex/HqController.dashboard';

const SECTIONS = [
    { id: 'now', label: 'Now' }, { id: 'mission', label: 'Mission' }, { id: 'hours', label: 'Peak hours' }, { id: 'brain', label: 'Agents' },
    { id: 'posts', label: 'Posts' }, { id: 'works', label: 'What works' }, { id: 'trends', label: 'Trends' },
    { id: 'strategy', label: 'Strategy' }, { id: 'health', label: 'Health' }, { id: 'feed', label: 'Activity' }
];
const AGENT_COLORS = { planner: '#ff4d8d', strategist: '#a78bfa', editor: '#22d3ee', ops: '#fbbf24', insights: '#34d399', showrunner: '#e5e7eb' };
const TZ = 'Asia/Kolkata';
const WORKS = [{ id: 'by_show', label: 'Shows' }, { id: 'by_format', label: 'Formats' }, { id: 'by_slot', label: 'Slots' }, { id: 'by_effect', label: 'Effects' }];

function num(n) {
    if (n === null || n === undefined || n === '') return '–';
    const v = Number(n);
    if (Number.isNaN(v)) return String(n);
    if (Math.abs(v) >= 1e6) return (v / 1e6).toFixed(v >= 1e7 ? 0 : 1) + 'M';
    if (Math.abs(v) >= 1e4) return Math.round(v / 1e3) + 'k';
    if (Math.abs(v) >= 1e3) return (v / 1e3).toFixed(1) + 'k';
    return String(Math.round(v * 100) / 100);
}
function ago(iso) {
    if (!iso) return '';
    const s = (Date.now() - new Date(iso).getTime()) / 1000;
    if (s < 0) return 'in ' + until(iso);
    if (s < 90) return 'just now';
    if (s < 3600) return Math.round(s / 60) + ' min ago';
    if (s < 86400) return Math.round(s / 3600) + ' h ago';
    return Math.round(s / 86400) + ' d ago';
}
function until(iso) {
    const m = Math.max(0, Math.round((new Date(iso).getTime() - Date.now()) / 60000));
    return m < 60 ? m + ' min' : Math.floor(m / 60) + ' h ' + (m % 60) + ' min';
}
function ist(iso, withDay) {
    if (!iso) return '';
    const o = { timeZone: TZ, hour: '2-digit', minute: '2-digit', hour12: false };
    if (withDay) { o.day = 'numeric'; o.month = 'short'; }
    return new Date(iso).toLocaleString('en-IN', o);
}
function color(agent) { return AGENT_COLORS[String(agent || '').toLowerCase()] || '#9ca3af'; }
function verdictCls(v) {
    const k = String(v || '').toLowerCase();
    return 'badge ' + (k === 'winner' ? 'b-win' : k === 'loser' ? 'b-lose' : k.includes('young') ? 'b-young' : 'b-mid');
}

export default class SenpaiHq extends LightningElement {
    data;
    error;
    loading = true;
    works = 'by_show';
    hoursPlatform = 'instagram';
    reviewOpen = false;
    expanded = {};
    timer;
    tick = 0;

    connectedCallback() {
        this.load();
        this.timer = setInterval(() => { this.tick += 1; if (this.tick % 2 === 0) this.load(); }, 30000);
    }
    disconnectedCallback() { clearInterval(this.timer); }

    async load() {
        try {
            this.data = await dashboard({ bucket: Math.floor(Date.now() / 60000) });
            this.error = undefined;
        } catch (e) {
            this.error = (e && e.body && e.body.message) || 'Could not load the data.';
        }
        this.loading = false;
    }

    get ready() { return !!this.data; }
    get ov() { return (this.data && this.data.overview) || {}; }
    get gr() { return (this.data && this.data.growth) || {}; }
    get he() { return (this.data && this.data.health) || {}; }
    get auto() { return this.ov.autopilot || {}; }
    get kpis() { return this.ov.kpis || {}; }
    get report() { return this.he.report || {}; }
    get mission() { return this.gr.mission || {}; }
    get sections() { return SECTIONS; }
    get updated() { return this.data ? 'updated ' + ago(this.data.generatedAt) : 'loading…'; }

    jump(event) {
        const el = this.template.querySelector(`[data-sec="${event.currentTarget.dataset.id}"]`);
        if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    // ---------------------------------------------------------------- status + alerts
    get statusText() {
        if (!this.data) return '…';
        if (!this.auto.automationEnabled) return 'Autopilot OFF';
        return this.auto.dryRun ? 'Dry run' : 'Autopilot ON';
    }
    get statusCls() { return 'status ' + (this.auto.automationEnabled && !this.auto.dryRun ? 'on' : 'off'); }
    get alerts() {
        const out = [];
        (this.ov.inbox || []).forEach((i, n) => out.push({ key: 'i' + n, level: 'alert hot', title: i.title || i.action || 'Needs you', text: i.detail || i.details || '' }));
        const r = this.report;
        if (r.failed_jobs_24h > 0) out.push({ key: 'f', level: 'alert warn', title: `${r.failed_jobs_24h} failed job(s) in 24 h`, text: 'Ops handles retries; see Activity.' });
        if (r.metrics_hours_old > 8) out.push({ key: 'm', level: 'alert warn', title: 'Numbers are stale', text: `Last metrics read ${Math.round(r.metrics_hours_old)} h ago.` });
        if (this.data && !this.auto.automationEnabled) out.push({ key: 'a', level: 'alert hot', title: 'Autopilot is off', text: 'Nothing will be planned or posted.' });
        return out;
    }
    get hasAlerts() { return this.alerts.length > 0; }
    get prs() {
        const open = ((this.data && this.data.prs) || {}).open || [];
        return open.map(p => ({
            key: 'pr' + p.number,
            number: p.number,
            title: String(p.title || '').replace(/^Copilot fix:\s*/i, ''),
            url: p.url ? p.url + '/files' : '#',
            action: p.draft ? 'View draft' : 'Review & approve',
            meta: [p.salesforce ? 'Salesforce change: deploy after merging' : 'Code change',
                p.opened ? 'opened ' + ago(p.opened) : ''].filter(Boolean).join(' · ')
        }));
    }
    get hasPrs() { return this.prs.length > 0; }
    get prCount() { return this.prs.length === 1 ? '1 pull request' : this.prs.length + ' pull requests'; }

    // ---------------------------------------------------------------- now
    get nextLine() {
        if (!this.auto.nextSlotAt) return 'No slot planned';
        return `${this.auto.nextSlot} · ${ist(this.auto.nextSlotAt)} IST`;
    }
    get nextIn() { return this.auto.nextSlotAt ? 'in ' + until(this.auto.nextSlotAt) : ''; }
    get nowStats() {
        const k = this.kpis;
        return [
            { key: 'p', label: 'Posts in 24 h', value: `${num(k.posts24h)}/${num(k.maxPerDay)}` },
            { key: 'v', label: 'IG views 7 days', value: num(k.views7d) },
            { key: 'i', label: 'Avg index', value: num(k.avgIndex), hint: '1.0 = our normal' },
            { key: 'w', label: 'Winners / losers', value: `${num(k.winners)} / ${num(k.losers)}` }
        ];
    }
    get slots() {
        const next = this.auto.nextSlotAt;
        return (this.auto.schedule || []).slice().sort((a, b) => (a.at > b.at ? 1 : -1)).map((s, i) => ({
            key: 's' + i, name: s.name, time: s.time,
            cls: 'slot ' + (s.done ? 'done' : s.at === next ? 'next' : 'later'),
            state: s.done ? 'done' : s.at === next ? 'next' : ''
        }));
    }

    // ---------------------------------------------------------------- mission
    get hasMission() { return !!this.mission.hasData; }
    get milestones() {
        return (this.mission.milestones || []).map((m, i) => ({
            key: 'm' + i, label: m.label, pct: m.pct || 0, text: `${num(m.current)} / ${num(m.target)}`,
            style: `width:${Math.max(2, Math.min(100, m.pct || 0))}%`
        }));
    }
    get audience() {
        const m = this.mission;
        return [
            { key: 'ys', label: 'YouTube subs', value: num(m.ytSubscribers) },
            { key: 'ig', label: 'IG followers', value: num(m.igFollowers) },
            { key: 'yv', label: 'Shorts views 90d', value: num(m.ytShortsViews90d) },
            { key: 'yn', label: 'Shorts posted', value: num(m.ytVideos) }
        ];
    }
    get week() {
        const w = this.mission.igWeek || {};
        return Object.keys(w).map(k => {
            const last = w[k].last_7_days, prev = w[k].previous_7_days;
            const ch = prev ? Math.round(((last - prev) / prev) * 100) : null;
            return { key: k, label: k.replace(/_/g, ' '), text: `${num(last)} vs ${num(prev)}`,
                change: ch === null ? '–' : (ch > 0 ? '+' : '') + ch + '%', cls: 'chg ' + (ch === null ? '' : ch >= 0 ? 'up' : 'down') };
        });
    }
    get hasWeek() { return this.week.length > 0; }

    // ---------------------------------------------------------------- when the audience watches (pipeline.audience_hours)
    get hoursTabs() {
        return [{ id: 'instagram', label: 'Instagram' }, { id: 'youtube', label: 'YouTube' }]
            .map(t => ({ ...t, cls: 'tab' + (t.id === this.hoursPlatform ? ' active' : '') }));
    }
    pickHours(e) { this.hoursPlatform = e.currentTarget.dataset.id; }
    get hoursData() {
        const p = ((this.data && this.data.audienceHours) || {})[this.hoursPlatform] || {};
        const settled = p.settled && (p.settled.peak_hours_ist || []).length ? p.settled : null;
        return { kind: settled ? 'settled' : 'all', d: settled || p.all || null };
    }
    get hasHours() { return !!(this.hoursData.d && (this.hoursData.d.peak_hours_ist || []).length); }
    get hoursBars() {
        const d = this.hoursData.d || {};
        const idx = d.index_by_hour_ist || {};
        const peaks = new Set(d.peak_hours_ist || []);
        const max = Math.max(1, ...Object.values(idx).filter(v => v !== null));
        const sched = new Set((this.auto.schedule || []).map(s => String(s.time || '').slice(0, 2)));
        return Array.from({ length: 24 }, (_, h) => {
            const k = String(h).padStart(2, '0');
            const v = idx[k];
            return { key: k, label: h % 3 === 0 ? k : '', value: v === null || v === undefined ? '–' : v + 'x',
                style: `height:${v === null || v === undefined ? 2 : Math.max(4, (v / max) * 100)}%`,
                cls: 'hbar' + (peaks.has(k) ? ' peak' : '') + (v === null || v === undefined ? ' none' : ''),
                post: sched.has(k) };
        });
    }
    get hoursPeaks() { return ((this.hoursData.d || {}).peak_hours_ist || []).map(h => h + ':00').join(' · '); }
    get hoursNote() {
        return this.hoursData.kind === 'settled'
            ? 'Posts older than a day: closest to when people scroll.'
            : 'All posts (leans toward our own posting times until more data comes in).';
    }

    // ---------------------------------------------------------------- agents' brain
    get review() { return this.gr.dailyReview || null; }
    get reviewWhen() { return this.review ? ago(this.review.when) : ''; }
    get reviewCls() { return 'review ' + (this.reviewOpen ? 'open' : ''); }
    get reviewLabel() { return this.reviewOpen ? 'Show less' : 'Read all'; }
    toggleReview() { this.reviewOpen = !this.reviewOpen; }
    get journal() {
        return (this.data && this.data.journal || []).map((j, i) => ({
            key: 'j' + i, agent: j.agent || 'Agent', kind: j.kind || 'thought', when: ago(j.at), reel: j.reel, entry: j.entry,
            dot: `background:${color(j.agent)}`
        }));
    }
    get hasJournal() { return this.journal.length > 0; }
    get checkins() {
        return (this.data && this.data.checkins || []).slice().sort((a, b) => (a.due > b.due ? 1 : -1)).map((c, i) => ({
            key: 'c' + i, agent: c.agent, when: ist(c.due, true) + ' IST', inText: until(c.due), reel: c.reel,
            reason: c.reason, dot: `background:${color(c.agent)}`
        }));
    }
    get hasCheckins() { return this.checkins.length > 0; }
    get requests() {
        return (this.gr.requests || []).filter(r => !r.resolved).slice(0, 6).map((r, i) => ({
            key: 'r' + i, type: r.type, agent: r.agent, when: ago(r.when),
            title: String(r.detail || '').split('\n')[0], text: String(r.detail || '').split('\n').slice(1).join(' ')
        }));
    }
    get hasRequests() { return this.requests.length > 0; }

    // ---------------------------------------------------------------- posts
    get posts() {
        const yt = (this.data && this.data.youtube) || {};
        return (this.ov.reels || []).filter(r => r.status === 'Published').slice(0, 15).map(r => {
            const y = yt[r.id] || {};
            return {
                key: r.id, id: r.id, show: r.show, topic: r.topic, format: r.format, cover: r.cover,
                link: r.permalink, ytLink: y.id ? `https://youtube.com/shorts/${y.id}` : null,
                igViews: num(r.views), ytViews: num(y.views), index: r.index === null || r.index === undefined ? '–' : num(r.index) + 'x',
                ytIndex: y.index === null || y.index === undefined ? null : num(y.index) + 'x',
                ytPct: y.pct === null || y.pct === undefined ? null : Math.round(y.pct) + '%',
                verdict: r.verdict || '–', vCls: verdictCls(r.verdict), when: ago(r.publishedAt)
            };
        });
    }
    get hasPosts() { return this.posts.length > 0; }

    // ---------------------------------------------------------------- what works
    get worksTabs() { return WORKS.map(w => ({ ...w, cls: 'tab' + (w.id === this.works ? ' active' : '') })); }
    pickWorks(e) { this.works = e.currentTarget.dataset.id; }
    get worksRows() {
        const rows = ((this.gr.scoreboard || {})[this.works] || []).filter(r => r.n > 0);
        const max = Math.max(1, ...rows.map(r => Number(r.avg_index) || 0), ...rows.map(r => Number(r.yt_avg_index) || 0));
        return rows.slice().sort((a, b) => (Number(b.avg_index) || 0) - (Number(a.avg_index) || 0)).slice(0, 8).map((r, i) => ({
            key: 'w' + i, name: r.name, n: r.n, ig: num(r.avg_index) + 'x', yt: r.yt_avg_index === undefined || r.yt_avg_index === null ? null : num(r.yt_avg_index) + 'x',
            igStyle: `width:${Math.max(3, (Number(r.avg_index) || 0) / max * 100)}%`,
            ytStyle: `width:${Math.max(3, (Number(r.yt_avg_index) || 0) / max * 100)}%`,
            status: r.status && String(r.status).startsWith('DROPPED') ? 'dropped' : r.status ? String(r.status).toLowerCase().split(' ')[0] : null
        }));
    }
    get hasWorks() { return this.worksRows.length > 0; }

    // ---------------------------------------------------------------- trends
    get trends() {
        return (this.gr.trends || []).slice(0, 6).map((t, i) => ({
            key: 't' + i, topic: t.topic, anime: t.anime, kind: t.kind, heat: t.heat, link: t.source_url,
            style: `width:${(Number(t.heat) || 0) * 10}%`
        }));
    }
    get hasTrends() { return this.trends.length > 0; }
    get trendsWhen() { return this.gr.trendsAt ? ago(this.gr.trendsAt) : ''; }

    // ---------------------------------------------------------------- strategy
    get playbook() {
        return (this.gr.playbook || []).filter(p => p.value !== null && p.value !== undefined && p.value !== '').map(p => {
            let v = String(p.value);
            try {
                const parsed = JSON.parse(v);
                if (Array.isArray(parsed)) v = parsed.join(', ');
                else if (parsed && typeof parsed === 'object') v = Object.keys(parsed).map(k => `${k} ${typeof parsed[k] === 'object' ? JSON.stringify(parsed[k]) : parsed[k]}`).join(' · ');
            } catch (e) { /* plain value */ }
            return { key: p.key, label: p.key.replace(/_/g, ' '), value: v.length > 160 ? v.slice(0, 157) + '…' : v };
        }).filter(p => p.value && p.value.trim() !== '');
    }
    get changes() {
        return (this.gr.changes || []).slice(0, 6).map((c, i) => ({
            key: 'x' + i, setting: String(c.setting || '').replace(/_/g, ' '), from: c.from, to: c.to, why: c.why, when: ago(c.when),
            status: c.status, sCls: 'pill ' + (String(c.status).toLowerCase().includes('back') ? 'p-bad' : String(c.status).toLowerCase() === 'kept' ? 'p-good' : 'p-mid'),
            result: c.baseline !== null && c.baseline !== undefined ? `${num(c.baseline)} → ${c.result === null || c.result === undefined ? '…' : num(c.result)}` : ''
        }));
    }
    get hasChanges() { return this.changes.length > 0; }

    // ---------------------------------------------------------------- health
    get healthTiles() {
        const r = this.report;
        const st = r.data_storage || {};
        const ai = r.ai_usage_today || {};
        const calls = ['agents', 'reels', 'comments'].reduce((s, k) => s + ((ai[k] && ai[k].calls) || 0), 0);
        const fails = ['agents', 'reels', 'comments'].reduce((s, k) => s + ((ai[k] && ai[k].failures) || 0), 0);
        const q = r.quality_checker_last_2_days || {};
        const tile = (key, label, value, ok) => ({ key, label, value, cls: 'tile ' + (ok ? 'ok' : 'bad') });
        return [
            tile('m', 'Numbers read', r.metrics_hours_old === undefined ? '–' : Math.round(r.metrics_hours_old) + ' h ago', !(r.metrics_hours_old > 8)),
            tile('t', 'Trends read', r.trends_hours_old === undefined ? '–' : Math.round(r.trends_hours_old) + ' h ago', !(r.trends_hours_old > 12)),
            tile('f', 'Failed jobs 24 h', num(r.failed_jobs_24h), !(r.failed_jobs_24h > 0)),
            tile('a', 'AI calls today', `${calls}${fails ? ' (' + fails + ' failed)' : ''}`, fails === 0),
            tile('q', 'Quality-checked', `${num(q.checked)} / ${num((q.checked || 0) + (q.not_checked || 0))}`, !(q.not_checked > 0)),
            tile('s', 'Storage used', st.percent === undefined || st.percent === null ? '–' : `${st.percent}%`, !(st.percent > 85)),
            tile('v', 'Verified facts', num(r.verified_facts), true),
            tile('o', 'Needs you', num(r.open_owner_items), !(r.open_owner_items > 0))
        ];
    }

    // ---------------------------------------------------------------- activity
    get feed() {
        return (this.data && this.data.activity || []).map((a, i) => {
            const key = 'a' + i;
            const open = !!this.expanded[key];
            return { key, agent: a.agent, action: a.action, reel: a.reel, when: ago(a.when), text: a.text,
                dot: `background:${color(a.agent)}`, cls: 'ftext' + (open ? ' open' : ''),
                rowCls: 'frow' + (a.severity === 'warning' || a.severity === 'critical' ? ' warn' : '') };
        });
    }
    toggleFeed(e) {
        const k = e.currentTarget.dataset.key;
        this.expanded = { ...this.expanded, [k]: !this.expanded[k] };
    }
}
