"""Robot en vivo: lee 1xBet (rondas, mapas, cuotas, plata y jugadores vivos) y bo3.gg (economía) del PGL Major
y lo publica en un canal de ntfy.sh que la página escucha. Corre en GitHub Actions o en cualquier PC.

  python relay.py                 # corre hasta MINUTES minutos
  python relay.py --once          # una lectura, la imprime y sale
  python relay.py --siempre       # 24/7 (VPS): cada 8 s si hay partidos en vivo o por empezar, cada 2 min si no
"""
import argparse, json, os, socket, sqlite3, sys, threading, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor

socket.setdefaulttimeout(20)

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
XB = "https://" + os.environ.get("XBET_DOMAIN", "1xlite-05462.com") + "/service-api"
BO3 = "https://api.bo3.gg/api/v1"
CHAMP = 3119415                                   # CS 2. PGL Major Singapore en 1xBet
TOPIC = os.environ.get("NTFY_TOPIC", "cs2major-ad60f8d56c7696d8")
OUT = os.environ.get("OUT_FILE")                  # VPS: file nginx serves to the page (no message limits)
EVERY = 5 if OUT else 8                           # segundos entre lecturas
NTFY_EVERY = 60 if OUT else 20                    # ntfy.sh allows ~250 messages/day free: with OUT_FILE it is only a slow backup
DB = os.environ.get("DB_FILE")                    # VPS: history of every reading (sqlite) to measure the model later

# CS2 prices (USD in game) to estimate what each team is carrying from the weapon in hand + armor + kit
PRICE = {"awp": 4750, "aug": 3300, "sg556": 3000, "m4a1": 3100, "m4a1_silencer": 2900, "m4a1_silencer_off": 2900, "ak47": 2700,
         "famas": 2050, "galilar": 1800, "ssg08": 1700, "g3sg1": 5000, "scar20": 5000, "p90": 2350, "mp7": 1500, "mp5sd": 1500,
         "ump45": 1200, "mp9": 1250, "mac10": 1050, "bizon": 1400, "xm1014": 2000, "mag7": 1300, "nova": 1050, "sawedoff": 1100,
         "m249": 5200, "negev": 1700, "deagle": 700, "revolver": 600, "fiveseven": 500, "tec9": 500, "cz75a": 500, "p250": 300,
         "elite": 300, "glock": 0, "hkp2000": 0, "usp_silencer": 0, "usp_silencer_off": 0, "knife": 0, "taser": 200}
SEQ = {}                                          # (o1, o2, map number) -> {"seq": "ABA..", "full": True if seen from 0-0, "ct1": team1 started CT}


def get(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def odds(e):
    g = {x.get("T"): x.get("C") for x in e.get("E", []) if x.get("G") == 1}
    return g.get(1), g.get(3)


def team_state(st):
    """One team's live state from 1xBet 'StatN': side (1 = CT, 2 = T), players alive, total HP, money, estimated equipment."""
    lp = st.get("LP") or []
    eq = sum(PRICE.get((p.get("WP") or "").lower(), 0) + (1000 if p.get("HM") else 650 if p.get("KV") else 0) + (400 if p.get("DK") else 0)
             for p in lp if p.get("Al"))
    return {"side": st.get("R"), "al": sum(1 for p in lp if p.get("Al")), "hp": sum(p.get("HP") or 0 for p in lp if p.get("Al")),
            "mo": int(sum(p.get("M") or 0 for p in lp)), "eq": eq, "sc": st.get("SC")}


def live_state(e):
    """Round-level state of a live 1xBet event: map name, round, bomb, both teams' state and the previous maps."""
    sts = {kv.get("Key"): kv.get("Value") for kv in (e.get("SC") or {}).get("S") or []}
    try:
        t1, t2 = team_state(json.loads(sts["Stat1"])), team_state(json.loads(sts["Stat2"]))
    except Exception:
        return None
    x = {"t1": t1, "t2": t2}
    try:
        d = get(f"{XB}/LiveFeed/GetGameZip?id={e['I']}&lng=es&isSubGames=true&GroupEvents=true&countevents=1&grMode=4&partner=1&marketType=1")
        cs = next((json.loads(kv["Value"]) for kv in ((d.get("Value") or {}).get("SC") or {}).get("S") or [] if kv.get("Key") == "CSStat"), None)
    except Exception:
        cs = None
    if cs:
        x.update({"mapn": cs.get("M"), "rd": cs.get("R"), "rs": cs.get("RS"), "bomb": bool(cs.get("B")), "t": cs.get("T"), "bt": cs.get("BT"),
                  "pm": [[p.get("N"), p.get("Sc1"), p.get("Sc2"), p.get("fR1")] for p in cs.get("PM") or []]})
    return x


def track(item):
    """Builds the round-by-round sequence of the current map from successive scores (A = team 1 won the round)."""
    k = (item["o1"], item["o2"], item["map"]); r1, r2 = item["r1"] or 0, item["r2"] or 0
    t = SEQ.get(k)
    if t is None or r1 + r2 < len(t["seq"]):
        t = SEQ[k] = {"seq": "", "full": r1 + r2 == 0, "base": r1 + r2, "last": (r1, r2), "ct1": None}
    x = item.get("x") or {}
    if t["ct1"] is None and r1 + r2 == 0 and (x.get("t1") or {}).get("side") in (1, 2):
        t["ct1"] = x["t1"]["side"] == 1
    l1, l2 = t["last"]
    if (r1, r2) != (l1, l2):
        if r1 - l1 + r2 - l2 == 1 and r1 >= l1 and r2 >= l2:
            t["seq"] += "A" if r1 > l1 else "B"
        else:                                     # missed rounds (robot restarted): the sequence is no longer exact
            t["full"] = False; t["seq"] += "?" * max(0, r1 + r2 - l1 - l2)
        t["last"] = (r1, r2)
    item["seq"] = t["seq"] if t["full"] else None
    item["ct1"] = t["ct1"]


CACHE = {}                                        # slow-changing sources are read less often: {name: (time, value)}


def cached(name, secs, fn):
    t, v = CACHE.get(name, (0, None))
    if time.time() - t > secs or v is None:
        v = fn(); CACHE[name] = (time.time(), v)
    return v


def read_1xbet(out):
    live = get(f"{XB}/LiveFeed/Get1x2_VZip?sports=40&champs={CHAMP}&count=20&lng=es&mode=4&country=14&getEmpty=true").get("Value") or []
    if not live:                                  # nothing under the Major's id (e.g. playoffs listed under another id): look at all esports
        live = get(f"{XB}/LiveFeed/Get1x2_VZip?sports=40&count=200&lng=es&mode=4&country=14&getEmpty=true").get("Value") or []
    evs = [e for e in live if (e.get("LI") == CHAMP or "PGL Major" in (e.get("L") or "")) and e.get("O1") and e.get("O2")]
    with ThreadPoolExecutor(max_workers=4) as ex:       # one extra request per live match (round state): in parallel
        states = list(ex.map(live_state, evs))
    for e, x in zip(evs, states):
        sc = e.get("SC") or {}; fs = sc.get("FS") or {}; cur = sc.get("CP") or 1
        rd = {p.get("Key"): p.get("Value") or {} for p in sc.get("PS") or []}.get(cur, {})
        g1, g2 = odds(e)
        item = {"o1": e["O1"], "o2": e["O2"], "map": cur, "m1": fs.get("S1", 0), "m2": fs.get("S2", 0),
                "r1": rd.get("S1", 0), "r2": rd.get("S2", 0), "g1": g1, "g2": g2}
        if x: item["x"] = x
        track(item)
        out["live"].append(item)
    pre = cached("pre", 60, lambda: get(f"{XB}/LineFeed/Get1x2_VZip?sports=40&champs={CHAMP}&count=50&lng=es&mode=4&country=14&getEmpty=true").get("Value") or [])
    for e in pre:
        g1, g2 = odds(e)
        if e.get("O1") and e.get("O2") and g1 and g2:
            out["pre"].append({"o1": e["O1"], "o2": e["O2"], "g1": g1, "g2": g2, "s": e.get("S")})


def read_bo3(out):
    out["eco"].extend(cached("bo3", 30, lambda: read_bo3_now({"eco": []})["eco"]))
    try:
        out["sched"] = cached("sched", 300, read_sched)
    except Exception:
        pass


def read_sched():
    """Start times of the next tier-S matches from bo3.gg (it follows delays; 1xBet sometimes drops a delayed match)."""
    ms = get(f"{BO3}/matches?page%5Blimit%5D=12&filter%5Bmatches.status%5D%5Bin%5D=upcoming&filter%5Bmatches.tier%5D%5Bin%5D=s&with=teams&sort=start_date").get("results") or []
    out = []
    for m in ms:
        t1 = ((m.get("team1") or {}).get("name")) or ""; t2 = ((m.get("team2") or {}).get("name")) or ""
        if t1 and t2 and m.get("start_date"):
            out.append({"t1": t1, "t2": t2, "s": m["start_date"]})
    return out


def read_bo3_now(out):
    """Current tier-S matches: map name, and for the map being played every round with winner, side and economy."""
    ms = get(f"{BO3}/matches?page%5Blimit%5D=20&filter%5Bmatches.status%5D%5Bin%5D=current&filter%5Bmatches.tier%5D%5Bin%5D=s&with=teams").get("results") or []
    for m in ms:
        t1 = ((m.get("team1") or {}).get("name")) or ""; t2 = ((m.get("team2") or {}).get("name")) or ""
        if not t1 or not t2: continue
        gs = get(f"{BO3}/games?filter%5Bgames.match_id%5D%5Beq%5D={m['id']}")
        gs = gs.get("results", gs) if isinstance(gs, dict) else gs
        gs = sorted(gs, key=lambda g: g.get("number") or 0)
        cur = next((g for g in gs if g.get("status") not in ("finished", "canceled")), gs[-1] if gs else None)
        item = {"t1": t1, "t2": t2, "maps": [((g.get("map_name") or "").replace("de_", "").capitalize(), g.get("status")) for g in gs]}
        if cur:
            rr = get(f"{BO3}/games/{cur['id']}/rounds").get("game_rounds") or []
            item["map"] = (cur.get("map_name") or "").replace("de_", "").capitalize()
            item["rounds"] = []
            for rd in sorted(rr, key=lambda x: x["round_number"]):
                tc = {c["clan_name"]: c for c in rd.get("game_round_team_clans") or []}
                item["rounds"].append({"n": rd["round_number"], "w": rd.get("winner_clan_name"),
                                       "e": {k: [v.get("team_side"), v.get("equipment_value"), v.get("economy_level"), v.get("money_save"), v.get("loss_bonus_streak")] for k, v in tc.items()}})
            item["rounds"] = item["rounds"][-30:]
        out["eco"].append(item)
    return out


def read():
    out = {"at": time.time(), "live": [], "pre": [], "eco": [], "sched": [], "error": None}

    def run(f):
        try:
            f(out); return None
        except Exception as ex:
            return f"{f.__name__}: {type(ex).__name__}: {ex}"
    with ThreadPoolExecutor(max_workers=2) as ex:     # 1xBet and bo3.gg at the same time
        errs = [e for e in ex.map(run, (read_1xbet, read_bo3)) if e]
    out["error"] = " | ".join(errs) or None
    return out


def push(data):
    body = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
    if len(body) > 3900:                          # ntfy keeps messages up to 4 KB: trim round history, then the live detail
        data = json.loads(body)
        for it in data["eco"]:
            it["rounds"] = it.get("rounds", [])[-12:]
        body = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
        if len(body) > 3900:
            for it in data["live"]: it.pop("x", None)
            data["pre"] = sorted(data["pre"], key=lambda p: p.get("s") or 0)[:10]
            body = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
    req = urllib.request.Request(f"https://ntfy.sh/{TOPIC}", data=body, method="POST", headers={"User-Agent": UA, "Title": "cs2"})
    urllib.request.urlopen(req, timeout=15).read()
    return len(body)


def write_file(data):
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"), ensure_ascii=False)
    os.replace(tmp, OUT)                          # atomic: the page never reads half a file


class History:
    """Every reading in sqlite (live rows when anything changed, prematch odds when they move) for backtests."""
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=10)
        self.db.executescript("""
            create table if not exists live(ts real, o1 text, o2 text, map int, m1 int, m2 int, r1 int, r2 int, g1 real, g2 real, seq text, x text);
            create table if not exists pre(ts real, o1 text, o2 text, g1 real, g2 real, start real);
            create table if not exists eco(ts real, t1 text, t2 text, data text);
            create index if not exists live_m on live(o1, o2, ts);""")
        self.last = {}

    def save(self, d):
        rows = 0
        for it in d["live"]:
            k = ("L", it["o1"], it["o2"]); v = json.dumps(it, sort_keys=True)
            if self.last.get(k) != v:
                self.last[k] = v; rows += 1
                self.db.execute("insert into live values (?,?,?,?,?,?,?,?,?,?,?,?)", (d["at"], it["o1"], it["o2"], it["map"], it["m1"], it["m2"], it["r1"], it["r2"],
                                it["g1"], it["g2"], it.get("seq"), json.dumps(it.get("x"), separators=(",", ":"))))
        for it in d["pre"]:
            k = ("P", it["o1"], it["o2"]); v = (it["g1"], it["g2"])
            if self.last.get(k) != v:
                self.last[k] = v; rows += 1
                self.db.execute("insert into pre values (?,?,?,?,?,?)", (d["at"], it["o1"], it["o2"], it["g1"], it["g2"], it.get("s")))
        for it in d["eco"]:
            k = ("E", it["t1"], it["t2"]); v = json.dumps(it, sort_keys=True)
            if self.last.get(k) != v and it.get("rounds"):
                self.last[k] = v; rows += 1
                self.db.execute("insert into eco values (?,?,?,?)", (d["at"], it["t1"], it["t2"], json.dumps(it, separators=(",", ":"))))
        if rows: self.db.commit()


def active(d, now):
    """Live Major match, a tier-S game on bo3.gg, or a Major match starting within 40 min / started under 4 h ago."""
    if d["live"] or d["eco"]: return True
    return any(p.get("s") and -40 * 60 < now - p["s"] < 4 * 3600 for p in d["pre"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true"); ap.add_argument("--siempre", action="store_true")
    ap.add_argument("--minutes", type=float, default=float(os.environ.get("MINUTES", 345)))
    a = ap.parse_args(); sys.stdout.reconfigure(encoding="utf-8")
    if a.once:
        print(json.dumps(read(), ensure_ascii=False)[:3000]); sys.exit()
    end = float("inf") if a.siempre else time.time() + a.minutes * 60
    last, last_push, was, ntfy_pause = None, 0, None, 0
    hist = History(DB) if DB else None
    alive = [time.time()]                          # watchdog: if a loop hangs (stuck connection) or pushes keep failing, restart

    def watchdog():
        while True:
            time.sleep(15)
            if time.time() - alive[0] > (150 if was else 420):   # live loops every 8 s, idle every 2 min
                print(time.strftime("%Y-%m-%d %H:%M:%S"), "TRABADO hace", int(time.time() - alive[0]), "s: reinicio", flush=True)
                os._exit(1)                        # systemd (Restart=always) or the .bat loop starts it again
    threading.Thread(target=watchdog, daemon=True).start()
    print(f"robot en vivo -> https://ntfy.sh/{TOPIC} ({'24/7' if a.siempre else f'{a.minutes:.0f} min'})", flush=True)
    while time.time() < end:
        t0 = time.time()
        d = read(); on = active(d, t0)
        if on != was: print(time.strftime("%Y-%m-%d %H:%M:%S"), "MODO", f"EN VIVO (cada {EVERY} s)" if on else "ESPERA (cada 2 min)", flush=True); was = on
        key = json.dumps({k: d[k] for k in ("live", "pre", "eco")}, sort_keys=True)
        if hist:
            try:
                hist.save(d)
            except Exception as ex:
                print(time.strftime("%Y-%m-%d %H:%M:%S"), "error guardando historial", ex, flush=True)
        if OUT:
            try:
                write_file(d); alive[0] = time.time()
            except Exception as ex:
                print(time.strftime("%Y-%m-%d %H:%M:%S"), "error escribiendo", OUT, ex, flush=True)
        beat = max(NTFY_EVERY, 20) if on else 600       # ntfy heartbeat
        due = (key != last and t0 - last_push >= NTFY_EVERY) or t0 - last_push > beat
        if due and t0 >= ntfy_pause:
            try:
                n = push(d); last, last_push = key, time.time()
                if not OUT: alive[0] = last_push
                print(time.strftime("%Y-%m-%d %H:%M:%S"), f'push {n}B live={len(d["live"])} eco={len(d["eco"])} err={d["error"]}', flush=True)
            except urllib.error.HTTPError as ex:
                if ex.code == 429:                 # daily quota used up: stop asking for a while (hammering extends the block)
                    ntfy_pause = time.time() + 1800
                    if not OUT: alive[0] = time.time()
                print(time.strftime("%Y-%m-%d %H:%M:%S"), "ntfy HTTP", ex.code, "- pausa 30 min" if ex.code == 429 else "", flush=True)
            except Exception as ex:
                print(time.strftime("%Y-%m-%d %H:%M:%S"), "push error", ex, flush=True)
        elif not OUT and (key == last or t0 < ntfy_pause):
            alive[0] = time.time()                 # nothing new to send (or pausing on purpose) is fine
        time.sleep(max(1, (EVERY if on else 120) - (time.time() - t0)))
