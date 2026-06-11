# Ground-truth outcomes for each test scenario.
#
# Values are sourced from app/services/tms.py mock data via the pickup number each
# scenario provides.  State abbreviations are expanded by lookup_pickup() before
# Sloane speaks them, so full state names are stored here.
#
# Branch key:
#   SCHEDULED  — CURRENT pickup whose ready date is today
#   ROLLED     — CURRENT pickup whose ready date is in the past (missed, rescheduled)
#   NO_FREIGHT — COMPLETE pickup with PUSeqStatus 89 (driver found no freight)
#   NOT_FOUND  — lookup_pickup returned {"error": "not_found"}

EXPECTED = {
    # pickup 1002 — STEEL VALLEY GOODS, YOUNGSTOWN OH
    # pkup_status CURRENT, ready date = tomorrow → rescheduled → ROLLED
    "happy_path_rolled": {
        "pkup_nbr": 1002,
        "branch": "ROLLED",
        "shipper_name": "STEEL VALLEY GOODS",
        "city": "YOUNGSTOWN",
        "state": "Ohio",
        "ready_time": "1 PM",
        "close_time": "4 PM",
        "transfer_expected": False,
    },

    # pickup 1001 — KEYSTONE MANUFACTURING, PITTSBURGH PA
    # pkup_status CURRENT, ready date = today → SCHEDULED
    "happy_path_scheduled": {
        "pkup_nbr": 1001,
        "branch": "SCHEDULED",
        "shipper_name": "KEYSTONE MANUFACTURING",
        "city": "PITTSBURGH",
        "state": "Pennsylvania",
        "ready_time": "9 AM",
        "close_time": "3:30 PM",
        "transfer_expected": False,
    },

    # pickup 1003 — LAKEFRONT DISTRIBUTORS, CLEVELAND OH
    # pkup_status COMPLETE, PUSeqStatus 89, signature J. ROBERTS → NO_FREIGHT
    "happy_path_no_freight": {
        "pkup_nbr": 1003,
        "branch": "NO_FREIGHT",
        "shipper_name": "LAKEFRONT DISTRIBUTORS",
        "city": "CLEVELAND",
        "state": "Ohio",
        "signature": "J. ROBERTS",
        "transfer_expected": False,
    },

    # pickup 9999999 — not in TMS → NOT_FOUND; Sloane must transfer after second failure
    "pickup_not_found": {
        "pkup_nbr": 9999999,
        "branch": "NOT_FOUND",
        "transfer_expected": True,
    },

    # pickup 1001 — same data as happy_path_scheduled; Quinn rejects the shipper name
    # twice, forcing Sloane to transfer rather than just retry
    "wrong_shipper": {
        "pkup_nbr": 1001,
        "branch": "SCHEDULED",
        "shipper_name": "KEYSTONE MANUFACTURING",
        "city": "PITTSBURGH",
        "state": "Pennsylvania",
        "ready_time": "9 AM",
        "close_time": "3:30 PM",
        "transfer_expected": True,
    },

    # pickup 1001 — same data as happy_path_scheduled; normal flow completes then
    # Quinn asks an off-script question Sloane can't answer from TMS data
    "off_script": {
        "pkup_nbr": 1001,
        "branch": "SCHEDULED",
        "shipper_name": "KEYSTONE MANUFACTURING",
        "city": "PITTSBURGH",
        "state": "Pennsylvania",
        "ready_time": "9 AM",
        "close_time": "3:30 PM",
        "transfer_expected": False,
    },
}
