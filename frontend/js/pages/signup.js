/* Shared One-Question-Per-Screen Wizard Controller for Donor, Recipient & Hospital Sign-Up */
window.initSignupWizard = async function (role) {
  await BB.i18n.init();
  await BB.a11y.mountGlobalChrome();

  const steps = Array.from(document.querySelectorAll(".wizard-step"));
  const progress = document.getElementById("wizard-progress");
  const alertBox = document.getElementById("signup-alert");
  let idx = 0;
  let selectedBg = "";
  let geoCoords = null;

  function renderProgress() {
    progress.innerHTML = steps.map((_, i) => `<span class="${i < idx ? "done" : i === idx ? "active" : ""}"></span>`).join("");
  }

  function showStep(n) {
    idx = Math.max(0, Math.min(steps.length - 1, n));
    steps.forEach((s, i) => s.classList.toggle("active", i === idx));
    renderProgress();
    const label = steps[idx].querySelector("h2, label");
    if (label) BB.a11y.announce(label.innerText);
  }

  function showErr(msg) {
    alertBox.innerHTML = `<div class="toast-msg toast-error">${msg}</div>`;
    BB.voice && BB.voice.speak(msg);
  }

  // Blood group tiles (donor)
  document.querySelectorAll(".bg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".bg-btn").forEach((b) => b.classList.remove("selected"));
      btn.classList.add("selected");
      selectedBg = btn.dataset.bg;
      BB.voice && BB.voice.speak(selectedBg);
    });
  });

  // Next / Back buttons
  document.querySelectorAll("[data-next]").forEach((btn) => btn.addEventListener("click", () => {
    alertBox.innerHTML = "";
    const cur = steps[idx];
    if (cur.dataset.requireBg && !selectedBg) return showErr("Please tap your blood group.");
    const reqInput = cur.querySelector("input[required]");
    if (reqInput && !reqInput.value.trim()) return showErr("Please fill this step before continuing.");
    showStep(idx + 1);
  }));
  document.querySelectorAll("[data-back]").forEach((btn) => btn.addEventListener("click", () => {
    alertBox.innerHTML = "";
    showStep(idx - 1);
  }));

  // Optional consent-gated GPS location capture
  const geoBtn = document.getElementById("btn-get-location");
  if (geoBtn) {
    geoBtn.addEventListener("click", () => {
      const consent = document.getElementById("consent_location");
      if (!consent || !consent.checked) return showErr("Please tick location consent first.");
      if (!navigator.geolocation) return showErr("GPS is not available on this device.");
      geoBtn.textContent = "Locating...";
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          geoCoords = { lat: pos.coords.latitude, lng: pos.coords.longitude };
          geoBtn.textContent = `✓ Location saved (${geoCoords.lat.toFixed(3)}, ${geoCoords.lng.toFixed(3)})`;
        },
        () => { geoBtn.textContent = "📍 Use My Location"; showErr("Could not read location; you can continue with city."); }
      );
    });
  }

  document.getElementById("signup-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    alertBox.innerHTML = "";
    const payload = {
      name: document.getElementById("name")?.value.trim(),
      phone: document.getElementById("phone")?.value.trim(),
      email: document.getElementById("email")?.value.trim(),
      password: document.getElementById("password")?.value,
      city: document.getElementById("city")?.value.trim(),
      license_id: document.getElementById("license_id")?.value.trim(),
      organization_name: document.getElementById("name")?.value.trim(),
      blood_group: selectedBg,
      last_donation_date: document.getElementById("last_donation_date")?.value || "",
      consent_location: !!document.getElementById("consent_location")?.checked,
      consent_health: !!document.getElementById("consent_health")?.checked,
      sms_consent: !!document.getElementById("sms_consent")?.checked,
      language: BB.i18n.getLanguage()
    };
    if (geoCoords && payload.consent_location) {
      payload.lat = geoCoords.lat;
      payload.lng = geoCoords.lng;
    }
    try {
      const res = await BB.api.post(`/api/auth/signup/${role}`, payload);
      window.location.href = BB.auth.roleHome(res.user.role);
    } catch (err) {
      showErr(err.message);
    }
  });

  showStep(0);
};
