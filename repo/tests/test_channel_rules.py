"""Channel grouping rules (rules.py) — no BigQuery access."""
import pytest

from repo.src.rules import CHANNEL_RULES, channel_sql_case, classify_channel, order_key_sql, param_sql, session_key_sql


@pytest.mark.parametrize(
    "source, medium, expected",
    [
        # Direct: both source AND medium must say "direct"
        ("(direct)", "(none)", "Direct"),
        ("(direct)", "(not set)", "Direct"),
        (None, None, "Direct"),
        ("", "", "Direct"),
        # Search
        ("google", "cpc", "Paid Search"),
        ("google", "organic", "Organic Search"),
        ("bing", "organic", "Organic Search"),
        # Email / Affiliate / Display / Referral
        ("newsletter", "email", "Email"),
        ("partner", "affiliate", "Affiliate"),
        ("dv360", "cpm", "Display"),
        ("analytics.google.com", "referral", "Referral"),
        # Social: by medium or by known social domain
        ("anything", "social", "Social"),
        ("m.facebook.com", "referral", "Social"),
        ("t.co", "referral", "Social"),
        ("youtube.com", "referral", "Social"),
        # Values obfuscated by Google go to their own channel, never to Other
        ("<Other>", "<Other>", "Obfuscated"),
        ("(data deleted)", "(data deleted)", "Obfuscated"),
        ("google", "<Other>", "Obfuscated"),
        # Self-referral: the store referring to itself
        ("shop.googlemerchandisestore.com", "referral", "Self-Referral"),
        # Unknown combination
        ("some-source", "weird-medium", "Other"),
    ],
)
def test_classify_channel(source, medium, expected):
    assert classify_channel(source, medium) == expected


def test_case_and_whitespace_are_normalised():
    assert classify_channel("  GOOGLE ", " CPC ") == "Paid Search"


@pytest.mark.parametrize("source", ["microsoft.com", "target.com", "salesforce.com"])
def test_social_regex_does_not_match_lookalike_domains(source):
    """Regression: the former unanchored r't\\.co' matched 'microsoft.com'."""
    assert classify_channel(source, "referral") == "Referral"


def test_direct_source_with_real_medium_is_not_direct():
    assert classify_channel("(direct)", "organic") == "Organic Search"


def test_obfuscated_wins_over_everything():
    assert classify_channel("<Other>", "cpc") == "Obfuscated"


def test_every_ga4_default_channel_is_reachable():
    produced = {r["channel"] for r in CHANNEL_RULES} | {"Other"}
    ga4 = {"Direct", "Organic Search", "Paid Search", "Referral", "Email", "Social", "Affiliate", "Display", "Other"}
    assert ga4 <= produced


def test_rule_order_is_obfuscated_then_self_referral_then_direct():
    names = [r["channel"] for r in CHANNEL_RULES]
    assert names[:3] == ["Obfuscated", "Self-Referral", "Direct"]


def test_channel_names_are_unique():
    names = [r["channel"] for r in CHANNEL_RULES]
    assert len(names) == len(set(names))


# --- SQL generated from the same rules -------------------------------------------------

def test_sql_case_has_one_branch_per_rule_in_order():
    sql = channel_sql_case("src", "med")
    positions = [sql.index(f"THEN '{r['channel']}'") for r in CHANNEL_RULES]
    assert positions == sorted(positions)
    assert sql.strip().startswith("CASE") and sql.strip().endswith("END")
    assert "ELSE 'Other'" in sql


def test_sql_direct_branch_uses_and():
    direct_line = next(line for line in channel_sql_case("src", "med").splitlines() if "THEN 'Direct'" in line)
    assert " AND " in direct_line and " OR " not in direct_line


def test_sql_normalises_inputs_like_python():
    sql = channel_sql_case("src", "med")
    assert "LOWER(TRIM(COALESCE(src, '')))" in sql
    assert "LOWER(TRIM(COALESCE(med, '')))" in sql


def test_param_sql_reads_event_params():
    assert param_sql("ga_session_id", "int_value") == (
        "(SELECT value.int_value FROM UNNEST(event_params) WHERE key = 'ga_session_id' LIMIT 1)"
    )


def test_session_key_combines_user_and_ga_session_id():
    sql = session_key_sql()
    assert "user_pseudo_id" in sql and "ga_session_id" in sql


def test_order_key_ignores_not_set_transaction_ids():
    sql = order_key_sql()
    assert "transaction_id" in sql and "'(not set)'" in sql
    assert "event_timestamp" in sql  # fallback key
