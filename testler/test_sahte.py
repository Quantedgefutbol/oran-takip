"""Ağ kullanmadan uçtan uca deneme: python testler/test_sahte.py"""
import math, os, random, sys, tempfile
from datetime import timedelta
K = tempfile.mkdtemp()
os.environ.update(ODDSPAPI_KEY="GIZLI123", VERI=K + "/veri", RAPOR=K + "/RAPOR.md")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
import oran
oran.time.sleep = lambda s: None
os.makedirs(oran.VERI)
R, now = random.Random(5), oran.simdi()
AD = [("Manchester United", "Man United"), ("Nottingham Forest", "Nott'm Forest"), ("Chelsea FC", "Chelsea"),
      ("Arsenal FC", "Arsenal"), ("Brighton & Hove Albion", "Brighton"), ("Tottenham Hotspur", "Tottenham")]
SEC = [a + "/" + b for a in "102" for b in "102"]
ID = {"ms": dict(zip("102", (101, 102, 103))), "iy": dict(zip("102", (201, 202, 203))), "au": {"alt": 302, "ust": 301},
      "kg": {"var": 401, "yok": 402}, "iyms": {s: 500 + i for i, s in enumerate(SEC)}}
Z = lambda t: t.isoformat().replace("+00:00", "Z")
mac, fiyat, csv = [], {}, ["Date,HomeTeam,AwayTeam,HTR,FTR"]
for g in list(range(-2, 0)) + list(range(1, 121)):
    t = AD[:]; R.shuffle(t); bas = (now - timedelta(days=g)).replace(microsecond=0)
    for i in (0, 2, 4):
        f = f"f{g}_{i}"
        d = oran.dagilim([R.uniform(.1, .7), R.uniform(-.2, .4), -.2])
        ih = {"ms": dict(zip("102", d["ms"])), "iy": dict(zip("102", d["iy"])), "au": {"alt": d["alt"], "ust": 1 - d["alt"]},
              "kg": {"var": d["var"], "yok": 1 - d["var"]}, "iyms": d["iyms"]}
        fiyat[f] = {str(ID[p][a]): round(1 / (q * (1.08 if p != "iyms" else 1.2)), 2) for p, o in ih.items() for a, q in o.items()}
        if g == -1 and i == 0: fiyat[f]["502"] = 400.0      # bilerek yanlış oran: aday olmalı
        mac.append(dict(fixtureId=f, participant1Name=t[i][0], participant2Name=t[i + 1][0], startTime=Z(bas), statusId=2 if g > 0 else 0))
        if g > 0:
            s = R.choices(SEC, [d["iyms"][x] for x in SEC])[0]; c = {"1": "H", "0": "D", "2": "A"}
            csv.append(f"{bas:%d/%m/%Y},{t[i][1]},{t[i+1][1]},{c[s[0]]},{c[s[2]]}")
PAZ = {"ms": 1, "iy": 2, "au": 3, "kg": 4, "iyms": 5}
class Y:
    def __init__(s, c, j=None, b=b""): s.status_code, s.j, s.content = c, j, b
    def json(s): return s.j
    def raise_for_status(s):
        if s.status_code > 399: raise oran.requests.HTTPError("x")
say = {}
def get(u, params=None, timeout=0):
    if "football-data" in u: return Y(200, b=("\ufeff" + "\n".join(csv)).encode()) if "2627/E0" in u else Y(404)
    y = u.split("/")[-1]; say[y] = say.get(y, 0) + 1
    if y == "markets":
        ad = {"1": "1", "0": "X", "2": "2", "alt": "Under", "ust": "Over", "var": "Yes", "yok": "No"}
        t = {"ms": ("1x2", "fulltime", 0), "iy": ("1x2", "p1", 0), "au": ("totals", "fulltime", 2.5), "kg": ("bothteamsscore", "fulltime", 0), "iyms": ("halftime-fulltime", "fulltime", 0)}
        return Y(200, [dict(sportId=10, marketId=PAZ[p], marketType=t[p][0], period=t[p][1], handicap=t[p][2], playerProp=False,
                 outcomes=[dict(outcomeId=i, outcomeName="/".join(ad[x] for x in a.split("/"))) for a, i in o.items()]) for p, o in ID.items()])
    if y == "tournaments": return Y(200, [dict(tournamentId=17, tournamentName="Premier League", categoryName="England")])
    if y == "fixtures": return Y(200, mac)
    sar = lambda f, kur: {str(PAZ[p]): {"marketActive": True, "outcomes": {str(i): {"players": {"0": kur(fiyat[f][str(i)])}} for i in o.values()}} for p, o in ID.items()}
    if y == "odds-by-tournaments":
        assert params["bookmaker"] == "pinnacle" and "bookmakers" not in params and len(params["tournamentIds"].split(",")) <= 3
        return Y(200, [dict(fixtureId=m["fixtureId"], startTime=m["startTime"], bookmakerOdds={b: {"suspended": False, "markets": sar(m["fixtureId"], lambda p: {"price": p, "active": True})} for b in ["pinnacle"]}) for m in mac if m["statusId"] == 0])
    f = params["fixtureId"]; bas = oran.zaman(next(m["startTime"] for m in mac if m["fixtureId"] == f))
    kur = lambda p: [dict(createdAt=Z(bas - timedelta(hours=h)), price=round(max(1.01, p * k), 2), active=True) for h, k in ((70, 1.05), (20, .97), (2, 1), (-1, 3))]
    return Y(200, {"bookmakers": {b: {"markets": sar(f, kur)} for b in oran.SIRKETLER}})
oran.requests.get = get
oran.topla(); oran.canli(); oran.rapor()
print(open(oran.RAPOR, encoding="utf-8").read()); print(say)
a = oran.yukle("adaylar.json", {})
assert {(x["id"], x["tur"]) for x in a.values()} == {("f-1_0", "1/2")}, a
n = say["historical-odds"]; oran.topla(); assert say["historical-odds"] == n and say["fixtures"] == 1
s = oran.satirlar("gecmis.jsonl"); assert len(s) == 360
son = oran.yukle("sonuclar.json", {}); assert len(son) > 300
for x in os.listdir(oran.VERI): assert "GIZLI123" not in open(f"{oran.VERI}/{x}", encoding="utf-8").read()
p = fiyat[s[0]["id"]]["502"]; assert s[0]["o"]["pinnacle"]["an"]["son"]["iyms"]["1/2"] == p
print("TAMAM", {x: os.path.getsize(f"{oran.VERI}/{x}") // 1024 for x in os.listdir(oran.VERI)})
