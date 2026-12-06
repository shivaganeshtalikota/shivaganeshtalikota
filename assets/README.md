# Profile assets

Generated SVGs for the profile README. **Don't edit these by hand** — they are
overwritten on every run of the generator.

| File | What it is | Replaces |
|---|---|---|
| `header.svg` | Synthwave banner — retro sun, perspective grid floor, glitching name, HUD chips | `capsule-render.vercel.app` |
| `typing.svg` | Terminal window that types `./boot --profile` and prints a boot log | `readme-typing-svg.demolab.com` |
| `orbit.svg` | Tech stack riding three tilted orbits around a pulsing core | — |
| `processes.svg` | `/now`, rendered as htop | — |
| `timeline.svg` | Career as `git log --graph` — Amazon at HEAD, matriXO still running on its own branch | — |
| `deploys.svg` | Every live production site as a `vercel ls` board, client work first | — |
| `divider.svg` | Neon section rail with a travelling data packet | — |
| `stats.svg` | GitHub activity HUD card | `github-readme-stats.vercel.app` |
| `languages.svg` | Language split by bytes | `github-readme-stats.vercel.app/api/top-langs` |
| `activity.svg` | Contribution heatmap, cyan → pink | `github-readme-activity-graph.vercel.app` |
| `footer.svg` | Closing scene — session ends, the grid keeps running | `capsule-render.vercel.app` |

Animation is CSS keyframes plus SMIL (`<animate>`, `<animateMotion>`), both of
which GitHub renders inside `<img>`. No JavaScript, no web fonts, no external
requests. Randomness (stars, htop meters) is seeded, so output is byte-stable
and the daily Action only commits when real data changes.

## Why these are committed instead of hot-linked

The popular profile-README widgets are all shared free Vercel/Heroku instances.
Observed on this profile:

- `github-readme-stats.vercel.app` → **HTTP 503** (rate limited)
- `github-profile-trophy.vercel.app` → **HTTP 402** (billing lapsed)
- `github-readme-streak-stats.herokuapp.com` → deprecated host
- a community mirror → **HTTP 200 with `Content-Length: 0`**, an empty body that
  renders as a broken image

The last one is the nastiest, because a status-code check passes. And GitHub's
camo image proxy caches a failed fetch, so a broken image stays broken for
viewers long after the upstream recovers.

Serving them from the repo removes the failure mode entirely.

## Regenerating

```bash
python scripts/generate_profile_assets.py      # stdlib only, no pip install
```

Runs unauthenticated against the public API. Set `GITHUB_TOKEN` for the higher
rate limit. `.github/workflows/refresh-profile-assets.yml` runs it daily and
commits any change.
