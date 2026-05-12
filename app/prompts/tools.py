TOOLS = [
    {
        "type": "function",
        "name": "lookup_pickup",
        "description": (
            "Look up a pickup/PRO number in the PITT OHIO TMS and return shipment status data."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "pickup_number": {
                    "type": "string",
                    "description": "The pickup or PRO number provided by the caller.",
                },
            },
            "required": ["pickup_number"],
        },
    }
]
