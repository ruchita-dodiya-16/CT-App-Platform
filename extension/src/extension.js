/**
 * CognitivTrust — VS Code / Cursor Extension
 *
 * Browser-based OAuth login flow:
 *   1. Generate random nonce
 *   2. Open browser to frontend /auth?ide_nonce=...&ide=...
 *   3. Frontend completes via POST /v1/plugins/{ide}/setup/complete
 *   4. Poll GET /v1/plugins/{ide}/setup/poll?nonce=... for JWT
 *   5. Fetch hooks: GET /v1/plugins/{ide}/hooks or GET /v1/plugins/ide/all-hooks
 *   6. Store JWT, auto-configure MCP + hooks
 *   7. POST /v1/plugins/{ide}/heartbeat (interval); POST /v1/plugins/{ide}/token/refresh
 */
const vscode = require("vscode");
const crypto = require("crypto");
const fs = require("fs");
const path = require("path");
const os = require("os");
const { configureIDE, removeIDEConfig, getMcpToken, getMcpConfigUrl, mcpEndpointUrl } = require("./ide_config");
const { version: EXTENSION_VERSION } = require("../package.json");

const SECRET_KEY = "ctrust.jwt";
const POLL_INTERVAL_MS = 2000;
const POLL_TIMEOUT_MS = 300000;
const HEARTBEAT_INTERVAL_MS = 5 * 60 * 1000;
const TOKEN_REFRESH_INTERVAL_MS = 5 * 60 * 1000;
const SHOWN_WELCOME_KEY = "ctrust.shownWelcome";
const NOTIFICATION_FILE = path.join(os.tmpdir(), "cognitivtrust-notifications.jsonl");

/**
 * Decide whether to skip TLS certificate verification for a given URL.
 * Auto-bypasses for localhost/127.0.0.1 only.
 * Everything else requires ctrust.allowInsecureTLS to be enabled in settings.
 */
function shouldBypassTLS(url) {
  try {
    const parsed = new URL(url);
    const h = parsed.hostname;
    if (h === "localhost" || h === "127.0.0.1") return true;
  } catch {
    // fall through
  }
  try {
    return vscode.workspace.getConfiguration("ctrust").get("allowInsecureTLS", false);
  } catch {
    return false;
  }
}

async function safeFetch(url, options = {}) {
  const disableTLS = shouldBypassTLS(url);
  const originalValue = process.env.NODE_TLS_REJECT_UNAUTHORIZED;

  if (disableTLS) {
    process.env.NODE_TLS_REJECT_UNAUTHORIZED = "0";
  }

  try {
    let resp = await fetch(url, { ...options, redirect: "manual" });

    let redirectCount = 0;
    while ((resp.status === 301 || resp.status === 302 || resp.status === 307 || resp.status === 308) && redirectCount < 5) {
      const location = resp.headers.get("location");
      if (!location) break;

      const redirectUrl = new URL(location, url).toString();
      console.log(`[CognitivTrust] Following redirect (${resp.status}): ${redirectUrl}`);

      if (shouldBypassTLS(redirectUrl)) {
        process.env.NODE_TLS_REJECT_UNAUTHORIZED = "0";
      }

      let redirectOpts = { ...options, redirect: "manual" };
      if (resp.status === 301 || resp.status === 302) {
        redirectOpts = { headers: options.headers, redirect: "manual" };
      }

      resp = await fetch(redirectUrl, redirectOpts);
      redirectCount++;
    }

    return resp;
  } finally {
    if (originalValue !== undefined) {
      process.env.NODE_TLS_REJECT_UNAUTHORIZED = originalValue;
    } else {
      delete process.env.NODE_TLS_REJECT_UNAUTHORIZED;
    }
  }
}

/**
 * Build a full URL from a base URL and path.
 *
 * Handles path prefixes properly:
 *   baseUrl = "https://localhost/api"        → https://localhost/api/v1/…
 *   baseUrl = "https://api.example.com"      → https://api.example.com/v1/…
 */
function buildUrl(baseUrl, urlPath) {
  const cleanPath = urlPath.startsWith("/") ? urlPath : `/${urlPath}`;
  try {
    const base = new URL(baseUrl);
    const prefix = base.pathname.replace(/\/+$/, "");
    return new URL(`${prefix}${cleanPath}`, base.origin).toString();
  } catch (_) {
    // Fallback for invalid URLs — just concatenate
    const cleanBase = baseUrl.replace(/\/+$/, "");
    return `${cleanBase}${cleanPath}`;
  }
}

let statusBarItem;
let heartbeatTimer;
let tokenRefreshTimer;
let notificationWatcher;
let _lastMcpSyncWarningAt = 0;

async function activate(context) {
  statusBarItem = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 100);
  statusBarItem.command = "ctrust.status";
  context.subscriptions.push(statusBarItem);

  context.subscriptions.push(
    vscode.commands.registerCommand("ctrust.login", () => loginFlow(context)),
    vscode.commands.registerCommand("ctrust.logout", () => logoutFlow(context)),
    vscode.commands.registerCommand("ctrust.status", () => showStatus(context)),
    vscode.commands.registerCommand("ctrust.configure", () => manualConfigure(context)),
    vscode.commands.registerCommand("ctrust.welcome", () => showWelcomeOrStatus(context)),
    vscode.commands.registerCommand("ctrust.showNotification", showExtensionNotification),
  );

  context.subscriptions.push(
    vscode.workspace.onDidChangeConfiguration(async (e) => {
      if (!e.affectsConfiguration("ctrust")) return;
      const jwt = await context.secrets.get(SECRET_KEY);
      if (!jwt) return;

      console.log("[CognitivTrust] Settings changed — reconfiguring IDE…");
      try {
        await applyConfigure(context, jwt);
        vscode.window.showInformationMessage(
          "CognitivTrust: Settings updated — IDE configuration refreshed. " +
            "You may need to toggle the MCP server off/on in Cursor Settings → Tools & MCPs.",
        );
      } catch (err) {
        console.error(`[CognitivTrust] Reconfigure after settings change failed: ${err.message}`);
      }
    }),
  );

  const jwt = await context.secrets.get(SECRET_KEY);
  if (jwt) {
    await applyConfigure(context, jwt);
    updateStatusBar(true);
    startBackgroundTasks(context);
    // Verify mcp.json is consistent with the stored JWT right away.
    syncMcpConfig(context);
  } else {
    updateStatusBar(false);
    promptLogin(context);
  }
}

// ── Welcome page (WebView) ────────────────────────

function showWelcomePage(context) {
  const panel = vscode.window.createWebviewPanel(
    "cognitivtrustWelcome",
    "CognitivTrust",
    vscode.ViewColumn.One,
    { enableScripts: true },
  );

  panel.webview.html = getWelcomeHtml();

  panel.webview.onDidReceiveMessage(async (msg) => {
    if (msg.command === "login") {
      await vscode.commands.executeCommand("ctrust.login");
      panel.dispose();
    } else if (msg.command === "learnMore") {
      vscode.env.openExternal(vscode.Uri.parse("https://cognitivtrust.com"));
    }
  });
}

function getWelcomeHtml() {
  return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<style>
  @import url('https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@600;700;800&family=Outfit:wght@400;500;600&display=swap');

  :root {
    --bg: #06060b;
    --surface: #0f0f1a;
    --surface-hover: #141428;
    --border: #1e1e35;
    --border-hover: #2a2a4a;
    --text: #e4e4f0;
    --text2: #9494b0;
    --accent: #6366f1;
    --accent-hover: #818cf8;
    --accent-glow: rgba(99, 102, 241, 0.25);
    --cyan: #22d3ee;
    --emerald: #34d399;
    --red: #DE6161;
  }

  * { box-sizing: border-box; }

  body {
    font-family: 'Outfit', var(--vscode-font-family, system-ui, sans-serif);
    color: var(--text);
    background: var(--bg);
    padding: 40px 48px 64px;
    max-width: 820px;
    margin: 0 auto;
    line-height: 1.65;
    -webkit-font-smoothing: antialiased;
  }

  h1, h2, h3 { font-family: 'Space Grotesk', sans-serif; }

  /* ── Brand header ── */
  .brand { display: flex; align-items: center; gap: 20px; margin-bottom: 12px; }
  .brand svg { flex-shrink: 0; filter: drop-shadow(0 0 14px rgba(222, 97, 97, 0.45)); }
  h1 { font-size: 36px; margin: 0; font-weight: 800; letter-spacing: -1px; color: #fff; }
  .tagline { font-size: 17px; color: var(--text2); margin: 4px 0 36px; line-height: 1.5; }

  /* ── Benefit cards ── */
  .benefits { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 28px; }
  .benefit {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 20px 22px;
    transition: border-color 0.2s, background 0.2s;
  }
  .benefit:hover { border-color: var(--border-hover); background: var(--surface-hover); }
  .benefit-icon { font-size: 22px; margin-bottom: 8px; }
  .benefit h3 { font-size: 14px; font-weight: 700; margin: 0 0 6px; color: #fff; }
  .benefit p { font-size: 13px; color: var(--text2); margin: 0; line-height: 1.55; }

  /* ── CTA section ── */
  .cta-section {
    background: linear-gradient(135deg, rgba(99,102,241,0.12) 0%, rgba(34,211,238,0.06) 100%);
    border: 1px solid rgba(99,102,241,0.3);
    border-radius: 14px;
    padding: 32px 36px;
    margin-bottom: 20px;
    text-align: center;
  }
  .cta-section h2 { font-size: 22px; margin: 0 0 8px; color: #fff; }
  .cta-section p { font-size: 15px; color: var(--text2); margin: 0 0 24px; }

  .steps { display: flex; align-items: center; justify-content: center; gap: 0; margin-bottom: 28px; flex-wrap: wrap; }
  .step { display: flex; align-items: center; gap: 8px; }
  .step-num {
    width: 28px; height: 28px;
    background: var(--accent);
    border-radius: 50%;
    display: flex; align-items: center; justify-content: center;
    font-size: 13px; font-weight: 700; color: #fff; flex-shrink: 0;
  }
  .step-label { font-size: 13px; color: var(--text2); white-space: nowrap; }
  .step-arrow { color: var(--border-hover); font-size: 18px; margin: 0 10px; }

  .btn-primary {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    padding: 14px 36px;
    font-size: 16px;
    font-weight: 600;
    font-family: 'Outfit', sans-serif;
    color: #fff;
    background: var(--accent);
    border: none;
    border-radius: 8px;
    cursor: pointer;
    transition: all 0.2s;
    width: 100%;
    max-width: 320px;
  }
  .btn-primary:hover {
    background: var(--accent-hover);
    box-shadow: 0 0 28px var(--accent-glow);
    transform: translateY(-2px);
  }

  .btn-secondary {
    display: inline-block;
    margin-top: 14px;
    font-size: 13px;
    color: var(--text2);
    text-decoration: none;
    cursor: pointer;
    background: none;
    border: none;
    font-family: 'Outfit', sans-serif;
    padding: 4px 8px;
    border-radius: 4px;
    transition: color 0.15s;
  }
  .btn-secondary:hover { color: var(--text); }

  /* ── Trust strip ── */
  .trust {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
    justify-content: center;
    margin-top: 4px;
  }
  .trust-item {
    font-size: 12px;
    color: var(--text2);
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 20px;
    padding: 5px 12px;
    display: flex;
    align-items: center;
    gap: 5px;
  }

  .footer { margin-top: 44px; font-size: 12px; color: var(--text2); text-align: center; opacity: 0.5; }
  .footer a { color: var(--text2); text-decoration: none; }
  .footer a:hover { color: var(--text); }
</style>
</head>
<body>
  <div class="brand">
    <svg width="52" height="52" viewBox="0 0 440 440" fill="none" xmlns="http://www.w3.org/2000/svg">
      <path d="M210.136 112.794L213.43 116.019C227.02 129.331 249.131 129.331 262.67 116.019L318.391 61.44C331.982 48.128 331.982 26.4704 318.391 13.2096L315.098 9.984C301.508 -3.328 279.397 -3.328 265.858 9.984L210.136 64.5632C196.546 77.8752 196.546 99.5328 210.136 112.794ZM246.204 99.84C241.709 104.243 234.443 104.192 230 99.84L226.707 96.6144C222.263 92.2624 222.211 85.0944 226.707 80.7424L282.428 26.1632C286.924 21.76 294.19 21.8112 298.633 26.1632L301.926 29.3888C306.369 33.7408 306.421 40.9088 301.926 45.2608L246.204 99.84Z" fill="#DE6161"/>
      <path d="M175.997 40.0385L172.704 36.8129C159.113 23.5009 137.002 23.5009 123.464 36.8129L44.4289 114.227C30.8382 127.539 30.8382 149.197 44.4289 162.458L47.722 165.683C61.3127 178.995 83.4237 178.995 96.9621 165.683L175.997 88.2689C189.588 74.9569 189.588 53.2993 175.997 40.0385ZM64.1876 149.504L60.8945 146.278C56.4514 141.926 56.3991 134.758 60.8945 130.406L139.93 52.9921C144.425 48.5889 151.691 48.6401 156.134 52.9921L159.427 56.2177C163.87 60.5697 163.922 67.7377 159.427 72.0897L80.3919 149.504C75.8965 153.907 68.6307 153.856 64.1876 149.504Z" fill="#DE6161"/>
      <path d="M194.295 191.181C211.858 198.912 235.851 209.459 257.387 188.365L391.307 57.1907C395.855 52.7363 395.855 45.4659 391.307 41.0115C386.76 36.5571 379.337 36.5571 374.789 41.0115L240.869 172.186C231.669 181.197 222.94 178.688 203.86 170.291C187.186 162.97 164.343 152.883 144.636 172.186L107.21 208.845C93.828 201.728 76.7874 204.032 65.9148 214.682L10.193 269.261C-3.39767 282.573 -3.39767 304.231 10.193 317.491L13.4861 320.717C27.0768 334.029 49.1878 334.029 62.7262 320.717L118.448 266.138C129.687 255.13 131.83 238.08 123.884 224.819L161.102 188.365C168.263 181.351 175.32 182.835 194.242 191.181H194.295ZM30.0563 304.589L26.7632 301.363C22.3201 297.011 22.3201 289.843 26.7632 285.491L82.485 230.912C86.9804 226.509 94.2462 226.56 98.6893 230.912L101.982 234.138C106.426 238.49 106.478 245.658 101.982 250.01L46.2606 304.589C41.7652 308.992 34.4994 308.941 30.0563 304.589Z" fill="#DE6161"/>
      <path d="M229.317 326.656L226.024 323.43C212.433 310.118 190.322 310.118 176.783 323.43L121.062 378.009C107.471 391.321 107.471 412.979 121.062 426.24L124.355 429.465C137.945 442.777 160.056 442.777 173.595 429.465L229.317 374.886C242.907 361.574 242.907 339.916 229.317 326.656ZM193.249 339.609C197.745 335.206 205.01 335.257 209.453 339.609L212.747 342.835C217.19 347.187 217.242 354.355 212.747 358.707L157.025 413.286C152.529 417.689 145.264 417.638 140.82 413.286L137.527 410.06C133.084 405.708 133.032 398.54 137.527 394.188L193.249 339.609Z" fill="#DE6161"/>
      <path d="M395.071 276.992L391.778 273.766C378.187 260.454 356.076 260.454 342.538 273.766L263.503 351.18C249.912 364.492 249.912 386.15 263.503 399.411L266.796 402.636C280.386 415.948 302.497 415.948 316.036 402.636L395.071 325.222C408.662 311.91 408.662 290.252 395.071 276.992ZM378.553 309.043L299.518 386.457C295.023 390.86 287.757 390.809 283.314 386.457L280.02 383.232C275.577 378.88 275.525 371.712 280.02 367.36L359.056 289.945C363.551 285.542 370.817 285.593 375.26 289.945L378.553 293.171C382.996 297.523 383.048 304.691 378.553 309.043Z" fill="#DE6161"/>
      <path d="M294.812 267.264L332.238 230.605C345.62 237.721 362.661 235.417 373.533 224.768L429.255 170.189C442.846 156.877 442.846 135.219 429.255 121.958L425.962 118.733C412.371 105.421 390.26 105.421 376.722 118.733L321 173.312C309.761 184.32 307.618 201.369 315.564 214.63L278.346 251.085C271.185 258.099 264.128 256.614 245.206 248.269C227.642 240.537 203.65 229.99 182.114 251.085L48.193 382.259C43.6453 386.713 43.6453 393.984 48.193 398.438C52.7406 402.893 60.1632 402.893 64.7109 398.438L198.631 267.264C207.831 258.253 216.561 260.761 235.64 269.158C252.315 276.48 275.157 286.566 294.864 267.264H294.812ZM340.811 208.589L337.518 205.363C333.075 201.011 333.022 193.843 337.518 189.491L393.24 134.912C397.735 130.509 405.001 130.56 409.444 134.912L412.737 138.137C417.18 142.489 417.18 149.657 412.737 154.009L357.015 208.589C352.52 212.992 345.254 212.941 340.811 208.589Z" fill="#DE6161"/>
    </svg>
    <h1>CognitivTrust</h1>
  </div>
  <p class="tagline">Your AI coding assistant is powerful. CognitivTrust makes sure it's also safe.</p>

  <div class="benefits">
    <div class="benefit">
      <div class="benefit-icon">&#x1F6E1;</div>
      <h3>Catch risky actions instantly</h3>
      <p>Dangerous AI commands and file changes are blocked before they execute — automatically.</p>
    </div>
    <div class="benefit">
      <div class="benefit-icon">&#x1F50D;</div>
      <h3>Smarter pull request reviews</h3>
      <p>Security insights surface on every PR so your team catches issues before they merge.</p>
    </div>
    <div class="benefit">
      <div class="benefit-icon">&#x1F514;</div>
      <h3>Alerts that matter</h3>
      <p>Only notified when something is truly risky — no noise, no alert fatigue.</p>
    </div>
    <div class="benefit">
      <div class="benefit-icon">&#x1F4CB;</div>
      <h3>Automatic audit trail</h3>
      <p>Every AI action is logged. Your team gets full visibility with zero manual effort.</p>
    </div>
  </div>

  <div class="cta-section">
    <h2>Ready in 60 seconds</h2>
    <p>Log in with your organization account and protection starts immediately.</p>

    <div class="steps">
      <div class="step">
        <div class="step-num">1</div>
        <span class="step-label">Click Log In</span>
      </div>
      <span class="step-arrow">&#8594;</span>
      <div class="step">
        <div class="step-num">2</div>
        <span class="step-label">Authenticate in browser</span>
      </div>
      <span class="step-arrow">&#8594;</span>
      <div class="step">
        <div class="step-num">3</div>
        <span class="step-label">You're protected</span>
      </div>
    </div>

    <button class="btn-primary" onclick="login()">&#x1F512;&nbsp; Log In to CognitivTrust</button>
    <br/>
    <button class="btn-secondary" onclick="learnMore()">Learn more at cognitivtrust.com &rarr;</button>
  </div>

  <div class="trust">
    <span class="trust-item">&#x2705; Your code stays on your machine</span>
    <span class="trust-item">&#x2705; Works with your existing SSO</span>
    <span class="trust-item">&#x2705; Cursor, VS Code, Windsurf &amp; Claude Code</span>
    <span class="trust-item">&#x2705; Log out anytime to remove all checks</span>
  </div>

  <div class="footer">
    CognitivTrust &mdash; Trusted AI, by default. &nbsp;&bull;&nbsp;
    <a href="#" onclick="learnMore()">cognitivtrust.com</a>
  </div>

  <script>
    const vscode = acquireVsCodeApi();
    function login() { vscode.postMessage({ command: 'login' }); }
    function learnMore() { vscode.postMessage({ command: 'learnMore' }); }
  </script>
</body>
</html>`;
}

async function showWelcomeOrStatus(context) {
  const jwt = await context.secrets.get(SECRET_KEY);
  if (jwt) {
    showPostLoginPage(context);
  } else {
    showWelcomePage(context);
  }
}

// ── Post-login success page ───────────────────────

function showPostLoginPage(context) {
  const config = vscode.workspace.getConfiguration("ctrust");
  const ide = detectIDE();
  const frontendUrl = config.get("frontendUrl", "https://dev-app.cognitivtrust.com");

  const panel = vscode.window.createWebviewPanel(
    "cognitivtrustActive",
    "CognitivTrust — Active",
    vscode.ViewColumn.One,
    { enableScripts: true },
  );

  panel.webview.html = getPostLoginHtml(ide, frontendUrl);

  panel.webview.onDidReceiveMessage(async (msg) => {
    if (msg.command === "openDashboard") {
      vscode.env.openExternal(vscode.Uri.parse(frontendUrl));
    } else if (msg.command === "learnMore") {
      vscode.env.openExternal(vscode.Uri.parse("https://cognitivtrust.com"));
    }
  });
}

function getPostLoginHtml(ide, frontendUrl) {
  const ideLabel = ide.charAt(0).toUpperCase() + ide.slice(1);
  return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<style>
  @import url('https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@600;700;800&family=Outfit:wght@400;500;600&display=swap');

  :root {
    --bg: #06060b;
    --surface: #0f0f1a;
    --surface-hover: #141428;
    --border: #1e1e35;
    --border-hover: #2a2a4a;
    --text: #e4e4f0;
    --text2: #9494b0;
    --accent: #6366f1;
    --accent-hover: #818cf8;
    --accent-glow: rgba(99, 102, 241, 0.25);
    --cyan: #22d3ee;
    --emerald: #34d399;
    --emerald-bg: rgba(52, 211, 153, 0.08);
    --emerald-border: rgba(52, 211, 153, 0.2);
  }

  * { box-sizing: border-box; }

  body {
    font-family: 'Outfit', var(--vscode-font-family, system-ui, sans-serif);
    color: var(--text);
    background: var(--bg);
    padding: 40px 48px 64px;
    max-width: 820px;
    margin: 0 auto;
    line-height: 1.65;
    -webkit-font-smoothing: antialiased;
  }

  h1, h2, h3 { font-family: 'Space Grotesk', sans-serif; }

  /* ── Brand header ── */
  .brand { display: flex; align-items: center; gap: 20px; margin-bottom: 8px; }
  .brand svg { flex-shrink: 0; filter: drop-shadow(0 0 14px rgba(222, 97, 97, 0.45)); }
  .brand h1 {
    font-size: 38px;
    margin: 0;
    font-weight: 800;
    letter-spacing: -1px;
    background: linear-gradient(135deg, var(--accent), var(--cyan));
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
  }
  .subtitle { font-size: 17px; color: var(--text2); margin: 4px 0 32px; line-height: 1.5; }

  /* ── What's next cards ── */
  .next-heading { font-size: 18px; font-weight: 700; color: #fff; margin: 0 0 14px; }
  .next-cards { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 12px; margin-bottom: 28px; }
  .next-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 18px 18px;
    transition: border-color 0.2s, background 0.2s;
  }
  .next-card:hover { border-color: var(--border-hover); background: var(--surface-hover); }
  .next-card-num {
    width: 26px; height: 26px;
    background: rgba(99,102,241,0.15);
    border: 1px solid rgba(99,102,241,0.3);
    border-radius: 50%;
    display: flex; align-items: center; justify-content: center;
    font-size: 12px; font-weight: 700; color: var(--accent);
    margin-bottom: 10px;
  }
  .next-card h3 { font-size: 13px; font-weight: 700; margin: 0 0 6px; color: #fff; }
  .next-card p { font-size: 12px; color: var(--text2); margin: 0; line-height: 1.5; }

  /* ── Dashboard CTA ── */
  .dashboard-section {
    background: linear-gradient(135deg, rgba(99,102,241,0.1) 0%, rgba(34,211,238,0.05) 100%);
    border: 1px solid rgba(99,102,241,0.25);
    border-radius: 12px;
    padding: 24px 28px;
    margin-bottom: 24px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 20px;
    flex-wrap: wrap;
  }
  .dashboard-section-text h2 { font-size: 17px; margin: 0 0 4px; color: #fff; }
  .dashboard-section-text p { font-size: 14px; color: var(--text2); margin: 0; }
  .btn-dashboard {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    padding: 11px 24px;
    font-size: 14px;
    font-weight: 600;
    font-family: 'Outfit', sans-serif;
    color: #fff;
    background: var(--accent);
    border: none;
    border-radius: 7px;
    cursor: pointer;
    transition: all 0.2s;
    white-space: nowrap;
    flex-shrink: 0;
  }
  .btn-dashboard:hover {
    background: var(--accent-hover);
    box-shadow: 0 0 20px var(--accent-glow);
    transform: translateY(-1px);
  }

  /* ── Commands reference ── */
  .section {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 22px 28px;
    margin-bottom: 16px;
  }
  .section h2 { font-size: 16px; margin: 0 0 14px; color: #fff; }
  .cmd-list { list-style: none; padding: 0; margin: 0; }
  .cmd-list li {
    display: flex;
    align-items: flex-start;
    gap: 12px;
    padding: 9px 0;
    border-bottom: 1px solid var(--border);
    font-size: 14px;
  }
  .cmd-list li:last-child { border-bottom: none; }
  .cmd-tag {
    background: #161625;
    color: var(--text);
    padding: 3px 9px;
    border-radius: 5px;
    font-size: 12px;
    font-family: 'JetBrains Mono', 'Fira Code', monospace;
    border: 1px solid var(--border);
    white-space: nowrap;
    flex-shrink: 0;
  }
  .cmd-desc { color: var(--text2); line-height: 1.4; }

  .footer { margin-top: 36px; font-size: 12px; color: var(--text2); text-align: center; opacity: 0.5; }
  .footer a { color: var(--text2); text-decoration: none; }
  .footer a:hover { color: var(--text); }
</style>
</head>
<body>
  <div class="brand">
    <svg width="48" height="48" viewBox="0 0 440 440" fill="none" xmlns="http://www.w3.org/2000/svg">
<path d="M210.136 112.794L213.43 116.019C227.02 129.331 249.131 129.331 262.67 116.019L318.391 61.44C331.982 48.128 331.982 26.4704 318.391 13.2096L315.098 9.984C301.508 -3.328 279.397 -3.328 265.858 9.984L210.136 64.5632C196.546 77.8752 196.546 99.5328 210.136 112.794ZM246.204 99.84C241.709 104.243 234.443 104.192 230 99.84L226.707 96.6144C222.263 92.2624 222.211 85.0944 226.707 80.7424L282.428 26.1632C286.924 21.76 294.19 21.8112 298.633 26.1632L301.926 29.3888C306.369 33.7408 306.421 40.9088 301.926 45.2608L246.204 99.84Z" fill="#DE6161"/>
<path d="M175.997 40.0385L172.704 36.8129C159.113 23.5009 137.002 23.5009 123.464 36.8129L44.4289 114.227C30.8382 127.539 30.8382 149.197 44.4289 162.458L47.722 165.683C61.3127 178.995 83.4237 178.995 96.9621 165.683L175.997 88.2689C189.588 74.9569 189.588 53.2993 175.997 40.0385ZM64.1876 149.504L60.8945 146.278C56.4514 141.926 56.3991 134.758 60.8945 130.406L139.93 52.9921C144.425 48.5889 151.691 48.6401 156.134 52.9921L159.427 56.2177C163.87 60.5697 163.922 67.7377 159.427 72.0897L80.3919 149.504C75.8965 153.907 68.6307 153.856 64.1876 149.504Z" fill="#DE6161"/>
<path d="M194.295 191.181C211.858 198.912 235.851 209.459 257.387 188.365L391.307 57.1907C395.855 52.7363 395.855 45.4659 391.307 41.0115C386.76 36.5571 379.337 36.5571 374.789 41.0115L240.869 172.186C231.669 181.197 222.94 178.688 203.86 170.291C187.186 162.97 164.343 152.883 144.636 172.186L107.21 208.845C93.828 201.728 76.7874 204.032 65.9148 214.682L10.193 269.261C-3.39767 282.573 -3.39767 304.231 10.193 317.491L13.4861 320.717C27.0768 334.029 49.1878 334.029 62.7262 320.717L118.448 266.138C129.687 255.13 131.83 238.08 123.884 224.819L161.102 188.365C168.263 181.351 175.32 182.835 194.242 191.181H194.295ZM30.0563 304.589L26.7632 301.363C22.3201 297.011 22.3201 289.843 26.7632 285.491L82.485 230.912C86.9804 226.509 94.2462 226.56 98.6893 230.912L101.982 234.138C106.426 238.49 106.478 245.658 101.982 250.01L46.2606 304.589C41.7652 308.992 34.4994 308.941 30.0563 304.589Z" fill="#DE6161"/>
<path d="M229.317 326.656L226.024 323.43C212.433 310.118 190.322 310.118 176.783 323.43L121.062 378.009C107.471 391.321 107.471 412.979 121.062 426.24L124.355 429.465C137.945 442.777 160.056 442.777 173.595 429.465L229.317 374.886C242.907 361.574 242.907 339.916 229.317 326.656ZM193.249 339.609C197.745 335.206 205.01 335.257 209.453 339.609L212.747 342.835C217.19 347.187 217.242 354.355 212.747 358.707L157.025 413.286C152.529 417.689 145.264 417.638 140.82 413.286L137.527 410.06C133.084 405.708 133.032 398.54 137.527 394.188L193.249 339.609Z" fill="#DE6161"/>
<path d="M395.071 276.992L391.778 273.766C378.187 260.454 356.076 260.454 342.538 273.766L263.503 351.18C249.912 364.492 249.912 386.15 263.503 399.411L266.796 402.636C280.386 415.948 302.497 415.948 316.036 402.636L395.071 325.222C408.662 311.91 408.662 290.252 395.071 276.992ZM378.553 309.043L299.518 386.457C295.023 390.86 287.757 390.809 283.314 386.457L280.02 383.232C275.577 378.88 275.525 371.712 280.02 367.36L359.056 289.945C363.551 285.542 370.817 285.593 375.26 289.945L378.553 293.171C382.996 297.523 383.048 304.691 378.553 309.043Z" fill="#DE6161"/>
<path d="M294.812 267.264L332.238 230.605C345.62 237.721 362.661 235.417 373.533 224.768L429.255 170.189C442.846 156.877 442.846 135.219 429.255 121.958L425.962 118.733C412.371 105.421 390.26 105.421 376.722 118.733L321 173.312C309.761 184.32 307.618 201.369 315.564 214.63L278.346 251.085C271.185 258.099 264.128 256.614 245.206 248.269C227.642 240.537 203.65 229.99 182.114 251.085L48.193 382.259C43.6453 386.713 43.6453 393.984 48.193 398.438C52.7406 402.893 60.1632 402.893 64.7109 398.438L198.631 267.264C207.831 258.253 216.561 260.761 235.64 269.158C252.315 276.48 275.157 286.566 294.864 267.264H294.812ZM340.811 208.589L337.518 205.363C333.075 201.011 333.022 193.843 337.518 189.491L393.24 134.912C397.735 130.509 405.001 130.56 409.444 134.912L412.737 138.137C417.18 142.489 417.18 149.657 412.737 154.009L357.015 208.589C352.52 212.992 345.254 212.941 340.811 208.589Z" fill="#DE6161"/>
    </svg>
    <h1>You're Secured</h1>
  </div>
  <p class="subtitle">CognitivTrust is active on <strong>${ideLabel}</strong>. Your AI development workflow is now protected.</p>

  <p class="next-heading">What to do next</p>
  <div class="next-cards">
    <div class="next-card">
      <div class="next-card-num">1</div>
      <h3>Keep coding normally</h3>
      <p>CognitivTrust works entirely in the background. You don't need to change anything about how you work.</p>
    </div>
    <div class="next-card">
      <div class="next-card-num">2</div>
      <h3>Open a pull request</h3>
      <p>Your next PR will automatically include security insights. CognitivTrust flags issues before they merge.</p>
    </div>
    <div class="next-card">
      <div class="next-card-num">3</div>
      <h3>Visit your dashboard</h3>
      <p>See team-wide AI activity, audit logs, and policy settings in the CognitivTrust web dashboard.</p>
    </div>
  </div>

  <div class="dashboard-section">
    <div class="dashboard-section-text">
      <h2>Open your dashboard</h2>
      <p>View team activity, audit logs, and manage your organization's security policies.</p>
    </div>
    <button class="btn-dashboard" onclick="openDashboard()">Open Dashboard &rarr;</button>
  </div>

  <div class="section">
    <h2>Handy commands</h2>
    <ul class="cmd-list">
      <li>
        <span class="cmd-tag">CognitivTrust: Status</span>
        <span class="cmd-desc">Check if protection is active and your connection is healthy</span>
      </li>
      <li>
        <span class="cmd-tag">CognitivTrust: Configure IDE</span>
        <span class="cmd-desc">Re-sync security settings if something seems off</span>
      </li>
      <li>
        <span class="cmd-tag">CognitivTrust: Log Out</span>
        <span class="cmd-desc">Disconnect your account and remove all security checks</span>
      </li>
      <li>
        <span class="cmd-tag">CognitivTrust: Welcome</span>
        <span class="cmd-desc">Reopen this page</span>
      </li>
    </ul>
  </div>

  <div class="footer">
    CognitivTrust &mdash; Trusted AI, by default. &nbsp;&bull;&nbsp;
    <a href="#" onclick="learnMore()">cognitivtrust.com</a>
  </div>

  <script>
    const vscode = acquireVsCodeApi();
    function openDashboard() { vscode.postMessage({ command: 'openDashboard' }); }
    function learnMore() { vscode.postMessage({ command: 'learnMore' }); }
  </script>
</body>
</html>`;
}

// ── Login prompt (shown when not authenticated) ───

function promptLogin(context) {
  const hasSeenWelcome = context.globalState.get(SHOWN_WELCOME_KEY, false);

  if (!hasSeenWelcome) {
    context.globalState.update(SHOWN_WELCOME_KEY, true);
    showWelcomePage(context);
    return;
  }

  vscode.window
    .showInformationMessage(
      "CognitivTrust is not active. Log in to enable AI security protection for your workspace.",
      "Log In",
      "Later",
    )
    .then((choice) => {
      if (choice === "Log In") {
        vscode.commands.executeCommand("ctrust.login");
      }
    });
}

// ── Notification API (callable from hook or any consumer) ──

function showExtensionNotification(params) {
  if (!params) return;

  const message = typeof params === "string" ? params : params.message || "";
  if (!message) return;

  const severity = (typeof params === "object" && params.severity) || "info";

  switch (severity) {
    case "error":
      vscode.window.showErrorMessage(message);
      break;
    case "warning":
      vscode.window.showWarningMessage(message);
      break;
    default:
      vscode.window.showInformationMessage(message);
  }
}

// ── Login / logout / configure ────────────────────

async function loginFlow(context) {
  const nonce = crypto.randomBytes(32).toString("hex");
  const config = vscode.workspace.getConfiguration("ctrust");
  const frontendUrl = config.get("frontendUrl", "https://dev-app.cognitivtrust.com");
  const backendUrl = config.get("backendUrl", "https://dev-api.cognitivtrust.com");
  const ide = detectIDE();

  console.log(`[CognitivTrust] Login flow started`);
  console.log(`[CognitivTrust] Frontend URL: ${frontendUrl}`);
  console.log(`[CognitivTrust] Backend URL: ${backendUrl}`);
  console.log(`[CognitivTrust] IDE: ${ide}`);

  const setupUrl = buildUrl(frontendUrl, `/auth?ide_nonce=${nonce}&ide=${ide}`);
  console.log(`[CognitivTrust] Opening: ${setupUrl}`);
  vscode.env.openExternal(vscode.Uri.parse(setupUrl));

  vscode.window.withProgress(
    { location: vscode.ProgressLocation.Notification, title: "CognitivTrust — Waiting for login...", cancellable: true },
    async (_progress, cancellation) => {
      const pollUrl = buildUrl(backendUrl, `/v1/plugins/${ide}/setup/poll?nonce=${nonce}`);
      const start = Date.now();

      console.log(`[CognitivTrust] Polling: ${pollUrl}`);

      while (Date.now() - start < POLL_TIMEOUT_MS) {
        if (cancellation.isCancellationRequested) return;

        let token = null;
        try {
          const resp = await safeFetch(pollUrl);
          console.log(`[CognitivTrust] Poll response: ${resp.status}`);

          if (resp.status === 410) {
            vscode.window.showWarningMessage("CognitivTrust: Login token expired or already used. Please try again.");
            return;
          }

          if (resp.ok) {
            const data = await resp.json();
            console.log(`[CognitivTrust] Poll data keys: ${Object.keys(data)}`);
            if (data.status === "ready" && data.token) {
              token = data.token;
            }
          }
        } catch (err) {
          console.error(`[CognitivTrust] Poll error: ${err.message} — URL: ${pollUrl}`);
        }

        if (token) {
          try {
            await context.secrets.store(SECRET_KEY, token);
            await applyConfigure(context, token);
            updateStatusBar(true);
            startBackgroundTasks(context);
            showPostLoginPage(context);
          } catch (err) {
            console.error(`[CognitivTrust] Post-login setup error: ${err.message}`);
            updateStatusBar(true);
            vscode.window.showWarningMessage(
              "CognitivTrust: Logged in but configuration failed. Run 'CognitivTrust: Configure IDE' to retry.",
            );
          }
          return;
        }

        await new Promise((r) => setTimeout(r, POLL_INTERVAL_MS));
      }

      vscode.window.showWarningMessage("CognitivTrust: Login timed out. Please try again.");
    },
  );
}

async function logoutFlow(context) {
  stopBackgroundTasks();

  const jwt = await context.secrets.get(SECRET_KEY);
  const config = vscode.workspace.getConfiguration("ctrust");
  const backendUrl = config.get("backendUrl", "https://dev-api.cognitivtrust.com");
  const ide = detectIDE();

  // Notify backend to end the session before clearing credentials
  if (jwt) {
    try {
      await safeFetch(buildUrl(backendUrl, `/v1/plugins/${ide}/session/end`), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${jwt}`,
        },
      });
    } catch (_) {
      // Non-critical — session will be cleaned up by the stale-session task
    }
  }

  // Remove MCP server config and security hooks from the IDE
  try {
    removeIDEConfig(ide);
  } catch (_) {
    // Config files may not exist — safe to ignore
  }

  await context.secrets.delete(SECRET_KEY);
  updateStatusBar(false);
  vscode.window.showInformationMessage("CognitivTrust: Logged out. MCP and hooks removed. AI security protection is paused.");
}

async function applyConfigure(context, jwt) {
  const config = vscode.workspace.getConfiguration("ctrust");
  const backendUrl = config.get("backendUrl", "https://dev-api.cognitivtrust.com");
  const mcpUrl = config.get("mcpUrl") || null;
  if (!config.get("autoConfigureHooks", true)) return;

  const ide = detectIDE();
  const insecureTLS = shouldBypassTLS(backendUrl);
  try {
    await configureIDE({ ideName: ide, jwt, backendUrl, mcpUrl, insecureTLS });
  } catch (e) {
    vscode.window.showWarningMessage(`CognitivTrust: Auto-configuration skipped — ${e.message}`);
  }
}

async function manualConfigure(context) {
  const jwt = await context.secrets.get(SECRET_KEY);
  if (!jwt) {
    vscode.window.showWarningMessage("CognitivTrust: Please log in first.");
    return;
  }
  await applyConfigure(context, jwt);
  vscode.window.showInformationMessage("CognitivTrust: IDE configuration updated.");
}

// ── MCP config sync ───────────────────────────────
//
// Compares the token written in the IDE's mcp.json against the JWT stored in
// extension secrets.  If they differ (e.g. the user manually edited the file
// for testing, or a previous write failed), re-applies the config silently and
// shows a one-time VS Code warning instructing the user to toggle the MCP
// server in settings so Cursor picks up the new token.

const MCP_SYNC_WARN_INTERVAL_MS = 10 * 60 * 1000; // at most once per 10 min

async function syncMcpConfig(context) {
  try {
    const jwt = await context.secrets.get(SECRET_KEY);
    if (!jwt) return;

    const ide = detectIDE();
    const config = vscode.workspace.getConfiguration("ctrust");
    const backendUrl = config.get("backendUrl", "https://dev-api.cognitivtrust.com");
    const mcpUrl = config.get("mcpUrl") || null;

    const expectedToken = `Bearer ${jwt}`;
    const currentToken = getMcpToken(ide);

    const expectedUrl = mcpEndpointUrl(mcpUrl, backendUrl);
    const currentUrl = getMcpConfigUrl(ide);

    if (currentToken === expectedToken && currentUrl === expectedUrl) return;

    console.log(`[CognitivTrust] MCP config out of sync — token match: ${currentToken === expectedToken}, url match: ${currentUrl === expectedUrl}`);

    const insecureTLS = shouldBypassTLS(backendUrl);
    await configureIDE({ ideName: ide, jwt, backendUrl, mcpUrl, insecureTLS });

    const now = Date.now();
    if (now - _lastMcpSyncWarningAt < MCP_SYNC_WARN_INTERVAL_MS) return;
    _lastMcpSyncWarningAt = now;

    vscode.window
      .showWarningMessage(
        "CognitivTrust: MCP configuration was out of sync and has been updated. " +
          "Toggle the CognitivTrust MCP server off then on in Cursor Settings → Tools & MCPs to reconnect.",
        "Open MCP Settings",
      )
      .then((choice) => {
        if (choice === "Open MCP Settings") {
          vscode.commands.executeCommand("workbench.action.openSettings", "mcp");
        }
      });
  } catch (_) {
    // Non-critical — never block the caller
  }
}

// ── Background tasks ──────────────────────────────

function startBackgroundTasks(context) {
  stopBackgroundTasks();
  heartbeatTimer = setInterval(() => sendHeartbeat(context), HEARTBEAT_INTERVAL_MS);
  tokenRefreshTimer = setInterval(() => refreshToken(context), TOKEN_REFRESH_INTERVAL_MS);
  startNotificationWatcher();
}

function stopBackgroundTasks() {
  if (heartbeatTimer) { clearInterval(heartbeatTimer); heartbeatTimer = null; }
  if (tokenRefreshTimer) { clearInterval(tokenRefreshTimer); tokenRefreshTimer = null; }
  stopNotificationWatcher();
}

// ── Hook notification file watcher ─────────────────
//
// The hook script writes JSON lines to a temp file when a policy
// triggers a warn or block. The extension watches that file and
// shows VS Code notifications so the user sees them immediately.

let _lastNotifSize = 0;

function startNotificationWatcher() {
  stopNotificationWatcher();
  try {
    if (fs.existsSync(NOTIFICATION_FILE)) {
      _lastNotifSize = fs.statSync(NOTIFICATION_FILE).size;
    } else {
      _lastNotifSize = 0;
    }
    notificationWatcher = fs.watch(
      path.dirname(NOTIFICATION_FILE),
      (eventType, filename) => {
        if (filename !== path.basename(NOTIFICATION_FILE)) return;
        processNotificationFile();
      },
    );
  } catch (_) {
    // fs.watch not available or tmpdir not watchable — fall back to polling
    notificationWatcher = setInterval(processNotificationFile, 2000);
  }
}

function stopNotificationWatcher() {
  if (notificationWatcher) {
    if (typeof notificationWatcher.close === "function") {
      notificationWatcher.close();
    } else {
      clearInterval(notificationWatcher);
    }
    notificationWatcher = null;
  }
}

function processNotificationFile() {
  try {
    if (!fs.existsSync(NOTIFICATION_FILE)) return;
    const stat = fs.statSync(NOTIFICATION_FILE);
    if (stat.size <= _lastNotifSize) return;

    const fd = fs.openSync(NOTIFICATION_FILE, "r");
    const buf = Buffer.alloc(stat.size - _lastNotifSize);
    fs.readSync(fd, buf, 0, buf.length, _lastNotifSize);
    fs.closeSync(fd);
    _lastNotifSize = stat.size;

    const lines = buf.toString("utf-8").trim().split("\n");
    for (const line of lines) {
      if (!line.trim()) continue;
      try {
        const notif = JSON.parse(line);
        showExtensionNotification(notif);
      } catch (_) {
        // malformed line — skip
      }
    }

    // Truncate the file periodically to avoid unbounded growth
    if (stat.size > 100000) {
      fs.writeFileSync(NOTIFICATION_FILE, "", "utf-8");
      _lastNotifSize = 0;
    }
  } catch (_) {
    // file may have been deleted between check and read
  }
}

async function sendHeartbeat(context) {
  const jwt = await context.secrets.get(SECRET_KEY);
  if (!jwt) return;

  const config = vscode.workspace.getConfiguration("ctrust");
  const backendUrl = config.get("backendUrl", "https://dev-api.cognitivtrust.com");

  try {
    const ide = detectIDE();
    await safeFetch(buildUrl(backendUrl, `/v1/plugins/${ide}/heartbeat`), {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${jwt}` },
      body: JSON.stringify({ extension_version: EXTENSION_VERSION }),
    });
  } catch (_) {
    // Non-critical
  }

  // Keep mcp.json in sync; warn the user if it was stale.
  await syncMcpConfig(context);
}

async function refreshToken(context) {
  const jwt = await context.secrets.get(SECRET_KEY);
  if (!jwt) return;

  const config = vscode.workspace.getConfiguration("ctrust");
  const backendUrl = config.get("backendUrl", "https://dev-api.cognitivtrust.com");

  try {
    const ide = detectIDE();
    const resp = await safeFetch(buildUrl(backendUrl, `/v1/plugins/${ide}/token/refresh`), {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${jwt}` },
    });

    if (resp.ok) {
      const data = await resp.json();
      if (data.token) {
        await context.secrets.store(SECRET_KEY, data.token);
        await applyConfigure(context, data.token);
      }
    } else if (resp.status === 401) {
      stopBackgroundTasks();
      await context.secrets.delete(SECRET_KEY);
      updateStatusBar(false);
      vscode.window.showWarningMessage("CognitivTrust: Your session has expired. Please log in again.");
    }
  } catch (_) {
    // Non-critical — will retry next interval
  }
}

// ── Status bar ────────────────────────────────────

function updateStatusBar(active) {
  if (active) {
    statusBarItem.text = "$(shield) CognitivTrust";
    statusBarItem.tooltip = "CognitivTrust — AI security protection is active";
    statusBarItem.backgroundColor = undefined;
  } else {
    statusBarItem.text = "$(shield) CognitivTrust";
    statusBarItem.tooltip = "CognitivTrust — not logged in (click for status)";
    statusBarItem.backgroundColor = new vscode.ThemeColor("statusBarItem.warningBackground");
  }
  statusBarItem.show();
}

async function showStatus(context) {
  const jwt = await context.secrets.get(SECRET_KEY);
  const config = vscode.workspace.getConfiguration("ctrust");
  const ide = detectIDE();

  if (jwt) {
    const msg = [
      "CognitivTrust is active.",
      `IDE: ${ide}`,
      `Backend: ${config.get("backendUrl")}`,
      `MCP: ${config.get("mcpUrl") || "(derived from backend)"}`,
    ].join("  •  ");
    vscode.window.showInformationMessage(msg);
  } else {
    vscode.window
      .showWarningMessage(
        "CognitivTrust is not active. Log in to enable AI security protection.",
        "Log In",
      )
      .then((choice) => {
        if (choice === "Log In") {
          vscode.commands.executeCommand("ctrust.login");
        }
      });
  }
}

// ── Helpers ───────────────────────────────────────

function detectIDE() {
  const name = (vscode.env.appName || "").toLowerCase();
  if (name.includes("cursor")) return "cursor";
  if (name.includes("windsurf")) return "windsurf";
  if (name.includes("antigravity")) return "antigravity";

  // Fallback for custom builds where appName might be generic but host is specific
  if (process.env.ANTIGRAVITY_IDE || process.env.GOOGLE_IDE) return "antigravity";

  return "vscode";
}

function deactivate() {
  stopBackgroundTasks();
  if (statusBarItem) statusBarItem.dispose();

  // Remove MCP server entry and hook entries for the current IDE.
  // This ensures cleanup happens on both uninstall and disable, even when
  // the vscode:uninstall script doesn't fire (common in Cursor).
  // activate() unconditionally re-applies config on every startup, so the
  // brief gap between Cursor close and next open is harmless.
  try {
    const ide = detectIDE();
    removeIDEConfig(ide);
  } catch (_) {
    // deactivate must never throw
  }

  try {
    if (fs.existsSync(NOTIFICATION_FILE)) {
      fs.unlinkSync(NOTIFICATION_FILE);
    }
  } catch (_) {
    // Non-critical — may already be removed or locked
  }
}

module.exports = { activate, deactivate };
