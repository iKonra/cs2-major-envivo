"""Robot en vivo: lee 1xBet (rondas, mapas, cuotas) y bo3.gg (ronda por ronda con economía) del PGL Major
y lo publica en un canal de ntfy.sh que la página escucha. Corre en GitHub Actions o en cualquier PC.

  python relay.py                 # corre hasta MINUTES minutos
  python relay.py --once          # una lectura, la imprime y sale
  python relay.py --siempre       # 24/7 (VPS): cada 8 s si hay partidos en vivo o por empezar, cada 2 min si no
"""
import argparse, json, os, socket, sys, threading, time, urllib.error, urllib.request

socket.setdefaulttimeout(20)

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
XB = "https://" + os.environ.get("XBET_DOMAIN", "1xlite-05462.com") + "/service-api"
BO3 = "https://api.bo3.gg/api/v1"
CHAMP = 3119415                                   # CS 2. PGL Major Singapore en 1xBet
TOPIC = os.environ.get("NTFY_TOPIC", "cs2major-ad60f8d56c7696d8")
OUT = os.environ.get("OUT_FILE")                  # VPS: file nginx serves to the page (no message limits)
EVERY = 5 if OUT else 8                           # segundos entre lecturas
NTFY_EVERY = 60 if OUT else 20                    # ntfy.sh allows ~250 messages/day free: with OUT_FILE it is only a slow backup


def get(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def odds(e):
    g = {x.get("T"): x.get("C") for x in e.get("E", []) if x.get("G") == 1}
    return g.get(1), g.get(3)


def read_1xbet(out):
    live = get(f"{XB}/LiveFeed/Get1x2_VZip?sports=40&count=200&lng=es&mode=4&country=14&getEmpty=true").get("Value") or []
    for e in live:
        if not (e.get("LI") == CHAMP or "PGL Major" in (e.get("L") or "")) or not e.get("O1") or not e.get("O2"):
            continue
        sc = e.get("SC") or {}; fs = sc.get("FS") or {}; cur = sc.get("CP") or 1
        rd = {p.get("Key"): p.get("Value") or {} for p in sc.get("PS") or []}.get(cur, {})
        g1, g2 = odds(e)
        out["live"].append({"o1": e["O1"], "o2": e["O2"], "map": cur, "m1": fs.get("S1", 0), "m2": fs.get("S2", 0),
                            "r1": rd.get("S1", 0), "r2": rd.get("S2", 0), "g1": g1, "g2": g2})
    pre = get(f"{XB}/LineFeed/Get1x2_VZip?sports=40&champs={CHAMP}&count=50&lng=es&mode=4&country=14&getEmpty=true").get("Value") or []
    for e in pre:
        g1, g2 = odds(e)
        if e.get("O1") and e.get("O2") and g1 and g2:
            out["pre"].append({"o1": e["O1"], "o2": e["O2"], "g1": g1, "g2": g2, "s": e.get("S")})


def read_bo3(out):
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


def read():
    out = {"at": time.time(), "live": [], "pre": [], "eco": [], "error": None}
    for f in (read_1xbet, read_bo3):
        try:
            f(out)
        except Exception as ex:
            out["error"] = (out["error"] + " | " if out["error"] else "") + f"{f.__name__}: {type(ex).__name__}: {ex}"
    return out


def push(data):
    body = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
    if len(body) > 3900:                          # ntfy keeps messages up to 4 KB: trim round history first
        for it in data["eco"]:
            it["rounds"] = it.get("rounds", [])[-12:]
        body = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
    req = urllib.request.Request(f"https://ntfy.sh/{TOPIC}", data=body, method="POST", headers={"User-Agent": UA, "Title": "cs2"})
    urllib.request.urlopen(req, timeout=15).read()
    return len(body)


def write_file(data):
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"), ensure_ascii=False)
    os.replace(tmp, OUT)                          # atomic: the page never reads half a file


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
