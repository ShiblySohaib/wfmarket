/* Loaded in <head> so colours are set before the first paint. */
(function () {
    'use strict';

    const PRESETS = {
        graphite: { label: 'Graphite', bg: '#15181d', surface: '#1d2127', text: '#e7e9ec', accent: '#7ea6e6', gold: '#dcb56a', good: '#74c296', bad: '#e5847c' },
        ember:    { label: 'Ember',    bg: '#1a1615', surface: '#241f1d', text: '#efe8e3', accent: '#e39a70', gold: '#dcc07a', good: '#91bd86', bad: '#e27d7d' },
        lagoon:   { label: 'Lagoon',   bg: '#0f1b1d', surface: '#162628', text: '#e2ecea', accent: '#63bcb2', gold: '#d8bd78', good: '#8ecb7f', bad: '#e88b7d' },
        orokin:   { label: 'Orokin',   bg: '#f2f0ea', surface: '#fffefb', text: '#27251f', accent: '#2f6490', gold: '#8a5f0f', good: '#2b7549', bad: '#b03f36' },
    };
    const KEY = 'wfm-theme';

    function read() {
        try {
            const saved = JSON.parse(localStorage.getItem(KEY)) || {};
            const preset = Object.hasOwn(PRESETS, saved.preset) ? saved.preset : 'graphite';
            return { preset, custom: saved.custom || {} };
        } catch {
            return { preset: 'graphite', custom: {} };
        }
    }

    function isDark(hex) {
        const [r, g, b] = [1, 3, 5].map((i) => {
            const c = parseInt(hex.slice(i, i + 2), 16) / 255;
            return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
        });
        return 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.18;
    }

    function colors(theme = read()) {
        const { label, ...base } = PRESETS[theme.preset];
        return { ...base, ...theme.custom };
    }

    function apply() {
        const current = colors();
        const root = document.documentElement.style;
        Object.entries(current).forEach(([name, value]) => root.setProperty(`--${name}`, value));
        root.setProperty('--on-accent', isDark(current.accent) ? '#ffffff' : '#14161a');
        root.setProperty('color-scheme', isDark(current.bg) ? 'dark' : 'light');
    }

    function save(theme) {
        localStorage.setItem(KEY, JSON.stringify(theme));
        apply();
    }

    window.Theme = { PRESETS, isDark, read, colors, save };
    apply();
    window.addEventListener('storage', (event) => { if (event.key === KEY) apply(); });
})();
