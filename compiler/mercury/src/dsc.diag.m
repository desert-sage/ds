% SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
% SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
%-----------------------------------------------------------------------------%
% dsc.diag -- the compiler's diagnostics: the carrier and its constructors.
%
% The `DS_VALIDATE_*` set is `dsc.validate_codes`, generated from
% `specs/registry/validate.ebnf`; the `DS_LEX_*` and `DS_PARSE_*` set is
% `dsc.parse_codes`, generated from `specs/registry/parse.ebnf` ([RCLI.5.4]).
% Codes are pinned; wordings are free. A live code may be raised nowhere yet.
%-----------------------------------------------------------------------------%
:- module dsc.diag.
:- interface.
:- import_module dsc.parse_codes.
:- import_module dsc.token.
:- import_module dsc.validate_codes.
:- import_module list.
:- import_module maybe.
:- import_module string.
%-----------------------------------------------------------------------------%
% The carrier
%-----------------------------------------------------------------------------%

    % A property of the emission, not of the code.
    %
    %@helper
:- type severity
    --->    sev_error
    ;       sev_warning.

    %@helper
:- type related
    --->    related(
                rel_pos     :: pos,
                rel_message :: string
            ).

    %@helper
:- type diag_code
    --->    dc_validate(ds_validate)
    ;       dc_front(ds_front).

    %@helper
:- func code_name(diag_code) = string.

    %@helper
:- type diagnostic
    --->    diagnostic(
                dg_code     :: diag_code,
                dg_severity :: severity,
                dg_pos      :: pos,
                dg_end      :: maybe(pos),
                    % Where the offending text ends, exclusive, when known.
                    % `no` renders as one caret.
                dg_message  :: string,
                dg_related  :: list(related),
                dg_hint     :: maybe(string),
                dg_file     :: maybe(string)
                    % The file the diagnostic is in, when it is not the input
                    % ([RCLI.1.9]). Its related spans are in the same file.
            ).

    %@helper
:- func error_at(ds_validate, pos, string) = diagnostic.

    %@helper
:- func warning_at(ds_validate, pos, string) = diagnostic.

    %@helper
:- func error_with(ds_validate, pos, string, pos, string) = diagnostic.

    %@helper
:- func with_hint(diagnostic, string) = diagnostic.

    %@helper
:- func with_end(diagnostic, pos) = diagnostic.

    % Sets `dg_file`, unless the diagnostic already names one.
    %
    %@spec [RCLI.1.9]
:- func rcli_1_9_in_file(string, diagnostic) = diagnostic.

    %@helper
:- func front_error_at(ds_front, pos, string) = diagnostic.

    % The candidate a misspelt name is a slip for, for a "did you mean" hint:
    % the first, in sorted order, one edit away (one character replaced,
    % inserted or dropped) or one swap of adjacent characters away, as `ds`'s
    % command line reads a slip for a subcommand. `no` when none is, or the
    % name is itself a candidate.
    %
    %@helper
:- func near_miss(string, list(string)) = maybe(string).

%-----------------------------------------------------------------------------%
:- implementation.
%-----------------------------------------------------------------------------%

:- import_module char.

error_at(Code, Pos, Message) =
    diagnostic(dc_validate(Code), sev_error, Pos, no, Message, [], no, no).

warning_at(Code, Pos, Message) =
    diagnostic(dc_validate(Code), sev_warning, Pos, no, Message, [], no, no).

error_with(Code, Pos, Message, RelPos, RelMessage) =
    diagnostic(dc_validate(Code), sev_error, Pos, no, Message,
        [related(RelPos, RelMessage)], no, no).

front_error_at(Code, Pos, Message) =
    diagnostic(dc_front(Code), sev_error, Pos, no, Message, [], no, no).

with_hint(D, Hint) = D ^ dg_hint := yes(Hint).

with_end(D, End) = D ^ dg_end := yes(End).

rcli_1_9_in_file(File, D) =
    ( if D ^ dg_file = yes(_) then D else D ^ dg_file := yes(File) ).

near_miss(Name, Candidates) = Found :-
    Sorted = list.sort_and_remove_dups(Candidates),
    ( if list.member(Name, Sorted) then
        Found = no
    else if
        list.find_first_match(
            ( pred(C::in) is semidet :-
                one_slip(string.to_char_list(Name), string.to_char_list(C))
            ), Sorted, Match)
    then
        Found = yes(Match)
    else
        Found = no
    ).

    % Two distinct spellings one replacement, insertion, deletion or adjacent
    % swap apart.
    %
    %@helper
:- pred one_slip(list(char)::in, list(char)::in) is semidet.

one_slip([], [_]).
one_slip([_], []).
one_slip([X | Xs], [Y | Ys]) :-
    ( if X = Y then
        one_slip(Xs, Ys)
    else
        ( Xs = Ys
        ; Xs = [Y | Ys]
        ; Ys = [X | Xs]
        ; Xs = [Y | Rest], Ys = [X | Rest]
        )
    ).

code_name(dc_validate(Code)) = ds_validate_name(Code).
code_name(dc_front(Code)) = ds_front_name(Code).

%-----------------------------------------------------------------------------%
:- end_module dsc.diag.
%-----------------------------------------------------------------------------%
