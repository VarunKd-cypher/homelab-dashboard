#!/usr/bin/env python3
"""Cypher Homelab Dashboard — single-file, standard-library-only backend.

Serves the UI, proxies service APIs (keys stay server-side), collects host
metrics, and rolls everything into one /api/state JSON the frontend polls.
No pip installs. Run: python3 app.py  (config: config.json or $CONFIG)
"""
import base64, json, os, socket, ssl, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).parent
CONFIG_PATH = Path(os.environ.get("CONFIG", ROOT / "config.json"))
PORT = int(os.environ.get("PORT", "20211"))
HISTORY = []  # (ts, cpu, ram, net_rx_rate, net_tx_rate)
_prev_net = None

def load_config():
    for p in (CONFIG_PATH, ROOT / "config.example.json"):
        if p.exists():
            return json.loads(p.read_text())
    return {"title": "Homelab", "sections": []}

CFG = load_config()
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE  # homelab services often use self-signed certs

def http_json(url, timeout=4, headers=None, basic=None):
    req = urllib.request.Request(url, headers=headers or {})
    if basic:
        req.add_header("Authorization", "Basic " + base64.b64encode(basic.encode()).decode())
    with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
        return json.loads(r.read().decode("utf-8", "replace"))

def http_status(url, timeout=4):
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return None

# ---------- host metrics (Linux /proc, works on Raspberry Pi) ----------
def host_metrics():
    m = {"hostname": socket.gethostname()}
    try:
        mem = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, v = line.split(":", 1); mem[k] = int(v.split()[0])  # kB
        m["ram_total_gb"] = round(mem["MemTotal"] / 1048576, 1)
        m["ram_free_gb"] = round(mem.get("MemAvailable", 0) / 1048576, 1)
        m["ram_pct"] = round(100 * (1 - mem.get("MemAvailable", 0) / mem["MemTotal"]), 1)
    except Exception: pass
    try:
        st = os.statvfs("/")
        m["disk_free_gb"] = round(st.f_bavail * st.f_frsize / 1e9, 1)
        m["disk_pct"] = round(100 * (1 - st.f_bavail / st.f_blocks), 1)
    except Exception: pass
    try:
        m["load1"] = round(os.getloadavg()[0], 2)
        m["cpu_pct"] = round(min(100, 100 * os.getloadavg()[0] / (os.cpu_count() or 1)), 1)
    except Exception: pass
    for p in ("/sys/class/thermal/thermal_zone0/temp",):
        try: m["temp_c"] = round(int(Path(p).read_text()) / 1000, 1)
        except Exception: pass
    try:
        up = float(Path("/proc/uptime").read_text().split()[0])
        m["uptime_h"] = round(up / 3600, 1)
    except Exception: pass
    global _prev_net
    try:
        rx = tx = 0
        for line in Path("/proc/net/dev").read_text().splitlines()[2:]:
            name, rest = line.split(":", 1)
            if name.strip() == "lo": continue
            f = rest.split(); rx += int(f[0]); tx += int(f[8])
        now = time.time()
        if _prev_net:
            dt = max(now - _prev_net[0], 0.1)
            m["net_rx_mbps"] = round((rx - _prev_net[1]) * 8 / dt / 1e6, 2)
            m["net_tx_mbps"] = round((tx - _prev_net[2]) * 8 / dt / 1e6, 2)
        _prev_net = (now, rx, tx)
    except Exception: pass
    HISTORY.append({"t": int(time.time()), "cpu": m.get("cpu_pct"), "ram": m.get("ram_pct"),
                    "rx": m.get("net_rx_mbps"), "tx": m.get("net_tx_mbps")})
    del HISTORY[:-120]
    return m

# ---------- service collectors ----------
def collect(svc):
    """Return {status, metrics:[{label,value}], note} for one configured service."""
    kind, url = svc.get("type", "link"), (svc.get("url") or "").rstrip("/")
    out = {"status": "unknown", "metrics": []}
    try:
        if kind == "adguard":
            d = http_json(url + "/control/stats", basic=svc.get("auth"))
            q, b = d.get("num_dns_queries", 0), d.get("num_blocked_filtering", 0)
            out["metrics"] = [
                {"label": "Queries", "value": f"{q:,}"},
                {"label": "Blocked", "value": f"{b:,}"},
                {"label": "Blocked %", "value": round(100 * b / q, 1) if q else 0},
                {"label": "Latency", "value": f"{round(d.get('avg_processing_time',0)*1000,1)} ms"}]
            out["status"] = "up"
        elif kind == "prometheus":
            d = http_json(url + "/api/v1/targets?state=active")
            targets = d["data"]["activeTargets"]
            up = sum(1 for t in targets if t["health"] == "up")
            out["metrics"] = [{"label": "Up", "value": up},
                              {"label": "Down", "value": len(targets) - up}]
            out["status"] = "up" if up == len(targets) else "warn"
            if len(targets) - up: out["note"] = f"{len(targets)-up} target(s) down"
        elif kind == "uptime-kuma":
            slug = svc.get("slug", "default")
            d = http_json(f"{url}/api/status-page/heartbeat/{slug}")
            beats = [v[-1]["status"] for v in d.get("heartbeatList", {}).values() if v]
            up = sum(1 for s in beats if s == 1)
            out["metrics"] = [{"label": "Up", "value": up},
                              {"label": "Down", "value": len(beats) - up}]
            out["status"] = "up" if up == len(beats) else "warn"
            if len(beats) - up: out["note"] = f"{len(beats)-up} monitor(s) down"
        elif kind == "openwrt":
            # LuCI/ubus JSON-RPC needs a session; simplest reliable probe is HTTP
            # plus optional Prometheus node_exporter URL in `metrics_url`.
            code = http_status(url)
            out["status"] = "up" if code and code < 500 else "down"
            if svc.get("metrics_url"):
                d = http_json(svc["metrics_url"])
                out["metrics"] = d.get("metrics", [])[:4]
        elif kind == "json":
            d = http_json(svc["api_url"], headers=svc.get("headers"), basic=svc.get("auth"))
            for spec in svc.get("fields", [])[:4]:
                v = d
                for key in spec["path"].split("."):
                    v = v[int(key)] if key.isdigit() else v[key]
                out["metrics"].append({"label": spec["label"], "value": v})
            out["status"] = "up"
        else:  # link / generic HTTP health check
            if url:
                code = http_status(svc.get("health_url") or url)
                out["status"] = "up" if code and code < 500 else "down"
                if out["status"] == "down": out["note"] = "Unreachable"
    except Exception as e:
        out["status"] = "down"; out["note"] = f"Collector error: {type(e).__name__}"
    return out

DEMO = {  # shown when config has "demo": true, so anyone can preview the UI
 "Main Router (OpenWrt)": ("up", [("CPU",4.1),("RAM",45.1),("Conntrack",259),("Load 1m",0.63)]),
 "AdGuard Home": ("up", [("Queries","42,796"),("Blocked",850),("Blocked %",2.0),("Latency","10.8 ms")]),
 "NetAlertX": ("up", [("Devices",38),("Online",31),("New",1),("Alerts",0)]),
 "Prometheus": ("warn", [("Up",4),("Down",1)]),
 "Uptime Kuma": ("up", [("Up",12),("Down",0)]),
 "Tailscale Mesh": ("up", [("Peers",6),("Online",5)]),
}

def state():
    sections, alerts = [], []
    jobs = []
    for sec in CFG.get("sections", []):
        for svc in sec.get("services", []):
            jobs.append(svc)
    if CFG.get("demo"):
        results = {}
        for svc in jobs:
            st, mets = DEMO.get(svc["name"], ("up", []))
            results[id(svc)] = {"status": st, "metrics": [{"label": l, "value": v} for l, v in mets]}
            if st != "up": alerts.append({"service": svc["name"], "level": st, "note": "Needs attention"})
    else:
        with ThreadPoolExecutor(max_workers=12) as ex:
            collected = list(ex.map(collect, jobs))
        results = {id(s): r for s, r in zip(jobs, collected)}
        for svc, r in zip(jobs, collected):
            if r["status"] in ("down", "warn"):
                alerts.append({"service": svc["name"], "level": r["status"],
                               "note": r.get("note", "Needs attention")})
    for sec in CFG.get("sections", []):
        services = []
        for svc in sec.get("services", []):
            r = results[id(svc)]
            services.append({**{k: svc.get(k) for k in ("name","desc","url","icon")}, **r})
        sections.append({"name": sec["name"], "services": services})
    host = host_metrics()
    if CFG.get("demo"):
        host.update({"cpu_pct":7,"ram_free_gb":5.7,"disk_free_gb":14,"temp_c":45.8,"uptime_h":15.1,
                     "ram_pct":27.2,"disk_pct":53.5,"net_rx_mbps":16,"net_tx_mbps":7.5})
    return {"title": CFG.get("title","Homelab"), "host_label": CFG.get("host_label",""),
            "time": int(time.time()), "host": host, "history": HISTORY[-60:],
            "alerts": alerts, "sections": sections, "topology": CFG.get("topology", [])}

def discover():
    """TCP-probe the configured /24 for common homelab ports; pre-fills config."""
    import ipaddress
    subnet = CFG.get("discovery_subnet", "192.168.1.0/24")
    ports = [22, 53, 80, 443, 3000, 3001, 8080, 9090, 20211]
    hosts = [str(h) for h in ipaddress.ip_network(subnet, strict=False).hosts()]
    def probe(ip):
        open_ports = []
        for port in ports:
            try:
                with socket.create_connection((ip, port), timeout=0.35):
                    open_ports.append(port)
            except Exception:
                pass
        return {"ip": ip, "ports": open_ports} if open_ports else None
    with ThreadPoolExecutor(max_workers=64) as ex:
        found = [r for r in ex.map(probe, hosts) if r]
    return {"subnet": subnet, "found": found}

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_file(self, path, ctype):
        data = path.read_bytes()
        self.send_response(200); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", len(data)); self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.send_file(ROOT / "static" / "index.html", "text/html; charset=utf-8")
        elif self.path == "/api/state":
            body = json.dumps(state()).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", len(body)); self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/discover":
            body = json.dumps(discover()).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", len(body)); self.end_headers()
            self.wfile.write(body)
        elif self.path == "/healthz":
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
        else:
            self.send_response(404); self.end_headers()

if __name__ == "__main__":
    print(f"{CFG.get('title','Homelab')} dashboard on http://0.0.0.0:{PORT}  (demo={bool(CFG.get('demo'))})")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
