# Qualité des données — diagnostic

Généré par `python src/quality.py`. Lecture seule.

## Commandes (événements purchase)

transaction_id vides ou '(not set)', identifiants en double, partagés entre utilisateurs, revenus nuls.

| Indicateur | Valeur |
|---|---:|
| `purchase_events` | 5,692 |
| `transaction_id_missing_or_not_set` | 906 |
| `distinct_valid_transaction_ids` | 4,451 |
| `transaction_ids_sent_more_than_once` | 326 |
| `transaction_ids_shared_by_several_users` | 15 |
| `purchases_revenue_null` | 0 |
| `purchases_revenue_zero` | 450 |

_Octets facturés : 153,092,096_

## Sessions et identifiants

Événements sans session ou sans utilisateur, sessions à cheval sur minuit, sessions sans aucune source.

| Indicateur | Valeur |
|---|---:|
| `events` | 4,295,584 |
| `events_without_ga_session_id` | 0 |
| `events_without_user_pseudo_id` | 0 |
| `sessions_spanning_two_days` | 845 |
| `sessions_without_any_source` | 95,318 |

_Octets facturés : 1,543,503,872_

## Événements strictement identiques

Lignes en double à l'identique dans l'export (même contenu, champ par champ).

| Indicateur | Valeur |
|---|---:|
| `events` | 4,295,584 |
| `exact_duplicate_events` | 0 |

_Octets facturés : 3,653,238,784_

## Sources de trafic des sessions

Valeurs brouillées par Google, auto-référencement, sessions non classées.

| Indicateur | Valeur |
|---|---:|
| `sessions` | 360,129 |
| `obfuscated_sessions` | 57,048 |
| `self_referral_sessions` | 57,596 |
| `direct_sessions` | 132,339 |
| `other_sessions` | 1 |
| `sessions_built_from_events_without_ga_session_id` | 0 |

_Octets facturés : 10,485,760_

## Articles commandés

Catégories manquantes, prix ou quantités nuls.

| Indicateur | Valeur |
|---|---:|
| `order_lines` | 15,016 |
| `lines_category_not_set` | 672 |
| `lines_price_zero_or_missing` | 448 |
| `lines_quantity_zero_or_missing` | 448 |

_Octets facturés : 10,485,760_

## Revenu de la commande et revenu des articles

Commandes dont le revenu ne correspond pas à la somme de leurs lignes d'articles.

| Indicateur | Valeur |
|---|---:|
| `orders` | 5,357 |
| `orders_revenue_zero` | 450 |
| `orders_without_items` | 2 |
| `orders_revenue_differs_from_items` | 935 |

_Octets facturés : 20,971,520_
