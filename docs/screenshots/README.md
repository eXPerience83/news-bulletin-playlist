# Public documentation refresh — review checklist

This is a documentation-only parallel workstream. Keep product changes in their existing PRs and keep #542 as the single roadmap.

## Before marking the draft ready

- Rebase/update from current main after the UI changes settle; compare supported UI controls against the exact integrated SHA. Do not represent planned features as shipped or stable.
- Review both READMEs together: same public playlist URLs, channel policy, feature and safety claims, and working relative links. Verify the public playlist index and cover artwork rights/attribution before publication. Use small HTML image dimensions in both indexes if the original artwork overwhelms the page.
- Review CHANGELOG.md, RELEASE_CHANNELS.md, PORTABILITY.md, DEPLOY_TRUENAS.md and SOURCE_CATALOG.md for contradictions. Distinguish current contracts from dated evidence. Preserve historical incident/acceptance information and owner-specific decisions in appropriate historical records; never silently delete safety constraints. The [previous README snapshot](https://github.com/eXPerience83/news-bulletin-playlist/blob/6e50ca1e7e761884cc119de9eb69eb09ed45e0de/README.md) is immutable review evidence, not current instructions.
- Confirm individual playlist ZIP v3 only; source JSON v1, playlist-collection v1, owner-inventory JSON v1 and configuration ZIP v1 remain distinct formats. Do not claim portable configuration restores credentials or existing remote destinations.
- Correct the changelog/channel status using actual GitHub publication evidence and #542/#565, without cutting a release or moving any image tags. Verify installation instructions in a disposable local environment.
- No merge, publication, deployment or production Spotify operation is authorized by this draft.

## Real screenshots

Capture with Playwright against a disposable local installation at the final integrated revision, with deterministic synthetic sources, drafts, destinations, cycle data and provider responses. Block external network/OAuth/Spotify I/O; no real /data, credentials, private URLs, user IDs, cookies or logs. Never create Spotify playlists for a screenshot.

| File under docs/screenshots/ | View | Viewport |
| --- | --- | --- |
| status-desktop.png | Dashboard with representative cycle and playlists (hero) | 1440 × 900 |
| playlists-desktop.png | Active playlists, local drafts and templates | 1440 × 900 |
| sources-desktop.png | Sources and visible controls | 1440 × 900 |
| playlist-editor.png | Source selection, ordering and policy editor | 1440 × 900 |
| diagnostics.png | Representative cycle/diagnostics | 1440 × 900 |
| themes.png | Real captures of light, dark classic and dark green | consistent desktop |
| status-mobile.png | Responsive dashboard/navigation | 390 × 844 |
| admin-es.png | Spanish administration after localization review | 1440 × 900 |

Use the same image assets in both READMEs. Put the hero near the introduction, a compact selection in the gallery, and link remaining images from a gallery index if needed. Add useful localized alt text. Optimize PNG dimensions/size without compromising legibility; do not add a runtime screenshot dependency or new CI workflow solely for documentation. Record exact commit, browser, viewport, language, theme and fixture method in the screenshot directory. Check each image visually for clipping, responsive behavior and data leakage. Do not fake the UI or use stale images as current evidence.

The screenshot checklist is not proof of capture; add images and verify rendering before marking the PR ready.
