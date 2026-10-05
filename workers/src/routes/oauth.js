// OAuth authorize + provider callback (moved verbatim).

import { fail, json, isoIn, nowIso } from "../lib/respond.js";
import { randToken } from "../lib/encoding.js";
import { sha256Hex } from "../lib/hash.js";
import { makeIntent } from "../lib/ints.js";
import { providerProfile } from "../lib/providers.js";
import { handoffHtml } from "../lib/html.js";
import { AGE_REQUIRED_MSG } from "./auth.js";

// â”€â”€ OAuth provider authorize/callback â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

async function oauthAuthorize(env, url, origin) {
  const provider = url.searchParams.get("provider") || "";
  const challenge = url.searchParams.get("code_challenge") || "";
  if (!provider || !challenge) return fail(400, "provider and code_challenge required");
  // reject unknown providers BEFORE writing a state row, so anonymous
  // junk requests can't fill the table
  if (provider !== "google" && provider !== "github") {
    return fail(400, "unsupported provider");
  }
  // the app's 16+ age gate ran before opening this URL; remembered on
  // the state so the callback may CREATE an account (see oauthCallback)
  const ageConfirmed = url.searchParams.get("age_confirmed") === "1" ? 1 : 0;
  const state = randToken();
  await env.DB.prepare(
    `INSERT INTO oauth_states (state, provider, code_challenge, app_code, expires_at, age_confirmed)
     VALUES (?, ?, ?, '', ?, ?)`
  )
    .bind(state, provider, challenge, isoIn(900), ageConfirmed)
    .run();
  let authorizeUrl;
  if (provider === "google") {
    authorizeUrl = new URL("https://accounts.google.com/o/oauth2/v2/auth");
    authorizeUrl.search = new URLSearchParams({
      client_id: env.GOOGLE_CLIENT_ID || "",
      redirect_uri: `${origin}/cb/google`,
      response_type: "code",
      scope: "openid email profile",
      state,
      // NO prompt param: Google's v3 account-chooser spins forever on the
      // consent handoff when prompt=select_account is set (observed live).
      // Without it a signed-in session goes straight to consent/consented.
    });
    // Google wants space-separated scopes as %20 — URLSearchParams emits
    // "+" and Google's consent handoff hangs on it (observed live).
    authorizeUrl.search = authorizeUrl.search.replace(
      "scope=openid+email+profile",
      "scope=openid%20email%20profile"
    );
  } else if (provider === "github") {
    authorizeUrl = new URL("https://github.com/login/oauth/authorize");
    authorizeUrl.search = new URLSearchParams({
      client_id: env.GITHUB_CLIENT_ID || "",
      redirect_uri: `${origin}/cb/github`,
      scope: "read:user user:email",
      state,
    });
  } else {
    return fail(400, "unsupported provider");
  }
  return Response.redirect(authorizeUrl.toString(), 302);
}


async function oauthCallback(env, url, provider) {
  const state = url.searchParams.get("state") || "";
  const code = url.searchParams.get("code") || "";
  const errDesc = url.searchParams.get("error_description") || url.searchParams.get("error") || "";
  const back = "pulsehwm://auth-callback";
  if (errDesc) {
    return handoffHtml(`${back}?error_description=${encodeURIComponent(errDesc)}`, `Sign-in failed: ${errDesc}`);
  }
  const row = await env.DB.prepare(`SELECT * FROM oauth_states WHERE state = ?`)
    .bind(state)
    .first();
  if (row && row.provider === provider) {
    await env.DB.prepare(`DELETE FROM oauth_states WHERE state = ?`).bind(state).run();
  }
  // states live 15 minutes (see oauthAuthorize); an old one must not work
  if (!code || !row || row.provider !== provider || row.expires_at < nowIso()) {
    return fail(400, "unknown or expired sign-in state");
  }
  const profile = await providerProfile(env, provider, code, url.origin);
  if (profile.error)
    return handoffHtml(
      `${back}?error_description=${encodeURIComponent(profile.error)}`,
      `Sign-in failed: ${profile.error}`
    );
  if (!profile.email)
    return handoffHtml(`${back}?error_description=${encodeURIComponent("provider did not share an email")}`, "Provider did not share an email - close this tab and try again.");
  const email = profile.email.toLowerCase();

  let user = await env.DB.prepare(
    `SELECT id, email, email_verified FROM users WHERE email = ?`
  )
    .bind(email)
    .first();
  if (user && !Number(user.email_verified)) {
    // Pre-hijack guard: an UNCONFIRMED row was made by someone who typed
    // this email into the signup form but never proved they own it. The
    // provider just proved the real owner is here, so the stranger's
    // password must not survive into the owner's account.
    // This also completes the account, so record the 16+ confirmation
    // when this sign-in carried one (COALESCE keeps an earlier record).
    await env.DB.prepare(
      `UPDATE users SET password_hash = NULL, email_verified = 1,
         age_confirmed_at = COALESCE(age_confirmed_at, ?)
       WHERE id = ?`
    )
      .bind(Number(row.age_confirmed) ? nowIso() : null, user.id)
      .run();
  }
  if (!user) {
    // creating a NEW account needs the app's 16+ confirmation; signing
    // in to an existing one does not
    if (!Number(row.age_confirmed)) {
      return handoffHtml(
        `${back}?error_description=${encodeURIComponent(AGE_REQUIRED_MSG)}`,
        `Sign-in failed: ${AGE_REQUIRED_MSG}`
      );
    }
    // stable id from the provider identity (re-signing in recreates it)
    const id = "u" + (await sha256Hex(profile.uid)).slice(0, 32);
    user = { id, email };
    await env.DB.prepare(
      `INSERT OR IGNORE INTO users (id, email, password_hash, provider, email_verified, created_at, age_confirmed_at)
       VALUES (?, ?, NULL, ?, 1, ?, ?)`
    )
      .bind(id, email, provider, nowIso(), nowIso())
      .run();
  }
  // the app code is PKCE-bound like any other intent code
  const appCode = await makeIntent(env, user.id, `oauth-${provider}`, row.code_challenge);
  return handoffHtml(`${back}?code=${encodeURIComponent(appCode)}`);
}

export { oauthAuthorize, oauthCallback };

