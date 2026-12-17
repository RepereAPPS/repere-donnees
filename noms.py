#!/usr/bin/env python3
"""
Repère : index de recherche par nom pour la Côte d'Ivoire (commerces, bureaux, églises, écoles, services,
rues…), en plus des lieux intégrés à l'application.

Sources :
  - Overture Maps (https://overturemaps.org, CDLA-Permissive-2.0, « © Overture Maps Foundation ») :
    tous les lieux nommés, ouverts et assez sûrs ;
  - OpenStreetMap (© contributeurs, ODbL) : noms des rues (un point par rue et par quartier).

Sortie : <dossier>/noms/<case>.json, une case de 0,5° (~55 km), lignes [nom, lat, lng, type, quartier].
Lancement : python noms.py ci.osm.pbf site/ci 4.2 -8.7 10.8 -2.4 CI
Dépendances : pip install duckdb osmium
"""
import glob
import json
import math
import os
import re
import sys
import urllib.request
from collections import defaultdict

import duckdb
import osmium

TILE = 0.5
BUCKET = "https://overturemaps-us-west-2.s3.amazonaws.com"

# Catégories Overture les plus courantes → mot français affiché sous le nom.
LABEL = {
    "restaurant": "Restaurant", "bar": "Bar", "cafe": "Café", "hotel": "Hôtel", "shopping": "Commerce",
    "fashion_and_apparel_store": "Vêtements", "food_and_beverage_store": "Alimentation", "grocery_store": "Alimentation",
    "supermarket": "Supermarché", "pharmacy_and_drug_store": "Pharmacie", "hospital": "Hôpital", "clinic": "Clinique",
    "doctor": "Médecin", "dentist": "Dentiste", "wellness_service": "Bien-être", "personal_or_beauty_service": "Beauté",
    "real_estate_service": "Immobilier", "professional_service": "Services", "corporate_or_business_office": "Bureaux",
    "financial_service": "Finance", "bank": "Banque", "atm": "Distributeur", "insurance_service": "Assurance",
    "christian_place_of_worship": "Église", "religious_organization": "Lieu de culte", "mosque": "Mosquée",
    "place_of_learning": "École", "school": "École", "college_university": "Université", "event_or_party_service": "Événements",
    "home_service": "Services maison", "hardware_home_and_garden_store": "Quincaillerie", "electronics_store": "Électronique",
    "automotive_service": "Garage", "car_dealer": "Concession auto", "gas_station": "Station-service",
    "technical_service": "Dépannage", "building_or_construction_service": "BTP", "government_office": "Administration",
    "police_station": "Police", "embassy": "Ambassade", "park": "Parc", "sports_and_fitness_instruction": "Sport",
    "gym": "Salle de sport", "travel_service": "Voyages", "transportation_service": "Transport", "bus_station": "Gare routière",
    "parking": "Parking", "night_club": "Boîte de nuit", "lounge": "Lounge", "bakery": "Boulangerie",
}
HIGHWAYS = {"motorway", "trunk", "primary", "secondary", "tertiary", "residential", "unclassified", "living_street", "pedestrian", "service"}


def tile(lat, lng):
    return f"{math.floor(lat / TILE)}_{math.floor(lng / TILE)}"


def latest_release():
    xml = urllib.request.urlopen(f"{BUCKET}/?list-type=2&prefix=release/&delimiter=/", timeout=60).read().decode()
    return sorted(re.findall(r"<Prefix>release/([0-9][^<]*)/</Prefix>", xml))[-1]


def short(a):
    a = re.sub(r"\s+", " ", a or "").strip(" ,")
    a = re.sub(r"(,\s*)?(abidjan\s*,?\s*)?c[oô]te d.?ivoire\s*$", "", a, flags=re.I).strip(" ,")
    return a[:60].rsplit(" ", 1)[0] if len(a) > 60 else a


class Streets(osmium.SimpleHandler):
    """Un point par rue nommée (milieu de la voie) ; les tronçons d'une même rue à moins de 400 m sont fusionnés."""

    def __init__(self, box):
        super().__init__()
        self.box = box
        self.rows = []
        self.seen = defaultdict(list)

    def way(self, w):
        if w.tags.get("highway") not in HIGHWAYS or "name" not in w.tags:
            return
        pts = [(n.location.lat, n.location.lon) for n in w.nodes if n.location.valid()]
        if not pts:
            return
        lat, lng = pts[len(pts) // 2]
        s, wst, n, e = self.box
        if not (s <= lat <= n and wst <= lng <= e):
            return
        name = w.tags["name"].strip()
        key = name.lower()
        for la, lo in self.seen[key]:
            if abs(la - lat) < 0.004 and abs(lo - lng) < 0.004:
                return
        self.seen[key].append((lat, lng))
        self.rows.append([name, round(lat, 5), round(lng, 5), "street", ""])


def main(pbf, out, s, w, n, e, country):
    tiles = defaultdict(list)

    # 1) Rues nommées (OpenStreetMap).
    h = Streets((s, w, n, e))
    h.apply_file(pbf, locations=True, filters=[osmium.filter.EntityFilter(osmium.osm.WAY), osmium.filter.KeyFilter("highway")])
    for r in h.rows:
        tiles[tile(r[1], r[2])].append(r)
    print(f"  rues : {len(h.rows)}")

    # 2) Lieux nommés (Overture Maps).
    rel = latest_release()
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2';")
    src = f"read_parquet('s3://overturemaps-us-west-2/release/{rel}/theme=places/type=place/*', hive_partitioning=1)"
    rows = con.execute(f"""
      select names."primary", basic_category, taxonomy."primary", confidence, operating_status,
             addresses[1].freeform, addresses[1].locality, addresses[1].country,
             (bbox.ymin + bbox.ymax) / 2, (bbox.xmin + bbox.xmax) / 2
        from {src}
       where bbox.xmin between {w} and {e} and bbox.ymin between {s} and {n}
    """).fetchall()
    kept = 0
    for name, basic, cat, conf, status, freeform, locality, ctry, lat, lng in rows:
        if not name or lat is None or (conf or 0) < 0.35 or (status and status != "open"):
            continue
        if country and ctry and ctry.upper() != country:
            continue
        label = LABEL.get(cat) or LABEL.get(basic) or ""
        area = short(locality or freeform or "")
        if area.startswith("http"):
            area = ""
        tiles[tile(lat, lng)].append([name.strip()[:80], round(lat, 5), round(lng, 5), label, area])
        kept += 1
    print(f"  lieux Overture : {kept} (sur {len(rows)})")

    # 3) Lieux déjà préparés pour la carte (OpenStreetMap + Overture : pharmacies, stations, restaurants…).
    POI_LABEL = {"food": "Restaurant", "bar": "Maquis / bar", "pharmacy": "Pharmacie", "fuel": "Station-service",
                 "bank": "Banque", "health": "Santé", "parking": "Parking", "shop": "Commerce", "hotel": "Hôtel"}
    added = 0
    for f in glob.glob(os.path.join(out, "pois", "*.json")):
        for p in json.load(open(f, encoding="utf-8")):
            if not p.get("n") or p["id"].startswith("ov-"):
                continue  # les lieux Overture y sont déjà
            tiles[tile(p["lat"], p["lng"])].append([p["n"][:80], p["lat"], p["lng"], p.get("k") or POI_LABEL.get(p["c"], ""), short(p.get("a", ""))])
            added += 1
    print(f"  lieux de la carte : {added}")

    os.makedirs(os.path.join(out, "noms"), exist_ok=True)
    for k, v in tiles.items():
        with open(os.path.join(out, "noms", f"{k}.json"), "w", encoding="utf-8") as f:
            json.dump(v, f, ensure_ascii=False, separators=(",", ":"))
    meta_path = os.path.join(out, "meta.json")
    meta = json.load(open(meta_path, encoding="utf-8"))
    meta["nomsTile"] = TILE
    meta["nomsTiles"] = sorted(tiles)
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, separators=(",", ":"))
    print(f"  {len(tiles)} cases écrites")


if __name__ == "__main__":
    pbf, out, s, w, n, e = sys.argv[1], sys.argv[2], *map(float, sys.argv[3:7])
    main(pbf, out, s, w, n, e, sys.argv[7] if len(sys.argv) > 7 else None)
