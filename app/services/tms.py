import logging
from datetime import date, datetime, timedelta

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


def _fmt(d: date) -> str:
    return d.strftime("%Y-%m-%dT00:00:00.000")


# When USE_MOCK_TMS is false, lookup_pickup calls the Azure Function gateway
# (see _fetch_from_function), which queries the TMS. This mock stands in for
# that during local development.
def _mock_pickups() -> dict:
    today = date.today()
    tomorrow = today + timedelta(days=1)
    two_days_ago = today - timedelta(days=2)
    return {
        1411560: {
            "pkup_nbr": 1411560,
            "pkup_status": "CURRENT",
            "pkup_ready_dte": _fmt(today),
            "pkup_ready_tim": "09:00",
            "pkup_close_tim": "15:30",
            "pkup_made_dte": None,
            "pkup_made_tim": None,
            "ship_name": "KEYSTONE MANUFACTURING",
            "ship_city": "PITTSBURGH",
            "ship_state": "PA",
            "PUSeqStatus": None,
            "signature": None,
            "pkupship_count": 1,
        },
        1411089: {
            "pkup_nbr": 1411089,
            "pkup_status": "CURRENT",
            "pkup_ready_dte": _fmt(tomorrow),
            "pkup_ready_tim": "13:00",
            "pkup_close_tim": "16:00",
            "pkup_made_dte": None,
            "pkup_made_tim": None,
            "ship_name": "STEEL VALLEY GOODS",
            "ship_city": "YOUNGSTOWN",
            "ship_state": "OH",
            "PUSeqStatus": None,
            "signature": None,
            "pkupship_count": 1,
        },
        1415006: {
            "pkup_nbr": 1415006,
            "pkup_status": "COMPLETE",
            "pkup_ready_dte": _fmt(two_days_ago),
            "pkup_ready_tim": "08:00",
            "pkup_close_tim": "12:00",
            "pkup_made_dte": _fmt(two_days_ago),
            "pkup_made_tim": "10:30",
            "ship_name": "LAKEFRONT DISTRIBUTORS",
            "ship_city": "CLEVELAND",
            "ship_state": "OH",
            "PUSeqStatus": 89,
            "signature": "J. ROBERTS",
            "pkupship_count": 1,
        },
        1411204: {
            "pkup_nbr": 1411204,
            "pkup_status": "COMPLETE",
            "pkup_ready_dte": _fmt(two_days_ago),
            "pkup_ready_tim": "08:00",
            "pkup_close_tim": "12:00",
            "pkup_made_dte": _fmt(two_days_ago),
            "pkup_made_tim": "14:15",
            "ship_name": "PENN BASIN SUPPLY",
            "ship_city": "ERIE",
            "ship_state": "PA",
            "PUSeqStatus": 56,
            "signature": None,
            "pkupship_count": 1,
        },
        1411677: {
            "pkup_nbr": 1411677,
            "pkup_status": "COMPLETE",
            "pkup_ready_dte": _fmt(two_days_ago),
            "pkup_ready_tim": "08:30",
            "pkup_close_tim": "13:00",
            "pkup_made_dte": _fmt(two_days_ago),
            "pkup_made_tim": "11:00",
            "ship_name": "RIVERBEND LOGISTICS",
            "ship_city": "AKRON",
            "ship_state": "OH",
            "PUSeqStatus": 2,
            "signature": None,
            "pkupship_count": 1,
        },
        1412008: {
            "pkup_nbr": 1412008,
            "pkup_status": "COMPLETE",
            "pkup_ready_dte": _fmt(two_days_ago),
            "pkup_ready_tim": "09:00",
            "pkup_close_tim": "14:00",
            "pkup_made_dte": _fmt(two_days_ago),
            "pkup_made_tim": "12:15",
            "ship_name": "TRI-STATE FREIGHT",
            "ship_city": "CANTON",
            "ship_state": "OH",
            "PUSeqStatus": 53,
            "signature": None,
            "pkupship_count": 1,
        },
        1412345: {
            "pkup_nbr": 1412345,
            "pkup_status": "COMPLETE",
            "pkup_ready_dte": _fmt(two_days_ago),
            "pkup_ready_tim": "08:00",
            "pkup_close_tim": "12:00",
            "pkup_made_dte": _fmt(two_days_ago),
            "pkup_made_tim": "10:00",
            "ship_name": "NORTHCOAST DISTRIBUTING",
            "ship_city": "TOLEDO",
            "ship_state": "OH",
            "PUSeqStatus": 89,
            "signature": "M. GARZA",
            "pkupship_count": 2,
        },
    }


# TMS stores state as a two-letter abbreviation; Sloane speaks the full name to Quinn.
_STATE_NAMES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah",
    "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming",
}


def _to_int(value: object, default: int = 0) -> int:
    # The Azure Function's JSON serialization of SQL Server numeric columns
    # isn't guaranteed to always be a JSON number rather than a numeric string;
    # coerce so branch/ambiguity comparisons below don't silently mismatch.
    return default if value is None else int(value)


def _compute_branch(record: dict) -> str:
    pu_seq_status = _to_int(record["PUSeqStatus"])
    if record["pkup_status"] == "COMPLETE" and pu_seq_status in (56, 89):
        return "NO_FREIGHT"
    if record["pkup_status"] == "COMPLETE" and pu_seq_status in (2, 53):
        return "TRANSFER"
    return "PENDING"


def _humanize_date(value: str | None) -> str | None:
    if value is None:
        return None
    return datetime.fromisoformat(value).strftime("%B %-d, %Y")


def _postprocess(record: dict) -> dict:
    # Multiple pkupship rows means PUSeqStatus/signature in this flat record
    # came from an arbitrary row and can't be trusted for branching.
    if _to_int(record.get("pkupship_count"), default=1) > 1:
        return {"error": "tms_error", "pkup_nbr": record["pkup_nbr"]}
    result = dict(record)
    result["ship_state"] = _STATE_NAMES.get(result["ship_state"], result["ship_state"])
    result["pkup_ready_dte"] = _humanize_date(result["pkup_ready_dte"])
    result["pkup_made_dte"] = _humanize_date(result["pkup_made_dte"])
    result["branch"] = _compute_branch(record)
    return result


async def _fetch_from_function(pkup_nbr: int) -> dict:
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                settings.tms_function_url,
                params={"pkup_nbr": pkup_nbr},
                headers={"x-functions-key": settings.tms_function_key},
                timeout=10,
            )
    except httpx.HTTPError as exc:
        logger.error("TMS function request failed: %s", exc)
        return {"error": "tms_error", "pkup_nbr": pkup_nbr}
    if resp.status_code == 404:
        return {"error": "not_found", "pkup_nbr": pkup_nbr}
    if resp.status_code != 200:
        logger.error("TMS function returned %d: %s", resp.status_code, resp.text)
        return {"error": "tms_error", "pkup_nbr": pkup_nbr}
    try:
        return _postprocess(resp.json())
    except (ValueError, KeyError) as exc:
        logger.error("TMS function returned unparseable response: %s", exc)
        return {"error": "tms_error", "pkup_nbr": pkup_nbr}


async def lookup_pickup(pkup_nbr: int) -> dict:
    # Safety net: reject a pickup number longer than the allowed maximum before querying
    # and return not_found so Sloane re-asks (the same path a genuine miss takes) instead
    # of looking up a number the caller never gave. Catches length-inflating corruption
    # like 1411560 -> 14115600; a same-length error still passes.
    max_length = settings.pickup_number_max_length
    if max_length and len(str(pkup_nbr)) > max_length:
        logger.info("Pickup number %s exceeds %d digits; treating as not_found", pkup_nbr, max_length)
        return {"error": "not_found", "pkup_nbr": pkup_nbr}
    if not settings.use_mock_tms:
        return await _fetch_from_function(pkup_nbr)
    record = _mock_pickups().get(pkup_nbr)
    if record is None:
        return {"error": "not_found", "pkup_nbr": pkup_nbr}
    return _postprocess(record)
