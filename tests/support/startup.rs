use serde_json::{Value, json};

pub fn assert_timestamp(record: &Value) {
    let time = chrono::DateTime::parse_from_rfc3339(record["timestamp"].as_str().unwrap()).unwrap();
    assert_eq!(time.offset().local_minus_utc(), 0);
}

pub fn assert_configuration_error(
    stderr: &str,
    setting: &str,
    reason: &str,
    position: Option<usize>,
) {
    assert!(stderr.ends_with('\n'), "incomplete diagnostic line");
    assert_eq!(
        stderr.lines().count(),
        1,
        "expected one stderr line: {stderr}"
    );
    let record: Value = serde_json::from_str(stderr).unwrap();
    assert_timestamp(&record);

    let mut issue = json!({"setting": setting, "reason": reason});
    if let Some(position) = position {
        issue["position"] = json!(position);
    }
    if let Some(message) = record["issues"][0].get("message") {
        assert!(message.as_str().is_some_and(|message| !message.is_empty()));
        issue["message"] = message.clone();
    }
    assert_eq!(
        record,
        json!({
            "timestamp": record["timestamp"],
            "level": "error",
            "event": "configuration_error",
            "issues": [issue],
        })
    );
}
