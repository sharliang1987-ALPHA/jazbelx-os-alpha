#!/usr/bin/env python3
"""One-time importer for ChatGPT data export conversations.json."""
from __future__ import annotations
import argparse, hashlib, json, os, stat, sys
from datetime import datetime, timezone
from pathlib import Path

AGENT_ROOT=Path(__file__).resolve().parents[1]/"alpha-layer/config/includes.chroot/usr/lib/alpha/agent/alpha"
sys.path.insert(0,str(AGENT_ROOT))
from memory_archive import MemoryArchive

def extract_text(message):
    content=message.get("content") or {}
    parts=content.get("parts",[]) if isinstance(content,dict) else []
    result=[]
    for part in parts:
        if isinstance(part,str): result.append(part)
        elif isinstance(part,dict) and isinstance(part.get("text"),str): result.append(part["text"])
    return "\n".join(result).strip()

def to_datetime(value):
    try: return datetime.fromtimestamp(float(value),tz=timezone.utc)
    except (TypeError,ValueError,OverflowError,OSError): return datetime.now(timezone.utc)

def main():
    parser=argparse.ArgumentParser(description="Import ChatGPT conversations into ALPHA's private journal.")
    parser.add_argument("export",type=Path,help="conversations.json from the ChatGPT data export")
    parser.add_argument("--data-dir",type=Path,default=Path.home()/".local/share/alpha/agent")
    args=parser.parse_args()
    token_path=args.data_dir/"api.token"
    info=token_path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)&0o077:
        raise SystemExit("ALPHA identity token failed owner/permission validation.")
    token=token_path.read_text(encoding="ascii").strip()
    if len(token)<32: raise SystemExit("ALPHA identity token is invalid.")
    owner=hashlib.sha256(token.encode("utf-8")).hexdigest()
    store=MemoryArchive(args.data_dir/"conversations.sqlite3",args.data_dir/"memory-archive")
    with args.export.open("r",encoding="utf-8") as stream: conversations=json.load(stream)
    if not isinstance(conversations,list): raise SystemExit("Expected conversations.json array.")
    imported=0
    for conversation in conversations:
        if not isinstance(conversation,dict): continue
        cid=str(conversation.get("id") or conversation.get("conversation_id") or "unknown")
        title=str(conversation.get("title") or "Imported ChatGPT conversation")[:240]
        mapping=conversation.get("mapping") or {}
        messages=[]
        if isinstance(mapping,dict):
            for node_id,node in mapping.items():
                if not isinstance(node,dict): continue
                msg=node.get("message")
                if not isinstance(msg,dict): continue
                author=msg.get("author") or {}
                role=author.get("role") if isinstance(author,dict) else None
                if role not in {"user","assistant"}: continue
                body=extract_text(msg)
                if body: messages.append((to_datetime(msg.get("create_time")),str(msg.get("id") or node_id),role,body))
        messages.sort(key=lambda item:item[0])
        for created,message_id,role,body in messages:
            event_id=hashlib.sha256(("chatgpt-export:"+cid+":"+message_id).encode("utf-8")).hexdigest()[:32]
            store.record_event(owner,"import.chatgpt_message",{
                "source":"ChatGPT export","conversation_id":cid,"conversation_title":title,
                "message_id":message_id,"role":role,"content":body
            },project_id="chatgpt-import",occurred_at=created,event_id=event_id)
            imported+=1
    compacted=store.compact_due()
    print(json.dumps({"conversations_seen":len(conversations),"messages_imported_or_already_present":imported,
        "older_events_archived":compacted["events_archived"],
        "archive_root":str(args.data_dir/"memory-archive")},ensure_ascii=False,indent=2))

if __name__=="__main__": main()
