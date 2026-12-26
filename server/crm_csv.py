"""Bounded contact CSV operations. Preview writes are always rolled back."""

import csv
import io
import json
from uuid import UUID

from fastapi import HTTPException, Response
from pydantic import Field, StrictBool
from sqlalchemy import or_, select

from server.crm_models import Contact, ContactTag, FieldDefinition, Tag
from server.crm_validation import Input
from server.workspaces import audit


class ImportRequest(Input):
    csv_text: str = Field(min_length=1, max_length=1000000)
    mapping: dict[str, str] = Field(min_length=1, max_length=108)
    dry_run: StrictBool = True


def import_rows(crm, request):
    crm.access.require("crm.write")
    mapping = request.mapping
    targets = set(mapping.values())
    allowed = {"action", "id", "branch_id", "name", "email", "phone", "preference", "company_id"}
    definitions = crm.db.scalars(crm.query(FieldDefinition).where(FieldDefinition.entity == "contacts"))
    custom = {"custom." + field.key: field for field in definitions}
    allowed.update(custom)
    if len(targets) != len(mapping) or targets - allowed or "action" not in targets:
        raise HTTPException(422, "Map unique supported columns including action.")
    try:
        reader = csv.reader(io.StringIO(request.csv_text.lstrip("\ufeff")), strict=True)
        header = next(reader)
        if len(header) != len(set(header)) or set(header) != set(mapping):
            raise HTTPException(422, "Map each unique CSV header exactly once.")
        rows = list(reader)
    except (csv.Error, StopIteration):
        raise HTTPException(422, "Malformed CSV.") from None
    if not 1 <= len(rows) <= 500:
        raise HTTPException(422, "Provide 1 to 500 rows.")
    results = []
    batch = crm.db.begin_nested()
    for number, cells in enumerate(rows, 2):
        try:
            with crm.db.begin_nested():
                if len(cells) != len(header):
                    raise HTTPException(422, "Column count mismatch.")
                values = {mapping[k]: v.strip() for k, v in zip(header, cells) if v.strip()}
                action = values.pop("action", None)
                row_id = values.pop("id", None)
                if action not in {"create", "update"} or (action == "update") != bool(row_id):
                    raise HTTPException(422, "Choose create without id or update with id.")
                if row_id:
                    row_id = UUID(row_id)
                    old = crm.find(Contact, row_id)
                    if "branch_id" in values and UUID(values.pop("branch_id")) != old.branch_id:
                        raise HTTPException(422, "Update branch mismatch.")
                extras = {}
                for column in custom.keys() & values.keys():
                    field = custom[column]
                    value = values.pop(column)
                    if field.kind in {"integer", "boolean", "currency", "multi_select"}:
                        value = json.loads(value)
                    extras[field.key] = value
                if extras:
                    values["custom"] = extras
                contact = crm.save("contacts", values, row_id)
                matches = crm.matches(contact.email, contact.phone, contact.id)
                results.append({"row": number, "id": contact.id, "possible_matches": matches})
        except HTTPException as exc:
            results.append({"row": number, "error": exc.detail})
        except (json.JSONDecodeError, RecursionError):
            results.append({"row": number, "error": "Invalid structured field."})
        except ValueError:
            results.append({"row": number, "error": "Invalid identifier."})
    valid = all("error" not in result for result in results)
    committed = valid and not request.dry_run
    if committed:
        batch.commit()
        audit(crm.db, crm.access, "crm.contacts.imported")
    else:
        batch.rollback()
    return {"committed": committed, "valid": valid, "rows": results}


def safe_cell(value):
    text = str(value or "")
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def export_page(crm, offset, limit, branch_id, q="", tag_id=None):
    crm.access.require("crm.export")
    stmt = crm.query(Contact)
    if branch_id:
        stmt = stmt.where(Contact.branch_id == branch_id)
    if q:
        stmt = stmt.where(or_(Contact.name.icontains(q, autoescape=True),
                              Contact.email.icontains(q, autoescape=True),
                              Contact.phone.icontains(q, autoescape=True)))
    if tag_id:
        crm.find(Tag, tag_id)
        links = crm.query(ContactTag).where(ContactTag.tag_id == tag_id).with_only_columns(ContactTag.contact_id)
        stmt = stmt.where(Contact.id.in_(links))
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(["id", "name", "email", "phone"])
    for row in crm.db.scalars(stmt.order_by(Contact.created_at, Contact.id).offset(offset).limit(limit)):
        writer.writerow([safe_cell(value) for value in (row.id, row.name, row.email, row.phone)])
    audit(crm.db, crm.access, "crm.contacts.exported", branch_id=branch_id)
    return Response(stream.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=contacts.csv", "Cache-Control": "no-store"})

