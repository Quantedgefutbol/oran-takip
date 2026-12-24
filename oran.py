"""1/2 ve 2/1 oran takip sistemi.

  python oran.py topla   biten maçların oran geçmişini toplar (geçmiş istekleri kotadan düşmez)
  python oran.py canli   yaklaşan maçların oranlarına bakar, eşik hesaplar (3 lig başına 1 istek)
Her iki komut da sonunda RAPOR.md dosyasını yeniler. Para yatırmaz, yalnızca kayıt tutar.
"""
import difflib
import io
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from math import exp, factorial

import numpy as np
import pandas as pd
import requests
from scipy.optimize import brentq, minimize

BASE = "https://api.oddspapi.io/v4"
SIRKETLER = ["pinnacle", "bet365", "1xbet"]
REFERANS = ["pinnacle", "bet365"]     # adil oran için önce Pinnacle, yoksa bet365
BASLANGIC = "2026-01-15"
LIGLER = [("england", "premier league", "E0"), ("spain", "laliga", "SP1"),
          ("germany", "bundesliga", "D1"), ("italy", "serie a", "I1"),
          ("france", "ligue 1", "F1"), ("turkey|turkiye", "super lig", "T1")]
TOPLA_DK = float(os.environ.get("TOPLA_DK", 40))
CANLI_SIRKET = "pinnacle"             # canlı istek tek şirket kabul ediyor; eşikler bundan hesaplanır
LIG_PAKET = 3                         # bir canlı istekte en fazla lig
KOTA = 235                            # ayda 250 istek var, pay bırakıyoruz
AVANTAJ = 1.05                        # aday: oran x temkinli ihtimal en az bu kadar
ESIK = 0.05
SON = 1 / 6                           # maça 10 dakika
SAATLER = {"48": 48, "24": 24, "12": 12, "6": 6, "3": 3, "1": 1, "son": SON}
HEDEF = ("1/2", "2/1")
MODEL = 1
VERI = os.environ.get("VERI", "veri")
RAPOR = os.environ.get("RAPOR", "RAPOR.md")
KEY = os.environ.get("ODDSPAPI_KEY", "").strip()
son_cagri = {}


class Dur(Exception):
    """Çalışmayı anlaşılır bir mesajla bitirir."""


# ---------- dosya ve ağ ----------
def yukle(ad, varsayilan):
    try:
        with open(f"{VERI}/{ad}", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return varsayilan


def kaydet(ad, v):
    gecici = f"{VERI}/{ad}.tmp"
    with open(gecici, "w", encoding="utf-8") as f:
        json.dump(v, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(gecici, f"{VERI}/{ad}")


def ekle(ad, x):
    with open(f"{VERI}/{ad}", "a", encoding="utf-8") as f:
        f.write(json.dumps(x, ensure_ascii=False, separators=(",", ":")) + "\n")


def satirlar(ad):
    try:
        with open(f"{VERI}/{ad}", encoding="utf-8") as f:
            return [json.loads(s) for s in f if s.strip()]
    except FileNotFoundError:
        return []


def simdi():
    return datetime.now(timezone.utc)


def zaman(s):
    t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def cagir(yol, bekle, kotali=True, **p):
    """(durum, veri). Hata metinlerinde adres ve anahtar yer almaz."""
    kod = 0
    for deneme in range(4):
        if kotali:
            kota, ay = yukle("kota.json", {}), simdi().strftime("%Y-%m")
            if kota.get(ay, 0) >= KOTA:
                raise Dur("Bu ayki istek hakkı bitti, gelecek ay devam eder.")
            kota[ay] = kota.get(ay, 0) + 1
            kaydet("kota.json", kota)
        fark = time.time() - son_cagri.get(yol, 0)
        if fark < bekle:
            time.sleep(bekle - fark)
        try:
            r = requests.get(f"{BASE}/{yol}", params={**p, "apiKey": KEY}, timeout=180)
            kod = r.status_code
        except requests.RequestException:
            kod = 0
        son_cagri[yol] = time.time()
        if kod == 401:
            raise Dur("API anahtarı kabul edilmedi (401). ODDSPAPI_KEY gizli anahtarını kontrol edin.")
        if kod in (0, 429) or kod >= 500:
            time.sleep(4 * (deneme + 1))
            continue
        try:
            return kod, r.json()
        except ValueError:
            return kod, None
    return kod, None


def liste(v):
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def sade(s):
    s = unicodedata.normalize("NFKD", str(s).lower().replace("ı", "i"))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]+", "", s.replace("-", " ")).strip()


# ---------- katalog: pazar kimlikleri ve maç listesi ----------
def pazarlar():
    """{'ms': {'1': id, ...}, 'iy': ..., 'au': {'alt','ust'}, 'kg': {'var','yok'}, 'iyms': {...}}"""
    k = yukle("pazarlar.json", None)
    if k:
        return k
    kod, v = cagir("markets", 1.2, sportId=10)
    ad = {"1": "1", "x": "0", "2": "2", "home": "1", "draw": "0", "away": "2", "under": "alt",
          "over": "ust", "yes": "var", "no": "yok"}
    istenen = {"ms": ("1x2", "fulltime", 0, 3), "iy": ("1x2", "p1", 0, 3), "au": ("totals", "fulltime", 2.5, 2),
               "kg": ("bothteamsscore", "fulltime", 0, 2), "iyms": ("halftime-fulltime", "fulltime", 0, 9)}
    k = {}
    for m in liste(v):
        if m.get("sportId", 10) != 10 or m.get("playerProp"):
            continue
        for kisa, (tur, donem, cizgi, adet) in istenen.items():
            if (m.get("marketType"), m.get("period")) != (tur, donem) or float(m.get("handicap") or 0) != cizgi:
                continue
            o = {}
            for x in m.get("outcomes") or []:
                parca = [ad.get(a.split()[0] if a.split() else "") for a in
                         str(x.get("outcomeName")).lower().split("/")]
                if None not in parca:
                    o["/".join(parca)] = str(x.get("outcomeId"))
            if len(o) == adet and kisa not in k:
                k[kisa] = o
    eksik = set(istenen) - set(k)
    if eksik:
        raise Dur(f"Pazar kataloğunda bulunamadı: {sorted(eksik)} (durum {kod})")
    kaydet("pazarlar.json", k)
    return k


def mac_listesi():
    """Haftada bir yenilenir (lig başına 1 istek)."""
    d = yukle("maclar.json", {"tarih": "2000-01-01T00:00:00+00:00", "maclar": {}, "ligler": {}})
    if simdi() - zaman(d["tarih"]) < timedelta(days=6, hours=20):
        return d
    if len(d["ligler"]) < len(LIGLER):
        kod, v = cagir("tournaments", 1.2, sportId=10)
        for ulke, ad, kodu in LIGLER:
            for x in liste(v):
                if re.fullmatch(ulke, sade(x.get("categoryName"))) and \
                        sade(x.get("tournamentName")).replace(" ", "") == ad.replace(" ", ""):
                    d["ligler"].setdefault(kodu, x["tournamentId"])
        if not d["ligler"]:
            raise Dur(f"Lig listesi alınamadı (durum {kod}).")
    ilk = not d["maclar"]
    bas = BASLANGIC if ilk else (simdi() - timedelta(days=20)).strftime("%Y-%m-%d")
    son = (simdi() + timedelta(days=16)).strftime("%Y-%m-%d")
    gelen = 0
    for kodu, tid in d["ligler"].items():
        _, v = cagir("fixtures", 2.1, tournamentId=tid, **{"from": bas, "to": son})
        for x in liste(v):
            gelen += 1
            d["maclar"][x["fixtureId"]] = {"lig": kodu, "bas": x["startTime"], "ev": x.get("participant1Name"),
                                           "dep": x.get("participant2Name"), "iptal": x.get("statusId") == 3}
    if not gelen:
        raise Dur("Maç listesi alınamadı.")
    d["tarih"] = simdi().isoformat()
    kaydet("maclar.json", d)
    print(f"Maç listesi yenilendi: {gelen} maç")
    return d


# ---------- adil oran modeli ----------
N = 9
_i, _j = np.indices((N, N))
_FARK = (_i - _j + N - 1).ravel()
_TOPLAM = (_i + _j)
_FAK = np.array([factorial(k) for k in range(N)], float)
_X = np.arange(2 * N - 1) - (N - 1)
_IY, _IKI = np.meshgrid(_X, _X, indexing="ij")
_FT = _IY + _IKI


def _po(m):
    return np.exp(-m) * m ** np.arange(N) / _FAK


def _fark(h, a):
    return np.bincount(_FARK, weights=np.outer(_po(h), _po(a)).ravel(), minlength=2 * N - 1)


def dagilim(x):
    """Gol beklentilerinden tüm ihtimaller. Yarılar bağımsız, golleri Poisson varsayar."""
    h, a, s = exp(x[0]), exp(x[1]), 1 / (1 + exp(-x[2]))
    M = np.outer(_fark(h * s, a * s), _fark(h * (1 - s), a * (1 - s)))
    F = np.outer(_po(h), _po(a))
    sec = {"1": lambda z: z > 0, "0": lambda z: z == 0, "2": lambda z: z < 0}
    p = {f"{u}/{v}": M[fu(_IY) & fv(_FT)].sum() for u, fu in sec.items() for v, fv in sec.items()}
    return {"iyms": p, "ms": [sum(p[f"{u}/{v}"] for u in sec) for v in sec],
            "iy": [sum(p[f"{u}/{v}"] for v in sec) for u in sec],
            "alt": F[_TOPLAM < 3].sum(), "var": F[1:, 1:].sum()}


def oranli(v):
    return v / v.sum()


def usteli(v):
    """Marjı düşük ihtimallere daha çok yükleyen temizleme yöntemi."""
    return v ** brentq(lambda k: (v ** k).sum() - 1, 0.2, 5)


def adil(o):
    """o: {'ms': {...}, 'iy': {...}, 'au': {...}, 'kg': {...}} -> {'1/2': [iki yöntemin ihtimali], ...}"""
    ms, iy, au, kg = (o.get(k) or {} for k in ("ms", "iy", "au", "kg"))
    if len(ms) < 3 or len(iy) < 3 or len(au) < 2:
        return None
    ham = [np.array([1 / d[k] for k in s]) for d, s in ((ms, "102"), (iy, "102"), (au, ("alt", "ust")))]
    if len(kg) == 2:
        ham.append(np.array([1 / kg["var"], 1 / kg["yok"]]))
    if any(not 1 < h.sum() < 1.6 for h in ham):   # bozuk veya eksik fiyat
        return None
    sonuc = {t: [] for t in HEDEF}
    for temizle in (oranli, usteli):
        q = [temizle(h) for h in ham]

        def kayip(x):
            if max(abs(x[0]), abs(x[1])) > 2 or abs(x[2]) > 2:
                return 10.0
            d = dagilim(x)
            e = ((np.array(d["ms"]) - q[0]) ** 2).sum() + ((np.array(d["iy"]) - q[1]) ** 2).sum()
            e += 2 * (d["alt"] - q[2][0]) ** 2
            return e + (2 * (d["var"] - q[3][0]) ** 2 if len(q) > 3 else 0)

        r = minimize(kayip, [0.3, 0.1, -0.2], method="Nelder-Mead", options={"xatol": 1e-3, "fatol": 1e-8})
        if r.fun > 0.01:                          # model bu oranlara oturmuyor
            return None
        for t in HEDEF:
            sonuc[t].append(round(float(dagilim(r.x)["iyms"][t]), 5))
    return sonuc


# ---------- biten maçlar ----------
def oran_al(s, saat):
    """[maça kalan saat, oran] serisinde, maça 'saat' kala geçerli olan oran."""
    son = None
    for kalan, fiyat in s:
        if kalan < saat:
            break
        son = fiyat
    return son


def seri(sirket, oid, bas):
    k = []
    for m in ((sirket or {}).get("markets") or {}).values():
        kayit = ((((m.get("outcomes") or {}).get(oid) or {}).get("players") or {}).get("0")) or []
        for x in kayit if isinstance(kayit, list) else [kayit]:
            if x.get("price") and x.get("createdAt"):
                kalan = (bas - zaman(x["createdAt"])).total_seconds() / 3600
                # kapalı fiyatlar None: o anda oynanamıyordu
                k.append([round(kalan, 3), float(x["price"]) if x.get("active", True) else None])
    k = sorted((x for x in k if x[0] > 0 and (x[1] is None or x[1] > 1)), key=lambda x: -x[0])
    return [x for i, x in enumerate(k) if i == 0 or x[1] != k[i - 1][1]]


def isle(m, v, paz):
    """Ham cevaptan küçük bir kayıt çıkarır: anlık oranlar, 1/2-2/1 serisi, adil ihtimal."""
    bas, cikti = zaman(m["bas"]), {}
    for b in SIRKETLER:
        s = ((v or {}).get("bookmakers") or {}).get(b)
        if not s:
            continue
        tum = {p: {a: seri(s, oid, bas) for a, oid in o.items()} for p, o in paz.items()}
        an = {}
        for ad, saat in SAATLER.items():
            x = {p: {a: f for a, d in o.items() if (f := oran_al(d, saat))} for p, o in tum.items()}
            an[ad] = {p: o for p, o in x.items() if o}
        cikti[b] = {"an": an, "seri": {t: tum["iyms"][t] for t in HEDEF},
                    "adil": {ad: a for ad in ("24", "3", "son") if (a := adil(an[ad]))}}
    return cikti


def topla():
    paz, d = pazarlar(), mac_listesi()
    var = {x["id"] for x in satirlar("gecmis.jsonl")}
    bos = yukle("bos.json", {})
    kalan = [(i, m) for i, m in d["maclar"].items() if i not in var and not m.get("iptal")
             and bos.get(i, 0) < 3 and simdi() - zaman(m["bas"]) > timedelta(hours=5)]
    kalan.sort(key=lambda x: x[1]["bas"], reverse=True)
    print(f"Kayıtlı {len(var)}, bekleyen {len(kalan)} maç. En fazla {TOPLA_DK:.0f} dakika.")
    bitis, n, hata = time.time() + TOPLA_DK * 60, 0, 0
    for i, m in kalan:
        if time.time() > bitis:
            break
        kod, v = cagir("historical-odds", 5.3, kotali=False, fixtureId=i, bookmakers=",".join(SIRKETLER))
        if kod == 200 and v:
            k = isle(m, v, paz)
        else:
            k = {}
        if not k:
            bos[i] = bos.get(i, 0) + 1            # en çok 3 ayrı günde denenir
            hata = hata + 1 if kod not in (200, 403, 404) else 0
            if hata >= 5:
                print(f"Üst üste 5 hata, duruldu. Son durum: {kod}")
                break
            continue
        hata = 0
        ekle("gecmis.jsonl", {"id": i, **m, "model": MODEL, "o": k})
        n += 1
        if n % 25 == 0:
            print(f"  {n} maç eklendi", flush=True)
    kaydet("bos.json", bos)
    print(f"Bu çalışmada {n} maç eklendi.")


# ---------- yaklaşan maçlar ----------
def canli():
    paz, d = pazarlar(), mac_listesi()
    yakin = [m for m in d["maclar"].values() if timedelta(0) < zaman(m["bas"]) - simdi() < timedelta(hours=72)]
    if not yakin:
        print("Önümüzdeki 72 saatte maç yok, istek harcanmadı.")
        kaydet("yaklasan.json", {"tarih": simdi().isoformat(), "maclar": []})
        return
    ligler = sorted({m["lig"] for m in yakin})
    gelen, hatalar = [], []
    for i in range(0, len(ligler), LIG_PAKET):
        paket = ligler[i:i + LIG_PAKET]
        kod, v = cagir("odds-by-tournaments", 1.2, bookmaker=CANLI_SIRKET,
                       tournamentIds=",".join(str(d["ligler"][x]) for x in paket))
        if kod == 200:
            gelen += liste(v)
        elif kod != 404:                          # 404: bu liglerde açık oran yok
            hatalar.append(f"{'+'.join(paket)}: durum {kod} {json.dumps(v)[:200].replace(KEY, '***')}")
    print(f"Lig: {', '.join(ligler)} | gelen maç: {len(gelen)}", *hatalar, sep="\n")
    if hatalar and not gelen:
        raise Dur("Yaklaşan maç oranları alınamadı.")
    adaylar, tablo = yukle("adaylar.json", {}), []
    for x in gelen:
        m = d["maclar"].get(x.get("fixtureId"))
        bas = zaman(x["startTime"])
        kalan = (bas - simdi()).total_seconds() / 3600
        if not m or not 0 < kalan < 72:
            continue
        o = {}
        for b in (CANLI_SIRKET,):
            s = (x.get("bookmakerOdds") or {}).get(b) or {}
            if s.get("suspended"):
                continue
            fiyat = {}
            for mk in (s.get("markets") or {}).values():
                for oid, c in (mk.get("outcomes") or {}).items():
                    p = (c.get("players") or {}).get("0") or {}
                    if mk.get("marketActive", True) and p.get("active", True) and (p.get("price") or 0) > 1:
                        fiyat[str(oid)] = float(p["price"])
            o[b] = {p: q for p, s2 in paz.items() if (q := {a: fiyat[i] for a, i in s2.items() if i in fiyat})}
        ref = next(((b, a) for b in REFERANS if b in o and (a := adil(o[b]))), None)
        if not ref:
            continue
        satir = {"id": x["fixtureId"], "lig": m["lig"], "ev": m["ev"], "dep": m["dep"], "bas": bas.isoformat(),
                 "ref": ref[0], "p": ref[1], "iyms": {b: {t: o[b]["iyms"][t] for t in HEDEF if t in o[b]["iyms"]}
                                                      for b in o if o[b].get("iyms")}}
        tablo.append(satir)
        ekle("canli.jsonl", {"z": simdi().isoformat(timespec="minutes"), **{k: satir[k] for k in ("id", "ref", "p", "iyms")}})
        for b, fs in satir["iyms"].items():
            for t, f in fs.items():
                a = f"{x['fixtureId']}|{t}|{b}"
                if f * min(ref[1][t]) >= AVANTAJ and a not in adaylar:
                    adaylar[a] = {"id": x["fixtureId"], "lig": m["lig"], "ev": m["ev"], "dep": m["dep"], "tur": t,
                                  "bas": bas.isoformat(), "sirket": b, "oran": f, "p": min(ref[1][t]),
                                  "z": simdi().isoformat(timespec="minutes")}
    kaydet("adaylar.json", adaylar)
    kaydet("yaklasan.json", {"tarih": simdi().isoformat(), "maclar": sorted(tablo, key=lambda s: s["bas"])})
    print(f"{len(tablo)} yaklaşan maç hesaplandı, toplam aday kaydı: {len(adaylar)}")


# ---------- sonuçlar ----------
def benzer(a, b):
    a, b = sade(a), sade(b)
    for ek in (" fc", "fc ", " cf", "afc ", " afc", " sk", " as"):
        a = a.replace(ek, " ").strip()
    ortak = [w for w in b.split() if len(w) > 3 and w in a.split()]
    return max(difflib.SequenceMatcher(None, a, b).ratio(), 0.8 if ortak else 0)


def sonuclar(kayitlar):
    """football-data.co.uk ilk yarı ve maç sonuçları. {maç id: '1/2' biçiminde sonuç}"""
    cikti, tablo = yukle("sonuclar.json", {}), {}
    bekleyen = [k for k in kayitlar if k["id"] not in cikti and zaman(k["bas"]) < simdi() - timedelta(hours=5)]
    for kod in sorted({k["lig"] for k in bekleyen}):
        parca = []
        for sezon in ("2526", "2627"):
            try:
                r = requests.get(f"https://www.football-data.co.uk/mmz4281/{sezon}/{kod}.csv", timeout=60)
                r.raise_for_status()
                df = pd.read_csv(io.StringIO(r.content.decode("latin-1").replace("\u00ef\u00bb\u00bf", "")),
                                 usecols=["Date", "HomeTeam", "AwayTeam", "HTR", "FTR"]).dropna()
                df["Date"] = pd.to_datetime(df["Date"], dayfirst=True, format="mixed")
                parca.append(df)
            except Exception as e:
                print(f"sonuç dosyası alınamadı: {kod} {sezon} ({type(e).__name__})")
        if parca:
            tablo[kod] = pd.concat(parca)
    cevir = {"H": "1", "D": "0", "A": "2"}
    for k in bekleyen:
        df = tablo.get(k["lig"])
        if df is None:
            continue
        aday = df[(df["Date"] - pd.Timestamp(zaman(k["bas"]).date())).abs() <= pd.Timedelta(days=1)]
        p = sorted(((benzer(k["ev"], h) + benzer(k["dep"], a), hr, fr) for h, a, hr, fr in
                    zip(aday["HomeTeam"], aday["AwayTeam"], aday["HTR"], aday["FTR"])), key=lambda x: -x[0])
        if p and p[0][0] >= 1.0 and (len(p) == 1 or p[0][0] - p[1][0] >= 0.2):
            cikti[k["id"]] = f"{cevir[p[0][1]]}/{cevir[p[0][2]]}"
    kaydet("sonuclar.json", cikti)
    return cikti


# ---------- rapor ----------
def aralik(deger, mac, tekrar=2000):
    """Maç bazında yeniden örneklemeyle ortalamanın %95 aralığı."""
    _, ters = np.unique(np.asarray(mac), return_inverse=True)
    top, say = np.bincount(ters, weights=np.asarray(deger, float)), np.bincount(ters).astype(float)
    i = np.random.default_rng(1).integers(0, len(say), (tekrar, len(say)))
    return np.percentile(top[i].sum(1) / say[i].sum(1), [2.5, 97.5])


def yuzde(d, m):
    a, b = aralik(d, m)
    return f"%{np.mean(d) * 100:+.1f} ({a * 100:+.1f} / {b * 100:+.1f})"


def getiri(x):
    """x: [(geldi mi, oran, maç id)]"""
    gelen = sum(i[0] for i in x)
    if gelen < 5:
        return "yorum için az"
    return yuzde([i[0] * i[1] - 1 for i in x], [i[2] for i in x])


def rapor():
    kl = {x["id"]: x for x in satirlar("gecmis.jsonl")}
    adaylar = yukle("adaylar.json", {})
    son = sonuclar(list(kl.values()) + list(adaylar.values()))
    yak = yukle("yaklasan.json", {"maclar": []})
    ay = simdi().strftime("%Y-%m")
    ts = lambda s: (zaman(s) + timedelta(hours=3)).strftime("%d.%m %H:%M")
    r = ["# 1/2 ve 2/1 oran raporu", "",
         f"Güncelleme: {ts(simdi().isoformat())} (Türkiye saati). Bu ay kullanılan istek: "
         f"{yukle('kota.json', {}).get(ay, 0)}/250.", "",
         "Bu rapor yalnızca kayıt ve test içindir. Hiçbir satır bahis önerisi değildir.", ""]

    r += ["## Yaklaşan maçlar", "",
          "**Eşik:** iddaa oranı bu sayının üstündeyse maça bakmaya değer, altındaysa pas.", ""]
    tablo = [m for m in yak["maclar"] if zaman(m["bas"]) > simdi()]
    if tablo:
        r += ["| Maç | Saat | Eşik 1/2 | Eşik 2/1 | Pinnacle 1/2 | Pinnacle 2/1 | Karar |", "|---|---|---|---|---|---|---|"]
        for m in tablo:
            en = {t: max((f[t] for f in m["iyms"].values() if t in f), default=None) for t in HEDEF}
            karar = [t for t in HEDEF if en[t] and en[t] * min(m["p"][t]) >= AVANTAJ]
            r.append(f"| {m['ev']} - {m['dep']} | {ts(m['bas'])} | " +
                     " | ".join(f"{AVANTAJ / min(m['p'][t]):.0f}" for t in HEDEF) + " | " +
                     " | ".join(f"{en[t]:g}" if en[t] else "-" for t in HEDEF) +
                     f" | {'**ADAY ' + ', '.join(karar) + '**' if karar else 'pas'} |")
    else:
        r.append("Şu an listede maç yok.")

    bitti = [a for a in adaylar.values() if a["id"] in son]
    r += ["", "## Aday karnesi (canlı kayıt)", "",
          f"Toplam aday: {len(adaylar)}, sonuçlanan: {len(bitti)}, gelen: {sum(son[a['id']] == a['tur'] for a in bitti)}. "
          f"Getiri: {getiri([(son[a['id']] == a['tur'], a['oran'], a['id']) for a in bitti])}"]

    sk = [k for k in kl.values() if k["id"] in son]
    r += ["", "## Geçmiş test", "", f"Toplanan maç: {len(kl)}, sonucu bilinen: {len(sk)}. Gelen: " +
          ", ".join(f"{t} {sum(son[k['id']] == t for k in sk)}" for t in HEDEF) + "."]

    def ref(k, an="son"):
        return next((x for c in REFERANS if (x := k["o"].get(c, {}).get("adil", {}).get(an))), None)

    r += ["", "### 1. Model gerçeği tutuyor mu?", "", "Beklenen ile gelen yakınsa model sağlam.", "",
          "| Sonuç | Maç | Beklenen (iki yöntem) | Gelen |", "|---|---|---|---|"]
    for t in HEDEF:
        x = [(*p[t], son[k["id"]] == t) for k in sk if (p := ref(k))]
        if x:
            r.append(f"| {t} | {len(x)} | {sum(z[0] for z in x):.1f} - {sum(z[1] for z in x):.1f} | {sum(z[2] for z in x)} |")

    r += ["", "### Oranlar adil orana ne kadar yakın?", "",
          "%100 başa baş demek. Aday olmak için en az %105 gerekir.", "",
          "| Şirket | Ne zaman | Oran sayısı | Ortalama | En iyi %5'in sınırı | En yüksek | Aday |", "|---|---|---|---|---|---|---|"]
    for b in SIRKETLER:
        for an, ad in (("24", "24 saat"), ("3", "3 saat"), ("son", "10 dakika")):
            x = [f * min(p[t]) for k in kl.values() if (p := ref(k, an)) for t in HEDEF
                 if (f := k["o"].get(b, {}).get("an", {}).get(an, {}).get("iyms", {}).get(t))]
            if x:
                r.append(f"| {b} | {ad} | {len(x)} | %{np.mean(x) * 100:.0f} | %{np.percentile(x, 95) * 100:.0f} | "
                         f"%{max(x) * 100:.0f} | {sum(i >= AVANTAJ for i in x)} |")

    r += ["", "### 2. Geçmişte aday oynansaydı?", "", "Maça 10 dakika kalan oranlarla.", "",
          "| Şirket | Aday | Gelen | Getiri (%95 aralık) | Hepsini oynamanın getirisi |", "|---|---|---|---|---|"]
    for b in SIRKETLER:
        ad, hep = [], []
        for k in sk:
            p = next((a for c in REFERANS if (a := k["o"].get(c, {}).get("adil", {}).get("son"))), None)
            for t in HEDEF:
                f = k["o"].get(b, {}).get("an", {}).get("son", {}).get("iyms", {}).get(t)
                if f:
                    hep.append((son[k["id"]] == t, f, k["id"]))
                    if p and f * min(p[t]) >= AVANTAJ:
                        ad.append(hep[-1])
        r.append(f"| {b} | {len(ad)} | {sum(i[0] for i in ad)} | {getiri(ad)} | {getiri(hep)} |")

    r += ["", "### 3. Oran hareketi bilgi veriyor mu?", "", "24 saat kala ile 10 dakika kala arasındaki değişime göre.", "",
          "| Şirket | Hareket | Durum | Gelen | Oranın söylediği | Getiri (%95 aralık) |", "|---|---|---|---|---|---|"]
    for b in SIRKETLER:
        g = {"düştü": [], "yatay": [], "yükseldi": []}
        for k in sk:
            an = k["o"].get(b, {}).get("an", {})
            for t in HEDEF:
                f1, f0 = (an.get(s, {}).get("iyms", {}).get(t) for s in ("24", "son"))
                if f1 and f0:
                    d = f0 / f1 - 1
                    g["düştü" if d <= -ESIK else "yükseldi" if d >= ESIK else "yatay"].append((son[k["id"]] == t, f0, k["id"]))
        for ad, x in g.items():
            if x:
                r.append(f"| {b} | {ad} | {len(x)} | {sum(i[0] for i in x)} | {sum(1 / i[1] for i in x):.1f} | {getiri(x)} |")

    r += ["", "### 4. Marj maça yaklaşınca artıyor mu?", "", "İY/MS'nin 9 oranından hesaplanan ortalama marj.", "",
          "| Şirket | 24 saat | 3 saat | 1 saat | 10 dakika |", "|---|---|---|---|---|"]
    for b in SIRKETLER:
        h = []
        for s in ("24", "3", "1", "son"):
            x = [sum(1 / f for f in o.values()) - 1 for k in kl.values()
                 if len(o := k["o"].get(b, {}).get("an", {}).get(s, {}).get("iyms", {})) == 9]
            h.append(f"%{np.mean(x) * 100:.1f} (n={len(x)})" if x else "-")
        r.append(f"| {b} | " + " | ".join(h) + " |")
    r += ["", "Parantezdeki aralık sıfırı içeriyorsa sonuç şansla açıklanabilir.", ""]
    with open(RAPOR, "w", encoding="utf-8") as f:
        f.write("\n".join(r))


def main():
    os.makedirs(VERI, exist_ok=True)
    if not KEY:
        sys.exit("ODDSPAPI_KEY bulunamadı: Settings > Secrets and variables > Actions bölümüne ekleyin.")
    kod = 0
    try:
        {"topla": topla, "canli": canli}[sys.argv[1]]()
    except Dur as e:
        print("DURDU:", e)
        kod = 0 if "istek hakkı" in str(e) else 1
    rapor()
    sys.exit(kod)


if __name__ == "__main__":
    main()
