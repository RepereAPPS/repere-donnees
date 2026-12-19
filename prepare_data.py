#!/usr/bin/env python3
"""
Repère : prépare les données OpenStreetMap d'un pays pour l'application (sans serveur à nous).

Entrée : un extrait .osm.pbf (ex. https://download.geofabrik.de/africa/ivory-coast/ivory-coast-latest.osm.pbf)
Sortie (dossier) :
  meta.json                    date des données, nombre de lieux, taille des cases
  pois/<case>.json             lieux utiles (pharmacies, restaurants, stations…) avec horaires et téléphones
  road/<case>.json             feux, stops, cédez-le-passage et radars
  pharmacies.json, places.json toutes les pharmacies, villes et quartiers (pour les pharmacies de garde)
Une « case » fait 0,1° × 0,1° (environ 11 km) ; son nom est « <lat×10>_<lng×10> » arrondis vers le bas,
ex. « 53_-41 » pour Abidjan-Plateau. L'appli ne télécharge que les cases dont elle a besoin.

Lancement : python3 prepare_data.py ci.osm.pbf sortie/ "Côte d'Ivoire"
Dépendance : pip install osmium
"""
import json
import math
import os
import sys
import time
from collections import defaultdict

import osmium

CELL = 0.1


def cell(lat, lng):
    return f"{math.floor(lat / CELL)}_{math.floor(lng / CELL)}"


def category(t):
    """Catégorie Repère d'un objet OSM (mêmes clés que l'appli : src/lib/nearby.ts), ou None."""
    a = t.get("amenity")
    if a in ("restaurant", "fast_food", "food_court"):
        return "food"
    if a in ("bar", "cafe", "pub", "biergarten"):
        return "bar"
    if a == "pharmacy" or t.get("healthcare") == "pharmacy":
        return "pharmacy"
    if a == "fuel":
        return "fuel"
    if a in ("bank", "atm", "bureau_de_change"):
        return "bank"
    if a in ("hospital", "clinic", "doctors") or t.get("healthcare") in ("hospital", "clinic", "centre"):
        return "health"
    if a == "parking":
        return "parking"
    if t.get("shop") in ("supermarket", "convenience", "mall", "department_store"):
        return "shop"
    if t.get("tourism") in ("hotel", "guest_house", "motel", "hostel"):
        return "hotel"
    return None


# Valeurs exactes reconnues par category() : le tri rapide ne laisse passer que celles-ci
# (sinon des millions de bancs, poubelles, etc. passeraient par Python pour la France).
POI_TAGS = [
    ("amenity", v)
    for v in (
        "restaurant", "fast_food", "food_court", "bar", "cafe", "pub", "biergarten", "pharmacy", "fuel",
        "bank", "atm", "bureau_de_change", "hospital", "clinic", "doctors", "parking",
    )
] + [("healthcare", v) for v in ("pharmacy", "hospital", "clinic", "centre")] + [
    ("shop", v) for v in ("supermarket", "convenience", "mall", "department_store")
] + [("tourism", v) for v in ("hotel", "guest_house", "motel", "hostel")]

# Villes, communes et quartiers (pour placer les pharmacies de garde : voir garde_ci.py).
PLACE_RANK = {"city": 0, "town": 1, "suburb": 2, "village": 3, "quarter": 4, "neighbourhood": 5}

ROAD = {"traffic_signals": "feu", "stop": "stop", "give_way": "cedez", "speed_camera": "radar"}
# Ralentisseurs (dos-d'âne, coussins, plateaux) : très nombreux à Abidjan, annoncés pendant le guidage.
BUMPS = {"bump", "hump", "table", "cushion", "yes", "rumble_strip", "dip"}


def poi_record(kind, oid, t, lat, lng, cat):
    r = {"id": f"osm-{kind}{oid}", "c": cat, "lat": round(lat, 6), "lng": round(lng, 6)}
    name = t.get("name") or t.get("brand") or t.get("operator")
    if name:
        r["n"] = name
    if t.get("opening_hours"):
        r["h"] = t["opening_hours"]
    phone = t.get("phone") or t.get("contact:phone") or t.get("contact:mobile")
    if phone:
        r["p"] = phone
    web = t.get("website") or t.get("contact:website")
    if web:
        r["w"] = web
    street = t.get("addr:street")
    if street:
        hn = t.get("addr:housenumber")
        street = f"{hn} {street}" if hn else street
    if cat in ("food", "bar") and t.get("cuisine"):
        r["cu"] = t["cuisine"]  # transformé en type lisible (« k ») par overture_lieux.py
    addr = ", ".join(x for x in (street, t.get("addr:suburb") or t.get("addr:city")) if x)
    if addr:
        r["a"] = addr
    return r


class Handler(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.pois = defaultdict(list)
        self.road = defaultdict(list)
        self.n_pois = 0
        self.n_road = 0
        self.places = {}

    def node(self, n):
        t = {tag.k: tag.v for tag in n.tags}
        if not t or not n.location.valid():
            return
        if getattr(self, "places_pass", False):
            rank = PLACE_RANK.get(t.get("place"))
            if rank is not None and t.get("name"):
                k = t["name"]
                if k not in self.places or rank < self.places[k][2]:
                    self.places[k] = [round(n.location.lat, 5), round(n.location.lon, 5), rank]
            return
        lat, lng = n.location.lat, n.location.lon
        hw = t.get("highway")
        kind = ROAD.get(hw) or ("ralent" if hw == "speed_bump" or t.get("traffic_calming") in BUMPS else None)
        if kind and not getattr(self, "road_done", False):
            self.road[cell(lat, lng)].append({"k": kind, "lat": round(lat, 6), "lng": round(lng, 6)})
            self.n_road += 1
        cat = category(t) if getattr(self, "road_done", False) else None
        if cat:
            self.pois[cell(lat, lng)].append(poi_record("node", n.id, t, lat, lng, cat))
            self.n_pois += 1

    def way(self, w):
        t = {tag.k: tag.v for tag in w.tags}
        cat = category(t) if t else None
        if not cat:
            return
        pts = [(nd.location.lat, nd.location.lon) for nd in w.nodes if nd.location.valid()]
        if not pts:
            return
        lat = sum(p[0] for p in pts) / len(pts)
        lng = sum(p[1] for p in pts) / len(pts)
        self.pois[cell(lat, lng)].append(poi_record("way", w.id, t, lat, lng, cat))
        self.n_pois += 1


def write(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))


def main():
    src, out, country = sys.argv[1], sys.argv[2], (sys.argv[3] if len(sys.argv) > 3 else "")
    h = Handler()
    os.makedirs(out, exist_ok=True)
    # Le tri se fait dans la partie rapide (C++) d'osmium : Python ne voit que les objets utiles.
    # 1) Feux, stops, cédez-le-passage, radars, ralentisseurs (points seulement).
    h.apply_file(
        src,
        filters=[
            osmium.filter.EntityFilter(osmium.osm.NODE),
            osmium.filter.TagFilter(*[("highway", v) for v in ROAD], ("highway", "speed_bump"), *[("traffic_calming", v) for v in BUMPS]),
        ],
    )
    # 2) Lieux (points et bâtiments ; les positions des points sont gardées pour placer les bâtiments).
    h.road_done = True
    h.apply_file(
        src,
        locations=True,
        filters=[osmium.filter.TagFilter(*POI_TAGS)],
        # Index des positions sur disque : tient en mémoire même pour la France (~4 Go de données).
        idx="sparse_file_array," + os.path.join(out, ".positions.tmp"),
    )
    try:
        os.remove(os.path.join(out, ".positions.tmp"))
    except OSError:
        pass
    # 3) Villes et quartiers.
    h.places_pass = True
    h.apply_file(
        src,
        filters=[osmium.filter.EntityFilter(osmium.osm.NODE), osmium.filter.TagFilter(*[("place", v) for v in PLACE_RANK])],
    )
    os.makedirs(os.path.join(out, "pois"), exist_ok=True)
    os.makedirs(os.path.join(out, "road"), exist_ok=True)
    for k, v in h.pois.items():
        write(os.path.join(out, "pois", f"{k}.json"), v)
    for k, v in h.road.items():
        write(os.path.join(out, "road", f"{k}.json"), v)
    # Toutes les pharmacies et les lieux habités en deux fichiers (lus par garde_ci.py).
    write(os.path.join(out, "pharmacies.json"), [p for v in h.pois.values() for p in v if p["c"] == "pharmacy"])
    write(os.path.join(out, "places.json"), h.places)
    write(
        os.path.join(out, "meta.json"),
        {
            "country": country,
            "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "cell": CELL,
            "pois": h.n_pois,
            "road": h.n_road,
            "poiCells": sorted(h.pois.keys()),
            "roadCells": sorted(h.road.keys()),
            "source": "© contributeurs OpenStreetMap, licence ODbL",
        },
    )
    print(f"{h.n_pois} lieux dans {len(h.pois)} cases, {h.n_road} feux/stops/radars dans {len(h.road)} cases")


if __name__ == "__main__":
    main()
