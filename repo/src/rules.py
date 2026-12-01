import re

# Readable channel rules evaluated in order (shared by Python tests & BigQuery SQL)
CHANNEL_RULES = [
    {"channel": "Obfuscated",    "sources": ["<other>", "(data deleted)"], "mediums": ["<other>", "(data deleted)"]},
    {"channel": "Self-Referral", "source_regex": r"googlemerchandisestore\.com"},
    {"channel": "Direct",        "sources": ["(direct)", ""], "mediums": ["(none)", "(not set)", ""]},
    {"channel": "Paid Search",   "mediums": ["cpc", "ppc", "paidsearch"]},
    {"channel": "Organic Search","mediums": ["organic"]},
    {"channel": "Email",         "mediums": ["email", "e-mail", "e_mail", "e mail"]},
    {"channel": "Social",        "mediums": ["social", "social-network", "social-media", "sm", "social network", "social media"],
                                 # Anchored on domain boundaries: an unanchored "t\.co" also matched "microsoft.com".
                                 "source_regex": r"(^|\.)(facebook|instagram|twitter|linkedin|youtube|pinterest|reddit)\.|^t\.co$"},
    {"channel": "Affiliate",     "mediums": ["affiliate"]},
    {"channel": "Display",       "mediums": ["display", "cpm", "banner"]},
    {"channel": "Referral",      "mediums": ["referral"]},
]


def classify_channel(source: str | None, medium: str | None) -> str:
    """Pure Python version for offline unit tests."""
    s = (source or "").strip().lower()
    m = (medium or "").strip().lower()
    for rule in CHANNEL_RULES:
        if rule["channel"] == "Direct":
            if s in rule["sources"] and m in rule["mediums"]:
                return "Direct"
            continue
        if "sources" in rule and s in rule["sources"]:
            return rule["channel"]
        if "mediums" in rule and m in rule["mediums"]:
            return rule["channel"]
        if "source_regex" in rule and re.search(rule["source_regex"], s):
            return rule["channel"]
    return "Other"


def channel_sql_case(source_col: str, medium_col: str) -> str:
    """Compiles CHANNEL_RULES into a BigQuery CASE statement."""
    s = f"LOWER(TRIM(COALESCE({source_col}, '')))"
    m = f"LOWER(TRIM(COALESCE({medium_col}, '')))"
    lines = ["CASE"]
    for rule in CHANNEL_RULES:
        ch = rule["channel"]
        conds = []
        if "sources" in rule:
            vals = ", ".join(f"'{v}'" for v in rule["sources"])
            conds.append(f"{s} IN ({vals})")
        if "mediums" in rule:
            vals = ", ".join(f"'{v}'" for v in rule["mediums"])
            conds.append(f"{m} IN ({vals})")
        if "source_regex" in rule:
            conds.append(f"REGEXP_CONTAINS({s}, r'{rule['source_regex']}')")
        joiner = " AND " if ch == "Direct" else " OR "
        lines.append(f"  WHEN {joiner.join(conds)} THEN '{ch}'")
    lines.append("  ELSE 'Other'\nEND")
    return "\n".join(lines)


def param_sql(key: str, val_type: str = "string_value") -> str:
    return f"(SELECT value.{val_type} FROM UNNEST(event_params) WHERE key = '{key}' LIMIT 1)"


def session_key_sql() -> str:
    return f"CONCAT(user_pseudo_id, '_', COALESCE(CAST({param_sql('ga_session_id', 'int_value')} AS STRING), 'unknown'))"


def order_key_sql() -> str:
    return (
        "COALESCE("
        "NULLIF(NULLIF(TRIM(ecommerce.transaction_id), ''), '(not set)'), "
        "CONCAT(user_pseudo_id, '_', CAST(event_timestamp AS STRING))"
        ")"
    )