"""분석 결과 저장소. DB가 정해지기 전까지 표준 라이브러리 SQLite를 씁니다.

업로드한 원본 파일(계약서, 등기부)은 저장하지 않고, 입력 요약과 결과만 저장합니다.
등기부 재확인 분석은 일반 분석과 같은 표에 저장하고, 처음 분석 id(recheck_of)와 비교 결과(comparison_json)를 함께 남깁니다.
분석마다 요청한 사용자(user_id)를 남기고, 조회·목록은 그 사용자 것만 돌려줍니다.
로그인 기능 전에 저장된 분석은 user_id가 없어 누구에게도 보이지 않습니다.
"""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any


class AnalysisStore:
    def __init__(self, path: Path | str):
        self._path = str(path)
        if self._path != ":memory:":
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        self._memory = sqlite3.connect(":memory:", check_same_thread=False) if self._path == ":memory:" else None
        with self._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS analyses (
                    analysis_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    grade TEXT,
                    input_json TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    notes_json TEXT NOT NULL
                )"""
            )
            # 재확인·사용자 칸이 없던 예전 DB에 칸을 더합니다
            have = {r[1] for r in conn.execute("PRAGMA table_info(analyses)")}
            for column, kind in (("recheck_of", "TEXT"), ("comparison_json", "TEXT"), ("user_id", "INTEGER")):
                if column not in have:
                    conn.execute(f"ALTER TABLE analyses ADD COLUMN {column} {kind}")
            conn.execute("CREATE INDEX IF NOT EXISTS analyses_user ON analyses (user_id, created_at)")
            conn.commit()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path)

    def _conn(self):
        return _noop(self._memory) if self._memory is not None else closing(self._connect())

    def save(
        self,
        analysis_id: str,
        created_at: str,
        input_summary: dict,
        result: dict,
        notes: list[str],
        *,
        recheck_of: str | None = None,
        comparison: dict | None = None,
        user_id: int | None = None,
    ) -> None:
        with self._conn() as conn:
            conn.execute(
                """INSERT INTO analyses (analysis_id, created_at, grade, input_json, result_json, notes_json,
                                         recheck_of, comparison_json, user_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    analysis_id,
                    created_at,
                    result.get("grade"),
                    json.dumps(input_summary, ensure_ascii=False),
                    json.dumps(result, ensure_ascii=False),
                    json.dumps(notes, ensure_ascii=False),
                    recheck_of,
                    None if comparison is None else json.dumps(comparison, ensure_ascii=False),
                    user_id,
                ),
            )
            conn.commit()

    def get(self, analysis_id: str, *, user_id: int | None = None) -> dict[str, Any] | None:
        """user_id를 주면 그 사용자의 분석일 때만 돌려줍니다. API는 항상 user_id를 넘깁니다."""
        sql = """SELECT analysis_id, created_at, input_json, result_json, notes_json, recheck_of, comparison_json
                 FROM analyses WHERE analysis_id = ?"""
        params: tuple = (analysis_id,)
        if user_id is not None:
            sql += " AND user_id = ?"
            params += (user_id,)
        with self._conn() as conn:
            row = conn.execute(sql, params).fetchone()
        if row is None:
            return None
        found = {
            "analysis_id": row[0],
            "created_at": row[1],
            "input": json.loads(row[2]),
            "result": json.loads(row[3]),
            "notes": json.loads(row[4]),
        }
        if row[5]:  # 재확인 분석이면 처음 분석 id와 비교 결과를 붙입니다
            found["recheck_of"] = row[5]
            found["comparison"] = json.loads(row[6]) if row[6] else None
        return found

    def list_recent(self, limit: int = 20, *, user_id: int | None = None) -> list[dict[str, Any]]:
        """user_id를 주면 그 사용자의 분석만 돌려줍니다. API는 항상 user_id를 넘깁니다."""
        where, params = ("WHERE user_id = ?", (user_id, limit)) if user_id is not None else ("", (limit,))
        with self._conn() as conn:
            rows = conn.execute(
                f"""SELECT analysis_id, created_at, grade, input_json, recheck_of FROM analyses {where}
                    ORDER BY created_at DESC, rowid DESC LIMIT ?""",
                params,
            ).fetchall()
        return [
            {"analysis_id": r[0], "created_at": r[1], "grade": r[2], "address": json.loads(r[3]).get("address"),
             "recheck_of": r[4]}
            for r in rows
        ]


class _noop:
    """메모리 DB는 연결 하나를 계속 쓰므로 with 블록에서 닫지 않습니다."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def __enter__(self) -> sqlite3.Connection:
        return self.conn

    def __exit__(self, *exc) -> None:
        return None
