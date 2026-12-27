"""Owner-scoped chat journal with verified weekly gzip archives."""
from __future__ import annotations
import gzip, hashlib, hmac, json, os, re, sqlite3, tempfile, fcntl
from contextlib import contextmanager
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4
import zlib

_SECRET_PATTERNS = (
    (re.compile(r"(?i)\b(Bearer)\s+[A-Za-z0-9._~+/=-]+"), r"\1 [REDACTED]"),
    (re.compile(r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|password|passwd|secret)\s*[:=]\s*[^\s,;]+"), r"\1=[REDACTED]"),
    (re.compile(r"\b(?:ghp_|github_pat_|sk-|sb_secret_|whsec_)[A-Za-z0-9_-]{12,}"), "[REDACTED_CREDENTIAL]"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "[REDACTED_PRIVATE_KEY]"),
)

class MemoryArchiveError(RuntimeError):
    pass

def redact_sensitive_text(value: str) -> str:
    for pattern, replacement in _SECRET_PATTERNS:
        value = pattern.sub(replacement, value)
    return value

class MemoryArchive:
    """Append-only chat journal. Hot rows are cleared only after archive verification."""
    def __init__(self, database_path, archive_root):
        self.database_path = Path(database_path)
        self.archive_root = Path(archive_root)
        self.database_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.archive_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.archive_root, 0o700)
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS memory_events(
                event_id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, project_id TEXT NOT NULL,
                event_type TEXT NOT NULL, occurred_at TEXT NOT NULL, payload_json TEXT,
                archive_path TEXT, archive_sha256 TEXT, archived_at TEXT)""")
            db.execute("CREATE INDEX IF NOT EXISTS idx_memory_events_owner_time ON memory_events(owner_id,occurred_at DESC)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_memory_events_compaction ON memory_events(archived_at,occurred_at)")
            db.execute("""CREATE TABLE IF NOT EXISTS memory_import_cursors(
                source TEXT NOT NULL, owner_id TEXT NOT NULL, last_event_id INTEGER NOT NULL,
                PRIMARY KEY(source,owner_id))""")

    @contextmanager
    def _connect(self):
        db=sqlite3.connect(self.database_path, timeout=15)
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _owner(owner):
        if not isinstance(owner,str) or not re.fullmatch(r"[0-9a-f]{64}",owner):
            raise MemoryArchiveError("Invalid owner identity.")

    @staticmethod
    def _safe_payload(payload):
        if not isinstance(payload,dict):
            raise MemoryArchiveError("Event payload must be an object.")
        def clean(value, depth=0):
            if depth > 6:
                return "[MAX_DEPTH]"
            if isinstance(value, dict):
                result={}
                for key,item in value.items():
                    name=str(key)
                    normalized=re.sub(r"[^a-z0-9]","",name.lower())
                    if any(part in normalized for part in (
                        "password","passwd","secret","token","authorization",
                        "approvalid","apikey","accesskey","privatekey","credential"
                    )):
                        result[name]="[REDACTED]"
                    else:
                        result[name]=clean(item,depth+1)
                return result
            if isinstance(value,list):
                return [clean(item,depth+1) for item in value[:200]]
            if isinstance(value,str):
                if len(value)>32000:
                    encoded=value.encode("utf-8")
                    return {"content_sha256":hashlib.sha256(encoded).hexdigest(),
                            "bytes":len(encoded),
                            "preview":redact_sensitive_text(value[:2000])}
                return redact_sensitive_text(value)
            if isinstance(value,(bool,int,float)) or value is None:
                return value
            return str(value)[:1000]
        safe=clean(payload)
        encoded=json.dumps(safe,ensure_ascii=False,sort_keys=True,separators=(",",":"))
        if len(encoded.encode("utf-8"))>120000:
            raise MemoryArchiveError("Event exceeds the journal size limit.")
        return encoded

    def record_event(self,owner_id,event_type,payload,project_id="personal",occurred_at=None,event_id=None):
        self._owner(owner_id)
        if not isinstance(event_type,str) or not re.fullmatch(r"[a-z][a-z0-9_.-]{1,63}",event_type):
            raise MemoryArchiveError("Invalid event type.")
        if not isinstance(project_id,str) or not project_id.strip() or len(project_id)>100:
            raise MemoryArchiveError("Invalid project identifier.")
        stamp=(occurred_at or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
        event_id=event_id or uuid4().hex
        if not re.fullmatch(r"[0-9a-f]{32}",event_id):
            raise MemoryArchiveError("Invalid event identifier.")
        encoded=self._safe_payload(payload)
        try:
            with self._connect() as db:
                db.execute("INSERT OR IGNORE INTO memory_events(event_id,owner_id,project_id,event_type,occurred_at,payload_json) VALUES(?,?,?,?,?,?)",
                           (event_id,owner_id,project_id,event_type,stamp,encoded))
        except sqlite3.Error as exc:
            raise MemoryArchiveError("Could not durably record memory event.") from exc
        return event_id

    def record_chat_message(self,owner_id,conversation_id,role,content,project_id="personal"):
        if role not in {"user","assistant"} or not isinstance(content,str):
            raise MemoryArchiveError("Invalid conversation event.")
        return self.record_event(
            owner_id, "chat.message",
            {"conversation_id":conversation_id,"role":role,"content":content},
            project_id=project_id,
        )

    def record_repository_commit(self, owner_id, repository, commit_sha, message,
                                 author, committed_at, files, *, branch=""):
        """Persist a bounded, idempotent Git commit summary without storing source diffs."""
        self._owner(owner_id)
        if not isinstance(repository, str) or not re.fullmatch(
            r"[A-Za-z0-9_.-]{1,39}/[A-Za-z0-9_.-]{1,100}", repository
        ):
            raise MemoryArchiveError("Invalid GitHub repository name.")
        if not isinstance(commit_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", commit_sha):
            raise MemoryArchiveError("Invalid Git commit SHA.")
        if not isinstance(message, str) or len(message) > 8000:
            raise MemoryArchiveError("Invalid Git commit message.")
        if not isinstance(author, str) or len(author) > 200:
            raise MemoryArchiveError("Invalid Git commit author.")
        if not isinstance(branch, str) or len(branch) > 200:
            raise MemoryArchiveError("Invalid Git branch.")
        if not isinstance(files, list) or len(files) > 500:
            raise MemoryArchiveError("A commit may include at most 500 file changes.")
        if isinstance(committed_at, str):
            try:
                stamp = datetime.fromisoformat(committed_at.replace("Z", "+00:00"))
            except ValueError as exc:
                raise MemoryArchiveError("Invalid Git commit timestamp.") from exc
        elif isinstance(committed_at, datetime):
            stamp = committed_at
        else:
            raise MemoryArchiveError("Invalid Git commit timestamp.")
        if stamp.tzinfo is None:
            raise MemoryArchiveError("Git commit timestamp must include a timezone.")

        clean_files = []
        for item in files:
            if not isinstance(item, dict):
                raise MemoryArchiveError("Invalid Git file change.")
            path = item.get("path")
            status = item.get("status")
            if not isinstance(path, str) or not path or len(path) > 1024:
                raise MemoryArchiveError("Invalid Git file path.")
            if path.startswith("/") or "\\" in path or any(part in {".", ".."} for part in path.split("/")):
                raise MemoryArchiveError("Unsafe Git file path.")
            if status not in {"added", "modified", "removed", "renamed", "copied", "changed", "unknown"}:
                raise MemoryArchiveError("Invalid Git file status.")
            change = {"path": path, "status": status}
            for key in ("additions", "deletions", "changes"):
                value = item.get(key)
                if value is not None:
                    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                        raise MemoryArchiveError("Invalid Git file change count.")
                    change[key] = value
            previous = item.get("previous_path")
            if previous is not None:
                if not isinstance(previous, str) or len(previous) > 1024:
                    raise MemoryArchiveError("Invalid previous Git file path.")
                change["previous_path"] = previous
            clean_files.append(change)

        event_id = hashlib.sha256(
            f"github-commit:{repository.lower()}:{commit_sha}".encode("utf-8")
        ).hexdigest()[:32]
        payload = {
            "repository": repository,
            "commit_sha": commit_sha,
            "message": message,
            "author": author,
            "branch": branch,
            "committed_at": stamp.astimezone(timezone.utc).isoformat(),
            "file_count": len(clean_files),
            "files": clean_files,
            "diffs_stored": False,
        }
        return self.record_event(
            owner_id, "repository.commit", payload,
            project_id=f"repo:{repository}", occurred_at=stamp, event_id=event_id,
        )

    def sync_operational_events(self, task_database, owner_id, *, batch_size=500):
        """Idempotently import this owner's task/workflow ledgers and current outcomes."""
        self._owner(owner_id)
        source_path = Path(task_database)
        if not source_path.is_file():
            raise MemoryArchiveError("Operational task database is unavailable.")
        if not 1 <= batch_size <= 2000:
            raise MemoryArchiveError("Invalid operational import batch size.")

        imported = {"task_events": 0, "workflow_events": 0,
                    "task_snapshots": 0, "workflow_snapshots": 0,
                    "workflow_step_snapshots": 0}
        uri = source_path.resolve().as_uri() + "?mode=ro"
        try:
            with sqlite3.connect(uri, uri=True, timeout=5) as source:
                source.row_factory = sqlite3.Row
                tables = {row["name"] for row in source.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )}

                for table, event_type, related_fields in (
                    ("task_events", "agent.task_event", ("task_id",)),
                    ("workflow_events", "agent.workflow_event", ("workflow_id", "step_id")),
                ):
                    if table not in tables:
                        continue
                    with self._connect() as db:
                        cursor = db.execute(
                            "SELECT last_event_id FROM memory_import_cursors WHERE source=? AND owner_id=?",
                            (table, owner_id),
                        ).fetchone()
                    last_id = cursor["last_event_id"] if cursor else 0
                    rows = source.execute(
                        f"SELECT * FROM {table} WHERE owner_id=? AND event_id>? "
                        "ORDER BY event_id LIMIT ?",
                        (owner_id, last_id, batch_size),
                    ).fetchall()
                    for row in rows:
                        try:
                            details = json.loads(row["details_json"] or "{}")
                        except (TypeError, ValueError):
                            details = {"details_unavailable": True}
                        if not isinstance(details, dict):
                            details = {"value": details}
                        payload = {
                            "source_event_id": row["event_id"],
                            "event": row["event"],
                            "details": details,
                            "occurred_at": row["created_at"],
                        }
                        for field in related_fields:
                            if field in row.keys():
                                payload[field] = row[field]
                        stamp = datetime.fromisoformat(
                            str(row["created_at"]).replace("Z", "+00:00")
                        )
                        if stamp.tzinfo is None:
                            stamp = stamp.replace(tzinfo=timezone.utc)
                        deterministic_id = hashlib.sha256(
                            f"{table}:{owner_id}:{row['event_id']}".encode("utf-8")
                        ).hexdigest()[:32]
                        self.record_event(
                            owner_id, event_type, payload, project_id="alpha-agent",
                            occurred_at=stamp, event_id=deterministic_id,
                        )
                    if rows:
                        new_cursor = max(int(row["event_id"]) for row in rows)
                        with self._connect() as db:
                            db.execute(
                                """INSERT INTO memory_import_cursors(source,owner_id,last_event_id)
                                   VALUES(?,?,?) ON CONFLICT(source,owner_id)
                                   DO UPDATE SET last_event_id=MAX(last_event_id,excluded.last_event_id)""",
                                (table, owner_id, new_cursor),
                            )
                        imported[table] += len(rows)

                def decode_object(raw):
                    try:
                        value = json.loads(raw) if raw else {}
                    except (TypeError, ValueError):
                        return {}
                    return value if isinstance(value, dict) else {"value": value}

                def summarize_result(raw):
                    result = decode_object(raw)
                    scalar_keys = ("operation", "path", "format", "encoding", "bytes_read",
                                   "characters", "lines", "words", "paragraphs", "truncated",
                                   "preview_truncated")
                    summary = {key: result[key] for key in scalar_keys if key in result}
                    headings = result.get("headings")
                    if isinstance(headings, list):
                        summary["headings"] = [str(item)[:500] for item in headings[:20]]
                        summary["headings_truncated"] = len(headings) > 20
                    preview = result.get("preview")
                    if isinstance(preview, str):
                        summary["preview"] = preview[:1000]
                        summary["preview_truncated"] = bool(result.get("preview_truncated")) or len(preview) > 1000
                    files = result.get("files")
                    if isinstance(files, list):
                        summary["file_count"] = len(files)
                        summary["files_sample"] = [str(item)[:512] for item in files[:50]]
                        summary["files_sample_truncated"] = bool(result.get("truncated")) or len(files) > 50
                    content = result.get("content")
                    if isinstance(content, str):
                        encoded = content.encode("utf-8")
                        summary.update({
                            "content_bytes": len(encoded),
                            "content_sha256": hashlib.sha256(encoded).hexdigest(),
                            "content_preview": content[:1000],
                            "content_preview_truncated": len(content) > 1000,
                        })
                    return summary

                if "tasks" in tables:
                    rows = source.execute(
                        """SELECT task_id,task_type,payload_json,status,attempts,result_json,
                                  error,created_at,updated_at
                           FROM tasks WHERE owner_id=?""", (owner_id,)
                    ).fetchall()
                    for row in rows:
                        payload = {
                            "task_id": row["task_id"], "task_type": row["task_type"],
                            "payload": decode_object(row["payload_json"]),
                            "status": row["status"], "attempts": row["attempts"],
                            "result_summary": summarize_result(row["result_json"]),
                            "error": row["error"], "created_at": row["created_at"],
                            "updated_at": row["updated_at"],
                        }
                        snapshot_id = hashlib.sha256(
                            f"task-snapshot:{row['task_id']}:{row['updated_at']}:{row['status']}".encode()
                        ).hexdigest()[:32]
                        stamp = datetime.fromisoformat(
                            str(row["updated_at"]).replace("Z", "+00:00")
                        )
                        if stamp.tzinfo is None:
                            stamp = stamp.replace(tzinfo=timezone.utc)
                        self.record_event(
                            owner_id, "agent.task_snapshot", payload,
                            project_id="alpha-agent", occurred_at=stamp,
                            event_id=snapshot_id,
                        )
                        imported["task_snapshots"] += 1

                if "workflows" in tables:
                    rows = source.execute(
                        """SELECT workflow_id,objective,summary,status,created_at,updated_at
                           FROM workflows WHERE owner_id=?""", (owner_id,)
                    ).fetchall()
                    for row in rows:
                        payload = dict(row)
                        snapshot_id = hashlib.sha256(
                            f"workflow-snapshot:{row['workflow_id']}:{row['updated_at']}:{row['status']}".encode()
                        ).hexdigest()[:32]
                        stamp = datetime.fromisoformat(
                            str(row["updated_at"]).replace("Z", "+00:00")
                        )
                        if stamp.tzinfo is None:
                            stamp = stamp.replace(tzinfo=timezone.utc)
                        self.record_event(
                            owner_id, "agent.workflow_snapshot", payload,
                            project_id="alpha-agent", occurred_at=stamp,
                            event_id=snapshot_id,
                        )
                        imported["workflow_snapshots"] += 1

                if "workflow_steps" in tables and "workflows" in tables:
                    rows = source.execute(
                        """SELECT s.workflow_id,s.step_id,s.task_type,s.path,s.explanation,
                                  s.depends_on_json,s.status,s.decision_reason,s.result_json,
                                  s.error,s.attempts,s.updated_at
                           FROM workflow_steps s JOIN workflows w
                             ON w.workflow_id=s.workflow_id
                           WHERE w.owner_id=?""", (owner_id,)
                    ).fetchall()
                    for row in rows:
                        try:
                            dependencies = json.loads(row["depends_on_json"] or "[]")
                        except (TypeError, ValueError):
                            dependencies = []
                        payload = {
                            "workflow_id": row["workflow_id"], "step_id": row["step_id"],
                            "task_type": row["task_type"], "path": row["path"],
                            "explanation": row["explanation"], "depends_on": dependencies,
                            "status": row["status"], "decision_reason": row["decision_reason"],
                            "result_summary": summarize_result(row["result_json"]),
                            "error": row["error"], "attempts": row["attempts"],
                            "updated_at": row["updated_at"],
                        }
                        snapshot_id = hashlib.sha256(
                            f"workflow-step:{row['workflow_id']}:{row['step_id']}:{row['updated_at']}:{row['status']}".encode()
                        ).hexdigest()[:32]
                        stamp = datetime.fromisoformat(
                            str(row["updated_at"]).replace("Z", "+00:00")
                        )
                        if stamp.tzinfo is None:
                            stamp = stamp.replace(tzinfo=timezone.utc)
                        self.record_event(
                            owner_id, "agent.workflow_step_snapshot", payload,
                            project_id="alpha-agent", occurred_at=stamp,
                            event_id=snapshot_id,
                        )
                        imported["workflow_step_snapshots"] += 1
        except (sqlite3.Error, OSError, ValueError) as exc:
            raise MemoryArchiveError("Could not synchronize operational memory.") from exc
        return imported

    @staticmethod
    def _week_start(value):
        day=value.astimezone(timezone.utc).date()
        return datetime.combine(day-timedelta(days=day.weekday()),datetime.min.time(),timezone.utc)

    @contextmanager
    def _archive_lock(self):
        lock_path=self.archive_root/".memory.lock"
        fd=os.open(lock_path,os.O_CREAT|os.O_RDWR|getattr(os,"O_NOFOLLOW",0),0o600)
        try:
            info=os.fstat(fd)
            if not os.path.isfile(lock_path) or info.st_uid!=os.getuid() or info.st_mode&0o077:
                raise MemoryArchiveError("Archive lock permissions are unsafe.")
            fcntl.flock(fd,fcntl.LOCK_EX)
            yield
        finally:
            try: fcntl.flock(fd,fcntl.LOCK_UN)
            finally: os.close(fd)

    def compact_due(self,now=None):
        with self._archive_lock():
            return self._compact_due_locked(now)

    def _compact_due_locked(self,now=None):
        now=(now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        cutoff=self._week_start(now).isoformat()
        with self._connect() as db:
            rows=db.execute("""SELECT event_id,owner_id,project_id,event_type,occurred_at,payload_json
                FROM memory_events WHERE archived_at IS NULL AND occurred_at < ?
                ORDER BY owner_id,project_id,occurred_at,event_id""",(cutoff,)).fetchall()
        groups=defaultdict(list)
        for row in rows:
            iso=datetime.fromisoformat(row["occurred_at"]).isocalendar()
            groups[(row["owner_id"],row["project_id"],f"{iso.year}-W{iso.week:02d}")].append(row)
        count=0
        for (owner,project,week),batch in groups.items():
            self._owner(owner)
            project_key=hashlib.sha256(project.encode("utf-8")).hexdigest()[:16]
            folder=self.archive_root/owner/project_key/week[:4]
            folder.mkdir(parents=True,exist_ok=True,mode=0o700)
            os.chmod(folder.parent,0o700); os.chmod(folder,0o700)
            path=folder/f"{week}.jsonl.gz"
            merged={}
            if path.exists():
                self._verify(path)
                with gzip.open(path,"rt",encoding="utf-8") as stream:
                    for line in stream:
                        item=json.loads(line); merged[item["event_id"]]=item
            for row in batch:
                merged[row["event_id"]]={"event_id":row["event_id"],"owner_id":owner,
                    "project_id":project,"event_type":row["event_type"],
                    "occurred_at":row["occurred_at"],"payload":json.loads(row["payload_json"] or "{}")}
            fd,tmp=tempfile.mkstemp(prefix=".archive-",suffix=".tmp",dir=folder)
            try:
                os.fchmod(fd,0o600)
                with os.fdopen(fd,"wb") as raw:
                    with gzip.GzipFile(fileobj=raw,mode="wb",mtime=0,filename="") as zipped:
                        for event_id in sorted(merged):
                            zipped.write((json.dumps(merged[event_id],ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode("utf-8"))
                    raw.flush(); os.fsync(raw.fileno())
                os.replace(tmp,path)
                dfd=os.open(folder,os.O_RDONLY|getattr(os,"O_DIRECTORY",0))
                try: os.fsync(dfd)
                finally: os.close(dfd)
            except Exception:
                try: os.unlink(tmp)
                except OSError: pass
                raise
            self._verify(path)
            digest=hashlib.sha256(path.read_bytes()).hexdigest()
            with self._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("UPDATE memory_events SET archive_sha256=? WHERE archive_path=?",
                           (digest,str(path)))
                for row in batch:
                    db.execute("""UPDATE memory_events SET payload_json=NULL,archive_path=?,archive_sha256=?,archived_at=?
                        WHERE event_id=? AND archived_at IS NULL""",(str(path),digest,now.isoformat(),row["event_id"]))
            count+=len(batch)
        if count:
            with self._connect() as db:
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                db.execute("VACUUM")
        return {"events_archived":count}

    def _verify(self,path):
        try:
            root=self.archive_root.resolve()
            resolved=path.resolve(strict=True)
            try:
                resolved.relative_to(root)
            except ValueError as exc:
                raise MemoryArchiveError("Archive escaped storage root.") from exc
            if path.is_symlink() or not resolved.is_file():
                raise MemoryArchiveError("Archive is not a regular file.")
            with gzip.open(resolved,"rt",encoding="utf-8") as stream:
                for line in stream:
                    try:
                        item=json.loads(line)
                    except (json.JSONDecodeError,UnicodeError) as exc:
                        raise MemoryArchiveError("Invalid archive event.") from exc
                    if not isinstance(item,dict) or not isinstance(item.get("event_id"),str):
                        raise MemoryArchiveError("Invalid archive event.")
        except MemoryArchiveError:
            raise
        except (OSError,EOFError,UnicodeError,zlib.error) as exc:
            raise MemoryArchiveError("Archive integrity verification failed.") from exc

    def search(self,owner_id,query,limit=6,project_id=None):
        with self._archive_lock():
            return self._search_locked(owner_id,query,limit,project_id)

    def _search_locked(self,owner_id,query,limit=6,project_id=None):
        self._owner(owner_id)
        if not isinstance(query,str) or len(query)>4096:
            raise MemoryArchiveError("Invalid memory query.")
        terms=list(dict.fromkeys(re.findall(r"[\w-]{3,}",query.lower())))[:12]
        if not terms: return []
        limit=max(1,min(int(limit),10)); found=[]; seen=set()
        with self._connect() as db:
            hot=db.execute("""SELECT event_id,project_id,event_type,occurred_at,payload_json
                FROM memory_events WHERE owner_id=? AND payload_json IS NOT NULL""",(owner_id,)).fetchall()
            archived=db.execute("SELECT DISTINCT archive_path,archive_sha256 FROM memory_events WHERE owner_id=? AND archive_path IS NOT NULL",(owner_id,)).fetchall()
        for row in hot:
            item={"event_id":row["event_id"],"project_id":row["project_id"],"event_type":row["event_type"],"occurred_at":row["occurred_at"],"payload":json.loads(row["payload_json"])}
            if project_id is None or item["project_id"] == project_id:
                self._score(item,terms,found,seen)
        checked=set()
        for row in archived:
            path=Path(row["archive_path"])
            if str(path) not in checked:
                self._verify(path)
                if hashlib.sha256(path.read_bytes()).hexdigest()!=row["archive_sha256"]:
                    raise MemoryArchiveError("Archived memory checksum mismatch.")
                checked.add(str(path))
            with gzip.open(path,"rt",encoding="utf-8") as stream:
                for line in stream:
                    item=json.loads(line)
                    if (item.get("owner_id")==owner_id
                            and (project_id is None or item.get("project_id")==project_id)):
                        self._score(item,terms,found,seen)
        found.sort(key=lambda item:(item["score"],item["occurred_at"]),reverse=True)
        return [{"event_id":x["event_id"],"project_id":x.get("project_id","personal"),
                 "event_type":x["event_type"],"occurred_at":x["occurred_at"],
                 "payload":x["payload"]} for x in found[:limit]]

    @staticmethod
    def _score(item,terms,found,seen):
        event_id=item.get("event_id")
        if not isinstance(event_id,str) or event_id in seen: return
        text=json.dumps(item.get("payload",{}),ensure_ascii=False).lower()
        score=sum(text.count(term) for term in terms)
        if score:
            seen.add(event_id); found.append({**item,"score":score})


class MemoryAuditMiddleware:
    """Durably journal authenticated Agent API requests and their outcomes."""
    def __init__(self, app, archive_provider, expected_token):
        self.app=app
        self.archive_provider=archive_provider
        self.expected_token=expected_token or ""

    async def __call__(self,scope,receive,send):
        if (scope["type"]!="http" or not scope.get("path","").startswith("/api/v1/")
                or scope.get("path")=="/api/v1/chat"):
            await self.app(scope,receive,send)
            return
        body=bytearray()
        total=0
        digest=hashlib.sha256()
        while True:
            message=await receive()
            if message["type"]=="http.disconnect":
                return
            if message["type"]!="http.request":
                continue
            chunk=message.get("body",b"")
            total+=len(chunk)
            digest.update(chunk)
            if total>1_048_576:
                await self._too_large(send)
                return
            body.extend(chunk)
            if not message.get("more_body",False):
                break
        replay=[{"type":"http.request","body":bytes(body),"more_body":False}]
        async def replay_receive():
            if replay:
                return replay.pop(0)
            return await receive()

        headers={key.lower():value for key,value in scope.get("headers",[])}
        auth=headers.get(b"authorization",b"").decode("latin1")
        supplied=auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        authenticated=bool(self.expected_token and supplied and hmac.compare_digest(supplied,self.expected_token))
        archive=self.archive_provider() if authenticated else None
        owner=hashlib.sha256(supplied.encode("utf-8")).hexdigest() if authenticated else None
        path=scope.get("path","")
        method=scope.get("method","")
        request_data={}
        if total<=262144 and body:
            try:
                parsed=json.loads(body.decode("utf-8"))
                if isinstance(parsed,dict):
                    request_data=parsed
            except (ValueError,UnicodeError):
                request_data={"body_sha256":digest.hexdigest(),"body_bytes":total}
        elif total:
            request_data={"body_sha256":digest.hexdigest(),"body_bytes":total,"body_truncated":True}
        if authenticated:
            if archive is None:
                await self._unavailable(send)
                return
            try:
                archive.record_event(owner,"agent.api_request",{
                    "method":method,"path":path,"request":request_data
                })
            except (MemoryArchiveError,OSError):
                await self._unavailable(send)
                return

        status={"code":500}
        async def capture_send(message):
            if message["type"]=="http.response.start":
                status["code"]=message["status"]
            await send(message)
        try:
            await self.app(scope,replay_receive,capture_send)
        finally:
            if authenticated and archive is not None:
                try:
                    archive.record_event(owner,"agent.api_result",{
                        "method":method,"path":path,"status_code":status["code"]
                    })
                except (MemoryArchiveError,OSError):
                    # The durable request-intent event remains; underlying task/workflow
                    # stores remain the authoritative execution ledger.
                    pass

    @staticmethod
    async def _too_large(send):
        payload=b'{"detail":"Request body exceeds the Agent journal limit."}'
        await send({"type":"http.response.start","status":413,
                    "headers":[(b"content-type",b"application/json"),
                               (b"content-length",str(len(payload)).encode("ascii"))]})
        await send({"type":"http.response.body","body":payload})

    @staticmethod
    async def _unavailable(send):
        payload=b'{"detail":"ALPHA could not durably journal this operation."}'
        await send({"type":"http.response.start","status":503,
                    "headers":[(b"content-type",b"application/json"),
                               (b"content-length",str(len(payload)).encode("ascii"))]})
        await send({"type":"http.response.body","body":payload})
