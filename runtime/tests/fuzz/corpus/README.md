<!-- SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors -->
<!-- SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later -->

# The committed fuzz corpus

Read by the `fuzz-dsc` lane, which declares it as an input. Everything here is
fed to both phases of the lane: the time-boxed SEARCH, and the deterministic REPLAY that a ratchet can
key on.

## What belongs here, and what does not

**Does not:** ordinary seeds. Those are *compiled in the gate* from the
conformance corpus's `rules_ds` bodies — every fixture whose `expect.kind` is
`compile_ok`. They are byte-reproducible from committed source through a pinned
compiler, so committing them would carry binaries that a build already derives.
Do not add a `.dsc` here that a compile would produce.

**Does:** inputs no compile can reproduce.

1. **`regress_*.dsc` — crash and leak reproducers.** A defect that a randomized
   search found once is a defect nobody can reproduce on demand. Committing the
   input converts it into a deterministic REPLAY failure that stays failing
   until the fix lands, and then guards the fix afterwards. This is the only
   mechanism that makes a fuzz finding behave like a regression test.
2. **`merged_*.dsc` — `-merge=1` survivors.** Coverage-increasing mutants from
   past runs, so a new run starts where the last one ended instead of
   re-deriving the same ground inside every 60-second budget. None are
   committed.

## Current contents

| file | bytes | why |
|---|---:|---|
| `regress_retesegv1.dsc.b64` | 871 | A SEGV, fixed: an uninitialised `pb_len` output reaching `strndup`. The `0x80` read is stale stack garbage, not `decode_expr` recursion |
| `regress_retesegv1_stack.dsc.b64` | 858 | The **same** defect by a second route, fixed: a different stale value in the same slot. Not stack exhaustion: `EXPR_MAX_DEPTH` is 48 and every recursive call honours it |
| `regress_reteleak1.dsc.b64` | 604 | A leak, fixed: 64 bytes per **successful** load, the term cleanup's success branch freeing the action array but not each action's `assigns`. Its one alpha test reads the candidate fact with `pattern_index` 0xFFFF, as the capture's compiler marked it; [RDSC.4a.9.1] makes the marker 255 and refuses past it, so as captured the load stops short of the success path the pin is for. That VarExpr is re-encoded to 255 (`08 ff ff 03` → `08 ff 01`, and each length around it one less); every other byte is as captured. It is here and not in `_restamp_pinned` because the marker sits inside an expression tree, and the tooling does not decode one. The compiled seeds whose programs emit with slots take the same path; this row is the capture that leaked, and stays the guard that does not depend on what the corpus happens to compile |
| `regress_dscrash1.dsc.b64` | 612 | A heap over-read in libds, fixed: the portable IR's decoder taking an ELIT string's length from the atom body unbounded, where the frame at bytes 556–565, atom 271, has a 5-byte body whose field 4 declares 254 bytes. No decoder of that atom is in the tree, and 271 is reserved, so the frame is refused at its number and its body is never read ([RDSC.11.1], [RFCS.19.3]). `test_rdsc_11_1__the_dscrash1_elit_frame_is_refused_unread` in `runtime/tests/libds/impl/test_dsc_basic.c` pins that refusal on these ten bytes. Here, as materialised, 271 becomes a DocString (below), and the load stops before it, at a TerminalNode body at 489 that does not decode ([RDSC.9.5]) |
| `regress_dscrash1_frame.dsc.b64` | 563 | Derived from `regress_dscrash1.dsc`: its one TerminalNode frame, bytes 481–529, removed and every other byte kept, so the walk passes where the original stops, steps over the ELIT frame as a DocString, and stops at the stray byte after it ([RDSC.11.1]). Not a compiler output: no compile writes a malformed frame |

The fixed rows stay. A pinned input that has stopped faulting is the guard
for the fix — deleting it is how the defect comes back unnoticed. Each row says
what the defect is, not what it was first taken for.

A pin whose code is gone from the tree is removed: a guard for code that does
not exist can only ever pass.

## Each input is brought up to today's format rules when it is materialised

**A pinned input is only a guard if libds reads as far as its defect.** These
were captured with `compiler_version` "0.0.0", which libds refuses at
[LDET.1.10] in the first atom (-502), before any defect; and REPLAY, which sees
only crashes and leaks, cannot tell that from a fixed defect. Re-stamping the
header is not enough on its own: a SchemaLogical without the `lifecycle` the
captures predate stops at the next rule ([RDSC.5.4.5]).

So `_seed_fuzz_corpus` rewrites, on the way in (`_restamp_pinned`), only what a
format rule newer than the capture refuses: `compiler_version` becomes the
archive's own version; `dialect_def_sha256` becomes 32 bytes if it is not
([RDSC.3.7]); an empty CapabilityInfo follows the DscHeader if the input has
none ([RDSC.16.2.4]); a SchemaLogical with no `lifecycle` gets LOGICAL,
which is what a SchemaLogical atom meant to the captures' compiler; and an atom
whose number `proto/atom.proto` reserves, one the captures' compilers wrote,
becomes a DocString of the same length. A number that names no atom is a
malformed frame ([RFCS.19.3], [RDSC.11.1]); the captures' reader stepped over
it, and a loader steps over a DocString unread ([RDSC.9.4]), so the load walks
what it walked when the input was captured and every offset after the frame is
unmoved. A number neither allocated nor reserved is left as committed. A field
that is present is never changed, and nothing past the first malformed frame is
touched, so the deformation the pin is for is as captured. The committed `.b64`
is unchanged. The fuzz-dsc log says, per input, what was rewritten.

Then `_fuzz_pinned_verdicts` loads each one alone, prints where libds stopped —
a `PINNED:` line with the status and libds's detail, or `crash` — and **fails
the lane if any input stops anywhere other than where `verdicts.txt` records**,
or is refused at the header. A new rule, a minor bump, or a defect fixed or
undone moves a verdict and turns the lane red; none can disarm a pin silently.
Re-record a row only for a reason the commit states.

## Why base64, and not the bytes

**Tracked `.dsc` are banned repo-wide by `.gitignore`.** A compiled artefact is
a build output and is never committed.

These reproducers are the opposite kind of object. They are deliberately
malformed **inputs to the loader under test** — bytes no compiler would emit —
pinned because those exact bytes crashed it. There is no source to recompile
from and there must not be one: regenerating them destroys the thing that makes
them valuable.

So they are stored as base64 text and materialised at run time by
`_seed_fuzz_corpus`, which keeps them out of any `git ls-files '*.dsc'`
population rather than carving an exemption into the ban.

Keep the `.dsc.b64` suffix. The materialised name drops only `.b64`, so what the
fuzzer loads is what every log already calls it.

All of them are mutated real bundles: a `Sensor` schema with a `trig` rule,
whose structure the fuzzer deformed. The lane prints its artifacts as base64
into the run log because the run's clone is deleted on failure, and a
reproducer the log does not carry is lost.

**Two rows pin one defect.** `regress_retesegv1.dsc` and
`regress_retesegv1_stack.dsc` fault at different addresses, one near NULL and
one stack-shaped, because the same uninitialised `pb_len` output holds
different stale values; both stop faulting on one fix. Both stay: one defect
reaches this code by two routes, and a regression might restore only one of
them.

**A reproducer whose defect is open makes `fuzz-dsc` REPLAY fail,
deliberately.** That is not a lane to work around. When the defect is fixed,
its input stops faulting and stays here as the guard.

## Adding a reproducer

The lane prints each artifact as base64 (`_dump_fuzz_artifacts`), because the
run's clone does not survive to be copied from. Decode that into
`regress_<name>.dsc`, named for the defect it pins, and add a row above
saying what it reproduces, and a row in `verdicts.txt` saying where libds
stops on it (the lane prints the line to copy). A file here without a row is
an input nobody can explain, which is worse than no file: the next person cannot tell a pinned
defect from a stray byte string.

## Size discipline

Keep it small and bounded. A corpus that grows without limit becomes a slow
lane that people skip, and a skipped lane finds nothing. Minimize before
committing (`-merge=1` keeps only what adds coverage), and prefer the smallest
input that still reproduces.
