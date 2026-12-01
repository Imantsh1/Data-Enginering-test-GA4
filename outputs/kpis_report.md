# Rapport d'Indicateurs GA4

## 1. Taux de conversion
- **Global (pondéré) :** 1.49% | **Moyenne simple des canaux :** 2.17% (écart : +0.68%)
- **Lecture :** Le taux global et la moyenne simple des canaux diffèrent à cause de la **pondération par les volumes (effet de mix / paradoxe de Simpson)** : les petits canaux pèsent autant que les gros canaux dans la moyenne simple, ce qui fausse la performance réelle.

## 2. Panier moyen (AOV)
- **Global (pondéré) :** $63.37 | **Moyenne simple des canaux :** $60.84 (écart : $-2.52)
- **Lecture :** Même biais de pondération : la moyenne simple accorde un poids identique aux canaux à très faible volume de commandes, alors que le panier global reflète chaque commande à poids égal.

## 3. Prix moyen par catégorie
- **Plus grand écart :** `(not set)` — moyenne simple **$4.78** vs pondérée **$12.26** (écart : **$+7.49**)
- **Lecture :** L'écart apparaît lorsque les articles les moins chers (ou les plus chers) de la catégorie sont achetés en plus grandes quantités par commande, ce qui tire la moyenne pondérée vers le prix des volumes réellement écoulés.

## 4. Temps d'engagement
- Moyenne/session : **70.3s** | Médiane/session : **8.2s** | Total moyen/utilisateur : **93.8s** | Moyenne des moyennes utilisateur : **56.7s**
- **Lecture :** En rapport client, privilégier la **médiane par session** (représente une visite typique sans distorsion par les valeurs extrêmes) et le **temps total moyen par utilisateur** (mesure l'engagement cumulé sur la période).

## 5. Moyenne mobile 7 jours du taux de conversion
- **Plus grand écart :** `2020-12-21` — pondérée **1.95%** vs moyenne des taux quotidiens **1.82%** (écart : **0.13%**)
- **Lecture :** Les deux courbes divergent lors des pics ou creux de trafic (ex. fin novembre / fêtes) car la moyenne simple surpondère les journées à faible trafic ; la méthode ratio des sommes reste la seule mathématiquement exacte.

## 6. Auto-référencement (Self-Referral)
- **Commandes en Self-Referral :** 1,633 / 5,357 (**30.48%**)
- **Sans canal externe précédent :** 496 (**30.37%** des commandes Self-Referral)
- **Lecture :** L'auto-référencement provient des ruptures de session sur le domaine du site ; la réattribution au dernier canal externe permet de restituer le crédit aux vrais leviers d'acquisition.

## 7. Contrôle de cohérence
- **Résultat :** OK — total, somme par canal, par appareil et par pays sont tous égaux à **5,357 commandes**.
