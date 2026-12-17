//! Strict parsing of the process identity fields exposed by /proc/<pid>/status.
//! Parsing only: this module performs no syscalls and grants no permissions.

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ProcessIdentity {
    pub real_uid: u32,
    pub effective_uid: u32,
    pub real_gid: u32,
    pub effective_gid: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum IdentityParseError {
    MissingUid,
    MissingGid,
    DuplicateUid,
    DuplicateGid,
    InvalidUid,
    InvalidGid,
}

fn parse_id_line(status: &str, key: &str) -> Result<(u32, u32), IdentityParseError> {
    let mut found = None;
    for line in status.lines() {
        let Some((label, values)) = line.split_once(':') else { continue };
        if label != key { continue; }
        if found.is_some() {
            return Err(if key == "Uid" {
                IdentityParseError::DuplicateUid
            } else {
                IdentityParseError::DuplicateGid
            });
        }
        let fields: Vec<&str> = values.split_whitespace().collect();
        if fields.len() != 4 {
            return Err(if key == "Uid" {
                IdentityParseError::InvalidUid
            } else {
                IdentityParseError::InvalidGid
            });
        }
        let real = fields[0].parse::<u32>().map_err(|_| {
            if key == "Uid" { IdentityParseError::InvalidUid } else { IdentityParseError::InvalidGid }
        })?;
        let effective = fields[1].parse::<u32>().map_err(|_| {
            if key == "Uid" { IdentityParseError::InvalidUid } else { IdentityParseError::InvalidGid }
        })?;
        found = Some((real, effective));
    }
    found.ok_or(if key == "Uid" {
        IdentityParseError::MissingUid
    } else {
        IdentityParseError::MissingGid
    })
}

/// Parse real and effective UID/GID values from a Linux proc status document.
pub fn parse_process_identity(status: &str) -> Result<ProcessIdentity, IdentityParseError> {
    let (real_uid, effective_uid) = parse_id_line(status, "Uid")?;
    let (real_gid, effective_gid) = parse_id_line(status, "Gid")?;
    Ok(ProcessIdentity { real_uid, effective_uid, real_gid, effective_gid })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_real_and_effective_ids() {
        let status = "Name:\talpha\nUid:\t1000\t1001\t1000\t1001\nGid:\t2000\t2001\t2000\t2001\n";
        assert_eq!(
            parse_process_identity(status),
            Ok(ProcessIdentity { real_uid: 1000, effective_uid: 1001, real_gid: 2000, effective_gid: 2001 })
        );
    }

    #[test]
    fn rejects_missing_or_malformed_fields() {
        assert_eq!(parse_process_identity("Gid: 1 1 1 1\n"), Err(IdentityParseError::MissingUid));
        assert_eq!(parse_process_identity("Uid: 1 1 1 1\n"), Err(IdentityParseError::MissingGid));
        assert_eq!(parse_process_identity("Uid: 1 x 1 1\nGid: 2 2 2 2\n"), Err(IdentityParseError::InvalidUid));
        assert_eq!(parse_process_identity("Uid: 1 1 1 1\nGid: 2 2\n"), Err(IdentityParseError::InvalidGid));
    }

    #[test]
    fn rejects_duplicate_identity_fields() {
        let status = "Uid: 1 1 1 1\nUid: 2 2 2 2\nGid: 3 3 3 3\n";
        assert_eq!(parse_process_identity(status), Err(IdentityParseError::DuplicateUid));
        let status = "Uid: 1 1 1 1\nGid: 3 3 3 3\nGid: 4 4 4 4\n";
        assert_eq!(parse_process_identity(status), Err(IdentityParseError::DuplicateGid));
    }
}
