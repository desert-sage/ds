% SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
% SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
% GENERATED from specs/registry/parse.ebnf by scripts/spec/gen_ebnf_registry.py. Do not edit.
%
% The compiler's view of the front end's registry ([RCLI.5.4]): one
% constructor per live DS_LEX_* or DS_PARSE_* code, the name without its
% `DS_`, lower-cased.
:- module dsc.parse_codes.
:- interface.

:- type ds_front
    --->    lex_generic
    ;       lex_invalid_identifier
    ;       parse_generic
    ;       parse_bad_escape
    ;       parse_duplicate_use
    ;       parse_dup_rate_mod
    ;       parse_int_range
    ;       parse_kwarg_modifier_duplicate
    ;       parse_float_range.

:- func ds_front_name(ds_front) = string.
:- func ds_front_code(ds_front) = int.

:- implementation.

ds_front_name(lex_generic) = "DS_LEX_GENERIC".
ds_front_name(lex_invalid_identifier) = "DS_LEX_INVALID_IDENTIFIER".
ds_front_name(parse_generic) = "DS_PARSE_GENERIC".
ds_front_name(parse_bad_escape) = "DS_PARSE_BAD_ESCAPE".
ds_front_name(parse_duplicate_use) = "DS_PARSE_DUPLICATE_USE".
ds_front_name(parse_dup_rate_mod) = "DS_PARSE_DUP_RATE_MOD".
ds_front_name(parse_int_range) = "DS_PARSE_INT_RANGE".
ds_front_name(parse_kwarg_modifier_duplicate) = "DS_PARSE_KWARG_MODIFIER_DUPLICATE".
ds_front_name(parse_float_range) = "DS_PARSE_FLOAT_RANGE".

ds_front_code(lex_generic) = 100.
ds_front_code(lex_invalid_identifier) = 101.
ds_front_code(parse_generic) = 200.
ds_front_code(parse_bad_escape) = 201.
ds_front_code(parse_duplicate_use) = 202.
ds_front_code(parse_dup_rate_mod) = 203.
ds_front_code(parse_int_range) = 204.
ds_front_code(parse_kwarg_modifier_duplicate) = 205.
ds_front_code(parse_float_range) = 206.
