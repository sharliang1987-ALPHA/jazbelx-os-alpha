use alpha_memory_policy::{read_bounded_line, store::MemoryStore};
use serde::{Deserialize, Serialize};
use std::io::{self, BufRead, Write};
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};

const PROTOCOL_VERSION: u16 = 1;
const MAX_FRAME_BYTES: usize = 1_048_576;
const MAX_RESPONSE_BYTES: usize = 1_048_576;

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
enum Operation {
    InitProject {
        project_id: String,
        name: String,
    },
    Save {
        record_id: String,
        project_id: String,
        kind: String,
        title: String,
        content: String,
    },
    Search {
        query: String,
        project_id: String,
        limit: Option<usize>,
    },
    Delete {
        project_id: String,
        record_id: String,
    },
}

#[derive(Deserialize)]
struct Request {
    protocol_version: u16,
    request_id: String,
    #[serde(flatten)]
    operation: Operation,
}

#[derive(Serialize)]
struct ErrorBody {
    code: &'static str,
    message: &'static str,
}

#[derive(Serialize)]
struct Response<T: Serialize> {
    protocol_version: u16,
    request_id: String,
    ok: bool,
    data: Option<T>,
    error: Option<ErrorBody>,
}

struct LimitedBuffer {
    bytes: Vec<u8>,
    limit: usize,
}

impl Write for LimitedBuffer {
    fn write(&mut self, input: &[u8]) -> io::Result<usize> {
        if self.bytes.len().saturating_add(input.len()) > self.limit {
            return Err(io::Error::new(
                io::ErrorKind::WriteZero,
                "response limit exceeded",
            ));
        }
        self.bytes.extend_from_slice(input);
        Ok(input.len())
    }
    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

fn emit<T: Serialize>(response: &Response<T>) -> io::Result<()> {
    let mut bounded = LimitedBuffer {
        bytes: Vec::new(),
        limit: MAX_RESPONSE_BYTES,
    };
    if serde_json::to_writer(&mut bounded, response).is_err() {
        let fallback: Response<serde_json::Value> = Response {
            protocol_version: PROTOCOL_VERSION,
            request_id: response.request_id.clone(),
            ok: false,
            data: None,
            error: Some(ErrorBody {
                code: "RESPONSE_TOO_LARGE",
                message: "response exceeds limit",
            }),
        };
        let mut fallback_bytes = Vec::with_capacity(192);
        serde_json::to_writer(&mut fallback_bytes, &fallback)?;
        let stdout = io::stdout();
        let mut out = stdout.lock();
        out.write_all(&fallback_bytes)?;
        out.write_all(b"\n")?;
        return out.flush();
    }

    let stdout = io::stdout();
    let mut out = stdout.lock();
    out.write_all(&bounded.bytes)?;
    out.write_all(b"\n")?;
    out.flush()
}
fn success(request_id: String, data: serde_json::Value) -> Response<serde_json::Value> {
    Response {
        protocol_version: PROTOCOL_VERSION,
        request_id,
        ok: true,
        data: Some(data),
        error: None,
    }
}

fn failure(
    request_id: String,
    code: &'static str,
    message: &'static str,
) -> Response<serde_json::Value> {
    Response {
        protocol_version: PROTOCOL_VERSION,
        request_id,
        ok: false,
        data: None,
        error: Some(ErrorBody { code, message }),
    }
}

fn valid_request_id(id: &str) -> bool {
    !id.is_empty()
        && id.len() <= 128
        && id
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_' || b == b'.')
}

fn timestamp() -> String {
    let seconds = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs();
    format!("unix:{seconds}")
}

fn database_path() -> Result<PathBuf, String> {
    use std::fs;
    #[cfg(unix)]
    use std::os::unix::fs::{MetadataExt, PermissionsExt};
    let home = PathBuf::from(std::env::var_os("HOME").ok_or("HOME is not set")?);
    if !home.is_absolute() {
        return Err("HOME must be an absolute path".into());
    }
    let home_meta = fs::symlink_metadata(&home).map_err(|_| "HOME directory is unavailable")?;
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
            Ok(()) => {}
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {}
            Err(_) => return Err("cannot create ALPHA data directory".into()),
        }
        let metadata =
            fs::symlink_metadata(&dir).map_err(|_| "ALPHA data directory is unavailable")?;
        if metadata.file_type().is_symlink() || !metadata.is_dir() {
            return Err("ALPHA data path must not contain a symbolic link".into());
        }
        #[cfg(unix)]
        if metadata.uid() != unsafe { libc::geteuid() } {
            return Err("ALPHA data directory is not owned by the current user".into());
        }
    }
    #[cfg(unix)]
    fs::set_permissions(&dir, fs::Permissions::from_mode(0o700))
        .map_err(|_| "cannot secure ALPHA data directory")?;
    let database = dir.join("alpha-memory.sqlite3");
    secure_database_file(&database)?;
    Ok(database)
}

#[cfg(unix)]
fn secure_database_file(path: &std::path::Path) -> Result<(), String> {
    use std::fs::{self, OpenOptions};
    use std::os::unix::fs::{MetadataExt, OpenOptionsExt};

    // Create atomically: never follow a symlink and never replace an existing DB.
    match OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW | libc::O_CLOEXEC)
        .open(path)
    {
        Ok(file) => {
            let metadata = file
                .metadata()
                .map_err(|_| "cannot inspect ALPHA database")?;
            if !metadata.is_file()
                || metadata.uid() != unsafe { libc::geteuid() }
                || metadata.nlink() != 1
                || metadata.mode() & 0o077 != 0
            {
                drop(file);
                let _ = fs::remove_file(path);
                return Err("new ALPHA database failed security checks".into());
            }
        }
        Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {}
        Err(_) => return Err("cannot create ALPHA database securely".into()),
    }

    let metadata = fs::symlink_metadata(path).map_err(|_| "ALPHA database is unavailable")?;
    if metadata.file_type().is_symlink()
        || !metadata.is_file()
        || metadata.uid() != unsafe { libc::geteuid() }
        || metadata.nlink() != 1
        || metadata.mode() & 0o077 != 0
    {
        return Err(
            "ALPHA database must be a private, single-link regular file owned by the current user"
                .into(),
        );
    }
    Ok(())
}

#[cfg(not(unix))]
fn secure_database_file(path: &std::path::Path) -> Result<(), String> {
    use std::fs::{self, OpenOptions};
    match OpenOptions::new().write(true).create_new(true).open(path) {
        Ok(_) => {}
        Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {}
        Err(_) => return Err("cannot create ALPHA database securely".into()),
    }
    let metadata = fs::symlink_metadata(path).map_err(|_| "ALPHA database is unavailable")?;
    if metadata.file_type().is_symlink() || !metadata.is_file() {
        return Err("ALPHA database path must be a regular file".into());
    }
    Ok(())
}

#[cfg(unix)]
fn local_principal_id() -> Result<String, &'static str> {
    use sha2::{Digest, Sha256};
    let uid = unsafe { libc::geteuid() };
    let digest = Sha256::digest(format!("ALPHA-MEMORY-LOCAL-OS-USER-V1:{uid}").as_bytes());
    Ok(digest.iter().map(|byte| format!("{byte:02x}")).collect())
}

#[cfg(not(unix))]
fn local_principal_id() -> Result<String, &'static str> {
    Err("local OS identity is unavailable on this platform")
}

fn execute(
    operation: Operation,
    path: &PathBuf,
) -> Result<serde_json::Value, (&'static str, &'static str)> {
    let mut store =
        MemoryStore::open(path).map_err(|_| ("DATABASE_UNAVAILABLE", "database unavailable"))?;
    let principal_id =
        local_principal_id().map_err(|_| ("IDENTITY_UNAVAILABLE", "local identity unavailable"))?;
    let now = timestamp();
    match operation {
        Operation::InitProject { project_id, name } => {
            if project_id.trim().is_empty()
                || project_id.len() > 100
                || name.trim().is_empty()
                || name.len() > 160
            {
                return Err(("INVALID_PROJECT", "invalid project"));
            }
            store
                .create_project_for_principal(&project_id, &name, &principal_id, &now)
                .map_err(|_| ("PROJECT_CREATE_DENIED", "project creation failed"))?;
            Ok(serde_json::json!({"project_id": project_id}))
        }
        Operation::Save {
            record_id,
            project_id,
            kind,
            title,
            content,
        } => {
            if project_id.trim().is_empty() || project_id.len() > 100 {
                return Err(("INVALID_PROJECT", "invalid project"));
            }
            store
                .register_principal(&principal_id, "local_os_user", &now)
                .map_err(|_| ("IDENTITY_DENIED", "local identity is inactive"))?;
            let allowed = store
                .authorize_project_operation(&principal_id, &project_id, "save")
                .map_err(|_| ("AUTHORIZATION_FAILED", "project authorization failed"))?;
            if !allowed {
                return Err(("PROJECT_ACCESS_DENIED", "project access denied"));
            }
            store
                .create_record(
                    &record_id,
                    &project_id,
                    &kind,
                    &title,
                    &content,
                    "user",
                    &now,
                )
                .map_err(|_| ("RECORD_REJECTED", "memory record rejected"))?;
            Ok(serde_json::json!({"record_id": record_id, "saved": true}))
        }
        Operation::Search {
            query,
            project_id,
            limit,
        } => {
            if project_id.trim().is_empty() || project_id.len() > 100 {
                return Err(("INVALID_PROJECT", "invalid project"));
            }
            store
                .register_principal(&principal_id, "local_os_user", &now)
                .map_err(|_| ("IDENTITY_DENIED", "local identity is inactive"))?;
            let allowed = store
                .authorize_project_operation(&principal_id, &project_id, "search")
                .map_err(|_| ("AUTHORIZATION_FAILED", "project authorization failed"))?;
            if !allowed {
                return Err(("PROJECT_ACCESS_DENIED", "project access denied"));
            }
            let bounded_limit = limit.unwrap_or(8).clamp(1, 8);
            let records = store
                .search_records(&query, &project_id, bounded_limit)
                .map_err(|_| ("SEARCH_FAILED", "memory search failed"))?;
            Ok(serde_json::Value::Array(records.into_iter().map(|record| {
                let preview: String = record.content.chars().take(8192).collect();
                let truncated = record.content.chars().count() > preview.chars().count();
                serde_json::json!({
                    "record_id": record.record_id, "project_id": record.project_id,
                    "kind": record.kind, "status": record.status, "title": record.title,
                    "content": preview, "content_truncated": truncated, "recorded_at": record.recorded_at
                })
            }).collect()))
        }
        Operation::Delete {
            project_id,
            record_id,
        } => {
            if project_id.trim().is_empty() || project_id.len() > 100 {
                return Err(("INVALID_PROJECT", "invalid project"));
            }
            store
                .register_principal(&principal_id, "local_os_user", &now)
                .map_err(|_| ("IDENTITY_DENIED", "local identity is inactive"))?;
            let allowed = store
                .authorize_project_operation(&principal_id, &project_id, "delete")
                .map_err(|_| ("AUTHORIZATION_FAILED", "project authorization failed"))?;
            if !allowed {
                return Err(("PROJECT_ACCESS_DENIED", "project access denied"));
            }
            let deleted = store
                .delete_record_in_project(&project_id, &record_id, "user", &now)
                .map_err(|_| ("DELETE_FAILED", "memory deletion failed"))?;
            Ok(serde_json::json!({"record_id": record_id, "deleted": deleted}))
        }
    }
}

fn open_admin_tty() -> Result<(std::fs::File, std::io::BufReader<std::fs::File>), &'static str> {
    use std::fs::OpenOptions;
    use std::io::IsTerminal;
    let output = OpenOptions::new()
        .write(true)
        .open("/dev/tty")
        .map_err(|_| "a local controlling terminal is required")?;
    let input = OpenOptions::new()
        .read(true)
        .open("/dev/tty")
        .map_err(|_| "a local controlling terminal is required")?;
    if !output.is_terminal() || !input.is_terminal() {
        return Err("a local interactive terminal is required");
    }
    Ok((output, std::io::BufReader::new(input)))
}

fn confirmation_phrase(project_id: &str) -> String {
    format!("CLAIM LEGACY PROJECT {project_id}")
}

fn admin_list_unclaimed(path: &PathBuf) -> Result<(), &'static str> {
    let (mut tty, _input) = open_admin_tty()?;
    let store = MemoryStore::open(path).map_err(|_| "ALPHA MEMORY database unavailable")?;
    let projects = store
        .list_unclaimed_legacy_projects(200)
        .map_err(|_| "cannot read legacy project inventory")?;
    if projects.is_empty() {
        writeln!(tty, "No hay proyectos heredados pendientes de reclamación.")
            .map_err(|_| "cannot write to terminal")?;
        return Ok(());
    }
    writeln!(tty, "PROYECTOS HEREDADOS SIN PROPIETARIO ACTIVO")
        .map_err(|_| "cannot write to terminal")?;
    for project in projects {
        writeln!(
            tty,
            "- {} | {} | estado={} | registros={} | creado={} | actualizado={}",
            project.project_id,
            project.name,
            project.status,
            project.memory_record_count,
            project.created_at,
            project.updated_at
        )
        .map_err(|_| "cannot write to terminal")?;
    }
    tty.flush().map_err(|_| "cannot write to terminal")?;
    Ok(())
}

fn admin_claim_legacy(path: &PathBuf, project_id: &str) -> Result<(), &'static str> {
    if project_id.trim().is_empty()
        || project_id.len() > 100
        || project_id.chars().any(char::is_control)
    {
        return Err("invalid project identifier");
    }
    let (mut tty, mut input) = open_admin_tty()?;
    let mut store = MemoryStore::open(path).map_err(|_| "ALPHA MEMORY database unavailable")?;
    let projects = store
        .list_unclaimed_legacy_projects(200)
        .map_err(|_| "cannot read legacy project inventory")?;
    let project = projects
        .iter()
        .find(|item| item.project_id == project_id)
        .ok_or("project is not eligible for legacy claim")?;

    writeln!(tty, "RECLAMACIÓN DE PROYECTO HEREDADO")
        .and_then(|_| writeln!(tty, "ID: {}", project.project_id))
        .and_then(|_| writeln!(tty, "Nombre: {}", project.name))
        .and_then(|_| writeln!(tty, "Estado: {}", project.status))
        .and_then(|_| writeln!(tty, "Registros existentes: {}", project.memory_record_count))
        .and_then(|_| {
            writeln!(
                tty,
                "No se mostrarán ni modificarán los recuerdos existentes."
            )
        })
        .and_then(|_| writeln!(tty, "Para confirmar, escribe exactamente:"))
        .and_then(|_| writeln!(tty, "{}", confirmation_phrase(project_id)))
        .and_then(|_| write!(tty, "> "))
        .and_then(|_| tty.flush())
        .map_err(|_| "cannot write confirmation prompt")?;

    let mut answer = String::new();
    input
        .read_line(&mut answer)
        .map_err(|_| "cannot read terminal confirmation")?;
    let answer = answer.trim_end_matches(&['\r', '\n'][..]);
    if answer != confirmation_phrase(project_id) {
        return Err("confirmation did not match; no project changes were made");
    }

    let principal_id = local_principal_id().map_err(|_| "local OS identity unavailable")?;
    let now = timestamp();
    store
        .register_principal(&principal_id, "local_os_user", &now)
        .map_err(|_| "local principal is inactive or unavailable")?;
    store
        .claim_legacy_project(project_id, &principal_id, &now)
        .map_err(|_| "legacy claim rejected; project state or ownership may have changed")?;
    writeln!(
        tty,
        "Proyecto reclamado correctamente. La operación quedó auditada."
    )
    .map_err(|_| "claim committed, but terminal confirmation could not be displayed")?;
    tty.flush()
        .map_err(|_| "claim committed, but terminal flush failed")?;
    Ok(())
}

fn admin_list_members(path: &PathBuf, project_id: &str) -> Result<(), &'static str> {
    if project_id.trim().is_empty()
        || project_id.len() > 100
        || project_id.chars().any(char::is_control)
    {
        return Err("invalid project identifier");
    }
    let (mut tty, _input) = open_admin_tty()?;
    let store = MemoryStore::open(path).map_err(|_| "ALPHA MEMORY database unavailable")?;
    let members = store
        .list_project_memberships(project_id)
        .map_err(|_| "cannot read project membership inventory")?;
    writeln!(tty, "MIEMBROS DEL PROYECTO {project_id}").map_err(|_| "cannot write to terminal")?;
    if members.is_empty() {
        writeln!(tty, "No hay membresías registradas.").map_err(|_| "cannot write to terminal")?;
    }
    for member in members {
        writeln!(
            tty,
            "- principal={} | tipo={} | identidad={} | rol={} | membresía={} | creada={} | revocada={}",
            member.principal_id, member.principal_type, member.principal_status,
            member.role, member.membership_status, member.created_at,
            member.revoked_at.as_deref().unwrap_or("-")
        ).map_err(|_| "cannot write to terminal")?;
    }
    tty.flush().map_err(|_| "cannot write to terminal")?;
    Ok(())
}

fn confirm_admin_action(
    tty: &mut std::fs::File,
    input: &mut std::io::BufReader<std::fs::File>,
    phrase: &str,
) -> Result<(), &'static str> {
    writeln!(tty, "Para confirmar, escribe exactamente: {phrase}")
        .and_then(|_| write!(tty, "> "))
        .and_then(|_| tty.flush())
        .map_err(|_| "cannot write confirmation prompt")?;
    let mut answer = String::new();
    input
        .read_line(&mut answer)
        .map_err(|_| "cannot read terminal confirmation")?;
    if answer.trim_end_matches(&['\r', '\n'][..]) != phrase {
        return Err("confirmation did not match; no changes were made");
    }
    Ok(())
}

fn admin_add_editor(path: &PathBuf, project_id: &str, target_id: &str) -> Result<(), &'static str> {
    if project_id.trim().is_empty()
        || project_id.len() > 100
        || project_id.chars().any(char::is_control)
        || target_id.trim().is_empty()
        || target_id.len() > 128
        || target_id.chars().any(char::is_control)
    {
        return Err("invalid project or principal identifier");
    }
    let (mut tty, mut input) = open_admin_tty()?;
    let phrase = format!("GRANT EDITOR {target_id} TO PROJECT {project_id}");
    confirm_admin_action(&mut tty, &mut input, &phrase)?;
    let actor = local_principal_id().map_err(|_| "local OS identity unavailable")?;
    let now = timestamp();
    let mut store = MemoryStore::open(path).map_err(|_| "ALPHA MEMORY database unavailable")?;
    store
        .register_principal(&actor, "local_os_user", &now)
        .map_err(|_| "local principal is inactive or unavailable")?;
    let changed = store
        .grant_editor_by_owner(project_id, &actor, target_id, &now)
        .map_err(|_| "editor grant denied; verify owner rights and target identity")?;
    writeln!(
        tty,
        "{}",
        if changed {
            "Editor agregado y auditado."
        } else {
            "El principal ya era miembro activo; no hubo cambios."
        }
    )
    .map_err(|_| "membership operation completed but terminal output failed")?;
    tty.flush()
        .map_err(|_| "membership operation completed but terminal flush failed")?;
    Ok(())
}

fn admin_revoke_member(
    path: &PathBuf,
    project_id: &str,
    target_id: &str,
) -> Result<(), &'static str> {
    if project_id.trim().is_empty()
        || project_id.len() > 100
        || project_id.chars().any(char::is_control)
        || target_id.trim().is_empty()
        || target_id.len() > 128
        || target_id.chars().any(char::is_control)
    {
        return Err("invalid project or principal identifier");
    }
    let (mut tty, mut input) = open_admin_tty()?;
    let phrase = format!("REVOKE MEMBER {target_id} FROM PROJECT {project_id}");
    confirm_admin_action(&mut tty, &mut input, &phrase)?;
    let actor = local_principal_id().map_err(|_| "local OS identity unavailable")?;
    let now = timestamp();
    let mut store = MemoryStore::open(path).map_err(|_| "ALPHA MEMORY database unavailable")?;
    store
        .register_principal(&actor, "local_os_user", &now)
        .map_err(|_| "local principal is inactive or unavailable")?;
    let changed = store
        .revoke_membership_by_owner(project_id, &actor, target_id, &now)
        .map_err(|_| {
            "membership revocation denied; verify owner rights and last-owner protection"
        })?;
    writeln!(
        tty,
        "{}",
        if changed {
            "Membresía revocada y auditada."
        } else {
            "No había una membresía activa; no hubo cambios."
        }
    )
    .map_err(|_| "membership operation completed but terminal output failed")?;
    tty.flush()
        .map_err(|_| "membership operation completed but terminal flush failed")?;
    Ok(())
}

fn run_admin_command(args: &[String], path: &PathBuf) -> Result<bool, &'static str> {
    match args {
        [command] if command == "--admin-list-unclaimed" => {
            admin_list_unclaimed(path)?;
            Ok(true)
        }
        [command, project_id] if command == "--claim-legacy" => {
            admin_claim_legacy(path, project_id)?;
            Ok(true)
        }
        [command, project_id] if command == "--admin-list-members" => {
            admin_list_members(path, project_id)?;
            Ok(true)
        }
        [command, project_id, target_id] if command == "--admin-add-editor" => {
            admin_add_editor(path, project_id, target_id)?;
            Ok(true)
        }
        [command, project_id, target_id] if command == "--admin-revoke-member" => {
            admin_revoke_member(path, project_id, target_id)?;
            Ok(true)
        }
        [] => Ok(false),
        _ => Err("usage: alpha-memory [--admin-list-unclaimed | --admin-list-members PROJECT_ID | --admin-add-editor PROJECT_ID PRINCIPAL_ID | --admin-revoke-member PROJECT_ID PRINCIPAL_ID | --claim-legacy PROJECT_ID]"),
    }
}

fn main() {
    let path = match database_path() {
        Ok(path) => path,
        Err(_) => {
            let _ = emit(&failure(
                "startup".into(),
                "STORAGE_UNAVAILABLE",
                "ALPHA MEMORY storage unavailable",
            ));
            return;
        }
    };
    let args: Vec<String> = std::env::args().skip(1).collect();
    match run_admin_command(&args, &path) {
        Ok(true) => return,
        Ok(false) => {}
        Err(message) => {
            eprintln!("ALPHA MEMORY admin: {message}");
            std::process::exit(2);
        }
    }

    // The default mode is the private NDJSON storage protocol. Administrative
    // commands are separate and require an interactive /dev/tty confirmation.
    let stdin = io::stdin();
    let mut input = stdin.lock();
    loop {
        let line = match read_bounded_line(&mut input, MAX_FRAME_BYTES) {
            Ok(Some(line)) => line,
            Ok(None) => break,
            Err(_) => {
                let _ = emit(&failure(
                    "invalid-frame".into(),
                    "INVALID_FRAME",
                    "request exceeds limit or is invalid UTF-8",
                ));
                break;
            }
        };
        let request: Request = match serde_json::from_str(&line) {
            Ok(request) => request,
            Err(_) => {
                let _ = emit(&failure(
                    "invalid-request".into(),
                    "INVALID_REQUEST",
                    "request envelope is invalid",
                ));
                continue;
            }
        };
        let request_id = request.request_id;
        if !valid_request_id(&request_id) {
            let _ = emit(&failure(
                "invalid-request-id".into(),
                "INVALID_REQUEST_ID",
                "request_id is invalid",
            ));
            continue;
        }
        if request.protocol_version != PROTOCOL_VERSION {
            let _ = emit(&failure(
                request_id,
                "UNSUPPORTED_PROTOCOL",
                "protocol version is not supported",
            ));
            continue;
        }
        let response = match execute(request.operation, &path) {
            Ok(data) => success(request_id, data),
            Err((code, message)) => failure(request_id, code, message),
        };
        let _ = emit(&response);
    }
}

#[cfg(test)]
mod protocol_tests {
    use super::*;

    #[cfg(unix)]
    #[test]
    fn database_file_is_created_with_private_permissions() {
        use std::os::unix::fs::PermissionsExt;
        let path = std::env::temp_dir().join(format!("alpha-db-private-{}", std::process::id()));
        let _ = std::fs::remove_file(&path);
        secure_database_file(&path).unwrap();
        assert_eq!(
            std::fs::metadata(&path).unwrap().permissions().mode() & 0o777,
            0o600
        );
        std::fs::remove_file(path).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn database_rejects_permissive_existing_file() {
        use std::os::unix::fs::PermissionsExt;
        let path = std::env::temp_dir().join(format!("alpha-db-permissive-{}", std::process::id()));
        let _ = std::fs::remove_file(&path);
        std::fs::write(&path, b"").unwrap();
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o644)).unwrap();
        assert!(secure_database_file(&path).is_err());
        std::fs::remove_file(path).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn database_rejects_symlink() {
        use std::os::unix::fs::symlink;
        let base = std::env::temp_dir();
        let target = base.join(format!("alpha-db-target-{}", std::process::id()));
        let path = base.join(format!("alpha-db-link-{}", std::process::id()));
        let _ = std::fs::remove_file(&target);
        let _ = std::fs::remove_file(&path);
        std::fs::write(&target, b"").unwrap();
        symlink(&target, &path).unwrap();
        assert!(secure_database_file(&path).is_err());
        std::fs::remove_file(path).unwrap();
        std::fs::remove_file(target).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn database_rejects_hard_link() {
        let base = std::env::temp_dir();
        let target = base.join(format!("alpha-db-hard-target-{}", std::process::id()));
        let path = base.join(format!("alpha-db-hard-link-{}", std::process::id()));
        let _ = std::fs::remove_file(&target);
        let _ = std::fs::remove_file(&path);
        std::fs::write(&target, b"").unwrap();
        std::fs::hard_link(&target, &path).unwrap();
        assert!(secure_database_file(&path).is_err());
        std::fs::remove_file(path).unwrap();
        std::fs::remove_file(target).unwrap();
    }

    #[test]
    fn legacy_claim_confirmation_is_bound_to_exact_project_id() {
        assert_eq!(
            confirmation_phrase("legacy-project-7"),
            "CLAIM LEGACY PROJECT legacy-project-7"
        );
        assert_ne!(
            confirmation_phrase("legacy-project-7"),
            confirmation_phrase("legacy-project-8")
        );
    }

    #[test]
    fn accepts_protocol_v1_envelope_and_preserves_request_id() {
        let request: Request = serde_json::from_str(
            r#"{"protocol_version":1,"request_id":"test-123","action":"search","query":"alpha","project_id":"p1","limit":8}"#
        ).unwrap();
        assert_eq!(request.protocol_version, 1);
        assert_eq!(request.request_id, "test-123");
        assert!(matches!(request.operation, Operation::Search { .. }));
    }

    #[test]
    fn rejects_missing_version_and_unknown_action() {
        assert!(serde_json::from_str::<Request>(
            r#"{"request_id":"x","action":"search","query":"alpha"}"#
        )
        .is_err());
        assert!(serde_json::from_str::<Request>(
            r#"{"protocol_version":1,"request_id":"x","action":"run_shell"}"#
        )
        .is_err());
    }

    #[test]
    fn validates_request_id_charset_and_length() {
        assert!(valid_request_id("alpha-01_test.v1"));
        assert!(!valid_request_id(""));
        assert!(!valid_request_id("bad id"));
        assert!(!valid_request_id(&"a".repeat(129)));
    }

    #[test]
    fn response_writer_rejects_oversized_serialization_before_emission() {
        let mut writer = LimitedBuffer {
            bytes: Vec::new(),
            limit: 8,
        };
        let result = serde_json::to_writer(&mut writer, &serde_json::json!({"payload":"too long"}));
        assert!(result.is_err());
        assert!(writer.bytes.len() <= 8);
    }

    #[test]
    fn response_limit_error_retains_original_request_id() {
        let response = failure(
            "correlation-42".into(),
            "RESPONSE_TOO_LARGE",
            "response exceeds limit",
        );
        assert_eq!(response.request_id, "correlation-42");
        assert_eq!(response.error.unwrap().code, "RESPONSE_TOO_LARGE");
    }
}
