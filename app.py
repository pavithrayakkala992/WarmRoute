from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from pathlib import Path
import json, sqlite3, uuid, threading
from datetime import datetime, timezone
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "warmroute.db"
LOCK = threading.Lock()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
    finally:
        conn.close()


def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS donations (
          id TEXT PRIMARY KEY, donor TEXT NOT NULL, item TEXT NOT NULL,
          quantity INTEGER NOT NULL CHECK(quantity >= 0), location TEXT NOT NULL,
          created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS shelters (
          id TEXT PRIMARY KEY, name TEXT NOT NULL, item TEXT NOT NULL,
          needed INTEGER NOT NULL CHECK(needed >= 0), location TEXT NOT NULL,
          urgency TEXT NOT NULL CHECK(urgency IN ('Critical','High','Medium','Low')),
          created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS tasks (
          id TEXT PRIMARY KEY, donation_id TEXT NOT NULL REFERENCES donations(id),
          shelter_id TEXT NOT NULL REFERENCES shelters(id), item TEXT NOT NULL,
          quantity INTEGER NOT NULL CHECK(quantity > 0), score INTEGER NOT NULL,
          reason TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('Open','Claimed','Picked up','Delivered')),
          volunteer TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
        """)
        if c.execute("SELECT COUNT(*) FROM donations").fetchone()[0] == 0:
            ts = now()
            donations = [
                ("d-1001", "SRM Student Volunteers", "Blankets", 42, "Mangalagiri", ts),
                ("d-1002", "Community Donation Drive", "Jackets", 28, "Vijayawada", ts),
                ("d-1003", "Campus Collection Desk", "Blankets", 18, "Tadepalli", ts),
                ("d-1004", "Local Residents Group", "Woollen caps", 35, "Guntur", ts),
            ]
            shelters = [
                ("s-2001", "Hope Shelter", "Blankets", 30, "Mangalagiri", "Critical", ts),
                ("s-2002", "New Dawn Centre", "Jackets", 20, "Vijayawada", "High", ts),
                ("s-2003", "Community Care Home", "Woollen caps", 24, "Guntur", "Medium", ts),
                ("s-2004", "Sunrise Night Shelter", "Blankets", 16, "Tadepalli", "High", ts),
            ]
            c.executemany("INSERT INTO donations VALUES (?,?,?,?,?,?)", donations)
            c.executemany("INSERT INTO shelters VALUES (?,?,?,?,?,?,?)", shelters)


def rowdict(r):
    return dict(r) if r else None


def urgency_score(level):
    return {"Critical": 100, "High": 75, "Medium": 50, "Low": 25}.get(level, 25)


def stats():
    with db() as c:
        donations = c.execute("SELECT COALESCE(SUM(quantity),0) n FROM donations").fetchone()["n"]
        needs = c.execute("SELECT COALESCE(SUM(needed),0) n FROM shelters").fetchone()["n"]
        distributed = c.execute("SELECT COALESCE(SUM(quantity),0) n FROM tasks WHERE status='Delivered'").fetchone()["n"]
        open_tasks = c.execute("SELECT COUNT(*) n FROM tasks WHERE status='Open'").fetchone()["n"]
        claimed = c.execute("SELECT COUNT(*) n FROM tasks WHERE status IN ('Claimed','Picked up')").fetchone()["n"]
        shelters = c.execute("SELECT COUNT(*) n FROM shelters").fetchone()["n"]
        donations_count = c.execute("SELECT COUNT(*) n FROM donations").fetchone()["n"]
    return {"available_items": donations, "remaining_need": needs, "distributed": distributed,
            "open_tasks": open_tasks, "in_progress": claimed, "shelters": shelters,
            "donation_entries": donations_count}


def generate_matches():
    created = []
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        shelters = c.execute("SELECT * FROM shelters WHERE needed > 0 ORDER BY CASE urgency WHEN 'Critical' THEN 1 WHEN 'High' THEN 2 WHEN 'Medium' THEN 3 ELSE 4 END, created_at").fetchall()
        for sh in shelters:
            outstanding = c.execute("SELECT COALESCE(SUM(quantity),0) n FROM tasks WHERE shelter_id=? AND status IN ('Open','Claimed','Picked up')", (sh['id'],)).fetchone()['n']
            remaining_need = max(0, sh['needed'] - outstanding)
            if remaining_need == 0:
                continue
            dons = c.execute("SELECT * FROM donations WHERE item=? AND quantity>0 ORDER BY CASE WHEN lower(location)=lower(?) THEN 0 ELSE 1 END, created_at", (sh['item'], sh['location'])).fetchall()
            for don in dons:
                if remaining_need <= 0:
                    break
                open_alloc = c.execute("SELECT COALESCE(SUM(quantity),0) n FROM tasks WHERE donation_id=? AND status='Open'", (don['id'],)).fetchone()['n']
                free_stock = max(0, don['quantity'] - open_alloc)
                if free_stock <= 0:
                    continue
                qty = min(remaining_need, free_stock)
                same_area = don['location'].strip().casefold() == sh['location'].strip().casefold()
                score = min(100, urgency_score(sh['urgency']) + (15 if same_area else 0))
                reason = f"{sh['urgency']} urgency; " + ("same-area collection point" if same_area else "matching item available; location needs volunteer confirmation")
                tid = "t-" + uuid.uuid4().hex[:8]
                ts = now()
                c.execute("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          (tid, don['id'], sh['id'], sh['item'], qty, score, reason, 'Open', None, ts, ts))
                created.append({"id": tid, "shelter": sh['name'], "donor": don['donor'], "item": sh['item'], "quantity": qty, "score": score, "reason": reason})
                remaining_need -= qty
        c.commit()
    return created


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print("[WarmRoute] " + (fmt % args))

    def send_json(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        n = int(self.headers.get("Content-Length", "0"))
        if n > 100_000:
            raise ValueError("Request too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            return self.serve_file("index.html", "text/html; charset=utf-8")
        if path.startswith("/static/"):
            name = path.removeprefix("/static/")
            if name not in {"styles.css", "app.js"}:
                return self.send_json(404, {"error": "Not found"})
            return self.serve_file(name, "text/css; charset=utf-8" if name.endswith(".css") else "application/javascript; charset=utf-8")
        if path == "/api/health": return self.send_json(200, {"ok": True, "app": "WarmRoute"})
        if path == "/api/stats": return self.send_json(200, stats())
        if path == "/api/donations":
            with db() as c: rows = c.execute("SELECT * FROM donations ORDER BY created_at DESC").fetchall()
            return self.send_json(200, [rowdict(r) for r in rows])
        if path == "/api/shelters":
            with db() as c: rows = c.execute("SELECT * FROM shelters ORDER BY CASE urgency WHEN 'Critical' THEN 1 WHEN 'High' THEN 2 WHEN 'Medium' THEN 3 ELSE 4 END").fetchall()
            return self.send_json(200, [rowdict(r) for r in rows])
        if path == "/api/tasks":
            with db() as c:
                rows = c.execute("""SELECT t.*, d.donor, d.location AS pickup_location, s.name AS shelter,
                                   s.location AS shelter_location, s.urgency
                                   FROM tasks t JOIN donations d ON d.id=t.donation_id
                                   JOIN shelters s ON s.id=t.shelter_id
                                   ORDER BY CASE t.status WHEN 'Open' THEN 1 WHEN 'Claimed' THEN 2 WHEN 'Picked up' THEN 3 ELSE 4 END, t.score DESC""").fetchall()
            return self.send_json(200, [rowdict(r) for r in rows])
        return self.send_json(404, {"error": "Not found"})

    def serve_file(self, filename, content_type):
        p = ROOT / filename
        if not p.exists(): return self.send_json(404, {"error": "File missing"})
        body = p.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            data = self.body()
            if path == "/api/donations":
                donor, item, location = [str(data.get(k, "")).strip() for k in ("donor", "item", "location")]
                qty = int(data.get("quantity", 0))
                if not donor or not item or not location or qty < 1 or qty > 100000: return self.send_json(400, {"error": "Enter donor, item, location and a quantity above zero."})
                did = "d-" + uuid.uuid4().hex[:8]
                with db() as c: c.execute("INSERT INTO donations VALUES (?,?,?,?,?,?)", (did, donor, item, qty, location, now()))
                return self.send_json(201, {"id": did, "message": "Donation added."})
            if path == "/api/shelters":
                name, item, location = [str(data.get(k, "")).strip() for k in ("name", "item", "location")]
                qty = int(data.get("needed", 0)); urgency = str(data.get("urgency", "Medium"))
                if not name or not item or not location or qty < 1 or qty > 100000 or urgency not in {"Critical", "High", "Medium", "Low"}: return self.send_json(400, {"error": "Enter valid shelter details and need."})
                sid = "s-" + uuid.uuid4().hex[:8]
                with db() as c: c.execute("INSERT INTO shelters VALUES (?,?,?,?,?,?,?)", (sid, name, item, qty, location, urgency, now()))
                return self.send_json(201, {"id": sid, "message": "Shelter need added."})
            if path == "/api/matches":
                return self.send_json(200, {"created": generate_matches()})
            if path.startswith("/api/tasks/") and path.endswith("/claim"):
                tid = path.split("/")[3]
                volunteer = str(data.get("volunteer", "")).strip()
                if not volunteer: return self.send_json(400, {"error": "Enter the volunteer name."})
                with db() as c:
                    c.execute("BEGIN IMMEDIATE")
                    task = c.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
                    if not task: c.rollback(); return self.send_json(404, {"error": "Pickup task not found."})
                    if task['status'] != 'Open': c.rollback(); return self.send_json(409, {"error": "This task has already been claimed. Refresh the task list."})
                    upd = c.execute("UPDATE donations SET quantity=quantity-? WHERE id=? AND quantity>=?", (task['quantity'], task['donation_id'], task['quantity']))
                    if upd.rowcount != 1: c.rollback(); return self.send_json(409, {"error": "Not enough stock remains to claim this pickup."})
                    upd = c.execute("UPDATE tasks SET status='Claimed', volunteer=?, updated_at=? WHERE id=? AND status='Open'", (volunteer, now(), tid))
                    if upd.rowcount != 1: c.rollback(); return self.send_json(409, {"error": "Another volunteer claimed this task first."})
                    c.commit()
                return self.send_json(200, {"message": "Pickup successfully claimed.", "task_id": tid})
            if path.startswith("/api/tasks/") and path.endswith("/status"):
                tid = path.split("/")[3]; status = str(data.get("status", ""))
                allowed = {"Claimed": "Picked up", "Picked up": "Delivered"}
                with db() as c:
                    c.execute("BEGIN IMMEDIATE")
                    task = c.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
                    if not task: c.rollback(); return self.send_json(404, {"error": "Task not found."})
                    if allowed.get(task['status']) != status: c.rollback(); return self.send_json(409, {"error": "Invalid status change."})
                    c.execute("UPDATE tasks SET status=?, updated_at=? WHERE id=?", (status, now(), tid))
                    if status == "Delivered": c.execute("UPDATE shelters SET needed=MAX(0,needed-?) WHERE id=?", (task['quantity'], task['shelter_id']))
                    c.commit()
                return self.send_json(200, {"message": f"Task marked {status.lower()}."})
            return self.send_json(404, {"error": "Not found"})
        except (ValueError, TypeError, json.JSONDecodeError) as e:
            return self.send_json(400, {"error": str(e) or "Invalid request."})
        except Exception as e:
            print("[WarmRoute] ERROR", repr(e))
            return self.send_json(500, {"error": "Unexpected server error. Check the terminal for details."})


def main():
    init_db()
    server = ThreadingHTTPServer(("127.0.0.1", 8000), Handler)
    print("\nWarmRoute is running at http://127.0.0.1:8000")
    print("Press Ctrl+C in this terminal to stop.\n")
    try: server.serve_forever()
    except KeyboardInterrupt: print("\nStopping WarmRoute...")
    finally: server.server_close()

if __name__ == "__main__": main()
