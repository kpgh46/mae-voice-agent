# All pickup numbers (1001–1004) are mock fixture IDs defined in tms.py's _mock_pickups().
from datetime import date, timedelta
from app.services.tms import lookup_pickup

today = date.today()
tomorrow = today + timedelta(days=1)
two_days_ago = today - timedelta(days=2)


def _fmt(d: date) -> str:
    return d.strftime("%Y-%m-%dT00:00:00.000")


def test_scheduled_today():
    # Pickup window is today — Sloane tells Quinn the ready/close times.
    result = lookup_pickup(1001)
    assert result["branch"] == "SCHEDULED"
    assert result["pkup_status"] == "CURRENT"
    assert result["pkup_ready_dte"] == _fmt(today)
    assert result["ship_name"] == "KEYSTONE MANUFACTURING"
    assert result["ship_city"] == "PITTSBURGH"
    assert result["ship_state"] == "Pennsylvania"
    assert result["pkup_ready_tim"] == "09:00"
    assert result["pkup_close_tim"] == "15:30"


def test_rolled():
    # pkup_ready_dte is tomorrow with status CURRENT — pickup was missed and rescheduled (rolled).
    # Sloane responds with the rolled/rescheduled branch of the script.
    result = lookup_pickup(1002)
    assert result["branch"] == "ROLLED"
    assert result["pkup_status"] == "CURRENT"
    assert result["pkup_ready_dte"] == _fmt(tomorrow)
    assert result["pkup_ready_tim"] == "13:00"
    assert result["pkup_close_tim"] == "16:00"


def test_no_freight_with_signature():
    # PUSeqStatus 89 is the TMS code for "no freight" — freight was not available at pickup.
    # Signature present means a driver made contact; Sloane includes that in the response.
    result = lookup_pickup(1003)
    assert result["branch"] == "NO_FREIGHT"
    assert result["pkup_status"] == "COMPLETE"
    assert result["PUSeqStatus"] == 89
    assert result["pkup_made_dte"] == _fmt(two_days_ago)
    assert result["pkup_made_tim"] == "10:30"
    assert result["signature"] == "J. ROBERTS"


def test_no_freight_without_signature():
    # Same no-freight status but no signature — Sloane's response omits contact confirmation.
    result = lookup_pickup(1004)
    assert result["branch"] == "NO_FREIGHT"
    assert result["pkup_status"] == "COMPLETE"
    assert result["PUSeqStatus"] == 89
    assert result["signature"] is None


def test_not_found():
    result = lookup_pickup(999999)
    assert result["error"] == "not_found"
    assert result["pkup_nbr"] == 999999
