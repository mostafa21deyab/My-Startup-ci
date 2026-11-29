// The one header and its switches, shared by every page in the concept design (#95): theme (dark by default) and
// language (EN/DE), each remembered on this device; the page's own UI words in both languages; numbers in the
// viewer's format. Loaded in <head>, so the page paints in the chosen theme at once. A page takes the EN/DE switch
// with data-languages on <html>; without it the page stays English.
// Server-written texts (state labels, deviations, warnings) come from the API and follow its language (#96).
window.Embodiq = window.Embodiq || {};
(function (E) {
  'use strict';
  var THEME_KEY = 'embodiq-theme', LANGUAGE_KEY = 'embodiq-language'; // the Workspace's language key too (#55)
  var LANGUAGES = ['en', 'de'];
  var root = document.documentElement;
  var multilingual = root.hasAttribute('data-languages');
  var WORDS = {
    en: {main: 'Main', live: 'Live', navInvestigate: 'Investigate', workspace: 'Workspace', loading: 'Loading…', utc: 'Times in UTC',
         readOnly: 'Read-only', language: 'Language', dark: 'Dark', light: 'Light',
         themeAria: function (now, next) { return 'Theme: ' + now + '. Switch to ' + next; },
         themeName: function (theme) { return theme; }},
    de: {main: 'Hauptmenü', live: 'Live', navInvestigate: 'Untersuchen', workspace: 'Arbeitsbereich', loading: 'Lädt…', utc: 'Zeiten in UTC',
         readOnly: 'Nur lesen', language: 'Sprache', dark: 'Dunkel', light: 'Hell',
         themeAria: function (now, next) { return 'Design: ' + now + '. Zu ' + next + ' wechseln'; },
         themeName: function (theme) { return theme === 'dark' ? 'dunkel' : 'hell'; }}
  };
  var listeners = [];

  function stored(key) {
    try { return localStorage.getItem(key); } catch (e) { return null; }
  }
  function keep(key, value) {
    try { localStorage.setItem(key, value); } catch (e) { /* not kept: private window or storage blocked */ }
  }
  var picked = stored(LANGUAGE_KEY);
  var language = multilingual && LANGUAGES.indexOf(picked) >= 0 ? picked : 'en';
  root.lang = language;

  // A UI word in the viewer's language (English when the page has no German for it); a function word takes args.
  function t(key) {
    var word = key in WORDS[language] ? WORDS[language][key] : WORDS.en[key];
    if (typeof word === 'function') return word.apply(null, [].slice.call(arguments, 1));
    return word == null ? key : word;
  }
  // A page's own words: {en: {...}, de: {...}}.
  function words(dictionary) {
    LANGUAGES.forEach(function (code) {
      Object.keys(dictionary[code] || {}).forEach(function (key) { WORDS[code][key] = dictionary[code][key]; });
    });
  }
  // A number in the viewer's format: 1,234.5 in English, 1.234,5 in German.
  function num(value, digits) {
    return new Intl.NumberFormat(language === 'de' ? 'de-DE' : 'en-US',
      {minimumFractionDigits: digits || 0, maximumFractionDigits: digits || 0}).format(value);
  }

  // Static words in the page: data-t (text), data-t-title and data-t-aria (attributes).
  function wordsInPage() {
    document.querySelectorAll('[data-t]').forEach(function (n) { n.textContent = t(n.dataset.t); });
    document.querySelectorAll('[data-t-title]').forEach(function (n) { n.title = t(n.dataset.tTitle); });
    document.querySelectorAll('[data-t-aria]').forEach(function (n) { n.setAttribute('aria-label', t(n.dataset.tAria)); });
    document.querySelectorAll('.lang-switch [data-lang]').forEach(function (button) {
      button.setAttribute('aria-pressed', String(button.dataset.lang === language));
    });
    theme(root.dataset.theme);
  }

  function theme(next) {
    root.dataset.theme = next;
    document.querySelectorAll('.theme-switch').forEach(function (button) {
      var other = next === 'dark' ? 'light' : 'dark';
      button.textContent = t(next);
      button.setAttribute('aria-label', t('themeAria', t('themeName', next), t('themeName', other)));
    });
  }
  theme(stored(THEME_KEY) === 'light' ? 'light' : 'dark');

  // `remember`: the viewer picked it (kept on this device); otherwise the site's default language.
  // A pick wins: the site's default, if it arrives after one, is not applied (a slow /api/languages once undid it).
  var chosen = false;
  function setLanguage(code, remember) {
    if (LANGUAGES.indexOf(code) < 0 || (!remember && chosen)) return;
    if (remember) { chosen = true; keep(LANGUAGE_KEY, code); }
    if (code === language) return;
    language = code;
    root.lang = code;
    wordsInPage();
    listeners.forEach(function (listener) { listener(code); });
  }

  // The one header: <header class="top" data-page="live"></header>. Investigate (data-page="investigate") is one
  // change of one machine, so it is in the nav only while open; the Live link keeps the board filter (?f=).
  function header(node) {
    var page = node.dataset.page, filter = new URLSearchParams(location.search).get('f');
    var link = function (href, key, current) {
      return '<a href="' + href + '" data-t="' + key + '"' + (current ? ' aria-current="page"' : '') + '></a>';
    };
    var live = '/live' + (filter ? '?f=' + encodeURIComponent(filter) : '');
    node.innerHTML = '<span class="brand">Embod<span>iq</span></span>' +
      '<nav class="nav" data-t-aria="main">' + link(live, 'live', page === 'live') +
      (page === 'investigate' ? link((location.pathname + location.search).replace(/&/g, '&amp;').replace(/"/g, '&quot;'),
                                     'navInvestigate', true) : '') +
      link('/?view=incidents', 'workspace', page === 'workspace') + '</nav>' +
      '<div class="meta"><span id="updated" aria-live="polite"></span><span data-t="utc"></span>' +
      // the Workspace records team actions, so it is the one page that is not read-only (#100)
      (page === 'workspace' ? '' : '<span class="tag" data-t="readOnly"></span>') +
      '<button type="button" class="theme-switch"></button>' +
      (multilingual ? '<div class="lang-switch" role="group" data-t-aria="language">' + LANGUAGES.map(function (code) {
        return '<button type="button" data-lang="' + code + '" lang="' + code + '">' + code.toUpperCase() + '</button>';
      }).join('') + '</div>' : '') + '</div>';
    node.querySelector('#updated').textContent = t('loading');
  }

  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('header.top[data-page]').forEach(header);
    wordsInPage();
    document.querySelectorAll('.theme-switch').forEach(function (button) {
      button.addEventListener('click', function () {
        var next = root.dataset.theme === 'dark' ? 'light' : 'dark';
        keep(THEME_KEY, next);
        theme(next);
      });
    });
    document.querySelectorAll('.lang-switch [data-lang]').forEach(function (button) {
      button.addEventListener('click', function () {
        setLanguage(button.dataset.lang, true);
        wordsInPage();
      });
    });
    // No choice kept on this device yet: the site's default language, as the Workspace does (#55).
    if (multilingual && LANGUAGES.indexOf(picked) < 0) {
      fetch('/api/languages', {cache: 'no-store'}).then(function (response) { return response.ok ? response.json() : null; })
        .then(function (languages) { if (languages) setLanguage(languages.site, false); })
        .catch(function () { /* unreachable: stay in English; the page says so itself */ })
        .then(settle);
    } else {
      settle();
    }
  });
  // Settled once the viewer's language is known (their pick, or the site's default): a page that fetches words
  // from the server waits for it, so a new viewer never sees a first answer in the wrong language (#100).
  var settle;
  E.ready = new Promise(function (resolve) { settle = resolve; });

  E.t = t;
  E.words = words;
  E.num = num;
  E.language = function () { return language; };
  // The language picked on this device when the page loaded, or null (the site's default then arrives as a switch).
  E.keptLanguage = function () { return multilingual && LANGUAGES.indexOf(picked) >= 0 ? picked : null; };
  E.onLanguage = function (listener) { listeners.push(listener); };
})(window.Embodiq);
