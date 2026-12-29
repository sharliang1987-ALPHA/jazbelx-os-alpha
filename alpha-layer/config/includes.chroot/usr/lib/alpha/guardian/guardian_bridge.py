#!/usr/bin/python3
"""Durable Guardian event bridge; peer credentials restrict clients to active local sessions."""
import json, os, socket, sqlite3, struct, subprocess, threading, time
from pathlib import Path

STATE=Path('/var/lib/alpha-guardian')
DB=STATE/'events.sqlite3'
SOCKET=Path('/run/alpha-guardian/bridge.sock')

def enqueue(record):
    STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    with sqlite3.connect(DB,timeout=10) as db:
        db.execute('PRAGMA synchronous=FULL')
        db.execute('CREATE TABLE IF NOT EXISTS pending_events(event_id TEXT PRIMARY KEY,payload TEXT NOT NULL,created REAL NOT NULL)')
        db.execute('INSERT OR IGNORE INTO pending_events VALUES(?,?,?)',(record['event_id'],json.dumps(record,ensure_ascii=False,sort_keys=True),time.time()))

def active_local_uids():
    try:
        r=subprocess.run(['/usr/bin/loginctl','list-sessions','--no-legend'],capture_output=True,text=True,timeout=5,env={'PATH':'/usr/bin:/bin','LANG':'C'})
        if r.returncode: return set()
        allowed=set()
        for line in r.stdout.splitlines():
            fields=line.split()
            if not fields: continue
            d=subprocess.run(['/usr/bin/loginctl','show-session',fields[0],'-p','User','-p','Active','-p','Remote','-p','Seat'],capture_output=True,text=True,timeout=3,env={'PATH':'/usr/bin:/bin','LANG':'C'})
            v=dict(x.split('=',1) for x in d.stdout.splitlines() if '=' in x)
            if d.returncode==0 and v.get('Active')=='yes' and v.get('Remote')=='no' and v.get('Seat')=='seat0':
                try: allowed.add(int(v['User']))
                except (KeyError,ValueError): pass
        return allowed
    except (OSError,subprocess.SubprocessError): return set()

def handle(c):
    try:
        if not hasattr(socket,'SO_PEERCRED'): return
        _,uid,_=struct.unpack('3i',c.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize('3i')))
        if uid not in active_local_uids(): return
        c.settimeout(3); f=c.makefile('rwb'); line=f.readline(4097)
        if not line or len(line)>4096: return
        q=json.loads(line.decode('utf-8'))
        if not isinstance(q,dict): return
        if q.get('op')=='FETCH':
            n=q.get('limit',20)
            if type(n) is not int or not 1<=n<=50: return
            with sqlite3.connect(DB,timeout=5) as db: rows=db.execute('SELECT payload FROM pending_events ORDER BY created LIMIT ?', (n,)).fetchall()
            f.write((json.dumps({'events':[json.loads(x[0]) for x in rows]})+'\n').encode()); f.flush()
        elif q.get('op')=='ACK':
            eid=q.get('event_id','')
            if not isinstance(eid,str) or len(eid)!=32 or any(x not in '0123456789abcdef' for x in eid): return
            with sqlite3.connect(DB,timeout=5) as db: db.execute('DELETE FROM pending_events WHERE event_id=?',(eid,))
            f.write(b'{"acknowledged":true}\\n'); f.flush()
    except (OSError,ValueError,TypeError,sqlite3.Error): pass
    finally: c.close()

def serve():
    SOCKET.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    while True:
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            try:
                SOCKET.unlink()
            except FileNotFoundError:
                pass
            server.bind(str(SOCKET))
            os.chmod(SOCKET, 0o666)
            server.listen(8)
            while True:
                client, _ = server.accept()
                threading.Thread(target=handle, args=(client,), daemon=True).start()
        except OSError:
            time.sleep(2)
        finally:
            server.close()
            try:
                SOCKET.unlink()
            except FileNotFoundError:
                pass

def start():
    threading.Thread(target=serve, name='guardian-event-bridge', daemon=True).start()
