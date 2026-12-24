/* Unique BloodBridge Filling Blood-Bag SVG Inventory Graphics */
window.BB = window.BB || {};

(function (BB) {
  const GROUP_COLORS = {
    "O+": "#d62828", "O-": "#9b111e",
    "A+": "#e85d04", "A-": "#b54500",
    "B+": "#24519a", "B-": "#1a3a70",
    "AB+": "#6d28d9", "AB-": "#4c1d95"
  };

  function renderBag(row, highlightedGroups = []) {
    const pct = Math.max(0, Math.min(100, Number(row.fill_percent || 0)));
    const color = GROUP_COLORS[row.blood_group] || "#a61c3c";
    const innerTop = 26;
    const innerHeight = 68;
    const fillH = Math.round((pct / 100) * innerHeight);
    const fillY = innerTop + (innerHeight - fillH);
    const clipId = `bag-clip-${row.blood_group.replace("+", "p").replace("-", "n")}`;
    const isHighlight = highlightedGroups.includes(row.blood_group);
    const t = (k, fb) => (BB.i18n ? BB.i18n.t(k, fb) : fb);

    return `
      <div class="bag-card ${row.low_stock ? "low-stock" : ""} ${row.near_expiry_units > 0 ? "near-expiry" : ""} ${isHighlight ? "highlight" : ""}" role="region" aria-label="${row.blood_group}: ${row.available_units} units available">
        <svg viewBox="0 0 80 112" width="76" height="106" aria-hidden="true">
          <defs>
            <clipPath id="${clipId}">
              <rect x="14" y="${innerTop}" width="52" height="${innerHeight}" rx="12"/>
            </clipPath>
          </defs>
          <!-- Hanging tab -->
          <rect x="33" y="4" width="14" height="10" rx="4" fill="#cbd5e1"/>
          <circle cx="40" cy="9" r="2.2" fill="#fff"/>
          <!-- Tube -->
          <rect x="37" y="14" width="6" height="12" fill="#94a3b8"/>
          <!-- Bag shell -->
          <rect x="12" y="24" width="56" height="72" rx="14" fill="#f8fafc" stroke="${row.low_stock ? "#c81e1e" : "#94a3b8"}" stroke-width="3"/>
          <!-- Filling liquid -->
          <rect class="bag-wave" x="14" y="${fillY}" width="52" height="${fillH}" fill="${color}" clip-path="url(#${clipId})" opacity="0.9"/>
          <!-- Glass sheen -->
          <rect x="18" y="30" width="7" height="44" rx="3.5" fill="#fff" opacity="0.3"/>
          <!-- Measurement ticks -->
          <line x1="56" y1="42" x2="63" y2="42" stroke="#475569" stroke-width="1.5"/>
          <line x1="56" y1="60" x2="63" y2="60" stroke="#475569" stroke-width="1.5"/>
          <line x1="56" y1="78" x2="63" y2="78" stroke="#475569" stroke-width="1.5"/>
          <!-- Bottom outlet -->
          <rect x="30" y="96" width="6" height="10" rx="2" fill="#94a3b8"/>
          <rect x="44" y="96" width="6" height="10" rx="2" fill="#94a3b8"/>
          <text x="40" y="65" text-anchor="middle" font-size="18" font-weight="900" fill="${pct > 45 ? "#ffffff" : "#16243b"}">${row.blood_group}</text>
        </svg>
        <div class="bag-group">${row.blood_group}</div>
        <div class="bag-units">${row.available_units} ${t("units_label", "units")}</div>
        <div class="bag-badges">
          ${row.low_stock ? `<span class="badge badge-sos">${t("low_stock", "Low Stock")}</span>` : ""}
          ${row.near_expiry_units > 0 ? `<span class="badge badge-warn">⏰ ${row.near_expiry_units} ${t("near_expiry", "Expiring")}</span>` : ""}
          ${isHighlight ? `<span class="badge badge-teal">✓ Compatible</span>` : ""}
        </div>
      </div>`;
  }

  function renderGrid(container, summary, highlightedGroups = []) {
    if (!container || !summary || !summary.blood_groups) return;
    container.innerHTML = summary.blood_groups.map((row) => renderBag(row, highlightedGroups)).join("");
  }

  BB.bloodBag = { renderBag, renderGrid };
})(window.BB);
