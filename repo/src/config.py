import os
from dotenv import load_dotenv

load_dotenv()

PROJECT_ID = os.environ["GCP_PROJECT_ID"]
RAW_DATASET = os.getenv("RAW_DATASET", "raw")
RAW_TABLE_NAME = os.getenv("RAW_TABLE", "ga4_events")
MARTS_DATASET = os.getenv("MARTS_DATASET", "marts")

SOURCE_TABLE_PREFIX = "bigquery-public-data.ga4_obfuscated_sample_ecommerce.events_"
RAW_TABLE = f"{PROJECT_ID}.{RAW_DATASET}.{RAW_TABLE_NAME}"