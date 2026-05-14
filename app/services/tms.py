_MOCK_PICKUPS = {
    "123456": {
        "status": "scheduled",
        "shipper_name": "Acme Manufacturing",
        "city": "Pittsburgh",
        "state": "PA",
        "pickup_window": {"start": "8:00 AM", "end": "12:00 PM"},
        "attempted_date": "",
        "attempted_time": "",
        "signature_name": "",
    },
    "234567": {
        "status": "rolled",
        "shipper_name": "Steel Valley Goods",
        "city": "Youngstown",
        "state": "OH",
        "pickup_window": {"start": "1:00 PM", "end": "4:00 PM"},
        "attempted_date": "",
        "attempted_time": "",
        "signature_name": "",
    },
    "345678": {
        "status": "no_freight",
        "shipper_name": "Lakefront Distributors",
        "city": "Cleveland",
        "state": "OH",
        "pickup_window": {},
        "attempted_date": "May 11, 2026",
        "attempted_time": "10:30 AM",
        "signature_name": "J. Roberts",
    },
    "456789": {
        "status": "no_freight",
        "shipper_name": "Penn Basin Supply",
        "city": "Erie",
        "state": "PA",
        "pickup_window": {},
        "attempted_date": "May 12, 2026",
        "attempted_time": "2:15 PM",
        "signature_name": "",  # triggers "we do not have this information noted"
    },
}


def lookup_pickup(pickup_number: str) -> dict:
    record = _MOCK_PICKUPS.get(pickup_number)
    if record is None:
        return {"error": "not_found", "pickup_number": pickup_number}
    return record
