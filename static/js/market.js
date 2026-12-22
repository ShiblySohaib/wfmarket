(function () {
    'use strict';

    const { DEFAULT_WHISPER, esc, num, icon, api, toast, matcher, prefs, sortable } = WFM;
    const config = WFM.readJson('market-config');
    const $ = (id) => document.getElementById(id);
    const body = $('orders-body');
    const DAY = 24 * 60 * 60 * 1000;

    let rows = [];
    let shown = [];
    let failures = [];
    let version = null;
    let loading = false;
    let loadedAt = 0;
    let newIds = new Set();

    const contacted = prefs.get('contacted', {});
    Object.keys(contacted).forEach((id) => { if (Date.now() - contacted[id] > DAY) delete contacted[id]; });

    // ── Filters ──────────────────────────────────────────────

    const filters = { search: '', category: '', minimum: '', affordable: true, unranked: false, best: false, ...prefs.get('filters', {}) };
    const sort = { key: 'platinum', dir: -1, ...prefs.get('sort', {}) };
    const inputs = { search: $('search'), category: $('category'), minimum: $('minimum'), affordable: $('affordable'), unranked: $('unranked'), best: $('best') };
    const property = (input) => (input.type === 'checkbox' ? 'checked' : 'value');

    const showFilters = () => Object.entries(inputs).forEach(([name, input]) => { input[property(input)] = filters[name]; });
    Object.entries(inputs).forEach(([name, input]) => input.addEventListener('input', () => {
        filters[name] = input[property(input)];
        prefs.set('filters', filters);
        render();
    }));
    showFilters();

    const keys = {
        item: (r) => r.item,
        rank: (r) => r.rank,
        buyer: (r) => r.buyer,
        platinum: (r) => r.platinum,
        quantity: (r) => r.quantity,
        owned: (r) => r.owned,
        price: (r) => r.price,
    };
    if (!Object.hasOwn(keys, sort.key)) sort.key = 'platinum';
    const compare = sortable($('orders'), sort, keys, () => { prefs.set('sort', sort); render(); });

    function visibleRows() {
        const matches = matcher(filters.search);
        const minimum = Number(filters.minimum) || 0;
        let result = rows.filter((r) => (!filters.affordable || r.affordable)
            && (!filters.category || r.category === filters.category)
            && (!filters.unranked || !r.rank)
            && r.platinum >= minimum
            && matches(`${r.item} ${r.category} ${r.buyer} ${r.sources.map((s) => s.name).join(' ')} ${r.rank === 0 ? 'unranked' : r.rank ?? ''}`));
        if (filters.best) {
            const top = new Map();
            result.forEach((r) => {
                if (!top.has(r.item_id) || r.platinum > top.get(r.item_id).platinum) top.set(r.item_id, r);
            });
            result = [...top.values()];
        }
        return result.sort((a, b) => compare(a, b) || b.platinum - a.platinum || a.item.localeCompare(b.item));
    }

    // ── Table ────────────────────────────────────────────────

    const tier = (platinum) => (platinum >= config.high ? 'great' : platinum >= config.alert ? 'good' : 'low');

    function sourceList(row) {
        if (!row.sources.length) return '<span class="faint">None</span>';
        return row.sources.map((source) => {
            const covers = source.balance >= (row.price || 0);
            const title = covers ? 'Covers the cost' : `${num(row.price - source.balance)} short`;
            return `<span class="pill source ${covers ? 'ok' : 'short'}" title="${title}">${esc(source.name)} <b>${num(source.balance)}</b></span>`;
        }).join('');
    }

    function orderRow(row, index, failed) {
        const done = contacted[row.id];
        const notes = [
            newIds.has(row.id) ? '<span class="tag new">New</span>' : '',
            failed.has(row.item_id) ? '<span class="tag" title="The last fetch of this item failed, so this order may be gone">Older</span>' : '',
        ].join('');
        const rank = row.rank == null ? (row.subtype ? `<span class="pill capital">${esc(row.subtype)}</span>` : '<span class="faint">–</span>')
            : row.rank === 0 ? '<span class="pill ok">Unranked</span>' : `<span class="pill">Rank ${row.rank}</span>`;
        return `<tr>
            <td><a class="name" href="https://warframe.market/items/${encodeURIComponent(row.slug)}" target="_blank" rel="noopener">${esc(row.item)}</a>${notes}
                <span class="sub">${esc(row.category)}</span></td>
            <td class="num"><span class="pill plat ${tier(row.platinum)}">${num(row.platinum)}</span></td>
            <td>${rank}</td>
            <td><a class="quiet" href="https://warframe.market/profile/${encodeURIComponent(row.buyer_slug)}" target="_blank" rel="noopener">${esc(row.buyer)}</a>
                <span class="sub">${num(row.reputation)} reputation</span></td>
            <td class="num wide minor">${num(row.quantity)}</td>
            <td class="num wide minor">${num(row.owned)}</td>
            <td class="num wide cost">${row.price == null ? '<span class="faint">–</span>' : `<span class="pill ${row.affordable ? 'ok' : 'short'}">${num(row.price)}</span>`}</td>
            <td class="wide"><div class="sources stacked">${sourceList(row)}</div></td>
            <td class="end"><button class="button small ${done ? 'done' : ''}" data-whisper="${index}" title="Copy the whisper to paste in game chat">${icon(done ? 'check' : 'copy')}<span class="label">${done ? 'Copied' : 'Whisper'}</span></button></td>
        </tr>`;
    }

    function emptyMessage() {
        const status = WFM.status;
        if (!config.itemCount) return '<b>Your inventory is empty</b><a href="/">Add items</a> and their buy orders will show here.';
        const starting = status?.running && (!status.updated_at || status.running.kind === 'manual');
        if (rows.length && !starting) return '<b>No orders match these filters</b><button class="button small" id="clear-filters">Clear filters</button>';
        if (version === null || status?.running || status?.queued) return '<b>Fetching orders</b>They appear here as they arrive, if they match your filters.';
        if (!status?.updated_at) return '<b>No orders yet</b>Press Refresh to fetch them.';
        return '<b>Nobody in game is buying your items right now</b>The next refresh will check again.';
    }

    function render() {
        shown = visibleRows();
        const failed = new Set(failures.map((f) => f.item_id));
        body.innerHTML = shown.length
            ? shown.map((row, index) => orderRow(row, index, failed)).join('')
            : `<tr><td colspan="9" class="empty">${emptyMessage()}</td></tr>`;

        const items = new Set(shown.map((r) => r.item_id)).size;
        const great = shown.filter((r) => r.platinum >= config.high).length;
        $('summary').textContent = shown.length
            ? `${num(shown.length)} ${shown.length === 1 ? 'order' : 'orders'} for ${num(items)} ${items === 1 ? 'item' : 'items'}, ${num(great)} at ${config.high} platinum or more`
            : '';

        $('failures').hidden = !failures.length;
        if (failures.length) {
            $('failures-title').textContent = failures.length === 1 ? "1 item couldn't be fetched" : `${failures.length} items couldn't be fetched`;
            $('failures-list').innerHTML = failures.map((f) => `<li><span>${esc(f.item)}</span><span class="muted">${esc(f.error)}</span></li>`).join('');
        }
    }

    body.addEventListener('click', async (event) => {
        if (event.target.closest('#clear-filters')) {
            Object.assign(filters, { search: '', category: '', minimum: '', affordable: false, unranked: false, best: false });
            prefs.set('filters', filters);
            showFilters();
            render();
            return;
        }
        const button = event.target.closest('[data-whisper]');
        if (!button) return;
        const row = shown[button.dataset.whisper];
        const values = {
            buyer: row.buyer,
            item: row.item,
            rank: row.rank == null ? '' : ` (rank ${row.rank})`,
            platinum: row.platinum,
            quantity: row.quantity,
        };
        const template = prefs.get('whisper', '') || DEFAULT_WHISPER;
        const message = template.replace(/\{(\w+)\}/g, (whole, name) => values[name] ?? whole);
        try {
            await navigator.clipboard.writeText(message);
        } catch {
            window.prompt('Copy this whisper:', message);
        }
        toast(`Whisper to ${row.buyer} copied`);
        contacted[row.id] = Date.now();
        prefs.set('contacted', contacted);
        render();
    });

    $('retry').addEventListener('click', () => WFM.refresh(failures.map((f) => f.item_id)));

    // ── Alerts for new great offers ──────────────────────────

    function beep() {
        try {
            const audio = new AudioContext();
            [660, 880].forEach((frequency, i) => {
                const tone = audio.createOscillator();
                const gain = audio.createGain();
                const at = audio.currentTime + i * 0.14;
                tone.frequency.value = frequency;
                gain.gain.setValueAtTime(0.12, at);
                gain.gain.exponentialRampToValueAtTime(0.001, at + 0.3);
                tone.connect(gain).connect(audio.destination);
                tone.start(at);
                tone.stop(at + 0.3);
            });
            setTimeout(() => audio.close(), 1000);
        } catch { /* sound is optional */ }
    }

    function markNew(finishedJob) {
        const known = prefs.get('seen', null);
        if (known?.job === finishedJob) return;
        const ids = rows.map((r) => r.id);
        prefs.set('seen', { job: finishedJob, ids });
        if (!known) return;
        const before = new Set(known.ids);
        newIds = new Set(ids.filter((id) => !before.has(id)));
        const great = rows.filter((r) => newIds.has(r.id) && r.affordable && r.platinum >= config.high)
            .sort((a, b) => b.platinum - a.platinum);
        if (!great.length) return;
        const best = `${great[0].item} for ${great[0].platinum} platinum`;
        const message = great.length === 1 ? `New offer: ${best}` : `${great.length} new offers, best is ${best}`;
        const alerts = prefs.get('alerts', {});
        toast(message, 'good');
        if (alerts.sound) beep();
        if (alerts.desktop && window.Notification?.permission === 'granted') {
            new Notification('WF Market', { body: message, tag: 'wfm-offers' });
        }
    }

    // ── Loading ──────────────────────────────────────────────

    async function load() {
        if (loading) return;
        loading = true;
        try {
            const data = await api('/api/market/orders');
            ({ rows, failures, version } = data);
            loadedAt = Date.now();
            const status = WFM.status;
            if (status && !status.running && status.last?.state === 'complete' && !status.last.partial) markNew(status.last.id);
            render();
        } catch (error) {
            if (version === null) body.innerHTML = `<tr><td colspan="9" class="empty"><b>Couldn't load orders</b>${esc(error.message)}</td></tr>`;
        } finally {
            loading = false;
        }
    }

    document.addEventListener('fetch-status', ({ detail: status }) => {
        const active = status.running || status.queued;
        $('retry').disabled = Boolean(active);
        if (status.version === version) {
            if (!shown.length) render();
            return;
        }
        // Show a manual fetch live. Hold an automatic one until it's finished,
        // so rows don't move while you're reading them.
        const live = !status.running || status.running.kind === 'manual' || !rows.length;
        if (version === null || (live && (!active || Date.now() - loadedAt > 1800))) load();
    });
    document.addEventListener('orders-cleared', () => {
        rows = [];
        failures = [];
        render();
    });
    document.addEventListener('visibilitychange', () => { if (!document.hidden && version !== null) load(); });
})();
