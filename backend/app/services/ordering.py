from fastapi import HTTPException
from fractional_indexing import generate_key_between
from sqlalchemy import select


def container(model, **fields):
    clauses = [getattr(model, key) == value for key, value in fields.items()]
    if hasattr(model, "deleted_at"):
        clauses.append(model.deleted_at.is_(None))
    return clauses


def key_for(db, model, clauses, moving_id=None, prev_id=None, next_id=None, top=False):
    rows = list(
        db.scalars(select(model).where(*clauses, model.id != moving_id).order_by(model.sort_key))
    )
    by_id = {row.id: row for row in rows}
    for neighbor in (prev_id, next_id):
        if neighbor is not None and neighbor not in by_id:
            raise HTTPException(400, "Neighbor is not in the target container")
    lower = upper = None
    if prev_id:
        lower = by_id[prev_id].sort_key
        upper = next((row.sort_key for row in rows if row.sort_key > lower), None)
    elif next_id:
        upper = by_id[next_id].sort_key
        lower = next((row.sort_key for row in reversed(rows) if row.sort_key < upper), None)
    elif rows:
        if top:
            upper = rows[0].sort_key
        else:
            lower = rows[-1].sort_key
    return generate_key_between(lower, upper)
