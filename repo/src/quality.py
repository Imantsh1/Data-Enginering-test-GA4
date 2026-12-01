"""Data quality diagnostics on the raw export and the marts.

Run after transform.py:  python src/quality.py
Writes outputs/data_quality.md. Read-only: it never modifies a table.
"""
import logging
from pathlib import Path

from google.cloud import bigquery

import config
import rules

OUT = Path("outputs/data_quality.md")
RAW = f"`{config.RAW_TABLE}`"
DS = f"{config.PROJECT_ID}.{config.MARTS_DATASET}"
MAX_BYTES = 20 * 10**9  # safety net for the sandbox quota


def checks() -> list[tuple[str, str, str]]:
    """(title, what it reveals, SQL returning a single row of counters)."""
    return [
        (
            "Commandes (événements purchase)",
            "transaction_id vides ou '(not set)', identifiants en double, partagés entre utilisateurs, revenus nuls.",
            f"""
            WITH p AS (
              SELECT user_pseudo_id,
                     NULLIF(NULLIF(TRIM(ecommerce.transaction_id), ''), '(not set)') AS tid,
                     ecommerce.purchase_revenue_in_usd AS rev
              FROM {RAW} WHERE event_name = 'purchase'
            )
            SELECT
              COUNT(*) AS purchase_events,
              COUNTIF(tid IS NULL) AS transaction_id_missing_or_not_set,
              COUNT(DISTINCT tid) AS distinct_valid_transaction_ids,
              (SELECT COUNT(*) FROM (SELECT tid FROM p WHERE tid IS NOT NULL
                                     GROUP BY tid HAVING COUNT(*) > 1)) AS transaction_ids_sent_more_than_once,
              (SELECT COUNT(*) FROM (SELECT tid FROM p WHERE tid IS NOT NULL
                                     GROUP BY tid HAVING COUNT(DISTINCT user_pseudo_id) > 1)) AS transaction_ids_shared_by_several_users,
              COUNTIF(rev IS NULL) AS purchases_revenue_null,
              COUNTIF(rev = 0) AS purchases_revenue_zero
            FROM p
            """,
        ),
        (
            "Sessions et identifiants",
            "Événements sans session ou sans utilisateur, sessions à cheval sur minuit, sessions sans aucune source.",
            f"""
            WITH e AS (
              SELECT user_pseudo_id,
                     {rules.param_sql('ga_session_id', 'int_value')} AS sid,
                     event_date,
                     NULLIF({rules.param_sql('source')}, '') AS src
              FROM {RAW}
            )
            SELECT
              COUNT(*) AS events,
              COUNTIF(sid IS NULL) AS events_without_ga_session_id,
              COUNTIF(user_pseudo_id IS NULL) AS events_without_user_pseudo_id,
              (SELECT COUNT(*) FROM (SELECT user_pseudo_id, sid FROM e WHERE sid IS NOT NULL
                                     GROUP BY 1, 2 HAVING COUNT(DISTINCT event_date) > 1)) AS sessions_spanning_two_days,
              (SELECT COUNT(*) FROM (SELECT user_pseudo_id, sid FROM e
                                     GROUP BY 1, 2 HAVING COUNTIF(src IS NOT NULL) = 0)) AS sessions_without_any_source
            FROM e
            """,
        ),
        (
            "Événements strictement identiques",
            "Lignes en double à l'identique dans l'export (même contenu, champ par champ).",
            f"""
            SELECT
              COUNT(*) AS events,
              COUNT(*) - COUNT(DISTINCT FARM_FINGERPRINT(TO_JSON_STRING(t))) AS exact_duplicate_events
            FROM {RAW} AS t
            """,
        ),
        (
            "Sources de trafic des sessions",
            "Valeurs brouillées par Google, auto-référencement, sessions non classées.",
            f"""
            SELECT
              COUNT(*) AS sessions,
              COUNTIF(channel = 'Obfuscated') AS obfuscated_sessions,
              COUNTIF(channel = 'Self-Referral') AS self_referral_sessions,
              COUNTIF(channel = 'Direct') AS direct_sessions,
              COUNTIF(channel = 'Other') AS other_sessions,
              COUNTIF(ga_session_id IS NULL) AS sessions_built_from_events_without_ga_session_id
            FROM `{DS}.fct_sessions`
            """,
        ),
        (
            "Articles commandés",
            "Catégories manquantes, prix ou quantités nuls.",
            f"""
            SELECT
              COUNT(*) AS order_lines,
              COUNTIF(item_category = '(not set)') AS lines_category_not_set,
              COUNTIF(unit_price <= 0) AS lines_price_zero_or_missing,
              COUNTIF(quantity <= 0) AS lines_quantity_zero_or_missing
            FROM `{DS}.fct_order_items`
            """,
        ),
        (
            "Revenu de la commande et revenu des articles",
            "Commandes dont le revenu ne correspond pas à la somme de leurs lignes d'articles.",
            f"""
            SELECT
              COUNT(*) AS orders,
              COUNTIF(o.revenue = 0) AS orders_revenue_zero,
              COUNTIF(i.order_id IS NULL) AS orders_without_items,
              COUNTIF(ABS(o.revenue - IFNULL(i.items_revenue, 0)) > 0.01) AS orders_revenue_differs_from_items
            FROM `{DS}.fct_orders` o
            LEFT JOIN (SELECT order_id, SUM(line_revenue) AS items_revenue
                       FROM `{DS}.fct_order_items` GROUP BY order_id) i USING (order_id)
            """,
        ),
    ]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    client = bigquery.Client(project=config.PROJECT_ID)
    job_config = bigquery.QueryJobConfig(maximum_bytes_billed=MAX_BYTES)
    md = ["# Qualité des données — diagnostic\n", "Généré par `python src/quality.py`. Lecture seule.\n"]

    for title, meaning, sql in checks():
        job = client.query(sql, job_config=job_config)
        row = list(job.result())[0]
        logging.info(f"{title} | bytes_billed={job.total_bytes_billed or 0:,}")
        md += [f"## {title}\n", f"{meaning}\n", "| Indicateur | Valeur |", "|---|---:|"]
        md += [f"| `{k}` | {v:,} |" if isinstance(v, int) else f"| `{k}` | {v} |" for k, v in row.items()]
        md.append(f"\n_Octets facturés : {job.total_bytes_billed or 0:,}_\n")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(md), encoding="utf-8")
    logging.info(f"Report written to {OUT}")


if __name__ == "__main__":
    main()
