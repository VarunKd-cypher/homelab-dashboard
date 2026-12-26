# Homelab Dashboard

One page for your whole homelab: host health, network, DNS, monitoring and
every service — with a **“Needs attention”** roll-up so problems find you
instead of the other way round.


Built for a Raspberry Pi 5 + OpenWrt + AdGuard Home setup, useful for any
homelab. **One container, Python standard library only — zero pip installs.**

## Why another dashboard?

Homepage, Homarr, Dashy and Glance are great launchers. This one is an
**operations page**: it answers “is anything wrong right now?” first
(alerts roll-up, live host telemetry, sparklines), and launches services
second. Config is one JSON file you can keep in Git; API keys stay
server-side and never reach the browser.

## Features

- **Needs-attention roll-up** — down services, Prometheus targets down,
  Uptime Kuma monitors down, collector errors, all in one banner
- **Host telemetry** — CPU, RAM, disk, temperature, uptime, live network
  throughput + sparkline history (reads `/proc`, ideal on a Pi)
- **Built-in collectors**
  - AdGuard Home — queries, blocked, blocked %, DNS latency
  - Prometheus — targets up/down
  - Uptime Kuma — monitors up/down (status-page heartbeat API)
  - OpenWrt — reachability (+ optional metrics JSON)
  - Generic `json` — point at any API, pick fields by dot-path
  - Generic `link` — HTTP health check + status dot
- **Search** (`/` shortcut), dark/light theme, mobile layout, auto-refresh
- Demo mode with sample data so you can preview before wiring anything up

## Quick start

```bash
git clone <your-fork-url> homelab-dashboard
cd homelab-dashboard
cp config.example.json config.json   # edit IPs, URLs, passwords
# set "demo": false in config.json when ready for live data
docker compose up -d --build
# open http://<your-server>:20211
```

No Docker? `python3 app.py` works anywhere Python 3.9+ runs.

> Reaching LAN services (router, AdGuard) from inside the container may need
> `network_mode: host` — uncomment it in `docker-compose.yml`.

## Configuration

Everything lives in `config.json` (git-ignored, since it holds passwords).
`config.example.json` is a complete working example modelled on a real
Pi 5 + dual-OpenWrt + AdGuard + NetAlertX + Prometheus + Uptime Kuma +
Tailscale lab.

```json
{ "name": "AdGuard Home", "desc": "DNS & ad-block", "icon": "🛡️",
  "type": "adguard", "url": "http://192.168.1.1:3000", "auth": "admin:password" }
```

Generic JSON widget — any API, no code:

```json
{ "name": "My API", "type": "json", "url": "http://host/ui",
  "api_url": "http://host/api/stats",
  "fields": [ {"label": "Users", "path": "data.users"},
              {"label": "Queue", "path": "data.queue.0"} ] }
```

## Adding a collector

Collectors are small functions in `app.py` (`collect()`). A new one is
~10 lines: fetch JSON, return `{"status": "up|warn|down", "metrics": [...]}`.
PRs welcome — TrueNAS, UniFi, Pi-hole, Jellyfin, *arr apps, Docker and
Proxmox are natural next additions.

## Security notes

- Read-only: the dashboard never changes anything on your services.
- Credentials live only in `config.json` on the server; the browser only
  ever sees aggregated metrics.
- It has no built-in login — keep it on your LAN / Tailscale, or put it
  behind your reverse proxy's auth (Authelia, Authentik, basic auth).

## Roadmap

- [ ] More collectors (TrueNAS, UniFi, Pi-hole, Docker, Proxmox, Jellyfin, *arr)
- [ ] Per-service history sparklines
- [ ] Optional OIDC / basic-auth gate
- [ ] Drag-and-drop board editing (config stays the source of truth)

## License

MIT — use it, fork it, ship it.

## Inspired by

- [Rackward](https://github.com/Bestbow35/rackward) — live network map down to
  the switch port, racks, change tracking, backups (AGPL-3.0, Go)
- [LabLoom](https://github.com/matthewaasi/LabLoom) — browser-configured
  Docker/Unraid monitoring (Python)
- Homepage, Homarr, Dashy, Glance — the launcher dashboards this complements

From those threads this project takes: a network-map view, a
“what breaks if this dies?” dependency view, subnet discovery that
pre-fills your config, read-only collectors, a Dockerfile from day one,
a demo mode, and light/dark themes that follow your system.
