"""Weekly user-session compaction entry point for systemd."""
import json
from pathlib import Path
from .memory_archive import MemoryArchive

def main():
    data=Path.home()/".local/share/alpha/agent"
    database=data/"conversations.sqlite3"
    if not database.is_file():
        return
    archive=MemoryArchive(database,data/"memory-archive")
    print(json.dumps(archive.compact_due(),ensure_ascii=False))

if __name__=="__main__":
    main()
