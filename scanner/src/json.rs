//! The scanner's JSON output in Agatha's canonical form (spec/SPEC.md,
//! "Canonical form": RFC 8785 restricted to integers, without null): object
//! keys sorted by their UTF-16 code units, no whitespace, strings escaped as
//! ECMAScript does. The same value always gives the same bytes, whatever the
//! features of serde_json (whose maps keep insertion order with
//! `preserve_order`).

use serde_json::Value;

use crate::{Error, Result};

/// The canonical text of `value`. Errors on null and non-integer numbers,
/// which the canonical form does not have.
pub fn canonical(value: &Value) -> Result<String> {
    let mut out = String::new();
    write(value, &mut out)?;
    Ok(out)
}

/// The canonical text followed by a newline: what the commands print.
pub fn line(value: &Value) -> Result<String> {
    let mut out = canonical(value)?;
    out.push('\n');
    Ok(out)
}

fn write(value: &Value, out: &mut String) -> Result<()> {
    match value {
        Value::Null => return Err(Error::new("null has no canonical form; omit the field")),
        Value::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        Value::Number(n) => match (n.as_i64(), n.as_u64()) {
            (Some(i), _) => out.push_str(&i.to_string()),
            (None, Some(u)) => out.push_str(&u.to_string()),
            _ => return Err(Error::new("only integers have a canonical form")),
        },
        Value::String(s) => string(s, out),
        Value::Array(items) => {
            out.push('[');
            for (i, item) in items.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                write(item, out)?;
            }
            out.push(']');
        }
        Value::Object(map) => {
            let mut entries: Vec<(&String, &Value)> = map.iter().collect();
            entries.sort_by_cached_key(|(key, _)| key.encode_utf16().collect::<Vec<u16>>());
            out.push('{');
            for (i, (key, item)) in entries.into_iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                string(key, out);
                out.push(':');
                write(item, out)?;
            }
            out.push('}');
        }
    }
    Ok(())
}

fn string(s: &str, out: &mut String) {
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\u{8}' => out.push_str("\\b"),
            '\u{c}' => out.push_str("\\f"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn keys_are_sorted_and_there_is_no_whitespace() {
        let value = json!({"b": [1, {"z": true, "a": false}], "a": "x", "A": -3});
        assert_eq!(
            canonical(&value).unwrap(),
            r#"{"A":-3,"a":"x","b":[1,{"a":false,"z":true}]}"#
        );
    }

    #[test]
    fn keys_sort_by_utf16_code_units() {
        // U+1F600 sorts after U+FF61 in UTF-8 but before it in UTF-16
        // (0xD83D < 0xFF61): RFC 8785 uses UTF-16.
        let value = json!({"\u{FF61}": 2, "\u{1F600}": 1});
        assert_eq!(
            canonical(&value).unwrap(),
            "{\"\u{1F600}\":1,\"\u{FF61}\":2}"
        );
    }

    #[test]
    fn strings_are_escaped_as_ecmascript_does() {
        let value = json!("a\"b\\c\n\t\u{1}\u{1f}é\u{2028}");
        assert_eq!(
            canonical(&value).unwrap(),
            "\"a\\\"b\\\\c\\n\\t\\u0001\\u001fé\u{2028}\""
        );
    }

    #[test]
    fn null_and_fractions_are_refused() {
        assert!(canonical(&json!({"a": null})).is_err());
        assert!(canonical(&json!([1.5])).is_err());
    }

    #[test]
    fn a_line_ends_with_a_newline() {
        assert_eq!(line(&json!([])).unwrap(), "[]\n");
    }
}
