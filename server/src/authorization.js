import oidc from "express-openid-connect";
import { hosted, defaultTeam } from "./config.js";
import { query } from "./database.js";

export function canAccess(role, method, path) {
  if (role === "owner") return true;
  if (!["tester", "viewer"].includes(role)) return false;
  if (/^\/(members|ai\/check|schedules|secrets)/.test(path)) return false;
  return role === "tester" || ["GET", "HEAD", "OPTIONS"].includes(method);
}

export function installAuthorization(app) {
  if (hosted) {
    if (!process.env.APP_ORIGIN || !process.env.OIDC_OWNER_EMAIL || !process.env.ENCRYPTION_KEY) throw new Error("Hosted mode requires APP_ORIGIN, OIDC_OWNER_EMAIL and ENCRYPTION_KEY.");
    app.use(oidc.auth({ authRequired: false, issuerBaseURL: process.env.OIDC_ISSUER,
      baseURL: process.env.API_BASE_URL, clientID: process.env.OIDC_CLIENT_ID,
      clientSecret: process.env.OIDC_CLIENT_SECRET, secret: process.env.OIDC_SESSION_SECRET,
      authorizationParams: { response_type: "code", scope: "openid profile email" },
      routes: { login: "/login", callback: "/callback", logout: "/logout" } }));
  }
  app.get("/session", async (req, res) => {
    if (!hosted) return res.json({ role: "owner", email: "Local workspace", hosted: false });
    if (!req.oidc?.isAuthenticated()) return res.status(401).json({ errorMessage: "Sign in to BrowserQA.", loginUrl: "/login" });
    try { res.json({ ...await membership(req.oidc.user), hosted: true }); }
    catch { res.status(403).json({ errorMessage: "Ask the workspace owner to invite this verified email address." }); }
  });
  app.use(async (req, res, next) => {
    if (!hosted || req.path === "/health") { req.member = { role: "owner" }; return next(); }
    try {
      if (!req.oidc?.isAuthenticated()) return res.status(401).json({ errorMessage: "Sign in to BrowserQA." });
      req.member = await membership(req.oidc.user);
      if (!canAccess(req.member.role, req.method, req.path)) return res.status(403).json({ errorMessage: "Your role cannot perform this action." });
      next();
    } catch { res.status(403).json({ errorMessage: "This account has no workspace membership." }); }
  });
}

async function membership(user) {
  if (!user?.email || user.email_verified !== true) throw new Error("Verified email required.");
  const email = user.email.toLowerCase();
  if (email === process.env.OIDC_OWNER_EMAIL?.toLowerCase()) {
    await query("INSERT INTO members(team_id,subject,email,role) VALUES($1,$2,$3,'owner') ON CONFLICT(team_id,subject) DO NOTHING", [defaultTeam, user.sub, email]);
  }
  const member = (await query("SELECT subject,email,role FROM members WHERE team_id=$1 AND subject=$2", [defaultTeam, user.sub])).rows[0];
  if (member) return member;
  const invitation = (await query("UPDATE members SET subject=$2 WHERE team_id=$1 AND subject=$3 AND email=$4 RETURNING subject,email,role", [defaultTeam, user.sub, `invite:${email}`, email])).rows[0];
  if (!invitation) throw new Error("Invite required.");
  return invitation;
}
