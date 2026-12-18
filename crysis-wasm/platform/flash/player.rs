// Compiled inside Ruffle's player module. Scaleform's Invoke calls timeline
// methods directly, including methods that are not ExternalInterface callbacks.
// Only exchange scalar values. Serializing a MovieClip can follow cyclic graphs.
impl Player {
    pub fn ce_avm1(
        &mut self,
        action: u8,
        path: &str,
        args: Vec<ExternalValue>,
    ) -> Option<ExternalValue> {
        use crate::string::AvmString;
        self.update(|context| {
            let root = context.stage.root_clip()?;
            let mut owner = root.object1()?;
            let mut act = Activation::from_nothing(
                context,
                ActivationIdentifier::root("[CryEngine UI]"),
                root,
            );
            let mut parts = path.trim_start_matches("_root.").split('.');
            let name = parts.next_back()?;
            for part in parts {
                let field = AvmString::new_utf8(act.gc(), part);
                owner = owner
                    .get(field, &mut act)
                    .ok()?
                    .as_object_resolving_clip(&mut act)?;
            }
            let key = AvmString::new_utf8(act.gc(), name);
            let value = match action {
                0 => {
                    let method = owner.get(key, &mut act).ok()?.as_object_ignoring_clip()?;
                    let values: Vec<_> = args.into_iter().map(|a| a.into_avm1(&mut act)).collect();
                    method
                        .call(key, &mut act, Value::Object(owner), &values)
                        .ok()?
                }
                1 => {
                    let value = args.into_iter().next()?.into_avm1(&mut act);
                    owner.set(key, value, &mut act).ok()?;
                    Value::Bool(true)
                }
                2 => owner.get(key, &mut act).ok()?,
                3 => Value::Bool(!matches!(owner.get(key, &mut act).ok()?, Value::Undefined)),
                4 => {
                    let mut input = args.into_iter();
                    let ExternalValue::Number(start) = input.next()? else {
                        return None;
                    };
                    let target = owner.get(key, &mut act).ok()?.as_object_ignoring_clip()?;
                    for (i, value) in input.enumerate() {
                        let v = value.into_avm1(&mut act);
                        target
                            .set_element(&mut act, start as i32 + i as i32, v)
                            .ok()?;
                    }
                    Value::Bool(true)
                }
                _ => return None,
            };
            match value {
                Value::Object(_) | Value::MovieClip(_) => Some(ExternalValue::Null),
                v => ExternalValue::from_avm1(&mut act, v).ok(),
            }
        })
    }
}
