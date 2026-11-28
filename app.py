import hashlib, json, os, random, sqlite3, time
from datetime import datetime, timedelta
from cryptography.fernet import Fernet
from flask import Flask, jsonify, render_template

DB, KEY_FILE, DIFFICULTY = "iot.db", "secret.key", 3   # hash must start with "000"
app = Flask(__name__)

# ---------- encryption key (AES-128 via Fernet) ----------
if not os.path.exists(KEY_FILE):
    with open(KEY_FILE, "wb") as f:
        f.write(Fernet.generate_key())
fernet = Fernet(open(KEY_FILE, "rb").read())

def db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c

def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()

# ---------- blockchain ----------
def block_hash(idx, ts, enc, prev, nonce):
    return sha(f"{idx}|{ts}|{enc}|{prev}|{nonce}")

def mine(conn, reading: dict):
    """Encrypt one SQL row, then mine it into a new block (Proof of Work)."""
    last = conn.execute("SELECT * FROM blocks ORDER BY idx DESC LIMIT 1").fetchone()
    idx = last["idx"] + 1 if last else 0
    prev = last["hash"] if last else "0" * 64
    enc = fernet.encrypt(json.dumps(reading, sort_keys=True).encode()).decode()
    ts, nonce = round(time.time(), 3), 0
    while not (h := block_hash(idx, ts, enc, prev, nonce)).startswith("0" * DIFFICULTY):
        nonce += 1
    conn.execute("INSERT INTO blocks VALUES (?,?,?,?,?,?,?)",
                 (idx, ts, reading["id"], enc, prev, nonce, h))

def add_reading(conn, sensor, temp, when):
    cur = conn.execute("INSERT INTO readings(sensor,temperature,measured_at) VALUES (?,?,?)",
                       (sensor, temp, when))
    row = conn.execute("SELECT * FROM readings WHERE id=?", (cur.lastrowid,)).fetchone()
    mine(conn, dict(row))

def init_db(reset=False, seed=True):
    conn = db()
    if reset:
        conn.executescript("DROP TABLE IF EXISTS readings; DROP TABLE IF EXISTS blocks;")
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS readings(id INTEGER PRIMARY KEY AUTOINCREMENT,
        sensor TEXT, temperature REAL, measured_at TEXT);
    CREATE TABLE IF NOT EXISTS blocks(idx INTEGER PRIMARY KEY, ts REAL, reading_id INTEGER,
        encrypted TEXT, prev_hash TEXT, nonce INTEGER, hash TEXT);""")
    if seed and not conn.execute("SELECT 1 FROM readings").fetchone():
        t0 = datetime.now() - timedelta(minutes=30)
        for i in range(6):
            add_reading(conn, "ESP32-01", round(random.uniform(20, 26), 1),
                        (t0 + timedelta(minutes=5 * i)).strftime("%Y-%m-%d %H:%M:%S"))
    conn.commit(); conn.close()

# ---------- routes ----------
@app.route("/")
def index():
    return render_template("index.html", difficulty=DIFFICULTY)

@app.get("/api/sql")
def api_sql():
    with db() as c:
        return jsonify([dict(r) for r in c.execute("SELECT * FROM readings ORDER BY id")])

@app.get("/api/blockchain")
def api_chain():
    with db() as c:
        return jsonify([dict(r) for r in c.execute("SELECT * FROM blocks ORDER BY idx")])

@app.post("/api/reading")
def api_new():
    with db() as c:
        add_reading(c, "ESP32-01", round(random.uniform(20, 28), 1),
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    return jsonify(ok=True)

@app.post("/api/hack/sql/<int:rid>")
def hack_sql(rid):
    with db() as c:
        c.execute("UPDATE readings SET temperature = temperature + 15 WHERE id=?", (rid,))
    return jsonify(ok=True)

@app.post("/api/hack/block/<int:idx>")
def hack_block(idx):
    with db() as c:
        c.execute("UPDATE blocks SET encrypted = encrypted || 'x' WHERE idx=?", (idx,))
    return jsonify(ok=True)

@app.post("/api/reset")
def reset():
    init_db(reset=True)
    return jsonify(ok=True)

@app.get("/api/verify")
def verify():
    """Check every block: PoW, hash link, and decrypted data vs. current SQL row."""
    out, prev = [], "0" * 64
    with db() as c:
        sql = {r["id"]: dict(r) for r in c.execute("SELECT * FROM readings")}
        for b in c.execute("SELECT * FROM blocks ORDER BY idx"):
            status, detail = "valid", "Hash, link and data all match"
            if b["prev_hash"] != prev:
                status, detail = "broken", "Link to previous block is broken"
            elif block_hash(b["idx"], b["ts"], b["encrypted"], b["prev_hash"], b["nonce"]) != b["hash"] \
                    or not b["hash"].startswith("0" * DIFFICULTY):
                status, detail = "broken", "Block content was modified (hash mismatch)"
            else:
                try:
                    original = json.loads(fernet.decrypt(b["encrypted"].encode()))
                    if sql.get(b["reading_id"]) != original:
                        status = "tampered"
                        detail = (f"SQL says {sql.get(b['reading_id'], {}).get('temperature')} °C, "
                                  f"blockchain proves {original['temperature']} °C")
                except Exception:
                    status, detail = "broken", "Cannot decrypt block"
            prev = b["hash"]
            out.append(dict(idx=b["idx"], status=status, detail=detail))
    return jsonify(out)

if __name__ == "__main__":
    init_db()
    app.run(debug=True)
