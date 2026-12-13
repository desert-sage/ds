%-----------------------------------------------------------------------------%
% SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
% SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
% ds.atom -- the unified atom registry and the frame walk.
%
% Generated in part: edit ds.atom.m.in, not ds.atom.m. Constructors, wire numbers
% and message names come from `proto/atom.proto`, written in by the atom
% extractor.
%
% A field number is an atom's identity and nothing else [RFCS.16.1]. One with no
% registry entry names no member of `Atom`'s oneof, and the reader that meets it
% refuses the frame [RFCS.19.3].
%-----------------------------------------------------------------------------%

:- module ds.atom.
:- interface.

:- import_module ds.wire.

%-----------------------------------------------------------------------------%
% The registry
%-----------------------------------------------------------------------------%

    % `at_` and the body message in snake case.
    %
:- type atom_id
% BEGIN GENERATED constructors
    --->    at_fact_assert                      % 1     FactAssert
    ;       at_fact_retract                     % 2     FactRetract
    ;       at_clock_advance                    % 3     ClockAdvance
    ;       at_pump_boundary                    % 4     PumpBoundary
    ;       at_external_assert                  % 5     ExternalAssert
    ;       at_cache_seed                       % 6     CacheSeed
    ;       at_realtime_contract                % 128   RealtimeContract
    ;       at_series_backend_interval_pulse    % 129   SeriesBackendIntervalPulse
    ;       at_series_backend_numeric_integral  % 130   SeriesBackendNumericIntegral
    ;       at_initial_fact                     % 131   InitialFact
    ;       at_initial_cache_seed               % 132   InitialCacheSeed
    ;       at_schema_def                       % 256   SchemaDef
    ;       at_slot                             % 257   Slot
    ;       at_stream_header                    % 258   StreamHeader
    ;       at_rule_fire_annotation             % 261   RuleFireAnnotation
    ;       at_call_issued                      % 262   CallIssued
    ;       at_dsc_header                       % 263   DscHeader
    ;       at_dialect_info                     % 264   DialectInfo
    ;       at_capability_info                  % 265   CapabilityInfo
    ;       at_ds_source                        % 267   DsSource
    ;       at_alpha_node                       % 268   AlphaNode
    ;       at_beta_node                        % 269   BetaNode
    ;       at_terminal_node                    % 270   TerminalNode
    ;       at_oracle_activated                 % 287   OracleActivated
    ;       at_oracle_emit                      % 288   OracleEmit
    ;       at_oracle_publish                   % 289   OraclePublish
    ;       at_oracle_call                      % 290   OracleCall
    ;       at_oracle_cache_set                 % 291   OracleCacheSet
    ;       at_oracle_cache_delete              % 292   OracleCacheDelete
    ;       at_oracle_log                       % 294   OracleLog
    ;       at_oracle_retract                   % 296   OracleRetract
    ;       at_oracle_working_memory            % 297   OracleWorkingMemory
    ;       at_compiled_code                    % 298   CompiledCode
    ;       at_schema_logical                   % 299   SchemaLogical
    ;       at_schema_ttl                       % 300   SchemaTtl
    ;       at_hydration                        % 301   Hydration
    ;       at_schema_source                    % 302   SchemaSource
    ;       at_line_span                        % 303   LineSpan
    ;       at_doc_string                       % 304   DocString
    ;       at_rule_cooldown                    % 307   RuleCooldown
    ;       at_rule_source                      % 309   RuleSource
    ;       at_rule_debug_name                  % 310   RuleDebugName
    ;       at_service_def                      % 311   ServiceDef
    ;       at_series_backend_welford_ewma      % 312   SeriesBackendWelfordEwma
    ;       at_series_backend_ring_buffer       % 313   SeriesBackendRingBuffer
    ;       at_series_backend_monotonic_deque   % 314   SeriesBackendMonotonicDeque
    ;       at_series_backend_fifo_deque        % 315   SeriesBackendFifoDeque
    ;       at_series_backend_reservoir         % 316   SeriesBackendReservoir
    ;       at_test_case                        % 317   TestCase
    ;       at_test_fact                        % 318   TestFact
    ;       at_test_cache_seed                  % 319   TestCacheSeed
    ;       at_test_response                    % 320   TestResponse
    ;       at_test_reply                       % 321   TestReply
    ;       at_oracle_exclusive                 % 324   OracleExclusive
    ;       at_computation_error                % 325   ComputationError
    ;       at_fact_emit                        % 326   FactEmit
    ;       at_fact_withdraw                    % 327   FactWithdraw
    ;       at_type_error                       % 328   TypeError
    ;       at_bounds_error                     % 329   BoundsError
    ;       at_engine_error                     % 330   EngineError
    ;       at_fact_publish.                    % 331   FactPublish
% END GENERATED constructors

:- pred atom_of_field(uint32::in, atom_id::out) is semidet.
:- func atom_field(atom_id) = uint32.

:- func atom_message(atom_id) = string.

%-----------------------------------------------------------------------------%
% Framing
%-----------------------------------------------------------------------------%

    % Decided by the first atom's field number [RFCS.19.4]. A self-contained
    % bundle opens with `DscHeader` like a lean `.dsc`: telling those apart takes
    % a walk of the frames to `StreamHeader`.
    %
:- type container
    --->    container_dsc           % opens with DscHeader = 263
    ;       container_stream.       % opens with StreamHeader = 258

:- pred container_of(atom_id::in, container::out) is semidet.

    % The containers an atom may stand in ([RFCS.17.1]): the census's
    % `Container-legality` column ([RDSC.7.1], [RFCS.3.1]), one row per atom,
    % which the registries gate holds to the census.
    %
:- type legality
    --->    legal_dsc
    ;       legal_stream
    ;       legal_both.

:- func atom_legality(atom_id) = legality.

:- pred legal_in(atom_id::in, container::in) is semidet.

:- type frame
    --->    frame(
                fr_atom   :: atom_ref,
                fr_body   :: reader,
                fr_offset :: int        % where the outer frame began
            ).

    % The walk frames and judges no number. `unknown` is a field number with
    % no registry entry, which the reader refuses [RFCS.19.3].
    %
:- type atom_ref
    --->    known(atom_id)
    ;       unknown(uint32).

:- type frame_result
    --->    fr_ok(frame)
    ;       fr_eof
    ;       fr_error(atom_error, int).      % the byte offset ([RDSC.11.2])

:- type atom_error
    --->    ae_wire(wire_error)
            % The outer frame: `we_truncated` is the bytes running out, which a
            % stream reader takes as a tail still arriving.

    ;       ae_body(wire_error)
            % Inside a frame whose length was satisfied ([RDSC.11.1]): more bytes
            % cannot repair it.

    ;       ae_bad_outer_tag(uint32)
    ;       ae_bad_inner_type
    ;       ae_empty_atom.
            % [RFCS.19.3]: valid protobuf with no `oneof` member set.

:- pred next_frame(frame_result::out, reader::in, reader::out) is det.

%-----------------------------------------------------------------------------%
:- implementation.

:- import_module int.
:- import_module uint32.
:- import_module uint8.

%-----------------------------------------------------------------------------%

atom_of_field(N, A) :- wire(A, N).

atom_field(A) = N :- wire(A, N).

:- pred wire(atom_id, uint32).
:- mode wire(in, out) is det.
:- mode wire(out, in) is semidet.
:- mode wire(out, out) is multi.

% BEGIN GENERATED wire
wire(at_fact_assert,                         1u32).
wire(at_fact_retract,                        2u32).
wire(at_clock_advance,                       3u32).
wire(at_pump_boundary,                       4u32).
wire(at_external_assert,                     5u32).
wire(at_cache_seed,                          6u32).
wire(at_realtime_contract,                 128u32).
wire(at_series_backend_interval_pulse,     129u32).
wire(at_series_backend_numeric_integral,   130u32).
wire(at_initial_fact,                      131u32).
wire(at_initial_cache_seed,                132u32).
wire(at_schema_def,                        256u32).
wire(at_slot,                              257u32).
wire(at_stream_header,                     258u32).
wire(at_rule_fire_annotation,              261u32).
wire(at_call_issued,                       262u32).
wire(at_dsc_header,                        263u32).
wire(at_dialect_info,                      264u32).
wire(at_capability_info,                   265u32).
wire(at_ds_source,                         267u32).
wire(at_alpha_node,                        268u32).
wire(at_beta_node,                         269u32).
wire(at_terminal_node,                     270u32).
wire(at_oracle_activated,                  287u32).
wire(at_oracle_emit,                       288u32).
wire(at_oracle_publish,                    289u32).
wire(at_oracle_call,                       290u32).
wire(at_oracle_cache_set,                  291u32).
wire(at_oracle_cache_delete,               292u32).
wire(at_oracle_log,                        294u32).
wire(at_oracle_retract,                    296u32).
wire(at_oracle_working_memory,             297u32).
wire(at_compiled_code,                     298u32).
wire(at_schema_logical,                    299u32).
wire(at_schema_ttl,                        300u32).
wire(at_hydration,                         301u32).
wire(at_schema_source,                     302u32).
wire(at_line_span,                         303u32).
wire(at_doc_string,                        304u32).
wire(at_rule_cooldown,                     307u32).
wire(at_rule_source,                       309u32).
wire(at_rule_debug_name,                   310u32).
wire(at_service_def,                       311u32).
wire(at_series_backend_welford_ewma,       312u32).
wire(at_series_backend_ring_buffer,        313u32).
wire(at_series_backend_monotonic_deque,    314u32).
wire(at_series_backend_fifo_deque,         315u32).
wire(at_series_backend_reservoir,          316u32).
wire(at_test_case,                         317u32).
wire(at_test_fact,                         318u32).
wire(at_test_cache_seed,                   319u32).
wire(at_test_response,                     320u32).
wire(at_test_reply,                        321u32).
wire(at_oracle_exclusive,                  324u32).
wire(at_computation_error,                 325u32).
wire(at_fact_emit,                         326u32).
wire(at_fact_withdraw,                     327u32).
wire(at_type_error,                        328u32).
wire(at_bounds_error,                      329u32).
wire(at_engine_error,                      330u32).
wire(at_fact_publish,                      331u32).
% END GENERATED wire

% BEGIN GENERATED message
atom_message(at_fact_assert)                     = "FactAssert".
atom_message(at_fact_retract)                    = "FactRetract".
atom_message(at_clock_advance)                   = "ClockAdvance".
atom_message(at_pump_boundary)                   = "PumpBoundary".
atom_message(at_external_assert)                 = "ExternalAssert".
atom_message(at_cache_seed)                      = "CacheSeed".
atom_message(at_realtime_contract)               = "RealtimeContract".
atom_message(at_series_backend_interval_pulse)   = "SeriesBackendIntervalPulse".
atom_message(at_series_backend_numeric_integral) = "SeriesBackendNumericIntegral".
atom_message(at_initial_fact)                    = "InitialFact".
atom_message(at_initial_cache_seed)              = "InitialCacheSeed".
atom_message(at_schema_def)                      = "SchemaDef".
atom_message(at_slot)                            = "Slot".
atom_message(at_stream_header)                   = "StreamHeader".
atom_message(at_rule_fire_annotation)            = "RuleFireAnnotation".
atom_message(at_call_issued)                     = "CallIssued".
atom_message(at_dsc_header)                      = "DscHeader".
atom_message(at_dialect_info)                    = "DialectInfo".
atom_message(at_capability_info)                 = "CapabilityInfo".
atom_message(at_ds_source)                       = "DsSource".
atom_message(at_alpha_node)                      = "AlphaNode".
atom_message(at_beta_node)                       = "BetaNode".
atom_message(at_terminal_node)                   = "TerminalNode".
atom_message(at_oracle_activated)                = "OracleActivated".
atom_message(at_oracle_emit)                     = "OracleEmit".
atom_message(at_oracle_publish)                  = "OraclePublish".
atom_message(at_oracle_call)                     = "OracleCall".
atom_message(at_oracle_cache_set)                = "OracleCacheSet".
atom_message(at_oracle_cache_delete)             = "OracleCacheDelete".
atom_message(at_oracle_log)                      = "OracleLog".
atom_message(at_oracle_retract)                  = "OracleRetract".
atom_message(at_oracle_working_memory)           = "OracleWorkingMemory".
atom_message(at_compiled_code)                   = "CompiledCode".
atom_message(at_schema_logical)                  = "SchemaLogical".
atom_message(at_schema_ttl)                      = "SchemaTtl".
atom_message(at_hydration)                       = "Hydration".
atom_message(at_schema_source)                   = "SchemaSource".
atom_message(at_line_span)                       = "LineSpan".
atom_message(at_doc_string)                      = "DocString".
atom_message(at_rule_cooldown)                   = "RuleCooldown".
atom_message(at_rule_source)                     = "RuleSource".
atom_message(at_rule_debug_name)                 = "RuleDebugName".
atom_message(at_service_def)                     = "ServiceDef".
atom_message(at_series_backend_welford_ewma)     = "SeriesBackendWelfordEwma".
atom_message(at_series_backend_ring_buffer)      = "SeriesBackendRingBuffer".
atom_message(at_series_backend_monotonic_deque)  = "SeriesBackendMonotonicDeque".
atom_message(at_series_backend_fifo_deque)       = "SeriesBackendFifoDeque".
atom_message(at_series_backend_reservoir)        = "SeriesBackendReservoir".
atom_message(at_test_case)                       = "TestCase".
atom_message(at_test_fact)                       = "TestFact".
atom_message(at_test_cache_seed)                 = "TestCacheSeed".
atom_message(at_test_response)                   = "TestResponse".
atom_message(at_test_reply)                      = "TestReply".
atom_message(at_oracle_exclusive)                = "OracleExclusive".
atom_message(at_computation_error)               = "ComputationError".
atom_message(at_fact_emit)                       = "FactEmit".
atom_message(at_fact_withdraw)                   = "FactWithdraw".
atom_message(at_type_error)                      = "TypeError".
atom_message(at_bounds_error)                    = "BoundsError".
atom_message(at_engine_error)                    = "EngineError".
atom_message(at_fact_publish)                    = "FactPublish".
% END GENERATED message

%-----------------------------------------------------------------------------%

container_of(at_dsc_header, container_dsc).
container_of(at_stream_header, container_stream).

legal_in(A, C) :-
    L = atom_legality(A),
    (
        C = container_dsc,
        ( L = legal_dsc ; L = legal_both )
    ;
        C = container_stream,
        ( L = legal_stream ; L = legal_both )
    ).

atom_legality(at_fact_assert) = legal_stream.
atom_legality(at_fact_retract) = legal_stream.
atom_legality(at_clock_advance) = legal_stream.
atom_legality(at_pump_boundary) = legal_stream.
atom_legality(at_external_assert) = legal_stream.
atom_legality(at_cache_seed) = legal_stream.
atom_legality(at_realtime_contract) = legal_dsc.
atom_legality(at_series_backend_interval_pulse) = legal_dsc.
atom_legality(at_series_backend_numeric_integral) = legal_dsc.
atom_legality(at_initial_fact) = legal_dsc.
atom_legality(at_initial_cache_seed) = legal_dsc.
atom_legality(at_schema_def) = legal_both.
atom_legality(at_slot) = legal_both.
atom_legality(at_stream_header) = legal_stream.
atom_legality(at_rule_fire_annotation) = legal_stream.
atom_legality(at_call_issued) = legal_stream.
atom_legality(at_dsc_header) = legal_dsc.
atom_legality(at_dialect_info) = legal_dsc.
atom_legality(at_capability_info) = legal_dsc.
atom_legality(at_ds_source) = legal_dsc.
atom_legality(at_alpha_node) = legal_dsc.
atom_legality(at_beta_node) = legal_dsc.
atom_legality(at_terminal_node) = legal_dsc.
atom_legality(at_oracle_activated) = legal_dsc.
atom_legality(at_oracle_emit) = legal_dsc.
atom_legality(at_oracle_publish) = legal_dsc.
atom_legality(at_oracle_call) = legal_dsc.
atom_legality(at_oracle_cache_set) = legal_dsc.
atom_legality(at_oracle_cache_delete) = legal_dsc.
atom_legality(at_oracle_log) = legal_dsc.
atom_legality(at_oracle_retract) = legal_dsc.
atom_legality(at_oracle_working_memory) = legal_dsc.
atom_legality(at_compiled_code) = legal_dsc.
atom_legality(at_schema_logical) = legal_dsc.
atom_legality(at_schema_ttl) = legal_dsc.
atom_legality(at_hydration) = legal_dsc.
atom_legality(at_schema_source) = legal_dsc.
atom_legality(at_line_span) = legal_dsc.
atom_legality(at_doc_string) = legal_dsc.
atom_legality(at_rule_cooldown) = legal_dsc.
atom_legality(at_rule_source) = legal_dsc.
atom_legality(at_rule_debug_name) = legal_dsc.
atom_legality(at_service_def) = legal_dsc.
atom_legality(at_series_backend_welford_ewma) = legal_dsc.
atom_legality(at_series_backend_ring_buffer) = legal_dsc.
atom_legality(at_series_backend_monotonic_deque) = legal_dsc.
atom_legality(at_series_backend_fifo_deque) = legal_dsc.
atom_legality(at_series_backend_reservoir) = legal_dsc.
atom_legality(at_test_case) = legal_dsc.
atom_legality(at_test_fact) = legal_dsc.
atom_legality(at_test_cache_seed) = legal_dsc.
atom_legality(at_test_response) = legal_dsc.
atom_legality(at_test_reply) = legal_dsc.
atom_legality(at_oracle_exclusive) = legal_dsc.
atom_legality(at_computation_error) = legal_stream.
atom_legality(at_fact_emit) = legal_stream.
atom_legality(at_fact_withdraw) = legal_stream.
atom_legality(at_type_error) = legal_stream.
atom_legality(at_bounds_error) = legal_stream.
atom_legality(at_engine_error) = legal_stream.
atom_legality(at_fact_publish) = legal_stream.

%-----------------------------------------------------------------------------%

:- func outer_field = uint32.

outer_field = 1u32.

next_frame(Result, !R) :-
    Offset = position(!.R),
    ( if at_end(!.R) then
        Result = fr_eof
    else if
        % Judged before the tag is read as a varint [RDSC.11.1], so a trailing
        % 0xFF is malformed rather than a varint still arriving.
        peek_byte(!.R, First),
        First \= 0x0Au8
    then
        Result = fr_error(ae_bad_outer_tag(uint32.cast_from_int(
            uint8.cast_to_int(First) >> 3)), Offset)
    else
        read_tag(TagResult, !R),
        (
            TagResult = error(E),
            Result = fr_error(ae_wire(E), Offset)
        ;
            TagResult = ok({Field, Type}),
            ( if Field \= outer_field then
                Result = fr_error(ae_bad_outer_tag(Field), Offset)
            else if Type \= wt_len then
                Result = fr_error(ae_bad_outer_tag(Field), Offset)
            else
                read_delimited(OuterResult, !R),
                (
                    OuterResult = error(E2),
                    Result = fr_error(ae_wire(E2), Offset)
                ;
                    OuterResult = ok(Atom),
                    Result = decode_atom(Atom, Offset)
                )
            )
        )
    ).

:- func decode_atom(reader, int) = frame_result.

decode_atom(Atom0, Offset) = Result :-
    ( if at_end(Atom0) then
        Result = fr_error(ae_empty_atom, Offset)
    else
        read_tag(TagResult, Atom0, Atom1),
        (
            TagResult = error(E),
            Result = fr_error(ae_body(E), Offset)
        ;
            TagResult = ok({Field, Type}),
            ( if Type \= wt_len then
                Result = fr_error(ae_bad_inner_type, Offset)
            else
                read_delimited(BodyResult, Atom1, _Atom2),
                (
                    BodyResult = error(E2),
                    Result = fr_error(ae_body(E2), Offset)
                ;
                    BodyResult = ok(Body),
                    ( if atom_of_field(Field, A) then
                        Result = fr_ok(frame(known(A), Body, Offset))
                    else
                        % The caller refuses it [RFCS.19.3].
                        Result = fr_ok(frame(unknown(Field), Body, Offset))
                    )
                )
            )
        )
    ).

%-----------------------------------------------------------------------------%
