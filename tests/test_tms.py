# All pickup numbers (1001–1004) are mock fixture IDs defined in tms.py's _MOCK_DATA dict.
from app.services.tms import lookup_pickup


def test_scheduled_today():
    # Pickup window is today — Mae tells Quinn the ready/close times.
    result = lookup_pickup(1001)
    assert result["pkup_status"] == "CURRENT"
    assert result["pkup_ready_dte"] == "2026-05-18T00:00:00.000"
    assert result["ship_name"] == "ACME MANUFACTURING"
    assert result["ship_city"] == "PITTSBURGH"
    assert result["ship_state"] == "Pennsylvania"
    assert result["pkup_ready_tim"] == "09:00"
    assert result["pkup_close_tim"] == "15:30"


def test_rolled():
    # pkup_ready_dte is in the past with status CURRENT — pickup window was missed (rolled).
    # Mae responds with the rolled/rescheduled branch of the script.
    result = lookup_pickup(1002)
    assert result["pkup_status"] == "CURRENT"
    assert result["pkup_ready_dte"] == "2026-05-20T00:00:00.000"
    assert result["pkup_ready_tim"] == "13:00"
    assert result["pkup_close_tim"] == "16:00"


def test_no_freight_with_signature():
    # PUSeqStatus 89 is the TMS code for "no freight" — freight was not available at pickup.
    # Signature present means a driver made contact; Mae includes that in the response.
    result = lookup_pickup(1003)
    assert result["pkup_status"] == "COMPLETE"
    assert result["PUSeqStatus"] == 89
    assert result["pkup_made_dte"] == "2026-05-17T00:00:00.000"
    assert result["pkup_made_tim"] == "10:30"
    assert result["signature"] == "J. ROBERTS"


def test_no_freight_without_signature():
    # Same no-freight status but no signature — Mae's response omits contact confirmation.
    result = lookup_pickup(1004)
    assert result["pkup_status"] == "COMPLETE"
    assert result["PUSeqStatus"] == 89
    assert result["signature"] is None


def test_not_found():
    result = lookup_pickup(999999)
    assert result["error"] == "not_found"
    assert result["pkup_nbr"] == 999999
