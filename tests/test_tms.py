import pytest
from app.services.tms import lookup_pickup


def test_scheduled_pickup():
    result = lookup_pickup("123456")
    assert result["status"] == "scheduled"
    assert result["shipper_name"] == "Acme Manufacturing"
    assert result["city"] == "Pittsburgh"
    assert result["state"] == "PA"
    assert result["pickup_window"]["start"] == "8:00 AM"
    assert result["pickup_window"]["end"] == "12:00 PM"


def test_rolled_pickup():
    result = lookup_pickup("234567")
    assert result["status"] == "rolled"
    assert result["shipper_name"] == "Steel Valley Goods"
    assert result["pickup_window"]["start"] == "1:00 PM"


def test_no_freight_with_signature():
    result = lookup_pickup("345678")
    assert result["status"] == "no_freight"
    assert result["attempted_date"] == "May 11, 2026"
    assert result["attempted_time"] == "10:30 AM"
    assert result["signature_name"] == "J. Roberts"


def test_no_freight_without_signature():
    result = lookup_pickup("456789")
    assert result["status"] == "no_freight"
    assert result["signature_name"] == ""


def test_not_found():
    result = lookup_pickup("000000")
    assert result["error"] == "not_found"
    assert result["pickup_number"] == "000000"
