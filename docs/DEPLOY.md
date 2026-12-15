# Deploying Clicker (free, one link)

Django serves the built React app itself, so the whole product lives at one
address such as `https://clicker.onrender.com`. One origin means the
SameSite=Lax session cookie works with no custom domain. GitHub Pages cannot
host this: it serves static files only, and Clicker needs a running Python
server. The code still lives on GitHub; Render builds it from there.

| Piece | Where | Cost |
|---|---|---|
| Code | GitHub | free |
| App (API + frontend) | Render free web service, Docker (`Dockerfile`, `render.yaml`) | free |
| Database | Neon, a production branch of its own | free |

Free plan trade-off: Render sleeps the service after 15 minutes without
visitors, and the next visit takes about a minute to wake it.

## Steps

1. **Neon:** the live site and local development each get their own branch.
   If the only branch is Neon's default one (often named `production`) and
   local development already uses it, create a `development` branch from it,
   move your local `.env` to the development branch's connection string, and
   let the live site use the default branch. Either way the live site's
   pooled connection string goes only into Render, never into chat or the
   repo. Deactivate `dev-verify` on the live site's branch.
2. **Render:** New > Blueprint, pick this repository and branch. Render reads
   `render.yaml`. Paste the Neon string as `DATABASE_URL`. The
   blueprint sets `CLICKER_HIDE_DEMOS=true`, so neither demo journey (water
   board, clearance) appears on the live link; their code stays in the repo.
   `SECRET_KEY` is generated for you.
3. Deploy. The container runs migrations on start, then serves. The address
   Render shows is the shareable link; `ALLOWED_HOSTS` and CSRF trust pick it up
   from `RENDER_EXTERNAL_HOSTNAME` automatically.

Every push to the chosen branch redeploys.

Before a deploy, as CLAUDE.md requires: `manage.py check --deploy` (with
`CLICKER_ENV=production`), `pip-audit` and `npm audit`.
