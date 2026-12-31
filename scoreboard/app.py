import os, re, secrets, sqlite3, time, tomllib
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE = Path(__file__).parent
DB_PATH = os.getenv("DB_PATH", str(BASE / "scoreboard.db"))
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")
ONLINE_SEC = 15


def load(name):
    return tomllib.loads((BASE / name).read_text(encoding="utf-8"))


def cfg():
    return load("config.toml")


def answers():
    return load("answers.toml")


def db():
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def init():
    con = db()
    con.executescript("""
    CREATE TABLE IF NOT EXISTS users(code TEXT PRIMARY KEY, name TEXT, grp TEXT, last_seen REAL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS submissions(
        id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT, qid TEXT,
        answer TEXT, ts REAL, result TEXT);
    CREATE TABLE IF NOT EXISTS solves(code TEXT, qid TEXT, ts REAL, PRIMARY KEY(code, qid));
    CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, val TEXT);
    """)
    try:
        con.execute("ALTER TABLE users ADD COLUMN last_seen REAL DEFAULT 0")
    except sqlite3.OperationalError:
        pass
    con.commit()
    con.close()


def kv_get(con, k, d=None):
    r = con.execute("SELECT val FROM kv WHERE key=?", (k,)).fetchone()
    return r[0] if r else d


def kv_set(con, k, v):
    con.execute("INSERT INTO kv(key,val) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET val=excluded.val",
                (k, str(v)))


def norm(s):
    return re.sub(r"\s+", " ", str(s).strip().lower())


def evaluate(q, ans):
    t = q.get("type", "text")
    a = norm(ans)
    if t == "manual":
        return "pending"
    if t == "text":
        ok = a in [norm(x) for x in q["accept"]]
    elif t == "number":
        m = re.search(r"-?\d+(?:\.\d+)?", a.replace(",", ""))
        ok = bool(m) and float(m.group()) in [float(x) for x in q["accept"]]
    elif t == "all":
        ok = all(norm(k) in a for k in q["keywords"])
    elif t == "any":
        ok = any(norm(k) in a for k in q["keywords"])
    elif t == "regex":
        ok = re.search(q["pattern"], str(ans), re.I) is not None
    else:
        ok = False
    return "ok" if ok else "wrong"


def points_for(rank, c):
    n = 0
    for t in c.get("tiers", []):
        n += t["count"]
        if rank <= n:
            return t["points"]
    return c.get("default_points", 0.5)


def qorder(c):
    return list(c.get("questions", {}).keys())


# ---------- 게임 상태 ----------

def game(con):
    return {"phase": kv_get(con, "phase", "lobby"), "idx": int(kv_get(con, "idx", "-1")),
            "start": float(kv_get(con, "start", "0")), "end": float(kv_get(con, "end", "0"))}


def tick(con, c):
    g = game(con)
    if g["phase"] == "question" and time.time() >= g["end"] + c.get("grace_sec", 1.0):
        kv_set(con, "phase", "reveal")
        con.commit()
        g["phase"] = "reveal"
    return g


def begin_question(con, c, idx):
    order = qorder(c)
    q = c["questions"][order[idx]]
    start = time.time() + c.get("countdown_sec", 3)
    kv_set(con, "phase", "question")
    kv_set(con, "idx", idx)
    kv_set(con, "start", start)
    kv_set(con, "end", start + q.get("time", c.get("default_time", 120)))


# ---------- 점수 계산 ----------

def compute(c, con):
    users = {r["code"]: dict(r) for r in con.execute("SELECT code,name,grp FROM users")}
    parts = c.get("parts", {})
    qcfg = c.get("questions", {})
    rows = con.execute("SELECT code,qid,ts FROM solves ORDER BY ts, rowid").fetchall()
    people = {k: {"code": k, "name": u["name"], "group": u["grp"], "score": 0.0, "solved": 0}
              for k, u in users.items()}
    groups = {}
    for u in users.values():
        g = groups.setdefault(u["grp"], {"members": 0, "total": 0.0, "solved": 0,
                                         "parts": {p: 0.0 for p in parts}, "byq": {}})
        g["members"] += 1
    rank, pts, solvers = {}, {}, {}
    for r in rows:
        code, qid = r["code"], r["qid"]
        if code not in users:
            continue
        rank[qid] = rank.get(qid, 0) + 1
        q = qcfg.get(qid, {})
        p = points_for(rank[qid], c) * q.get("weight", 1.0)
        pts[(code, qid)] = p
        u = users[code]
        solvers.setdefault(qid, []).append(
            {"name": u["name"], "group": u["grp"], "points": p, "rank": rank[qid]})
        g = groups[u["grp"]]
        g["total"] += p
        g["solved"] += 1
        g["byq"][qid] = g["byq"].get(qid, 0) + p
        if q.get("part") in g["parts"]:
            g["parts"][q["part"]] += p
        people[code]["score"] += p
        people[code]["solved"] += 1
    ranked = sorted(people.values(), key=lambda x: (-x["score"], x["name"]))
    prev = None
    for i, p in enumerate(ranked):
        p["rank"] = prev["rank"] if prev and p["score"] == prev["score"] else i + 1
        p["score"] = round(p["score"], 2)
        prev = p
    for g in groups.values():
        g["avg"] = round(g["total"] / g["members"], 2) if g["members"] else 0
        g["total"] = round(g["total"], 2)
        g["parts"] = {k: round(v, 2) for k, v in g["parts"].items()}
        g["byq"] = {k: round(v, 2) for k, v in g["byq"].items()}
    return {"users": users, "people": people, "ranked": ranked, "groups": groups,
            "pts": pts, "solvers": solvers, "counts": rank}


def base_state(con, c, g, comp):
    order = qorder(c)
    gl = c.get("groups", {})
    qid = order[g["idx"]] if g["phase"] in ("question", "reveal") and 0 <= g["idx"] < len(order) else None
    groups = []
    for k, v in sorted(comp["groups"].items()):
        groups.append({"group": k, "label": gl.get(k, {}).get("label", k),
                       "color": gl.get(k, {}).get("color", "#aaaaaa"), "members": v["members"],
                       "total": v["total"], "avg": v["avg"], "parts": v["parts"],
                       "gained": v["byq"].get(qid, 0) if qid else 0})
    joined = con.execute("SELECT COUNT(*) FROM users WHERE last_seen>?",
                         (time.time() - ONLINE_SEC,)).fetchone()[0]
    res = {"now": time.time(), "title": c.get("title", "Quiz"), "phase": g["phase"], "idx": g["idx"],
           "total": len(order), "parts": c.get("parts", {}), "groups": groups, "joined": joined,
           "qid": qid}
    if qid:
        q = c["questions"][qid]
        res.update(qnum=g["idx"] + 1, start=g["start"], end=g["end"],
                   time=q.get("time", c.get("default_time", 120)),
                   q={"text": q.get("text", ""), "format": q.get("format", "")})
    return res, qid


# ---------- 앱 ----------

app = FastAPI()
init()
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")


class Login(BaseModel):
    name: str
    group: str


class Submit(BaseModel):
    code: str
    qid: str
    answer: str


@app.get("/api/groups")
def groups_list():
    return [{"group": k, "label": v.get("label", k), "color": v.get("color", "#aaaaaa")}
            for k, v in cfg().get("groups", {}).items()]


@app.post("/api/login")
def login(l: Login):
    name, grp = l.name.strip()[:20], l.group.strip()
    if grp not in cfg().get("groups", {}):
        raise HTTPException(400, "팀을 선택하세요.")
    if not name:
        raise HTTPException(400, "이름을 입력하세요.")
    con = db()
    try:
        code = secrets.token_hex(4)
        con.execute("INSERT INTO users(code,name,grp,last_seen) VALUES(?,?,?,?)",
                    (code, name, grp, time.time()))
        con.commit()
        return {"code": code, "name": name, "group": grp}
    finally:
        con.close()


@app.get("/api/state")
def state(code: str = ""):
    c = cfg()
    con = db()
    try:
        u = con.execute("SELECT * FROM users WHERE code=?", (code.strip(),)).fetchone()
        if not u:
            raise HTTPException(403, "등록되지 않은 코드입니다.")
        con.execute("UPDATE users SET last_seen=? WHERE code=?", (time.time(), u["code"]))
        g = tick(con, c)
        con.commit()
        comp = compute(c, con)
        res, qid = base_state(con, c, g, comp)
        me = comp["people"][u["code"]]
        sub = {"status": "none", "points": 0}
        if qid:
            if (u["code"], qid) in comp["pts"]:
                sub = {"status": "solved", "points": round(comp["pts"][(u["code"], qid)], 2)}
            elif con.execute("SELECT 1 FROM submissions WHERE code=? AND qid=? AND result='pending'",
                             (u["code"], qid)).fetchone():
                sub = {"status": "pending", "points": 0}
        res["me"] = {"name": u["name"], "group": u["grp"], "score": me["score"], "rank": me["rank"],
                     "nplayers": len(comp["people"]), "this_q": sub}
        if res["phase"] == "question" and res["now"] < res["start"]:
            res.pop("q", None)
        if res["phase"] == "reveal":
            res["reveal"] = {"show": answers().get(qid, {}).get("show", ""),
                             "first": comp["solvers"].get(qid, [])[:3]}
        if res["phase"] == "final":
            res["podium"] = comp["ranked"][:3]
        return res
    finally:
        con.close()


@app.post("/api/submit")
def submit(s: Submit):
    c, ans = cfg(), answers()
    code, qid = s.code.strip(), s.qid.strip().upper()
    if qid not in ans:
        raise HTTPException(404, "없는 문항입니다.")
    if not s.answer.strip():
        raise HTTPException(400, "답안이 비어 있습니다.")
    con = db()
    try:
        if not con.execute("SELECT 1 FROM users WHERE code=?", (code,)).fetchone():
            raise HTTPException(403, "등록되지 않은 코드입니다.")
        g = tick(con, c)
        order = qorder(c)
        if g["phase"] != "question" or order[g["idx"]] != qid:
            raise HTTPException(409, "시간이 종료되었거나 진행 중인 문항이 아닙니다.")
        now = time.time()
        if now < g["start"]:
            raise HTTPException(409, "아직 시작 전입니다.")
        if con.execute("SELECT 1 FROM solves WHERE code=? AND qid=?", (code, qid)).fetchone():
            return {"status": "already", "message": "이미 정답 처리된 문항입니다."}
        if con.execute("SELECT 1 FROM submissions WHERE code=? AND qid=? AND result='pending'",
                       (code, qid)).fetchone():
            return {"status": "pending", "message": "채점 대기 중입니다."}
        last = con.execute("SELECT MAX(ts) FROM submissions WHERE code=? AND qid=?",
                           (code, qid)).fetchone()[0]
        if last and now - last < c.get("cooldown_sec", 2):
            raise HTTPException(429, "잠시 후 다시 제출하세요.")
        mx = c.get("max_attempts", 0)
        if mx and con.execute("SELECT COUNT(*) FROM submissions WHERE code=? AND qid=?",
                              (code, qid)).fetchone()[0] >= mx:
            raise HTTPException(403, "제출 횟수를 모두 사용했습니다.")
        result = evaluate(ans[qid], s.answer)
        con.execute("INSERT INTO submissions(code,qid,answer,ts,result) VALUES(?,?,?,?,?)",
                    (code, qid, s.answer, now, result))
        points = 0
        if result == "ok":
            con.execute("INSERT OR IGNORE INTO solves(code,qid,ts) VALUES(?,?,?)", (code, qid, now))
            con.commit()
            points = round(compute(c, con)["pts"].get((code, qid), 0), 2)
        con.commit()
    finally:
        con.close()
    msg = {"ok": "정답입니다!", "wrong": "오답입니다. 다시 시도해 보세요.",
           "pending": "제출 완료. 채점을 기다리세요."}
    return {"status": result, "message": msg[result], "points": points}


# ---------- 강사 ----------

def need_admin(token):
    if not ADMIN_TOKEN or token != ADMIN_TOKEN:
        raise HTTPException(401, "관리자 토큰이 필요합니다.")


@app.get("/api/host/state")
def host_state(x_admin_token: str = Header("")):
    need_admin(x_admin_token)
    c = cfg()
    con = db()
    try:
        g = tick(con, c)
        comp = compute(c, con)
        res, qid = base_state(con, c, g, comp)
        online = con.execute("SELECT name,grp FROM users WHERE last_seen>? ORDER BY name",
                             (time.time() - ONLINE_SEC,)).fetchall()
        res["online"] = [{"name": r["name"], "group": r["grp"]} for r in online]
        res["registered"] = len(comp["users"])
        res["ranked"] = comp["ranked"][:5]
        res["podium"] = comp["ranked"][:3]
        pend = con.execute(
            "SELECT s.id, u.name, u.grp, s.qid, s.answer FROM submissions s "
            "JOIN users u ON u.code=s.code WHERE s.result='pending' ORDER BY s.ts").fetchall()
        res["pending"] = [dict(r) for r in pend]
        if qid:
            res["attempts"] = con.execute("SELECT COUNT(DISTINCT code) FROM submissions WHERE qid=?",
                                          (qid,)).fetchone()[0]
            res["solved_count"] = comp["counts"].get(qid, 0)
            res["solvers"] = comp["solvers"].get(qid, [])[:5]
            res["show"] = answers().get(qid, {}).get("show", "")
        return res
    finally:
        con.close()


class Action(BaseModel):
    action: str
    id: Optional[int] = None
    approve: Optional[bool] = None
    seconds: Optional[int] = None


@app.post("/api/host/action")
def host_action(a: Action, x_admin_token: str = Header("")):
    need_admin(x_admin_token)
    c = cfg()
    con = db()
    try:
        g = tick(con, c)
        n = len(qorder(c))
        if a.action == "start":
            if g["phase"] != "lobby":
                raise HTTPException(409, "이미 시작되었습니다.")
            begin_question(con, c, 0)
        elif a.action == "next":
            if g["phase"] == "question":
                kv_set(con, "phase", "reveal")
            elif g["phase"] == "reveal":
                if g["idx"] + 1 >= n:
                    kv_set(con, "phase", "final")
                else:
                    begin_question(con, c, g["idx"] + 1)
            else:
                raise HTTPException(409, "넘어갈 수 없는 상태입니다.")
        elif a.action == "extend":
            if g["phase"] != "question":
                raise HTTPException(409, "진행 중인 문항이 없습니다.")
            kv_set(con, "end", g["end"] + (a.seconds or 30))
        elif a.action == "decide":
            r = con.execute("SELECT * FROM submissions WHERE id=? AND result='pending'", (a.id,)).fetchone()
            if not r:
                raise HTTPException(404, "대기 중인 제출이 없습니다.")
            con.execute("UPDATE submissions SET result=? WHERE id=?", ("ok" if a.approve else "wrong", a.id))
            if a.approve:
                con.execute("INSERT OR IGNORE INTO solves(code,qid,ts) VALUES(?,?,?)",
                            (r["code"], r["qid"], r["ts"]))
        elif a.action == "reset":
            con.execute("DELETE FROM submissions")
            con.execute("DELETE FROM solves")
            con.execute("DELETE FROM kv")
        else:
            raise HTTPException(400, "알 수 없는 동작입니다.")
        con.commit()
    finally:
        con.close()
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(BASE / "static" / "play.html")


@app.get("/host")
def host_page():
    return FileResponse(BASE / "static" / "host.html")