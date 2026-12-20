#!/usr/bin/env python3
"""Pulls NBA box scores (NBA.com public CDN), injuries (ESPN) and, optionally,
prop lines (The Odds API) and writes compact JSON files the app reads.

Runs on GitHub Actions. Standard library only.
Env:
  ODDS_API_KEY   optional, enables book/DFS lines
  ODDS_MARKETS   optional, comma list of Odds API player markets
  FETCH_ODDS     "1" to fetch lines this run (the workflow sets it on the evening run)
"""
import json, os, re, sys, time, unicodedata, urllib.request, urllib.error
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DATA = os.path.join(ROOT, "data")
CACHE = os.path.join(DATA, "cache", "boxscores.json")
ET = ZoneInfo("America/New_York")
UA = {"User-Agent": "Mozilla/5.0 (prop-finder data job)", "Accept": "application/json",
      "Referer": "https://www.nba.com/", "Origin": "https://www.nba.com"}
SCHEDULE_URL = "https://cdn.nba.com/static/json/staticData/scheduleLeagueV2.json"
BOX_URL = "https://cdn.nba.com/static/json/liveData/boxscore/boxscore_{}.json"
INJ_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries"
ODDS = "https://api.the-odds-api.com/v4/sports/basketball_nba"
STATS = ["pts", "reb", "ast", "3pm", "stl", "blk", "to"]   # order inside each game row after min


def get(url, tries=3, timeout=30):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                raise
            time.sleep(2 * (i + 1))
        except Exception:
            time.sleep(2 * (i + 1))
    raise RuntimeError("failed: " + url)


def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def dump(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, separators=(",", ":"))
    os.replace(tmp, path)


def norm(name):
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z ]", "", s.replace("-", " "))
    s = re.sub(r"\b(jr|sr|ii|iii|iv)\b", "", s)
    return re.sub(r"\s+", " ", s).strip()


def minutes(v):
    m = re.match(r"PT(\d+)M([\d.]+)S", v or "")
    return round(int(m.group(1)) + float(m.group(2)) / 60, 1) if m else 0.0


def et_date(utc_str):
    d = datetime.fromisoformat(utc_str.replace("Z", "+00:00"))
    return d.astimezone(ET).strftime("%Y-%m-%d")


# ---------------------------------------------------------------- schedule
def read_schedule():
    sch = get(SCHEDULE_URL)["leagueSchedule"]
    games, teams = [], {}
    for day in sch.get("gameDates", []):
        for g in day.get("games", []):
            gid = g.get("gameId", "")
            # 002 = regular season (NBA Cup group games included), 004 = playoffs, 006 = Cup final
            if gid[:3] not in ("002", "004", "006"):
                continue
            h, a = g["homeTeam"], g["awayTeam"]
            if not h.get("teamTricode") or not a.get("teamTricode"):
                continue
            for t in (h, a):
                teams[t["teamTricode"]] = f'{t.get("teamCity","")} {t.get("teamName","")}'.strip()
            games.append({"id": gid, "status": g.get("gameStatus"), "utc": g.get("gameDateTimeUTC") or g.get("gameDateUTC"),
                          "home": h["teamTricode"], "away": a["teamTricode"]})
    return sch.get("seasonYear", ""), games, teams


# ---------------------------------------------------------------- box scores
def box_rows(gid):
    g = get(BOX_URL.format(gid))["game"]
    if int(g.get("gameStatus", 0)) != 3:
        return None
    rows = []
    for side, opp in (("homeTeam", "awayTeam"), ("awayTeam", "homeTeam")):
        team = g[side]["teamTricode"]
        for p in g[side].get("players", []):
            if str(p.get("played", "0")) != "1":
                continue
            s = p.get("statistics", {})
            mins = minutes(s.get("minutes") or s.get("minutesCalculated"))
            if mins <= 0:
                continue
            rows.append([p["personId"], p.get("name") or f'{p.get("firstName","")} {p.get("familyName","")}'.strip(),
                         team, p.get("position", ""), mins,
                         s.get("points", 0), s.get("reboundsTotal", 0), s.get("assists", 0),
                         s.get("threePointersMade", 0), s.get("steals", 0), s.get("blocks", 0),
                         s.get("turnovers", s.get("turnoversTotal", 0))])
    return rows


def update_cache(games):
    cache = load(CACHE, {})
    now = datetime.now(timezone.utc)
    todo = [g for g in games if g["status"] == 3 and g["id"] not in cache]
    # also retry games that should be over but are not marked final yet
    todo += [g for g in games if g["status"] != 3 and g["id"] not in cache and g["utc"]
             and datetime.fromisoformat(g["utc"].replace("Z", "+00:00")) < now - timedelta(hours=4)]
    print(f"box scores to fetch: {len(todo)}")
    got = 0
    for i, g in enumerate(todo):
        try:
            rows = box_rows(g["id"])
        except Exception as e:
            print("  skip", g["id"], e)
            continue
        if rows:
            cache[g["id"]] = {"d": et_date(g["utc"]), "h": g["home"], "a": g["away"], "p": rows}
            got += 1
        if i % 25 == 24:
            dump(CACHE, cache)
        time.sleep(0.35)
    dump(CACHE, cache)
    print(f"fetched {got}, cached total {len(cache)}")
    return cache


# ---------------------------------------------------------------- build app files
def build(cache, games, teams, season):
    players, allowed, gp = {}, {}, {}
    for gid, g in sorted(cache.items(), key=lambda kv: kv[1]["d"]):
        tot = {g["h"]: [0] * 7, g["a"]: [0] * 7}
        for r in g["p"]:
            pid, name, team, pos, mins = r[:5]
            vals = r[5:12]
            opp = g["a"] if team == g["h"] else g["h"]
            home = 1 if team == g["h"] else 0
            p = players.setdefault(str(pid), {"n": name, "t": team, "pos": pos, "g": []})
            p["n"], p["t"] = name, team                     # latest team wins (trades)
            if pos:
                p["pos"] = pos
            p["g"].append([g["d"], opp, home, mins] + vals)
            for i, v in enumerate(vals):
                tot[team][i] += v or 0
        for team, opp in ((g["h"], g["a"]), (g["a"], g["h"])):
            a = allowed.setdefault(opp, [0] * 7)
            for i, v in enumerate(tot[team]):
                a[i] += v
            gp[opp] = gp.get(opp, 0) + 1
    for p in players.values():
        p["g"].sort(key=lambda x: x[0], reverse=True)   # newest first

    tdata = {}
    for t, a in allowed.items():
        n = max(gp.get(t, 1), 1)
        tdata[t] = {"name": teams.get(t, t), "gp": n, "allow": [round(x / n, 2) for x in a]}
    for i in range(7):                                   # rank 30 = allows the most
        order = sorted(tdata, key=lambda t: tdata[t]["allow"][i])
        for r, t in enumerate(order, 1):
            tdata[t].setdefault("rank", [0] * 7)[i] = r
    lg = [round(sum(t["allow"][i] for t in tdata.values()) / max(len(tdata), 1), 2) for i in range(7)]

    # next slate (today ET, or the next day with unplayed games)
    today = datetime.now(ET).strftime("%Y-%m-%d")
    upcoming = sorted([g for g in games if g["utc"] and g["status"] != 3 and et_date(g["utc"]) >= today], key=lambda g: g["utc"])
    slate_date = et_date(upcoming[0]["utc"]) if upcoming else None
    slate = [{"id": g["id"], "utc": g["utc"], "home": g["home"], "away": g["away"], "status": g["status"]}
             for g in games if g["utc"] and et_date(g["utc"]) == slate_date] if slate_date else []

    last = max((g["d"] for g in cache.values()), default=None)
    return players, {"teams": tdata, "league": lg}, {"date": slate_date, "games": slate}, last


# ---------------------------------------------------------------- injuries (fail-soft)
def injuries():
    out = {}
    try:
        j = get(INJ_URL)
        for team in j.get("injuries", []):
            for it in team.get("injuries", []):
                ath = it.get("athlete", {}) or {}
                n = norm(ath.get("displayName", ""))
                if n:
                    out[n] = {"s": it.get("status", ""), "c": (it.get("shortComment") or "")[:160]}
        print(f"injuries: {len(out)}")
    except Exception as e:
        print("injuries skipped:", e)
    return out


# ---------------------------------------------------------------- lines (optional)
MKT = {"player_points": "PTS", "player_rebounds": "REB", "player_assists": "AST", "player_threes": "3PM",
       "player_points_rebounds_assists": "PRA", "player_points_rebounds": "PR", "player_points_assists": "PA",
       "player_rebounds_assists": "RA", "player_steals": "STL", "player_blocks": "BLK", "player_turnovers": "TO"}
BOOKS = "draftkings,fanduel,prizepicks,underdog"


def lines(teams, players):
    key = os.environ.get("ODDS_API_KEY", "").strip()
    if not key or os.environ.get("FETCH_ODDS") != "1":
        return None
    markets = os.environ.get("ODDS_MARKETS") or "player_points,player_rebounds,player_assists,player_threes,player_points_rebounds_assists"
    by_name = {norm(p["n"]): pid for pid, p in players.items()}
    nick = {v.split()[-1].lower(): k for k, v in teams.items()}
    out, used = {}, None
    try:
        events = get(f"{ODDS}/events?apiKey={key}")
    except Exception as e:
        print("odds events failed:", e)
        return None
    soon = datetime.now(timezone.utc) + timedelta(hours=30)
    for ev in events:
        if datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00")) > soon:
            continue
        try:
            req = urllib.request.Request(f"{ODDS}/events/{ev['id']}/odds?apiKey={key}&bookmakers={BOOKS}&markets={markets}&oddsFormat=american", headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                used = r.headers.get("x-requests-remaining", used)
                j = json.loads(r.read().decode())
        except Exception as e:
            print("odds event failed:", ev.get("id"), e)
            continue
        for bk in j.get("bookmakers", []):
            for m in bk.get("markets", []):
                stat = MKT.get(m["key"])
                if not stat:
                    continue
                for o in m.get("outcomes", []):
                    pid = by_name.get(norm(o.get("description", "")))
                    if not pid or o.get("point") is None:
                        continue
                    side = "o" if o["name"].lower().startswith("over") else "u"
                    b = out.setdefault(pid, {}).setdefault(stat, {}).setdefault(bk["key"], {"line": o["point"]})
                    b["line"] = o["point"]
                    if o.get("price") is not None:
                        b[side] = o["price"]
        time.sleep(0.5)
    print(f"lines for {len(out)} players; odds credits left: {used}")
    return out


def main():
    season, games, teams = read_schedule()
    print(f"season {season}: {len(games)} games on schedule")
    cache = update_cache(games)
    players, tdata, slate, last = build(cache, games, teams, season)
    dump(os.path.join(DATA, "players.json"), players)
    dump(os.path.join(DATA, "teams.json"), tdata)
    dump(os.path.join(DATA, "slate.json"), slate)
    inj = injuries()
    if inj:
        dump(os.path.join(DATA, "injuries.json"), inj)
    ln = lines(teams, players)
    if ln is not None:
        dump(os.path.join(DATA, "lines.json"), {"updated": datetime.now(timezone.utc).isoformat(), "p": ln})
    dump(os.path.join(DATA, "meta.json"), {"updated": datetime.now(timezone.utc).isoformat(), "season": season,
                                            "lastGame": last, "slate": slate["date"], "players": len(players)})
    print("done")


if __name__ == "__main__":
    sys.exit(main())
