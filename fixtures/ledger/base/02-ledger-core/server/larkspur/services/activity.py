import json

from larkspur import db, util


def record(
    conn, actor: str, action: str, subject_type: str, subject_id: str, **detail
) -> None:
    db.insert(
        conn,
        "activity",
        {
            "at": util.now(),
            "actor": actor,
            "action": action,
            "subject_type": subject_type,
            "subject_id": subject_id,
            "detail": json.dumps(detail, ensure_ascii=False),
        },
    )


def recent(
    conn, subject_type=None, subject_id=None, actor=None, limit=50, offset=0
) -> tuple[list[dict], int]:
    wanted = {"subject_type": subject_type, "subject_id": subject_id, "actor": actor}
    wanted = {column: value for column, value in wanted.items() if value}
    sql = "SELECT * FROM activity"
    if wanted:
        sql += " WHERE " + " AND ".join(f"{column} = ?" for column in wanted)
    rows, total = db.page(conn, sql + " ORDER BY id DESC", tuple(wanted.values()), limit, offset)
    for row in rows:
        row["detail"] = json.loads(row["detail"])
    return rows, total
