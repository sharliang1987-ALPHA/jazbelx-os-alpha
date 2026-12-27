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


/// Linux namespace kinds exposed through /proc/<pid>/ns symlink targets.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum NamespaceKind {
    User,
    Mount,
    Pid,
    Ipc,
    Uts,
    Network,
}

impl NamespaceKind {
    pub fn proc_name(self) -> &'static str {
        match self {
            Self::User => "user",
            Self::Mount => "mnt",
            Self::Pid => "pid",
            Self::Ipc => "ipc",
            Self::Uts => "uts",
            Self::Network => "net",
        }
    }
}

/// Parsed kernel namespace identity. The inode is meaningful only together
/// with its namespace kind.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct NamespaceIdentity {
    pub kind: NamespaceKind,
    pub inode: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum NamespaceIdentityError {
    InvalidSyntax,
    WrongKind,
    InvalidInode,
    ZeroInode,
}

/// Parse an exact /proc namespace link target such as `user:[4026531837]`.
pub fn parse_namespace_identity(
    target: &str,
    expected_kind: NamespaceKind,
) -> Result<NamespaceIdentity, NamespaceIdentityError> {
    let (kind, remainder) = target
        .split_once(":[")
        .ok_or(NamespaceIdentityError::InvalidSyntax)?;
    if remainder.len() < 2 || !remainder.ends_with(']') || remainder[..remainder.len() - 1].contains(']') {
        return Err(NamespaceIdentityError::InvalidSyntax);
    }
    let actual_kind = match kind {
        "user" => NamespaceKind::User,
        "mnt" => NamespaceKind::Mount,
        "pid" => NamespaceKind::Pid,
        "ipc" => NamespaceKind::Ipc,
        "uts" => NamespaceKind::Uts,
        "net" => NamespaceKind::Network,
        _ => return Err(NamespaceIdentityError::WrongKind),
    };
    if actual_kind != expected_kind {
        return Err(NamespaceIdentityError::WrongKind);
    }
    let digits = &remainder[..remainder.len() - 1];
    if digits.is_empty() || !digits.bytes().all(|byte| byte.is_ascii_digit()) {
        return Err(NamespaceIdentityError::InvalidInode);
    }
    let inode = digits.parse::<u64>().map_err(|_| NamespaceIdentityError::InvalidInode)?;
    if inode == 0 {
        return Err(NamespaceIdentityError::ZeroInode);
    }
    Ok(NamespaceIdentity { kind: actual_kind, inode })
}

/// Return true only for two valid identities of the requested kind with
/// distinct kernel inode numbers.
pub fn namespaces_are_distinct(
    left: NamespaceIdentity,
    right: NamespaceIdentity,
    expected_kind: NamespaceKind,
) -> bool {
    left.kind == expected_kind
        && right.kind == expected_kind
        && left.inode != 0
        && right.inode != 0
        && left.inode != right.inode
}


#[cfg(test)]
mod namespace_tests {
    use super::*;

    #[test]
    fn parses_all_supported_proc_namespace_names() {
        for (target, kind) in [
            ("user:[1]", NamespaceKind::User),
            ("mnt:[2]", NamespaceKind::Mount),
            ("pid:[3]", NamespaceKind::Pid),
            ("ipc:[4]", NamespaceKind::Ipc),
            ("uts:[5]", NamespaceKind::Uts),
            ("net:[6]", NamespaceKind::Network),
        ] {
            assert_eq!(
                parse_namespace_identity(target, kind),
                Ok(NamespaceIdentity { kind, inode: kind.proc_name().len() as u64 })
                    .map(|_| NamespaceIdentity {
                        kind,
                        inode: target.split_once(":[")
                            .unwrap().1.trim_end_matches(']').parse().unwrap(),
                    })
            );
        }
    }

    #[test]
    fn rejects_malformed_wrong_kind_zero_and_overflow_values() {
        assert_eq!(
            parse_namespace_identity("user:1", NamespaceKind::User),
            Err(NamespaceIdentityError::InvalidSyntax)
        );
        assert_eq!(
            parse_namespace_identity("pid:[42]", NamespaceKind::User),
            Err(NamespaceIdentityError::WrongKind)
        );
        assert_eq!(
            parse_namespace_identity("user:[0]", NamespaceKind::User),
            Err(NamespaceIdentityError::ZeroInode)
        );
        assert_eq!(
            parse_namespace_identity("user:[18446744073709551616]", NamespaceKind::User),
            Err(NamespaceIdentityError::InvalidInode)
        );
        assert_eq!(
            parse_namespace_identity("user:[12]junk", NamespaceKind::User),
            Err(NamespaceIdentityError::InvalidSyntax)
        );
        assert_eq!(
            parse_namespace_identity("user:[12]]", NamespaceKind::User),
            Err(NamespaceIdentityError::InvalidSyntax)
        );
    }

    #[test]
    fn distinct_comparison_requires_matching_kinds_and_different_inodes() {
        let user_a = NamespaceIdentity { kind: NamespaceKind::User, inode: 10 };
        let user_b = NamespaceIdentity { kind: NamespaceKind::User, inode: 11 };
        let mount = NamespaceIdentity { kind: NamespaceKind::Mount, inode: 12 };
        assert!(namespaces_are_distinct(user_a, user_b, NamespaceKind::User));
        assert!(!namespaces_are_distinct(user_a, user_a, NamespaceKind::User));
        assert!(!namespaces_are_distinct(user_a, mount, NamespaceKind::User));
        assert!(!namespaces_are_distinct(user_a, user_b, NamespaceKind::Mount));
    }
}
