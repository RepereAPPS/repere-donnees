#!/usr/bin/env python3
"""
Repère : pharmacies de garde de Côte d'Ivoire (Abidjan et villes de l'intérieur).

Source : le tour de garde officiel publié chaque mois par l'UNPPCI (Union nationale des pharmaciens privés
de Côte d'Ivoire) sur https://www.unppci.org (deux PDF : « GARDE <MOIS> » pour Abidjan et
« GARDE INTERIEUR <MOIS> » pour les autres villes). Les semaines vont du samedi au vendredi.

Le programme :
  1. trouve les derniers articles « TOUR DE GARDE DU MOIS … » du site et télécharge leurs PDF ;
  2. lit chaque PDF (commune ou ville, nom, téléphones, adresse, 24 h/24 ou jour seulement) ;
     les noms des pharmaciens ne sont pas gardés ;
  3. place chaque pharmacie sur la carte quand OpenStreetMap la connaît (même nom, même ville) ;
  4. écrit garde/ci.json (semaines en cours et à venir seulement).

Lancement : python garde_ci.py garde/ci.json
Dépendances : pip install pdfplumber
"""
import datetime as dt
import html
import json
import math
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request

import pdfplumber

SITE = "https://www.unppci.org/"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
MOIS = {m: i + 1 for i, m in enumerate(
    "JANVIER FEVRIER MARS AVRIL MAI JUIN JUILLET AOUT SEPTEMBRE OCTOBRE NOVEMBRE DECEMBRE".split())}
PHONE = re.compile(r"(?<!\d)(\d{2}(?:[ .]?\d{2}){4})(?!\d)")


def get(url, referer=None, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Accept": "text/html,application/pdf,*/*", "Accept-Language": "fr-FR,fr;q=0.9",
                **({"Referer": referer} if referer else {})})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            if i == tries - 1:
                raise
            print(f"  nouvelle tentative ({e})", file=sys.stderr)
            time.sleep(20 * (i + 1))


def plain(s):
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).upper().replace("’", "'")


# ---------------------------------------------------------------- 1. articles et PDF

def latest_rosters(n=2):
    """Les n derniers articles « TOUR DE GARDE DU MOIS … » : [(titre, [(nom du fichier, url), …])]."""
    page = get(SITE).decode("utf-8", "ignore")
    arts = []
    for aid, text in re.findall(r'<a[^>]*href="\?p=articles&(?:amp;)?id=(\d+)"[^>]*>(.*?)</a>', page, re.S):
        title = " ".join(re.sub("<[^>]+>", " ", html.unescape(text)).split())
        if plain(title).startswith("TOUR DE GARDE DU MOIS"):
            arts.append((int(aid), title[:60]))
    arts = sorted(set(arts), reverse=True)[:n]
    out = []
    for aid, title in arts:
        url = f"{SITE}?p=articles&id={aid}"
        art = get(url).decode("utf-8", "ignore")
        files = []
        for did, name in re.findall(r"downloads\.php\?id=(\d+)[^>]*>\s*([^<]+?)\s*</a>", art):
            files.append((" ".join(name.split()), f"{SITE}controllers/downloads.php?id={did}"))
        out.append((title, files, url))
    return out


# ---------------------------------------------------------------- 2. lecture des PDF

JOUR = r"(?:LUNDI|MARDI|MERCREDI|JEUDI|VENDREDI|SAMEDI|DIMANCHE)"
RANGE = re.compile(JOUR + r"\s+(\d{1,2})(?:\s+([A-Z]+))?(?:\s+(\d{4}))?\s+AU\s+" + JOUR +
                   r"\s+(\d{1,2})\s+([A-Z]+)(?:\s+(\d{4}))?\s*:?")


def week_of(text, year=None, anchored=False):
    """« SAMEDI 05 AU VENDREDI 11 DECEMBRE 2026 », « LUNDI 28 DECEMBRE 2026 AU DIMANCHE 03 JANVIER 2027 : »…
    → (début, fin, longueur du texte reconnu). L'année manquante est celle du tableau."""
    t = plain(text)
    m = (RANGE.match if anchored else RANGE.search)(t)
    if not m or m.group(5) not in MOIS or (m.group(2) and m.group(2) not in MOIS):
        return None
    d1, m1, y1, d2, m2, y2 = m.groups()
    y2 = int(y2) if y2 else (year or dt.date.today().year)
    end = dt.date(y2, MOIS[m2], int(d2))
    if m1:
        start = dt.date(int(y1) if y1 else y2, MOIS[m1], int(d1))
        if start > end:
            start = start.replace(year=start.year - 1)
    else:
        start = end.replace(day=int(d1)) if int(d1) <= end.day else (end.replace(day=1) - dt.timedelta(days=1)).replace(day=int(d1))
    if (end - start).days > 10 or end < start:
        return None
    return start, end, m.end()


LOW = {"de", "du", "des", "la", "le", "les", "et", "d'", "l'", "a", "au", "aux", "en", "face", "pres", "près", "sur", "vers", "entre", "dans", "non", "loin", "derriere", "derrière", "cote", "côté"}
ROMAN = re.compile(r"^(?:I{1,3}|IV|V|VI{0,3}|IX|X)$", re.I)
KEEP = {"ci", "sotra", "sodeci", "cie", "bceao", "chu", "cnps", "sicogi", "sogefiha", "cma", "utb", "bnetd", "rti", "eeci", "cie", "sgbci", "nsia", "boa", "crs", "pk", "bp"}


def nice(text, first_lower=False):
    """Majuscules du PDF → casse lisible (« QUARTIER DJIBI / VOIE PRINCIPALE » → « Quartier Djibi / voie principale »)."""
    out = []
    for i, w in enumerate(text.replace("’", "'").split(" ")):
        lw = w.lower()
        core = re.sub(r"[^a-zà-ÿ]", "", lw)
        if ROMAN.match(w) and w.isupper() and len(w) > 1:
            out.append(w)
        elif core in KEEP:
            out.append(w.upper())
        elif (i or first_lower) and (lw in LOW or re.match(r"^[dl]'", lw) and len(lw) > 2 and False):
            out.append(lw)
        else:
            w2 = re.sub(r"(^|[-('/\"])([a-zà-ÿ])", lambda m: m.group(1) + m.group(2).upper(), lw)
            w2 = re.sub(r"^([DL])'", lambda m: m.group(1).lower() + "'", w2) if (i or first_lower) else w2
            out.append(w2)
    return " ".join(out)


def clean_name(raw):
    """« PHCIE STE MARIE D’ADJAME » → « Pharmacie Ste Marie d'Adjamé »… (casse lisible, sans mention (GRDE) ni (NLLE))."""
    n = re.sub(r"\((?:GRDE|GDE|GRANDE|NLLE|NVLLE|NOUVELLE|NOUVEAU)\)", "", raw, flags=re.I)
    n = re.sub(r"\bSARL\.?\s*U?\.?$", "", n.strip(), flags=re.I)
    n = re.sub(r"^PHCIE\.?\s*", "", n.strip(), flags=re.I)
    n = " ".join(n.replace("’", "'").split()).strip(" -–/.,")
    return "Pharmacie " + nice(n, first_lower=True)


def split_entry(text):
    """Texte d'une pharmacie → (nom, téléphones, adresse). Le nom du pharmacien (M., MME, MLLE…) est retiré."""
    t = " ".join(text.replace("–", "-").replace("—", "-").split())
    # Nom : jusqu'au premier « / », « - TEL » ou au nom du pharmacien.
    m = re.match(r"(PHCIE\b.*?)(?=\s*/|\s+-+\s*TEL|\s+TEL\b|\s+(?:M|MME|MLLE|DR)\.?\s+[A-Z])", t, re.I)
    name = (m.group(1) if m else t.split("/")[0]).strip()
    phones = []
    for p in PHONE.findall(t):
        d = re.sub(r"\D", "", p)
        f = " ".join(d[i:i + 2] for i in range(0, 10, 2))
        if f not in phones:
            phones.append(f)
    # Adresse : ce qui suit le dernier téléphone (ou le nom s'il n'y en a pas).
    last = None
    for last in PHONE.finditer(t):
        pass
    rest = t[last.end():] if last else t[len(name):]
    if not last:
        rest = re.sub(r"^\s*/?\s*(?:M|MME|MLLE|DR)\.?\s+[^/]*", "", rest)
    rest = re.sub(r"^[\s/\-.,]*(?:\d{2}\s\d{2}[\s/]*)*", "", rest)  # bouts de numéros (« /12 60 »)
    address = re.sub(r"(?:\s*/\s*)+", " / ", rest).strip(" /-.,\"'")
    return clean_name(name), phones, nice(address)


def parse_pdf(path, interior):
    """Lit un PDF de garde. Rend [(début, fin, {zone, commune, name, phones, address, h24})]."""
    out = []
    week = None
    year = None
    h24 = True
    section = zone = city = None
    cur = None

    def flush():
        nonlocal cur
        if cur and week:
            name, phones, address = split_entry(cur["text"])
            out.append((week[0], week[1], {
                "name": name, "commune": cur["commune"], "zone": cur["zone"], "phones": phones,
                "address": address, "h24": cur["h24"]}))
        cur = None

    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            for line in page.extract_text_lines(return_chars=True):
                text = line["text"].strip()
                up = plain(text)
                size = max(c["size"] for c in line["chars"])
                if up.startswith("TOUR DE GARDE"):
                    m = re.search(r"(\d{4})", up)
                    year = int(m.group(1)) if m else year
                    continue
                if up.startswith("SEMAINE DU"):
                    w = week_of(text, year)
                    if w and w[:2] != week:
                        flush()
                        week = w[:2]
                        section = zone = city = None
                    h24 = True
                    continue
                # Petites villes (« SOUS SECTION AZAGUIE ») : une pharmacie par période, avec ses propres dates.
                m = re.match(r"SOUS[- ]SECTION\s+(?:D[EU]S?\s+|D'\s*)?(.+)", up)
                if interior and m:
                    flush()
                    city = nice(m.group(1).strip(" :"))
                    week = None
                    h24 = True
                    continue
                w = week_of(text, year, anchored=True) if interior else None
                if w:
                    flush()
                    week = w[:2]
                    text = text[w[2]:].strip() if len(plain(text[:w[2]])) == w[2] else re.sub(r"^.*?:", "", text).strip()
                    up = plain(text)
                    if not text:
                        continue
                if up.startswith("PERMANENCE"):
                    flush()
                    h24 = "24" in up
                    continue
                words = text.split()
                if "PHCIE" in [plain(w).strip(".") for w in words]:
                    flush()
                    i = [plain(w).strip(".") for w in words].index("PHCIE")
                    if interior and i > 0:
                        city = nice(" ".join(words[:i]))
                        h24 = True  # nouvelle ville : 24 h/24 jusqu'à la mention contraire
                    elif interior and line["x0"] < 60 and i == 0:
                        pass
                    cur = {"text": " ".join(words[i:]), "h24": h24,
                           "commune": city if interior else (section or zone),
                           "zone": city if interior else (zone or section)}
                    continue
                # Titre de commune / quartier (Abidjan) : centré, en gras, plus grand.
                if not interior and line["x0"] > 100 and size >= 9.6 and "TEL" not in up:
                    flush()
                    t = text.strip()
                    m = re.match(r"(?i)SECTION\s+(?:D[EU]S?\s+|D['’]\s*)(.+)", t)
                    if m:
                        section = nice(m.group(1).strip())
                        zone = section
                    else:
                        zone = nice(t)
                        if section is None:
                            section = zone
                    continue
                if interior and line["x0"] < 60 and size >= 9.6:
                    continue  # mention en travers de la page
                if cur:
                    cur["text"] += " / " + text if not re.match(r"^[/\d]", text) else " " + text
    flush()
    return out


# ---------------------------------------------------------------- 3. position (OpenStreetMap)

STOP = {"PHARMACIE", "PHARMACIEN", "PHARMARCIE", "PARMACIE", "SARL", "PHCIE", "DE", "DU", "DES", "LA", "LE", "LES", "L", "D", "ET", "GRANDE", "NOUVELLE", "NLLE"}
SYN = {"STE": "SAINTE", "ST": "SAINT", "STS": "SAINTS", "NVLLE": "NOUVELLE", "NTRE": "NOTRE", "N.D": "NOTRE DAME"}


def tokens(name):
    t = re.sub(r"[^A-Z0-9 ]", " ", plain(name).replace("'", " "))
    out = []
    for w in t.split():
        w = SYN.get(w, w)
        if w not in STOP:
            out.extend(w.split())
    return out


def overpass(q):
    for url in OVERPASS:
        try:
            data = urllib.parse.urlencode({"data": q}).encode()
            req = urllib.request.Request(url, data=data, headers={"User-Agent": "Repere-donnees/1.0"})
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.load(r)["elements"]
        except Exception as e:  # noqa: BLE001
            print(f"  Overpass {url} : {e}", file=sys.stderr)
    return None


def dist_km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


PAGES = os.environ.get("REPERE_DATA", "https://repereapps.github.io/repere-donnees/ci")


def osm_index():
    """Pharmacies et lieux habités d'OpenStreetMap : fichiers préparés chaque lundi par prepare_data.py,
    sinon Overpass. Rend ([{id, name, lat, lng, tok}], {NOM: (lat, lng, rang)}) ou None."""
    pharmacies, places, names = [], {}, {}
    try:
        for p in json.loads(get(f"{PAGES}/pharmacies.json", tries=2)):
            if p.get("n"):
                pharmacies.append({"id": p["id"].replace("osm-", ""), "name": p["n"], "lat": p["lat"], "lng": p["lng"]})
        for name, v in json.loads(get(f"{PAGES}/places.json", tries=2)).items():
            places[plain(name).replace("-", " ")] = tuple(v)
            names[plain(name).replace("-", " ")] = name
    except Exception as e:  # noqa: BLE001
        print(f"  fichiers Repère indisponibles ({e}) : Overpass", file=sys.stderr)
        pharmacies, places = [], {}
        els = overpass("""[out:json][timeout:170];area["ISO3166-1"="CI"][admin_level=2]->.ci;
(nwr["amenity"="pharmacy"](area.ci);nwr["healthcare"="pharmacy"](area.ci);
 node["place"~"^(city|town|village|suburb|quarter|neighbourhood)$"](area.ci););out center tags;""")
        if els is None:
            return None
        rank_of = {"city": 0, "town": 1, "suburb": 2, "village": 3, "quarter": 4, "neighbourhood": 5}
        for e in els:
            tg = e.get("tags", {})
            lat = e.get("lat", e.get("center", {}).get("lat"))
            lng = e.get("lon", e.get("center", {}).get("lon"))
            if lat is None or not tg.get("name"):
                continue
            if "place" in tg:
                k = plain(tg["name"]).replace("-", " ")
                r = rank_of[tg["place"]]
                if k not in places or r < places[k][2]:
                    places[k] = (lat, lng, r)
                    names[k] = tg["name"]
            else:
                pharmacies.append({"id": f"{e['type']}{e['id']}", "name": tg["name"], "lat": lat, "lng": lng})
    for p in pharmacies:
        p["tok"] = set(tokens(p["name"]))
    print(f"  OpenStreetMap : {len(pharmacies)} pharmacies, {len(places)} lieux")
    return pharmacies, places, names


ABIDJAN = (5.345, -4.02)
# Centres des communes d'Abidjan (OpenStreetMap n'en fait pas toujours des points).
COMMUNES = {
    "ABOBO": (5.4263, -4.0202), "ADJAME": (5.3570, -4.0236), "ATTECOUBE": (5.3420, -4.0420),
    "COCODY": (5.3574, -3.9949), "KOUMASSI": (5.2990, -3.9530), "MARCORY": (5.3030, -3.9820),
    "PLATEAU": (5.3230, -4.0200), "PORT BOUET": (5.2560, -3.9260), "TREICHVILLE": (5.2930, -4.0050),
    "YOPOUGON": (5.3352, -4.0758), "ANYAMA": (5.4930, -4.0520), "BINGERVILLE": (5.3550, -3.8850),
    "SONGON": (5.3170, -4.2580),
}


def place_of(p, places, interior):
    """Centre approximatif du quartier, de la commune ou de la ville (à Abidjan : dans le district seulement)."""
    for k in (p.get("zone"), p.get("commune")):
        if k:
            v = places.get(plain(k).replace("-", " "))
            if v and (interior or dist_km(ABIDJAN, v[:2]) < 30):
                return v[:2]
    if not interior:
        for k in (p.get("zone"), p.get("commune")):
            for name, c in COMMUNES.items():
                if k and name in plain(k).replace("-", " "):
                    return c
    return None


def locate(p, idx, interior):
    pharmacies, places = idx[0], idx[1]
    tok = set(tokens(p["name"]))
    if not tok:
        return None
    center = place_of(p, places, interior) or (None if interior else ABIDJAN)
    best = None
    for o in pharmacies:
        ot = o["tok"]
        common = tok & ot
        if not common:
            continue
        score = len(common) / len(tok | ot)
        # Même nom : tous les mots de l'un se retrouvent dans l'autre (« St Uriel » ~ « St Uriel de Pailler »),
        # et au moins deux mots en commun quand les noms diffèrent (« Ste Marie de la Celle » ≠ « Sainte Marie »).
        if not (tok == ot or ((tok <= ot or ot <= tok) and len(common) >= min(2, len(tok), len(ot)) and score >= 0.5)):
            continue
        if tok != ot and len(common) < 2 and len(tok | ot) > 1:
            continue
        if {"SAINT", "SAINTE", "SAINTS"} & (tok ^ ot):  # « Ste Anne Abobo Baoulé » ≠ « Abobo Baoulé »
            continue
        d = dist_km(center, (o["lat"], o["lng"])) if center else None
        if d is not None and d > (10 if interior else 8):
            continue
        key = (score, -(d or 0))
        if not best or key > best[0]:
            best = (key, o)
    return best[1] if best else None


# ---------------------------------------------------------------- 4. assemblage

def main(out_path):
    today = dt.date.today()
    old = {}
    if os.path.exists(out_path):
        try:
            for p in json.load(open(out_path, encoding="utf-8")).get("pharmacies", []):
                if p.get("lat") is not None and not p.get("approx"):
                    old[(p["name"], plain(p.get("zone") or ""))] = (p["lat"], p["lng"], p.get("osm"))
        except Exception:  # noqa: BLE001
            pass

    rows, sources = [], []
    for title, files, url in latest_rosters():
        print(f"{title} : {[f[0] for f in files]}")
        for fname, furl in files:
            interior = "INTERIEUR" in plain(fname)
            data = get(furl, referer=url)
            tmp = f"/tmp/garde-{abs(hash(furl))}.pdf"
            open(tmp, "wb").write(data)
            got = parse_pdf(tmp, interior)
            os.remove(tmp)
            print(f"  {fname} : {len(got)} lignes")
            sources.append(fname)
            rows += [(s, e, {**p, "region": "interieur" if interior else "abidjan"}) for s, e, p in got]

    # Semaines qui ne sont pas terminées ; le mois le plus récent l'emporte en cas de doublon.
    weeks = {}
    for s, e, p in rows:
        if e >= today:
            weeks.setdefault((s, e), []).append(p)
    if not weeks:
        sys.exit("Aucune semaine en cours dans les PDF : rien n'est publié.")
    for (s, e), ps in weeks.items():
        ab = sum(1 for p in ps if p["region"] == "abidjan")
        print(f"  semaine {s} → {e} : {len(ps)} pharmacies dont {ab} à Abidjan")
        if ab and ab < 60:
            sys.exit(f"Semaine {s} : seulement {ab} pharmacies à Abidjan, le PDF a sans doute changé de forme.")

    idx = osm_index()
    found = 0
    pharmacies = []
    for (s, e), ps in sorted(weeks.items()):
        seen = set()
        for p in ps:
            k = (p["name"], p["zone"], p["region"])
            if k in seen:
                continue
            seen.add(k)
            o = locate(p, idx, p["region"] == "interieur") if idx else None
            item = {"from": s.isoformat(), "to": e.isoformat(), **p}
            for k in ("commune", "zone"):  # orthographe d'OpenStreetMap (avec les accents) quand on la connaît
                if p.get(k) and idx and plain(p[k]).replace("-", " ") in idx[2]:
                    item[k] = idx[2][plain(p[k]).replace("-", " ")]
            if o:
                item.update(lat=round(o["lat"], 6), lng=round(o["lng"], 6), osm=o["id"])
            elif (p["name"], plain(p["zone"] or "")) in old:
                la, lo, oid = old[(p["name"], plain(p["zone"] or ""))]
                item.update(lat=la, lng=lo, osm=oid)
            elif idx and (c := place_of(p, idx[1], p["region"] == "interieur")):
                # Pas sur la carte : centre du quartier ou de la ville, signalé comme approximatif.
                item.update(lat=round(c[0], 5), lng=round(c[1], 5), approx=True)
            if "lat" in item and not item.get("approx"):
                found += 1
            pharmacies.append(item)
    print(f"Placées sur la carte : {found}/{len(pharmacies)}, à peu près (quartier ou ville) : "
          f"{sum(1 for p in pharmacies if p.get('approx'))}")

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    doc = {
        "source": "UNPPCI (unppci.org), tour de garde officiel",
        "generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "files": sources,
        "weeks": [{"start": s.isoformat(), "end": e.isoformat()} for s, e in sorted(weeks)],
        "pharmacies": pharmacies,
    }
    json.dump(doc, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"Écrit : {out_path} ({os.path.getsize(out_path) // 1024} Ko)")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "garde/ci.json")
