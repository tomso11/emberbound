# Private Cloudflare hosting

The Cloudflare Worker runs the existing Python rules and SQLite transaction logic. It serves the same web UI and uses D1 for the authoritative save. Each mutation checks the displayed save revision and atomically publishes the next revision. Retrying the same command ID returns its original result even if a newer revision exists. Report imports retain their source and report identities. A conflicting edit asks the player to review the refreshed save before retrying.

The production Worker checks the canonical HTTPS origin. In password mode, a randomly generated private password is stored as a Worker secret and creates a signed, expiring, HTTPS-only session cookie. Cloudflare Access is also supported with signed assertion verification. Authentication precedes asset and save access. POST requests require a same-origin `Origin` header. Provider secrets are Worker secrets. The API, external previews and password attempts have separate rate limits. [Cloudflare Access token validation](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/) · [Worker rate limiting](https://developers.cloudflare.com/workers/runtime-apis/bindings/rate-limit/)

## Deployment notes

Emberbound runs on Cloudflare Workers Free with a D1 database named `emberbound`. In password mode, a randomly generated private password is stored as a Cloudflare Worker secret (and kept locally outside source control), and optional classifier provider keys such as OpenRouter are configured as Worker secrets. Cloudflare Zero Trust is optional when using password authentication.

Before moving a personal save, verify a synthetic restore check first, then transfer via **Chronicle → Restore** and compare the re-exported snapshot against a private pre-cutover backup kept outside the repository.

## Stage and provision

The local Cloudflare runtime passed signed-access checks, verified export and restore with a synthetic save, and resolved conflicting writes without duplicating an activity. A Cloudflare account, its Access application, and the owner's allowed email are required for an actual deployment.

Run `python3 cloud/smoke.py` with Node 22 and `uv` to repeat the check on local HTTPS and D1 using only synthetic data.

1. Install Node 22 or newer and `uv`. Run the following from the repository root. The staging script copies only the Worker modules, migration, and public web assets. It excludes the local database, backups, inbox, and credentials.

   ```sh
   stage_dir="$(mktemp -d)"
   python3 cloud/stage.py "$stage_dir/worker"
   cd "$stage_dir/worker"
   npm install
   ```

2. In the intended Cloudflare account, use Wrangler to create a dedicated D1 database and set its database ID in the staged configuration. Apply the migration with `npx wrangler d1 migrations apply emberbound --remote`.
3. Set `APP_ORIGIN` to the exact HTTPS URL without a trailing slash. For password mode, set `AUTH_MODE = "password"` and upload a randomly generated password of at least 32 characters as the `EMBERBOUND_PASSWORD` Worker secret. Enable `workers_dev` for the free hostname and leave preview URLs disabled. For Cloudflare Access, set `AUTH_MODE = "access"` and configure the issuer, audience and email with an application Allow policy for the owner. [Cloudflare Access for Workers](https://developers.cloudflare.com/workers/configuration/cloudflare-access/) · [Workers.dev routes](https://developers.cloudflare.com/workers/configuration/routing/workers-dev/)
4. Deploy from the staged directory with `uv run pywrangler deploy`. Optionally set `OPENROUTER_API_KEY` and `TYPESAFE_API_KEY` through `npx wrangler secret put <name>`, or set them in the Worker dashboard. A fresh session without legitimate Access credentials must be denied on the page and each private endpoint. Verify the same save from two signed-in devices, and verify that an outdated mutation returns a conflict. [Python Workers setup](https://developers.cloudflare.com/workers/languages/python/)

## Save transfer and recovery

Before cutover, pause local writes and export from **Chronicle**. Keep that export in a private location. Test a synthetic restore in the deployed staging environment before using the personal export. Then sign in to the hosted app, use **Chronicle → Restore**, and export the hosted save again. Each export has its own timestamp and checksum. Compare the decoded `snapshot` objects privately and check the activity and commitment counts on both devices. The restore verifies the backup checksum, rules, ledger, and SQLite integrity before publishing the replacement.

The hosted D1 database still stores one compressed SQLite snapshot; the ruling log lives inside that save, so no new D1 table or SQL migration is required. After this Worker version is deployed, opening an existing save backfills unknown proposals for activities recorded before the log existed. The next successful write publishes that backfill. Chronicle exports and restores keep the log with the rest of the snapshot. Older backups without `ruling_log` remain restorable.

Use the online save for subsequent writes after verification. A local save is a separate database, so parallel local writes will diverge. Keep periodic private Chronicle exports for independent recovery. Cloudflare D1 Time Travel also permits point-in-time replay within seven days on Free. Coordinate any database-level rollback with every device and reload the app afterward. [D1 Time Travel](https://developers.cloudflare.com/d1/reference/time-travel/)

## Free-tier limits

Workers Free includes 100,000 requests per day and 10 ms of CPU per invocation. D1 Free includes 5 million rows read per day, 100,000 rows written per day, and 5 GB total storage. Cloudflare Zero Trust's free plan covers up to 50 users. The custom domain and AI model usage are separate potential costs. [Workers limits](https://developers.cloudflare.com/workers/platform/limits/) · [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/) · [Zero Trust plans](https://www.cloudflare.com/plans/zero-trust-services/)

Emberbound bounds each snapshot to 4 MiB compressed and 32 MiB uncompressed, and hosted restore requests to 8 MiB. Each successful write replaces the save chunks and counts toward D1 row limits. A D1 quota failure leaves the authoritative revision intact and returns a retryable error. A platform request or CPU limit can interrupt a response, even after a commit. Retry the same activity batch to recover its result safely. The local runtime probe verifies compatibility. Production Free CPU headroom still needs to be measured with a representative synthetic save before moving personal data.
