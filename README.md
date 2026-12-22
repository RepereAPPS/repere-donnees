# Données Repère

Fichiers préparés chaque semaine pour l'application Repère à partir d'OpenStreetMap
(extrait Geofabrik), par case de 0,1° : lieux utiles (`pois/`) et feux, stops, radars, ralentisseurs (`road/`).

Données © contributeurs OpenStreetMap, disponibles sous licence ODbL
(https://www.openstreetmap.org/copyright).

## Pharmacies de garde (Côte d'Ivoire)

`garde/ci.json` : pharmacies de garde d'Abidjan et des villes de l'intérieur, semaine en cours et semaines à venir.
Source : le tour de garde officiel publié chaque mois par l'UNPPCI (https://www.unppci.org). Mis à jour chaque
matin par l'action « Pharmacies de garde » (`garde_ci.py`). Les noms des pharmaciens ne sont pas repris. La position
vient d'OpenStreetMap quand la pharmacie y est connue (`ci/pharmacies.json`, `ci/places.json`, préparés le lundi).

## Restaurants, maquis et bars (Côte d'Ivoire)

`overture_lieux.py` complète les lieux d'OpenStreetMap avec Overture Maps (https://overturemaps.org, licence
CDLA-Permissive-2.0, « © Overture Maps Foundation ») : téléphone, page Facebook ou site, adresse, type de cuisine
(« Maquis », « Restaurant africain »…, champ `k`). Les lieux en double sont fusionnés (même famille, < 80 m, nom proche).

## Recherche par nom (Côte d'Ivoire)

`noms.py` publie `ci/noms/<case>.json` (cases de 0,5°) : lieux nommés d'Overture Maps (commerces, bureaux, églises,
écoles, cliniques…) et rues d'OpenStreetMap, lignes `[nom, lat, lng, type, quartier]`. L'appli les télécharge autour
de l'utilisateur pour compléter sa recherche.

## Paquets hors ligne (Côte d'Ivoire)

`horsligne/` : cartes (PMTiles), graphes routiers, lieux et données de transport par territoire (31 régions et
2 districts), téléchargés à la demande par l'appli pour fonctionner sans Internet. Détails et licences :
`horsligne/LISEZ-MOI.md`. Ils ne sont pas reconstruits chaque semaine : une nouvelle version est copiée ici à la main.
