#!/usr/bin/env python3
"""
Repère : complète les lieux d'OpenStreetMap (préparés par prepare_data.py) avec Overture Maps,
pour les restaurants, maquis, bars, cafés et boulangeries.

Overture Maps (https://overturemaps.org) publie chaque mois une base de lieux libre (licence
CDLA-Permissive-2.0, mention « © Overture Maps Foundation ») : téléphone, page Facebook ou site,
adresse en mots, type de cuisine. Pas d'horaires.

  - Un lieu déjà dans OpenStreetMap (même famille, à moins de 80 m, nom proche) gagne le téléphone,
    le site et le type de cuisine s'il ne les avait pas.
  - Un lieu absent d'OpenStreetMap est ajouté (sauf s'il est fermé ou trop douteux).
  - Chaque lieu reçoit « k » : le type en français (« Maquis », « Restaurant africain », « Pizzeria »…).

Lancement : python overture_lieux.py site/ci 4.2 -8.7 10.8 -2.4 CI
Dépendance : pip install duckdb
"""
import glob
import json
import math
import os
import re
import sys
import unicodedata
import urllib.request

import duckdb

CELL = 0.1
BUCKET = "https://overturemaps-us-west-2.s3.amazonaws.com"
MIN_CONFIDENCE = 0.4

# Catégories Overture → (catégorie Repère, type affiché).
KINDS = {
    "restaurant": ("food", "Restaurant"),
    "african_restaurant": ("food", "Restaurant africain"),
    "ivorian_restaurant": ("food", "Maquis"),
    "senegalese_restaurant": ("food", "Restaurant sénégalais"),
    "west_african_restaurant": ("food", "Restaurant africain"),
    "barbecue_restaurant": ("food", "Grillades"),
    "bar_and_grill_restaurant": ("food", "Grillades"),
    "seafood_restaurant": ("food", "Poissons et fruits de mer"),
    "fish_restaurant": ("food", "Poissons et fruits de mer"),
    "pizza_restaurant": ("food", "Pizzeria"),
    "french_restaurant": ("food", "Restaurant français"),
    "italian_restaurant": ("food", "Restaurant italien"),
    "lebanese_restaurant": ("food", "Restaurant libanais"),
    "middle_eastern_restaurant": ("food", "Restaurant libanais"),
    "chinese_restaurant": ("food", "Restaurant chinois"),
    "asian_restaurant": ("food", "Restaurant asiatique"),
    "japanese_restaurant": ("food", "Restaurant japonais"),
    "sushi_restaurant": ("food", "Sushis"),
    "indian_restaurant": ("food", "Restaurant indien"),
    "moroccan_restaurant": ("food", "Restaurant marocain"),
    "mexican_restaurant": ("food", "Restaurant mexicain"),
    "brazilian_restaurant": ("food", "Restaurant brésilien"),
    "burger_restaurant": ("food", "Burgers"),
    "chicken_restaurant": ("food", "Poulet"),
    "chicken_wings_restaurant": ("food", "Poulet"),
    "fast_food_restaurant": ("food", "Fast-food"),
    "sandwich_shop": ("food", "Sandwichs"),
    "breakfast_and_brunch_restaurant": ("food", "Petit-déjeuner"),
    "buffet_restaurant": ("food", "Buffet"),
    "steakhouse": ("food", "Grillades"),
    "vegetarian_restaurant": ("food", "Végétarien"),
    "vegan_restaurant": ("food", "Végétarien"),
    "food_court": ("food", "Restauration"),
    "food_stand": ("food", "Restauration rapide"),
    "food_truck": ("food", "Restauration rapide"),
    "food_and_drink": ("food", "Restauration"),
    "bakery": ("food", "Boulangerie"),
    "patisserie_cake_shop": ("food", "Pâtisserie"),
    "ice_cream_shop": ("food", "Glacier"),
    "cafe": ("bar", "Café"),
    "coffee_shop": ("bar", "Café"),
    "tea_room": ("bar", "Salon de thé"),
    "bar": ("bar", "Bar"),
    "cocktail_bar": ("bar", "Bar à cocktails"),
    "lounge": ("bar", "Lounge"),
    "pub": ("bar", "Pub"),
    "wine_bar": ("bar", "Bar à vins"),
    "beer_bar": ("bar", "Bar"),
    "night_club": ("bar", "Boîte de nuit"),
    "dance_club": ("bar", "Boîte de nuit"),
}
FAMILY = {"food": "eat", "bar": "eat"}  # un maquis-bar peut être noté l'un ou l'autre : même famille

# Type tiré d'OpenStreetMap (étiquette cuisine) quand le nom ou la base ne le donnent pas.
OSM_CUISINE = {
    "african": "Restaurant africain", "ivorian": "Maquis", "regional": "Cuisine locale", "pizza": "Pizzeria",
    "burger": "Burgers", "chicken": "Poulet", "fish": "Poissons et fruits de mer", "seafood": "Poissons et fruits de mer",
    "french": "Restaurant français", "italian": "Restaurant italien", "lebanese": "Restaurant libanais",
    "chinese": "Restaurant chinois", "asian": "Restaurant asiatique", "japanese": "Restaurant japonais",
    "sushi": "Sushis", "indian": "Restaurant indien", "grill": "Grillades", "barbecue": "Grillades",
    "coffee_shop": "Café", "sandwich": "Sandwichs", "ice_cream": "Glacier", "kebab": "Kebab", "shawarma": "Chawarma",
}


def plain(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9 ]", " ", s)


STOP = {"restaurant", "resto", "maquis", "bar", "le", "la", "les", "de", "du", "des", "chez", "l", "d", "et", "cafe", "lounge", "snack"}


def tokens(name):
    return {w for w in plain(name).split() if w not in STOP and len(w) > 1}


def similar(a, b):
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return plain(a).strip() == plain(b).strip()
    inter = ta & tb
    return len(inter) / len(ta | tb) >= 0.5 or (inter and (ta <= tb or tb <= ta))


def dist_m(a_lat, a_lng, b_lat, b_lng):
    la1, lo1, la2, lo2 = map(math.radians, (a_lat, a_lng, b_lat, b_lng))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12742000 * math.asin(math.sqrt(h))


def cell(lat, lng):
    return f"{math.floor(lat / CELL)}_{math.floor(lng / CELL)}"


def latest_release():
    xml = urllib.request.urlopen(f"{BUCKET}/?list-type=2&prefix=release/&delimiter=/", timeout=60).read().decode()
    rels = sorted(re.findall(r"<Prefix>release/([0-9][^<]*)/</Prefix>", xml))
    return rels[-1]


def nice_phone(p):
    d = re.sub(r"[^\d+]", "", p or "")
    if d.startswith("+225") and len(d) == 14:
        r = d[4:]
        return "+225 " + " ".join(r[i:i + 2] for i in range(0, 10, 2))
    if d.startswith("+33") and len(d) == 12:
        r = d[3:]
        return "+33 " + r[0] + " " + " ".join(r[i:i + 2] for i in range(1, 9, 2))
    return p


def short_addr(a):
    """Adresse lisible : sans « Abidjan, Côte d'Ivoire » à la fin, coupée entre deux mots (80 signes au plus)."""
    a = re.sub(r"\s+", " ", a or "").strip(" ,")
    a = re.sub(r"(,\s*)?(abidjan\s*,?\s*)?c[oô]te d.?ivoire\s*$", "", a, flags=re.I).strip(" ,")
    if len(a) > 80:
        a = a[:80].rsplit(" ", 1)[0].rstrip(" ,") + "…"
    return a


def guess_kind(name, osm_cuisine=None):
    n = plain(name)
    if re.search(r"\bmaquis\b", n):
        return "Maquis"
    if re.search(r"\b(garbadrome|garba)\b", n):
        return "Garba"
    if re.search(r"\b(allocodrome|alloco)\b", n):
        return "Alloco"
    if re.search(r"\b(pizz)", n):
        return "Pizzeria"
    if re.search(r"\b(boulangerie|patisserie)\b", n):
        return "Boulangerie"
    if re.search(r"\b(dibiterie|choukouya|braise|grill)", n):
        return "Grillades"
    if re.search(r"\b(poisson|poissonnerie)\b", n):
        return "Poissons et fruits de mer"
    if osm_cuisine:
        for c in re.split(r"[;,]", osm_cuisine):
            if c.strip() in OSM_CUISINE:
                return OSM_CUISINE[c.strip()]
    return None


def main(out, s, w, n, e, country):
    release = latest_release()
    print(f"Overture {release}")
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2';")
    src = f"read_parquet('s3://overturemaps-us-west-2/release/{release}/theme=places/type=place/*', hive_partitioning=1)"
    cats = ", ".join(f"'{k}'" for k in KINDS)
    rows = con.execute(f"""
      select id, names."primary", taxonomy."primary", basic_category, confidence, phones, websites, socials,
             addresses[1].freeform, addresses[1].country, operating_status,
             (bbox.xmin + bbox.xmax) / 2, (bbox.ymin + bbox.ymax) / 2
        from {src}
       where bbox.xmin between {w} and {e} and bbox.ymin between {s} and {n}
         and (taxonomy."primary" in ({cats}) or basic_category in ({cats}))
    """).fetchall()
    print(f"  {len(rows)} lieux Overture (restauration) dans le rectangle")

    # Lieux OpenStreetMap déjà préparés, rangés par case.
    cells = {}
    for f in glob.glob(os.path.join(out, "pois", "*.json")):
        cells[os.path.basename(f)[:-5]] = json.load(open(f, encoding="utf-8"))

    # Type des lieux OpenStreetMap (nom « Maquis … », étiquette cuisine gardée dans « k » si présente).
    for items in cells.values():
        for p in items:
            if p["c"] in FAMILY and not p.get("k"):
                k = guess_kind(p.get("n", ""), p.pop("cu", None))
                if k:
                    p["k"] = k

    enriched = added = skipped = 0
    for oid, name, cat, basic, conf, phones, webs, socials, addr, ctry, status, lng, lat in rows:
        if not name or lat is None:
            continue
        if status and status != "open":
            skipped += 1
            continue
        if country and ctry and ctry.upper() != country:
            skipped += 1
            continue
        if (conf or 0) < MIN_CONFIDENCE:
            skipped += 1
            continue
        c, kind = KINDS.get(cat) or KINDS.get(basic) or (None, None)
        if not c:
            continue
        kind = guess_kind(name) or kind
        phone = nice_phone(phones[0]) if phones else None
        site = (webs or [None])[0] or (socials or [None])[0]
        # Même lieu déjà connu ? (même famille, à moins de 80 m, nom proche)
        key = cell(lat, lng)
        a, b = map(int, key.split("_"))
        twin = None
        for da in (-1, 0, 1):
            for db in (-1, 0, 1):
                for p in cells.get(f"{a + da}_{b + db}", []):
                    if FAMILY.get(p["c"]) != "eat" or not p.get("n"):
                        continue
                    if dist_m(lat, lng, p["lat"], p["lng"]) < 80 and similar(name, p["n"]):
                        twin = p
                        break
                if twin:
                    break
            if twin:
                break
        if twin:
            if phone and not twin.get("p"):
                twin["p"] = phone
            if site and not twin.get("w"):
                twin["w"] = site
            if kind and (not twin.get("k") or twin["k"] in ("Restaurant", "Bar")):
                twin["k"] = kind
            if addr and not twin.get("a") and not addr.strip().startswith("http"):
                twin["a"] = short_addr(addr)
            enriched += 1
        else:
            r = {"id": f"ov-{oid}", "c": c, "lat": round(lat, 6), "lng": round(lng, 6), "n": name.strip()}
            if phone:
                r["p"] = phone
            if site:
                r["w"] = site
            if kind:
                r["k"] = kind
            if addr and not addr.strip().startswith("http"):
                r["a"] = short_addr(addr)
            cells.setdefault(key, []).append(r)
            added += 1
    print(f"  enrichis : {enriched}, ajoutés : {added}, écartés (fermés, hors pays, douteux) : {skipped}")

    total = 0
    for k, items in cells.items():
        total += len(items)
        with open(os.path.join(out, "pois", f"{k}.json"), "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, separators=(",", ":"))
    meta_path = os.path.join(out, "meta.json")
    meta = json.load(open(meta_path, encoding="utf-8"))
    meta["pois"] = total
    meta["poiCells"] = sorted(cells)
    meta["overture"] = release
    meta["source"] = "© contributeurs OpenStreetMap (ODbL) ; lieux complétés par © Overture Maps Foundation (CDLA-Permissive-2.0)"
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    out, s, w, n, e = sys.argv[1], *map(float, sys.argv[2:6])
    main(out, s, w, n, e, sys.argv[6] if len(sys.argv) > 6 else None)
