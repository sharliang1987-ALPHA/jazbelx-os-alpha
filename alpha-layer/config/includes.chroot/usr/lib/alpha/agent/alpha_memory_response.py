"""Laboratory candidate: strict ALPHA MEMORY stdio protocol v1 response validation."""
from typing import Any
PROTOCOL_VERSION=1
MAX_SEARCH_RESULTS=8
MAX_RECORD_CONTENT_CHARS=8192
KNOWN_ERROR_CODES={"INVALID_REQUEST","INVALID_REQUEST_ID","UNSUPPORTED_PROTOCOL","INVALID_FRAME","STORAGE_UNAVAILABLE","DATABASE_UNAVAILABLE","INVALID_PROJECT","PROJECT_WRITE_FAILED","RECORD_REJECTED","SEARCH_FAILED","DELETE_FAILED","RESPONSE_TOO_LARGE"}
class MemoryProtocolError(ValueError): pass
class MemoryUnavailableError(MemoryProtocolError): pass
def req(ok,msg):
    if not ok: raise MemoryProtocolError(msg)
def nonempty(v): return isinstance(v,str) and bool(v.strip())
def validate_response(response: Any, *, action: str, request_id: str) -> Any:
    req(nonempty(request_id),"expected request_id must be non-empty")
    req(isinstance(response,dict),"response must be an object")
    fields={"protocol_version","request_id","ok","data","error"}
    req(set(response)==fields,"response envelope fields are invalid")
    ver=response["protocol_version"]
    req(isinstance(ver,int) and not isinstance(ver,bool) and ver==1,"invalid protocol_version")
    req(isinstance(response["request_id"],str) and nonempty(response["request_id"]),"response request_id must be non-empty")
    req(isinstance(response["ok"],bool),"ok must be boolean")
    if response["ok"] is False:
        req(response["data"] is None,"error data must be null")
        err=response["error"]
        req(isinstance(err,dict) and set(err)=={"code","message"} and nonempty(err.get("code")) and nonempty(err.get("message")),"invalid error envelope")
        # Rust emits this sentinel before it can read the caller's request.
        if response["request_id"]=="startup":
            req(err["code"]=="STORAGE_UNAVAILABLE","invalid startup error code")
            raise MemoryUnavailableError("ALPHA MEMORY storage unavailable")
        req(response["request_id"]==request_id,"request_id mismatch")
        req(err["code"] in KNOWN_ERROR_CODES,"unknown engine error code")
        raise MemoryProtocolError("engine operation failed: "+err["code"])
    req(response["request_id"]==request_id,"request_id mismatch")
    req(response["request_id"]!="startup","startup id cannot be successful")
    req(request_id!="startup","startup id cannot be successful")
    req(response["error"] is None,"success error must be null")
    data=response["data"]
    if action=="init_project":
        req(isinstance(data,dict) and set(data)=={"project_id"} and nonempty(data.get("project_id")),"invalid init_project data")
    elif action=="save":
        req(isinstance(data,dict) and set(data)=={"record_id","saved"} and nonempty(data.get("record_id")) and data.get("saved") is True,"invalid save data")
    elif action=="delete":
        req(isinstance(data,dict) and set(data)=={"record_id","deleted"} and nonempty(data.get("record_id")) and isinstance(data.get("deleted"),bool),"invalid delete data")
    elif action=="search":
        req(isinstance(data,list) and len(data)<=MAX_SEARCH_RESULTS,"invalid search result array")
        required={"record_id","project_id","kind","status","title","content","content_truncated","recorded_at"}
        for item in data:
            req(isinstance(item,dict) and set(item)==required,"invalid search record fields")
            req(nonempty(item["record_id"]),"invalid record_id")
            req(item["project_id"] is None or isinstance(item["project_id"],str),"invalid project_id")
            for k in ("kind","status","title","content","recorded_at"): req(isinstance(item[k],str),"invalid "+k)
            req(len(item["content"])<=MAX_RECORD_CONTENT_CHARS,"search content too long")
            req(isinstance(item["content_truncated"],bool),"invalid content_truncated")
    else: raise MemoryProtocolError("unsupported client action")
    return data
