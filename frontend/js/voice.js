/* Web Speech API: Read Aloud (TTS) & Voice Input / Navigation (STT) */
window.BB = window.BB || {};

(function (BB) {
  let _recognition = null;
  let _isListening = false;

  function speak(text, langOverride = null) {
    if (!("speechSynthesis" in window) || !text) {
      BB.a11y && BB.a11y.announce("Audio reading is not supported on this browser.");
      return false;
    }
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(String(text));
    const targetLang = langOverride || (BB.i18n ? BB.i18n.getSpeechLocale() : "en-IN");
    utter.lang = targetLang;
    utter.rate = 0.92;
    const voices = window.speechSynthesis.getVoices() || [];
    const match = voices.find((v) => v.lang && v.lang.toLowerCase().startsWith(targetLang.slice(0, 2).toLowerCase()));
    if (match) utter.voice = match;
    window.speechSynthesis.speak(utter);
    return true;
  }

  function stopSpeaking() {
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  }

  function readPageInstructions() {
    const custom = document.body.getAttribute("data-speak-key");
    if (custom && BB.i18n) {
      return speak(BB.i18n.t(custom));
    }
    const heading = document.querySelector("h1, h2");
    const step = document.querySelector(".wizard-step.active label, .wizard-step.active h2");
    const text = step
      ? step.innerText
      : heading
      ? `${heading.innerText}. ${BB.i18n ? BB.i18n.t("medical_disclaimer") : ""}`
      : document.title;
    return speak(text);
  }

  function listen(onResult, onStateChange = null) {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
      BB.a11y && BB.a11y.announce("Voice input is not supported in this browser. Try Chrome.");
      return false;
    }
    if (_isListening && _recognition) {
      _recognition.stop();
      return false;
    }
    _recognition = new SR();
    _recognition.lang = BB.i18n ? BB.i18n.getSpeechLocale() : "en-IN";
    _recognition.interimResults = false;
    _recognition.maxAlternatives = 1;

    _recognition.onstart = () => {
      _isListening = true;
      onStateChange && onStateChange(true);
    };
    _recognition.onend = () => {
      _isListening = false;
      onStateChange && onStateChange(false);
    };
    _recognition.onerror = () => {
      _isListening = false;
      onStateChange && onStateChange(false);
    };
    _recognition.onresult = (event) => {
      const transcript = event.results?.[0]?.[0]?.transcript || "";
      if (transcript) onResult(transcript.trim());
    };
    _recognition.start();
    return true;
  }

  function handleVoiceCommand(transcript) {
    const q = transcript.toLowerCase();
    // Focus active input if user is inside a text field wizard step
    const activeInput = document.querySelector(".wizard-step.active input:not([type=checkbox]):not([type=radio]), #chat-input");
    if (q.includes("sos") || q.includes("emergency") || q.includes("అత్యవసర") || q.includes("आपात")) {
      window.location.href = "/pages/guest-search.html#sos";
      return;
    }
    if (q.includes("call") || q.includes("కాల్") || q.includes("कॉल")) {
      const tel = document.querySelector(".a11y-btn.call")?.getAttribute("href");
      if (tel) window.location.href = tel;
      return;
    }
    if (q.includes("donor") || q.includes("దాత") || q.includes("दाता")) {
      window.location.href = "/pages/sign-up-donor.html";
      return;
    }
    if (q.includes("home") || q.includes("హోమ్") || q.includes("होम")) {
      window.location.href = "/index.html";
      return;
    }
    if (q.includes("stock") || q.includes("నిల్వ") || q.includes("स्टॉक")) {
      window.location.href = "/pages/guest-search.html";
      return;
    }
    if (q.includes("sign in") || q.includes("login")) {
      window.location.href = "/pages/sign-in.html";
      return;
    }
    if (activeInput) {
      activeInput.value = transcript;
      activeInput.dispatchEvent(new Event("input", { bubbles: true }));
      BB.a11y && BB.a11y.announce(`Entered: ${transcript}`);
    } else if (BB.chatbot) {
      BB.chatbot.openAndSend(transcript);
    }
  }

  BB.voice = { speak, stopSpeaking, readPageInstructions, listen, handleVoiceCommand };
})(window.BB);
