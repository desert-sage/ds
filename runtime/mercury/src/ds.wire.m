% SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
% SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
%-----------------------------------------------------------------------------%
% ds.wire -- protobuf primitives: varints, tags, length-delimited slices.
%
% Hand-written: a generated parser accepts an `Atom` with no `oneof` member set,
% and carries on past a field number its schema does not know, where a DS reader
% refuses both [RFCS.19.3].
%
% Every read returns a result rather than failing: a load error names the byte
% offset and the violated clause [RDSC.11.2].
%-----------------------------------------------------------------------------%

:- module ds.wire.
:- interface.

:- import_module bitmap.
:- import_module bool.
:- import_module list.
:- import_module uint8.

%-----------------------------------------------------------------------------%

    % A cursor into a byte buffer, bounded above: a length-delimited field yields a
    % sub-reader bounded to its own body.
    %
:- type reader.

:- func init_reader(bitmap) = reader.

    % A reader over `[Start, Limit)`. Fails if the window is not within the buffer.
    %
:- pred init_reader_at(bitmap::in, int::in, int::in, reader::out) is semidet.

:- pred at_end(reader::in) is semidet.

:- func position(reader) = int.
:- func remaining(reader) = int.

    % The byte at the reader's position, without moving it. Fails at the end.
    %
:- pred peek_byte(reader::in, uint8::out) is semidet.

%-----------------------------------------------------------------------------%

:- type wire_error
    --->    we_truncated
            % The buffer or the enclosing bound ended mid-value. The caller decides
            % what that is [RFCS.19.2].

    ;       we_varint_overlong
            % More than 10 bytes, or a 10th byte carrying bits above 64.

    ;       we_bad_wire_type(int)
            % 3, 4, 6 or 7.

    ;       we_field_overflow
            % A tag whose field number is wider than uint32.

    ;       we_length_overflow.
            % A declared length past 2^31 - 1 ([RFCS.19.7]). A caller reads it as
            % truncation ([RDSC.11.1]).

:- type read_result(T)
    --->    ok(T)
    ;       error(wire_error).

%-----------------------------------------------------------------------------%

:- pred read_varint(read_result(uint64)::out, reader::in, reader::out) is det.

:- type wire_type
    --->    wt_varint       % 0
    ;       wt_fixed64      % 1
    ;       wt_len          % 2
    ;       wt_fixed32.     % 5

:- pred read_tag(read_result({uint32, wire_type})::out,
                 reader::in, reader::out) is det.

    % A sub-reader bounded to the value's body. The parent advances past it.
    %
:- pred read_delimited(read_result(reader)::out, reader::in, reader::out)
    is det.

:- pred skip_value(wire_type::in, read_result({})::out,
                   reader::in, reader::out) is det.

%-----------------------------------------------------------------------------%
% Message fields
%-----------------------------------------------------------------------------%

:- type field_value
    --->    fv_varint(uint64)
    ;       fv_fixed64(uint64)
    ;       fv_fixed32(uint32)
    ;       fv_bytes(reader).       % a sub-reader over the value's own bytes

:- type field_result
    --->    field(uint32, field_value)
    ;       fields_end
    ;       field_error(wire_error).

    % `fields_end` is the reader reaching its bound.
    %
:- pred next_field(field_result::out, reader::in, reader::out) is det.

:- func reader_bytes(reader) = list(uint8).

    % The bytes decoded as UTF-8; fails on ill-formed input.
    %
:- pred reader_string(reader::in, string::out) is semidet.

%-----------------------------------------------------------------------------%
% Walking a message body
%-----------------------------------------------------------------------------%

:- type fold_result(T)
    --->    ff_ok(T)
    ;       ff_bad_field
            % A handler rejected a field: the bytes parsed and the message did not.
    ;       ff_wire(wire_error).

    % Walk a message body, applying a per-field handler, whose failure means "this
    % field is not acceptable here". Unknown field numbers are the handler's business
    % [LNAM.7.2].
    %
:- pred fold_fields(reader, pred(uint32, field_value, T, T), T, fold_result(T)).
:- mode fold_fields(in, pred(in, in, in, out) is semidet, in, out) is det.

    % A length-delimited field as a packed repeated varint. A caller still accepts the
    % unpacked form: protobuf requires a decoder to handle both.
    %
:- pred read_packed_varints(reader::in, read_result(list(uint64))::out) is det.

    % A `repeated` enum field's values, packed or unpacked, from one occurrence.
    % Anything else is a 0: no `Capability` is 0, so every check downstream refuses it.
    %
:- func enum_values(field_value) = list(int).

%-----------------------------------------------------------------------------%
% Floats
%-----------------------------------------------------------------------------%

    % Reinterpret an IEEE-754 binary64 bit pattern as a float, from its three fields:
    % `float.cast_from_uint64` converts numerically. A NaN reads as 0.0; a caller that
    % must refuse one tests `nan_bits` first ([RDSC.9.10]).
    %
:- func float_from_bits(uint64) = float.

:- pred nan_bits(uint64::in) is semidet.

    % A float's IEEE-754 bits, from `float.float64_bits_string`'s decimal text,
    % as `put_double` writes them. No floating-point operation takes the float
    % as an operand.
    %
:- func bits_of_float(float) = uint64.

%-----------------------------------------------------------------------------%
% Encoding
%-----------------------------------------------------------------------------%
%
% The plain scalar helpers omit a zero, per proto3. The `_always` forms write it, for
% a field with presence ([RFCS.6.3]) or a `oneof` member.

    % An output buffer. A byte is a cons onto a reversed run; a byte list and a nested
    % message's builder are appended as chunks, so a byte is copied a fixed number of
    % times however deep the messages nest.
    %
:- type builder.

:- func init_builder = builder.

:- func builder_bytes(builder) = list(uint8).

    % The bytes packed, one byte each: no list is made of them. An artefact the
    % compiler writes leaves the encoder so, because a byte list costs two words
    % a byte and a `.dsc` is several times its library's size.
    %
:- func builder_bitmap(builder) = bitmap.

    % A whole-byte bitmap's bytes, for a caller that wants a list.
    %
:- func bytes_of_bitmap(bitmap) = list(uint8).

:- func builder_length(builder) = int.

    % Neither copies a byte.
    %
:- func append_builder(builder, builder) = builder.
:- func concat_builders(list(builder)) = builder.

:- pred put_byte(uint8::in, builder::in, builder::out) is det.
:- pred put_bytes(list(uint8)::in, builder::in, builder::out) is det.

    % Zero is one byte: omitting a default is the field helpers' decision.
    %
:- pred put_varint(uint64::in, builder::in, builder::out) is det.

:- pred put_tag(uint32::in, wire_type::in, builder::in, builder::out) is det.

:- pred put_delimited(uint32::in, list(uint8)::in,
                      builder::in, builder::out) is det.

:- pred put_message(uint32::in, builder::in, builder::in, builder::out) is det.

:- pred put_string(uint32::in, string::in, builder::in, builder::out) is det.

:- pred put_string_always(uint32::in, string::in,
                          builder::in, builder::out) is det.

:- pred put_uint32(uint32::in, uint32::in, builder::in, builder::out) is det.
:- pred put_uint64(uint32::in, uint64::in, builder::in, builder::out) is det.
:- pred put_bool(uint32::in, bool::in, builder::in, builder::out) is det.
:- pred put_uint64_always(uint32::in, uint64::in,
                          builder::in, builder::out) is det.

    % Not zigzag: a negative `int32` sign-extends to ten bytes.
    %
:- pred put_int32(uint32::in, int::in, builder::in, builder::out) is det.

:- pred put_int64(uint32::in, int64::in, builder::in, builder::out) is det.

    % `fixed64` little-endian, from `float.float64_bits_string`'s decimal text.
    % `semidet` because that text has to parse.
    %
:- pred put_double(uint32::in, float::in, builder::in, builder::out) is semidet.

:- pred put_bool_always(uint32::in, bool::in, builder::in, builder::out) is det.
:- pred put_int64_always(uint32::in, int64::in,
                         builder::in, builder::out) is det.
:- pred put_double_always(uint32::in, float::in,
                          builder::in, builder::out) is semidet.

%-----------------------------------------------------------------------------%
% A buffer written in place
%-----------------------------------------------------------------------------%
%
% The writer's other form: a byte costs a byte and a string is copied once,
% into storage written in place that doubles as it grows, and a write
% allocates nothing but that growth. A nested message is written where it
% stands: `begin_message` writes its tag and leaves one byte for its length,
% and `end_message` writes the length, moving the body up where the length
% needs more than one byte. Each `wbuf_` writer writes what the `builder`
% writer of the same name writes.
%
% Its modes are `bitmap`'s, ground. A buffer is written destructively, so a
% value of one passed to a `wbuf_di` argument is never used again.

:- type wbuf.

:- inst uniq_wbuf == ground.
:- mode wbuf_di == in(uniq_wbuf).
:- mode wbuf_uo == out(uniq_wbuf).
:- mode wbuf_ui == in(uniq_wbuf).

    % Where a nested message's length goes.
    %
:- type message_mark.

:- func init_wbuf = wbuf.
:- mode init_wbuf = wbuf_uo is det.

:- func wbuf_length(wbuf) = int.
:- mode wbuf_length(wbuf_ui) = out is det.

    % The bytes written, packed one a byte, in the buffer's own storage:
    % nothing is allocated, and the storage past them stays allocated.
    %
:- func wbuf_bitmap(wbuf) = bitmap.
:- mode wbuf_bitmap(wbuf_di) = bitmap_uo is det.

:- pred wbuf_put_byte(uint8::in, wbuf::wbuf_di, wbuf::wbuf_uo) is det.
:- pred wbuf_put_bytes(list(uint8)::in, wbuf::wbuf_di, wbuf::wbuf_uo) is det.
:- pred wbuf_put_varint(uint64::in, wbuf::wbuf_di, wbuf::wbuf_uo) is det.
:- pred wbuf_put_tag(uint32::in, wire_type::in,
                     wbuf::wbuf_di, wbuf::wbuf_uo) is det.
:- pred wbuf_put_delimited(uint32::in, list(uint8)::in,
                           wbuf::wbuf_di, wbuf::wbuf_uo) is det.
:- pred wbuf_put_string(uint32::in, string::in,
                        wbuf::wbuf_di, wbuf::wbuf_uo) is det.
:- pred wbuf_put_string_always(uint32::in, string::in,
                               wbuf::wbuf_di, wbuf::wbuf_uo) is det.

    % What `put_string` writes for the strings' concatenation, with none of
    % it made.
    %
:- pred wbuf_put_strings(uint32::in, list(string)::in,
                         wbuf::wbuf_di, wbuf::wbuf_uo) is det.
:- pred wbuf_put_uint32(uint32::in, uint32::in,
                        wbuf::wbuf_di, wbuf::wbuf_uo) is det.
:- pred wbuf_put_uint64(uint32::in, uint64::in,
                        wbuf::wbuf_di, wbuf::wbuf_uo) is det.
:- pred wbuf_put_uint64_always(uint32::in, uint64::in,
                               wbuf::wbuf_di, wbuf::wbuf_uo) is det.
:- pred wbuf_put_bool(uint32::in, bool::in,
                      wbuf::wbuf_di, wbuf::wbuf_uo) is det.
:- pred wbuf_put_bool_always(uint32::in, bool::in,
                             wbuf::wbuf_di, wbuf::wbuf_uo) is det.
:- pred wbuf_put_int32(uint32::in, int::in,
                       wbuf::wbuf_di, wbuf::wbuf_uo) is det.
:- pred wbuf_put_int64(uint32::in, int64::in,
                       wbuf::wbuf_di, wbuf::wbuf_uo) is det.
:- pred wbuf_put_int64_always(uint32::in, int64::in,
                              wbuf::wbuf_di, wbuf::wbuf_uo) is det.

    % `det`, where `put_double` is `semidet`: the bits come from
    % `bits_of_float`, which is `det`.
    %
:- pred wbuf_put_double(uint32::in, float::in,
                        wbuf::wbuf_di, wbuf::wbuf_uo) is det.
:- pred wbuf_put_double_always(uint32::in, float::in,
                               wbuf::wbuf_di, wbuf::wbuf_uo) is det.

    % A builder's bytes, appended.
    %
:- pred wbuf_put_builder(builder::in, wbuf::wbuf_di, wbuf::wbuf_uo) is det.

    % A builder's bytes as a nested message, as `put_message` writes them. Its
    % length is known before its bytes are, so nothing moves.
    %
:- pred wbuf_put_message(uint32::in, builder::in,
                         wbuf::wbuf_di, wbuf::wbuf_uo) is det.

:- pred begin_message(uint32::in, message_mark::out,
                      wbuf::wbuf_di, wbuf::wbuf_uo) is det.
:- pred end_message(message_mark::in, wbuf::wbuf_di, wbuf::wbuf_uo) is det.

    % Bytes written over those already at `Pos`, which are there.
    %
:- pred wbuf_overwrite(int::in, list(uint8)::in,
                       wbuf::wbuf_di, wbuf::wbuf_uo) is det.

%-----------------------------------------------------------------------------%
:- implementation.

:- import_module ds.i64.
:- import_module char.
:- import_module cord.
:- import_module float.
:- import_module int.
:- import_module int64.
:- import_module require.
:- import_module string.
:- import_module uint.
:- import_module uint32.
:- import_module uint64.

%-----------------------------------------------------------------------------%

:- type reader
    --->    reader(
                rd_bytes :: bitmap,
                rd_pos   :: int,
                rd_limit :: int     % exclusive
            ).

init_reader(BM) = reader(BM, 0, bitmap.det_num_bytes(BM)).

init_reader_at(BM, Start, Limit, reader(BM, Start, Limit)) :-
    Start >= 0,
    Limit >= Start,
    Limit =< bitmap.det_num_bytes(BM).

at_end(R) :-
    R ^ rd_pos >= R ^ rd_limit.

position(R) = R ^ rd_pos.

remaining(R) = R ^ rd_limit - R ^ rd_pos.

peek_byte(R, B) :-
    next_byte(B, R, _).

:- pred next_byte(uint8::out, reader::in, reader::out) is semidet.

next_byte(B, R0, R) :-
    P = R0 ^ rd_pos,
    P < R0 ^ rd_limit,
    B = bitmap.get_uint8(R0 ^ rd_bytes, P),
    R = R0 ^ rd_pos := P + 1.

%-----------------------------------------------------------------------------%

read_varint(Result, !R) :-
    read_varint_loop(0, 0u64, Result, !R).

:- pred read_varint_loop(int::in, uint64::in, read_result(uint64)::out,
                         reader::in, reader::out) is det.

read_varint_loop(Group, Acc, Result, !R) :-
    ( if Group >= 10 then
        Result = error(we_varint_overlong)
    else if next_byte(B, !R) then
        Low = uint64.cast_from_uint8(B /\ 0x7Fu8),
        ( if Group = 9, Low > 1u64 then
            % The tenth group may contribute exactly one bit.
            Result = error(we_varint_overlong)
        else
            Acc1 = Acc \/ (Low << (Group * 7)),
            ( if B /\ 0x80u8 = 0u8 then
                Result = ok(Acc1)
            else
                read_varint_loop(Group + 1, Acc1, Result, !R)
            )
        )
    else
        Result = error(we_truncated)
    ).

%-----------------------------------------------------------------------------%

read_tag(Result, !R) :-
    read_varint(VarResult, !R),
    (
        VarResult = error(E),
        Result = error(E)
    ;
        VarResult = ok(V),
        WT = V /\ 0x7u64,
        Field = V >> 3,
        ( if wire_type_of(WT, Type) then
            ( if Field =< 0xFFFFFFFFu64 then
                Result = ok({uint32.cast_from_uint64(Field), Type})
            else
                Result = error(we_field_overflow)
            )
        else
            Result = error(we_bad_wire_type(uint64.cast_to_int(WT)))
        )
    ).

:- pred wire_type_of(uint64::in, wire_type::out) is semidet.

wire_type_of(0u64, wt_varint).
wire_type_of(1u64, wt_fixed64).
wire_type_of(2u64, wt_len).
wire_type_of(5u64, wt_fixed32).

%-----------------------------------------------------------------------------%

read_delimited(Result, !R) :-
    read_varint(LenResult, !R),
    (
        LenResult = error(E),
        Result = error(E)
    ;
        LenResult = ok(Len64),
        ( if Len64 > 0x7FFFFFFFu64 then
            % Refused before it is used as a bound [RFCS.19.7].
            Result = error(we_length_overflow)
        else
            Len = uint64.cast_to_int(Len64),
            Start = !.R ^ rd_pos,
            % The room left, not `Start + Len`, which can pass `max_int` on a
            % 32-bit grade.
            ( if Len =< !.R ^ rd_limit - Start then
                End = Start + Len,
                Sub = reader(!.R ^ rd_bytes, Start, End),
                !R ^ rd_pos := End,
                Result = ok(Sub)
            else
                Result = error(we_truncated)
            )
        )
    ).

%-----------------------------------------------------------------------------%

skip_value(wt_varint, Result, !R) :-
    read_varint(V, !R),
    (
        V = ok(_),
        Result = ok({})
    ;
        V = error(E),
        Result = error(E)
    ).
skip_value(wt_fixed64, Result, !R) :-
    skip_fixed(8, Result, !R).
skip_value(wt_fixed32, Result, !R) :-
    skip_fixed(4, Result, !R).
skip_value(wt_len, Result, !R) :-
    read_delimited(D, !R),
    (
        D = ok(_),
        Result = ok({})
    ;
        D = error(E),
        Result = error(E)
    ).

:- pred skip_fixed(int::in, read_result({})::out, reader::in, reader::out)
    is det.

skip_fixed(N, Result, !R) :-
    ( if !.R ^ rd_pos + N =< !.R ^ rd_limit then
        !R ^ rd_pos := !.R ^ rd_pos + N,
        Result = ok({})
    else
        Result = error(we_truncated)
    ).

%-----------------------------------------------------------------------------%

%-----------------------------------------------------------------------------%
% Message fields
%-----------------------------------------------------------------------------%

next_field(Result, !R) :-
    ( if at_end(!.R) then
        Result = fields_end
    else
        read_tag(TagResult, !R),
        (
            TagResult = error(E),
            Result = field_error(E)
        ;
            TagResult = ok({Field, Type}),
            read_field_value(Type, ValueResult, !R),
            (
                ValueResult = error(E2),
                Result = field_error(E2)
            ;
                ValueResult = ok(V),
                Result = field(Field, V)
            )
        )
    ).

:- pred read_field_value(wire_type::in, read_result(field_value)::out,
                         reader::in, reader::out) is det.

read_field_value(wt_varint, Result, !R) :-
    read_varint(V, !R),
    (
        V = ok(N),
        Result = ok(fv_varint(N))
    ;
        V = error(E),
        Result = error(E)
    ).
read_field_value(wt_len, Result, !R) :-
    read_delimited(D, !R),
    (
        D = ok(Sub),
        Result = ok(fv_bytes(Sub))
    ;
        D = error(E),
        Result = error(E)
    ).
read_field_value(wt_fixed64, Result, !R) :-
    read_fixed(8, 0, 0u64, Result0, !R),
    (
        Result0 = ok(N),
        Result = ok(fv_fixed64(N))
    ;
        Result0 = error(E),
        Result = error(E)
    ).
read_field_value(wt_fixed32, Result, !R) :-
    read_fixed(4, 0, 0u64, Result0, !R),
    (
        Result0 = ok(N),
        Result = ok(fv_fixed32(uint32.cast_from_uint64(N)))
    ;
        Result0 = error(E),
        Result = error(E)
    ).

    % Little-endian, per protobuf's fixed encoding.
    %
:- pred read_fixed(int::in, int::in, uint64::in, read_result(uint64)::out,
                   reader::in, reader::out) is det.

read_fixed(Want, Got, Acc, Result, !R) :-
    ( if Got >= Want then
        Result = ok(Acc)
    else if next_byte(B, !R) then
        Acc1 = Acc \/ (uint64.cast_from_uint8(B) << (Got * 8)),
        read_fixed(Want, Got + 1, Acc1, Result, !R)
    else
        Result = error(we_truncated)
    ).

reader_bytes(R) = collect(R ^ rd_bytes, R ^ rd_pos, R ^ rd_limit).

:- func collect(bitmap, int, int) = list(uint8).

collect(BM, I, Limit) =
    ( if I >= Limit then
        []
    else
        [bitmap.get_uint8(BM, I) | collect(BM, I + 1, Limit)]
    ).

%-----------------------------------------------------------------------------%

reader_string(R, S) :-
    string.from_utf8_code_unit_list(
        list.map(uint8.cast_to_int, reader_bytes(R)), S).

%-----------------------------------------------------------------------------%

fold_fields(R0, Handler, Acc0, Result) :-
    next_field(F, R0, R1),
    (
        F = fields_end,
        Result = ff_ok(Acc0)
    ;
        F = field_error(E),
        Result = ff_wire(E)
    ;
        F = field(Num, Value),
        ( if Handler(Num, Value, Acc0, Acc1) then
            fold_fields(R1, Handler, Acc1, Result)
        else
            Result = ff_bad_field
        )
    ).

%-----------------------------------------------------------------------------%

read_packed_varints(R, Result) :-
    packed_loop(R, [], Result).

enum_values(Value) = Values :-
    ( if Value = fv_varint(V) then
        Values = [uint64.cast_to_int(V)]
    else if
        Value = fv_bytes(Sub),
        read_packed_varints(Sub, ok(Vs))
    then
        Values = list.map(uint64.cast_to_int, Vs)
    else
        Values = [0]
    ).

:- pred packed_loop(reader::in, list(uint64)::in,
                    read_result(list(uint64))::out) is det.

packed_loop(R0, Acc, Result) :-
    ( if at_end(R0) then
        Result = ok(list.reverse(Acc))
    else
        read_varint(One, R0, R1),
        (
            One = error(E),
            Result = error(E)
        ;
            One = ok(V),
            packed_loop(R1, [V | Acc], Result)
        )
    ).

%-----------------------------------------------------------------------------%

float_from_bits(Bits) = Value :-
    Sign = ( if (Bits >> 63) /\ 1u64 = 1u64 then -1.0 else 1.0 ),
    Exp = uint64.cast_to_int((Bits >> 52) /\ 0x7FFu64),
    Frac = Bits /\ 0xFFFFFFFFFFFFFu64,
    % The 52-bit fraction in two 26-bit halves, each of which fits an `int` of
    % 32 bits, so no bit is lost on a grade whose `int` is that wide. Every
    % step is exact in a double: each half, the high half times 2^26, their sum
    % below 2^52, and the division by 2^52.
    FracHi = uint64.cast_to_int(Frac >> 26),
    FracLo = uint64.cast_to_int(Frac /\ 0x3FFFFFFu64),
    FracF = (float(FracHi) * 67108864.0 + float(FracLo))      % 2^26
        / 4503599627370496.0,                                 % 2^52
    ( if Exp = 0 then
        % Subnormal: no implicit leading 1, and the exponent is 1-1023 rather
        % than 0-1023.
        Value = Sign * FracF * float.pow(2.0, -1022)
    else if Exp = 2047 then
        ( if Frac = 0u64 then
            Value = Sign * float.infinity
        else
            Value = 0.0
        )
    else
        Value = Sign * (1.0 + FracF) * float.pow(2.0, Exp - 1023)
    ).

nan_bits(Bits) :-
    (Bits >> 52) /\ 0x7FFu64 = 0x7FFu64,
    Bits /\ 0xFFFFFFFFFFFFFu64 \= 0u64.

bits_of_float(F) = Bits :-
    ( if i64.from_decimal(float.float64_bits_string(F), Signed) then
        Bits = uint64.cast_from_int64(Signed)
    else
        unexpected($pred, "float64_bits_string gave no signed decimal")
    ).

%-----------------------------------------------------------------------------%
% Encoding
%-----------------------------------------------------------------------------%

    % A run of bytes as it came: sealing a run or taking a caller's list copies nothing.
    % A string is held as itself, its UTF-8 code units being its bytes, so its text
    % costs no list cell a byte: an artefact carries each module's source
    % verbatim and a proto rendering of every schema.
    %
:- type chunk
    --->    rev(list(uint8))
    ;       fwd(list(uint8))
    ;       text(string).

:- type builder
    --->    builder(
                b_chunks :: cord(chunk),    % sealed, in order
                b_rev    :: list(uint8),    % the open run, reversed
                b_len    :: int             % carried, not recomputed
            ).

init_builder = builder(cord.empty, [], 0).

:- func sealed(builder) = cord(chunk).

sealed(B) = Chunks :-
    Rev = B ^ b_rev,
    (
        Rev = [],
        Chunks = B ^ b_chunks
    ;
        Rev = [_ | _],
        Chunks = cord.snoc(B ^ b_chunks, rev(Rev))
    ).

    % Built from the last chunk back, in tail calls.
    %
builder_bytes(B) = cord.foldr(prepend_chunk, sealed(B), []).

:- func prepend_chunk(chunk, list(uint8)) = list(uint8).

prepend_chunk(rev(Rev), Acc) = list.foldl(cons_byte, Rev, Acc).
prepend_chunk(fwd(Fwd), Acc) = list.foldl(cons_byte, list.reverse(Fwd), Acc).
prepend_chunk(text(S), Acc) = string.foldr(cons_code_point, S, Acc).

    % A text chunk is well-formed UTF-8 (`put_string_always`), and in a C
    % grade its code units are its UTF-8 bytes. It is read a code point at a
    % time by the string module's own folds, from the last back here, and each
    % code point is written as its UTF-8, which is the code units it was read
    % from: no code unit is read by an index, and no list is made of the text.
    %
:- func cons_code_point(char, list(uint8)) = list(uint8).

cons_code_point(Char, Acc) = Units :-
    utf8_units(char.to_int(Char), N, U1, U2, U3, U4),
    ( if N = 1 then
        Units = [U1 | Acc]
    else if N = 2 then
        Units = [U1, U2 | Acc]
    else if N = 3 then
        Units = [U1, U2, U3 | Acc]
    else
        Units = [U1, U2, U3, U4 | Acc]
    ).

    % The UTF-8 code units of the scalar value `Code`: `N` of them, from `U1`;
    % the rest are zero.
    %
:- pred utf8_units(int::in, int::out, uint8::out, uint8::out, uint8::out,
                   uint8::out) is det.

utf8_units(Code, N, U1, U2, U3, U4) :-
    ( if Code < 0x80 then
        N = 1,
        U1 = uint8.cast_from_int(Code),
        U2 = 0u8, U3 = 0u8, U4 = 0u8
    else if Code < 0x800 then
        N = 2,
        U1 = uint8.cast_from_int(0xC0 \/ (Code >> 6)),
        U2 = utf8_trail(Code),
        U3 = 0u8, U4 = 0u8
    else if Code < 0x10000 then
        N = 3,
        U1 = uint8.cast_from_int(0xE0 \/ (Code >> 12)),
        U2 = utf8_trail(Code >> 6),
        U3 = utf8_trail(Code),
        U4 = 0u8
    else
        N = 4,
        U1 = uint8.cast_from_int(0xF0 \/ (Code >> 18)),
        U2 = utf8_trail(Code >> 12),
        U3 = utf8_trail(Code >> 6),
        U4 = utf8_trail(Code)
    ).

    % A continuation unit: `10`, then the low six bits.
    %
:- func utf8_trail(int) = uint8.

utf8_trail(Bits) = uint8.cast_from_int(0x80 \/ (Bits /\ 0x3F)).

:- func cons_byte(uint8, list(uint8)) = list(uint8).

cons_byte(Byte, Acc) = [Byte | Acc].

builder_bitmap(B) = BM :-
    fill_chunks(cord.list(sealed(B)), 0, bitmap.init(B ^ b_len * 8), BM).

    % A reversed run is written from its last position back, so neither kind of
    % chunk is reversed or copied on the way in.
    %
:- pred fill_chunks(list(chunk)::in, int::in,
                    bitmap::bitmap_di, bitmap::bitmap_uo) is det.

fill_chunks([], _, !BM).
fill_chunks([Chunk | Chunks], Pos, !BM) :-
    (
        Chunk = fwd(Fwd),
        fill_forward(Fwd, Pos, End, !BM)
    ;
        Chunk = rev(Rev),
        End = Pos + list.length(Rev),
        fill_backward(Rev, End - 1, !BM)
    ;
        Chunk = text(S),
        End = Pos + string.count_code_units(S),
        string.foldl2(fill_code_point, S, Pos, Filled, !BM),
        ( if Filled = End then
            true
        else
            unexpected($pred, "a text's code points are not its code units")
        )
    ),
    fill_chunks(Chunks, End, !BM).

    % One code point's UTF-8 into the bitmap at `Pos`; `After` is the position
    % past it.
    %
:- pred fill_code_point(char::in, int::in, int::out,
                        bitmap::bitmap_di, bitmap::bitmap_uo) is det.

fill_code_point(Char, Pos, After, !BM) :-
    utf8_units(char.to_int(Char), N, U1, U2, U3, U4),
    bitmap.set_uint8(Pos, U1, !BM),
    ( if N > 1 then bitmap.set_uint8(Pos + 1, U2, !BM) else true ),
    ( if N > 2 then bitmap.set_uint8(Pos + 2, U3, !BM) else true ),
    ( if N > 3 then bitmap.set_uint8(Pos + 3, U4, !BM) else true ),
    After = Pos + N.

:- pred fill_forward(list(uint8)::in, int::in, int::out,
                     bitmap::bitmap_di, bitmap::bitmap_uo) is det.

fill_forward([], Pos, Pos, !BM).
fill_forward([Byte | Bytes], Pos, End, !BM) :-
    bitmap.set_uint8(Pos, Byte, !BM),
    fill_forward(Bytes, Pos + 1, End, !BM).

:- pred fill_backward(list(uint8)::in, int::in,
                      bitmap::bitmap_di, bitmap::bitmap_uo) is det.

fill_backward([], _, !BM).
fill_backward([Byte | Bytes], Pos, !BM) :-
    bitmap.set_uint8(Pos, Byte, !BM),
    fill_backward(Bytes, Pos - 1, !BM).

    % From the last byte back, in tail calls: an artefact can be megabytes.
    %
bytes_of_bitmap(BM) = prepend_bytes(BM, bitmap.det_num_bytes(BM) - 1, []).

:- func prepend_bytes(bitmap, int, list(uint8)) = list(uint8).

prepend_bytes(BM, I, Acc) =
    ( if I < 0 then
        Acc
    else
        prepend_bytes(BM, I - 1, [bitmap.get_uint8(BM, I) | Acc])
    ).

builder_length(B) = B ^ b_len.

append_builder(A, B) =
    builder(sealed(A) ++ sealed(B), [], A ^ b_len + B ^ b_len).

concat_builders(Bs) = list.foldl(append_onto, Bs, init_builder).

:- func append_onto(builder, builder) = builder.

append_onto(B, Acc) = append_builder(Acc, B).

put_byte(Byte, B0, B) :-
    B0 = builder(Chunks, Rev, Len),
    B = builder(Chunks, [Byte | Rev], Len + 1).

    % A short list is consed onto the open run, a long one kept as a chunk.
    %
put_bytes(Bytes, !B) :-
    N = list.length(Bytes),
    ( if N < 16 then
        list.foldl(put_byte, Bytes, !B)
    else
        !:B = builder(cord.snoc(sealed(!.B), fwd(Bytes)), [],
            !.B ^ b_len + N)
    ).

put_varint(V, !B) :-
    ( if V < 0x80u64 then
        put_byte(uint8.cast_from_int(uint64.cast_to_int(V)), !B)
    else
        Low = uint8.cast_from_int(uint64.cast_to_int((V /\ 0x7Fu64) \/ 0x80u64)),
        put_byte(Low, !B),
        put_varint(V >> 7, !B)
    ).

put_tag(Num, WT, !B) :-
    wire_type_code(WT, Code),
    Tag = (uint32.cast_to_uint64(Num) << 3) \/ Code,
    put_varint(Tag, !B).

:- pred wire_type_code(wire_type::in, uint64::out) is det.

wire_type_code(wt_varint, 0u64).
wire_type_code(wt_fixed64, 1u64).
wire_type_code(wt_len, 2u64).
wire_type_code(wt_fixed32, 5u64).

put_delimited(Num, Bytes, !B) :-
    put_tag(Num, wt_len, !B),
    put_varint(uint64.cast_from_int(list.length(Bytes)), !B),
    put_bytes(Bytes, !B).

put_message(Num, Body, !B) :-
    put_tag(Num, wt_len, !B),
    put_varint(uint64.cast_from_int(builder_length(Body)), !B),
    !:B = append_builder(!.B, Body).

put_string(Num, S, !B) :-
    ( if S = "" then true else put_string_always(Num, S, !B) ).

    % The UTF-8 code units. A long well-formed string is a chunk of its own and
    % is not copied until the builder is packed; any other is consed onto the
    % open run, with no list of its code units first unless it has a code point
    % past ASCII or a code unit that is no code point's. Where a code unit is
    % not a UTF-8 byte (a grade whose strings are not UTF-8), every string
    % takes the second path.
    %
put_string_always(Num, S, !B) :-
    N = string.count_utf8_code_units(S),
    put_tag(Num, wt_len, !B),
    put_varint(uint64.cast_from_int(N), !B),
    ( if
        N >= 16,
        string.count_code_units(S) = N,
        string.is_well_formed(S)
    then
        !:B = builder(cord.snoc(sealed(!.B), text(S)), [], !.B ^ b_len + N)
    else
        !.B = builder(Chunks, Rev0, Len),
        ( if string.all_match(ascii_char, S) then
            Rev = string.foldl(cons_ascii, S, Rev0)
        else
            string.to_utf8_code_unit_list(S, Codes),
            Rev = list.foldl(cons_code_unit, Codes, Rev0)
        ),
        !:B = builder(Chunks, Rev, Len + N)
    ).

    % An ill-formed sequence reads as U+FFFD, so such a string keeps its bytes through
    % the code-unit path.
    %
:- pred ascii_char(char::in) is semidet.

ascii_char(C) :-
    char.to_int(C) < 0x80.

:- func cons_ascii(char, list(uint8)) = list(uint8).

cons_ascii(C, Acc) = [uint8.cast_from_int(char.to_int(C)) | Acc].

:- func cons_code_unit(int, list(uint8)) = list(uint8).

cons_code_unit(U, Acc) = [uint8.cast_from_int(U) | Acc].

put_uint32(Num, V, !B) :-
    ( if V = 0u32 then
        true                                    % proto3: omit the default
    else
        put_tag(Num, wt_varint, !B),
        put_varint(uint32.cast_to_uint64(V), !B)
    ).

put_uint64(Num, V, !B) :-
    ( if V = 0u64 then
        true
    else
        put_tag(Num, wt_varint, !B),
        put_varint(V, !B)
    ).

put_uint64_always(Num, V, !B) :-
    put_tag(Num, wt_varint, !B),
    put_varint(V, !B).

put_bool(Num, Bool, !B) :-
    (
        Bool = no                               % proto3: false is the default
    ;
        Bool = yes,
        put_tag(Num, wt_varint, !B),
        put_varint(1u64, !B)
    ).

put_int32(Num, V, !B) :-
    ( if V = 0 then
        true
    else
        put_tag(Num, wt_varint, !B),
        put_varint(uint64.cast_from_int(V), !B)
    ).

put_int64(Num, V, !B) :-
    ( if V = 0i64 then
        true
    else
        % Reinterpreted, so a negative writes its ten-byte two's complement.
        put_tag(Num, wt_varint, !B),
        put_varint(uint64.cast_from_int64(V), !B)
    ).

put_double(Num, F, !B) :-
    % `float64_bits_string` renders the bits as a signed decimal.
    i64.from_decimal(float.float64_bits_string(F), Signed),
    % Omits +0.0 on the bit pattern: -0.0 unifies with 0.0, and is written.
    ( if Signed = 0i64 then
        true
    else
        put_tag(Num, wt_fixed64, !B),
        put_fixed64(uint64.cast_from_int64(Signed), !B)
    ).

put_bool_always(Num, Bool, !B) :-
    put_tag(Num, wt_varint, !B),
    ( Bool = yes, put_varint(1u64, !B)
    ; Bool = no, put_varint(0u64, !B)
    ).

put_int64_always(Num, V, !B) :-
    put_tag(Num, wt_varint, !B),
    put_varint(uint64.cast_from_int64(V), !B).

put_double_always(Num, F, !B) :-
    i64.from_decimal(float.float64_bits_string(F), Signed),
    put_tag(Num, wt_fixed64, !B),
    put_fixed64(uint64.cast_from_int64(Signed), !B).

:- pred put_fixed64(uint64::in, builder::in, builder::out) is det.

put_fixed64(V, !B) :-
    put_fixed_loop(V, 8, !B).

:- pred put_fixed_loop(uint64::in, int::in, builder::in, builder::out) is det.

put_fixed_loop(V, N, !B) :-
    ( if N =< 0 then
        true
    else
        put_byte(uint8.cast_from_int(uint64.cast_to_int(V /\ 0xFFu64)), !B),
        put_fixed_loop(V >> 8, N - 1, !B)
    ).

%-----------------------------------------------------------------------------%
% A buffer written in place
%-----------------------------------------------------------------------------%

    % The buffer is its bitmap alone, so a write allocates nothing: the first
    % `header` bytes hold the count of bytes written, least significant first,
    % and the bytes written follow them. The bitmap's size less `header` is the
    % capacity.
    %
:- type wbuf
    --->    wbuf(bitmap).

:- type message_mark
    --->    message_mark(int).          % the length byte's position

:- func header = int.

header = 8.

    % The capacity before the first doubling.
    %
:- func initial_capacity = int.

initial_capacity = 4096.

init_wbuf = wbuf(bitmap.init((header + initial_capacity) * 8)).

wbuf_length(wbuf(BM)) = count(BM).

    % The bytes written are moved down over the count, in place, and the
    % bitmap is cut to them without a copy.
    %
wbuf_bitmap(wbuf(BM0)) = BM :-
    N = count(BM0),
    move_down(0, N, BM0, BM1),
    BM = bitmap.shrink_without_copying(BM1, N * 8).

:- func count(bitmap) = int.

count(BM) = count_from(BM, header - 1, 0).

:- func count_from(bitmap, int, int) = int.

count_from(BM, I, Acc) =
    ( if I < 0 then
        Acc
    else
        count_from(BM, I - 1, (Acc << 8) \/ uint8.cast_to_int(
            bitmap.get_uint8(BM, I)))
    ).

:- pred set_count(int::in, bitmap::bitmap_di, bitmap::bitmap_uo) is det.

set_count(N, !BM) :-
    set_count_from(0, N, !BM).

:- pred set_count_from(int::in, int::in, bitmap::bitmap_di, bitmap::bitmap_uo)
    is det.

set_count_from(I, N, !BM) :-
    ( if I >= header then
        true
    else
        bitmap.set_uint8(I, uint8.cast_from_int(N /\ 0xFF), !BM),
        set_count_from(I + 1, N >> 8, !BM)
    ).

    % Each of the `N` bytes written, from the first, `header` places down.
    %
:- pred move_down(int::in, int::in, bitmap::bitmap_di, bitmap::bitmap_uo)
    is det.

move_down(I, N, !BM) :-
    ( if I >= N then
        true
    else
        Byte = bitmap.get_uint8(!.BM, header + I),
        bitmap.set_uint8(I, Byte, !BM),
        move_down(I + 1, N, !BM)
    ).

    % Room for `More` bytes past the `N` written: the capacity doubles, or grows
    % to what is asked where that is more.
    %
:- pred ensure(int::in, int::out, wbuf::wbuf_di, wbuf::wbuf_uo) is det.

ensure(More, N, wbuf(BM0), wbuf(BM)) :-
    N = count(BM0),
    Cap = bitmap.det_num_bytes(BM0) - header,
    ( if N + More =< Cap then
        BM = BM0
    else
        BM = bitmap.resize(BM0, (header + int.max(2 * Cap, N + More)) * 8, no)
    ).

wbuf_put_byte(Byte, !W) :-
    ensure(1, N, !W),
    !.W = wbuf(BM0),
    bitmap.set_uint8(header + N, Byte, BM0, BM1),
    set_count(N + 1, BM1, BM),
    !:W = wbuf(BM).

wbuf_put_bytes(Bytes, !W) :-
    ensure(list.length(Bytes), N0, !W),
    !.W = wbuf(BM0),
    fill_forward(Bytes, header + N0, End, BM0, BM1),
    set_count(End - header, BM1, BM),
    !:W = wbuf(BM).

wbuf_put_varint(V, !W) :-
    ensure(varint_size(V), N0, !W),
    !.W = wbuf(BM0),
    fill_varint(V, header + N0, End, BM0, BM1),
    set_count(End - header, BM1, BM),
    !:W = wbuf(BM).

    % How many bytes `put_varint` writes for `V`.
    %
:- func varint_size(uint64) = int.

varint_size(V) = ( if V < 0x80u64 then 1 else 1 + varint_size(V >> 7) ).

    % `V`'s varint bytes, as `put_varint` writes them, into the bitmap at `Pos`;
    % `End` is the position past them.
    %
:- pred fill_varint(uint64::in, int::in, int::out,
                    bitmap::bitmap_di, bitmap::bitmap_uo) is det.

fill_varint(V, Pos, End, !BM) :-
    ( if V < 0x80u64 then
        bitmap.set_uint8(Pos, uint8.cast_from_int(uint64.cast_to_int(V)), !BM),
        End = Pos + 1
    else
        bitmap.set_uint8(Pos, uint8.cast_from_int(uint64.cast_to_int(
            (V /\ 0x7Fu64) \/ 0x80u64)), !BM),
        fill_varint(V >> 7, Pos + 1, End, !BM)
    ).

wbuf_put_tag(Num, WT, !W) :-
    wire_type_code(WT, Code),
    wbuf_put_varint((uint32.cast_to_uint64(Num) << 3) \/ Code, !W).

wbuf_put_delimited(Num, Bytes, !W) :-
    wbuf_put_tag(Num, wt_len, !W),
    wbuf_put_varint(uint64.cast_from_int(list.length(Bytes)), !W),
    wbuf_put_bytes(Bytes, !W).

wbuf_put_string(Num, S, !W) :-
    ( if S = "" then true else wbuf_put_string_always(Num, S, !W) ).

    % The UTF-8 code units, as `put_string_always` writes them: a well-formed
    % string a code point at a time, straight into the buffer, and any other
    % through its code unit list.
    %
wbuf_put_string_always(Num, S, !W) :-
    N = string.count_utf8_code_units(S),
    wbuf_put_tag(Num, wt_len, !W),
    wbuf_put_varint(uint64.cast_from_int(N), !W),
    wbuf_put_text(S, N, !W).

wbuf_put_strings(Num, Ss, !W) :-
    N = list.foldl((func(S, Acc) = Acc + string.count_utf8_code_units(S)),
        Ss, 0),
    ( if N = 0 then
        true
    else
        wbuf_put_tag(Num, wt_len, !W),
        wbuf_put_varint(uint64.cast_from_int(N), !W),
        list.foldl(
            ( pred(S::in, W0::wbuf_di, W1::wbuf_uo) is det :-
                wbuf_put_text(S, string.count_utf8_code_units(S), W0, W1)
            ), Ss, !W)
    ).

    % `S`'s `N` UTF-8 code units, with no tag or length.
    %
:- pred wbuf_put_text(string::in, int::in, wbuf::wbuf_di, wbuf::wbuf_uo)
    is det.

wbuf_put_text(S, N, !W) :-
    ensure(N, Written, !W),
    !.W = wbuf(BM0),
    Pos0 = header + Written,
    ( if
        string.count_code_units(S) = N,
        string.is_well_formed(S)
    then
        string.foldl2(fill_code_point, S, Pos0, Pos, BM0, BM1)
    else
        string.to_utf8_code_unit_list(S, Codes),
        fill_forward(list.map(uint8.cast_from_int, Codes), Pos0, Pos, BM0, BM1)
    ),
    ( if Pos = Pos0 + N then
        set_count(Written + N, BM1, BM),
        !:W = wbuf(BM)
    else
        unexpected($pred, "a string's UTF-8 is not its UTF-8 code unit count")
    ).

wbuf_put_uint32(Num, V, !W) :-
    ( if V = 0u32 then
        true
    else
        wbuf_put_tag(Num, wt_varint, !W),
        wbuf_put_varint(uint32.cast_to_uint64(V), !W)
    ).

wbuf_put_uint64(Num, V, !W) :-
    ( if V = 0u64 then
        true
    else
        wbuf_put_tag(Num, wt_varint, !W),
        wbuf_put_varint(V, !W)
    ).

wbuf_put_uint64_always(Num, V, !W) :-
    wbuf_put_tag(Num, wt_varint, !W),
    wbuf_put_varint(V, !W).

wbuf_put_bool(Num, Bool, !W) :-
    (
        Bool = no
    ;
        Bool = yes,
        wbuf_put_tag(Num, wt_varint, !W),
        wbuf_put_varint(1u64, !W)
    ).

wbuf_put_bool_always(Num, Bool, !W) :-
    wbuf_put_tag(Num, wt_varint, !W),
    ( Bool = yes, wbuf_put_varint(1u64, !W)
    ; Bool = no, wbuf_put_varint(0u64, !W)
    ).

wbuf_put_int32(Num, V, !W) :-
    ( if V = 0 then
        true
    else
        wbuf_put_tag(Num, wt_varint, !W),
        wbuf_put_varint(uint64.cast_from_int(V), !W)
    ).

wbuf_put_int64(Num, V, !W) :-
    ( if V = 0i64 then
        true
    else
        wbuf_put_tag(Num, wt_varint, !W),
        wbuf_put_varint(uint64.cast_from_int64(V), !W)
    ).

wbuf_put_int64_always(Num, V, !W) :-
    wbuf_put_tag(Num, wt_varint, !W),
    wbuf_put_varint(uint64.cast_from_int64(V), !W).

    % Omits +0.0 on the bit pattern, as `put_double` does: -0.0 is written.
    %
wbuf_put_double(Num, F, !W) :-
    Bits = bits_of_float(F),
    ( if Bits = 0u64 then
        true
    else
        wbuf_put_tag(Num, wt_fixed64, !W),
        wbuf_put_fixed64(Bits, !W)
    ).

wbuf_put_double_always(Num, F, !W) :-
    wbuf_put_tag(Num, wt_fixed64, !W),
    wbuf_put_fixed64(bits_of_float(F), !W).

    % `put_fixed64`'s bytes: the eight, least significant first.
    %
:- pred wbuf_put_fixed64(uint64::in, wbuf::wbuf_di, wbuf::wbuf_uo) is det.

wbuf_put_fixed64(V, !W) :-
    ensure(8, N0, !W),
    !.W = wbuf(BM0),
    fill_fixed(V, 8, header + N0, BM0, BM1),
    set_count(N0 + 8, BM1, BM),
    !:W = wbuf(BM).

:- pred fill_fixed(uint64::in, int::in, int::in,
                   bitmap::bitmap_di, bitmap::bitmap_uo) is det.

fill_fixed(V, N, Pos, !BM) :-
    ( if N =< 0 then
        true
    else
        bitmap.set_uint8(Pos,
            uint8.cast_from_int(uint64.cast_to_int(V /\ 0xFFu64)), !BM),
        fill_fixed(V >> 8, N - 1, Pos + 1, !BM)
    ).

wbuf_put_builder(B, !W) :-
    Len = B ^ b_len,
    ensure(Len, N0, !W),
    !.W = wbuf(BM0),
    fill_chunks(cord.list(sealed(B)), header + N0, BM0, BM1),
    set_count(N0 + Len, BM1, BM),
    !:W = wbuf(BM).

wbuf_put_message(Num, Body, !W) :-
    wbuf_put_tag(Num, wt_len, !W),
    wbuf_put_varint(uint64.cast_from_int(builder_length(Body)), !W),
    wbuf_put_builder(Body, !W).

begin_message(Num, message_mark(Mark), !W) :-
    wbuf_put_tag(Num, wt_len, !W),
    Mark = wbuf_length(!.W),
    wbuf_put_byte(0u8, !W).

    % The body's length into the byte `begin_message` left. A length past 127
    % needs more bytes than that one, so the body moves up by the difference
    % first, from its last byte down.
    %
end_message(message_mark(Mark), !W) :-
    Len = uint64.cast_from_int(wbuf_length(!.W) - Mark - 1),
    Extra = varint_size(Len) - 1,
    ensure(Extra, N0, !W),
    !.W = wbuf(BM0),
    move_up(header + N0 - 1, header + Mark + 1, Extra, BM0, BM1),
    fill_varint(Len, header + Mark, _, BM1, BM2),
    set_count(N0 + Extra, BM2, BM),
    !:W = wbuf(BM).

    % The bytes from `I` down to `Lo`, each `K` places up.
    %
:- pred move_up(int::in, int::in, int::in,
                bitmap::bitmap_di, bitmap::bitmap_uo) is det.

move_up(I, Lo, K, !BM) :-
    ( if K = 0 ; I < Lo then
        true
    else
        Byte = bitmap.get_uint8(!.BM, I),
        bitmap.set_uint8(I + K, Byte, !BM),
        move_up(I - 1, Lo, K, !BM)
    ).

wbuf_overwrite(Pos, Bytes, !W) :-
    !.W = wbuf(BM0),
    fill_forward(Bytes, header + Pos, _, BM0, BM),
    !:W = wbuf(BM).

%-----------------------------------------------------------------------------%
