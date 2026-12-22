# Repère — paquets hors ligne (Côte d'Ivoire)

Paquets téléchargés à la demande par l'application Repère (menu « Cartes hors ligne ») pour fonctionner sans Internet.
`manifeste.json` liste, pour le fond national (`CIV`) et chacun des 33 territoires (31 régions, 2 districts autonomes),
les fichiers, leur taille, leur empreinte SHA-256, la version des données et la version minimale de l'appli.

| Fichier | Contenu |
|---|---|
| `<territoire>/carte.pmtiles` | tuiles de carte vectorielles (zooms 0 à 15) — `CIV/fond.pmtiles` : vue d'ensemble (zooms 0 à 9) |
| `<territoire>/routes.bin` | graphe routier (marche, voiture) pour le calcul d'itinéraire sur le téléphone |
| `<territoire>/lieux.json` | lieux nommés (localités, quartiers, gares, arrêts, lieux publics, commerces) |
| `<territoire>/mobilite.json` | gares et points de transport ; lignes SOTRA (Abidjan seulement, données 2021) |
| `CIV/style.bin` | polices et icônes de la carte hors ligne |

Préparés hors de ce dépôt (outils `tools/hors_ligne/` de l'application) puis copiés ici ; publiés tels quels avec le
site (voir `.github/workflows/donnees.yml`). Aucune proposition d'usager non validée n'y figure.

## Sources et licences

- Données © contributeurs OpenStreetMap, licence ODbL 1.0 (https://www.openstreetmap.org/copyright) — extrait Geofabrik.
- Tuiles : Protomaps Basemap (https://protomaps.com, schéma BSD-3-Clause), construites à partir d'OpenStreetMap.
- Lignes SOTRA : AbidjanTransport 2021 (Jungle Bus, AFD, OSM Côte d'Ivoire), ODbL.
- Polices Noto : SIL Open Font License 1.1 (texte inclus dans `CIV/style.bin`). Icônes : MIT (tangrams/icons).

Ces paquets sont une base de données dérivée d'OpenStreetMap : leur réutilisation doit citer « © contributeurs
OpenStreetMap » et respecter l'ODbL (partage à l'identique de la base dérivée).
