# Test technique Data Engineer — Export GA4 du Google Merchandise Store

Pipeline BigQuery piloté en Python : copie quotidienne de l'export GA4 dans une zone brute, modélisation en tables de faits, calcul d'indicateurs, et rapport Looker Studio.

> Les chiffres de ce document viennent de l'exécution du 1er décembre 2026. Les résultats détaillés des indicateurs sont dans [`outputs/kpis_report.md`](outputs/kpis_report.md), et le résumé d'exécution dans [`RAPPORT.md`](RAPPORT.md).

---

## Sommaire

1. [Prérequis et installation](#1-prérequis-et-installation)
2. [Rejouer la chaîne en trois commandes](#2-rejouer-la-chaîne-en-trois-commandes)
3. [Organisation du dépôt](#3-organisation-du-dépôt)
4. [Tables produites et nombre de lignes](#4-tables-produites-et-nombre-de-lignes)
5. [Limites du bac à sable rencontrées et contournements](#5-limites-du-bac-à-sable-rencontrées-et-contournements)
6. [Partie 1 — Zone brute](#6-partie-1--zone-brute)
7. [Partie 2 — Modélisation](#7-partie-2--modélisation)
8. [Partie 3 — Indicateurs](#8-partie-3--indicateurs)
9. [Partie 4 — Rapport Looker Studio](#9-partie-4--rapport-looker-studio)
10. [Limites connues et pistes d'amélioration](#10-limites-connues-et-pistes-damélioration)
11. [Temps passé](#11-temps-passé)

---

## 1. Prérequis et installation

- Python 3.10 ou plus (le code utilise la syntaxe `str | None`)
- Un projet Google Cloud (le bac à sable BigQuery suffit), et le SDK `gcloud`

```bash
python -m venv .venv
source .venv/bin/activate              # Windows : .venv\Scripts\activate
pip install -r requirements.txt

gcloud auth application-default login  # identifiants utilisés par google-cloud-bigquery
cp .env.example .env                   # puis renseigner GCP_PROJECT_ID
```

Aucun identifiant de projet ou de dataset n'est écrit dans le code : tout est lu dans `.env` par `src/config.py`. Le fichier `.env` n'est pas versionné.

## 2. Rejouer la chaîne en trois commandes

Depuis la racine du dépôt :

```bash
python src/ingest.py --start 2020-11-01 --end 2021-01-31   # 1. zone brute raw.ga4_events
python src/transform.py                                    # 2. dataset marts + contrôles de revenu
python src/kpis.py                                         # 3. outputs/kpis_report.md + un CSV par indicateur
```

Tests unitaires (aucun accès à BigQuery nécessaire) :

```bash
pytest
```

Options de `ingest.py` :

| Option | Effet |
|---|---|
| `--start`, `--end` | Plage de dates à couvrir (format `YYYY-MM-DD`, bornes incluses) |
| `--force` | Recharge tous les jours de la plage, même ceux déjà présents (réexport GA4) |
| `--recreate` | Supprime la table brute avant de commencer (changement de schéma ou de partitionnement) |

## 3. Organisation du dépôt

```
.
├── src/
│   ├── config.py      # lecture de .env (projet, datasets, tables)
│   ├── ingest.py      # Partie 1 : copie jour par jour, idempotente
│   ├── rules.py       # logique partagée : canaux, extraction de paramètres, clés de session et de commande
│   ├── transform.py   # Partie 2 : construction ordonnée des tables marts + contrôles
│   └── kpis.py        # Partie 3 : indicateurs, fonctions de moyennes testées
├── tests/             # tests unitaires hors ligne
├── outputs/           # journal d'ingestion, rapport d'indicateurs, CSV (versionnés)
├── .env.example
├── pytest.ini
└── requirements.txt
```

`rules.py` contient tout ce qui sert à plusieurs endroits : les règles de canaux (avec leur traduction automatique en `CASE` SQL), l'extraction d'un paramètre d'événement, la clé de session et la clé de commande. Une règle n'est écrite qu'une fois ; le SQL est généré à partir d'elle.

## 4. Tables produites et nombre de lignes

| Table | Grain | Lignes |
|---|---|---|
| `raw.ga4_events` | 1 événement | somme des 92 tables sources (requête ci-dessous) |
| `marts.fct_sessions` | 1 session (`user_pseudo_id` + `ga_session_id`) | 360 129 |
| `marts.fct_orders` | 1 commande | 5 357 |
| `marts.fct_order_items` | 1 commande × 1 article | 15 016 |
| `marts.agg_daily_channel` | jour × canal × appareil | 1 990 |
| `marts.v_order_items` (vue) | 1 ligne d'article enrichie | — |

Requête utilisée pour les comptages :

```sql
SELECT dataset_id, table_id, row_count, ROUND(size_bytes / POW(10, 6), 1) AS size_mb
FROM `<projet>.marts.__TABLES__`
```

## 5. Limites du bac à sable rencontrées et contournements

| Limite | Conséquence | Contournement |
|---|---|---|
| **Expiration des partitions à 60 jours.** Dans le bac à sable, une partition par date dont la date a plus de 60 jours expire. | Une table partitionnée par `event_date` (dates de 2020-2021) se vide dès sa création : le chargement réussit, mais la table contient 0 ligne. | Partitionnement **par plage d'entiers** sur `event_date_unix` (nombre de jours depuis 1970). L'expiration des partitions ne s'applique qu'au partitionnement temporel. |
| **Pas de DML** (`INSERT`, `UPDATE`, `DELETE`, `MERGE`). | Impossible de faire un `DELETE` + `INSERT` ou un `MERGE` par jour. | Job de requête avec destination sur un **décorateur de partition** (`raw.ga4_events$18567`) en `WRITE_TRUNCATE` : la partition du jour est remplacée en une opération atomique. |
| **Expiration des tables à 60 jours.** | Les tables `raw` et `marts` disparaîtront 60 jours après leur création, et le rapport Looker Studio cessera de fonctionner. | Relancer les trois commandes recrée tout. À noter pour une relecture tardive du rendu. |
| **Pas d'export vers Cloud Storage** sans facturation. | Le bonus Parquet n'est pas faisable. | Bonus non réalisé. |
| **1 To de requêtes par mois, 10 Go de stockage.** | Chaque lecture des 92 jours coûte 1 à 4 Go. | Filtres sur `_TABLE_SUFFIX` en exploration, lecture d'une seule table source par jour à l'ingestion, tables marts petites. |
| **10 Mo facturés au minimum par table lue.** | Les petites requêtes (`INFORMATION_SCHEMA`, contrôles) coûtent quand même 10 Mo chacune. | Sans conséquence sur le quota ; visible dans le journal. |

## 6. Partie 1 — Zone brute

### Ce que fait `ingest.py`

1. Lit les partitions déjà présentes dans `raw.ga4_events` via `INFORMATION_SCHEMA.PARTITIONS` (partitions non vides uniquement).
2. Calcule les jours manquants dans la plage demandée (`compute_missing_dates`, testé).
3. Pour chaque jour manquant, lance `SELECT *` sur `events_YYYYMMDD` avec pour destination la partition du jour, en `WRITE_TRUNCATE`.
4. Écrit une ligne par jour dans `outputs/ingestion_log.csv` : horodatage, jour, lignes chargées, octets facturés.

**Idempotence.** Un deuxième lancement sur la même plage ne trouve aucun jour manquant et ne fait rien. Un lancement avec `--force` réécrit chaque partition en entier : le résultat est identique, sans doublon, puisque `WRITE_TRUNCATE` sur une partition la remplace au lieu d'y ajouter.

**Aucune transformation des données.** Toutes les colonnes et tous les champs imbriqués (`event_params`, `items`, `ecommerce`, etc.) sont recopiés tels quels. Deux colonnes techniques sont ajoutées : `event_date_parsed` (DATE) et `event_date_unix` (INT64), nécessaires au partitionnement (voir ci-dessous). Les colonnes d'origine ne sont pas modifiées.

### Partitionnement et clustering

- **Partitionnement par plage d'entiers sur `event_date_unix`, intervalle 1** (une partition par jour, plage 18 500 – 19 000). C'est l'équivalent fonctionnel d'un partitionnement journalier, et c'est le seul qui survit à l'expiration des partitions du bac à sable (section 5). Il permet aussi de cibler un jour précis en écriture avec le décorateur `$<jour>`, ce qui est la base de l'idempotence. En production (hors bac à sable), je partitionnerais par `DATE` sur `event_date_parsed`.
- **Clustering sur `event_name`, `user_pseudo_id`.** Presque toutes les requêtes de transformation filtrent sur le type d'événement (`purchase`, `page_view`) ou regroupent par utilisateur. Le clustering sur `event_name` réduit fortement le volume lu par `fct_orders`, qui ne lit que les événements `purchase`.

**Vérification après création** : la table doit contenir 92 partitions non vides, dont le total de lignes est égal à la somme des tables sources. Le deuxième lancement de `ingest.py` sur la même plage a répondu `No missing dates to ingest.` : aucun jour rechargé, aucun octet facturé.

```sql
SELECT COUNT(*) AS partitions, SUM(total_rows) AS rows
FROM `<projet>.raw.INFORMATION_SCHEMA.PARTITIONS`
WHERE table_name = 'ga4_events' AND total_rows > 0
```

### Questions

**Comment planifier ce script en production, et pour quel coût avec un export de 50 Go par mois ?**

Le code est mis dans une image et lancé par un **Cloud Run Job** déclenché chaque matin par **Cloud Scheduler**, avec un compte de service qui a le rôle `BigQuery Job User` sur notre projet, `BigQuery Data Editor` sur `raw` et `marts`, et `BigQuery Data Viewer` sur le dataset d'export du client. Les trois étapes s'enchaînent dans le même job ; si l'une échoue, le job sort en erreur et une alerte Cloud Monitoring prévient l'équipe.

Ordre de grandeur du coût mensuel, au tarif on-demand de 6,25 $ par Tio lu, avec 1 Tio gratuit par mois et par compte de facturation :

- Ingestion : `SELECT *` relit environ 50 Go par mois, soit environ 0,05 Tio, donc **environ 0,30 $**, et même **0 $** tant qu'on reste sous le premier Tio gratuit. Hors bac à sable, un job de copie (`copy_table`) vers une table partitionnée par date d'ingestion est **gratuit** ; c'est ce que je ferais en production.
- Stockage : environ 0,02 $ par Gio et par mois en stockage logique actif. La table grossit de 50 Go par mois, soit environ 1 $ le premier mois et environ 12 $ par mois au bout d'un an, un peu moins grâce au tarif réduit du stockage à long terme (partitions non modifiées depuis 90 jours).
- Transformation : en reconstruisant seulement les trois derniers jours, quelques centimes. En reconstruisant tout chaque jour comme aujourd'hui, le coût croît avec l'historique : c'est la première chose à changer en production.
- Cloud Run et Cloud Scheduler : quelques minutes d'exécution par jour, dans les quotas gratuits.

Total : **quelques dollars par mois**, surtout du stockage.

**Entre `CREATE OR REPLACE TABLE`, `INSERT` et `MERGE`, qu'est-ce qui garantit l'idempotence, et qu'est-ce qui fonctionne dans le bac à sable ?**

- `CREATE OR REPLACE TABLE` est idempotent : la table est réécrite en entier. Mais il réécrit tout l'historique pour charger un jour, et il fonctionne dans le bac à sable (c'est du DDL).
- `INSERT` n'est pas idempotent : un deuxième lancement duplique les lignes. Il faudrait le précéder d'un `DELETE` du jour dans une transaction. Non disponible dans le bac à sable (DML).
- `MERGE` est idempotent à condition d'avoir une clé unique. Or un événement GA4 n'a pas d'identifiant unique, et l'export contient des événements en double : la clé serait fragile. Non disponible dans le bac à sable (DML).
- **Ce que j'utilise :** un job de requête avec destination sur la partition du jour (`$<jour>`) et `WRITE_TRUNCATE`. C'est idempotent au grain du jour, atomique, ne touche pas aux autres jours, et fonctionne dans le bac à sable.

**GA4 réexporte parfois une journée déjà livrée, deux ou trois jours plus tard. Comment le pipeline doit-il se comporter ?**

Le simple test « le jour est-il déjà présent » ne suffit plus : un jour réexporté est déjà présent, il ne serait pas rechargé. Le pipeline doit **toujours recharger une fenêtre glissante des trois derniers jours**, en plus des jours manquants. Comme le chargement d'un jour remplace sa partition, c'est sans risque de doublon :

```bash
python src/ingest.py --start <J-3> --end <J-1> --force
```

Une version plus fine compare la date de dernière modification de la table source (`client.get_table(...).modified`) à la date de chargement enregistrée dans le journal, et ne recharge que si la source a changé. La transformation doit ensuite reconstruire au moins les jours rechargés, ce qui est le cas aujourd'hui puisqu'elle reconstruit tout.

**Bonus Cloud Storage / Parquet :** non réalisé (pas d'export vers Cloud Storage dans le bac à sable).

## 7. Partie 2 — Modélisation

### Où se fait le calcul

**Tout le calcul lourd est fait dans BigQuery.** L'export compte plus de quatre millions d'événements avec des tableaux imbriqués : les ramener en Python représenterait plusieurs Go à télécharger et à mettre en mémoire, pour refaire ce que BigQuery fait en quelques secondes en parallèle. Python sert à :

- **écrire chaque règle une seule fois** (`rules.py`) et générer le SQL à partir d'elle : règles de canaux, extraction des paramètres d'événement, clés de session et de commande ;
- **ordonner** la construction (`fct_orders` → `fct_order_items` → `fct_sessions` → `agg_daily_channel` → contrôles → vue articles) et s'arrêter à la première erreur ;
- **mesurer** chaque étape (lignes, octets facturés) ;
- **vérifier** (contrôles de revenu en fin de transformation) ;
- **tester** la logique hors ligne.

Python ne ramène des données que lorsque le résultat est petit : quelques milliers de lignes d'articles et 92 lignes quotidiennes pour les indicateurs.

### Règles de gestion

**1. Source et support de la session.** Dans l'export GA4, `traffic_source.source` / `medium` / `name` décrivent **la première acquisition de l'utilisateur**, et restent identiques pour toutes ses sessions. La source de **la session** se trouve dans les paramètres d'événement `source`, `medium` et `campaign`. Je prends la première valeur non vide de la session, dans l'ordre des événements.

Pour les sessions sans aucune information de source, je les traite comme du trafic direct (`(direct)` / `(none)`), ce qui est le comportement de GA4 pour une session arrivée sans paramètre de campagne ni référent. Limite : cela gonfle un peu le canal Direct. L'alternative serait un canal « Unassigned » séparé.

**Événements sans `ga_session_id` :** ils sont regroupés dans une session `<user_pseudo_id>_unknown` par utilisateur, pour ne perdre ni événement ni commande.

**2. Canal regroupé.** Les règles sont dans `src/rules.py`, sous forme d'une liste lisible et évaluée dans l'ordre (la première qui correspond l'emporte) :

| Ordre | Canal | Condition |
|---|---|---|
| 1 | Obfuscated | source **ou** support vaut `<Other>` ou `(data deleted)` (valeurs brouillées par Google) |
| 2 | Self-Referral | la source contient `googlemerchandisestore.com` |
| 3 | Direct | source `(direct)` ou vide **et** support `(none)`, `(not set)` ou vide |
| 4 | Paid Search | support `cpc`, `ppc`, `paidsearch` |
| 5 | Organic Search | support `organic` |
| 6 | Email | support `email`, `e-mail`… |
| 7 | Social | support social **ou** source d'un réseau social connu (facebook, instagram, twitter, linkedin, youtube, pinterest, reddit, t.co) |
| 8 | Affiliate | support `affiliate` |
| 9 | Display | support `display`, `cpm`, `banner` |
| 10 | Referral | support `referral` |
| — | Other | tout le reste |

La même liste sert à la fonction Python `classify_channel` (testée) et au `CASE` SQL généré par `channel_sql_case` : les deux ne peuvent pas diverger. Les valeurs brouillées ont leur propre canal, Obfuscated, et ne sont jamais rangées dans Other.

*Correction apportée :* la détection des réseaux sociaux utilisait l'expression `t\.co` sans ancrage, qui reconnaissait aussi `microsoft.com` ou toute source finissant en `t.com`. L'expression est maintenant ancrée sur les limites de domaine, et un test de non-régression le couvre.

**3. Une commande compte une fois.** Clé de commande :

1. `ecommerce.transaction_id`, nettoyé (espaces retirés, chaînes vides et `(not set)` ignorées) ;
2. à défaut, `user_pseudo_id` + `event_timestamp`.

Quand plusieurs événements `purchase` partagent la même clé, on garde le premier dans le temps.

| | Nombre |
|---|---|
| Événements `purchase` bruts | 5 692 |
| Commandes retenues | 5 357 |
| Lignes `purchase` écartées (doublons) | 335 (5,9 %) |

Pourquoi cette clé : un même `transaction_id` envoyé plusieurs fois correspond à une seule commande (cas typique : page de confirmation rechargée, ou balise déclenchée deux fois). Le compter plusieurs fois gonflerait les commandes et le revenu. Quand le `transaction_id` est inutilisable (vide ou `(not set)`), on ne peut pas affirmer que deux achats sont la même commande : chaque événement est alors gardé comme une commande distincte, identifiée par l'utilisateur et l'horodatage. Le nombre de lignes écartées est calculé et affiché à chaque exécution de `transform.py`.

**4. Revenu identique dans les trois tables.** Le contrôle tourne à la fin de `transform.py` et sort en erreur en cas d'écart :

| Table | Revenu total (USD) |
|---|---|
| `fct_orders` | 339 457,00 |
| `fct_sessions` | 339 457,00 |
| `agg_daily_channel` | 339 457,00 |

**5. Le site comme source de son propre trafic.** Oui : des sessions ont pour source `shop.googlemerchandisestore.com`. Elles vont dans un canal à part, **Self-Referral**, pour ne pas les mélanger avec les vrais référents. L'impact d'une réattribution à la session précédente du même utilisateur est chiffré dans l'indicateur 6 de [`outputs/kpis_report.md`](outputs/kpis_report.md) : nombre et part des commandes Self-Referral, canal extérieur auquel elles reviennent, et part qui reste sans canal précédent.

### `agg_daily_channel` : table plutôt que vue

C'est une **table** de 1 990 lignes, contre 360 129 pour `fct_sessions`. Le sujet parle d'une « vue », mais une vue sur `fct_sessions` relirait les centaines de milliers de sessions à chaque clic dans Looker Studio, ce qui est précisément ce qu'on veut éviter. La table fait quelques milliers de lignes (92 jours × une dizaine de canaux × 3 appareils) : chaque requête du rapport lit quelques centaines de Ko et répond instantanément. Elle est reconstruite à chaque exécution de `transform.py`, donc jamais en retard sur les tables de faits.

### Questions

**Pourquoi ne peut-on pas additionner les utilisateurs d'un jour à l'autre ? Comment calculer les utilisateurs d'un mois ?**

Un même utilisateur qui vient lundi et mardi est compté une fois chaque jour. Additionner les jours le compte deux fois : la somme des utilisateurs quotidiens surestime le nombre d'utilisateurs distincts du mois. Le même problème existe entre canaux et appareils : un utilisateur venu par deux canaux est compté dans chacun. Les utilisateurs d'un mois se calculent avec un `COUNT(DISTINCT user_pseudo_id)` sur le mois entier, à partir du grain session. Pour éviter de relire ce grain, on peut stocker dans la table agrégée un *sketch* `HLL_COUNT.INIT(user_pseudo_id)` par jour, puis le fusionner sur n'importe quelle période avec `HLL_COUNT.MERGE` (environ 1 % d'erreur, et c'est GA4 lui-même qui compte les utilisateurs de cette façon).

**`fct_sessions` fait quelques dizaines de Mo. À partir de quel volume le partitionnement par date devient-il utile ?**

Pas à ce volume. BigQuery facture au minimum 10 Mo par table lue, et une table de quelques dizaines de Mo est lue en entier en une fraction de seconde : rien à gagner. La documentation de BigQuery recommande de préférer le clustering quand le partitionnement donnerait moins d'environ 10 Go par partition, car les petites partitions alourdissent les métadonnées. Concrètement, le partitionnement journalier devient utile quand une journée pèse au moins plusieurs Go, c'est-à-dire une table de plusieurs centaines de Go à plusieurs To ; il redevient aussi utile plus tôt pour des raisons de gestion (remplacer ou faire expirer un jour précis). En dessous, un clustering sur `session_date` et `channel` suffit.

## 8. Partie 3 — Indicateurs

`python src/kpis.py` écrit `outputs/kpis_report.md` (avec les phrases de lecture) et un CSV par indicateur :

| # | Indicateur | Fichier |
|---|---|---|
| 1 | Taux de conversion global, par canal, par mois | `kpi1_conversion_channel.csv`, `kpi1_conversion_month.csv` |
| 2 | Panier moyen global et par canal | `kpi2_aov_channel.csv` |
| 3 | Prix moyen par catégorie, simple et pondéré | `kpi3_price_by_category.csv` |
| 4 | Temps d'engagement, quatre versions | `kpi4_engagement_time.csv` |
| 5 | Moyenne mobile sept jours du taux de conversion, deux méthodes | `kpi5_rolling_7d_conversion.csv` |
| 6 | Commandes Self-Referral et réattribution | `kpi6_self_referral_reattribution.csv` |
| 7 | Contrôle de cohérence canal / appareil / pays | `kpi7_consistency_check.csv` |

Les moyennes simples et pondérées sont calculées par `simple_mean` et `weighted_mean`, testées dans `tests/test_kpi_means.py`.

**Choix des dénominateurs**

- Taux de conversion = commandes / **sessions** (pas utilisateurs, pas sessions engagées).
- Panier moyen = revenu / **commandes dédoublonnées**.
- Prix moyen pondéré = Σ (prix × quantité) / Σ quantité, c'est-à-dire le prix moyen d'une unité vendue.
- Moyenne globale = **ratio des sommes**, jamais moyenne des ratios. L'écart entre les deux vient de ce que la moyenne simple donne le même poids à un canal de 50 sessions et à un canal de 200 000 ; les petits canaux au taux extrême la tirent. Le détail canal par canal (sessions, commandes, taux) est dans `outputs/kpi1_conversion_channel.csv`.

Résultats principaux sur les 92 jours : **360 129 sessions, 5 357 commandes, 339 457 $ de revenu**, soit un taux de conversion global de **1,49 %** et un panier moyen de **63,37 $**. Les lectures de chaque indicateur sont dans `outputs/kpis_report.md`.

## 9. Partie 4 — Rapport Looker Studio

**Lien (lecture) :** ⟨à compléter⟩

Sources de données : `marts.agg_daily_channel` (pages 1 et 2) et `marts.v_order_items` (page 3).

**Champs calculés** (tous de la forme `SUM(x) / SUM(y)`, donc justes à n'importe quel grain et sous n'importe quel filtre) :

| Champ | Formule |
|---|---|
| Taux de conversion | `SUM(orders) / SUM(sessions)` |
| Panier moyen | `SUM(revenue) / SUM(orders)` |
| Revenu par session | `SUM(revenue) / SUM(sessions)` |
| Taux d'engagement | `SUM(engaged_sessions) / SUM(sessions)` |
| Prix moyen pondéré | `SUM(line_revenue) / SUM(quantity)` |
| Quantité moyenne par commande | `SUM(quantity) / COUNT_DISTINCT(order_id)` |

**Utilisateurs :** la métrique n'est pas affichée dans le rapport. La colonne `users` de `agg_daily_channel` compte les utilisateurs distincts d'un jour, d'un canal et d'un appareil ; sa somme sur plusieurs jours ou plusieurs canaux est fausse (voir section 7). Plutôt qu'afficher un chiffre faux, je l'ai retirée. La version propre passerait par des sketches HLL ou une source dédiée.

**Filtres globaux :** plage de dates (92 jours par défaut), canal, appareil.

**Moyenne mobile sur 7 jours.** Ligne de tendance « Moyenne glissante », période 7, sur la courbe quotidienne du taux de conversion. Looker Studio la calcule comme la **moyenne des 7 taux quotidiens affichés**, et non comme Σ commandes / Σ sessions sur 7 jours. C'est la version « moyenne des taux » de l'indicateur 5, dont l'écart maximal avec la version pondérée est donné dans `outputs/kpis_report.md` (section 5) et jour par jour dans `outputs/kpi5_rolling_7d_conversion.csv`. Il reste faible ici, car le trafic quotidien varie peu. Elle respecte les filtres, mais n'a de sens qu'au grain jour (au grain semaine, elle couvrirait 7 semaines). Une version pondérée exacte est possible en préparant `orders_7d` et `sessions_7d` dans `agg_daily_channel` : je ne l'ai pas jugée nécessaire.

**Comparaison avec la période précédente.** Activée sur les scorecards. Avec la plage par défaut de 92 jours, la période précédente (août à octobre 2020) est hors de l'export, d'où la mention « Aucune donnée ». Elle s'affiche dès qu'on réduit la plage, par exemple janvier comparé à décembre ; une note sur la page l'indique.

**Temps d'affichage de la page d'ensemble :** moins de 5 secondes. La source ne fait que 1 990 lignes, et après une reconstruction des tables le rapport est à jour en quelques secondes.

### Question : 50 consultants, 300 clients

**Datasets.** Un projet d'ingestion par environnement, et par client un dataset `raw_<client>` et un dataset `marts_<client>`, tous construits par le même code paramétré par client (la configuration est déjà externalisée dans `.env`). Les tables de reporting ont le même schéma pour tous les clients, avec une colonne `client_id`.

**Vues et droits.** Les consultants n'ont jamais accès à `raw`. Un dataset `reporting` contient des **vues autorisées** par client (ou une table commune filtrée par une politique d'accès au niveau des lignes sur `client_id`). Les droits sont donnés à des **groupes Google** (un par client ou par équipe), jamais à des personnes. Le rapport Looker Studio est un **modèle unique** dont on change la source de données par client ; les sources utilisent les identifiants du propriétaire (compte de service), pour que le consultant n'ait besoin que du droit de lecture sur le rapport.

**Coût.** Tout ce que Looker Studio lit est **pré-agrégé, partitionné par date et groupé sur le client et le canal**, donc quelques Mo par requête. Le cache de Looker Studio et une réservation **BI Engine** absorbent les clics répétés. Des libellés de job par client permettent de refacturer, et un quota quotidien par utilisateur évite les mauvaises surprises. À ce volume, une capacité en slots (éditions BigQuery) rend le coût prévisible.

**Pré-agrégé :** les compteurs additifs au grain jour × canal × appareil × pays (sessions, sessions engagées, commandes, revenu, temps d'engagement, pages vues), les articles au grain jour × article, et les utilisateurs sous forme de sketches HLL.

**Calculé à la volée :** les ratios (`SUM/SUM`), les filtres, les changements de grain (semaine, mois) et les comparaisons de période, qui ne coûtent rien sur une table de quelques milliers de lignes.

## 10. Limites connues et pistes d'amélioration

- **Fenêtre de rechargement automatique.** Le réexport GA4 se gère aujourd'hui avec `--force` sur les trois derniers jours ; il faudrait l'intégrer au script (`--lookback-days 3`) pour la planification.
- **Transformation complète à chaque exécution.** Correct et peu coûteux sur 92 jours, mais en production les tables de faits devraient être reconstruites seulement sur les jours rechargés.
- **La vue articles (`v_order_items`) joint `fct_sessions`.** Chaque clic sur la page 3 relit donc la table des sessions. Une table matérialisée au grain jour × canal × appareil × article serait plus conforme à l'esprit de la consigne.
- **Le nombre de lignes chargées** dans le journal est lu sur la table source ; il serait plus juste de le lire sur le résultat du job.
- **Bonus Cloud Storage / Parquet** non réalisé (bac à sable).
- **Règles de canaux simplifiées** par rapport à GA4 : pas de distinction Paid Social / Paid Video / Paid Shopping, listes de sources sociales et de moteurs de recherche réduites.

## 11. Temps passé

**Environ ⟨N⟩ heures au total**, au-delà de la journée et demie annoncée. La plus grande partie est passée sur la première version du pipeline : découverte du format d'export GA4 (paramètres imbriqués, source de session contre source utilisateur) et contournement des limites du bac à sable, notamment le partitionnement par date qui vidait la table brute.

Une fois la zone brute chargée, rejouer la chaîne est rapide : la transformation et le calcul des indicateurs tournent en une à deux minutes, et le rapport Looker Studio reflète les nouvelles tables en quelques secondes.
