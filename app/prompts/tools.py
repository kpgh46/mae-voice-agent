TOOLS = [
    {
        "type": "function",
        "name": "lookup_pickup",
        "description": (
            "Look up a pickup number in the PITT OHIO TMS. Returns shipper name, city, state, "
            "pickup status, ready date/time, close time, completion details, and a `branch` field "
            "indicating which script to follow: PENDING, NO_FREIGHT, or TRANSFER."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "pkup_nbr": {
                    "type": "integer",
                    "description": "The pickup number provided by the caller.",
                },
            },
            "required": ["pkup_nbr"],
        },
    },
    {
        "type": "function",
        "name": "transfer_to_agent",
        "description": (
            "Transfer the call to a live PITT OHIO agent. Use this when you cannot resolve "
            "the caller's issue with the available tool results."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
]
