# Trusted-LAN Spotify administration

The hardened HTTPS/reverse-proxy administration design remains available for deployments that need
it. The current TrueNAS production choice is explicit trusted-LAN administration: the runtime keeps
the backend private to the LAN and supports completing Spotify authorization entirely in the Web UI
without a shell.

## Safety boundary

In LAN mode, operators sign in at `/admin/login`; the server authenticates subsequent requests using a server-side session and session cookie. Credentials and session traffic travel over HTTP without TLS. Keep port `8788` exclusively on a trusted private network. Do not forward it from the router, publish it through a tunnel/funnel, or expose it to an untrusted network. Hardened HTTPS behind a trusted reverse proxy remains the other supported mode.

The current no-shell TrueNAS LAN setup adds these values to the local Custom App YAML:

```yaml
environment:
  NEWS_PLAYLIST_ADMIN_MODE: "lan"
  NEWS_PLAYLIST_ADMIN_PASSWORD: "replace-with-a-strong-16-plus-character-password"
  SPOTIFY_CLIENT_ID: "replace-with-your-spotify-client-id"
```

This is the legacy configuration, supported for migration only. Existing installations remain
startable. The old password-file setting is deprecated; do not use it for new installations.
The existing minimum of 16 characters still applies, without composition rules.

## Initial credentials and explicit migration

For a fresh installation, generate a random setup code on the trusted host with
`openssl rand -hex 32`. Put that value in the private deployment environment as
`NEWS_PLAYLIST_ADMIN_SETUP_CODE` instead of `NEWS_PLAYLIST_ADMIN_PASSWORD`.
Do not commit, log, share or put the code in a URL. Start the service and open
`/admin/login`. The setup form asks for the code, a username and a new password
(twice). The code is valid for 30 minutes from process startup; if expired, restart
with a freshly generated code. Do not retain the code in the deployment after setup.

For an existing installation, sign out, select **Migrate credentials** on the
login page, and confirm the current administration password before choosing the
new username and password. No implicit migration occurs on startup. The
existing deployment password and the setup code cannot be configured together.

Both flows save only the username and a versioned salted PBKDF2 verifier in
`/data/admin-credential.json`, invalidate all existing sessions and require
a fresh login. Preserve this private file in the existing trusted data root.
Once saved, the setup route returns 404 and the stored verifier takes precedence
over any obsolete deployment password or setup code. Confirm the new login,
then remove the old password or setup code from the deployment and restart.
If migration reports a persistence error, restart and inspect the private
file/state before retrying; do not delete the file to bypass authentication.
After migration, select **Change credentials** in administration. Confirm the
current password and choose the replacement username and password. All sessions
are signed out after the replacement. Host-only recovery is still pending.
The startup inspection hold continues to prohibit all credential setup writes.

Do not configure `NEWS_PLAYLIST_EXTERNAL_URL` or `NEWS_PLAYLIST_TRUSTED_PROXY_CIDRS` in LAN mode. Those belong to the hardened HTTPS mode.

## Spotify redirect URI

Add this exact redirect URI to the Spotify developer application:

```text
http://127.0.0.1:8787/admin/spotify/callback
```

Spotify permits HTTP for explicit loopback IP addresses. The callback intentionally targets the browser machine rather than the remote NAS, so a browser connection error after approval is expected.

In LAN mode the NAS deliberately returns `404` for a direct `GET /admin/spotify/callback`. The only accepted completion path is the authenticated, CSRF-protected callback-paste form described below.

## Browser flow

1. Open `http://<truenas-host>:8788/admin/` on the trusted LAN.
2. Authenticate with the configured administration username and password.
3. Read the LAN-development warning and select **Connect Spotify**.
4. Select **Open Spotify authorization**. Spotify opens in a separate tab while the administration tab remains open.
5. Approve access in Spotify.
6. Spotify redirects the new tab to `127.0.0.1:8787`; a connection error is expected.
7. Copy the complete URL from that tab's address bar.
8. Paste it into **Complete callback URL** in the administration tab and submit.
9. The runtime validates the exact callback origin/path, OAuth state and PKCE verifier once, exchanges the code and redirects back to `/admin/`.

Only the refresh credential is written to `/data/spotify-auth.json` using the existing atomic owner-only credential store. Access tokens remain memory-only. The callback URL, authorization code and PKCE verifier are not persisted or logged.

After a restart, the scheduler obtains a new access token from the durable refresh credential automatically. If Spotify later revokes or expires the credential, the existing fail-closed reauthorization state applies.
