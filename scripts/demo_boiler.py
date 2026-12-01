"""Send synthetic controller readings through the local telemetry API."""

import argparse
import json
import os
from datetime import UTC, datetime, timedelta
from urllib.request import Request, urlopen
from uuid import uuid4


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8127")
    parser.add_argument("--device", default="demo-boiler")
    parser.add_argument(
        "scenario", choices=["normal", "lockout", "intermittent", "no-heat"]
    )
    args = parser.parse_args()
    token = os.environ.get("POSTCODE_GATEWAY_TOKEN")
    if not token:
        parser.error(
            "Set POSTCODE_GATEWAY_TOKEN to the token returned on registration."
        )
    sequences = {
        "normal": [True, True],
        "lockout": [True, False],
        "intermittent": [True, False, True, False, True, False, True],
        "no-heat": [False, False, False, False],
    }
    states = sequences[args.scenario]
    now = datetime.now(UTC) - timedelta(seconds=2)
    for index, running in enumerate(states):
        event = {
            "event_id": str(uuid4()),
            "external_id": args.device,
            "observed_at": (
                now - timedelta(minutes=len(states) - index - 1)
            ).isoformat(),
            "mode": "heating",
            "heat_requested": True,
            "burner_running": running,
            "supply_c": 48 if running else 35,
            "return_c": 30,
            "setpoint_c": 55,
            "active_codes": ["SIM_LOCKOUT"]
            if args.scenario == "lockout" and not running
            else [],
        }
        request = Request(
            args.url.rstrip("/") + "/api/v1/telemetry/events",
            data=json.dumps(event).encode(),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urlopen(request, timeout=5) as response:
            print(response.read().decode())


if __name__ == "__main__":
    main()
