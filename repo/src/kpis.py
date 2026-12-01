import csv
import logging
from collections import defaultdict
from pathlib import Path

from google.cloud import bigquery

import config

OUT_DIR = Path("outputs")
DS = f"{config.PROJECT_ID}.{config.MARTS_DATASET}"
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")


# --- Pure Python functions (tested offline) ---

def simple_mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def weighted_mean(values: list[float], weights: list[float]) -> float:
    total_w = sum(weights)
    return sum(v * w for v, w in zip(values, weights)) / total_w if total_w else 0.0


def rolling_7d_conversion(daily_rows: list[tuple[str, int, int]]) -> list[dict]:
    """Input: sorted list of (date_str, orders, sessions)."""
    results = []
    for i in range(len(daily_rows)):
        window = daily_rows[max(0, i - 6) : i + 1]
        d, orders, sessions = daily_rows[i]
        daily_rate = orders / sessions if sessions else 0.0
        w_orders = [r[1] for r in window]
        w_sessions = [r[2] for r in window]
        w_rates = [o / s if s else 0.0 for o, s in zip(w_orders, w_sessions)]
        roll_weighted = sum(w_orders) / sum(w_sessions) if sum(w_sessions) else 0.0
        roll_simple = simple_mean(w_rates)
        results.append({
            "date": d,
            "orders": orders,
            "sessions": sessions,
            "daily_cr": round(daily_rate, 6),
            "rolling_7d_weighted_cr": round(roll_weighted, 6),
            "rolling_7d_simple_cr": round(roll_simple, 6),
            "abs_diff": round(abs(roll_weighted - roll_simple), 6),
        })
    return results


# --- Helpers ---

def write_csv(filename: str, rows: list[dict]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if not rows:
        return
    with (OUT_DIR / filename).open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def query_rows(client: bigquery.Client, sql: str) -> list:
    return list(client.query(sql).result())


# --- Main KPI Runner ---

def main() -> None:
    client = bigquery.Client(project=config.PROJECT_ID)
    md = ["# Rapport d'Indicateurs GA4\n"]

    # 1 & 2. Conversion Rate & AOV (global, by channel, by month)
    ch_rows = query_rows(client, f"""
        SELECT channel, COUNT(*) AS sessions, SUM(orders) AS orders, ROUND(SUM(revenue), 2) AS revenue
        FROM `{DS}.fct_sessions`
        GROUP BY channel ORDER BY sessions DESC
    """)
    mo_rows = query_rows(client, f"""
        SELECT FORMAT_DATE('%Y-%m', session_date) AS month, COUNT(*) AS sessions,
               SUM(orders) AS orders, ROUND(SUM(revenue), 2) AS revenue
        FROM `{DS}.fct_sessions`
        GROUP BY month ORDER BY month
    """)

    ch_data = [{
        "channel": r.channel, "sessions": r.sessions, "orders": r.orders, "revenue": r.revenue,
        "conversion_rate": round(r.orders / r.sessions, 6) if r.sessions else 0.0,
        "aov": round(r.revenue / r.orders, 2) if r.orders else 0.0,
    } for r in ch_rows]
    mo_data = [{
        "month": r.month, "sessions": r.sessions, "orders": r.orders, "revenue": r.revenue,
        "conversion_rate": round(r.orders / r.sessions, 6) if r.sessions else 0.0,
    } for r in mo_rows]
    write_csv("kpi1_conversion_channel.csv", ch_data)
    write_csv("kpi1_conversion_month.csv", mo_data)
    write_csv("kpi2_aov_channel.csv", [{k: d[k] for k in ("channel", "orders", "revenue", "aov")} for d in ch_data])

    global_cr = weighted_mean([d["conversion_rate"] for d in ch_data], [d["sessions"] for d in ch_data])
    simple_ch_cr = simple_mean([d["conversion_rate"] for d in ch_data])

    ch_with_orders = [d for d in ch_data if d["orders"] > 0]
    global_aov = weighted_mean([d["aov"] for d in ch_with_orders], [d["orders"] for d in ch_with_orders])
    simple_ch_aov = simple_mean([d["aov"] for d in ch_with_orders])

    md.append(
        f"## 1. Taux de conversion\n"
        f"- **Global (pondéré) :** {global_cr:.2%} | **Moyenne simple des canaux :** {simple_ch_cr:.2%} "
        f"(écart : {simple_ch_cr - global_cr:+.2%})\n"
        f"- **Lecture :** Le taux global et la moyenne simple des canaux diffèrent à cause de la **pondération par les volumes (effet de mix / paradoxe de Simpson)** : "
        f"les petits canaux pèsent autant que les gros canaux dans la moyenne simple, ce qui fausse la performance réelle.\n"
    )
    md.append(
        f"## 2. Panier moyen (AOV)\n"
        f"- **Global (pondéré) :** ${global_aov:.2f} | **Moyenne simple des canaux :** ${simple_ch_aov:.2f} "
        f"(écart : ${simple_ch_aov - global_aov:+.2f})\n"
        f"- **Lecture :** Même biais de pondération : la moyenne simple accorde un poids identique aux canaux à très faible volume de commandes, "
        f"alors que le panier global reflète chaque commande à poids égal.\n"
    )

    # 3. Average Price per Category (simple vs quantity-weighted)
    item_rows = query_rows(client, f"SELECT item_category, unit_price, quantity FROM `{DS}.fct_order_items`")
    by_cat = defaultdict(list)
    for r in item_rows:
        by_cat[r.item_category].append((float(r.unit_price), float(r.quantity)))

    cat_data = []
    for cat, pairs in sorted(by_cat.items()):
        prices = [p[0] for p in pairs]
        qtys = [p[1] for p in pairs]
        s_avg = simple_mean(prices)
        w_avg = weighted_mean(prices, qtys)
        cat_data.append({
            "item_category": cat,
            "lines": len(pairs),
            "total_qty": int(sum(qtys)),
            "simple_avg_price": round(s_avg, 2),
            "weighted_avg_price": round(w_avg, 2),
            "diff": round(w_avg - s_avg, 2),
            "abs_diff": round(abs(w_avg - s_avg), 2),
        })
    cat_data.sort(key=lambda x: x["abs_diff"], reverse=True)
    write_csv("kpi3_price_by_category.csv", cat_data)
    top_gap = cat_data[0]
    md.append(
        f"## 3. Prix moyen par catégorie\n"
        f"- **Plus grand écart :** `{top_gap['item_category']}` — moyenne simple **${top_gap['simple_avg_price']:.2f}** "
        f"vs pondérée **${top_gap['weighted_avg_price']:.2f}** (écart : **${top_gap['diff']:+.2f}**)\n"
        f"- **Lecture :** L'écart apparaît lorsque les articles les moins chers (ou les plus chers) de la catégorie sont achetés en plus grandes quantités par commande, "
        f"ce qui tire la moyenne pondérée vers le prix des volumes réellement écoulés.\n"
    )

    # 4. Engagement Time (4 versions)
    eng = query_rows(client, f"""
        WITH user_stats AS (
          SELECT user_pseudo_id, SUM(engagement_time_sec) AS user_total, AVG(engagement_time_sec) AS user_avg
          FROM `{DS}.fct_sessions` GROUP BY user_pseudo_id
        )
        SELECT
          (SELECT AVG(engagement_time_sec) FROM `{DS}.fct_sessions`) AS mean_per_session,
          (SELECT DISTINCT PERCENTILE_CONT(engagement_time_sec, 0.5) OVER() FROM `{DS}.fct_sessions`) AS median_per_session,
          (SELECT AVG(user_total) FROM user_stats) AS mean_per_user_total,
          (SELECT AVG(user_avg) FROM user_stats) AS mean_of_user_means
    """)[0]
    eng_data = [{
        "mean_per_session_sec": round(eng.mean_per_session, 2),
        "median_per_session_sec": round(eng.median_per_session, 2),
        "mean_per_user_total_sec": round(eng.mean_per_user_total, 2),
        "mean_of_user_means_sec": round(eng.mean_of_user_means, 2),
    }]
    write_csv("kpi4_engagement_time.csv", eng_data)
    md.append(
        f"## 4. Temps d'engagement\n"
        f"- Moyenne/session : **{eng.mean_per_session:.1f}s** | Médiane/session : **{eng.median_per_session:.1f}s** | "
        f"Total moyen/utilisateur : **{eng.mean_per_user_total:.1f}s** | Moyenne des moyennes utilisateur : **{eng.mean_of_user_means:.1f}s**\n"
        f"- **Lecture :** En rapport client, privilégier la **médiane par session** (représente une visite typique sans distorsion par les valeurs extrêmes) "
        f"et le **temps total moyen par utilisateur** (mesure l'engagement cumulé sur la période).\n"
    )

    # 5. 7-day Rolling Conversion Rate
    daily_rows = query_rows(client, f"""
        SELECT CAST(session_date AS STRING) AS dt, SUM(orders) AS orders, SUM(sessions) AS sessions
        FROM `{DS}.agg_daily_channel`
        GROUP BY dt ORDER BY dt
    """)
    roll_data = rolling_7d_conversion([(r.dt, r.orders, r.sessions) for r in daily_rows])
    write_csv("kpi5_rolling_7d_conversion.csv", roll_data)
    max_roll = max(roll_data, key=lambda x: x["abs_diff"])
    md.append(
        f"## 5. Moyenne mobile 7 jours du taux de conversion\n"
        f"- **Plus grand écart :** `{max_roll['date']}` — pondérée **{max_roll['rolling_7d_weighted_cr']:.2%}** "
        f"vs moyenne des taux quotidiens **{max_roll['rolling_7d_simple_cr']:.2%}** (écart : **{max_roll['abs_diff']:.2%}**)\n"
        f"- **Lecture :** Les deux courbes divergent lors des pics ou creux de trafic (ex. fin novembre / fêtes) car la moyenne simple surpondère les journées à faible trafic ; "
        f"la méthode ratio des sommes reste la seule mathématiquement exacte.\n"
    )

    # 6. Self-Referral Orders & Reattribution
    sr_rows = query_rows(client, f"""
        WITH ordered AS (
          SELECT
            user_pseudo_id,
            session_start_ts,
            channel,
            orders,
            LAST_VALUE(IF(channel != 'Self-Referral', channel, NULL) IGNORE NULLS) OVER (
              PARTITION BY user_pseudo_id ORDER BY session_start_ts
              ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
            ) AS prev_external_channel
          FROM `{DS}.fct_sessions`
        )
        SELECT
          COALESCE(prev_external_channel, 'No Prior External Channel') AS reattributed_channel,
          SUM(orders) AS orders
        FROM ordered
        WHERE channel = 'Self-Referral' AND orders > 0
        GROUP BY reattributed_channel ORDER BY orders DESC
    """)
    total_orders = sum(d["orders"] for d in ch_data)
    sr_total = sum(r.orders for r in sr_rows)
    no_prior = sum(r.orders for r in sr_rows if r.reattributed_channel == "No Prior External Channel")
    sr_data = [{
        "reattributed_channel": r.reattributed_channel,
        "orders": r.orders,
        "share_of_self_referral": round(r.orders / sr_total, 4) if sr_total else 0.0,
    } for r in sr_rows]
    write_csv("kpi6_self_referral_reattribution.csv", sr_data)
    md.append(
        f"## 6. Auto-référencement (Self-Referral)\n"
        f"- **Commandes en Self-Referral :** {sr_total:,} / {total_orders:,} (**{sr_total / total_orders:.2%}**)\n"
        f"- **Sans canal externe précédent :** {no_prior:,} (**{(no_prior / sr_total if sr_total else 0):.2%}** des commandes Self-Referral)\n"
        f"- **Lecture :** L'auto-référencement provient des ruptures de session sur le domaine du site ; "
        f"la réattribution au dernier canal externe permet de restituer le crédit aux vrais leviers d'acquisition.\n"
    )

    # 7. Single-query Consistency Check
    chk_rows = query_rows(client, f"""
        SELECT 'total' AS scope, SUM(orders) AS orders FROM `{DS}.fct_sessions`
        UNION ALL
        SELECT 'by_channel', SUM(orders) FROM (SELECT channel, SUM(orders) AS orders FROM `{DS}.fct_sessions` GROUP BY channel)
        UNION ALL
        SELECT 'by_device', SUM(orders) FROM (SELECT device_category, SUM(orders) AS orders FROM `{DS}.fct_sessions` GROUP BY device_category)
        UNION ALL
        SELECT 'by_country', SUM(orders) FROM (SELECT country, SUM(orders) AS orders FROM `{DS}.fct_sessions` GROUP BY country)
    """)
    chk_data = [{"scope": r.scope, "orders": r.orders} for r in chk_rows]
    write_csv("kpi7_consistency_check.csv", chk_data)
    counts = {r.orders for r in chk_rows}
    if len(counts) != 1:
        raise ValueError(f"Consistency check failed: {chk_data}")
    md.append(
        f"## 7. Contrôle de cohérence\n"
        f"- **Résultat :** OK — total, somme par canal, par appareil et par pays sont tous égaux à **{next(iter(counts)):,} commandes**.\n"
    )

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "kpis_report.md").write_text("\n".join(md), encoding="utf-8")
    logging.info("KPI report and CSVs generated in outputs/.")


if __name__ == "__main__":
    main()