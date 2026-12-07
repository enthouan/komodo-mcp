//! Exercise startup settings on real stdio and authenticated HTTP processes.
#[path = "support/http.rs"]
mod http;
mod support;

#[path = "support/peer.rs"]
mod peer;

use http::{DEADLINE, FIRST, SECOND};
use komodo_mcp::{capabilities::CapabilityPolicy, server::KomodoServer};
use peer::{Peer, TRANSPORTS, Transport};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    process::Stdio,
};
use support::{
    operations::{Core, Options, STACK},
    startup::{assert_configuration_error, assert_timestamp},
};
use tokio::{
    io::{AsyncReadExt, BufReader},
    process::Command,
    time::timeout,
};

const ENABLED: &str = "KOMODO_ENABLED_TOOLS";
const DISABLED: &str = "KOMODO_DISABLED_TOOLS";
const TRIAGE: [&str; 3] = ["get_stack", "list_stacks", "stack_diagnose"];
const A: &str = "list_servers";
const B: &str = "list_stacks";
const C: &str = "list_deployments";
const UNKNOWN: &str = "not_a_registered_fixture_tool";

impl Peer {
    async fn rejected_name(&self, core: &Core, name: &str, args: Value) -> Value {
        let before = core.requests().len();
        let error = match self {
            Self::Stdio(_, _) => {
                serde_json::to_value(self.call(name, args).await.unwrap_err()).unwrap()
            }
            Self::Http(process, session) => {
                let reply = process.http.call(FIRST, session, name, args).await;
                assert!(reply.get("result").is_none());
                reply
                    .get("error")
                    .expect("top-level JSON-RPC error")
                    .clone()
            }
        };
        assert_eq!(
            core.requests().len(),
            before,
            "{name} must be rejected before Core"
        );
        assert_eq!(error, json!({"code":-32602,"message":"Tool not found"}));
        error
    }

    async fn assert_excluded(&self, core: &Core, name: &str, args: Value) {
        let excluded = self.rejected_name(core, name, args).await;
        let unknown = self.rejected_name(core, UNKNOWN, json!({})).await;
        assert_eq!(excluded, unknown);
    }
}

fn startup_command(transport: Transport, address: &str, settings: &[(&str, &str)]) -> Command {
    let mut command = support::binary(address, settings);
    match transport {
        Transport::Stdio => command.env("KOMODO_TRANSPORT", "stdio"),
        Transport::Http => command
            .env("KOMODO_TRANSPORT", "http")
            .env("KOMODO_HTTP_BIND", "127.0.0.1:0")
            .env("KOMODO_HTTP_TOKENS", FIRST),
    };
    command
}

#[tokio::test]
async fn startup_catalog_matches_every_selection_on_both_transports() {
    let core = Core::start(Options::default()).await;
    let defaults: BTreeSet<_> = KomodoServer::built_in_tools()
        .into_iter()
        .filter(|(_, grant)| grant.is_some_and(|grant| CapabilityPolicy::default().allows(grant)))
        .map(|(tool, _)| tool.name.into_owned())
        .collect();
    for name in [A, B, C] {
        assert!(defaults.contains(name));
    }
    let mut without_b = defaults.clone();
    without_b.remove(B);
    let rows = [
        ([].as_slice(), defaults),
        (
            [(ENABLED, "list_servers,list_stacks")].as_slice(),
            BTreeSet::from([A.to_owned(), B.to_owned()]),
        ),
        ([(DISABLED, B)].as_slice(), without_b),
        (
            [(ENABLED, "list_servers,list_stacks"), (DISABLED, B)].as_slice(),
            BTreeSet::from([A.to_owned()]),
        ),
        ([(ENABLED, A), (DISABLED, A)].as_slice(), BTreeSet::new()),
    ];

    for transport in TRANSPORTS {
        for (settings, expected) in &rows {
            let mut command = support::binary(&core.address, settings);
            if settings.is_empty() {
                command.env_remove("RUST_LOG");
            }
            // The helper waits for the stderr record with no MCP request sent.
            let peer = transport.connect_command(command).await;
            let (ready, info, name) = match &peer {
                Peer::Stdio(process, session) => (
                    &process.readiness,
                    serde_json::to_value(&session.peer_info().unwrap().server_info).unwrap(),
                    "stdio",
                ),
                Peer::Http(process, session) => {
                    let (other_session, init) = process.http.initialize_session(SECOND, None).await;
                    assert_ne!(&other_session, session);
                    (&process.readiness, init["serverInfo"].clone(), "http")
                }
            };
            let catalog = peer.catalog().await;
            assert_eq!(
                &catalog.keys().cloned().collect::<BTreeSet<_>>(),
                expected,
                "{transport:?} {settings:?}"
            );
            assert_timestamp(ready);
            // The BTreeMap orders the full discovery result. Compare the emitted array as-is.
            assert_eq!(
                *ready,
                json!({
                    "timestamp": ready["timestamp"],
                    "level": if catalog.is_empty() { "warn" } else { "info" },
                    "event": "server_ready",
                    "server": info["name"],
                    "version": info["version"],
                    "transport": name,
                    "tool_count": catalog.len(),
                    "tools": catalog.keys().collect::<Vec<_>>(),
                }),
                "{transport:?} {settings:?}"
            );

            if expected.contains(B) {
                assert_eq!(peer.data(B, json!({})).await["items"][0]["id"], STACK);
                peer.rejected_name(&core, UNKNOWN, json!({})).await;
            } else {
                peer.assert_excluded(&core, B, json!({})).await;
            }
            let ready = ready.clone();
            let stderr = peer.finish().await;
            http::assert_redacted(&stderr);
            assert!(stderr.contains("connected to Komodo Core"));
            assert_eq!(
                support::ready_events(&stderr).collect::<Vec<_>>(),
                [ready],
                "one readiness record per process for {transport:?} {settings:?}"
            );
        }
    }
    core.assert_credentials();
}

#[tokio::test]
async fn readiness_remains_visible_with_tracing_off_on_both_transports() {
    let core = Core::start(Options::default()).await;
    for transport in TRANSPORTS {
        let mut child = startup_command(transport, &core.address, &[(ENABLED, B), (DISABLED, B)])
            .env("RUST_LOG", "off")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        let mut reader = BufReader::new(child.stderr.take().unwrap());
        // Wait for readiness without using the HTTP address from ordinary tracing.
        let mut stderr = timeout(
            DEADLINE,
            support::read_startup_diagnostics(&mut reader, |line| {
                support::ready_events(line).next().is_some()
            }),
        )
        .await
        .unwrap();
        child.start_kill().unwrap();
        let output = timeout(DEADLINE, child.wait_with_output())
            .await
            .unwrap()
            .unwrap();
        assert!(output.stdout.is_empty());
        timeout(DEADLINE, reader.read_to_string(&mut stderr))
            .await
            .unwrap()
            .unwrap();
        http::assert_redacted(&stderr);
        assert_eq!(
            stderr.lines().count(),
            1,
            "tracing must be silent: {stderr}"
        );
        let ready = support::ready_events(&stderr).next().unwrap();
        assert_timestamp(&ready);
        assert_eq!(ready["level"], "warn");
        assert_eq!(ready["tool_count"], 0);
        assert_eq!(ready["tools"], json!([]));
    }
    core.assert_credentials();
}

#[tokio::test]
async fn triage_exposes_exactly_three_unchanged_schemas_and_diagnoses_the_fixture() {
    let core = Core::start(Options::default()).await;
    let mut first_catalog = None;
    for transport in TRANSPORTS {
        let default = transport.connect(&core.address, &[]).await;
        let all = default.catalog().await;
        default.finish().await;
        let expected: BTreeMap<_, _> = TRIAGE
            .into_iter()
            .map(|name| (name.to_owned(), all[name].clone()))
            .collect();
        let triage = transport
            .connect(
                &core.address,
                &[(ENABLED, " list_stacks, get_stack , stack_diagnose ")],
            )
            .await;
        let catalog = triage.catalog().await;
        assert_eq!(
            catalog, expected,
            "the same three schemas must be discoverable"
        );
        if let Some(first) = &first_catalog {
            assert_eq!(&catalog, first, "transports must expose the same schemas");
        }
        first_catalog = Some(catalog);
        let stacks = triage.data("list_stacks", json!({})).await;
        assert_eq!(stacks["items"][0]["id"], STACK);
        assert_eq!(
            triage.data("get_stack", json!({"id":STACK})).await["id"],
            STACK
        );
        assert_eq!(
            triage.data("stack_diagnose", json!({"id":STACK})).await["outcome"],
            "unhealthy"
        );
        triage
            .assert_excluded(&core, "list_deployments", json!({}))
            .await;
        triage.finish().await;
    }
    core.assert_credentials();
}

#[tokio::test]
async fn disabling_one_tool_preserves_every_other_schema_and_its_core_permissions() {
    let core = Core::start(Options {
        history_status: Some(403),
        ..Options::default()
    })
    .await;
    for transport in TRANSPORTS {
        let default = transport.connect(&core.address, &[]).await;
        let mut expected = default.catalog().await;
        default.finish().await;
        assert!(expected.remove("get_image_history").is_some());
        let selected = transport
            .connect(&core.address, &[(DISABLED, " get_image_history ")])
            .await;
        assert_eq!(selected.catalog().await, expected);
        selected
            .assert_excluded(
                &core,
                "get_image_history",
                json!({
                    "target":{"id":"000000000000000000000001"},
                    "object":{"id":format!("sha256:{}", "a".repeat(64))}
                }),
            )
            .await;
        let before = core.requests().len();
        let denied = selected.call("list_updates", json!({})).await.unwrap();
        assert_eq!(denied.is_error, Some(true));
        assert_eq!(
            denied.structured_content.unwrap()["kind"],
            "permission_denied"
        );
        let requests = core.requests();
        assert_eq!(requests.len(), before + 1);
        assert_eq!(requests.last().unwrap().operation, "ListUpdates");
        selected.finish().await;
    }
    core.assert_credentials();
}

#[tokio::test]
async fn disabled_overlap_wins_and_allowlisting_cannot_enable_the_terminal_capability() {
    let core = Core::start(Options::default()).await;
    for transport in TRANSPORTS {
        let selected = transport
            .connect(
                &core.address,
                &[
                    (ENABLED, "list_stacks,get_stack,execute_terminal"),
                    (DISABLED, "get_stack"),
                ],
            )
            .await;
        assert_eq!(
            selected.catalog().await.into_keys().collect::<Vec<_>>(),
            ["list_stacks"]
        );
        selected
            .assert_excluded(&core, "get_stack", json!({"id":STACK}))
            .await;
        selected
            .assert_excluded(&core, "execute_terminal", json!({}))
            .await;
        selected.finish().await;
        let empty = transport
            .connect(
                &core.address,
                &[(ENABLED, "list_stacks"), (DISABLED, "list_stacks")],
            )
            .await;
        assert!(empty.catalog().await.is_empty());
        empty.assert_excluded(&core, "list_stacks", json!({})).await;
        empty.finish().await;
    }
    core.assert_credentials();
}

#[tokio::test]
async fn malformed_selections_fail_startup_before_any_core_connection() {
    let core = Core::start(Options::default()).await;
    let unknown = format!(
        "list_stacks,fake_selection_tool \"{}\"\n{} {FIRST}",
        support::KEY,
        support::SECRET
    );
    for transport in TRANSPORTS {
        for key in [ENABLED, DISABLED] {
            for (value, entry, reason) in [
                ("", 1, "blank"),
                ("list_stacks,   ", 2, "blank"),
                (unknown.as_str(), 2, "unknown"),
            ] {
                let command = startup_command(transport, &core.address, &[(key, value)]);
                let stderr = support::failed_startup(command).await;
                assert_configuration_error(&stderr, key, reason, Some(entry));
                http::assert_redacted(&stderr);
                assert!(!stderr.contains(&core.address));
                for rejected in ["list_stacks", "fake_selection_tool"] {
                    assert!(!stderr.contains(rejected));
                }
                assert!(
                    core.requests().is_empty(),
                    "invalid configuration must fail before Core"
                );
            }
        }
    }
}

#[tokio::test]
async fn http_bind_failure_never_reports_readiness() {
    let core = Core::start(Options::default()).await;
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let bind = listener.local_addr().unwrap().to_string();
    let mut command = support::binary(
        &core.address,
        &[
            ("KOMODO_TRANSPORT", "http"),
            ("KOMODO_HTTP_BIND", &bind),
            ("KOMODO_HTTP_TOKENS", FIRST),
        ],
    );
    let output = timeout(DEADLINE, command.output()).await.unwrap().unwrap();
    assert!(!output.status.success());
    assert!(output.stdout.is_empty());
    let stderr = String::from_utf8(output.stderr).unwrap();
    assert!(stderr.contains("failed to bind the configured HTTP listener"));
    assert!(support::ready_events(&stderr).next().is_none());
    http::assert_redacted(&stderr);
    assert_eq!(core.requests().len(), 1);
    assert_eq!(core.requests()[0].operation, "GetVersion");
}
