import csv
import io

from fastapi import HTTPException
from pydantic import ValidationError

from app.schemas import LeadCreate

COLUMNS = ["id", *LeadCreate.model_fields, "created_at", "updated_at"]


def parse_csv(raw):
    if len(raw) > 2_000_000:
        raise HTTPException(413, "CSV must be 2 MB or smaller.")
    try:
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        headers = [key.strip().lower() for key in next(reader, [])]
        if (
            "name" not in headers
            or len(headers) != len(set(headers))
            or set(headers) - set(COLUMNS)
        ):
            raise HTTPException(400, "Include name and only supported, unique column headers.")
        result = []
        for values in reader:
            if not values:
                continue
            if len(values) != len(headers):
                raise HTTPException(400, f"Check column count at line {reader.line_num}.")
            row = {
                k: v.strip()
                for k, v in zip(headers, values, strict=True)
                if k in LeadCreate.model_fields and v.strip()
            }
            if "status" in row:
                row["status"] = row["status"].lower().replace(" ", "_").replace("-", "_")
            try:
                result.append(LeadCreate.model_validate(row).model_dump())
            except ValidationError as exc:
                field = ".".join(map(str, exc.errors()[0]["loc"])) or "lead"
                raise HTTPException(
                    422, f"Check {field} at line {reader.line_num}. No rows imported."
                ) from None
            if len(result) > 5000:
                raise HTTPException(413, "Import up to 5,000 rows at once.")
        if not result:
            raise HTTPException(400, "No data rows found.")
        return result
    except (UnicodeDecodeError, csv.Error):
        raise HTTPException(400, "Upload a valid UTF-8 CSV file.") from None


def safe_cell(value):
    if isinstance(value, str) and value.lstrip(" \t\n\r\v\f\ufeff").startswith(
        ("=", "+", "-", "@", "＝", "＋", "－", "＠")
    ):
        return "'" + value
    return value


def export_rows(rows):
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL)
    writer.writerow(COLUMNS)
    for row in rows:
        writer.writerow([safe_cell(getattr(row, k)) for k in COLUMNS])
        if buffer.tell() > 65536:
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate()
    yield buffer.getvalue()
