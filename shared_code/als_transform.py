from datetime import datetime
from typing import Any
import logging

from shared_code.references import (
    PROJECT_TABLE_ROUTES,
    TABLE_FIELD_MAP_ROCKINGHAM,
    TCLP_UNIT_MAP,
    ANALYTE_FIELD_MAP,
)

logger = logging.getLogger(__name__)


def normalise_identifier(value: str | None) -> str:
    return str(value or "").strip().casefold()


def resolve_destination_field(
    analyte: str,
    units: str | None,
) -> str | None:
    analyte = (analyte or "").strip()
    units = (units or "").strip().casefold()

    unit_config = TCLP_UNIT_MAP.get(analyte)

    if unit_config:
        if units in unit_config["tclp_units"]:
            return unit_config["tclp_field"]

        if units in unit_config["standard_units"]:
            return unit_config["standard_field"]

        logger.warning(
            "Unknown units for TCLP analyte=%r units=%r",
            analyte,
            units,
        )
        return None

    return ANALYTE_FIELD_MAP.get(analyte)


def parse_als_date(value: str | None) -> str | None:
    if not value:
        return None

    try:
        return datetime.fromisoformat(
            value.replace("Z", "+00:00")
        ).strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return value


def sanitise_result(value: str | None) -> str | None:
    if value is None:
        return None

    result = str(value).strip()

    if not result:
        return None

    if any(symbol in result for symbol in ("<", "≤", ">", "≥", "~")):
        return None

    return result


def build_sample_row(
    sample: dict[str, Any],
    tests: list[dict[str, Any]],
    project_table: str,
    project_name: str | None,
    batch_no: str | None,
) -> dict[str, Any] | None:
    field_map = TABLE_FIELD_MAP_ROCKINGHAM.get(project_table)

    if not field_map:
        return None

    row = {field: None for field in field_map}

    row["File"] = batch_no
    row["Sample Location"] = sample.get("clientSiteName")
    row["Sample Name"] = sample.get("sampleNo")
    row["Sample Date"] = parse_als_date(sample.get("samplingDate"))
    row["Project Name"] = project_name

    for test in tests:
        analyte = test.get("testName")
        units = test.get("units")
        result = sanitise_result(test.get("resultText"))

        if not analyte or result is None:
            continue

        destination_field = resolve_destination_field(
            analyte=analyte,
            units=units,
        )

        if not destination_field:
            logger.warning(
                "No destination column: analyte=%r units=%r table=%r",
                analyte,
                units,
                project_table,
            )
            continue

        if destination_field not in row:
            logger.warning(
                "Column not in field map: table=%r field=%r analyte=%r",
                project_table,
                destination_field,
                analyte,
            )
            continue

        if row[destination_field] is not None:
            logger.warning(
                "Duplicate result overwriting column=%r sample=%r",
                destination_field,
                sample.get("sampleNo"),
            )

        row[destination_field] = result

    return row


def transform_als_payload(
    payload: dict[str, Any],
    project_name: str | None = None,
) -> list[dict[str, Any]]:
    requested_project = normalise_identifier(project_name)

    table_routes = {
        normalise_identifier(name): table
        for name, table in PROJECT_TABLE_ROUTES.items()
    }

    if requested_project and requested_project not in table_routes:
        raise ValueError(
            f"No SQL table mapped for projectName: {project_name}"
        )

    prepared_rows = []

    for batch in payload.get("batches", []) or []:
        batch_no = batch.get("batchNo")
        batch_project = batch.get("projectName")

        for sample in batch.get("samples", []) or []:
            sample_no = sample.get("sampleNo")

            if not sample_no:
                logger.warning("Skipping sample without sampleNo.")
                continue

            # Prefer sample-level projectName, fall back to batch-level.
            resolved_project = sample.get("projectName") or batch_project
            actual_project = normalise_identifier(resolved_project)

            if requested_project and actual_project != requested_project:
                continue

            project_table = table_routes.get(actual_project)

            if not project_table:
                logger.warning(
                    "Skipping sample %s: unmapped projectName=%r",
                    sample_no,
                    resolved_project,
                )
                continue

            row = build_sample_row(
                sample=sample,
                tests=sample.get("tests", []) or [],
                project_table=project_table,
                project_name=resolved_project,
                batch_no=batch_no,
            )

            if row is not None:
                row["_project_table"] = project_table
                prepared_rows.append(row)

    return prepared_rows