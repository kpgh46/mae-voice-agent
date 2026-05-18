TOOLS = [
    {
        "type": "function",
        "name": "lookup_pickup",
        "description": (
            "Look up a pickup number in the PITT OHIO TMS and return shipment status data."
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
    }
]
