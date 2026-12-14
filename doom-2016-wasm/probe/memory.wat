(module
  (memory (export "memory") i64 1 98306)
  (func (export "write") (param $p i64) (param $x i32)
    (i32.store align=1 (local.get $p) (local.get $x)))
  (func (export "read") (param $p i64) (result i32)
    (i32.load align=1 (local.get $p))))
