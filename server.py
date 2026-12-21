#!/usr/bin/env python3
"""python3 server.py [--port 8005]  ->  map: http://localhost:8005   admin: http://localhost:8005/admin

Local: listens on this computer only and reads GOOGLE_PLACES_API_KEY and ADMIN_PASSWORD from .env.
Railway: listens on $PORT, reads the same names from the service variables and keeps app.db on the volume mounted at /data.
The map is OpenStreetMap data from openfreemap.org (style: web/harita.json) and needs no key. The Google key stays on the server, to find the address of approved reports.
Places are in data/places.json. Visitor reports and ratings are in data/app.db; an approved report overrides places.json on the map.
"""
import argparse, gzip, hashlib, hmac, json, os, re, secrets, signal, sqlite3, sys, time, urllib.request
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from pathlib import Path

R = Path(__file__).resolve().parent
WEB = R / "web"
ASSETS = {"/leaflet/leaflet.js": "text/javascript", "/leaflet/leaflet.css": "text/css", "/maplibre/maplibre-gl.js": "text/javascript",
          "/maplibre/maplibre-gl.css": "text/css", "/maplibre/leaflet-maplibre-gl.js": "text/javascript", "/harita.json": "application/json"}
STATUSES = ["Aynı yerde faaliyet gösteriyor", "Taşınmış ama hâlâ açık", "İsim veya işletmeci değiştirmiş", "Kapanmış",
            "Geçici olarak kapalı", "Doğrulanamadı"]      # the last one cannot be reported by visitors
HOSTED = bool(os.environ.get("RAILWAY_ENVIRONMENT_NAME"))      # behind Railway's HTTPS proxy
DB = os.environ.get("APP_DB") or os.path.join(os.environ.get("RAILWAY_VOLUME_MOUNT_PATH") or R / "data", "app.db")
SECURE = "; Secure" if HOSTED else ""
HITS, LOCK, BASE = defaultdict(deque), Lock(), []


def setting(name):
    if os.environ.get(name):
        return os.environ[name]
    m = re.search(rf"^\s*(?:export\s+)?{name}\s*=\s*[\"']?([^\"'\s#]+)", ((R / ".env").read_text() if (R / ".env").exists() else ""), re.M)
    return m[1] if m else ""


class db:
    def __enter__(self):
        self.c = sqlite3.connect(DB, timeout=10); self.c.row_factory = sqlite3.Row
        return self.c

    def __exit__(self, t, *_):
        self.c.rollback() if t else self.c.commit()
        self.c.close()


def digest(t):
    return hashlib.sha256(t.encode()).hexdigest()


def init_db():
    with db() as c:
        c.execute("""create table if not exists reports(id integer primary key, location_id text not null, created integer not null,
            status text not null, address text not null, comment text not null, state text not null default 'pending', decided integer,
            final_status text, final_address text, note text, lat real, lng real)""")
        c.execute("create table if not exists sessions(token text primary key, expires integer not null)")
        c.execute("""create table if not exists ratings(location_id text not null, voter text not null, rating integer not null check(rating between 1 and 5),
            updated integer not null, primary key(location_id, voter))""")


def current(private=False, voter=""):
    """Base data with approved reports on top; keys starting with _ are for the admin only."""
    with db() as c:
        over = {x["location_id"]: x for x in c.execute("select * from reports where state='approved' order by decided, id")}
        votes = {x[0]: (round(x[1], 2), x[2]) for x in c.execute("select location_id, avg(rating), count(*) from ratings group by location_id")}
        mine = dict(c.execute("select location_id, rating from ratings where voter=?", (voter,)).fetchall()) if voter else {}
    out = []
    for b in BASE:
        d = dict(b)
        d["avg"], d["votes"] = votes.get(d["id"], (0, 0)); d["mine"] = mine.get(d["id"], 0)
        if o := over.get(d["id"]):
            d.update(status=o["final_status"], note=o["note"])
            if o["final_address"]:
                d.update(today="", url="", todayAddr=o["final_address"])
                if o["lat"] is not None:
                    d.update(lat=o["lat"], lng=o["lng"], approx=False)
        out.append(d if private else {k: v for k, v in d.items() if k[0] != "_"})
    return out


def geocode(address):
    body = {"textQuery": address if "stanbul" in address else address + ", İstanbul", "languageCode": "tr", "regionCode": "TR", "pageSize": 1,
            "locationRestriction": {"rectangle": {"low": {"latitude": 40.75, "longitude": 27.95}, "high": {"latitude": 41.6, "longitude": 29.95}}}}
    q = urllib.request.Request("https://places.googleapis.com/v1/places:searchText", json.dumps(body).encode(),
        {"Content-Type": "application/json", "X-Goog-Api-Key": setting("GOOGLE_PLACES_API_KEY"), "X-Goog-FieldMask": "places.location,places.formattedAddress"})
    try:
        p = json.loads(urllib.request.urlopen(q, timeout=15).read()).get("places")
        return p and (p[0]["location"]["latitude"], p[0]["location"]["longitude"], p[0]["formattedAddress"])
    except (OSError, ValueError, KeyError):
        return None


def limited(bucket, n, seconds, add=True):
    with LOCK:
        q, now = HITS[bucket], time.time()
        while q and q[0] < now - seconds:
            q.popleft()
        if len(q) >= n:
            return True
        if add:
            q.append(now)
        return False


class Bad(Exception):
    def __init__(self, msg, code=400):
        self.msg, self.code = msg, code


def text(b, k, n):
    v = b.get(k, "")
    if not isinstance(v, str):
        raise Bad("Geçersiz bilgi.")
    v = v.strip()
    if len(v) > n:
        raise Bad(f"En fazla {n} karakter yazabilirsin.")
    return v


def suggest(b, ip):
    d = next((x for x in BASE if x["id"] == b.get("id")), None)
    st, addr, com = b.get("status"), text(b, "address", 300), text(b, "comment", 1000)
    if not d or st not in STATUSES[:-1]:
        raise Bad("Lütfen bir durum seç.")
    if limited(("report", ip), 10, 600):
        raise Bad("Kısa sürede çok fazla bildirim gönderdin. Biraz sonra yeniden dene.", 429)
    with db() as c:
        c.execute("insert into reports(location_id,created,status,address,comment) values(?,?,?,?,?)", (d["id"], int(time.time()), st, addr, com))
    return {"ok": True}


def rate(b, voter, ip):
    lid, n = b.get("id"), b.get("rating")
    if not any(x["id"] == lid for x in BASE) or type(n) is not int or not 0 <= n <= 5:
        raise Bad("Geçersiz puan.")
    if limited(("rate", ip), 60, 600):
        raise Bad("Kısa sürede çok fazla puan verdin. Biraz sonra yeniden dene.", 429)
    with db() as c:
        if n == 0:
            c.execute("delete from ratings where location_id=? and voter=?", (lid, voter))
        else:
            known = c.execute("select 1 from ratings where location_id=? and voter=?", (lid, voter)).fetchone()
            if not known and limited(("newvote", ip, lid), 5, 86400):      # clearing cookies must not give endless votes
                raise Bad("Bu ağdan bu mekâna bugün çok fazla puan verildi.", 429)
            c.execute("""insert into ratings values(?,?,?,?) on conflict(location_id, voter) do update set rating=excluded.rating, updated=excluded.updated""",
                      (lid, voter, n, int(time.time())))
        a, k = c.execute("select avg(rating), count(*) from ratings where location_id=?", (lid,)).fetchone()
    return {"avg": round(a or 0, 2), "votes": k, "mine": n}


def admin_list():
    now = {d["id"]: d for d in current(True)}
    with db() as c:
        rows = [dict(x) for x in c.execute("select * from reports order by coalesce(decided, created) desc, id desc")]
    return {"statuses": STATUSES, "reports": [{**x, "place": now[x["location_id"]]} for x in rows if x["location_id"] in now]}


def decide(b):
    act, rid = b.get("action"), b.get("id")
    if act not in ("approve", "reject", "undo") or not isinstance(rid, int):
        raise Bad("Geçersiz işlem.")
    msg, now = "", time.time_ns() // 1000
    if act == "approve":
        st, addr, note = b.get("status"), text(b, "address", 300), text(b, "note", 1000)
        if st not in STATUSES:
            raise Bad("Geçersiz durum.")
        g = geocode(addr) if addr else None
        msg = "Onaylandı, haritada güncellendi."
        if addr:
            msg += f" Konum: {g[2]}" if g else " Adres bulunamadı, haritadaki yeri değişmedi."
        sql, args = "update reports set state='approved',decided=?,final_status=?,final_address=?,note=?,lat=?,lng=? where id=? and state='pending'", \
            (now, st, addr, note, g and g[0], g and g[1], rid)
    elif act == "reject":
        msg, sql, args = "Reddedildi.", "update reports set state='rejected',decided=? where id=? and state='pending'", (now, rid)
    else:
        msg, sql, args = "Geri alındı, yeniden bekleyenlerde.", "update reports set state='pending',decided=null where id=? and state<>'pending'", (rid,)
    with db() as c:
        if c.execute(sql, args).rowcount != 1:
            raise Bad("Bu bildirim az önce değişmiş. Sayfayı yenile.", 409)
    return {"ok": True, "message": msg}


class H(BaseHTTPRequestHandler):
    timeout = 30      # drop connections that send nothing

    def send(self, body, kind="application/json", code=200, headers=(), cache="no-store"):
        b = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode()
        if len(b) > 1000 and not isinstance(body, bytes) and "gzip" in self.headers.get("Accept-Encoding", ""):
            b = gzip.compress(b, 5); headers = (*headers, ("Content-Encoding", "gzip"))
        self.send_response(code)
        for k, v in (("Content-Type", kind if isinstance(body, bytes) else kind + "; charset=utf-8"), ("Content-Length", str(len(b))), ("Cache-Control", cache),
                     ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Vary", "Accept-Encoding"), *headers):
            self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)

    def token(self, name="ist_admin"):
        # Read by hand: SimpleCookie gives up when another localhost app has set a cookie it cannot parse.
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return ""

    def is_admin(self):
        with db() as c:
            return bool(c.execute("select 1 from sessions where token=? and expires>?", (digest(self.token()), int(time.time()))).fetchone())

    def admin(self):
        if not self.is_admin():
            raise Bad("Giriş yapmalısın.", 401)

    def do_GET(self):
        p = self.path.split("?")[0]
        try:
            if p == "/": self.send((WEB / "index.html").read_text(), "text/html")
            elif p == "/admin": self.send((WEB / "admin.html").read_text(), "text/html")
            elif p in ASSETS: self.send((WEB / p[1:]).read_text(), ASSETS[p], cache="max-age=86400")
            elif p == "/istanbul.json": self.send((WEB / "istanbul.json").read_text())
            elif p == "/data.json": self.send(current(voter=self.token("ist_voter")))
            elif p == "/kaynak.json":
                src = json.loads((R / "data/kaynak.json").read_text())
                self.send({"fields": {k: v for k, v in src.items() if v}, "cover": (WEB / "kapak.jpg").exists()})
            elif p == "/kapak.jpg" and (WEB / "kapak.jpg").exists(): self.send((WEB / "kapak.jpg").read_bytes(), "image/jpeg")
            elif p == "/api/session": self.send({"admin": self.is_admin()})
            elif p == "/api/admin/reports": self.admin(); self.send(admin_list())
            else: self.send({"error": "Bulunamadı."}, code=404)
        except Bad as e:
            self.send({"error": e.msg}, code=e.code)

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 < n <= 20000:
                raise Bad("Geçersiz istek.", 413)
            raw = self.rfile.read(n)
            o = self.headers.get("Origin")
            if self.headers.get_content_type() != "application/json" or o and o.split("://")[-1] != self.headers.get("Host"):
                raise Bad("Geçersiz istek.", 403)
            b = json.loads(raw)
            if not isinstance(b, dict):
                raise Bad("Geçersiz istek.")
            # Behind the proxy every connection comes from Railway; it puts the visitor's address in X-Real-IP.
            ip, p = HOSTED and self.headers.get("X-Real-IP") or self.client_address[0], self.path
            if p == "/api/suggest": self.send(suggest(b, ip))
            elif p == "/api/rate":
                v = self.token("ist_voter")
                if not re.fullmatch(r"[\w-]{32}", v):
                    v = secrets.token_urlsafe(24)
                self.send(rate(b, v, ip), headers=[("Set-Cookie", f"ist_voter={v}; HttpOnly; SameSite=Lax; Path=/; Max-Age=31536000{SECURE}")])
            elif p == "/api/login":
                pw = setting("ADMIN_PASSWORD")
                if limited(("login", ip), 8, 600, add=False):
                    raise Bad("Çok fazla deneme. 10 dakika sonra yeniden dene.", 429)
                if not pw or not hmac.compare_digest(str(b.get("password", "")).encode(), pw.encode()):
                    limited(("login", ip), 8, 600); raise Bad("Şifre yanlış.", 401)
                t, now = secrets.token_urlsafe(32), int(time.time())
                with db() as c:
                    c.execute("delete from sessions where expires<?", (now,)); c.execute("insert into sessions values(?,?)", (digest(t), now + 43200))
                self.send({"ok": True}, headers=[("Set-Cookie", f"ist_admin={t}; HttpOnly; SameSite=Strict; Path=/; Max-Age=43200{SECURE}")])
            elif p == "/api/logout":
                with db() as c:
                    c.execute("delete from sessions where token=?", (digest(self.token()),))
                self.send({"ok": True}, headers=[("Set-Cookie", f"ist_admin=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0{SECURE}")])
            elif p == "/api/admin/decide": self.admin(); self.send(decide(b))
            else: raise Bad("Bulunamadı.", 404)
        except Bad as e:
            self.send({"error": e.msg}, code=e.code)
        except ValueError:
            self.send({"error": "Geçersiz istek."}, code=400)

    def log_message(self, *a): pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--port", type=int, default=int(os.environ.get("PORT") or 8005)); a = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    for k in ("GOOGLE_PLACES_API_KEY", "ADMIN_PASSWORD"):
        if not setting(k):
            print(f"WARNING: {k} is not set", flush=True)
    init_db(); BASE = json.loads((R / "data/places.json").read_text())
    for x in BASE:      # places with a write-up count as recommended by the book too
        x["star"] = bool(x["star"] or x["text"])
    print(f"{len(BASE)} locations -> http://localhost:{a.port}  (admin: /admin)", flush=True)
    ThreadingHTTPServer(("0.0.0.0" if HOSTED else "127.0.0.1", a.port), H).serve_forever()
