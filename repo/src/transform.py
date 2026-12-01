import logging
from google.cloud import bigquery

import config
import rules

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")


def run_table_query(client: bigquery.Client, table_name: str, sql: str) -> None:
    dest = f"{config.PROJECT_ID}.{config.MARTS_DATASET}.{table_name}"
    client.delete_table(dest, not_found_ok=True)
    job_config = bigquery.QueryJobConfig(
        destination=dest,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
    )
    job = client.query(sql, job_config=job_config)
    job.result()
    rows = client.get_table(dest).num_rows or 0
    logging.info(f"{table_name} | rows={rows:,} | bytes_billed={job.total_bytes_billed or 0:,}")


def build_fct_orders(client: bigquery.Client) -> None:
    sql = f"""
    WITH raw_purchases AS (
      SELECT
        {rules.order_key_sql()} AS order_id,
        {rules.session_key_sql()} AS session_key,
        user_pseudo_id,
        event_date_parsed AS order_date,
        event_timestamp,
        COALESCE(ecommerce.purchase_revenue_in_usd, ecommerce.purchase_revenue, 0.0) AS revenue,
        COALESCE(ecommerce.total_item_quantity, (SELECT SUM(quantity) FROM UNNEST(items)), 0) AS item_quantity
      FROM `{config.RAW_TABLE}`
      WHERE event_name = 'purchase'
    )
    SELECT order_id, session_key, user_pseudo_id, order_date, event_timestamp, revenue, item_quantity
    FROM raw_purchases
    QUALIFY ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY event_timestamp) = 1
    """
    run_table_query(client, "fct_orders", sql)

    # Log dropped duplicate purchases
    check = f"""
    SELECT
      (SELECT COUNT(*) FROM `{config.RAW_TABLE}` WHERE event_name = 'purchase') AS raw_cnt,
      (SELECT COUNT(*) FROM `{config.PROJECT_ID}.{config.MARTS_DATASET}.fct_orders`) AS dedup_cnt
    """
    r = list(client.query(check).result())[0]
    logging.info(f"purchase deduplication | raw={r.raw_cnt:,} | kept={r.dedup_cnt:,} | dropped={r.raw_cnt - r.dedup_cnt:,}")


def build_fct_order_items(client: bigquery.Client) -> None:
    sql = f"""
    WITH dedup_purchases AS (
      SELECT
        {rules.order_key_sql()} AS order_id,
        event_date_parsed AS order_date,
        items
      FROM `{config.RAW_TABLE}`
      WHERE event_name = 'purchase'
      QUALIFY ROW_NUMBER() OVER (PARTITION BY {rules.order_key_sql()} ORDER BY event_timestamp) = 1
    )
    SELECT
      p.order_id,
      p.order_date,
      item.item_id,
      item.item_name,
      COALESCE(NULLIF(item.item_category, ''), '(not set)') AS item_category,
      COALESCE(item.price_in_usd, item.price, 0.0) AS unit_price,
      COALESCE(item.quantity, 0) AS quantity,
      COALESCE(item.item_revenue_in_usd, item.item_revenue, COALESCE(item.price_in_usd, item.price, 0.0) * COALESCE(item.quantity, 0)) AS line_revenue
    FROM dedup_purchases p, UNNEST(p.items) AS item
    """
    run_table_query(client, "fct_order_items", sql)


def build_fct_sessions(client: bigquery.Client) -> None:
    channel_expr = rules.channel_sql_case("session_source", "session_medium")
    sql = f"""
    WITH events_base AS (
      SELECT
        {rules.session_key_sql()} AS session_key,
        user_pseudo_id,
        {rules.param_sql('ga_session_id', 'int_value')} AS ga_session_id,
        event_date_parsed,
        event_timestamp,
        event_name,
        {rules.param_sql('source')} AS ep_source,
        {rules.param_sql('medium')} AS ep_medium,
        {rules.param_sql('campaign')} AS ep_campaign,
        (SELECT COALESCE(value.string_value, CAST(value.int_value AS STRING))
         FROM UNNEST(event_params) WHERE key = 'session_engaged' LIMIT 1) AS session_engaged_val,
        COALESCE({rules.param_sql('engagement_time_msec', 'int_value')}, 0) AS engagement_time_msec,
        COALESCE(device.category, 'unknown') AS device_category,
        COALESCE(NULLIF(geo.country, ''), '(not set)') AS country
      FROM `{config.RAW_TABLE}`
    ),
    sessions_agg AS (
      SELECT
        session_key,
        user_pseudo_id,
        ga_session_id,
        MIN(event_date_parsed) AS session_date,
        TIMESTAMP_MICROS(MIN(event_timestamp)) AS session_start_ts,
        COALESCE(ARRAY_AGG(NULLIF(ep_source, '') IGNORE NULLS ORDER BY event_timestamp LIMIT 1)[SAFE_OFFSET(0)], '(direct)') AS session_source,
        COALESCE(ARRAY_AGG(NULLIF(ep_medium, '') IGNORE NULLS ORDER BY event_timestamp LIMIT 1)[SAFE_OFFSET(0)], '(none)') AS session_medium,
        COALESCE(ARRAY_AGG(NULLIF(ep_campaign, '') IGNORE NULLS ORDER BY event_timestamp LIMIT 1)[SAFE_OFFSET(0)], '(not set)') AS session_campaign,
        ANY_VALUE(device_category) AS device_category,
        ANY_VALUE(country) AS country,
        LOGICAL_OR(session_engaged_val = '1') AS is_engaged,
        SUM(engagement_time_msec) / 1000.0 AS engagement_time_sec,
        COUNTIF(event_name = 'page_view') AS page_views
      FROM events_base
      GROUP BY session_key, user_pseudo_id, ga_session_id
    ),
    orders_per_session AS (
      SELECT session_key, COUNT(*) AS orders, SUM(revenue) AS revenue
      FROM `{config.PROJECT_ID}.{config.MARTS_DATASET}.fct_orders`
      GROUP BY session_key
    )
    SELECT
      s.*,
      {channel_expr} AS channel,
      COALESCE(o.orders, 0) AS orders,
      COALESCE(o.revenue, 0.0) AS revenue
    FROM sessions_agg s
    LEFT JOIN orders_per_session o USING (session_key)
    """
    run_table_query(client, "fct_sessions", sql)


def build_agg_daily_channel(client: bigquery.Client) -> None:
    sql = f"""
    SELECT
      session_date,
      channel,
      device_category,
      COUNT(*) AS sessions,
      COUNTIF(is_engaged) AS engaged_sessions,
      COUNT(DISTINCT user_pseudo_id) AS users,
      SUM(orders) AS orders,
      SUM(revenue) AS revenue,
      SUM(engagement_time_sec) AS total_engagement_time_sec,
      SUM(page_views) AS page_views
    FROM `{config.PROJECT_ID}.{config.MARTS_DATASET}.fct_sessions`
    GROUP BY session_date, channel, device_category
    """
    run_table_query(client, "agg_daily_channel", sql)


def check_revenue_consistency(client: bigquery.Client) -> None:
    ds = f"{config.PROJECT_ID}.{config.MARTS_DATASET}"
    sql = f"""
    SELECT
      (SELECT ROUND(SUM(revenue), 2) FROM `{ds}.fct_orders`) AS orders_rev,
      (SELECT ROUND(SUM(revenue), 2) FROM `{ds}.fct_sessions`) AS sessions_rev,
      (SELECT ROUND(SUM(revenue), 2) FROM `{ds}.agg_daily_channel`) AS agg_rev
    """
    r = list(client.query(sql).result())[0]
    logging.info(f"Revenue check | fct_orders={r.orders_rev} | fct_sessions={r.sessions_rev} | agg_daily_channel={r.agg_rev}")
    if not (r.orders_rev == r.sessions_rev == r.agg_rev):
        raise ValueError(f"Revenue mismatch: {r}")
def build_v_order_items(client: bigquery.Client) -> None:
    ds = f"{config.PROJECT_ID}.{config.MARTS_DATASET}"
    sql = f"""
    CREATE OR REPLACE VIEW `{ds}.v_order_items` AS
    SELECT
      s.session_date,
      s.channel,
      s.device_category,
      i.order_id,
      i.item_name,
      i.item_category,
      i.quantity,
      i.line_revenue
    FROM `{ds}.fct_order_items` i
    JOIN `{ds}.fct_orders` o USING (order_id)
    JOIN `{ds}.fct_sessions` s USING (session_key)
    """
    client.query(sql).result()
    logging.info("v_order_items view created.")

def main() -> None:
    client = bigquery.Client(project=config.PROJECT_ID)
    client.create_dataset(f"{config.PROJECT_ID}.{config.MARTS_DATASET}", exists_ok=True)
    build_fct_orders(client)
    build_fct_order_items(client)
    build_fct_sessions(client)
    build_agg_daily_channel(client)
    check_revenue_consistency(client)
    build_v_order_items(client)




if __name__ == "__main__":
    main()