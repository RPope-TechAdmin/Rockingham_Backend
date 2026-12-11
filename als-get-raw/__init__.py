import json
import logging
import os
from datetime import datetime, timedelta
import azure.functions as func
import requests

from shared_code.als_client import get_als_token, get_als_samples, get_date_range_days
from shared_code.als_transform import transform_als_payload
from shared_code.sql_writer import build_sql_statements


def main(req: func.HttpRequest) -> func.HttpResponse:
    logging.info("Fetching and transforming ALS lab data.")

    try:
        sample_type_name = req.params.get("sample_type_name")
        workorder_code = req.params.get("batch_no")
        from_days_ago = int(req.params.get("from_days_ago", 7))
        return_raw = req.params.get("raw", "").lower() in ("1", "true", "yes")

        token = get_als_token()

        start_utc, end_utc = get_date_range_days(from_days_ago)

        als_payload = get_als_samples(
            token=token,
            start_utc=start_utc,
            end_utc=end_utc,
        )

        # --- RAW JSON DEBUG RETURN ---
        if return_raw:
            logging.info("Returning raw ALS payload for inspection.")

            return func.HttpResponse(
                body=json.dumps(als_payload, indent=2, default=str),
                mimetype="application/json",
                status_code=200,
            )

        prepared_rows = transform_als_payload(
            payload=als_payload,
            sample_type_name=sample_type_name,
        )

        sql_statements = build_sql_statements(prepared_rows)

        if not sql_statements:
            return func.HttpResponse(
                body="-- No matching ALS samples or mapped analytes found.\n",
                mimetype="application/sql",
                status_code=200,
            )

        sql_content = "\n".join(sql_statements)
        filename = (
            f"lab_data_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.sql"
        )

        return func.HttpResponse(
            body=sql_content,
            mimetype="application/sql",
            headers={
                "Content-Disposition": f"attachment; filename={filename}"
            },
        )

    except Exception:
        logging.exception("Unhandled exception in als-api-acquiredata")

        return func.HttpResponse(
            json.dumps({"error": "Internal function error."}),
            mimetype="application/json",
            status_code=500,
        )