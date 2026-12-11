from datetime import datetime
from typing import Any
import logging

from shared_code.references import (
    PROJECT_TABLE_ROUTES,
    TABLE_FIELD_MAP_ROCKINGHAM,
    TCLP_UNIT_MAP,
)

logger = logging.getLogger(__name__)

def normalise_identifier(value: str | None) -> str:
    return str(value or "").strip().casefold()


_TCLP_LOOKUP = {
    normalise_identifier(analyte): config
    for analyte, config in TCLP_UNIT_MAP.items()
}

_FIELD_LOOKUP = {
    table: {
        normalise_identifier(field): field
        for field in field_map
    }
    for table, field_map in TABLE_FIELD_MAP_ROCKINGHAM.items()
}

def resolve_destination_field(
    analyte: str,
    test_group_name: str | None,
    project_table: str,
) -> str | None:
    analyte_key = normalise_identifier(analyte)
    group_key = normalise_identifier(test_group_name)

    field_lookup = _FIELD_LOOKUP.get(project_table, {})

    group_config = _TCLP_LOOKUP.get(analyte_key)

    # Not a TCLP-sensitive analyte: use the analyte column directly.
    if not group_config:
        return field_lookup.get(analyte_key)

    tclp_groups = {
        normalise_identifier(group)
        for group in group_config["tclp_groups"]
    }

    if group_key in tclp_groups:
        candidate = group_config["tclp_field"]
    else:
        # Anything that is not an explicit TCLP group is treated as totals.
        candidate = group_config["standard_field"]

        if group_key not in {
            normalise_identifier(group)
            for group in group_config["standard_groups"]
        }:
            logger.warning(
                "Unrecognised group treated as totals: analyte=%r group=%r",
                analyte,
                test_group_name,
            )

    resolved = field_lookup.get(normalise_identifier(candidate))

    if not resolved:
        logger.warning(
            "Destination not in field map: table=%r candidate=%r",
            project_table,
            candidate,
        )

    return resolved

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

    sample_group = sample.get("testGroupName")

    row = {field: None for field in field_map}

    row["File"] = batch_no
    row["Sample Location"] = sample.get("clientSiteName")
    row["Sample Name"] = sample.get("sampleNo")
    row["Sample Date"] = parse_als_date(sample.get("samplingDate"))
    row["Project Name"] = project_name

    for test in tests:
        analyte = test.get("testName")
        test_group_name = test.get("testGroupName") or sample_group
        result = sanitise_result(test.get("resultText"))

        if not analyte or result is None:
            continue

        destination_field = resolve_destination_field(
            analyte=analyte,
            test_group_name=test_group_name,
            project_table=project_table,
        )

        if not destination_field:
            logger.warning(
                "No destination column: analyte=%r group=%r table=%r",
                analyte,
                test_group_name,
                project_table,
            )
            continue

        if destination_field not in row:
            logger.warning(
                "Column not in field map: table=%r field=%r",
                project_table,
                destination_field,
            )
            continue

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