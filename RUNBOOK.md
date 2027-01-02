# Runbook

Operational procedures for bmweis.com — written to be followed under stress,
by Brian or by an agent acting for him. Every command here was verified
against the code as of July 2026; the restore path was rehearsed end-to-end
(see the last section for the transcript).

Related reading: `ARCHITECTURE.md` (deployment map, auth model),
`CLAUDE.md` (env-var table, deploy flow).

---

## 1. Restore `library.db` from a Google Drive snapshot

**When:** the production database on the Railway volume is corrupt, was
accidentally bulk-deleted from, or the volume was lost/recreated.

**What you're restoring from:** the daily (bumped from weekly, 2026-08) off-site
snapshots in Google Drive, named `library-YYYYMMDD-HHMMSS.db`, retained per
`linklib.backup.prune_old_backups()`'s policy (most recent 14 unconditionally,
plus one per week for 8 further weeks, everything older deleted). The daily
cadence comes from a Railway Cron Service in the same project (§7 below),
the primary trigger — the in-app `linklib/backup.py::maybe_backup` bonus trigger
is still separately debounced to once per 168 h, checked against the most
recent success recorded in `backup_log` (2026-09: a standalone `.last_backup`
marker file used to track this instead — retired because the file only
updated on this debounce's own successful runs, not on the daily cron's, so
it silently went stale relative to what was actually happening; `backup_log`
is already the real record of every attempt, so the debounce now reads that
directly). Every snapshot is produced via SQLite's
online backup API, so it's a consistent, self-contained file — no WAL sidecar
needed.
They land in a Drive folder named **"CFO Navigator — Library Backups"**,
owned by the Workspace account behind `GOOGLE_OAUTH_REFRESH_TOKEN`. The app
creates this folder itself on the first successful backup and remembers its
id in the `settings` table (`backup_drive_folder_id`) — it deliberately
doesn't target a folder made by hand in the Drive UI, since the refresh
token is minted with the narrow `drive.file` scope, which can only see
files/folders the app created via the API (a hand-made folder 404s no
matter how correct its id is — see `linklib/backup.py`'s module docstring
for the full story). `/admin/library-backup` shows a live link to the
current folder. `GOOGLE_DRIVE_FOLDER_ID`, if set, overrides this and takes
priority — normally left unset. The override is read fresh on every backup
attempt (not cached at startup), so setting or clearing it in Railway takes
effect on the very next attempt — no redeploy needed.

### Before any restore — download the current database

Do this first, even if the database is damaged. It may hold saves newer than
the Drive backup you restore from, and it is the only way back if the restore
is a mistake. Log in as admin, open `/admin/library-backup` and click
**Download library.db** (or open `/admin/library-backup/download-db`).

> **There is no restore by uploading a file.** The upload form and
> `POST /admin/library-backup/upload-db` were removed in 2026-10. bmweis.com is
> behind Cloudflare, which rejects request bodies over 100 MB on the Free plan,
> and `library.db` is about 254 MB, so a browser upload could never work at
> production size (the 2026-10-06 rehearsal ran about 55 minutes and the app never
> logged the POST, §4).
>
> **Path D (new, 2026-10): the Restore backup button.** On
> `/admin/library-backup`, each backup in the Drive list has **Restore backup**.
> It opens a confirmation page (**Check this backup** on that page downloads and validates only;
> restoring needs you to type `RESTORE`). The server downloads the backup from Drive
> itself, so nothing passes through Cloudflare. It runs the same script as Path C.
> The result panel at the top of the page shows a running job, or a finished or failed
> one for 30 minutes; after that it disappears. The **Backups in Drive** table is the
> record: one row per backup file, with its article count, its latest check and
> latest restore (each with its date and who ran it, and the reason when it did not succeed), plus a red row for each failed or interrupted run.
> The page shows the stage, elapsed time and the last log lines, and says
> **Interrupted** with recovery steps if the process dies. Use Path C (the terminal)
> when the app is down or the page will not load.
> It records `restore-status.json`, `restore.log` and `restore-audit.jsonl` in `/data`
> (not in the database). Backups and background jobs are refused while it runs.
> After it finishes the app refreshes its own caches and the feed list, so no restart
> is needed. If the page says to restart, restart the service in Railway.
> If the swapped file fails its checks, the script puts the previous database back
> and the page says **rolled back**.
>
> Each backup row also has **Check backup**: one click, no typed word, downloads and
> validates and swaps nothing. If the script refuses before it changes anything, the panel
> says **Nothing was changed** and why, and you can try again. A refusal is not a
> failure: look at `restore.log` only if the reason is not clear.
>
> **Pick a quiet moment.** The site keeps serving during a restore. A request already
> running at the instant of the swap keeps reading the old file and any save it makes
> then is lost (the old file survives only as `pre-restore`). A request that opens the
> database in the few microseconds between the swap and the removal of the old `-wal`
> and `-shm` files could briefly read old pages through them. Both are very unlikely
> at this traffic. A write in that window is the one case that could harm the restored
> file; the post-restore article count and the pre-restore copy are your check. For the first live rehearsal,
> pick a time nobody is saving anything.

### Undoing a deleted benchmark report

Deleting a report (Benchmark figures, the report's edit page, then Delete) cannot be undone from the app. To get one back, either load the figures zip again (the report and its figures return; scoped slice map rows do not, so load the slice map TSV again too) or restore a Drive snapshot made before the delete (Path A or C below; every change since that backup is lost). The "Recent deletes" table at the bottom of `/admin/fpa-buddy/figures` and `figures-audit.jsonl` beside the database show what was removed.

### Path B — the app is down or won't boot

If the DB is so broken the app crashes on boot (rare — the schema script is
additive and re-runnable), the admin page isn't reachable and you need a
shell on the volume:

1. In the Railway dashboard, confirm the crash is DB-related from the deploy
   logs before touching anything.
2. Use the Railway CLI to get a shell in the service container
   (`railway ssh`, after `railway link` to the project — check
   `railway --help` for the current incantation; the CLI changes more often
   than this file).
3. On the volume (the directory `LINKLIB_DB` points at): move the broken
   file aside (`mv library.db library.db.broken`), don't delete it. Also
   move aside `library.db-wal` / `library.db-shm` if present.
4. Get the snapshot onto the volume with Path C's script (it works with the
   destination missing, so no restart or empty schema is needed first).

### Path C — restore from Drive on the container (works at any size)

`scripts/restore_from_drive.py` runs on the Railway container, pulls the
snapshot from Drive with the same OAuth variables the daily backup uses, checks
it, and swaps it onto the volume. Nothing passes through Cloudflare or your
home connection. It works whether the app is up or down.

```bash
railway ssh                      # then, inside the container:
cd /app
python -m scripts.restore_from_drive --db /data/library.db --list
python -m scripts.restore_from_drive --db /data/library.db --dry-run
python -m scripts.restore_from_drive --db /data/library.db --yes-replace-live
```

- `--list` prints each snapshot's name, size, date and, when the live database
  still opens, its article count. Without `--snapshot NAME_OR_ID` the script
  uses the newest.
- `--dry-run` downloads and validates (size and md5 against Drive,
  `PRAGMA integrity_check`, the FTS5 self-check, article count) and writes
  nothing to the destination. Run it first.
- Without `--yes-replace-live` it refuses to replace a destination that exists.
  A destination that does not exist (a scratch path, or a lost volume) needs no
  flag.
- Before swapping it keeps the current file as
  `/data/library.db.pre-restore-<timestamp>` (a hard link, so no extra space; a
  full copy if the volume cannot link). After a successful swap it deletes older
  `pre-restore` copies and keeps this one, so check `ls -lh /data` shows exactly
  one. It also removes stray `.restore-*.tmp` files at the start. If the swapped
  file fails its article-count or integrity check, it puts the kept file back.
- **Free space needed:** the snapshot size plus 16 MB (about 270 MB today), in
  the same directory as the destination. If links are unsupported, add the size
  of the current database. The script refuses before downloading if it is short.
- It validates before swapping, uses `os.replace`, and removes `-wal` and `-shm`,
  the same as the old upload route did. See the restart step in the checklist below.
- The script needs `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` and
  `GOOGLE_OAUTH_REFRESH_TOKEN` in the container's environment. Check with
  `railway ssh` then `env | grep -c GOOGLE_OAUTH` (expect 3).
- The Drive folder id normally lives in the database's `settings` table. If
  the database is gone, the script finds the folder by name instead. If it
  reports more than one match, pass `--folder-id`.
- It does not run the post-restore checklist below. Do that by hand.
- It writes `restore-status.json`, `restore.log` and `restore-audit.jsonl` beside the
  database (one line per attempt, now with the start time and article count), with
  `--audit-user terminal` unless told otherwise. The table on the page reads it.

### Post-restore validation checklist

- [ ] **After a terminal restore (Path C), restart the service in Railway first.** (The button, Path D, refreshes these itself and tells you if it could not.) The restore swaps the file under the running app, which keeps three things in memory: the admin badge's check cache (about 2 minutes), the web-search site list (`preferred_domains`, cached until restart), and `preferred_sites.opml`, which is rewritten from the `feeds` table only at boot. Without a restart, a restored feed list is not reflected in FP&A Buddy's web search.
- [ ] `https://bmweis.com/health` returns `{"ok": true}`
- [ ] Log in as admin, open `/read?view=saved` — article count and recent items look right
- [ ] FTS search works (search something specific on `/read?view=saved`, or
      `GET /api/search?q=netsuite` with the token) — the FTS index travels
      inside the DB file, so if the file is good, search is good
- [ ] `/admin/inbox/contact-submissions` loads (spot-check non-article tables) — the
      Archive Queue itself (`/admin/library/queue`) was retired in 2026-09 (PR 3), so
      there's no longer a queue page to check here
- [ ] Open `/admin/checks` and look at **Figures loaded match their manifests**.
      A snapshot taken before a figures load is missing or short on those
      reports, and the row names each one. Fix it by loading the same figures
      zip again at `/admin/fpa-buddy/figures` (a reload is idempotent). The load
      history is in `figures-audit.jsonl` beside the database, which the
      restore does not replace.
- [ ] Check the **Metric name map** line on `/admin/fpa-buddy/figures`. The map
      (`metric_name_map`) lives inside `library.db`, so a restore to an older
      snapshot drops mappings loaded since. Keep the approved TSV files outside
      the database and upload them again there (preview, then load; a reload is
      idempotent and takes effect on the next lookup). **Export the map before
      you restore an older snapshot** (`Export map as TSV` on the same page, all
      columns, loads back unchanged) and load that file again after. The same
      goes for the **Slice map** and **Metric folds** (SV2): both live in
      `library.db` too, each has its own `Export ... as TSV` button on the same
      page, and each loads back unchanged. A name-map export carries a
      `report_slug` column once any row is scoped to a report; keep it, since
      the load needs it to put those rows back.
- [ ] If you restored an older snapshot: diff against the step-1 download
      for member saves / contacts / ask history created since the snapshot,
      and re-add anything worth keeping (article re-saves are idempotent —
      URL is the natural key)
- [ ] Trigger a fresh off-site snapshot: `POST /admin/backup-now`
      (admin cookie or `?token=`), so Drive holds a copy of the restored
      state. Note the in-app `maybe_backup` bonus trigger won't fire on its
      own right away if `backup_log`'s most recent success is still within
      its 168h debounce window — but the daily Railway Cron Service (§7,
      Phase O) bypasses that debounce, so it isn't the only path back to a
      fresh snapshot.
- [ ] Confirm that snapshot on `/admin/library-backup` — the status banner
      should read green with this restore's timestamp, and the top row of **Backups in
      Drive** should be the new snapshot with an Articles count matching what you
      just validated above (not just that the request returned 200).

---

## 2. Rotate `LINKLIB_SAVE_TOKEN` (and re-grab the bookmarklet)

**When:** the token leaked (it's embedded in plaintext in the bookmarklet
JS, so treat any exposure of the bookmarklet snippet as a leak), or on
general hygiene grounds.

**Know the blast radius before you rotate.** The token is not just the
bookmarklet's secret; two other env vars *fall back to it* when unset:

| If this is unset in Railway… | …then rotating the save token also |
|---|---|
| `LINKLIB_PASSWORD` | nothing about login (the shared-secret login was retired, issue #627); it still turns auth on and is the fallback cookie-signing key |
| `LINKLIB_SECRET_KEY` (when `LINKLIB_PASSWORD` is also unset) | **invalidates every member session** (cookie-signing key falls back to the password) — everyone just logs in again, no data impact |

Member accounts in the `users` table are unaffected either way — their
passwords are their own (scrypt, in the DB).

### Steps

1. Generate a new token:

   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

2. In the Railway dashboard → service → **Variables**, set
   `LINKLIB_SAVE_TOKEN` to the new value. Saving variables triggers a
   redeploy; the old token stops working the moment the new deploy is live.
   (If you want the login password decoupled from the token going forward,
   this is the moment to set `LINKLIB_PASSWORD` and `LINKLIB_SECRET_KEY`
   explicitly too.)

3. **Re-grab the bookmarklet** — the old one embeds the old token and is now
   dead. Log in → `/bookmarklet` → copy the snippet → replace the browser
   bookmark on every machine that has one. (Same drill if
   `LINKLIB_PUBLIC_BASE` ever changes — the base URL is baked in too.)

4. **Update every other place the token lives:**
   - The stdio MCP server config for Claude Desktop / Claude Code
     (`scripts/mcp_server.py` reads `LINKLIB_SAVE_TOKEN` from its env —
     it's set in the client's MCP config JSON).
   - **The remote `/mcp` server's bearer tokens are a SEPARATE credential
     family—rotating `LINKLIB_SAVE_TOKEN` does not touch them.** They
     live in the `api_tokens` table (sha256-hashed, one row per minted
     token, each bound to a real user), not this env var. If you're
     rotating because the save token leaked, that leak says nothing about
     whether an `api_tokens` row also leaked—check separately:
     ```bash
     railway ssh
     python -m scripts.mint_api_token --db /data/library.db --list
     python -m scripts.mint_api_token --db /data/library.db --revoke <TOKEN_ID>
     ```
     Revoke and re-mint any token you don't have a specific reason to
     trust; a signed-in `/mcp` client just needs its config updated with
     the new value, same as any other credential rotation.
   - The daily backup Railway Cron Service's `LINKLIB_SAVE_TOKEN` (§7.1
     step 5): confirm it is the reference `${{<web service>.LINKLIB_SAVE_TOKEN}}`,
     not a pasted copy, **then redeploy the cron service** (a reference
     resolves at deploy time), press **Run now** and confirm a new row on
     `/admin/library-backup`.
   - Any personal shell exports / scripts that call `/save`, `/api/search`,
     or `/ask` with `X-Save-Token` or `?token=`.

5. Verify: old token gets `401` on `POST /save`; new token saves fine
   (click the new bookmarklet on any article page).
6. **The next morning, after rotating:** open the cron service's run log in
   Railway and confirm the night's run ended in `200`, then check
   `/admin/library-backup` for a new row.

---

## 3. Railway is down — triage

The site is one FastAPI process on Railway behind Cloudflare. Cloudflare
does not cache HTML (stock cache config), so if the origin is down, the
site is down — there is no "stale but serving" mode. The good news: the
data is two-way safe (Railway volume + daily Drive snapshots), so an
outage is availability, not data loss.

Work down this list; each step splits the problem in half.

1. **Is it the edge or the origin?** The legacy Railway hostname bypasses
   Cloudflare entirely:

   ```bash
   curl -s https://bmweis.com/health          # through Cloudflare
   curl -s https://<service>.up.railway.app/health   # straight to Railway
   ```

   (The exact `*.up.railway.app` hostname is on the service's Settings →
   Networking page.)

   - **Railway URL works, bmweis.com doesn't** → it's Cloudflare or DNS:
     check <https://www.cloudflarestatus.com>, then the Cloudflare
     dashboard (SSL/TLS mode should be **Full** — Full (strict) is known to
     break during Railway cert-renewal windows; that's why it's Full).
     A 52x error page *from Cloudflare* also means the edge is fine and the
     origin isn't — go to step 2.
   - **Both fail** → it's Railway or the app: continue.

2. **Is it Railway itself?** Check <https://status.railway.com>. If there's
   a platform incident, wait it out — don't redeploy into an incident.

3. **Is it the deploy?** Railway dashboard → service → **Deployments**:
   - A deploy failed or is crash-looping → open its logs. The healthcheck
     is `GET /health` (wired in `railway.toml`) — a deploy that never goes
     healthy usually means the app is crashing on boot, and the log will
     say why (import error, missing module after a requirements change,
     bad env var).
   - Last deploy was fine but a new one just went out and broke → use
     Railway's **rollback** to the previous deployment. Then fix on a
     branch and ship a PR like normal.

4. **Is it the environment?** Variables page: was anything changed right
   before the outage? (A variable save triggers a redeploy — a typo'd
   `LINKLIB_DB` pointing away from the volume makes the app boot against an
   empty DB, which looks like "all my data is gone" but isn't. Point it
   back at the volume path.)

5. **Is it the volume?** Service settings → volume attached and mounted at
   the path `LINKLIB_DB` expects? A full volume makes SQLite writes fail
   (reads may still work — symptom: saves error, browsing works).

6. **Still stuck?** Redeploy `main` from the dashboard (it's the source of
   truth — everything live shipped through it). If the DB itself is the
   problem, go to section 1. If Railway is hard-down for an extended
   period, the recovery story is: repo (GitHub) + latest Drive snapshot +
   env vars (re-enter from `.env.example`'s list) on any host that runs a
   Dockerfile — nothing about the app is Railway-specific.

**After any recovery:** hit `/admin/checks` (mirrors CI) and click through
`/read`, `/tools/fpa-buddy` once. Then check `/admin` for
email-failure badges — outbound email during the outage will have landed in
`email_failures` rather than vanishing.

---

## 4. Restore rehearsal — procedure and July 2026 record

Rehearse the restore roughly yearly (or after any change to
`linklib/backup.py` / `scripts/restore_from_drive.py`), at production size, so section 1 stays a checklist,
not a theory. The rehearsal never touches production — it's the same code
paths against scratch files.

### Procedure (local, ~10 minutes)

1. Build two scratch DBs with `linklib.db.Library`: a "good" one (a handful
   of articles — this stands in for the healthy DB that was backed up) and
   a "live" one (fewer/different rows — stands in for the damaged volume
   DB).
2. Produce the "Drive snapshot" from the good DB with
   `linklib.backup.snapshot_to_file()` — the exact function the daily
   upload uses, so the artifact is byte-for-byte what Drive would hold.
3. Run the app against the live DB:
   `LINKLIB_DB=.../live.db LINKLIB_SAVE_TOKEN=<anything> uvicorn webapp.app:app --port 8123`
4. Confirm the pre-restore state through the API
   (`GET /api/search?q=&limit=50&token=…` shows only the live DB's rows).
5. The web upload route this step used was removed in 2026-10. Restore with section 1's
   Path C script against a scratch path instead (see the production-size procedure below).
6. Validate the scratch file: `PRAGMA integrity_check` says `ok` and
   `INSERT INTO articles_fts(articles_fts) VALUES('integrity-check')` doesn't raise.

### Record: rehearsal run 2026-10-06 ❌ (production size)

- Restored through `/admin/library-backup` (Path A) with the real 253.8 MB
  `library.db`. The spinner ran about 55 minutes. Railway logs for the whole
  window showed the `GET /admin/library-backup/download-db` (200) and no
  upload POST line, no errors and no restarts. The
  handler logs on completion, and the body is read in full before it runs, so
  the upload never completed.
- Cause: Cloudflare caps request bodies at 100 MB on Free and Pro (larger
  requests return 413), so a 253.8 MB upload could not work however long it
  ran. The July run below used a 5-article scratch database, so this was never
  exercised at real size.
- Fix: `scripts/restore_from_drive.py` (§1, Path C). Path A now states its
  limit.
- **Rehearsal procedure at production size** (the script's first run against
  Drive is not yet recorded here; add the result when it has run):
  1. `railway ssh`, `cd /app`, `env | grep -c GOOGLE_OAUTH` should print 3.
  2. `python -m scripts.restore_from_drive --db /data/library.db --list`
  3. `python -m scripts.restore_from_drive --db /data/restore-test.db`
     restores the newest snapshot to a scratch path (no flag needed, the file
     does not exist). Expect the article count it prints to match the `--list`
     line. Check `df -h /data` first: it needs about 270 MB free.
  4. Delete `/data/restore-test.db` when done. The live database is untouched.
  5. Only then, for a real restore, step 3 with `--db /data/library.db
     --yes-replace-live`.

### Record: rehearsal run 2026-07-11 ✅

- Good DB: 5 articles; live DB: 2 articles (1 shared, 1 stale placeholder).
- Snapshot via `snapshot_to_file()` → 233,472-byte self-contained file, no
  WAL sidecar.
- Pre-restore: API listed 2 rows; FTS query `netsuite` → 0 hits.
- `POST /admin/library-backup/upload-db` with `X-Save-Token` → `303` (the route
  has been admin-session-only since 2026-10; the token is now refused),
  `location: /admin/library-backup?uploaded=5` (count matched the snapshot).
- Post-restore, **no restart** (this was the old upload route; after the Path C script, restart, see the checklist): API listed the snapshot's 5 rows; `netsuite`
  → 1 hit; stale row unfindable; `PRAGMA integrity_check` = `ok`; FTS
  self-check passed; `/health` → `{"ok": true}`.
- Conclusion: the in-app restore path works end-to-end exactly as section 1
  documents it.

---

## 5. Refresh an expired paywall cookie

**When:** a paid source stops returning full text. The archive keeps saving
those articles, but with a preview instead of the body, so enrichment and
Henry (FP&A Buddy in the code) quietly get less to work with. Nothing breaks loudly—that's why
the check below exists.

**Cadence:** every few months, whenever a cookie ages out.

### 5.1 Notice it

Two places surface it, both fed by the same stored record
(`authcheck.check_auth_cookies` → `settings.auth_cookie_status`):

- **`/admin/reader/feeds`**—the primary surface. With everything healthy
  you see only a compact **Re-check subscriber access** button, nothing else.
  When a cookie has actually gone stale, that button is absorbed into a coral
  **"Subscriber cookie expired"** panel carrying an abbreviated version of
  5.2–5.3 inline. (Before 2026-09 this panel also carried a status line per
  domain; that per-domain detail now lives in each feed's own **Cookie**
  column instead—see below—so the panel keeps only the part a per-row dot
  can't carry: which env var to update.)
- **The Reader**—its own banner, posting to the same
  `POST /admin/auth/recheck`.

The page kicks a background re-check when the stored status is missing or
older than 12 hours, so just loading it is usually enough. Press the button
to force one.

Each domain reports one of three states (working, expired, untested).
Each check now records a **reason** from a closed list (2026-11), shown in the
feed's **Last check** column (the **Cookie** column keeps the status and age),
plus HTTP status, where the response ended
up (host and path only), the cookie **names** and header byte length the app
holds, and whether the header was sent to the test post's host. Cookie values
are never stored or shown.

| Reason | Meaning |
|---|---|
| Cookie accepted | Full text came back. Status **working**. |
| Rejected: HTTP 401 or 403 | The site refused the request. A stale or wrong login. |
| Redirected to login | The post sent the request to a sign-in page. |
| Bot challenge (Cloudflare or similar) | The site blocked this server before looking at the login. A fresh cookie alone may not fix it. |
| Paywall text on a post page | The post loaded and the page contains paywall wording (the row names which wording). The check then fetches the same post once more **without** the cookie and says either "Same page without the cookie: identical (cookie ignored)" or "Without the cookie: ... (cookie had an effect)". Identical means the site ignores this cookie from Railway, or the test post is free and the wording is a subscribe block. The paywall wording is searched in the whole page source, not only visible text. |
| Cookie not sent (test post is on another host) | The probe's post is not on the cookie's domain, so the header was not attached. Not a stale login. |
| Variable has a line break or unsupported character | The pasted value cannot be sent as a header. Re-paste it on one line. |
| Could not reach the site (timeout or DNS) | Network failure, not a cookie problem. |
| Unexpected response (HTTP nnn) | Anything else. |
| No recent post found to test | Status **untested**; see 5.5. |

For "Paywall text on a post page" with an identical comparison, replacing the
cookie again will not help: open the post named in the row in a logged-out
window. Full text there means the post is free and the cookie may be fine; a
preview means the site is not honoring this cookie from this server (the login
is probably tied to your browser).

Every reason except "Cookie accepted" and "No recent post found to test" still
shows as **expired** (red). That is the original rule, kept on purpose; the
reason is what says whether the login is actually stale.

The feed table's **Cookie** column is a computed, read-only indicator—it
drives nothing, does not gate fetching, and is not what the probe reads.
(Before 2026-08 this was a manually-ticked checkbox that recorded intent,
not fact, and could silently drift from reality—see CLAUDE.md's Feeds-page
Cookie-indicator note. It's gone now; there's nothing to tick.) It shows two
different facts per row (2026-09): a dash when no `LINKLIB_COOKIE_<DOMAIN>`
variable is set for that feed's domain, checked live against the host
environment; and, once a variable is set, either "configured, not yet
checked" or one of this table's three colored states plus how long ago it
was checked—the same persisted `auth_cookie_status` record this section
already describes, rendered per feed instead of in a separate summary.

> **Every feed's domain is checked automatically (2026-09) — no code change
> needed for a new subscription.** Before 2026-09, only domains in a short
> hand-maintained tuple (`linklib.extract._COOKIE_DOMAINS`) were ever
> probed — this silently broke Cautious Optimism's cookie, which was set in
> Railway and simply never read, since the tuple was never extended for it.
> `_opml_feed_domains()` now derives the candidate set live from
> `preferred_sites.opml` (every feed's domain), so any feed on
> `/admin/reader/feeds` is checked the moment its `LINKLIB_COOKIE_<DOMAIN>`
> variable is set in 5.3 — no code change, no deploy.

### 5.2 Get a fresh cookie value

Do this in a normal browser profile where you're a paying subscriber.

1. Log into the site normally and open a post you can read in full.
2. Open DevTools → **Network**, then reload the page.
3. Click the top-level document request to that domain.
4. Under **Request Headers**, find `Cookie:` and copy **the entire value**—everything
   after `Cookie: `, semicolons and all.

**Copy the whole header rather than hunting for the one session cookie, if
you're at all unsure which one carries the session.**
`extract._cookie_for` sends the stored string as the `Cookie` header
verbatim, so a full copy is both correct and the reason you don't need to
know which individual cookie carries the session. This is also exactly what
the expired banner tells you on screen—the two are deliberately the same
procedure. If you'd rather copy the minimum cookie instead of the whole jar,
DevTools → **Application** → **Cookies** → the domain lists them
individually—a rough per-platform starting point: a **Substack** site's
session cookie is typically `connect.sid`; a **beehiiv** site uses a signed
JWT, usually under a name containing `token` or `session`. Treat these as a
place to start looking, not a guarantee—fall back to the full-header copy
above if the site doesn't work after copying just one cookie.

> **On Mostly Metrics' specific cookie name—still unconfirmed.** A search of
> git history turns up only the commit that introduced the feature
> (`43cd00b`), with no record of how the value was originally obtained.
> Copying the full header (step 4) sidesteps the question entirely. **If you
> do identify the real cookie name the next time you run this, write it down
> here**—that's the gap this note marks.

**Lifetime varies enormously by platform.** A beehiiv token typically expires
in about 48 hours; a Substack `connect.sid` lasts months. A beehiiv cookie
needs re-grabbing regularly—and a stale one fails *silently*: no error
anywhere, it just quietly stops returning full text. **A cookie visible in
DevTools may already be expired**—the browser keeps showing it either way, so
force a fresh one by logging out, logging back in, and copying it
immediately. **Checking a JWT's validity directly:** a beehiiv cookie's
payload carries an `exp` timestamp—paste the token into any JWT decoder
(e.g. jwt.io) to see whether it's still valid before assuming the fetch
failure is something else.

### 5.3 Update the domain's `LINKLIB_COOKIE_<DOMAIN>` variable

**One variable per domain, each holding a raw `Cookie` header value—no JSON,
nothing to parse.** (Before 2026-08 every domain's cookie lived in one
`LINKLIB_AUTH_COOKIES` JSON blob; a single hand-edited-JSON typo anywhere in
it silently broke every domain's cookie at once, since a parse failure reads
downstream as "nothing configured." Splitting it removes that failure mode
entirely: there's nothing to parse, so a typo in one domain's value can't
touch another's.)

The variable name is the domain, normalized to `[A-Z0-9_]` and uppercased
(`linklib.extract._cookie_env_var`)—dots and hyphens become underscores:

| Domain | Variable |
|---|---|
| `mostlymetrics.com` | `LINKLIB_COOKIE_MOSTLYMETRICS_COM` |
| `onlycfo.io` | `LINKLIB_COOKIE_ONLYCFO_IO` |

See §6 below for the naming convention this follows, and for how to add a
future domain.

Key rules, from `_auth_cookies` and `_cookie_for`:

- **Bare registrable domain drives the variable name and the match.** No
  scheme, no path, no `www.`—the lookup strips `www.` from the URL's host
  before matching.
- Subdomains match automatically (`host == dom or host.endswith("." + dom)`),
  so `LINKLIB_COOKIE_MOSTLYMETRICS_COM` also covers `www.mostlymetrics.com`.
- **Every feed's domain is checked automatically (2026-09)** — derived live
  from `preferred_sites.opml` (`linklib.extract._opml_feed_domains`), not a
  hardcoded list. Setting `LINKLIB_COOKIE_<DOMAIN>` for a domain that's
  already a feed on `/admin/reader/feeds` is the whole fix; no code change,
  no deploy—see §6.

In Railway: the `cfo-navigator` service → **Variables** → add/edit the
domain's `LINKLIB_COOKIE_<DOMAIN>` variable → save.

**Rollback:** the old `LINKLIB_AUTH_COOKIES` variable is left in place,
untouched, until the new per-domain variables are confirmed working (5.4).
If something goes wrong, the fastest revert is a code rollback to the commit
before this migration—`_auth_cookies()` reading the old blob again makes the
old variable live immediately, no Railway variable edits needed either way.
Once the new variables are confirmed working, `LINKLIB_AUTH_COOKIES` can be
deleted from Railway; it's no longer read by anything.

**Restart:** not something you have to think about. `_auth_cookies()` reads
`os.environ` on every call with no caching, so a new value is picked up by the
next fetch; and Railway redeploys the service on a variable change anyway.
Wait for that deploy to finish before verifying, or you'll be testing the old
container.

### 5.4 Verify

1. Open `/admin/reader/feeds`.
2. Press **Re-check subscriber access** (don't rely on the 12-hour
   auto-refresh—you want a probe against the new value, now).
3. The domain should flip to **working**, reason "Cookie accepted".
   The coral panel disappears once no domain is left in the expired state.

If it still reads expired: the cookie was probably copied from a logged-out
session or a different browser profile. Redo 5.2 after confirming you can
actually read a full post in that same profile.

### 5.4a A source that is no longer paid

If a source drops its paywall (or you stop paying), untick **Subscriber** on
its row in `/admin/reader/feeds`. That is the decision the check follows:
**Re-check subscriber access** skips the domain, its stored status is dropped
(and is ignored from the moment you untick, before any re-check), its Cookie and
Last check cells show a dash, and it never raises the coral panel or the
Reader's stale banner. If other feeds share the domain and any is ticked, the
domain is still checked. Unticking does **not** remove the
`LINKLIB_COOKIE_<DOMAIN>` variable and page fetches still send it; delete the
variable in Railway yourself when you want that to stop. Tick the box again to
bring the check back.

### 5.5 If it reports "untested"

`no recent post found to test` means the probe couldn't find a post URL to
check—not that the cookie failed. `authcheck._recent_post_url` tries the
OPML feed first, then falls back to the site's sitemap. Both coming up empty
usually means the feed URL is wrong or the source was down at probe time.
Check the feed in `/admin/reader/feeds`, then re-check. The cookie may well
be fine.

---

## 6. `LINKLIB_`-prefixed environment variable naming convention

**When:** adding a new `LINKLIB_`-prefixed Railway variable, or renaming an
existing one as part of the sequenced rename backlog opened by the 2026-08
`LINKLIB_AUTH_COOKIES` split (each remaining rename is a separate,
Brian-executed change—coordinated Railway edits plus a deploy each, not
batched).

**The convention** (derived from an audit of the ~18 `LINKLIB_`-prefixed
variables actually read by the code as of 2026-08—see the git history for
that investigation if you need the full inventory):

```
LINKLIB_<AREA>[_<SUBAREA>]_<SETTING-OR-TYPE>
```

General to specific, left to right, with a trailing suffix that names the
value's role when there is an obvious one: `_MODEL` (`LINKLIB_ENRICH_MODEL`,
`LINKLIB_CHAT_MODEL`, `LINKLIB_EMBED_MODEL`), `_TOKEN`/`_KEY`
(`LINKLIB_SAVE_TOKEN`, `LINKLIB_SECRET_KEY`), `_EMAIL`
(`LINKLIB_CONTACT_EMAIL`, `LINKLIB_FROM_EMAIL`), `_BASE`
(`LINKLIB_PUBLIC_BASE`), `_OPML` (`LINKLIB_SITES_OPML`), or a unit
(`LINKLIB_CONTACT_RATE_LIMIT_PER_HOUR`, `LINKLIB_CONTACT_TIME_TRAP_SECONDS`).
Almost every existing variable already fits this—it's a description of what
was already the dominant pattern, not a new one invented from scratch.

**For a *family* of per-instance variables** (one value per domain, per
feed, per anything else with an unbounded set of instances), use
`LINKLIB_<AREA>_<INSTANCE>`, where `<INSTANCE>` is the qualifier normalized
to `[A-Z0-9_]` and uppercased (dots and hyphens become underscores). This is
the pattern `LINKLIB_COOKIE_<DOMAIN>` follows (§5.3 above)—it's the
reference case for this half of the convention. Pair it with an explicit
list of the valid instances that's still not a wildcard `os.environ` scan
for the prefix—a domain containing both dots and hyphens isn't unambiguously
reversible from its normalized variable name, so *something* has to name
which instances exist before the variable is read. Originally a small
hand-maintained tuple in code (`_COOKIE_DOMAINS`, mirroring `feed.
PAYWALLED_DOMAINS`); as of 2026-09 that list is instead derived live from
`preferred_sites.opml` (`linklib.extract._opml_feed_domains`, every real
feed's domain) after the hardcoded version silently missed a newly added
paid subscription (Cautious Optimism)—the instance names now come from the
same data an admin already maintains on `/admin/reader/feeds`, not a second,
easy-to-forget copy in source.

**No other variable needed a rename to fit this convention** as of the
2026-08 audit—`LINKLIB_AUTH_COOKIES` was the only one that broke the
pattern (a single variable standing in for an unbounded family, rather than
one variable per instance or a scalar setting), and it's fixed as of §5.3.
Two dead variables were also found and are **not** part of any active
convention: `LINKLIB_AUTHOR_TITLE` (`.env.example` only, leftover from the
removed LinkedIn-drafting feature, never read by any code—safe to delete
from `.env.example` whenever someone's next in that file) and
`LINKLIB_QUEUE_EXCLUDE_CATEGORIES` (retired outright in PR 3, 2026-09,
with the Archive Queue itself; `feeds.exclude_from_queue` is frozen too,
so there's nothing left to point at).

---

## 7. Railway Cron Service — daily backup trigger

**Background:** the daily off-site Drive backup used to be triggered by a
scheduled GitHub Action (`.github/workflows/backup.yml`). That Action's
schedule silently stopped firing for 9 straight days (2026-08) when the
GitHub account's Actions spending limit blocked every workflow run — an
outage with nothing to do with Railway or this app, and one that wouldn't
self-resolve until the next billing cycle. The trigger was moved onto a
native **Railway Cron Service** in the same project instead, removing the
GitHub Actions dependency entirely. See CLAUDE.md's "Backup trigger moved
from GitHub Actions to a Railway Cron Service" note and ARCHITECTURE.md's
matching bullet for the full write-up — this section is the exact
one-time setup procedure.

### 7.1 One-time setup (Railway dashboard)

1. Open the `cfo-navigator` project in the Railway dashboard (the same
   project the main web service already lives in — this does **not** need
   its own project).
2. **+ New** → **Empty Service** (not "Deploy from GitHub repo" — this
   service runs no application code, just one `curl` call, so it doesn't
   need a source repo or a build).
3. Name it something identifiable, e.g. `backup-cron`.
4. On the new service's **Settings** tab:
   - **Cron Schedule**: daily. The schedule lives only in the Railway Cron
     Service's settings, so it is not recorded in this repo. Set a daily
     value there.
   - **Deploy → Custom Start Command** (this is the only thing the service
     ever runs, since it has no build/source):
     ```
     sh -c 'curl -sS --fail-with-body --max-time 1800 -w "\n%{http_code}" -X POST "https://cfo-navigator-production.up.railway.app/admin/backup-now" -H "X-Save-Token: $LINKLIB_SAVE_TOKEN"'
     ```
     Both parts matter. An image service's start command runs without a
     shell, so `sh -c` is what expands `$LINKLIB_SAVE_TOKEN`.
     `--fail-with-body` makes curl exit non-zero on a 4xx or 5xx and still
     print the reply, so a rejected backup shows as a failed run. Without it
     curl exits 0 on a 401 and Railway shows the run as succeeded, which is
     how nightly backups stopped unnoticed after 2026-10-23.
   - Confirm the **Restart Policy** is `Never` (or leave it at the Railway
     default for a cron service) — this service should run once per
     schedule tick and exit, not stay resident or auto-restart after a
     normal exit.
5. On the **Variables** tab, `LINKLIB_SAVE_TOKEN` must be a reference to
   the web service's variable, `${{<web service>.LINKLIB_SAVE_TOKEN}}`
   (with the web service's own name), never a pasted copy. A copy goes stale
   when the token is rotated, and every run after that is rejected.
   **Railway resolves a reference when the service is deployed.** After
   changing `LINKLIB_SAVE_TOKEN` on the web service, redeploy the cron
   service, or it keeps sending the old value. Then press **Run now** and
   confirm a new row on `/admin/library-backup`. The 401s from 2026-10-24
   were a stale cron deployment: the variable was already a reference, not a
   pasted copy, but the service hadn't been redeployed since the token
   changed.
6. **Trigger one run manually** ("Run now" / the equivalent one-off trigger
   in the service's Deployments tab) to confirm it actually works before
   trusting the schedule:
   - A successful run's log should show one line from
     `/admin/backup-now` (`Backup complete: <name> (...)`) and `200`, and
     the run itself should show as succeeded.
   - Then confirm the backup actually landed: check `/admin/library-backup`
     for a fresh green banner entry and a new row at the top of **Backups in Drive**
     with a Made time matching the run, and spot-check the Drive folder link on
     that page shows a new snapshot file.
7. Once a manual run is confirmed working end-to-end, leave the schedule
   in place and stop checking it manually — `/admin/library-backup`'s
   status banner is the ongoing signal; it goes amber/red if a scheduled
   run stops landing.

### 7.2 Verifying without spending an extra backup

`/admin/backup-now` always performs a real backup when triggered — there's
no dry-run mode — so the manual "Run now" in step 6 above genuinely creates
one more Drive snapshot. That's expected and harmless (it's the same
action a manual "Force backup now" click already does from
`/admin/library-backup`, and `prune_old_backups()` keeps the retained
snapshot count bounded regardless of how it got there) — don't try to avoid
it by skipping the manual verification run. If you want to confirm the
service is wired correctly without touching production data at all, the
only real option is to point the Custom Start Command at a non-mutating
route first (e.g. `GET /health`, no auth needed) to prove the service and
its schedule work mechanically, then switch the command to the real
`/admin/backup-now` call once that's confirmed and do the one real
verification run from step 6.

### 7.3 If a scheduled run fails

A stale or failing backup also shows first under "Needs you" on `/admin`
and as a failed "Backup is recent" row on `/admin/checks`.

Same triage as any other backup failure — this cron service is a trigger,
not a new failure mode of its own:

- **Reading a run's log:** the reply body is printed, then the status code
  on its own line. `{"detail":"unauthorized"}` and `401` means the token the
  cron sent does not match the web service's `LINKLIB_SAVE_TOKEN`: check the
  variable is the reference in §7.1 step 5, then redeploy the cron service so
  the reference resolves again. A run that says "succeeded" with
  a `401` in its log means `--fail-with-body` is missing from the command.
- **A non-2xx status printed in the run log**: read the response body the
  command echoed — `503` means `GOOGLE_OAUTH_*` isn't configured, `502`
  means the upload itself failed (check the message for the underlying
  Google API error). Fix per `/admin/library-backup`'s own status banner.
- **The run never started, or the service shows no run history**: check
  the cron schedule is still enabled on the service's Settings tab —
  unlike a GitHub Actions schedule, a Railway cron service doesn't
  auto-disable itself after a period of repo inactivity, but it can be
  paused manually from the dashboard.
- **The run succeeded (2xx) but `/admin/library-backup` shows nothing
  new**: this is the exact failure mode §Phase O's investigation found
  with the original GitHub Action (a redirect silently swallowing the
  request) — confirm the Custom Start Command is hitting the Railway
  origin (`*.up.railway.app`), not `bmweis.com` (which would 403 at
  Cloudflare, not redirect, but is still the wrong target for the same
  underlying "don't go through the CDN for this call" reason), and confirm
  `/admin/backup-now` isn't returning a 3xx anywhere in the chain.

---

### 7.4 Outbound email is failing (Google OAuth)

Email and the Drive backup share one refresh token. Backups can work while
every email fails, because the two need different scopes.

1. Open `/admin/inbox/email-failures`. Each failure since this check was
   added shows Google's own reason, for example `insufficientPermissions`
   (the token lacks the scope) or `accessNotConfigured` (the Gmail API is
   disabled in the Google Cloud project).
2. Check what the token can do, on the container (read-only, sends nothing,
   prints no secrets):
   ```bash
   railway ssh
   python -m scripts.check_google_oauth
   ```
3. If `gmail.send granted: NO`, mint a new refresh token **with both scopes**
   (leaving out `drive.file` would break backups):
   `https://www.googleapis.com/auth/drive.file` and
   `https://www.googleapis.com/auth/gmail.send`. Use the same OAuth client, so
   the app can still see the Drive folder it created. One way is Google's
   OAuth 2.0 Playground (settings gear, "Use your own OAuth credentials",
   which needs the Playground's redirect URI added to the client), signing in
   as the mailbox named by `LINKLIB_FROM_EMAIL`. Put the result in Railway's
   `GOOGLE_OAUTH_REFRESH_TOKEN` and let the service redeploy.
4. Press **Send a test email to me** on the Email delivery page, then run
   "Back up to Drive now" once to confirm Drive still works.

---

## 8. Exa—outage, missing/revoked key, or the toggle

**Background:** Exa is a paid third-party search API, gated in most places
by both `EXA_API_KEY` and a live admin toggle (`Library.get_exa_enabled()`,
flipped at `/admin/system/ai`). Five call sites read it as of the 2026-09
fetch-error follow-up (`linklib.enrich._fetch_grounding_page`'s new
block-shaped-error fallback); two of them have no substitute at all when
Exa is unavailable.

### 8.1 Every call site, and what happens without Exa

| Call site | Module | Falls back to |
|---|---|---|
| Henry web tier | `linklib/agent.py` | Claude's native `web_search_20250305`, same scope either way (trusted-sites allowlist for Current feed, unrestricted for Open web)—the only surface with a real substitute |
| Reader backfill: domain migration | `linklib/domain_migration.py` | Nothing of its own—the pipeline's existing Wayback Machine tier still catches the miss, same as any other backfill failure, but a real hit this tier would have found is simply not tried |
| Reader backfill: Medium-platform | `linklib/medium_platform.py` | Same as domain migration—Wayback only, no substitute of its own |
| Vendor profile drafting's grounding fallback (Description, Agent taxonomy, Community profile, Community listing) | `linklib/enrich.py::_fetch_grounding_page` | **Nothing—refuses to draft rather than saving anything**, when the direct fetch is blocked/thin and this can't recover it. The admin writes the field by hand instead. |
| Feature Taxonomy vendor research | `linklib/feature_scan.py::research_vendor_domain` | **Nothing—but doesn't refuse either.** The draft still runs against the model's own knowledge, flagged `low_confidence=True`, same as a genuinely thin vendor site. Real, just weaker grounding. |

`/admin/system/ai`'s Configuration card and Usage index both list all five
with this same fallback-or-nothing distinction—that page's copy is the
live source, this table is a snapshot of it for offline reading.

### 8.2 How to tell Exa is the problem

1. **`/admin/system/ai`**—Configuration → the Exa card shows the toggle's
   current state (On/Off) and, if `EXA_API_KEY` is unset, a banner saying
   every row is on its fallback regardless of the toggle. Press **Test
   connection** to fire one real, minimal Exa search—confirms the key
   itself works (or names the error) without waiting for a real backfill/
   drafting run to hit it.
2. **`content_refetch_log`** (Reader backfill's two tiers)—a successful
   Exa-sourced fetch logs `source='migration'` or `source='medium-fetch'`/
   `'medium-search'`. If a batch is landing only Wayback/failure rows where
   you'd expect one of those three, Exa isn't being reached or isn't
   finding anything.
3. **`ask_questions.exa_cost_usd`** (Henry)—`0` on a turn that should
   have used Exa (and didn't error) means it fell through to Claude's
   native search instead—check the toggle and the key before assuming
   the web tier itself is broken.
4. **`enrichment_cost` where `model='exa-fetch'`** (vendor profile
   drafting)—a real row here means the grounding fallback fired and
   cost something; its absence on a run that should have needed it is the
   signal, same idea as `content_refetch_log` above.
5. **Feature Taxonomy vendor research has no database cost trail at all.**
   `scripts/originate_category_features.py` prints its own
   `Cost: Exa $X.XXXX Claude $X.XXXX` line per run—that printed output
   is the only record; nothing persists it anywhere you can check later.
   The script also prints a loud `WARNING` line naming the toggle
   (`/admin/system/ai`) and its off state, specifically, whenever
   `EXA_API_KEY` is present but the toggle is off—a missing key alone
   gets a quieter note, since a missing key is otherwise self-explanatory.

### 8.3 The toggle is the immediate stop

Flipping the switch off at `/admin/system/ai`—Configuration → the Exa
card → **Use Exa for web search**—takes effect immediately, no deploy,
and is the right first move the moment you suspect a billing lapse, a
revoked/expired key, or an Exa-side outage, while you sort out the real
fix. Every consumer already degrades the way §8.1's table describes the
moment it's off; nothing needs a code change to stop spending against a
key that might not be good.

### 8.4 Rotating or replacing `EXA_API_KEY`

1. Railway dashboard → the `cfo-navigator` service → **Variables** →
   set/update `EXA_API_KEY` to the new value → save. Saving triggers a
   redeploy, same as any other Railway variable change in this runbook.
2. Once the new deploy is live, use **Test connection** on
   `/admin/system/ai` to confirm the new key actually works before
   trusting it—don't wait for a real backfill/drafting run to find out.
3. If you're removing Exa entirely rather than replacing it (no
   replacement key), just delete the variable—every call site already
   treats a missing `EXA_API_KEY` as a normal, best-effort "not available"
   condition (never raises), so there's nothing else to change.

---

## 9. Locked out of admin, and rotating `LINKLIB_SECRET_KEY`

**Background.** The shared-secret "break-glass" login was retired (issue #627).
Logging in now needs a row in `users`. If the admin password is lost and the
emailed reset (`/forgot-password`, which needs an email on the user row and
working Gmail) can't help, reset it on the container.

### Recover access

1. Open a shell in the service:

   ```bash
   railway ssh
   ```

2. Preview (writes nothing, asks for no password). Always pass the absolute DB path:

   ```bash
   python -m scripts.reset_user_password --db /data/library.db --username <username>
   ```

3. Reset an existing user. It prompts twice, hidden. The password is never an
   argument and never logged:

   ```bash
   python -m scripts.reset_user_password --db /data/library.db --username <username> --apply
   ```

   Or generate one (printed once, copy it now):

   ```bash
   python -m scripts.reset_user_password --db /data/library.db --username <username> --apply --generate
   ```

4. If no admin account exists at all, create one:

   ```bash
   python -m scripts.reset_user_password --db /data/library.db --username <username> --create-admin --apply --generate
   ```

5. The script reads the row back and prints `verified by read-back`. Then sign in at `/login`
   and change the password at `/change-password`.

### Rotate `LINKLIB_SECRET_KEY` (signs out every session)

Do this once after the shared-secret login is retired, so any session issued
through the old fallback, and any legacy role-less cookie, stops working.

1. Generate a value: `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
2. Railway dashboard, service, **Variables**: set `LINKLIB_SECRET_KEY` to it. Saving redeploys.
3. Everyone, you included, signs in again. Nothing stored depends on this key, so
   MCP tokens, password-reset links, the bookmarklet and the database are unaffected.
4. Confirm it took: an old browser session lands on `/login`.

Only session cookies are signed with this key (`webapp/app.py` `_sign`/`_session_claims`).
MCP tokens and reset tokens are plain sha256 hashes in the database, not keyed to it.

---

## 10. CI is down and `main` needs a merge

**When:** GitHub Actions can't run `tests` or `secret-scan` (quota exhausted,
outage), so the `main-protection` ruleset's required checks can never go green.
Since 2026-10-07 the ruleset has no admin bypass, so nothing merges until you
add one back temporarily.

1. Verify the PR locally instead of by CI: run the full suite single-threaded,
   pyflakes and a secret scan, and put the counts and the head SHA in the PR body.
2. On `/admin/checks`, switch on "GitHub Actions quota exhausted" and set the PR
   link, so the CI-only rows stop reading as broken.
3. GitHub, repo Settings, Rules, Rulesets, `main-protection`, Bypass list, Add
   bypass, Repository admin, Always allow. Save.
4. Merge the PR.
5. Remove the bypass entry again and confirm the Bypass list is empty.
6. When Actions works again, switch the `/admin/checks` flag off.

This section is prose and UI steps only; there are no commands to run.

---

## 11. Audit scripts for benchmark data and the Archive

All run over `railway ssh`. Every one is read-only except `fix_chrome_titles`,
which writes only with `--apply`.

### Check how benchmark shift pairs moved (read-only)

Run this over `railway ssh` after SV4 deploys, and after any slice-map, name-map or
metric-fold load that changes how rows resolve. It writes nothing to the database;
the output folder must not exist yet (or be empty).

```bash
python -m scripts.audit_shift_pairs --db /data/library.db --out-dir /data/shift-pairs-audit-YYYY-MM-DD
```

`summary.txt` (also printed) gives the pairs gained, lost and unchanged between the
old printed-name key and the standard-view key, by level, and how many cells a
same-cell conflict blocks. `shift_pairs.csv` lists every pair with its metric, band,
level, the two reports and both values; `unpaired.csv` says why candidates produced
no line, including "span under 9 months" (a pair whose two periods end less than
9 months apart is dropped, never printed). `denominator_splits.csv` lists the pairs of
figures held apart only by how the report printed the denominator, with both strings and
a count; classify those strings into the slice map's `denominator` dimension and load
the TSV on `/admin/fpa-buddy/figures`. Add `--no-window` to see the history view (earliest to latest edition)
instead of the recency window a plain question gets.

### Untagged ownership and stage groups (read-only)

After loading a figures zip, and before writing the ownership slice map, list the printed segment strings that read like an
ownership or stage group but carry no standard-view value. Same rules as above: nothing is written to the database and the
output folder must not exist yet (or be empty). Run each over `railway ssh`:

```bash
python -m scripts.audit_untagged_splits --db /data/library.db --out-dir /data/untagged-ownership-YYYY-MM-DD --dimension ownership
python -m scripts.audit_untagged_splits --db /data/library.db --out-dir /data/untagged-ownership-detail-YYYY-MM-DD --dimension ownership_detail
python -m scripts.audit_untagged_splits --db /data/library.db --out-dir /data/untagged-stage-YYYY-MM-DD --dimension stage
```

Each writes `untagged_splits.csv` (report, publisher, rows, the printed strings) and prints the same summary. `ownership`
lists strings such as "VC", "Equity-backed", "Minority / Growth", "Independent", "Bootstrapped"; `ownership_detail` lists
only those that name VC or PE; `stage` lists "Late stage", "Pre-IPO", "Series B" and the like. The ownership slice map takes
`ownership` (bootstrapped, equity_backed, public) and `ownership_detail` (vc, pe) rows; a detail row also stamps its parent,
and a pooled group ("Equity-backed", "Minority / Growth") takes `ownership` equity_backed with no detail. After the deploy
that introduced these dimensions, `/admin/fpa-buddy/figures` shows what the one-time stage to ownership move did (what moved and
what stayed).

### Counts the MCP can't return, after a figures load (read-only)

Run after each ingest. It opens the database read-only and writes CSVs plus `summary.txt`
(also printed) to the output folder, which must not exist yet (or be empty): raw metric
names and how each resolves, denominators, statistics, units, bands, segments, duplicate
and conflicting cells, editions and the standard view.

```bash
python -m scripts.audit_benchmark_alignment --db /data/library.db --out-dir /data/alignment-audit-YYYY-MM-DD
```

### Metric names that carry a variant word (read-only)

Lists stored metric names with words like new, expansion, blended, net or gross that have no
`variant` set, per report and denominator, with a suggested value for a person to confirm.
Writes one TSV, which must not exist yet.

```bash
python -m scripts.audit_metric_variants --db /data/library.db --out /data/metric-variants-audit-YYYY-MM-DD.tsv
```

### Data periods whose year or month reading changed (read-only)

Prints every stored `data_period` string that the current reading dates differently from the old
"last year printed" rule. Writes no file.

```bash
python -m scripts.audit_period_redating --db /data/library.db
```

### Articles saved more than once (read-only)

Prints groups with the same host and title and the same last URL segment or opening text.
It deletes nothing and writes no file.

```bash
python -m scripts.audit_duplicate_articles --db /data/library.db
```

### Articles saved under a page-chrome title (previews; `--apply` writes)

Titles such as "Sitemap" or "Sign up". Without `--apply` it prints the titles it would set and
changes no article.

```bash
python -m scripts.fix_chrome_titles --db /data/library.db
```

`--apply` writes `articles.title` only, reads each row back, records an `archive_audit_log` row
and re-embeds the article when `OPENAI_API_KEY` is set (a paid call; `--no-embed` skips it and
leaves it to `embed_backfill`).

```bash
python -m scripts.fix_chrome_titles --db /data/library.db --apply
```

To set titles from a hand-made `id<TAB>title` file instead, preview first, then add `--apply`.

```bash
python -m scripts.fix_chrome_titles --db /data/library.db --titles /data/chrome-title-fixes-v1.tsv
```

```bash
python -m scripts.fix_chrome_titles --db /data/library.db --titles /data/chrome-title-fixes-v1.tsv --apply
```
