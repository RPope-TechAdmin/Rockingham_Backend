import json
import logging
from datetime import datetime

import azure.functions as func

from shared_code.als_client import get_als_token, get_als_samples, get_date_range_days


def main(req: func.HttpRequest) -> func.HttpResponse:
    logging.info("Retrieving raw ALS payload.")

    try:
        from_days_ago = int(req.params.get("from_days_ago", 7))

        token = get_als_token()

        start_utc, end_utc = get_date_range_days(from_days_ago)

        als_payload = get_als_samples(
            token=token,
            start_utc=start_utc,
            end_utc=end_utc,
        )

        return func.HttpResponse(
            body=json.dumps(als_payload, indent=2, default=str),
            mimetype="application/json",
            status_code=200,
        )

    except Exception:
        logging.exception("Failed to retrieve raw ALS payload.")

        return func.HttpResponse(
            body=json.dumps({"error": "Failed to retrieve ALS payload."}),
            mimetype="application/json",
            status_code=500,
        )