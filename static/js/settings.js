(function () {
    'use strict';

    const { DEFAULT_WHISPER, api, toast, prefs } = WFM;
    const $ = (id) => document.getElementById(id);

    // ── Fetching (stored on the server) ──────────────────────

    const form = $('settings-form');
    const itemCount = Number(form.dataset.items);

    function estimate() {
        const rate = Number(form.elements.rate_limit.value);
        const seconds = rate > 0 ? Math.ceil(itemCount / rate) : 0;
        $('estimate').textContent = seconds ? `Your ${itemCount} items take about ${seconds} seconds.` : '';
    }
    form.addEventListener('input', () => { $('settings-status').textContent = ''; estimate(); });
    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        const status = $('settings-status');
        try {
            const saved = await api('/market/settings/update/', Object.fromEntries(new FormData(form)));
            Object.entries(saved).forEach(([name, value]) => { form.elements[name].value = value ?? ''; });
            status.className = 'muted';
            status.textContent = 'Saved';
        } catch (error) {
            status.className = 'bad';
            status.textContent = error.message;
        }
    });
    estimate();

    // ── Manual refresh (stored in this browser) ──────────────

    const clear = $('clear-on-refresh');
    clear.checked = prefs.get('clear-on-refresh', false);
    clear.addEventListener('change', () => prefs.set('clear-on-refresh', clear.checked));

    // ── Alerts and whisper (stored in this browser) ──────────

    const alerts = prefs.get('alerts', {});
    const allowed = () => window.Notification?.permission === 'granted';
    $('alert-sound').checked = Boolean(alerts.sound);
    $('alert-desktop').checked = Boolean(alerts.desktop) && allowed();
    $('alert-sound').addEventListener('change', ({ target }) => {
        alerts.sound = target.checked;
        prefs.set('alerts', alerts);
    });
    $('alert-desktop').addEventListener('change', async ({ target }) => {
        if (target.checked && !allowed()) {
            const answer = window.Notification ? await Notification.requestPermission() : 'denied';
            if (answer !== 'granted') {
                target.checked = false;
                toast('Your browser is blocking notifications from this page.', 'error');
            }
        }
        alerts.desktop = target.checked;
        prefs.set('alerts', alerts);
    });

    const whisper = $('whisper');
    whisper.value = prefs.get('whisper', '') || DEFAULT_WHISPER;
    whisper.addEventListener('change', () => {
        const value = whisper.value.trim();
        prefs.set('whisper', value === DEFAULT_WHISPER ? '' : value);
        if (!value) whisper.value = DEFAULT_WHISPER;
        toast('Whisper message saved');
    });

    // ── Colours ──────────────────────────────────────────────

    const presets = $('presets');
    const pickers = [...document.querySelectorAll('[data-color]')];

    function paint() {
        const theme = Theme.read();
        const current = Theme.colors(theme);
        pickers.forEach((picker) => { picker.value = current[picker.dataset.color]; });
        presets.innerHTML = Object.entries(Theme.PRESETS).map(([key, p]) => `<label class="preset" style="background:${p.bg};color:${p.text};color-scheme:${Theme.isDark(p.bg) ? 'dark' : 'light'}">
            <input type="radio" name="preset" value="${key}" ${key === theme.preset ? 'checked' : ''}>
            <span>${p.label}</span>
            <span class="swatches">${[p.accent, p.gold, p.good, p.bad].map((c) => `<i style="background:${c}"></i>`).join('')}</span></label>`).join('');
        $('reset-colors').disabled = !Object.keys(theme.custom).length;
    }
    presets.addEventListener('change', ({ target }) => {
        Theme.save({ preset: target.value, custom: {} });
        paint();
        presets.querySelector(':checked').focus();
    });
    pickers.forEach((picker) => picker.addEventListener('input', () => {
        const theme = Theme.read();
        theme.custom[picker.dataset.color] = picker.value;
        Theme.save(theme);
        $('reset-colors').disabled = false;
    }));
    $('reset-colors').addEventListener('click', () => {
        Theme.save({ preset: Theme.read().preset, custom: {} });
        paint();
    });
    paint();
})();
