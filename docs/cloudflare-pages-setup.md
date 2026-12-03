# Cloudflare Pages setup for EDUstacked

The frontend is a static React/Vite application. Cloudflare Pages builds the frontend bundle; a Pages Function proxies only /api/* requests to the Django backend so browser auth cookies remain first-party. Static files and SPA routes do not run through the Function.

## Connect the repository

Create a Pages project from the EDUstacked Git repository and set:

| Setting | Value |
| --- | --- |
| Production branch | main |
| Root directory | frontend |
| Build command | npm ci && npm run build |
| Build output directory | dist |

Cloudflare reads the Pages Function from frontend/functions/api/[[path]].js. The Vite build copies frontend/public/_routes.json into dist; it limits Function invocations to /api/*. Pages automatically serves the root index.html for unmatched client-side routes when there is no top-level 404.html, so no catch-all _redirects rule is needed.

## Confirm this is a Pages project

This repository uses Cloudflare Pages Functions for the `/api/*` proxy. Create the deployment as a **Pages** project by choosing Workers & Pages → Create application → Pages → Import an existing Git repository. Do not use a Workers Git deployment with `npx wrangler deploy`: a Workers static-assets deployment does not automatically run the Pages Function in `frontend/functions/`.

If a build log says `Executing user deploy command: npx wrangler deploy`, `Worker Name`, or `workers/scripts/.../versions`, it is deploying a Worker rather than this Pages setup. The SPA build can still succeed, but API requests will not use this repository's Pages proxy. Switch the Cloudflare project to Pages and use the settings above.

## Configure the Pages API origin

In the Cloudflare Pages project, open Settings → Variables and Secrets and add API_ORIGIN for both Production and Preview. Set it to the backend origin only, without /api or a trailing path:

https://edustacked-production.up.railway.app

Use the actual backend origin configured for your deployment if it differs. Do not use a VITE_API_BASE_URL for this setup; the browser continues to call the same-origin /api path.

## Update the Django backend settings

On Railway, keep the existing values and add the Cloudflare site origin:

- Add https://YOUR-PROJECT.pages.dev (and the custom domain, if configured) to DJANGO_CSRF_TRUSTED_ORIGINS.
- Add the same origin to DJANGO_CORS_ALLOWED_ORIGINS if the frontend ever calls the API directly. The Pages Function uses same-origin browser requests.
- Set FRONTEND_BASE_URL and PASSWORD_RESET_FRONTEND_URL to the production Cloudflare frontend origin.
- Keep AUTH_REFRESH_COOKIE_SAMESITE and CSRF_COOKIE_SAMESITE at Lax for the same-origin proxy, and keep production cookies Secure and HttpOnly.

The Function forwards the browser Origin so Django’s CSRF check must trust the Cloudflare origin. It also forwards Cloudflare’s client IP as X-Forwarded-For for login and API throttling.

## Deploy and confirm

1. Push the Pages configuration to GitHub and connect the project to the production branch.
2. Add API_ORIGIN to Pages before the first deployment.
3. Add the Pages origin to Railway’s CSRF trusted origins, then redeploy the backend.
4. Open a direct route such as /login or /guardian/activate in a fresh browser tab and refresh it; it should return the app rather than a hosting 404.
5. Sign in, refresh the page, and sign out to confirm the session cookie flows through the proxy.
6. Check /api/v1/health/ through the Pages domain and check verification/reset links point back to the Pages domain.
7. Check the browser network panel for any /api requests failing with 4xx or 5xx.

Cloudflare Pages keeps static asset requests free and unlimited. Requests handled by the Pages Function count against Workers request usage; keep _routes.json limited to /api/* so image, JS, CSS, and page-route requests remain static. Review the current Pages and Workers limits before adding other Function routes.

## Redis and initial sizing

Redis is not required for the application's primary data, authentication, or school records. When `REDIS_URL` is unset, Django uses a local-memory cache. That cache is separate in each process, so API throttling/cache state is not shared between the two Gunicorn workers in the Railway start command or between backend replicas. For a public production service, use a private Railway Redis service for shared cache/throttle state; Redis remains a cache, not the source of truth. Railway's Redis service is private by default: [Railway Redis](https://docs.railway.com/databases/redis).

For a first deployment serving around 1,000 students in a shared multi-school database, an illustrative low/moderate monthly model is:

| Resource assumption | Low | Moderate |
| --- | ---: | ---: |
| Django backend RAM | 0.5 GB | 1 GB |
| PostgreSQL RAM | 1 GB | 2 GB |
| Combined average CPU | 0.1 vCPU | 0.2 vCPU |
| Persistent database volume | 10 GB | 25 GB |
| Outbound transfer | 20 GB | 50 GB |
| Estimated Railway total | **about $20/month** | **about $40/month** |

This uses Railway's current resource rates and $5 Hobby minimum, which includes $5 of monthly usage. The estimate excludes backups, object/media storage, email delivery, domain registration, payment-provider fees, taxes, and exchange-rate changes. It is one shared application/database stack, not a separate stack for every school. Actual cost depends more on concurrent usage, PDF generation, uploads, and data retention than the student count alone. Start with Railway usage metrics and adjust RAM/CPU after observing real term-time load. Keep Railway backend-to-PostgreSQL traffic on private networking to avoid egress charges. See [Railway resource rates](https://docs.railway.com/pricing/plans) and [private-networking cost guidance](https://docs.railway.com/pricing/cost-control).

A small Redis service might add roughly **$3–5/month** at an illustrative 0.25 GB RAM, low CPU use, and a small persistent volume; Railway bills actual usage, so measure the deployed service rather than treating this as a fixed Redis plan price.

The Cloudflare static frontend has no per-request static asset charge. The API proxy is a Pages Function and therefore counts toward the Workers Free limit of 100,000 requests per day; check usage before onboarding high-traffic schools. See [Pages Functions pricing](https://developers.cloudflare.com/pages/functions/pricing/) and [Workers limits](https://developers.cloudflare.com/workers/platform/limits/).
