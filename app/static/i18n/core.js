/* UI language. English is the default; the choice is remembered per browser
   and shared by every page. Locale tables live in i18n/locales/<code>.js and
   register themselves on window.I18N_LOCALES (load them before this file).
   Static markup uses data-i18n / data-i18n-title / data-i18n-aria /
   data-i18n-placeholder (+ optional data-i18n-vars JSON); dynamic text calls
   I18N.t() and re-renders from I18N.onLanguageChange(). Console and
   diagnostics output is deliberately NOT translated. */
(function (root) {
    const LANGUAGES = [
        { code: 'en', name: 'English' },
        { code: 'zh-CN', name: '简体中文' },
        { code: 'ja', name: '日本語' },
        { code: 'ko', name: '한국어' },
        { code: 'es', name: 'Español' },
        { code: 'fr', name: 'Français' },
        { code: 'de', name: 'Deutsch' },
        { code: 'ar', name: 'العربية', dir: 'rtl' }
    ].filter(language => (root.I18N_LOCALES || {})[language.code]);
    const DEFAULT_LANGUAGE = 'en', STORAGE_KEY = 'freddeazy.lang';
    const tables = root.I18N_LOCALES || {}, en = tables.en || {};
    const byCode = new Map(LANGUAGES.map(language => [language.code, language]));
    const listeners = new Set();
    let current = readStored();
    applyDocumentLanguage();

    // localStorage may be missing or throw (private windows); fall back to English.
    function readStored() {
        try { const stored = localStorage.getItem(STORAGE_KEY); return byCode.has(stored) ? stored : DEFAULT_LANGUAGE; }
        catch { return DEFAULT_LANGUAGE; }
    }
    function applyDocumentLanguage() {
        if (typeof document === 'undefined') return;
        document.documentElement.lang = current;
        document.documentElement.dir = byCode.get(current)?.dir || 'ltr';
    }
    function getLanguage() { return current; }
    function setLanguage(code) {
        if (code === current || !byCode.has(code)) return;
        current = code;
        try { localStorage.setItem(STORAGE_KEY, code); } catch {}
        applyDocumentLanguage();
        if (typeof document !== 'undefined') applyTranslations(document);
        for (const listener of listeners) listener(code);
    }
    function onLanguageChange(listener) { listeners.add(listener); return () => listeners.delete(listener); }
    function t(key, vars = {}) {
        const message = (tables[current] || en)[key] ?? en[key];
        if (message === undefined) { console.warn('[i18n] missing key: ' + key); return key; }
        return message.replace(/\{(\w+)\}/g, (match, name) => (name in vars ? String(vars[name]) : match));
    }
    function has(key) { return key in en; }
    function applyTranslations(scope) {
        for (const node of scope.querySelectorAll('[data-i18n],[data-i18n-title],[data-i18n-aria],[data-i18n-placeholder]')) {
            const vars = node.dataset.i18nVars ? JSON.parse(node.dataset.i18nVars) : undefined;
            if (node.dataset.i18n) node.textContent = t(node.dataset.i18n, vars);
            if (node.dataset.i18nTitle) node.title = t(node.dataset.i18nTitle, vars);
            if (node.dataset.i18nAria) node.setAttribute('aria-label', t(node.dataset.i18nAria, vars));
            if (node.dataset.i18nPlaceholder) node.placeholder = t(node.dataset.i18nPlaceholder, vars);
        }
    }
    function createLanguageSelect() {
        const select = document.createElement('select');
        select.className = 'lang-select';
        select.dataset.i18nAria = 'lang.label';
        select.dataset.i18nTitle = 'lang.label';
        for (const language of LANGUAGES) select.append(new Option(language.name, language.code));
        select.value = current;
        select.addEventListener('change', () => setLanguage(select.value));
        onLanguageChange(code => { select.value = code; });
        return select;
    }
    root.I18N = { LANGUAGES, getLanguage, setLanguage, onLanguageChange, t, has, applyTranslations, createLanguageSelect };
    if (typeof document !== 'undefined') document.addEventListener('DOMContentLoaded', () => {
        const slot = document.getElementById('langSlot');
        if (slot) slot.append(createLanguageSelect());
        applyTranslations(document);
    });
})(typeof window === 'undefined' ? globalThis : window);
