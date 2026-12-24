/* Unique BloodBridge Live "Bridge" Request Tracker (SVG) */
window.BB = window.BB || {};

(function (BB) {
  const STAGES = [
    { key: "requested", labelKey: "step_requested", x: 60 },
    { key: "donor_found", labelKey: "step_donor_found", x: 180 },
    { key: "accepted", labelKey: "step_accepted", x: 300 },
    { key: "completed", labelKey: "step_completed", x: 420 }
  ];

  function stageIndex(status) {
    const idx = STAGES.findIndex((s) => s.key === status);
    return idx >= 0 ? idx : 0;
  }

  function render(req) {
    const idx = stageIndex(req.status);
    const t = (k, fb) => (BB.i18n ? BB.i18n.t(k, fb) : fb);
    const progressEnd = STAGES[idx].x;
    const isRejected = req.status === "rejected" || req.status === "cancelled";

    const nodesSvg = STAGES.map((s, i) => {
      const fill = isRejected ? "#9ca3af" : i < idx ? "#15803d" : i === idx ? "#a61c3c" : "#e7d8ce";
      const stroke = i === idx && !isRejected ? "#ffd600" : "#ffffff";
      return `
        <g>
          <circle cx="${s.x}" cy="58" r="${i === idx ? 14 : 11}" fill="${fill}" stroke="${stroke}" stroke-width="3"/>
          <text x="${s.x}" y="62" text-anchor="middle" font-size="11" font-weight="800" fill="${i <= idx ? "#fff" : "#4b5c76"}">${i < idx ? "✓" : i + 1}</text>
        </g>`;
    }).join("");

    const labelsHtml = STAGES.map((s, i) => {
      const cls = isRejected ? "step-lbl" : i < idx ? "step-lbl done" : i === idx ? "step-lbl active" : "step-lbl";
      return `<div class="${cls}">${t(s.labelKey, s.key)}</div>`;
    }).join("");

    const phoneBadge = req.donor_phone_revealed && req.matched_donor_phone
      ? `<span class="badge badge-ok">📞 ${req.matched_donor_phone}</span>`
      : `<span class="badge badge-info">🔒 ${t("phone_hidden", "Hidden until donor accepts")}</span>`;

    const staffBadge = req.staff_confirmed
      ? `<span class="badge badge-teal">✓ ${t("staff_confirmed", "Confirmed by staff")}</span>`
      : `<span class="badge badge-warn">⏳ ${t("pending_staff", "Awaiting staff confirmation")}</span>`;

    const urgClass = req.urgency === "sos" ? "badge-sos" : req.urgency === "urgent" ? "badge-warn" : "badge-info";

    return `
      <article class="bridge-card" data-request-id="${req.request_id}">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px;">
          <div>
            <strong>${req.request_id}</strong> ·
            <span class="badge badge-sos">${req.blood_group}</span>
            <span class="badge ${urgClass}">${(req.urgency || "normal").toUpperCase()}</span>
            <span style="color:var(--text-muted);font-size:0.86rem;">${req.component || "whole_blood"} · ${req.units_needed || 1} unit(s)</span>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">${phoneBadge} ${staffBadge}</div>
        </div>
        <div style="font-size:0.9rem;color:var(--text-muted);margin-bottom:6px;">🏥 ${req.hospital_name || ""} ${req.city ? "· " + req.city : ""}</div>
        <div class="bridge-svg-wrap">
          <svg viewBox="0 0 480 86" width="100%" role="img" aria-label="Live request bridge status: ${req.status}">
            <path d="M22 66 Q240 -8 458 66" fill="none" stroke="#f3dfd5" stroke-width="6" stroke-linecap="round"/>
            <line x1="60" y1="58" x2="420" y2="58" stroke="#e7d8ce" stroke-width="8" stroke-linecap="round"/>
            ${!isRejected ? `<line x1="60" y1="58" x2="${progressEnd}" y2="58" stroke="#a61c3c" stroke-width="8" stroke-linecap="round"/>` : ""}
            <text x="16" y="64" font-size="22" title="Donor">🩸</text>
            <text x="442" y="64" font-size="22" title="Recipient / Hospital">🏥</text>
            ${nodesSvg}
          </svg>
        </div>
        <div class="bridge-steps">${labelsHtml}</div>
      </article>`;
  }

  BB.bridge = { render };
})(window.BB);
