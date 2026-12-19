"""Primary keys are never reused, even after a row is deleted or a backup is restored.

`id_floors` keeps the highest ID ever issued per table. New rows get IDs above both that floor and
the current maximum, so audit history referring to a removed row can't be attributed to a new one.
"""

from collections import defaultdict
from typing import Any

from sqlalchemy import Integer, Table, event, func, inspect, select
from sqlalchemy.orm import Session

from app.models.system import IdFloor

UNTRACKED_TABLES = frozenset(
    {"audit_events", "request_logs", "audit_logs", "id_floors", "activity_retention"}
)


def _tracked_table(obj: Any) -> Table | None:
    mapper = inspect(obj).mapper
    table = mapper.local_table
    keys = mapper.primary_key
    if (
        not isinstance(table, Table)
        or table.name in UNTRACKED_TABLES
        or len(keys) != 1
        or keys[0].name != "id"
        or not isinstance(keys[0].type, Integer)
        or getattr(obj, "id", None) is not None
    ):
        return None
    return table


@event.listens_for(Session, "before_flush")
def _assign_ids(session: Session, _context: object, _instances: object) -> None:
    pending: dict[Table, list[Any]] = defaultdict(list)
    for obj in session.new:
        table = _tracked_table(obj)
        if table is not None:
            pending[table].append(obj)
        else:
            tname = getattr(obj, "__tablename__", None)
            obj_id = getattr(obj, "id", None)
            if obj_id is not None:
                if tname == "daily_entries" and not getattr(obj, "entry_code", None):
                    obj.entry_code = f"DE-{obj_id:06d}"
                elif tname == "project_work_entries" and not getattr(obj, "work_code", None):
                    obj.work_code = f"WT-{obj_id:06d}"
    for table, objects in pending.items():
        floor = session.get(IdFloor, table.name)
        highest = session.execute(select(func.max(table.c.id))).scalar() or 0
        next_id = max(highest, floor.last_id if floor else 0)
        for obj in objects:
            next_id += 1
            obj.id = next_id
            if table.name == "daily_entries" and not getattr(obj, "entry_code", None):
                obj.entry_code = f"DE-{next_id:06d}"
            elif table.name == "project_work_entries" and not getattr(obj, "work_code", None):
                obj.work_code = f"WT-{next_id:06d}"
        if floor is None:
            session.add(IdFloor(table_name=table.name, last_id=next_id))
        else:
            floor.last_id = next_id
