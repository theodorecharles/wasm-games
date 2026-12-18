// Translate labels when a text field displays them. Keep the original
// ActionScript strings intact for button IDs, event names and save keys.
use crate::string::{WStr, WString};
use std::cell::RefCell;
type Resolver = Box<dyn Fn(&str) -> Option<String>>;
thread_local! {
    static TRANSLATE:RefCell<Option<Resolver>> = RefCell::new(None);
}
pub fn register(f: Resolver) {
    TRANSLATE.with(|slot| *slot.borrow_mut() = Some(f));
}
pub(crate) fn translate(input: &WStr, html: bool) -> Option<WString> {
    if !input.iter().any(|v| v == 64) {
        return None;
    }
    TRANSLATE.with(|slot| {
        let callback = slot.borrow();
        let get = callback.as_ref()?;
        let text = input.to_utf8_lossy();
        let mut rest = &*text;
        let mut value = String::new();
        let mut changed = false;
        while let Some(pos) = rest.find('@') {
            value.push_str(&rest[..pos]);
            rest = &rest[pos..];
            let n = 1 + rest[1..]
                .bytes()
                .take_while(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-'))
                .count();
            let key = &rest[..n];
            if (3..=160).contains(&n)
                && let Some(label) = get(key)
            {
                changed = true;
                if html {
                    value.push_str(
                        &label
                            .replace('&', "&amp;")
                            .replace('<', "&lt;")
                            .replace('>', "&gt;"),
                    );
                } else {
                    value.push_str(&label)
                }
            } else {
                value.push_str(key)
            }
            rest = &rest[n..];
        }
        if !changed {
            return None;
        }
        value.push_str(rest);
        Some(WString::from_utf8(&value))
    })
}
