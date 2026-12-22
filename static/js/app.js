/* Shared helpers, and the fetch status shown on the Market page. */
(function () {
    'use strict';

    const csrf = document.querySelector('meta[name="csrf-token"]').content;

    // ── Helpers ──────────────────────────────────────────────

    async function api(url, body, method) {
        const options = { method: method || (body === undefined ? 'GET' : 'POST'), headers: {} };
        if (options.method !== 'GET') options.headers['X-CSRFToken'] = csrf;
        if (body !== undefined) {
            options.headers['Content-Type'] = 'application/json';
            options.body = JSON.stringify(body);
        }
        let response;
        try {
            response = await fetch(url, options);
        } catch {
            throw new Error("Can't reach the server. Check that it's still running.");
        }
        const data = await response.json().catch(() => null);
        if (!response.ok || !data) throw new Error(data?.error || `The server returned an error (${response.status}).`);
        return data;
    }

    const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
    const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => ESCAPES[c]);
    const num = (value) => Number(value).toLocaleString('en-US');
    const icon = (name) => `<svg class="icon" aria-hidden="true"><use href="#i-${name}"/></svg>`;
    const readJson = (id) => JSON.parse(document.getElementById(id).textContent);

    function toast(message, kind = 'info') {
        const element = document.createElement('div');
        element.className = `toast ${kind}`;
        element.textContent = message;
        document.getElementById('toasts').append(element);
        setTimeout(() => element.remove(), kind === 'error' ? 7000 : 3500);
    }

    // "prime -systems" -> must contain "prime", must not contain "systems".
    function matcher(query) {
        const terms = query.toLowerCase().split(/\s+/).filter(Boolean);
        const without = terms.filter((t) => t.startsWith('-')).map((t) => t.slice(1)).filter(Boolean);
        const having = terms.filter((t) => !t.startsWith('-')).map((t) => t.replace(/^\+/, '')).filter(Boolean);
        return (text) => {
            const haystack = text.toLowerCase();
            return having.every((t) => haystack.includes(t)) && !without.some((t) => haystack.includes(t));
        };
    }

    const prefs = {
        get(name, fallback) {
            try {
                return JSON.parse(localStorage.getItem(`wfm-${name}`)) ?? fallback;
            } catch {
                return fallback;
            }
        },
        set(name, value) { localStorage.setItem(`wfm-${name}`, JSON.stringify(value)); },
    };

    // Clickable table headers. `state` is { key, dir }; `keys` maps key -> row value.
    function sortable(table, state, keys, onChange) {
        const buttons = table.querySelectorAll('[data-sort]');
        const paint = () => buttons.forEach((button) => {
            const active = button.dataset.sort === state.key;
            const header = button.closest('th');
            if (active) header.setAttribute('aria-sort', state.dir > 0 ? 'ascending' : 'descending');
            else header.removeAttribute('aria-sort');
        });
        buttons.forEach((button) => button.addEventListener('click', () => {
            const first = button.dataset.first === 'desc' ? -1 : 1;
            state.dir = state.key === button.dataset.sort ? -state.dir : first;
            state.key = button.dataset.sort;
            paint();
            onChange();
        }));
        paint();
        return (a, b) => {
            const x = keys[state.key](a);
            const y = keys[state.key](b);
            if (x == null || y == null) return (x == null) - (y == null); // blanks last
            return (typeof x === 'string' ? x.localeCompare(y) : x - y) * state.dir;
        };
    }

    // The message warframe.market itself copies.
    const DEFAULT_WHISPER = '/w {buyer} Hi! I want to sell: "{item}{rank}" for {platinum} platinum. (warframe.market)';

    window.WFM = { DEFAULT_WHISPER, api, esc, num, icon, readJson, toast, matcher, prefs, sortable, status: null, refresh };

    // ── Fetch status ─────────────────────────────────────────

    const text = document.getElementById('fetch-text');
    const detail = document.getElementById('fetch-detail');
    const ring = document.getElementById('fetch-ring');
    const label = document.getElementById('fetch-label');
    const button = document.getElementById('fetch-button');
    if (!button) return; // only the Market page shows it
    let clockSkew = 0;
    let timer;
    let request = 0;

    const clock = (seconds) => {
        const s = Math.max(0, Math.round(seconds));
        const minutes = Math.floor(s / 60);
        return minutes >= 60
            ? `${Math.floor(minutes / 60)}h ${minutes % 60}m`
            : `${minutes}:${String(s % 60).padStart(2, '0')}`;
    };

    function paint() {
        const status = WFM.status;
        if (!status) return;
        const { running, queued } = status;
        const busy = Boolean(running || queued);
        let first;
        let second;
        let filled; // how much of the ring is drawn, 0 to 1
        if (running) {
            first = { cancelling: 'Stopping the last fetch', retrying: 'Retrying failed items' }[running.state] || 'Updating orders';
            second = running.total ? `${running.done} of ${running.total}` : 'Starting';
            if (queued && running.state !== 'cancelling') second += ', 1 queued';
            filled = running.total ? running.done / running.total : 0;
        } else if (queued) {
            first = 'Updating orders';
            second = 'Starting';
            filled = 0;
        } else {
            const left = status.next_at ? Math.max(0, status.next_at - Date.now() / 1000 - clockSkew) : 0;
            first = status.updated_at
                ? `Updated ${new Date(status.updated_at * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}`
                : 'Not updated yet';
            second = status.next_at ? `Next in ${clock(left)}` : 'Auto refresh is off';
            filled = status.wait ? Math.min(1, left / status.wait) : 0;
        }
        text.textContent = first;
        text.classList.remove('bad');
        detail.textContent = second;
        label.textContent = busy ? 'Restart' : 'Refresh';
        ring.style.strokeDashoffset = 100 - filled * 100;
        button.classList.toggle('busy', busy);
        button.title = busy ? 'Stop this fetch and start a new one' : 'Fetch all orders now';
    }

    async function poll() {
        clearTimeout(timer);
        const mine = ++request;
        let wait = 5000;
        try {
            const status = await api('/api/fetch/status');
            if (mine !== request) return;
            WFM.status = status;
            clockSkew = status.now - Date.now() / 1000;
            paint();
            document.dispatchEvent(new CustomEvent('fetch-status', { detail: status }));
            if (status.running || status.queued) wait = 1000;
            else if (status.next_at) wait = Math.min(5000, Math.max(500, (status.next_at - status.now) * 1000 + 200));
        } catch {
            if (mine !== request) return;
            text.textContent = 'Server not responding';
            detail.textContent = 'Trying again';
            text.classList.add('bad');
        }
        timer = setTimeout(poll, wait);
    }

    async function refresh(itemIds) {
        try {
            const clear = !itemIds && prefs.get('clear-on-refresh', false);
            await api('/api/fetch', itemIds ? { item_ids: itemIds } : { clear });
            if (clear) document.dispatchEvent(new CustomEvent('orders-cleared'));
        } catch (error) {
            toast(error.message, 'error');
        }
        poll();
    }

    button.addEventListener('click', () => refresh());
    setInterval(() => { if (!text.classList.contains('bad')) paint(); }, 1000);
    // Page scripts load after this one and need to hear the first status.
    document.addEventListener('DOMContentLoaded', poll);
})();
