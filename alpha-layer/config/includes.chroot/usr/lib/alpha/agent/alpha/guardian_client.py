"""ALPHA-side durable receiver for Guardian incidents."""
import asyncio, json, logging, re, socket
from pathlib import Path

SOCKET='/run/alpha-guardian/bridge.sock'\nLOG=logging.getLogger(__name__)

def _request(data):
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
        s.settimeout(3); s.connect(SOCKET)
        s.sendall((json.dumps(data,separators=(',',':'))+'\n').encode())
        stream=s.makefile('rb'); line=stream.readline(256*1024+1)
        if not line or len(line)>256*1024: raise RuntimeError('Invalid Guardian bridge response')
        return json.loads(line.decode('utf-8'))

def _sync_once(archive,owner_id):
    result=_request({'op':'FETCH','limit':20})
    events=result.get('events',[])
    if not isinstance(events,list): raise RuntimeError('Invalid Guardian event batch')
    delivered=0
    for event in events:
        if not isinstance(event,dict): continue
        event_id=event.get('event_id'); event_type=event.get('event')
        if not isinstance(event_id,str) or not re.fullmatch(r'[0-9a-f]{32}',event_id) or not isinstance(event_type,str) or not event_type or len(event_type)>96: continue
        archive.record_event(owner_id,'guardian.'+event_type.replace('_','.'),event,project_id='alpha-guardian',event_id=event_id)
        ack=_request({'op':'ACK','event_id':event_id})
        if ack.get('acknowledged') is True: delivered+=1
    return delivered

async def run_guardian_receiver(archive,owner_id):
    while True:
        try: await asyncio.to_thread(_sync_once,archive,owner_id)
        except asyncio.CancelledError: raise
        except Exception:\n            LOG.exception('Guardian incident synchronization failed; events remain queued for retry')
        await asyncio.sleep(5)
