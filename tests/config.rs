#[path = "support/http.rs"]
mod http;
mod support;

use komodo_mcp::{config::Config, error::ErrorKind};
use support::{
    operations::{Core, Options},
    startup::assert_configuration_error,
};

const HTTP_SETTINGS: &[(&str, &str)] = &[
    ("KOMODO_TRANSPORT", "http"),
    ("KOMODO_HTTP_BIND", "127.0.0.1:0"),
    ("KOMODO_HTTP_TOKENS", http::FIRST),
];

#[tokio::test]
async fn http_startup_rejects_absent_or_reused_credentials_before_the_core_probe() {
    const CORE_SECRET: &str = "synthetic-core-secret-000000000000001";
    const CORE_KEY: &str = "synthetic-core-key-000000000000000001";
    let core = Core::start(Options::default()).await;
    for (tokens, reason) in [
        (None, "missing"),
        (Some(CORE_KEY), "invalid"),
        (Some(CORE_SECRET), "invalid"),
    ] {
        let mut command = support::binary(&core.address, HTTP_SETTINGS);
        command
            .env("KOMODO_API_KEY", CORE_KEY)
            .env("KOMODO_API_SECRET", CORE_SECRET);
        if let Some(tokens) = tokens {
            command.env("KOMODO_HTTP_TOKENS", tokens);
        } else {
            command.env_remove("KOMODO_HTTP_TOKENS");
        }
        let stderr = support::failed_startup(command).await;
        assert_configuration_error(&stderr, "KOMODO_HTTP_TOKENS", reason, None);
        http::assert_redacted(&stderr);
        assert!(!stderr.contains(CORE_SECRET) && !stderr.contains(CORE_KEY));
        assert!(!stderr.contains(&core.address));
        assert!(core.requests().is_empty());
    }
}

#[tokio::test]
async fn whole_setting_errors_fail_before_core_on_both_transports() {
    const BAD_TRANSPORT: &str = "unsupported-fixture-transport";
    const BAD_GRANT: &str = "unsupported-fixture-grant";
    let core = Core::start(Options::default()).await;
    for settings in [&[("KOMODO_TRANSPORT", "stdio")][..], HTTP_SETTINGS] {
        for (setting, value, reason) in [
            ("KOMODO_API_SECRET", None, "missing"),
            ("KOMODO_API_SECRET", Some(""), "invalid"),
            ("KOMODO_TRANSPORT", Some(BAD_TRANSPORT), "invalid"),
            ("KOMODO_ALLOW_OPERATE", Some(BAD_GRANT), "invalid"),
        ] {
            let mut command = support::binary(&core.address, settings);
            command.env("RUST_LOG", "off");
            if let Some(value) = value {
                command.env(setting, value);
            } else {
                command.env_remove(setting);
            }
            let stderr = support::failed_startup(command).await;
            assert_configuration_error(&stderr, setting, reason, None);
            http::assert_redacted(&stderr);
            for rejected in [&core.address, BAD_TRANSPORT, BAD_GRANT] {
                assert!(!stderr.contains(rejected));
            }
            assert!(
                core.requests().is_empty(),
                "{setting} must fail before Core"
            );
        }
    }
}

#[tokio::test]
async fn http_startup_distinguishes_invalid_settings_and_list_entries() {
    const REJECTED: &str = "invalid-fixture-entry";
    let core = Core::start(Options::default()).await;
    let tokens = format!("{}, {REJECTED}", http::FIRST);
    let origins = format!("{}, {REJECTED}", http::ORIGIN);
    for (setting, value, position) in [
        ("KOMODO_HTTP_BIND", REJECTED, None),
        ("KOMODO_HTTP_TOKENS", tokens.as_str(), Some(2)),
        ("KOMODO_HTTP_ALLOWED_ORIGINS", origins.as_str(), Some(2)),
    ] {
        let mut command = support::binary(&core.address, HTTP_SETTINGS);
        command.env(setting, value);
        let stderr = support::failed_startup(command).await;
        assert_configuration_error(&stderr, setting, "invalid", position);
        http::assert_redacted(&stderr);
        for private in [&core.address, http::ORIGIN, REJECTED] {
            assert!(!stderr.contains(private));
        }
        assert!(
            core.requests().is_empty(),
            "{setting} must fail before Core"
        );
    }
}

#[test]
fn capability_configuration_is_independent_strict_and_read_only_by_default() {
    use komodo_mcp::capabilities::{Capability, CapabilityPolicy};

    assert_eq!(
        CapabilityPolicy::parse(None, None).unwrap(),
        CapabilityPolicy::default()
    );
    assert_eq!(
        Config::parse("http://localhost", "key", "secret")
            .unwrap()
            .capabilities(),
        CapabilityPolicy::default()
    );
    for operate in [false, true] {
        for edit in [false, true] {
            let policy = CapabilityPolicy::parse(
                Some(if operate { "true" } else { "false" }),
                Some(if edit { "true" } else { "false" }),
            )
            .unwrap();
            assert!(policy.allows(Capability::Read));
            assert_eq!(policy.allows(Capability::Operate), operate);
            assert_eq!(policy.allows(Capability::ConfigurationEdit), edit);
        }
    }
    for value in [
        "",
        "TRUE",
        "1",
        "yes",
        " true",
        "false ",
        "secret-configuration-marker",
    ] {
        for (operate, edit, field) in [
            (Some(value), None, "KOMODO_ALLOW_OPERATE"),
            (None, Some(value), "KOMODO_ALLOW_CONFIGURATION_EDIT"),
        ] {
            let error = CapabilityPolicy::parse(operate, edit).unwrap_err();
            assert_eq!(error.kind, ErrorKind::Configuration);
            assert_eq!(error.field, Some(field));
            assert!(!format!("{error:?}").contains("secret-configuration-marker"));
        }
    }
}

#[test]
fn addresses_and_credentials_are_validated_without_values_in_errors() {
    for address in [
        "",
        "relative",
        "http:core.test",
        "http:///core.test",
        " https://core.test",
        "https://core.test\n",
        "https://core.test\\@other.test",
        "ftp://core.test",
        "https://key:secret@core.test",
        "https://@core.test",
        "https://core.test?query",
        "https://core.test#fragment",
    ] {
        let error = Config::parse(address, "synthetic-key", "synthetic-secret").unwrap_err();
        assert_eq!(error.kind, ErrorKind::Configuration);
        assert_eq!(error.field, Some("KOMODO_ADDRESS"));
        assert!(!format!("{error:#?}").contains("synthetic"));
    }
    for (key, secret, field) in [
        ("", "synthetic-secret", "KOMODO_API_KEY"),
        ("   ", "secret", "KOMODO_API_KEY"),
        ("synthetic-key", "", "KOMODO_API_SECRET"),
        ("bad\r\nkey", "secret", "KOMODO_API_KEY"),
        ("key", "bad\0secret", "KOMODO_API_SECRET"),
    ] {
        let error = Config::parse("http://localhost:9120/prefix/", key, secret).unwrap_err();
        assert_eq!(error.field, Some(field));
        assert!(!format!("{error:#}").contains("synthetic"));
    }
    for address in [
        "http://localhost:9120/prefix/",
        "https://core.test",
        "https://core.test/komodo",
    ] {
        let config = Config::parse(address, "synthetic-key", "synthetic-secret").unwrap();
        let debug = format!("{config:?}");
        assert!(!debug.contains("synthetic"));
        assert!(!debug.contains(address));
    }
}
