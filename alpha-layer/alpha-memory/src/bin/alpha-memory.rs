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
    use std::fs;
    #[cfg(unix)]
    use std::os::unix::fs::{MetadataExt, PermissionsExt};

    let home = std::env::var_os("HOME").ok_or("HOME is not set")?;
    let home = PathBuf::from(home);
    if !home.is_absolute() {
        return Err("HOME must be an absolute path".into());
    }
    let home_meta = fs::symlink_metadata(&home)
        .map_err(|_| "HOME directory is unavailable")?;
    if home_meta.file_type().is_symlink() || !home_meta.is_dir() {
        return Err("HOME must be a real directory".into());
    }
    #[cfg(unix)]
    if home_meta.uid() != unsafe { libc::geteuid() } {
        return Err("HOME directory is not owned by the current user".into());
    }
    let home = fs::canonicalize(&home).map_err(|_| "HOME directory is unavailable")?;
    let mut dir = home.clone();
    for component in [".local", "share", "alpha-os"] {
        dir.push(component);
        match fs::create_dir(&dir) {
            Ok(()) => {},
            Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {},
            Err(_) => return Err("cannot create ALPHA data directory".into()),
        }
        let metadata = fs::symlink_metadata(&dir)
            .map_err(|_| "ALPHA data directory is unavailable")?;
        if metadata.file_type().is_symlink() || !metadata.is_dir() {
            return Err("ALPHA data path must not contain a symbolic link".into());
        }
        #[cfg(unix)]
        if metadata.uid() != unsafe { libc::geteuid() } {
            return Err("ALPHA data directory is not owned by the current user".into());
        }
    }
    #[cfg(unix)] {
        fs::set_permissions(&dir, fs::Permissions::from_mode(0o700))
            .map_err(|_| "cannot secure ALPHA data directory")?;
    }
    let database = dir.join("alpha-memory.sqlite3");
    if let Ok(meta) = fs::symlink_metadata(&database) {
        if meta.file_type().is_symlink() || !meta.is_file() {
            return Err("ALPHA database path must be a regular file".into());
        }
        #[cfg(unix)]
        if meta.uid() != unsafe { libc::geteuid() } {
            return Err("ALPHA database is not owned by the current user".into());
        }
    }
    Ok(database)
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
                    // Bound the response size even when stored records contain maximum-size bodies.
                    let bounded_limit = limit.unwrap_or(8).clamp(1, 8);
                    let records = store.search_records(&query, project_id.as_deref(), bounded_limit)
                        .map_err(|_| "memory search failed")?;
                    Ok(serde_json::Value::Array(records.into_iter().map(|record| {
                        let preview: String = record.content.chars().take(8192).collect();
                        let truncated = record.content.chars().count() > preview.chars().count();
                        serde_json::json!({
                            "record_id": record.record_id, "project_id": record.project_id,
                            "kind": record.kind, "status": record.status, "title": record.title,
                            "content": preview, "content_truncated": truncated,
                            "recorded_at": record.recorded_at
                        })
                    }).collect()))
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
