<!-- SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors -->
<!-- SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later -->
# Release notes

## 1.1.1

### Changes that can stop a program compiling

- A unit group's `storage` must be `Float` or `Int`. `storage float64` is now
  an error: write `storage Float`. `storage int64` and `storage int32` are
  errors too: write `storage Int`.
- A plain number written into a slot with a unit is now an error. State the
  unit: `d: 5.0::meter`, not `d: 5.0`.
- The zone given to `.local()` or `.date()` must be a `String` or a
  `String?`: a number, or the literal `null`, is now an error. A `String?`
  zone that is `null` when the rule runs raises a `TypeError`, and the rule
  does not fire.
- The `distance` functions now refuse an operand that is not a number, such
  as a `String`.
- In a test, a fact under `initial`, `inputs` or `responses` must now give
  every slot that is not nullable, `ts` aside. A reply may still leave out
  `corr`.
- `never` before a `wm` head in a test, such as `never wm has Reading`, is now
  an error. Write `wm count Reading == 0`.
- A slot marked both `key` and `mutable`, or with the same marker twice, is
  now an error. In 1.1.0 the last marker won, so a slot marked `key` could
  silently drop out of the fact's identity.
- A `capacity` above 4294967295, on a series or on a `String` slot, is now an
  error, and so is a `sample` size above it. In 1.1.0 such a capacity was
  silently ignored.
- In one `series` block, every `sample` line must use the same size, and one
  aggregation can no longer be declared on both an `all_time` line and a
  `sample` line. In 1.1.0 every `sample` line took the first line's size.
- A `sliding` or `tumbling` window that is not a duration, such as
  `sliding 5`, is now an error, even on a line no rule reads.
- A `series` with no `by:` is now an error on every schema that is not
  `logical`, not only on a `ttl` schema. A slot named `entity_id` no longer
  groups a series by itself.
- Series aggregations no longer accept a `Json`, `Bytes`, fact-reference or
  opaque slot. 1.1.0 accepted `count`, `first`, `last` and a few others on
  them.
- An unescaped `{` or `}` that starts no interpolation, in any string, is now
  an error. Write `{{` and `}}` for literal braces.
- `cached(...)` is allowed only as the whole right-hand side of a `let`, or in
  a `where`. `emit Out s: cached("k") ?? "none"` is now an error: bind the read
  with `let` first.
- Under `float: false`, `pvariance` and `pstdev` are now errors, and a
  literal in a unit stored as `Int`, such as `5_byte`, is now allowed.
- A file that imports a whole library, as `import sub`, now has its unit
  declarations checked like any other file: a unit of an undeclared dimension
  is an error there too.
- Inside a `unit formula`, a call to anything but a built-in function is now an
  error. A formula's functions can be called only in a file that declares or
  imports the formula.
- Binding one name to two libraries, as `import a as q` beside
  `import b as q`, is now an error.
- `withdraw` of a binding whose schema comes from a library follows the rules a
  local schema does: withdrawing a `logical` fact, or a schema the same rule
  emits, is an error.
- A slot named `response`, a service argument named `field`, and any name
  written `_` are now errors: all three are reserved words. `const X = nan` is
  now an error, read or not.
- Reading `hydrated_corr` on a schema that does not declare it is now an error,
  and the compiler no longer adds that slot to a schema.
- `dsc compile-project` and the C header it wrote are gone. Compile each
  program with `dsc compile`, and embed the `.dsc` with the embedded
  toolchain's own tools, such as `xxd -i`.

### Added

- `ds-lang` wheels for musl Linux, `musllinux_1_2`, on x86_64 and aarch64, so
  `pip install ds-lang` works on Alpine. These wheels carry their own C++
  runtime, which is not built with the stack protector, zero-initialised
  locals and control-flow protection that DS's own code is built with.
- libds and a `ds-lang` wheel for Raspberry Pi OS (32-bit) on the Pi Zero and
  Zero W, as the `linux-glibc-armv6hf` tarball and a `linux_armv6l` wheel.
  Both are release assets only, not on PyPI, and neither carries `dsc`:
  compile on another machine.
- libds builds from the source bundle on a target with no 128-bit integer
  type, using clang.
- Each release ships its notes as `RELEASE_NOTES_<version>.md`.
- `dsc` suggests the intended name for a misspelt schema, action or imported
  name.
- `ds lsp`'s completion, hover and go-to-definition now reach the libraries a
  program imports: their schemas, slots, services and kwargs. Imports resolve
  as `dsc` resolves them, the standard library included.
- `ds lsp` also runs in a web page, from `@ds-lang/tools`, using the
  WebAssembly compiler and the library files the page supplies. Editors on
  hosts without Node get the same completion, hover and go-to-definition.
- `ds test --program` takes a compiled `.dsc`, and runs the cases of each named
  file's module from it with nothing compiled.

### Changed

- `record_event` is no longer a reserved word, and can name a slot, a binding
  or anything else.
- `dsc --help` and `-h` also work directly after a subcommand. A bare `dsc`
  now exits 2, not 0, and `--version` with any other argument is a usage
  error.
- `Int ** Int` is an `Int` when the exponent is a `const` that is a
  non-negative whole number, as it already was for a literal.
- Several refusals now carry a more specific code. An accuracy phrase on a
  series line is `DS_VALIDATE_SERIES_ACCURACY_PHRASE`, an unknown slot in an
  interpolation is `DS_VALIDATE_UNKNOWN_SLOT`, `int(x)` is
  `DS_VALIDATE_UNKNOWN_FUNCTION`, and an interpolated cache key raises
  `DS_VALIDATE_DYNAMIC_IDENT_KWARG` alone.
- `@ds-lang/ds` and the Mercury binding now refuse an assert that leaves out a
  `hydrated_corr` slot, as `pyds` does, where they filled it with `""`.
- Each line of `ds test`'s report names the case's file:
  `[PASS] rules.ds "name"`. A script that reads the old `[PASS] "name"` lines
  needs updating.
- `@ds-lang/ds` throws `InternalCompilerError` when the compiler stops without
  reaching a verdict, where it threw a plain `Error`.
- Building libds from the source bundle runs `protoc` with protobuf-c's
  `protoc-gen-c` plugin, in place of the `protoc-c` wrapper. Set `PROTOC`, and
  `PROTOC_GEN_C` to the plugin's absolute path or leave it unset to find it on
  `PATH`, where you set `PROTOC_C` before.

### Fixed

- `x ** y` over two `Int` values whose exponent is not known when compiling
  is now computed as a `Float`: `2 ** 64` from two slots is no longer `0`. A
  `**` whose exponent is at least `2**1014` in magnitude now gives exactly
  `1`, infinity or `0`.
- A `unit formula` whose result goes into a unit stored as `Int`, other than a
  time unit, now rounds half to even.
- `min` and `max` over an `Int` series are exact for every value, not only up
  to `2**53`.
- A `sample` line no longer caps the samples of the block's other lines.
- An error in an imported library is reported at that library's file, line and
  column, by `dsc` and by `ds_ast`.
- `@ds-lang/tools` now compiles a `capacity` up to 4294967295, as the native
  `dsc` does.
- `ds test` no longer stops at a file the compiler cannot finish. It reports
  that file, runs the rest and prints its summary.
- In `ds dap`, a change made while stopped inside a pump, such as at a replay
  breakpoint, now takes effect where that pump ends, and the debugger says so.
  A change the engine refuses is reported as refused, opens no fork, and leaves
  an existing fork as it was.
- Several smaller fixes: a leading byte-order mark in a source file is skipped;
  some misleading diagnostics read correctly; an imported `unit formula`'s types
  are read in its own library; and libds reports running out of memory in
  `ds_engine_clone` and in a join, where it went on without the data.

## 1.1.0

**Before upgrading:** recompile every `.dsc` file. Recordings made on 1.0.x
can only be replayed on 1.0.x.

### Changes that can stop a program compiling

- A value with a unit can no longer be added to, subtracted from, compared
  with or taken `%` of a plain number, in either order and `0` included:
  `5_meter + 1` and `5_meter > 0` are now errors. Multiplying or dividing it
  by a plain number still works.
- `min`, `max`, `??`, `..` and `in` follow the same rule, and also refuse two
  values of different dimensions: `max(5_meter, 1.0)` is now an error.
- A type annotation no longer makes a product or quotient of two units
  acceptable, and no longer gives a plain number a unit:
  `let p: watt = v * i` and `let d: meter = 5.0` are now errors. Strip the
  operands with `::Float` and assert the unit on the result:
  `(v::Float * i::Float)::watt`.
- A `let` holding `integral`, `variance`, `pvariance` or `rate` of a slot with
  a unit, or of a `Duration` slot, is now an error even with an annotation.
  Strip the read: `integral(r)::Float`, or `variance(r)::Float?`.
- `math.sqrt`, `math.ln` and the other builtins that take a plain number now
  refuse a value with a unit; strip it with `::Float` first. `abs` keeps its
  unit, so `abs(r.distance) > 25` is refused, and `math.pow` refuses a unit
  as `**` does.
- A value in a time unit, such as a `millisecond` slot, is now a `Duration`:
  a unary minus or a bitwise operator on it is an error.
- A `const` can no longer hold `null`, and its right-hand side is now
  type-checked as a whole: `const x = 5_meter + 1` is now an error.
- A constant too large for the value it becomes is now an error, where 1.0.0
  compiled it to a wrong number: a duration literal past the largest
  `Duration`, such as `10000000000_s`, or a unit whose factor or offset is out
  of range.
- A `calendar` call whose arguments are all constants is now treated as a
  constant everywhere. One that names a date that doesn't exist, such as
  February 30, is a compile error rather than a fault when the rule runs.
- The `ttl:` on a cache write must now be a `Duration`, such as `30_s`.
- A `within` window longer than the TTL of the schema it reads is now an
  error.
- Converting a JSON leaf with a default to `Int`, `Float` or `Bool` now needs
  a `?`: write `(d.body.c ?? 0)::Float?`, not `(d.body.c ?? 0)::Float`.
- A `let` with a type annotation can no longer hold a JSON leaf, a value
  computed from one, or a `??` over one: `let v: Int = d.body.c ?? 0` is now
  an error. Convert the leaf and leave out the annotation:
  `let v = d.body.c::Int? ?? 0`.
- A unit whose conversion does not depend on its value, such as `= 5` or
  `= x * 0`, is now an error.
- The status `DS_ERR_FS_UNKNOWN_INJECT` is gone from `libds.h` and from every
  binding, and `pyds.atoms` no longer has `band`, `Band`, `disposition` or
  `Disposition`. Host code that names any of them must drop it.

### Added

- Integrators can ask the engine when its next deadline falls, in both
  runtimes and every binding. `ds test` and `ds -b` now move the clock to each
  deadline in turn.
- A host can convert a number between a slot's unit and the number the slot
  stores, with `ds_schema_slot_to_stored` and `ds_schema_slot_from_stored` or
  each binding's equivalent. A conversion with no result returns the new
  `DS_ERR_NOT_REPRESENTABLE`.
- A JSON leaf converts as the value it holds: `d.body.c::Float?` takes a JSON
  `31` or `31.5`, and parses a JSON string as a `String` does.
- Two values of one dimension can be divided: `/` gives a `Float` and `//` a
  whole number. A `Duration` can be multiplied or divided by a `Float`.
- Series aggregations take a `Duration` slot. `mean`, `median`, `stdev`,
  `pstdev` and percentiles over one are `Duration`s.

### Changed

- `<number>::<unit>` now takes the number as being in that unit:
  `35.0::celsius` is 35 °C, where it was 35 K. A program that asserted a unit
  other than the base unit on a number already in base units now gets a
  different value, with no diagnostic.
- `round`, `math.floor`, `math.ceil`, `math.trunc` and `math.sign` now work in
  a value's own unit: `round` of 21.5 °C is 22 °C.
- `onset_rate` counts a rising edge only when a `true` arrives while the
  signal holds `false`. A first `true` is no longer an edge, so
  `true, true, false, true` now has one edge, where it had two.
- `Duration + Duration`, `Duration * Int` and a `sum` over a `Duration` slot
  now raise `NOT_REPRESENTABLE` past about 292 years, where 1.0.0 wrapped.
- `Time` arithmetic that goes past the range a `Time` can hold now raises
  `NOT_REPRESENTABLE` and never wraps around.
- The mock clock now ends at about 292 years: setting or advancing it past
  that returns `DS_ERR_TIME_RANGE`. An `after` or `timeout` whose deadline
  would pass it raises `NOT_REPRESENTABLE`, where it wrapped and fired at once.
- An atom a runtime does not know is refused as malformed wherever it stands:
  a replay fails with `DS_ERR_PARSE`, and a load with `DS_ERR_DSC_BAD_MAGIC` or
  `DS_ERR_DSC_DECODE`. Artefacts and recordings of one release series never
  carry one.

### Fixed

- libds no longer stops the whole process when an internal check fails. It
  returns an error, or halts that engine with a new `ENGINE_FAULT_INTERNAL`
  fault. The shipped libraries no longer contain asserts.
- A series that goes quiet for a full window now keeps its signal state and
  its `nulls: hold` value instead of losing them.
- A path read on a `Json?` slot holding `null` now gives `null`, and raises
  nothing.
- A `??` over a JSON leaf no longer hides where the value came from: an
  operation the leaf's type does not fit abandons that rule's activation, where
  it halted the engine.
- Several smaller fixes: units stored as whole numbers, such as data sizes,
  convert exactly; a library's constants and unit conversions resolve in the
  library itself; and the C and Mercury runtimes agree in edge cases, mostly in
  series and replay.
