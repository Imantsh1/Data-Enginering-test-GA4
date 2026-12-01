import argparse
import csv
import logging
from datetime import date, datetime, timedelta
from pathlib import Path

from google.api_core.exceptions import NotFound
from google.cloud import bigquery

import config

EPOCH = date(1970, 1, 1)
LOG_PATH = Path("outputs/ingestion_log.csv")
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")


def date_range(start: date, end: date) -> list[str]:
    return [(start + timedelta(days=i)).strftime("%Y%m%d") for i in range((end - start).days + 1)]


def compute_missing_dates(start: date, end: date, existing: set[str]) -> list[str]:
    return [d for d in date_range(start, end) if d not in existing]


def to_unix_day(day: str) -> int:
    return (datetime.strptime(day, "%Y%m%d").date() - EPOCH).days


def from_unix_day(unix_day: int) -> str:
    return (EPOCH + timedelta(days=unix_day)).strftime("%Y%m%d")


def get_existing_partitions(client: bigquery.Client) -> set[str]:
    query = f"""
        SELECT partition_id
        FROM `{config.PROJECT_ID}.{config.RAW_DATASET}.INFORMATION_SCHEMA.PARTITIONS`
        WHERE table_name = '{config.RAW_TABLE_NAME}'
          AND total_rows > 0
          AND partition_id NOT IN ('__NULL__', '__UNPARTITIONED__')
    """
    try:
        return {from_unix_day(int(r.partition_id)) for r in client.query(query).result()}
    except NotFound:
        return set()


def log_to_csv(day: str, rows: int, bytes_billed: int) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    exists = LOG_PATH.exists()
    with LOG_PATH.open("a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if not exists:
            writer.writerow(["timestamp", "date", "rows_loaded", "bytes_billed"])
        writer.writerow([datetime.now().isoformat(timespec="seconds"), day, rows, bytes_billed])


def ingest_day(client: bigquery.Client, day: str) -> None:
    unix_day = to_unix_day(day)
    sql = f"""
        SELECT
            *,
            PARSE_DATE('%Y%m%d', event_date) AS event_date_parsed,
            UNIX_DATE(PARSE_DATE('%Y%m%d', event_date)) AS event_date_unix
        FROM `{config.SOURCE_TABLE_PREFIX}{day}`
    """
    job_config = bigquery.QueryJobConfig(
        destination=f"{config.RAW_TABLE}${unix_day}",
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
        range_partitioning=bigquery.RangePartitioning(
            field="event_date_unix",
            range_=bigquery.PartitionRange(start=18500, end=19000, interval=1),
        ),
        clustering_fields=["event_name", "user_pseudo_id"],
    )
    job = client.query(sql, job_config=job_config)
    job.result()
    rows = client.get_table(f"{config.SOURCE_TABLE_PREFIX}{day}").num_rows or 0
    bytes_billed = job.total_bytes_billed or 0
    logging.info(f"day={day} | rows={rows:,} | bytes_billed={bytes_billed:,}")
    log_to_csv(day, rows, bytes_billed)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", required=True, help="YYYY-MM-DD")
    parser.add_argument("--end", required=True, help="YYYY-MM-DD")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--recreate", action="store_true", help="Drop old raw table first")
    args = parser.parse_args()

    client = bigquery.Client(project=config.PROJECT_ID)
    client.create_dataset(f"{config.PROJECT_ID}.{config.RAW_DATASET}", exists_ok=True)
    if args.recreate:
        client.delete_table(config.RAW_TABLE, not_found_ok=True)

    existing = set() if args.force else get_existing_partitions(client)
    to_load = compute_missing_dates(date.fromisoformat(args.start), date.fromisoformat(args.end), existing)
    if not to_load:
        logging.info("No missing dates to ingest.")
        return

    for day in to_load:
        ingest_day(client, day)


if __name__ == "__main__":
    main()