import { LightningElement } from 'lwc';
import getState from '@salesforce/apex/SenpaiControlRoom.state';
import doLogin from '@salesforce/apex/SenpaiControlRoom.login';
import doSwitch from '@salesforce/apex/SenpaiControlRoom.setSwitch';
import doAll from '@salesforce/apex/SenpaiControlRoom.setAllPosting';
import doPassword from '@salesforce/apex/SenpaiControlRoom.changePassword';
import doPostNow from '@salesforce/apex/SenpaiControlRoom.postNow';
import doCancelPostNow from '@salesforce/apex/SenpaiControlRoom.cancelPostNow';
import doRemove from '@salesforce/apex/SenpaiControlRoom.removeFromBank';
import doMakeTest from '@salesforce/apex/SenpaiControlRoom.makeTest';
import doSetSchedule from '@salesforce/apex/SenpaiControlRoom.setSchedule';
import doSetBankSize from '@salesforce/apex/SenpaiControlRoom.setBankSize';
import doReleaseSchedule from '@salesforce/apex/SenpaiControlRoom.releaseSchedule';

const TOKEN_KEY = 'senpaiHqToken';
const POLL_MS = 20000;
const TABS = [
    { id: 'now', label: 'Now' },
    { id: 'bank', label: 'Bank' },
    { id: 'test', label: 'Test' },
    { id: 'posts', label: 'Posts' },
    { id: 'agents', label: 'Agents' }
];
const STATE_LOOK = {
    ready: { label: 'Ready to post', cls: 'tile ready', icon: '✓' },
    'being made': { label: 'Being made', cls: 'tile making', icon: '⚙' },
    'held for the Editor': { label: 'Editor checking', cls: 'tile held', icon: '👁' }
};
const SLOT_LOOK = {
    posted: { label: 'Posted', cls: 'slot posted', icon: '✓' },
    posting: { label: 'Posting now', cls: 'slot posting', icon: '↑' },
    spacing: { label: 'Waiting for the 90-min gap', cls: 'slot posting', icon: '⏳' },
    waiting: { label: 'Late: waiting for a ready Reel', cls: 'slot late', icon: '!' },
    upcoming: { label: 'Coming up', cls: 'slot upcoming', icon: '◷' }
};
const SWITCHES = [
    { key: 'automation', label: 'Making + posting', hint: 'Master switch. Off = nothing is made or posted.' },
    { key: 'instagram', label: 'Instagram', hint: 'Reels and the daily carousel.' },
    { key: 'youtube', label: 'YouTube Shorts', hint: 'Every Reel is also a Short.' },
    { key: 'facebook', label: 'Facebook Reels', hint: 'Cross-post (only if the Page is connected).' },
    { key: 'comments', label: 'Comment replies', hint: 'Agents reply to comments.' },
    { key: 'copilot', label: 'Copilot code fixes', hint: 'Agents\' problem reports go to GitHub Copilot, whose fix merges itself. Off = only filed.' }
];

function ago(value, now) {
    if (!value) return '';
    const mins = Math.round((now - new Date(value).getTime()) / 60000);
    if (mins < 1) return 'just now';
    if (mins < 60) return `${mins} min ago`;
    const h = Math.floor(mins / 60);
    if (h < 24) return `${h} h ${mins % 60 ? (mins % 60) + ' min ' : ''}ago`;
    return `${Math.floor(h / 24)} d ago`;
}

function inMins(mins) {
    if (mins == null) return '';
    if (mins <= 0) return 'now';
    const h = Math.floor(mins / 60);
    return h ? `${h} h ${mins % 60} min` : `${mins} min`;
}

function ist(value, withDay) {
    if (!value) return '';
    const opts = { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false };
    if (withDay) Object.assign(opts, { weekday: 'short', day: 'numeric', month: 'short' });
    return new Intl.DateTimeFormat('en-GB', opts).format(new Date(value));
}

function num(v) {
    if (v == null) return '–';
    const n = Number(v);
    if (n >= 1000000) return (n / 1000000).toFixed(1) + 'M';
    if (n >= 1000) return (n / 1000).toFixed(1) + 'k';
    return String(Math.round(n));
}

export default class SenpaiHq extends LightningElement {
    data;
    error;
    loading = true;
    tab = 'now';
    token;
    showLogin = false;
    player = null;
    showPassword = false;
    loginError;
    busy = false;
    toast;
    openTile;
    showFeed = false;
    showJournal = false;
    nowMs = Date.now();
    timer;

    connectedCallback() {
        try {
            this.token = window.localStorage.getItem(TOKEN_KEY);
        } catch (e) {
            this.token = null;
        }
        const hash = (window.location.hash || '').replace('#', '');
        if (TABS.some((t) => t.id === hash)) this.tab = hash;
        this.load();
        this.timer = setInterval(() => {
            if (!document.hidden) this.load();
        }, POLL_MS);
        this.visible = () => {
            if (!document.hidden) this.load();
        };
        document.addEventListener('visibilitychange', this.visible);
        this.clock = setInterval(() => { this.nowMs = Date.now(); }, 5000);
    }

    disconnectedCallback() {
        clearInterval(this.timer);
        clearInterval(this.clock);
        document.removeEventListener('visibilitychange', this.visible);
    }

    async load() {
        try {
            this.data = await getState({ token: this.token });
            this.nowMs = Date.now();
            this.error = undefined;
            if (this.token && !this.data.admin) this.forget();
        } catch (e) {
            this.error = this.message(e);
        } finally {
            this.loading = false;
        }
    }

    message(e) {
        return (e && e.body && e.body.message) || (e && e.message) || 'Something went wrong';
    }

    flash(text) {
        this.toast = text;
        // eslint-disable-next-line @lwc/lwc/no-async-operation
        setTimeout(() => {
            this.toast = undefined;
        }, 3500);
    }

    forget() {
        this.token = null;
        try {
            window.localStorage.removeItem(TOKEN_KEY);
        } catch (e) {
            /* private mode */
        }
    }

    // ------------------------------------------------------------------ tabs
    get tabs() {
        return TABS.map((t) => ({ ...t, cls: t.id === this.tab ? 'tab on' : 'tab' }));
    }
    pickTab(e) {
        this.tab = e.currentTarget.dataset.id;
        try {
            window.history.replaceState(null, '', '#' + this.tab);
        } catch (err) {
            /* ignore */
        }
        window.scrollTo(0, 0);
    }
    get onNow() { return this.tab === 'now'; }
    get onBank() { return this.tab === 'bank'; }
    get onTest() { return this.tab === 'test'; }
    get onPosts() { return this.tab === 'posts'; }
    get onAgents() { return this.tab === 'agents'; }

    // ------------------------------------------------------------------ header
    get updated() {
        return this.data ? 'Updated ' + ist(this.data.now) + ' IST' : '';
    }
    get isAdmin() {
        return this.data && this.data.admin;
    }

    // ------------------------------------------------------------------ verdict
    get verdict() {
        const v = (this.data && this.data.verdict) || {};
        const icons = { good: '●', warn: '▲', paused: '❚❚', stopped: '■', bad: '✕' };
        return { title: v.title, text: v.text, cls: 'verdict ' + (v.level || 'good'), icon: icons[v.level] || '●' };
    }

    // ------------------------------------------------------------------ switches
    get switches() {
        const s = (this.data && this.data.switches) || {};
        return SWITCHES.map((w) => ({
            ...w,
            on: s[w.key] === true,
            state: s[w.key] ? 'ON' : 'OFF',
            cls: 'switch ' + (s[w.key] ? 'is-on' : 'is-off') + (w.key === 'automation' ? ' master' : ''),
            pill: 'pill ' + (s[w.key] ? 'pill-on' : 'pill-off')
        }));
    }
    get allPostingOff() {
        const s = (this.data && this.data.switches) || {};
        return !s.instagram && !s.youtube && !s.facebook;
    }
    get dryRun() {
        return this.data && this.data.switches && this.data.switches.dryRun;
    }

    async flip(e) {
        if (!this.isAdmin || this.busy) return;
        const key = e.currentTarget.dataset.key;
        const turnOn = !((this.data.switches || {})[key] === true);
        if (key === 'automation' && !turnOn) {
            // eslint-disable-next-line no-alert
            if (!window.confirm('Stop EVERYTHING? No Reels will be made or posted until you turn it back on.')) return;
        }
        await this.act(() => doSwitch({ token: this.token, name: key, value: turnOn }),
            `${SWITCHES.find((w) => w.key === key).label} ${turnOn ? 'ON' : 'OFF'}`);
    }

    async stopAll() {
        // eslint-disable-next-line no-alert
        if (!window.confirm('Stop posting on Instagram, YouTube and Facebook? The bank keeps filling.')) return;
        await this.act(() => doAll({ token: this.token, value: false }), 'All posting stopped');
    }

    async resumeAll() {
        await this.act(() => doAll({ token: this.token, value: true }), 'All posting back on');
    }

    async act(call, done) {
        this.busy = true;
        try {
            this.data = await call();
            this.flash(done);
        } catch (e) {
            const m = this.message(e);
            if (m.indexOf('log in') >= 0) {
                this.forget();
                this.showLogin = true;
            }
            this.flash(m);
        } finally {
            this.busy = false;
        }
    }

    // ------------------------------------------------------------------ login
    openLogin() {
        this.loginError = undefined;
        this.showLogin = true;
    }
    closeLogin() {
        this.showLogin = false;
        this.showPassword = false;
    }
    stop(e) {
        e.stopPropagation();
    }
    async submitLogin(e) {
        e.preventDefault();
        const user = this.template.querySelector('[data-id="user"]').value;
        const pass = this.template.querySelector('[data-id="pass"]').value;
        this.busy = true;
        try {
            const r = await doLogin({ username: user, password: pass });
            this.token = r.token;
            try {
                window.localStorage.setItem(TOKEN_KEY, r.token);
            } catch (err) {
                /* private mode: session lasts until the tab closes */
            }
            this.showLogin = false;
            await this.load();
            this.flash('Logged in');
        } catch (err) {
            this.loginError = this.message(err);
        } finally {
            this.busy = false;
        }
    }
    logout() {
        this.forget();
        this.load();
        this.flash('Logged out');
    }
    openPassword() {
        this.loginError = undefined;
        this.showPassword = true;
    }
    async submitPassword(e) {
        e.preventDefault();
        const pass = this.template.querySelector('[data-id="newpass"]').value;
        this.busy = true;
        try {
            const r = await doPassword({ token: this.token, newPassword: pass });
            this.token = r.token;
            try {
                window.localStorage.setItem(TOKEN_KEY, r.token);
            } catch (err) {
                /* ignore */
            }
            this.showPassword = false;
            this.flash('Password changed');
        } catch (err) {
            this.loginError = this.message(err);
        } finally {
            this.busy = false;
        }
    }

    // ------------------------------------------------------------------ bank
    get bank() {
        return (this.data && this.data.bank) || {};
    }
    get bankItems() {
        const items = this.bank.items || [];
        return items.map((b) => {
            const look = STATE_LOOK[b.state] || { label: b.state, cls: 'tile', icon: '?' };
            const open = this.openTile === b.id;
            return {
                ...b,
                key: b.id,
                look,
                cls: look.cls + (open ? ' open' : ''),
                open,
                title: b.show || 'Choosing an anime…',
                topicText: b.topic || (b.state === 'being made' ? 'The Planner is picking the topic' : ''),
                stageText: b.state === 'being made' ? (b.stage || (b.status === 'Queued' ? 'Waiting to start' : b.status)) : null,
                scoreText: b.edit != null ? `Edit score ${Number(b.edit).toFixed(1)}/10` : b.quality != null ? `Script score ${Number(b.quality).toFixed(1)}/10` : null,
                canPost: this.isAdmin && b.state === 'ready' && !this.postNowId,
                canRemove: this.isAdmin && this.postNowId !== b.id,
                queued: this.postNowId === b.id,
                age: inMins(b.ageMin) + ' old',
                expires: b.expiresInMin > 0 ? 'drops in ' + inMins(b.expiresInMin) : 'expiring',
                hasCover: !!b.cover
            };
        });
    }
    get bankTiles() {
        const items = this.bankItems;
        const target = this.bank.target || 4;
        const tiles = items.slice();
        for (let i = items.length; i < target; i++) {
            tiles.push({ key: 'empty-' + i, empty: true, cls: 'tile empty' });
        }
        return tiles;
    }
    /** Current-season share of the last 7 days (owner, 11 Dec: the agents choose the mix; HQ shows it). */
    get season() {
        const s = (this.data && this.data.season) || {};
        const posted = s.posted || {};
        const made = s.made || {};
        const main = posted.total ? posted : made;
        if (!main.total) {
            return { show: false };
        }
        const pct = main.pct || 0;
        const part = (n, word) => `${n || 0} ${word}`;
        return {
            show: true,
            pct: pct + '%',
            label: `of ${posted.total ? 'posted' : 'made'} Reels were current season (${main.current || 0} of ${main.total}, last ${s.days || 7} days)`,
            fill: `width:${pct}%`,
            bridgeFill: `width:${Math.round(((main.bridge || 0) / main.total) * 100)}%`,
            split: [part(main.current, 'current'), part(main.bridge, 'bridge'), part(main.older, 'older')].join(' · '),
            made: posted.total && made.total ? `Made: ${made.pct || 0}% current (${made.current || 0} of ${made.total})` : ''
        };
    }
    get bankSummary() {
        const b = this.bank;
        const total = (b.items || []).length;
        return `${total} of ${b.target || 4}`;
    }
    get bankFill() {
        const b = this.bank;
        const pct = Math.min(100, Math.round((((b.items || []).length) / (b.target || 4)) * 100));
        return `width:${pct}%`;
    }
    get postNowId() {
        return this.data && this.data.switches ? this.data.switches.postNow : null;
    }
    async postNow(e) {
        e.stopPropagation();
        const id = e.currentTarget.dataset.id;
        // eslint-disable-next-line no-alert
        if (!window.confirm(`Post ${id} now? It goes out right away on every platform that is switched on.`)) return;
        await this.act(() => doPostNow({ token: this.token, reelId: id }), 'Posting now');
    }
    async removeReel(e) {
        e.stopPropagation();
        const id = e.currentTarget.dataset.id;
        // eslint-disable-next-line no-alert
        if (!window.confirm(`Remove ${id} from the bank? It is thrown away and the bank starts a new Reel in its place.`)) return;
        this.openTile = null;
        await this.act(() => doRemove({ token: this.token, reelId: id }), 'Removed: a new Reel takes its place');
    }
    async cancelPostNow(e) {
        e.stopPropagation();
        await this.act(() => doCancelPostNow({ token: this.token }), 'Post now cancelled');
    }
    get readyCount() { return this.bank.ready || 0; }
    get buildingCount() { return this.bank.building || 0; }
    get heldCount() { return this.bank.held || 0; }
    watch(e) {
        e.stopPropagation();
        const b = (this.bank.items || []).find((x) => x.id === e.currentTarget.dataset.id);
        if (b && b.video) this.player = { src: b.video, id: b.id, title: b.show || b.id };
    }
    closePlayer() {
        this.player = null;
    }
    toggleTile(e) {
        const id = e.currentTarget.dataset.id;
        if (!id) return;
        this.openTile = this.openTile === id ? null : id;
    }

    // ------------------------------------------------------------------ test Reels (made by hand; never posted from here)
    get testItems() {
        return ((this.data && this.data.tests) || []).map((t) => {
            const open = this.openTile === t.id;
            const look = t.making ? STATE_LOOK['being made']
                : t.status === 'Failed' ? { label: 'Failed', cls: 'tile held', icon: '✕' }
                : t.status === 'Published' ? { label: 'Posted', cls: 'tile ready', icon: '✓' }
                : { label: 'Ready to watch', cls: 'tile ready', icon: '▶' };
            return {
                ...t,
                key: 'test-' + t.id,
                look,
                cls: look.cls + (open ? ' open' : ''),
                open,
                title: t.title || t.show || t.id,
                stageText: t.making ? (t.stage || 'Waiting to start') : null,
                scoreText: [t.edit != null ? `Edit ${Number(t.edit).toFixed(1)}/10` : null,
                    t.look != null ? `Visual ${t.look}/10` : null].filter((x) => x).join(' · ') || null,
                age: inMins(t.ageMin) + ' ago',
                hasCover: !!t.cover
            };
        });
    }
    get hasTests() {
        return this.testItems.length > 0;
    }
    // ------------------------------------------------------------------ schedule (owner sets count + times)
    schedDraft = null;
    get schedule() {
        const sc = (this.data && this.data.schedule) || {};
        return { times: sc.times || [], owner: sc.owner === true };
    }
    get schedSummary() {
        const sc = this.schedule;
        const n = sc.times.length;
        const who = sc.owner ? 'Set by you' : 'Set by the agents';
        return n ? `${n} a day · ${sc.times.join(' · ')} IST · ${who}` : `No times set · ${who}`;
    }
    get schedRows() {
        const list = this.schedDraft || this.schedule.times;
        return list.map((t, i) => ({ key: 'sc' + i, i, t }));
    }
    get schedEditing() { return this.schedDraft !== null; }
    get schedCanAdd() { return this.schedRows.length < 5; }
    get schedOwner() { return this.schedule.owner; }
    editSchedule() {
        this.schedDraft = [...this.schedule.times];
        if (!this.schedDraft.length) this.schedDraft.push('18:00');
    }
    cancelSchedule() { this.schedDraft = null; }
    schedInput(e) {
        const i = Number(e.target.dataset.i);
        const next = [...this.schedDraft];
        next[i] = e.target.value;
        this.schedDraft = next;
    }
    addSchedTime() {
        if (this.schedDraft.length < 5) this.schedDraft = [...this.schedDraft, ''];
    }
    removeSchedTime(e) {
        const i = Number(e.currentTarget.dataset.i);
        this.schedDraft = this.schedDraft.filter((_, j) => j !== i);
    }
    async saveSchedule() {
        const times = (this.schedDraft || []).map((t) => (t || '').trim()).filter((t) => t);
        if (!times.length) {
            this.flash('Add at least one time');
            return;
        }
        // eslint-disable-next-line no-alert
        if (!window.confirm(`Post ${times.length} Reel${times.length > 1 ? 's' : ''} a day at ${[...times].sort().join(', ')} IST? The agents keep these times until you hand them back.`)) return;
        let saved = false;
        await this.act(async () => {
            const r = await doSetSchedule({ token: this.token, times });
            saved = true;
            return r;
        }, 'Schedule saved');
        if (saved) this.schedDraft = null;
    }
    get bankTarget() { return (this.bank && this.bank.target) || 4; }
    bankSizeInput(e) { this.bankDraft = Number(e.target.value); }
    async saveBankSize() {
        const size = this.bankDraft || this.bankTarget;
        if (!(size >= 1 && size <= 12)) {
            this.flash('Bank size is 1 to 12');
            return;
        }
        await this.act(() => doSetBankSize({ token: this.token, size }), `Bank keeps ${size} Reels`);
        this.bankDraft = null;
    }
    async releaseSchedule() {
        // eslint-disable-next-line no-alert
        if (!window.confirm('Let the agents choose the posting times again? They keep your number of posts a day.')) return;
        await this.act(() => doReleaseSchedule({ token: this.token }), 'The agents choose the times now');
    }

    async makeTest() {
        const anime = this.template.querySelector('input[data-id="testAnime"]');
        const notes = this.template.querySelector('input[data-id="testNotes"]');
        const show = anime ? anime.value.trim() : '';
        if (!show) {
            this.flash('Type the anime first');
            return;
        }
        // eslint-disable-next-line no-alert
        if (!window.confirm(`Make a test Reel of ${show}? It uses 1-2 Gemini voice requests and never posts.`)) return;
        await this.act(() => doMakeTest({ token: this.token, anime: show, notes: notes ? notes.value.trim() : '' }),
            'Test Reel started: it shows below in a minute');
        if (anime) anime.value = '';
        if (notes) notes.value = '';
    }
    watchTest(e) {
        e.stopPropagation();
        const t = ((this.data && this.data.tests) || []).find((x) => x.id === e.currentTarget.dataset.id);
        if (t && t.video) this.player = { src: t.video, id: t.id, title: t.title || t.id };
    }

    // ------------------------------------------------------------------ slots
    get slots() {
        return ((this.data && this.data.slots) || []).map((s) => {
            const look = SLOT_LOOK[s.state] || { label: s.state, cls: 'slot', icon: '·' };
            return {
                ...s,
                key: s.name + s.at,
                look,
                cls: look.cls,
                when: s.day + ' · ' + s.time + ' IST',
                detail: s.state === 'waiting' ? `${s.lateMin} min late. It posts the moment a Reel is ready (gives up after 12 h).`
                    : s.state === 'upcoming' ? 'Any ready Reel from the bank goes out at this time.'
                    : (s.show ? s.show + ' · ' : '') + (s.topic || s.reel || ''),
                hasLink: !!s.link
            };
        });
    }
    get hasSlots() { return this.slots.length > 0; }
    get nextSlot() {
        const up = this.slots.find((s) => s.state === 'upcoming' || s.state === 'waiting');
        if (!up) return null;
        const mins = Math.round((new Date(up.at).getTime() - this.nowMs) / 60000);
        return { name: up.name, time: up.time, inText: mins > 0 ? 'in ' + inMins(mins) : `${-mins} min late` };
    }

    // ------------------------------------------------------------------ making / posts / problems
    get making() {
        return ((this.data && this.data.making) || []).map((m) => ({
            ...m, key: (m.reel || '') + m.since, since: ago(m.since, this.nowMs), stageText: m.stage || m.status
        }));
    }
    get hasMaking() { return this.making.length > 0; }

    get posts() {
        return ((this.data && this.data.posts) || []).map((p) => ({
            ...p,
            key: p.id,
            when: ist(p.at, true),
            ig: num(p.igViews),
            yt: num(p.ytViews),
            ytLink: p.ytId ? 'https://youtube.com/shorts/' + p.ytId : null,
            title: p.show || p.id,
            editText: p.edit != null ? Number(p.edit).toFixed(1) : null
        }));
    }
    get hasPosts() { return this.posts.length > 0; }
    get limit() {
        const l = (this.data && this.data.limit) || {};
        return { used: l.posts_last_24h || 0, max: l.max_per_day || 6, gap: l.min_gap_minutes || 90 };
    }

    get problems() {
        return ((this.data && this.data.problems) || []).map((p, i) => ({ ...p, key: 'p' + i, when: ago(p.when, this.nowMs) }));
    }
    get hasProblems() { return this.problems.length > 0; }
    get problemCount() { return this.problems.length; }

    get heartbeat() {
        const h = (this.data && this.data.heartbeat) || {};
        return {
            ok: h.jobs > 0 || h.known === false,
            text: h.known === false ? 'Heartbeat: waiting for its first beat (every 10 min)'
                : h.jobs > 0 ? `Heartbeat every 10 min · last ${ago(h.last, this.nowMs)} · next about ${ist(h.next)} IST`
                : `Heartbeat stopped · last beat ${ago(h.last, this.nowMs)}`
        };
    }

    /** The heartbeat jobs run at :05, :15 … :55 every hour (ReelQueueRelease); Salesforce may start one a minute late. */
    get nextBeat() {
        const h = (this.data && this.data.heartbeat) || {};
        const t = new Date(this.nowMs);
        t.setSeconds(0, 0);
        do { t.setMinutes(t.getMinutes() + 1); } while (t.getMinutes() % 10 !== 5);
        const secs = Math.max(0, Math.round((t.getTime() - this.nowMs) / 1000));
        const m = Math.floor(secs / 60);
        const stopped = h.known !== false && !(h.jobs > 0);
        return {
            time: ist(t),
            inText: stopped ? 'heartbeat stopped' : secs < 60 ? 'in under a minute' : `in ${m} min`,
            last: h.last ? `last ${ago(h.last, this.nowMs)}` : 'no beat yet',
            cls: stopped ? 'stat beat red-stat' : 'stat beat'
        };
    }

    get heartbeatCls() {
        return this.heartbeat.ok ? 'hb ok' : 'hb bad';
    }

    // ------------------------------------------------------------------ agents
    get feed() {
        return ((this.data && this.data.feed) || []).map((a, i) => ({
            ...a, key: 'f' + i, when: ago(a.when, this.nowMs),
            cls: 'feed-item ' + (a.severity === 'error' ? 'sev-error' : a.severity === 'warning' ? 'sev-warn' : ''),
            short: a.text && a.text.length > 260 ? a.text.substring(0, 260) + '…' : a.text
        }));
    }
    get journal() {
        return ((this.data && this.data.journal) || []).map((j, i) => ({ ...j, key: 'j' + i, when: ago(j.at, this.nowMs) }));
    }
    toggleFeed() { this.showFeed = !this.showFeed; }
    toggleJournal() { this.showJournal = !this.showJournal; }
    get feedShown() { return this.showFeed ? this.feed : this.feed.slice(0, 8); }
    get journalShown() { return this.showJournal ? this.journal : this.journal.slice(0, 4); }
    get feedMore() { return this.showFeed ? 'Show less' : `Show all ${this.feed.length}`; }
    get journalMore() { return this.showJournal ? 'Show less' : `Show all ${this.journal.length}`; }
}
