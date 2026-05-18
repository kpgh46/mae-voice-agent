_MOCK_PICKUPS = {
    1001: {
        "pkup_nbr": 1001,
        "pkup_status": "CURRENT",
        "pkup_ready_dte": "2026-05-18T00:00:00.000",
        "pkup_ready_tim": "09:00",
        "pkup_close_tim": "15:30",
        "pkup_made_dte": None,
        "pkup_made_tim": None,
        "ship_name": "ACME MANUFACTURING",
        "ship_city": "PITTSBURGH",
        "ship_state": "PA",
        "PUSeqStatus": None,
        "signature": None,
    },
    1002: {
        "pkup_nbr": 1002,
        "pkup_status": "CURRENT",
        "pkup_ready_dte": "2026-05-20T00:00:00.000",
        "pkup_ready_tim": "13:00",
        "pkup_close_tim": "16:00",
        "pkup_made_dte": None,
        "pkup_made_tim": None,
        "ship_name": "STEEL VALLEY GOODS",
        "ship_city": "YOUNGSTOWN",
        "ship_state": "OH",
        "PUSeqStatus": None,
        "signature": None,
    },
    1003: {
        "pkup_nbr": 1003,
        "pkup_status": "COMPLETE",
        "pkup_ready_dte": "2026-05-17T00:00:00.000",
        "pkup_ready_tim": "08:00",
        "pkup_close_tim": "12:00",
        "pkup_made_dte": "2026-05-17T00:00:00.000",
        "pkup_made_tim": "10:30",
        "ship_name": "LAKEFRONT DISTRIBUTORS",
        "ship_city": "CLEVELAND",
        "ship_state": "OH",
        "PUSeqStatus": 89,
        "signature": "J. ROBERTS",
    },
    1004: {
        "pkup_nbr": 1004,
        "pkup_status": "COMPLETE",
        "pkup_ready_dte": "2026-05-17T00:00:00.000",
        "pkup_ready_tim": "08:00",
        "pkup_close_tim": "12:00",
        "pkup_made_dte": "2026-05-17T00:00:00.000",
        "pkup_made_tim": "14:15",
        "ship_name": "PENN BASIN SUPPLY",
        "ship_city": "ERIE",
        "ship_state": "PA",
        "PUSeqStatus": 89,
        "signature": None,
    },
}


def lookup_pickup(pkup_nbr: int) -> dict:
    record = _MOCK_PICKUPS.get(pkup_nbr)
    if record is None:
        return {"error": "not_found", "pkup_nbr": pkup_nbr}
    return record
