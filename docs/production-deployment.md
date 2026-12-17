# Production Deployment on Windows

This runbook covers the supported production topology for Daily Tracker:

- Windows 10/11 or Windows Server.
- One Uvicorn process (one worker).
- One SQLite database for operational data and audit history.
- Direct HTTP today; HTTPS is required before wider production use.
- **NSSM** as the primary Windows service manager.
- **Windows Task Scheduler** as the fallback.
- WinSW is an acceptable alternative wrapper but is not installed by these instructions.

Not covered or not supported by the current repository:

- Linux/systemd.
- Docker, compose or Kubernetes.
- PostgreSQL.
- Multiple Uvicorn workers.
- IIS-hosted deployment.
- Azure AD/SSO.

For the local/development commands, see [quickstart.md](./quickstart.md). For database and
operational commands, see [operations.md](./operations.md).

## Quick production runbook (NSSM)

This is the short path. Each step links to the detailed section below.

1. **Copy the application**

   ```powershell
   Copy-Item -Recurse .\daily-tracker C:\Apps\daily-tracker
   Set-Location C:\Apps\daily-tracker
   ```

2. **Create the virtual environment and install dependencies**

   ```powershell
   py -3.13 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. **Create the production `.env`**

   Set at least:

   ```env
   APP_ENV=production
   APP_HOST=10.x.x.x
   APP_PORT=8000
   SESSION_SECRET=<at-least-32-random-bytes>
   ALLOWED_CLIENT_NETWORKS=10.0.0.0/8
   ```

   Use the specific corporate IP for `APP_HOST`. See section 3 for the full list and the binding
   decision table.

4. **Create or upgrade the database**

   ```powershell
   .\.venv\Scripts\python.exe -m app.cli init-db
   ```

   This also seeds the default roles, permissions, lookups, settings and team. `seed` is idempotent
   and optional.

5. **Create the production admin and capture the one-time password**

   ```powershell
   .\.venv\Scripts\python.exe -m app.cli create-admin
   ```

   Save the printed password securely. The admin must change it at first sign-in. Never use
   `admin/admin`, `clean-start`, or `seed-dev-admin` in production.

6. **Create the log directory**

   ```powershell
   New-Item -ItemType Directory -Force C:\ProgramData\DailyTracker\logs
   ```

7. **Install the NSSM service**

   First install NSSM through the approved package source (for example `choco install nssm -y`),
   create the `svc_dailytracker` account with “Log on as a service” (section 5), and run these
   commands from an elevated PowerShell session.

   ```powershell
   nssm install DailyTracker "C:\Apps\daily-tracker\.venv\Scripts\python.exe" `
     "-m uvicorn app.main:app --host 10.x.x.x --port 8000 --no-proxy-headers"

   nssm set DailyTracker AppDirectory "C:\Apps\daily-tracker"
   nssm set DailyTracker AppStdout "C:\ProgramData\DailyTracker\logs\daily-tracker.out.log"
   nssm set DailyTracker AppStderr "C:\ProgramData\DailyTracker\logs\daily-tracker.err.log"
   nssm set DailyTracker AppRotateFiles 1
   nssm set DailyTracker AppRotateBytes 10485760
   nssm set DailyTracker AppExit Default Restart
   nssm set DailyTracker Start SERVICE_AUTO_START
   nssm set DailyTracker AppEnvironmentExtra APP_ENV=production
   nssm set DailyTracker ObjectName ".\svc_dailytracker" "<service-account-password>"
   ```

8. **Open the firewall only to the approved network**

   ```powershell
   New-NetFirewallRule `
     -DisplayName "Daily Tracker 8000" `
     -Direction Inbound -Action Allow -Protocol TCP `
     -LocalPort 8000 -RemoteAddress "10.0.0.0/8"
   ```

9. **Start the service and check health**

   ```powershell
   nssm start DailyTracker
   nssm status DailyTracker
   Invoke-RestMethod http://10.x.x.x:8000/health
   ```

10. **Test from another machine**

    ```text
    http://10.x.x.x:8000
    ```

    If it works locally but not remotely, check `APP_HOST`, the firewall rule scope and
    `ALLOWED_CLIENT_NETWORKS`.

11. **Configure HTTPS**

    Use direct Uvicorn TLS or an approved reverse proxy. Production cookies are secure, so HTTP
    alone is not sufficient for real use. See section 8.

12. **Schedule backups**

    Create a daily Task Scheduler task running:

    ```powershell
    C:\Apps\daily-tracker\.venv\Scripts\python.exe -m app.cli backup
    ```

    with “Start in” set to `C:\Apps\daily-tracker`. See section 9.

13. **Complete the final checklist**

    Use section 14 before handing the app to users.

## 1. Pre-deployment checklist

Before installing the service, confirm:

- [ ] A static IP or DHCP reservation for the production host.
- [ ] The corporate hostname or DNS name users will open.
- [ ] The host's corporate network interface/IP address.
- [ ] The client CIDR that should be allowed, for example `10.0.0.0/8`.
- [ ] A dedicated Windows service account.
- [ ] A strong `SESSION_SECRET` (at least 32 random bytes).
- [ ] A decision on HTTPS: direct Uvicorn TLS or a reverse proxy.
- [ ] A backup directory with enough disk space.
- [ ] An operator available to capture the one-time admin password.
- [ ] A maintenance window for the first migration and any upgrade.

Do not use the development `admin/admin` account in production.

## 2. Directory layout and permissions

Recommended layout:

```text
C:\Apps\daily-tracker\
  .venv\
  app\
  scripts\
  data.db
  backups\
  archive\
  logs\
  .env
```

Recommended permissions:

| Path | Service account | Administrators |
|---|---|---|
| Application code | Read & execute | Full control |
| `.venv` | Read & execute | Full control |
| `data.db` | Read/write | Full control |
| `backups\` | Read/write | Full control |
| `archive\` | Read/write | Full control |
| `logs\` | Read/write | Full control |
| `.env` | Read | Full control |

Do not share `.env`, the database files, `backups\` or `archive\` over the network.

## 3. Environment configuration

Create `.env` in the project root. A production starting point:

```env
APP_ENV=production
APP_HOST=10.x.x.x
APP_PORT=8000
DATABASE_PATH=./data.db
BACKUP_DIR=./backups
ARCHIVE_DIR=./archive
BACKUP_RETENTION_DAYS=30
DISPLAY_TIMEZONE=Asia/Kolkata
SESSION_SECRET=replace-with-at-least-32-random-bytes
ALLOWED_EMAIL_DOMAIN=pfizer.com
ALLOWED_CLIENT_NETWORKS=10.0.0.0/8
LOG_LEVEL=INFO
```

Important settings:

| Setting | Production guidance |
|---|---|
| `APP_ENV` | Must be `production` |
| `APP_HOST` | Use the specific corporate interface IP |
| `APP_PORT` | Use the port approved for the service |
| `SESSION_SECRET` | Unique, random, at least 32 bytes; never commit |
| `DATABASE_PATH` | SQLite file holding operational data and audit history |
| `BACKUP_DIR` | Writable backup folder |
| `ARCHIVE_DIR` | Writable archive folder |
| `BACKUP_RETENTION_DAYS` | Match the backup policy |
| `ALLOWED_CLIENT_NETWORKS` | Corporate CIDR; do not leave unrestricted unless accepted |
| `LOG_LEVEL` | `INFO` normally; `DEBUG` only temporarily |

Production mode enforces secure cookies and stricter configuration. Serve over HTTPS before real
use.

### Binding decision table

| Topology | `APP_HOST` | Notes |
|---|---|---|
| Direct access from the organization network | Specific corporate IP | **Preferred** |
| Direct access, multiple interfaces, firewall enforced | `0.0.0.0` | Restrict with firewall and `ALLOWED_CLIENT_NETWORKS` |
| Reverse proxy on the same host | `127.0.0.1` | Proxy handles the network address and TLS |
| Local development | `127.0.0.1` | Not reachable from other machines |

Prefer the specific corporate IP. `0.0.0.0` listens on every interface, including management, VPN
and backup interfaces. The project's security guidance explicitly recommends binding to the
corporate address instead.

Users connect to:

```text
http://<corporate-ip>:<port>
```

`0.0.0.0` is only a bind address; it is not a client URL.

If the host uses DHCP without a reservation and the IP changes, the service may fail to bind.
Use a static IP or DHCP reservation.

## 4. One-time database provisioning

Stop any running instance before provisioning or upgrading.

From the project root:

```powershell
.\.venv\Scripts\python.exe -m app.cli init-db
.\.venv\Scripts\python.exe -m app.cli create-admin
```

What this does:

- `init-db` creates or upgrades the schema and seeds default roles, permissions, lookups, settings
  and the default team.
- `seed` is idempotent and optional after `init-db`.
- `create-admin` creates the single `admin` account and prints a random one-time password.

Capture the printed password securely. It is shown once. The admin must change it at first sign-in.

Production rules:

- There is no default `admin/admin` in production.
- `seed-dev-admin` refuses to run outside development.
- `clean-start.ps1` is development-only; it calls `reset-dev`, which refuses in production.
- Registration cannot request the Admin role; the server rejects it even if the form is tampered
  with.
- A production service may start in bootstrap mode before the password is changed; only login and
  the password-change page are available.
- If the one-time password is lost, run `reset-admin-password` on the host.

To reset a lost admin password:

```powershell
.\.venv\Scripts\python.exe -m app.cli reset-admin-password
```

## 5. Service account

Create a dedicated local account, for example `svc_dailytracker`.

- Grant “Log on as a service”.
- Grant access only to the application folder, databases, backups, archive and logs.
- Do not use a personal account.
- Avoid `LocalSystem` unless your security policy explicitly allows it.
- Record the password in the approved secret store and rotate it according to policy.

Install NSSM and the service from an elevated PowerShell session.

## 6. NSSM service installation (primary)

Set variables for the examples:

```powershell
$Root = "C:\Apps\daily-tracker"
$Python = "$Root\.venv\Scripts\python.exe"
$HostIp = "10.x.x.x"
$Port = "8000"
$Logs = "$Root\logs"
New-Item -ItemType Directory -Force $Logs | Out-Null
```

Install the service with direct Uvicorn arguments:

```powershell
nssm install DailyTracker $Python `
  "-m uvicorn app.main:app --host $HostIp --port $Port --no-proxy-headers"

nssm set DailyTracker AppDirectory $Root
nssm set DailyTracker DisplayName "Daily Tracker"
nssm set DailyTracker Description "Daily Tracker web application"
nssm set DailyTracker AppStdout "$Logs\daily-tracker.out.log"
nssm set DailyTracker AppStderr "$Logs\daily-tracker.err.log"
nssm set DailyTracker AppRotateFiles 1
nssm set DailyTracker AppRotateBytes 10485760
nssm set DailyTracker AppExit Default Restart
nssm set DailyTracker AppRestartDelay 5000
nssm set DailyTracker Start SERVICE_AUTO_START
nssm set DailyTracker AppEnvironmentExtra APP_ENV=production
nssm set DailyTracker ObjectName ".\svc_dailytracker" "<service-account-password>"
```

Start and verify:

```powershell
nssm start DailyTracker
nssm status DailyTracker
Invoke-RestMethod http://10.x.x.x:8000/health
```

Expected JSON response (HTTP `200`, after verifying DB connectivity, Alembic head currency and foreign-key enforcement internally):

```text
status: ok
```

Test from another machine on the allowed network:

```powershell
Invoke-WebRequest http://10.x.x.x:8000/login
```

If it works on the host but not remotely, check the bind address, Windows network profile/firewall
policy and `ALLOWED_CLIENT_NETWORKS`.

Useful NSSM commands:

```powershell
nssm stop DailyTracker
nssm restart DailyTracker
nssm status DailyTracker
nssm edit DailyTracker
nssm remove DailyTracker confirm
```

If you prefer env-driven binding, you can point NSSM at `scripts\run.ps1` instead of the direct
Uvicorn command. In that case set `APP_HOST` and `APP_PORT` in `.env` and keep the service arguments
in sync with the environment. Direct Uvicorn arguments are shown here because they are explicit and
easier to audit.

## 7. Task Scheduler fallback

Use this only if NSSM/WinSW is not permitted or unavailable.

Create a task that starts Uvicorn at boot:

```powershell
$Root = "C:\Apps\daily-tracker"
$Python = "$Root\.venv\Scripts\python.exe"
$HostIp = "10.x.x.x"
$Port = "8000"

$Action = New-ScheduledTaskAction `
  -Execute $Python `
  -Argument "-m uvicorn app.main:app --host $HostIp --port $Port --no-proxy-headers" `
  -WorkingDirectory $Root

$Trigger = New-ScheduledTaskTrigger -AtStartup

$Settings = New-ScheduledTaskSettingsSet `
  -RestartCount 3 `
  -RestartInterval (New-TimeSpan -Minutes 1) `
  -MultipleInstances IgnoreNew `
  -ExecutionTimeLimit ([TimeSpan]::Zero)

Register-ScheduledTask `
  -TaskName "Daily Tracker" `
  -Action $Action `
  -Trigger $Trigger `
  -Settings $Settings `
  -User ".\svc_dailytracker" `
  -Password "<service-account-password>" `
  -Description "Daily Tracker web application"

Start-ScheduledTask -TaskName "Daily Tracker"
```

If the service account cannot be supplied non-interactively, create the task in Task Scheduler:

- **General:** run whether the user is logged on or not; do not store the password only for the
  current user; choose the dedicated service account.
- **Triggers:** At startup.
- **Actions:** start `python.exe` with the Uvicorn arguments; set “Start in” to the application
  root.
- **Settings:** restart on failure; do not stop the task because it runs longer than a limit;
  prevent multiple instances.

Task Scheduler limitations:

- It is not a true Windows Service.
- Stop/start semantics are less clean.
- Failure reporting is less visible.
- The task can be disabled by policy or by a user with sufficient rights.

## 8. HTTPS

Production secure cookies require HTTPS. Choose one approach.

### Option A: direct Uvicorn TLS

```powershell
$Python = "C:\Apps\daily-tracker\.venv\Scripts\python.exe"
$Python -m uvicorn app.main:app `
  --host 10.x.x.x `
  --port 8443 `
  --ssl-keyfile "C:\Certs\daily-tracker.key" `
  --ssl-certfile "C:\Certs\daily-tracker.crt" `
  --no-proxy-headers
```

Use the certificate/key files approved by the organization. Update the NSSM/Task Scheduler
arguments and `APP_PORT` accordingly.

### Option B: reverse proxy

If a trusted reverse proxy terminates TLS:

- Bind Uvicorn to `127.0.0.1`.
- Remove `--no-proxy-headers` only when the proxy is trusted and forwarded headers are configured.
- Ensure the proxy sends the correct `Host` and `X-Forwarded-Proto` headers.
- Restrict who can reach the proxy.
- Test sign-in and secure cookies end to end.

Reverse-proxy deployment is not preconfigured by this repository. Keep the direct Uvicorn path if a
proxy has not been approved and tested.

## 9. Backups and restore

An in-app daily scheduler (~02:00 local time) creates a daily backup, prunes old read notifications and reassesses project health; in addition, schedule a daily backup with Task Scheduler, running as the service account:

- Program: `C:\Apps\daily-tracker\.venv\Scripts\python.exe`
- Arguments: `-m app.cli backup`
- Start in: `C:\Apps\daily-tracker`

The command writes a snapshot of the application database (which includes all audit history) to
`BACKUP_DIR`. Old files are pruned according to `BACKUP_RETENTION_DAYS`.

Manual backup:

```powershell
.\.venv\Scripts\python.exe -m app.cli backup
```

Restore:

1. Stop the service (`nssm stop DailyTracker` or Task Scheduler End).
2. Back up the current database again if possible.
3. Restore the chosen file:

```powershell
.\.venv\Scripts\python.exe -m app.cli restore .\backups\daily-tracker_YYYYMMDD_HHMMSS.db --yes
```

4. Start the service.
5. Check `/health` and sign in.

Some historical migrations have no downgrade path. Restore from backup rather than attempting a
downgrade.

## 10. Upgrade and rollback

Upgrade procedure:

1. Announce a maintenance window.
2. Stop the service.
3. Run a manual backup.
4. Deploy the new code.
5. Install dependencies if `requirements.txt` changed.
6. Run `python -m app.cli init-db`.
7. Start the service.
8. Check `/health`.
9. Sign in and smoke-test the dashboard, entry form and Admin pages.

If the upgrade fails:

1. Stop the service.
2. Restore the pre-upgrade backup.
3. Deploy the previous code revision.
4. Start the service.
5. Check `/health` and sign in.

Record the migration revision with:

```powershell
.\.venv\Scripts\python.exe -m alembic current
```

## 11. Logs, health and monitoring

NSSM writes two log streams to the paths configured with `AppStdout` and `AppStderr`. The examples
use:

```text
C:\ProgramData\DailyTracker\logs\daily-tracker.out.log
C:\ProgramData\DailyTracker\logs\daily-tracker.err.log
```

The temporary test service installed on this workstation uses:

```text
C:\ProgramData\DailyTracker\logs\daily-tracker-test.out.log
C:\ProgramData\DailyTracker\logs\daily-tracker-test.err.log
```

What each contains:

| File | Contents |
|---|---|
| `*.out.log` | Uvicorn startup/access output: HTTP method, path, status and remote client |
| `*.err.log` | Application `daily_tracker` logs: request ids, method/path/status/duration, warnings and exceptions |

Log level is controlled by `LOG_LEVEL` in `.env` (`INFO` normally). NSSM is configured with:

```text
AppRotateFiles = 1
AppRotateBytes = 10485760
```

so logs rotate at 10 MB. Audit history is stored in the application database and shown in the app under
**Audit History**; it is not written to these log files.

Useful commands:

```powershell
Get-ChildItem C:\ProgramData\DailyTracker\logs
Get-Content C:\ProgramData\DailyTracker\logs\daily-tracker.err.log -Tail 100
Get-Content C:\ProgramData\DailyTracker\logs\daily-tracker.out.log -Tail 100
```

Also monitor:

- Disk space for `data.db`, `data.db-wal`, `backups\`, `archive\` and
  `logs\`.
- Windows Event Viewer for service start/stop failures.
- Never log passwords, session cookies or one-time passwords.

Health check:

```powershell
Invoke-RestMethod http://10.x.x.x:8000/health
```

Expected result: HTTP `200` with `status: ok` (HTTP `503` `not_ready` if migrations are pending or foreign keys are disabled).

## 12. Security hardening

- Bind to the corporate IP, not every interface.
- Set `ALLOWED_CLIENT_NETWORKS` to the narrowest practical CIDR.
- Use HTTPS.
- Protect `.env`, `.db`, `backups\`, `archive\` and logs with file ACLs.
- Run the service as a dedicated account, not a personal or domain-admin account.
- Do not use `admin/admin` in production.
- Capture the `create-admin` temporary password securely.
- Force the admin password change at first sign-in.
- Keep registration approval enabled; do not assign the Admin role to users.
- Keep one Uvicorn worker.
- Review audit history and failed sign-in logs.
- Take backups before migrations and upgrades.

## 13. Troubleshooting

| Symptom | Likely cause | Action |
|---|---|---|
| Service starts then exits | Wrong working directory, Python path or `.env`; port conflict | Check NSSM stderr log and `nssm status` |
| `Port 8000 is in use` | Another process owns the port | Stop it or change `APP_PORT` and service args |
| App works on host but not remotely | Bound to `127.0.0.1` or blocked by network policy | Set `APP_HOST` to the corporate IP; check allowlist |
| `database is locked` | Another process or the app is running; long transaction | Stop the other process; retry |
| `/health` says migrations pending | New code started before `init-db` | Stop service, run `init-db`, start |
| Login says no Admin exists | Production database was not bootstrapped | Stop service, run `create-admin` |
| Admin password lost | One-time password lost | Run `reset-admin-password` |
| Login loops after HTTPS change | Secure cookies and scheme mismatch | Verify HTTPS and proxy headers |
| Backup task fails | Service account lacks permission | Grant read/write on DB and backup directory |
| Service cannot bind after reboot | DHCP changed the IP | Use a static IP/reservation; restart service |

## 14. Final production checklist

- [ ] `.env` has `APP_ENV=production`.
- [ ] `SESSION_SECRET` is strong and stored securely.
- [ ] `APP_HOST` is the corporate IP (not `127.0.0.1` for direct access).
- [ ] `ALLOWED_CLIENT_NETWORKS` is set to the approved CIDR.
- [ ] The service account has least-privilege ACLs.
- [ ] NSSM service or Task Scheduler task is installed with automatic start.
- [ ] `init-db` completed.
- [ ] `create-admin` completed and the one-time password captured.
- [ ] `/health` returns `status: ok` (HTTP `200`).
- [ ] Remote access works from an allowed machine.
- [ ] HTTPS is configured.
- [ ] Daily backup task is scheduled.
- [ ] Restore has been tested in a maintenance window.
- [ ] Admin signed in and changed the temporary password.
- [ ] Registration approval flow was tested.
- [ ] Logs and disk space are monitored.
