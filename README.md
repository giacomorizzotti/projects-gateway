# Projects Gateway

A self-hosted catalog of every web project you run: where each environment lives, what it's built with, which repositories and outside services it uses. On top of it: health checks, domain expiry, a backup planner, a scan of the server itself, and one "needs attention" list that alerts you by Telegram or email.

It's made for one person or a small studio with dozens of sites spread over a home server, a VPS or two, shared hosting and clients' servers. At that size, "where does that site run, and what breaks if this server goes down?" needs a search, not memory.

## What it does

### The catalog

- **Projects**, in groups you define (the dashboard's sections). Each has a client, a status (active, in development, maintenance, discontinued, archived), a one-line description and Markdown notes.
- **Docs**: a project's or a platform's longer texts (a runbook, the architecture, decisions; how a server is set up, what its cron runs, how to restore it), in Markdown, each on a page of its own. Write one in the app or upload a `.md` file, and download it as `.md` again. Text that looks like a secret is refused, as in the standards.
- **jpm tasks** (optional, with `JPM_API_URL` set): link a project to a project, chapter or task list in jpm, and its page lists that place's open tasks, the soonest due first, as you see them in jpm. The gateway reads them with your own sign-in and stores no jpm credential, so the login asks your provider for a token for jpm's API too (RFC 8707 `resource`).
- **Environments**: a project's PROD, TEST, DEV or local copies. Each has its URLs, the platform it runs on, the path there, its runtime, the git branch it runs from, how it's deployed, and whether it's health-checked. One that isn't live yet is marked planned and never checked.
- **Platforms**: where things run. A home server, a VPS, shared hosting, a client's server, a LAN device, third-party hosting or any kind you add, each with its provider, IPv4 and IPv6 addresses (or a dynamic DNS name), hostnames, OS, admin links and cleanup notes. A platform's page shows every project on it: what breaks if it goes down.
- **Repositories** on GitHub, Bitbucket, a host's deploy remote, or local only, each linked to one or more projects, with a status (active, discontinued, archived): the last two are hidden unless asked for.
- **Dependencies** between projects, such as a site using a UI library or an app logging in through an auth server. Each records *how* it's included: a CDN link at a version, a symlink, a build from source, a git clone, a copy or a package. That decides how a change reaches it: at once, at the next build, or only by hand. The dashboard draws them as a tree, with "live", "manual" and "pinned" badges.
- **Technologies** (in categories you define), **services** (the outside accounts projects use: payments, privacy, SMTP, registrars, DNS), **domains** and **clients**.

The dashboard shows a card per project: search by name, client, URL, technology or path, filter by platform, or switch to a tree by dependency, platform, group or client.

### Coding standards

How code is written, secured, tested, documented and deployed in your projects, in Markdown sections on the Standards page. A section is for every project, or only for the projects with what it links: a technology, a service, a platform one of its environments runs on, a client, or the project itself. Each project's page lists the sections it gets. Claude reads them through the connector before working on a project; only the web app changes them. Text that looks like a secret (a private key, a GitHub, Slack, AWS or Telegram token, an API key, a JWT) is refused.

### Live status

- **Health checks**: every public URL, every 15 minutes. A failed request is retried twice. If it still fails, the URL is only marked *failing* and nothing is sent. Five minutes later it's checked again, together with up to three sites that are up on other platforms. It goes *down*, dated from the first failure, only if it fails again while one of those answers. If none answers, the trouble is the gateway's own connection, so nothing is decided. This keeps short DNS or network drops from turning into alerts.
- **Certificates and DNS**: each check also reads the certificate (its expiry and the names it covers), and compares the DNS answer with the platform's addresses, per address family. On a server that renews its own certificates (a platform kind marked so in Settings: home servers and VPSes by default), a name on the certificate that points elsewhere is flagged, because the next renewal would fail.
- **Domains**: the registry is asked once a day (RDAP, and WHOIS for `.it`). Expiry is a warning under 30 days and red under 7, unless the domain renews automatically. Only dates, registrar, nameservers and status are kept, never WHOIS contacts. The page suggests the registered domains it finds in your URLs, and links each domain's registrar and DNS host to their services.
- **GitHub sync**: read-only, every 6 hours, for the repositories of one owner (visibility, language, topics, last push). A repository no project uses, or one deleted on GitHub, needs attention, unless it's discontinued or archived. One archived on GitHub is archived here too.
- **Host scan** (optional): a script on the server, run from cron, writes a JSON snapshot that the worker reads. It covers:
  - git working copies with uncommitted or unpushed work;
  - nginx sites that no environment claims;
  - failed systemd units;
  - files maldet has flagged;
  - security traces: refused sudo, SSH logins and the keys they used, keys that aren't on your list, containers started without a name.
- **Needs attention**: one list of everything amber or red, from all of the above. A red item is announced once when it appears and once when it clears, by Telegram, email or both.

### Backups

A planner in the gateway, and an agent on each server.

- **In the gateway** you define targets (folders) and jobs: a MySQL dump, a folder zip, an SQLite copy (through its backup API, safe while the app writes) or the newest file of a kind (`*.sql.gz`) a cron job left in a folder, daily, weekly, monthly or yearly at a set hour.
- **The agent** is one Python file with no dependencies, run from cron every 15 minutes. It checks in, makes each due backup in the job's first target, verifies it, copies it to the other targets, keeps the newest N where a target says so, and reports every run and the free space left.
- **"Back up now"** runs a job at the agent's next check-in.
- **Limits:** the agent's own config file, on its server, sets which folders it may read and write. Nothing the gateway sends can widen them.
- **Jobs proposed by Claude** (through the connector's `set_backup_job`) wait for your approval on the Backups page. Until you approve one, the agent isn't even told about it.
- **Off the server, without SSH:** a target can be *stored by the gateway*. Any server's agent then uploads its runs there over HTTPS, so a VPS's backups can land on a NAS at home.
  - The agent encrypts each file with [age](https://age-encryption.org), to public keys in its own config. The gateway never has the private key, can't change the recipients, and refuses anything that isn't an age file. Keep the private key off the gateway's server, in two places.
  - The gateway takes an upload only with a one-time ticket, given at check-in to a run that's due. It names the file itself, checks its size and checksum, and writes only while a marker file is in its upload folder, so a dropped share can't fill the local disk.
  - Old uploads are deleted by age, never below the newest N, so a flood of uploads can't push the good copies out.

### Quotes

Economic quotations for your clients, composed from a library instead of copied from the last one, which carries the previous client's name and typos along.

- **The library**: blocks of Markdown text in groups (the document's sections, in your order), each with the "details" line it shows when it's included or declined, and its default price lines: an amount that's one-off, per year or per month, optionally hours, and which state of the section shows it. A block can be in every new quotation, and can name the service it sells.
- **A quotation** has a number (`Q-2026-001`, one sequence per year, never given twice; you can change it in the quotation's Edit form, and typing a higher one moves the sequence on past it), a date, a client (its billing details are copied in, and can be edited there), an introduction, the issuer (typed in each one) and a status. Each block of the library is included, optional (shown with its price, never in the total), declined (shown with its "not requested" line) or left out. A block is **copied** when it's added, with `{client}`, `{project}` and `{date}` filled in, so editing the library never changes a quotation already made; "Copy again from the library" refreshes one block on purpose. The order is the exception: reordering the library's groups or blocks reorders the draft quotations too, so a draft's page and its printout agree. Sent, accepted and declined ones keep the order they went out with.
- **The total** is the one-off lines plus the first year of the yearly ones. Monthly lines are listed apart, and so are the optional ones.
- **Print / PDF**: the document alone, laid out for A4 and in Italian, saved with the browser's Print. Validity, payment terms and a tax note come from the defaults on the Library page, copied into each new quotation.
- **Download .md**: the same document as one Markdown file (`<number>.md`), to keep a plain copy or paste it into another editor. Single line breaks are kept as hard breaks, as the app shows them.

### Claude connector

An optional remote MCP server at `/mcp`. Add it once to Claude as a custom connector, and every Claude session on that account can read the catalog and keep it up to date (Claude Code included):

- **Reads:** the catalog's vocabulary with every project on one line (`get_catalog`), which project a name, URL, domain, repository or folder belongs to (`search`), everything about one project, with its live status, its backup jobs, its docs (and those of the platforms it runs on) and what needs attention (`get_project`), one doc of a project or a platform (`get_project_doc`), and the coding standards for a project, as Markdown (`get_standards`). The standards are read-only here: they're instructions to every Claude session, so no session can rewrite what the next one is told.
- **Writes:** `create_project`, `update_project`, `update_repository`, `set_environment`, `set_dependency`, `set_domain`, `set_backup_job` and `set_project_doc`.
  - `set_domain` sets where one of a project's domains is renewed and where its DNS is edited (two services), whose it is, auto-renew and notes. A domain not tracked yet is tracked and linked to the project, and the registry is asked about it within minutes.
  - `set_backup_job` only proposes: a new job runs once you approve it on the Backups page, and an approved job changes only there (through the connector: its notes, and "back up now"). So no session can quietly weaken a backup that runs.
  - `set_project_doc` creates a project's or a platform's doc, or replaces its whole text. The change log keeps the text before, so a bad rewrite can be put back.
  - They go through the same validation as the web forms.
  - They name things by slug or name, never by id, so the approval Claude asks for reads "Rental shop", not "project 12".
  - Technologies, services and repositories are added or removed one at a time, never replaced as a whole.
  - Nothing is ever deleted.
- **A change log:** every write is kept with each field's value before and after. It's on the Status page ("Catalog changes"), and the latest few are on the project's page.
- **Sign-in:** through your OpenID Connect provider, as for the web app; only users added with `add_user` get in. Each token is checked at the provider's introspection endpoint and must have been issued for this connector.

### Also

- **Settings**: project groups (order, hidden from the dashboard), technology categories, clients (with the billing details quotations copy), technologies, platform kinds (and whether a kind's servers renew their own certificates) and repository hostings. Each can be renamed, and deleted once nothing uses it.
- **Search everything** with Ctrl+K (⌘K on a Mac) or the header's button: projects, environments (by URL, path or branch), platforms (by address or hostname), repositories (by remote or path), services, domains, technologies, clients, the standards' text, the docs' text, backup jobs, what needs attention and the pages. Every word typed must match, accents don't count, and Enter opens the best match.
- **Installable as an app** (a PWA manifest). There's no service worker, because nothing is useful offline behind a login.

## Design choices

- **No secrets in the catalog.** It records where a secret lives ("the `.env` in `/srv/app` on the VPS"), never the secret itself. The GitHub, Telegram and SMTP credentials live in `.env` only and never reach the browser.
- **Read-only towards everything it watches.** The checks are plain HTTP requests, the GitHub token needs read access only, and the host scan never fetches or writes. It runs git without taking locks and strips credentials from remote URLs.
- **The containers never see the server's project folders.** What only the host can see (systemd, nginx, git working copies, logs) arrives as the host scan's JSON file. Mounting the projects folder would hand the app every project's `.env`.
- **Ports on 127.0.0.1 only**, behind a reverse proxy on the host that handles TLS. Docker's published ports bypass host firewalls such as UFW.
- **No sign-ups.** Login is OpenID Connect (Authorization Code with PKCE) through the provider you choose. Only the usernames you add with `add_user` get in, and each is tied to its provider account at its first login, so someone who later takes that username on the provider can't get in. Production has no password login and no Django admin.
- **Small on purpose**: SQLite, one app container and one worker container, with no message queue and no cron inside Docker.

## How it fits together

```
browser ── HTTPS ── reverse proxy (host) ── 127.0.0.1:8040 ── app: gunicorn, Django API + the built Vue app
                                                                │
                                                       data/    SQLite (WAL)
                                                                │
host cron ── deploy/scan_local.py ──> data/scan.json ───────── worker: checks and confirmations, domains,
                                                                        GitHub sync, scan import, notifications
host cron ── deploy/backup_agent.py <── HTTPS /api/agent/ ──>  app
Claude ── HTTPS /mcp ── reverse proxy ── 127.0.0.1:8041 ────── mcp (optional): the Claude connector, on the same database
```

The app and the worker run from the same image. The worker loops on a 5-second tick, and "Check now" in the app is picked up within seconds.

## Stack

- **Backend**: Python 3.12, Django 5.2, Django REST framework, django-filter, requests, WhiteNoise, gunicorn. The database is SQLite. The Claude connector uses the MCP Python SDK on uvicorn.
- **Frontend**: Vue 3, Vite, Pinia, Vue Router, [mini](https://github.com/giacomorizzotti/mini) (CSS) and [mini_vue](https://github.com/giacomorizzotti/mini_vue) (components), Iconoir icons, d3-hierarchy for the trees, marked and DOMPurify for the notes.
- **Deployment**: Docker Compose.

## Before you try it

It grew out of one person's setup, and a few things still assume one like it:

- **Login** needs an OpenID Connect provider that publishes a discovery document: Keycloak, Authentik, Authelia, Zitadel, GitLab, Google, django-oauth-toolkit and most others do. Register a public client (PKCE, no secret) with `…/callback` as its redirect URI, and let the app's origin call the provider's token endpoint (CORS). There's no local login, and GitHub can't be used: it isn't an OpenID Connect provider.
- **mini** must be checked out next to this repository (`../mini`) when you build: `frontend/src/mini` is a relative symlink into it, and `docker-compose.yml` passes it to the Docker build (`MINI_DIR` points elsewhere).
- **The host scan** looks for git repositories under `/home/projects` and nginx sites in `/etc/nginx/sites-enabled`. It's written for Ubuntu with systemd, nginx and certbot.

## Development

You need Python 3.12 and Node 22, and mini next to this repository.

```bash
git clone https://github.com/giacomorizzotti/mini ../mini

python3 -m venv venv
venv/bin/pip install -r backend/requirements.txt
(cd frontend && npm ci)

cp .env.example .env
# In .env: DJANGO_DEBUG=True, DATA_DIR=/absolute/path/to/this/repo/data/dev, OIDC_ISSUER, OIDC_CLIENT_ID
mkdir -p data/dev

cd backend
../venv/bin/python manage.py migrate
../venv/bin/python manage.py seed_dev_data --user <your username on the provider>
cd ..

./dev.sh start      # migrates the dev database, then Django on 127.0.0.1:8010, Vite on http://localhost:5180
```

- **Demo data:** `seed_dev_data` fills the development database with invented data from `seed/demo.yaml`. The domains end in `.example` and the addresses come from the documentation ranges. It also makes up live status around that data, so every page and every kind of "needs attention" item has something to show.
- **Safety:** it refuses to run without `DJANGO_DEBUG`, or when the settings point at the production database.
- **What stays still in dev:** no worker runs there, so the made-up status stays as it is.
- **Login:** it goes through your provider in development too. Register `http://localhost:5180/callback` as a redirect URI, and allow `http://localhost:5180` as an origin.
- **Your machine only:** both dev servers listen locally. Don't start Vite with `--host`: a dev server reachable from the internet runs whatever it's asked to.

Tests:

```bash
cd backend && ../venv/bin/python manage.py test
```

## Production

1. **Configure.** Check out mini next to this repository, and fill in `.env` (see [Configuration](#configuration)). Docker Compose reads it too, and won't start without these:
   - `DJANGO_SECRET_KEY`, `SITE_URL`, `OIDC_ISSUER` and `OIDC_CLIENT_ID`;
   - `GATEWAY_HOST`, your host name;
   - `GATEWAY_UID` and `GATEWAY_GID`, the user the containers run as, which should own `./data`.

   Nothing about your deployment is built into the image: the frontend reads its sign-in settings from the API when it starts.
2. **Start:** `docker compose up -d --build`. Migrations run when the app starts. The app listens on `127.0.0.1:8040` (`GATEWAY_PORT`), and `./data` holds the database.
3. **Proxy:** put a reverse proxy in front. There's an nginx example in `deploy/` for use with certbot.
4. **Let yourself in:** `docker compose exec app python manage.py add_user <username> --name "Your Name"`, with your username on the provider. Your first login ties the account to you.
5. **Fill the catalog** in the app, or seed an empty one from a YAML file in `seed/demo.yaml`'s format: `manage.py import_inventory <file>`.

Optional parts:

- **Host scan**: `*/15 * * * * /usr/bin/python3 /path/to/repo/deploy/scan_local.py` in the crontab of a user who can read the projects. It writes `data/scan.json`. Set `SCAN_PLATFORM` to the slug of the platform it describes. For the security traces, that user needs the `adm` group (the auth log and the docker journal).
- **Security watch**: root's and the other accounts' `authorized_keys` files are readable by root only. A root cron job writes their fingerprints where the scan can read them. Put it in `/etc/cron.d/projects-gateway-watch` (owned by root, mode 644), and create `/var/lib/projects-gateway-watch` first, readable by the scan's user:
  ```
  */15 * * * * root for f in /root/.ssh/authorized_keys /home/*/.ssh/authorized_keys; do [ -f "$f" ] && ssh-keygen -lf "$f" | sed "s#^#$f #"; done > /var/lib/projects-gateway-watch/authorized_keys.tmp 2>/dev/null; mv /var/lib/projects-gateway-watch/authorized_keys.tmp /var/lib/projects-gateway-watch/authorized_keys
  ```
  Then list the keys you expect in `SSH_KNOWN_KEYS`. Any other key is red.
- **Backup agent**:
  1. Copy `deploy/backup_agent.py` to the server. It runs as an installed copy, so editing the repository never changes what runs.
  2. Write its config file: `gateway`, `token_file`, `source_roots`, `target_roots`, `credentials_dir`, `log_file`. To upload to targets the gateway stores, also `upload_recipients` (age public keys: post-quantum `age1pq1…`, or legacy `age1…`), and optionally `work_dir` (scratch space) and `age` (the command's path: cron's `PATH` has no `/usr/local/bin`). Install `age` too: version 1.3 or later for post-quantum keys. Distribution packages can be older; the official releases come with checksums.
  3. Create its token with `manage.py agent_token <platform-slug>`. It's printed once and stored hashed.
  4. Add the agent to cron every 15 minutes. `--dry-run` shows its plan without running anything.
  5. Run it as a user of its own, with read access to its `source_roots` only. On a server where something else makes the dumps (a root cron job writing into `/backup`), give it just that folder: it never needs the live databases or Docker.
- **Backup uploads** (targets stored by the gateway):
  1. Set `BACKUP_UPLOAD_DIR` to the host folder that receives them, e.g. a NAS share, and put an empty `.projects-gateway-uploads` file in it.
  2. In the reverse proxy, give `/api/agent/upload/` a larger body limit, with request buffering off (see the nginx example). `BACKUP_UPLOAD_MAX_BYTES` caps one upload (2 GiB by default).
  3. Make a pair of age keys on your own computer (`age-keygen -o backups.key`; since age 1.4 that's a post-quantum key, `age1pq1…`, which age itself now recommends over the legacy X25519 kind). Put the public key in each uploading agent's `upload_recipients`, and keep the private key off the gateway's server, in two safe places. Without it, the uploads can't be restored.
  4. Add a target stored by the gateway, with a folder under `/uploads`, and pick it in the jobs.
- **GitHub**: `GITHUB_OWNER`, plus a fine-grained token with read-only metadata access.
- **Notifications**: a Telegram bot, SMTP, or both. `manage.py notify_test` sends a test message on every channel set up (and prints your Telegram chat ID).
- **Claude connector**:
  1. **On the provider:**
     - Register a confidential client that may introspect tokens, and put its id and secret in `MCP_INTROSPECTION_CLIENT_ID` and `MCP_INTROSPECTION_CLIENT_SECRET`.
     - The provider must bind the tokens Claude asks for to `SITE_URL/mcp` (RFC 8707 resource indicators, the token's `aud`).
     - Claude's own client has to be allowed to sign in: by dynamic client registration, by client ID metadata documents, or registered by hand, depending on the provider.
     - The introspection endpoint is read from the provider's discovery documents. Set `MCP_INTROSPECTION_ENDPOINT` if they don't list it.
  2. **Start it:** add `COMPOSE_PROFILES=connector` to `.env` and run `docker compose up -d --build`. The `mcp` service listens on `127.0.0.1:8041` (`GATEWAY_MCP_PORT`).
  3. **Proxy:** in the reverse proxy, route `/mcp` and `/.well-known/oauth-protected-resource` to that port (see the nginx example).
  4. **Check:** `curl -i -X POST https://<host>/mcp` should answer 401, with a `resource_metadata` link.
  5. **Add it to Claude:** in claude.ai, add a custom connector with the URL `https://<host>/mcp`, then sign in.
  6. **To try it locally:**
     - Run `manage.py mcp_serve --dev-user <username> --port 8011`. It has no auth, listens on 127.0.0.1, and needs `DJANGO_DEBUG=True`.
     - Then add it to Claude Code with `claude mcp add --transport http gateway-dev http://127.0.0.1:8011/mcp`.

## Configuration

Everything comes from `.env` at the repository root. `.env.example` explains each setting.

| Variable | What it's for |
|---|---|
| `DJANGO_DEBUG` | `True` in development only. When it's off, `DJANGO_SECRET_KEY` is required. |
| `DJANGO_SECRET_KEY` | Django's secret key. |
| `DJANGO_ALLOWED_HOSTS` | The host names the app answers to, comma-separated. |
| `DATA_DIR` | Where the database and `scan.json` live. The default is `data/`; the containers always use `/data`. |
| `SITE_URL` | The app's public address, for the links in notifications. |
| `OIDC_ISSUER` | The OpenID Connect provider's issuer, as its discovery document names it. The endpoints come from that document, which is read once an hour. |
| `OIDC_CLIENT_ID` | The app's public client on the provider (PKCE, no secret). |
| `OIDC_USERNAME_CLAIM` | The claim holding the username given to `add_user`. The default is `preferred_username`. |
| `GATEWAY_HOST`, `GATEWAY_UID`, `GATEWAY_GID`, `GATEWAY_PORT` | Docker Compose: the public host name, the user the containers run as, the port on 127.0.0.1 (default 8040). |
| `MINI_DIR` | Docker Compose: where mini is checked out. The default is `../mini`. |
| `COMPOSE_PROFILES` | `connector` starts the Claude connector's container. |
| `MCP_INTROSPECTION_CLIENT_ID`, `MCP_INTROSPECTION_CLIENT_SECRET`, `MCP_INTROSPECTION_ENDPOINT`, `GATEWAY_MCP_PORT` | The Claude connector: its confidential client on the provider, the introspection endpoint if the discovery documents don't list it, and its port on 127.0.0.1 (default 8041). |
| `GITHUB_OWNER`, `GITHUB_TOKEN`, `GITHUB_SYNC_HOURS` | The GitHub sync. It's off without a token; the default interval is 6 hours. |
| `HEALTH_CHECK_MINUTES` | How often the URLs are checked. The default is 15. |
| `SCAN_PLATFORM` | The platform the host scan describes. |
| `SSH_KNOWN_KEYS`, `SECURITY_SINCE` | The SSH key fingerprints allowed on the server, and the moment before which security traces are ignored. |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Notifications by Telegram. |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `NOTIFY_EMAIL_TO` | Notifications by email. Port 465 is SSL, 587 is STARTTLS. |
| `SECURE_SSL_REDIRECT`, `SECURE_HSTS_SECONDS` | HTTPS settings when `DJANGO_DEBUG` is off. |
| `MINI_CSS_DIR` | Where mini's SCSS is, at build time. |
| `LOG_LEVEL` | The logging level. The default is `INFO`. |

## Management commands

Run them from `backend/` with `../venv/bin/python manage.py …`, or in the container with `docker compose exec app python manage.py …`.

| Command | What it does |
|---|---|
| `add_user <username> --name "…" [--rebind]` | Lets a provider account in. Nobody gets in otherwise. `--rebind` forgets which provider account the user signs in as, so the next login with that username ties it again, e.g. after the account was replaced. |
| `import_inventory [file]` | Seeds an empty catalog from YAML (the demo by default). It refuses when the catalog isn't empty. |
| `seed_dev_data [--user …]` | Replaces the development database with the demo data and made-up status. |
| `refresh_dev_db` | Replaces the development database with a snapshot of the production one, read through SQLite's backup API, then migrates the copy. |
| `migrate_dev_db` | Applies the migrations the development database is missing; `./dev.sh start` runs it first. It refuses the production database. |
| `check_health [--notify]` | The worker's run now (the checks and the host scan), then prints what needs attention. |
| `notify_test` | Sends a test message on every channel set up. |
| `sync_github` | Runs the GitHub sync now. |
| `agent_token <platform>` | Creates a backup agent's token. |
| `worker` | The background loop the worker container runs. |
| `mcp_serve [--dev-user …] [--port …]` | The Claude connector, which the `mcp` container runs. With `--dev-user`, for development only, it runs without auth as that user, on 127.0.0.1. |

## Layout

```
backend/
  gateway/      settings (from .env), URLs, the single-page app's fallback view
  accounts/     login: the provider's discovery document, bearer tokens checked at its userinfo; add_user
  catalog/      the catalog's models and API, the GitHub sync, the worker
  monitoring/   health checks, the host scan's reader, "needs attention", notifications
  domains/      domains and registry lookups
  backups/      the backup planner and the agents' API
  standards/    the coding standards: sections, which projects each is for, the text Claude reads
  projectdocs/  the docs of projects and platforms (Markdown)
  quotes/       quotations: the library of blocks, numbers, copying, totals
  connector/    the Claude connector: a remote MCP server over the catalog (mcp_serve)
frontend/       the Vue app: views, forms, stores
deploy/         scan_local.py and backup_agent.py (run on the host), an nginx example
seed/           demo.yaml, invented data for development and the tests
dev.sh          both dev servers in the background
private/        (gitignored) your deployment's own notes, if you keep any
```

## License

MIT, see [LICENSE](LICENSE).
