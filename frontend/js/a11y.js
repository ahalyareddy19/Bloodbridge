/* Accessibility controls, persistent SOS/Call/Speaker/Mic/Chat bar, PWA SW & demo banner */
window.BB = window.BB || {};

(function (BB) {
  function applySavedPrefs() {
    if (localStorage.getItem("bb_hc") === "1") document.documentElement.classList.add("high-contrast");
    if (localStorage.getItem("bb_lt") === "1") document.documentElement.classList.add("large-text");
  }

  function toggleHighContrast() {
    const on = document.documentElement.classList.toggle("high-contrast");
    localStorage.setItem("bb_hc", on ? "1" : "0");
    BB.api && BB.api.patch("/api/auth/preferences", { high_contrast: on }).catch(() => {});
    announce(on ? "High contrast enabled" : "High contrast disabled");
  }

  function toggleLargeText() {
    const on = document.documentElement.classList.toggle("large-text");
    localStorage.setItem("bb_lt", on ? "1" : "0");
    BB.api && BB.api.patch("/api/auth/preferences", { large_text: on }).catch(() => {});
    announce(on ? "Large text enabled" : "Normal text size");
  }

  function announce(msg) {
    let region = document.getElementById("bb-live-region");
    if (!region) {
      region = document.createElement("div");
      region.id = "bb-live-region";
      region.className = "sr-only";
      region.setAttribute("aria-live", "polite");
      document.body.appendChild(region);
    }
    region.textContent = msg;
  }

  async function mountGlobalChrome() {
    applySavedPrefs();
    const cfg = BB.api ? await BB.api.getConfig() : { blood_bank_phone: "+914012345678", demo_mode: false };

    if (cfg.demo_mode && !document.getElementById("bb-demo-banner")) {
      const b = document.createElement("div");
      b.id = "bb-demo-banner";
      b.className = "banner-demo";
      b.setAttribute("data-i18n", "demo_banner");
      b.textContent = BB.i18n ? BB.i18n.t("demo_banner") : "Demo Mode: Local data & simulated SMS/OTP.";
      document.body.prepend(b);
    }

    if (!document.getElementById("bb-a11y-bar")) {
      const bar = document.createElement("nav");
      bar.id = "bb-a11y-bar";
      bar.className = "a11y-bar";
      bar.setAttribute("aria-label", "Emergency and accessibility actions");
      bar.innerHTML = `
        <div class="a11y-bar-inner">
          <a class="a11y-btn sos" href="/pages/guest-search.html#sos" aria-label="SOS Blood Emergency">
            <span class="ico">🆘</span>
            <span data-i18n="sos_blood">SOS Blood</span>
          </a>
          <a class="a11y-btn call" href="tel:${cfg.blood_bank_phone}" aria-label="Call blood bank">
            <span class="ico">📞</span>
            <span data-i18n="call_blood_bank">Call</span>
          </a>
          <button type="button" class="a11y-btn" id="bb-speak-btn" aria-label="Read screen instructions aloud">
            <span class="ico">🔊</span>
            <span data-i18n="speak_page">Listen</span>
          </button>
          <button type="button" class="a11y-btn" id="bb-mic-btn" aria-label="Voice input">
            <span class="ico">🎤</span>
            <span data-i18n="voice_input">Voice</span>
          </button>
          <button type="button" class="a11y-btn" id="bb-chat-toggle" aria-label="Open assistant chat">
            <span class="ico">💬</span>
            <span data-i18n="chatbot_title">Helper</span>
          </button>
        </div>`;
      document.body.appendChild(bar);

      document.getElementById("bb-speak-btn").addEventListener("click", () => BB.voice && BB.voice.readPageInstructions());
      const micBtn = document.getElementById("bb-mic-btn");
      micBtn.addEventListener("click", () => {
        BB.voice && BB.voice.listen(
          (text) => BB.voice.handleVoiceCommand(text),
          (listening) => micBtn.classList.toggle("listening", listening)
        );
      });
      document.getElementById("bb-chat-toggle").addEventListener("click", () => BB.chatbot && BB.chatbot.toggle());
    }

    // Bind any topbar a11y toggles
    document.querySelectorAll("[data-toggle-hc]").forEach((el) => el.addEventListener("click", toggleHighContrast));
    document.querySelectorAll("[data-toggle-lt]").forEach((el) => el.addEventListener("click", toggleLargeText));
    document.querySelectorAll("[data-speak-text]").forEach((el) => {
      el.addEventListener("click", () => BB.voice && BB.voice.speak(el.getAttribute("data-speak-text")));
    });

    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
    BB.i18n && BB.i18n.applyDom();
  }

  BB.a11y = { applySavedPrefs, toggleHighContrast, toggleLargeText, announce, mountGlobalChrome };
})(window.BB);
