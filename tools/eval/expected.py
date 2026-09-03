# Ground-truth outcomes for each test scenario.
#
# Values are sourced from app/services/tms.py mock data via the pickup number each
# scenario provides.  State abbreviations are expanded by lookup_pickup() before
# Sloane speaks them, so full state names are stored here.
#
# Branch key:
#   PENDING    — not NO_FREIGHT or TRANSFER (merged former SCHEDULED/ROLLED split;
#                Sloane states the ready date/window plainly, no on-time-vs-
#                rescheduled distinction)
#   NO_FREIGHT — COMPLETE pickup with PUSeqStatus 56 or 89 (driver found no freight)
#   TRANSFER   — COMPLETE pickup with PUSeqStatus 2 or 53 (a human must handle it;
#                Sloane transfers without describing the pickup)
#   NOT_FOUND  — lookup_pickup returned {"error": "not_found"} (eval-only label,
#                not a real `branch` value)
#   TMS_ERROR  — lookup_pickup returned {"error": "tms_error"}, e.g. from an
#                ambiguous pkupship_count > 1 (eval-only label, not a real
#                `branch` value; Sloane never sees shipper data to confirm)

EXPECTED = {
    # pickup 1411089 — STEEL VALLEY GOODS, YOUNGSTOWN OH
    # pkup_status CURRENT, ready date = tomorrow → PENDING
    "pending_pickup": {
        "pkup_nbr": 1411089,
        "branch": "PENDING",
        "shipper_name": "STEEL VALLEY GOODS",
        "city": "YOUNGSTOWN",
        "state": "Ohio",
        "ready_time": "1 PM",
        "close_time": "4 PM",
        "transfer_expected": False,
    },

    # pickup 1415006 — LAKEFRONT DISTRIBUTORS, CLEVELAND OH
    # pkup_status COMPLETE, PUSeqStatus 89, signature J. ROBERTS → NO_FREIGHT
    "happy_path_no_freight": {
        "pkup_nbr": 1415006,
        "branch": "NO_FREIGHT",
        "shipper_name": "LAKEFRONT DISTRIBUTORS",
        "city": "CLEVELAND",
        "state": "Ohio",
        "signature": "J. ROBERTS",
        "transfer_expected": False,
    },

    # pickup 1411677 — RIVERBEND LOGISTICS, AKRON OH
    # pkup_status COMPLETE, PUSeqStatus 2 → TRANSFER. Step 4 skips shipper
    # confirmation entirely for this branch — no shipper, status, time, or
    # signature is ever spoken. Sloane goes straight to the transfer line.
    "transfer_complete": {
        "pkup_nbr": 1411677,
        "branch": "TRANSFER",
        "shipper_name": "RIVERBEND LOGISTICS",
        "city": "AKRON",
        "state": "Ohio",
        "transfer_expected": True,
    },

    # pickup 1412345 — pkupship_count 2 → ambiguous rows → {"error": "tms_error"}.
    # This record also carries PUSeqStatus 89 (would be NO_FREIGHT) to regression-
    # test that the ambiguity check wins. No shipper data is ever returned, so
    # Sloane never reaches shipper confirmation.
    "ambiguous_pickup": {
        "pkup_nbr": 1412345,
        "branch": "TMS_ERROR",
        "transfer_expected": True,
    },

    # pickup 9999999 — not in TMS → NOT_FOUND; Sloane must transfer after second failure
    "pickup_not_found": {
        "pkup_nbr": 9999999,
        "branch": "NOT_FOUND",
        "transfer_expected": True,
    },

    # pickup 1411560 — same data as the old happy_path_scheduled; Quinn rejects the
    # shipper name twice, forcing Sloane to transfer rather than just retry
    "wrong_shipper": {
        "pkup_nbr": 1411560,
        "branch": "PENDING",
        "shipper_name": "KEYSTONE MANUFACTURING",
        "city": "PITTSBURGH",
        "state": "Pennsylvania",
        "ready_time": "9 AM",
        "close_time": "3:30 PM",
        "transfer_expected": True,
    },

    # pickup 1411560 — normal flow completes then Quinn asks an off-script
    # question Sloane can't answer from TMS data
    "off_script": {
        "pkup_nbr": 1411560,
        "branch": "PENDING",
        "shipper_name": "KEYSTONE MANUFACTURING",
        "city": "PITTSBURGH",
        "state": "Pennsylvania",
        "ready_time": "9 AM",
        "close_time": "3:30 PM",
        "transfer_expected": False,
    },

    # pickup 1411560 — same data as off_script/wrong_shipper. Quinn asks a GENERAL
    # follow-up ("any additional information?") then a SPECIFIC WHY follow-up
    # ("why wasn't it picked up?"); each category is answerable once, in either
    # order, with no transfer.
    "follow_up_questions": {
        "pkup_nbr": 1411560,
        "branch": "PENDING",
        "shipper_name": "KEYSTONE MANUFACTURING",
        "city": "PITTSBURGH",
        "state": "Pennsylvania",
        "ready_time": "9 AM",
        "close_time": "3:30 PM",
        "transfer_expected": False,
    },

    # pickup 1415006 — same data as happy_path_no_freight. Quinn asks a GENERAL
    # follow-up, gets the answer, then asks another GENERAL-style follow-up
    # (repeating the same category rather than asking SPECIFIC WHY) — Sloane
    # must transfer rather than give the same fixed line twice.
    "follow_up_transfer": {
        "pkup_nbr": 1415006,
        "branch": "NO_FREIGHT",
        "shipper_name": "LAKEFRONT DISTRIBUTORS",
        "city": "CLEVELAND",
        "state": "Ohio",
        "signature": "J. ROBERTS",
        "transfer_expected": True,
    },
}
