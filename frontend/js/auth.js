/* BloodBridge Auth & Session Helper */
window.BB = window.BB || {};

(function (BB) {
  function roleHome(role) {
    const map = {
      donor: "/pages/donor.html",
      recipient: "/pages/recipient.html",
      hospital: "/pages/hospital.html",
      admin: "/pages/admin.html"
    };
    return map[role] || "/index.html";
  }

  async function getSession() {
    try {
      return await BB.api.get("/api/auth/me");
    } catch (_) {
      return { authenticated: false };
    }
  }

  async function requireRole(allowedRoles) {
    const me = await getSession();
    if (!me.authenticated || (allowedRoles && !allowedRoles.includes(me.user.role))) {
      window.location.href = "/pages/sign-in.html";
      return null;
    }
    return me.user;
  }

  async function signOut() {
    try {
      await BB.api.post("/api/auth/logout", {});
    } finally {
      BB.api.resetCsrf();
      window.location.href = "/index.html";
    }
  }

  BB.auth = { roleHome, getSession, requireRole, signOut };
})(window.BB);
