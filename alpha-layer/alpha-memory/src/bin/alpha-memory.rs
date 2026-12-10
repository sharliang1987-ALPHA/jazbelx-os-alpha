use alpha_memory_policy::{read_bounded_line, store::MemoryStore};
use serde::{Deserialize, Serialize};
use std::io::{self, BufRead, Write};
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
enum Request {
    InitProject { project_id: String, name: String },
    Save { record_id: String, project_id: Option<String>, kind: String, title: String, content: String },
    Search { query: String, project_id: Option<String>, limit: Option<usize> },
    Delete { record_id: String },
}

#[derive(Serialize)]
struct Response<T: Serialize> {
    ok: bool,
    data: Option<T>,
    error: Option<String>,
}

fn timestamp() -> String {
    let seconds = SystemTime::now().duration_since(UNIX_EPOCH)
        .unwrap_or_default().as_secs();
    format!("unix:{seconds}")
}

fn database_path() -> Result<PathBuf, String> {
    let home = std::env::var_os("HOME").ok_or("HOME is not set")?;
    let dir = PathBuf::from(home).join(".local/share/alpha-os");
    std::fs::create_dir_all(&dir).map_err(|_| "cannot create ALPHA data directory")?;
    #[cfg(unix)] {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&dir, std::fs::Permissions::from_mode(0o700))
            .map_err(|_| "cannot secure ALPHA data directory")?;
    }
    Ok(dir.join("alpha-memory.sqlite3"))
}

fn respond<T: Serialize>(response: Response<T>) {
    if let Ok(line) = serde_json::to_string(&response) {
        println!("{line}");
        let _ = io::stdout().flush();
    }
}

fn main() {
    let path = match database_path() {
        Ok(path) => path,
        Err(error) => {
            respond(Response::<()>{ ok:false, data:None, error:Some(error.into()) });
            return;
        }
    };
    let stdin = io::stdin();
    let mut input = stdin.lock();
    loop {
        let line = match read_bounded_line(&mut input, 1_048_576) {
            Ok(Some(line)) => line,
            Ok(None) => break,
            Err(_) => {
                respond(Response::<()>{ok:false,data:None,error:Some("request exceeds limit or is invalid UTF-8".into())});
                break;
            }
        };
        let request: Request = match serde_json::from_str(&line) {
            Ok(request) => request,
            Err(_) => {
                respond(Response::<()>{ok:false,data:None,error:Some("invalid request".into())});
                continue;
            }
        };
        let result = (|| -> Result<serde_json::Value, String> {
            let mut store = MemoryStore::open(&path).map_err(|_| "database unavailable")?;
            match request {
                Request::InitProject { project_id, name } => {
                    if project_id.trim().is_empty() || project_id.len()>100 || name.trim().is_empty() || name.len()>160 {
                        return Err("invalid project".into());
                    }
                    store.register_project(&project_id, &name, &timestamp()).map_err(|_| "project registration failed")?;
                    Ok(serde_json::json!({"project_id": project_id}))
                }
                Request::Save { record_id, project_id, kind, title, content } => {
                    store.create_record(&record_id, project_id.as_deref(), &kind, &title, &content, "user", &timestamp())
                        .map_err(|_| "memory record rejected")?;
                    Ok(serde_json::json!({"record_id": record_id, "saved": true}))
                }
                Request::Search { query, project_id, limit } => {
                    let records = store.search_records(&query, project_id.as_deref(), limit.unwrap_or(10))
                        .map_err(|_| "memory search failed")?;
                    Ok(serde_json::Value::Array(records.into_iter().map(|record| serde_json::json!({
                        "record_id": record.record_id, "project_id": record.project_id,
                        "kind": record.kind, "status": record.status, "title": record.title,
                        "content": record.content, "recorded_at": record.recorded_at
                    })).collect()))
                }
                Request::Delete { record_id } => {
                    let deleted = store.delete_record(&record_id, "user", &timestamp())
                        .map_err(|_| "memory deletion failed")?;
                    Ok(serde_json::json!({"record_id": record_id, "deleted": deleted}))
                }
            }
        })();
        match result {
            Ok(data) => respond(Response{ok:true,data:Some(data),error:None}),
            Err(error) => respond(Response::<serde_json::Value>{ok:false,data:None,error:Some(error.into())}),
        }
    }
}
