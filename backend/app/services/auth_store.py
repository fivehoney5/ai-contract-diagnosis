"""간단 로그인용 사용자·세션 저장소. 분석 결과와 같은 SQLite 파일을 씁니다.

- 비밀번호는 표준 라이브러리 scrypt로 해시해 저장하고, 원문은 저장하지 않습니다.
- 로그인하면 임의 토큰을 발급합니다. DB에는 토큰의 SHA-256 해시만 저장해서, DB가 새어도 토큰을 그대로 쓸 수 없습니다.
"""

import hashlib
import hmac
import secrets
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

# scrypt 설정 (OWASP 권장 최소값 N=2^17은 테스트·시연 PC에서 느려서 2^14, r=8, p=1 사용)
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**14, 8, 1


@dataclass(frozen=True)
class User:
    user_id: int
    username: str
    created_at: str


class UsernameTaken(Exception):
    pass


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p))
    return hmac.compare_digest(actual.hex(), digest)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


class AuthStore:
    def __init__(self, path: Path | str, session_days: int = 7):
        self._path = str(path)
        self._session_days = session_days
        if self._path != ":memory:":
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        self._memory = sqlite3.connect(":memory:", check_same_thread=False) if self._path == ":memory:" else None
        # 로그인 실패 때도 비슷한 시간이 걸리도록 비교에 쓰는 가짜 해시
        self._dummy_hash = hash_password(secrets.token_hex(8))
        with self._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )"""
            )
            conn.execute(
                """CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(user_id),
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                )"""
            )
            conn.commit()

    def _conn(self):
        if self._memory is not None:
            return _noop(self._memory)
        return closing(sqlite3.connect(self._path))

    def create_user(self, username: str, password: str) -> User:
        created_at = _now().isoformat(timespec="seconds")
        with self._conn() as conn:
            try:
                cur = conn.execute(
                    "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
                    (username, hash_password(password), created_at),
                )
            except sqlite3.IntegrityError as exc:
                raise UsernameTaken(username) from exc
            conn.commit()
        return User(cur.lastrowid, username, created_at)

    def authenticate(self, username: str, password: str) -> User | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT user_id, username, created_at, password_hash FROM users WHERE username = ?", (username,)
            ).fetchone()
        if row is None:
            verify_password(password, self._dummy_hash)  # 없는 아이디도 같은 시간이 걸리게
            return None
        return User(row[0], row[1], row[2]) if verify_password(password, row[3]) else None

    def create_session(self, user: User) -> str:
        token = secrets.token_urlsafe(32)
        now = _now()
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (_token_hash(token), user.user_id, now.isoformat(timespec="seconds"),
                 (now + timedelta(days=self._session_days)).isoformat(timespec="seconds")),
            )
            # 만료된 세션은 새로 로그인할 때 함께 지웁니다
            conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now.isoformat(timespec="seconds"),))
            conn.commit()
        return token

    def user_for_token(self, token: str) -> User | None:
        with self._conn() as conn:
            row = conn.execute(
                """SELECT u.user_id, u.username, u.created_at, s.expires_at
                   FROM sessions s JOIN users u ON u.user_id = s.user_id WHERE s.token_hash = ?""",
                (_token_hash(token),),
            ).fetchone()
        if row is None or datetime.fromisoformat(row[3]) <= _now():
            return None
        return User(row[0], row[1], row[2])

    def delete_session(self, token: str) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
            conn.commit()


class _noop:
    """메모리 DB는 연결 하나를 계속 쓰므로 with 블록에서 닫지 않습니다."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def __enter__(self) -> sqlite3.Connection:
        return self.conn

    def __exit__(self, *exc) -> None:
        return None
