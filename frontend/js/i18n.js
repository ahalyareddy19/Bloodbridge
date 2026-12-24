/* BloodBridge Multilingual Loader (loads /locales/<code>.json with English fallback) */
window.BB = window.BB || {};

(function (BB) {
  const SUPPORTED = [
    { code: "te", native: "తెలుగు", eng: "Telugu", speech: "te-IN" },
    { code: "hi", native: "हिन्दी", eng: "Hindi", speech: "hi-IN" },
    { code: "en", native: "English", eng: "English", speech: "en-IN" },
    { code: "ta", native: "தமிழ்", eng: "Tamil", speech: "ta-IN" },
    { code: "kn", native: "ಕನ್ನಡ", eng: "Kannada", speech: "kn-IN" }
  ];

  let _en = {};
  let _dict = {};
  let _lang = localStorage.getItem("bb_lang") || "en";

  async function fetchLocale(code) {
    const res = await fetch(`/locales/${code}.json`);
    if (!res.ok) throw new Error("locale missing");
    return res.json();
  }

  function t(key, fallback = "") {
    return _dict[key] || _en[key] || fallback || key;
  }

  function applyDom(root = document) {
    document.documentElement.lang = _lang;
    root.querySelectorAll("[data-i18n]").forEach((el) => {
      el.textContent = t(el.getAttribute("data-i18n"), el.textContent);
    });
    root.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
      el.setAttribute("placeholder", t(el.getAttribute("data-i18n-placeholder"), el.getAttribute("placeholder")));
    });
    root.querySelectorAll("[data-i18n-aria]").forEach((el) => {
      el.setAttribute("aria-label", t(el.getAttribute("data-i18n-aria"), el.getAttribute("aria-label")));
    });
  }

  async function setLanguage(code, persistRemote = true) {
    const valid = SUPPORTED.find((l) => l.code === code) ? code : "en";
    if (!Object.keys(_en).length) {
      _en = await fetchLocale("en").catch(() => ({}));
    }
    _dict = valid === "en" ? _en : await fetchLocale(valid).catch(() => _en);
    _lang = valid;
    localStorage.setItem("bb_lang", valid);
    applyDom();
    document.dispatchEvent(new CustomEvent("bb:langchange", { detail: { lang: valid } }));
    if (persistRemote && BB.api) {
      BB.api.patch("/api/auth/preferences", { language: valid }).catch(() => {});
    }
    return valid;
  }

  function getSpeechLocale() {
    const found = SUPPORTED.find((l) => l.code === _lang);
    return found ? found.speech : "en-IN";
  }

  BB.i18n = {
    SUPPORTED,
    t,
    applyDom,
    setLanguage,
    getLanguage: () => _lang,
    getSpeechLocale,
    init: () => setLanguage(_lang, false)
  };
})(window.BB);
