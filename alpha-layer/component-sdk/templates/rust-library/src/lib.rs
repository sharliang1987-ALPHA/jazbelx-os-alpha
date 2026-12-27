//! Minimal ALPHA native component template.
//!
//! This library has no host access, network access, process spawning, or
//! privileged operations. Consumers must integrate it explicitly.

/// Stable API version implemented by this component.
pub const ALPHA_COMPONENT_API_VERSION: u32 = 1;

/// Example pure function; replace with a narrowly scoped component API.
pub fn component_name() -> &'static str {
    "alpha-example-component"
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exposes_expected_api_version() {
        assert_eq!(ALPHA_COMPONENT_API_VERSION, 1);
    }
}
