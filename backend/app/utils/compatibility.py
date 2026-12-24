"""Blood component compatibility matrix (informational — staff confirm final match)."""

from __future__ import annotations

# RBC / Whole blood: O- is universal donor, AB+ is universal recipient
_RBC_COMPATIBLE_DONORS: dict[str, tuple[str, ...]] = {
    "O-": ("O-",),
    "O+": ("O-", "O+"),
    "A-": ("O-", "A-"),
    "A+": ("O-", "O+", "A-", "A+"),
    "B-": ("O-", "B-"),
    "B+": ("O-", "O+", "B-", "B+"),
    "AB-": ("O-", "A-", "B-", "AB-"),
    "AB+": ("O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"),
}

# Plasma (FFP) uses reverse ABO compatibility (Rh is generally flexible; prefer matched)
_PLASMA_COMPATIBLE_DONORS: dict[str, tuple[str, ...]] = {
    "O-": ("O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"),
    "O+": ("O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"),
    "A-": ("A-", "A+", "AB-", "AB+"),
    "A+": ("A-", "A+", "AB-", "AB+"),
    "B-": ("B-", "B+", "AB-", "AB+"),
    "B+": ("B-", "B+", "AB-", "AB+"),
    "AB-": ("AB-", "AB+"),
    "AB+": ("AB-", "AB+"),
}

COMPONENT_LABELS: dict[str, str] = {
    "whole_blood": "Whole Blood",
    "prbc": "Packed Red Cells (PRBC)",
    "platelets": "Platelets",
    "plasma": "Plasma (FFP)",
    "cryo": "Cryoprecipitate",
}

COMPONENT_SHELF_LIFE_DAYS: dict[str, int] = {
    "whole_blood": 35,
    "prbc": 42,
    "platelets": 5,
    "plasma": 365,
    "cryo": 365,
}


def compatible_donor_groups(recipient_group: str, component: str = "whole_blood") -> tuple[str, ...]:
    """Return compatible donor blood groups for a recipient and blood component."""
    grp = (recipient_group or "").upper().strip()
    comp = (component or "whole_blood").lower().strip()
    if comp in ("plasma", "cryo"):
        return _PLASMA_COMPATIBLE_DONORS.get(grp, ())
    if comp == "platelets":
        # Prefer ABO/Rh compatible; RBC rules are safest baseline pending staff cross-match
        return _RBC_COMPATIBLE_DONORS.get(grp, ())
    return _RBC_COMPATIBLE_DONORS.get(grp, ())


def is_compatible(donor_group: str, recipient_group: str, component: str = "whole_blood") -> bool:
    return (donor_group or "").upper().strip() in compatible_donor_groups(recipient_group, component)


def compatibility_score(donor_group: str, recipient_group: str, component: str = "whole_blood") -> int:
    """Exact group match scores highest (100); compatible alternate scores 75; incompatible 0."""
    d = (donor_group or "").upper().strip()
    r = (recipient_group or "").upper().strip()
    if not is_compatible(d, r, component):
        return 0
    if d == r:
        return 100
    # Same ABO, different Rh or universal
    if d.rstrip("+-") == r.rstrip("+-"):
        return 85
    return 75
