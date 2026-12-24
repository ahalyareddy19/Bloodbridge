/* Multilingual text + voice assistant drawer (rule-based now; Bedrock-ready backend) */
window.BB = window.BB || {};

(function (BB) {
  let _drawer = null;
  let _log = null;

  function ensureDrawer() {
    if (_drawer) return _drawer;
    _drawer = document.createElement("aside");
    _drawer.id = "bb-chat-drawer";
    _drawer.className = "chat-drawer";
    _drawer.setAttribute("aria-label", "BloodBridge Assistant");
    _drawer.innerHTML = `
      <div class="chat-head">
        <span>💬 <span data-i18n="chatbot_title">BloodBridge Helper</span></span>
        <button type="button" id="bb-chat-close" class="btn btn-sm btn-outline" style="min-height:32px;padding:2px 8px;color:#fff;border-color:#fff;background:transparent;">✕</button>
      </div>
      <div class="chat-note" data-i18n="chatbot_disclaimer">I do not give medical advice. Speak with blood bank staff for medical questions.</div>
      <div class="chat-log" id="bb-chat-log" aria-live="polite"></div>
      <form class="chat-input-row" id="bb-chat-form">
        <button type="button" id="bb-chat-mic" class="btn btn-sm btn-outline" aria-label="Speak message">🎤</button>
        <input type="text" id="chat-input" data-i18n-placeholder="chatbot_placeholder" placeholder="Ask about stock, signup, or status...">
        <button type="submit" class="btn btn-sm btn-primary" data-i18n="chatbot_send">Send</button>
      </form>`;
    document.body.appendChild(_drawer);
    _log = _drawer.querySelector("#bb-chat-log");

    _drawer.querySelector("#bb-chat-close").addEventListener("click", () => _drawer.classList.remove("open"));
    _drawer.querySelector("#bb-chat-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const inp = _drawer.querySelector("#chat-input");
      const text = inp.value.trim();
      if (!text) return;
      inp.value = "";
      send(text);
    });
    _drawer.querySelector("#bb-chat-mic").addEventListener("click", () => {
      BB.voice && BB.voice.listen((text) => send(text));
    });

    BB.i18n && BB.i18n.applyDom(_drawer);
    // Initial welcome bubble
    send("hello", true);
    return _drawer;
  }

  function addBubble(text, who, actions = []) {
    const div = document.createElement("div");
    div.className = `chat-bubble ${who}`;
    div.textContent = text;
    if (who === "bot") {
      const speakBtn = document.createElement("button");
      speakBtn.type = "button";
      speakBtn.textContent = " 🔊";
      speakBtn.title = "Listen";
      speakBtn.style.cssText = "border:none;background:none;cursor:pointer;font-size:1rem;";
      speakBtn.addEventListener("click", () => BB.voice && BB.voice.speak(text));
      div.appendChild(speakBtn);
    }
    if (actions && actions.length) {
      const chips = document.createElement("div");
      chips.className = "chat-chips";
      actions.forEach((a) => {
        if (a.type === "navigate" || a.type === "call") {
          const link = document.createElement("a");
          link.className = "chat-chip";
          link.href = a.href;
          link.textContent = a.label;
          chips.appendChild(link);
        } else if (a.prompt) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "chat-chip";
          btn.textContent = a.label;
          btn.addEventListener("click", () => send(a.prompt));
          chips.appendChild(btn);
        }
      });
      div.appendChild(chips);
    }
    _log.appendChild(div);
    _log.scrollTop = _log.scrollHeight;
  }

  async function send(text, silentUser = false) {
    ensureDrawer();
    if (!silentUser) addBubble(text, "user");
    try {
      const res = await BB.api.post("/api/chatbot/message", {
        message: text,
        language: BB.i18n ? BB.i18n.getLanguage() : "en"
      });
      addBubble(res.reply, "bot", res.suggested_actions || []);
    } catch (err) {
      addBubble("Assistant is temporarily unavailable. Please call the blood bank.", "bot");
    }
  }

  function toggle() {
    ensureDrawer().classList.toggle("open");
  }

  function openAndSend(text) {
    ensureDrawer().classList.add("open");
    send(text);
  }

  BB.chatbot = { toggle, send, openAndSend };
})(window.BB);
