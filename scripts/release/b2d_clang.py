#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""b2d_clang.py — the bits-to-double census's reader of a unit clang compiles.

scripts/release/b2d_census.py reads a unit gcc compiles from its GIMPLE. A
unit whose compiler is clang (armv6hf's clang, wasm32's emcc), C or C++, is
read here, from two things clang writes for the unit's own compile:

- its AST (`-Xclang -ast-dump=json -fsyntax-only`): every expression with
  its type as the source states it. A pointer conversion, a union's member
  and a copy's operands are read as written; the IR's opaque pointers keep
  no such type;
- its IR before any pass (`-S -emit-llvm -g -Xclang -disable-llvm-passes`):
  the functions the unit emits, the census's population as GIMPLE's
  functions are gcc's (the AST holds every inline body a header gives,
  emitted or not), and every NaN the unit spells, folded to a constant, at
  the location its debug information gives.

The sites are b2d_census.py's, by category, subject and detail, so one
judgment judges a unit either reader read. A form this reader does not read
is UNKNOWN, by its AST kind, and never passed over. GIMPLE keeps no
conversion between pointer types, so the gcc reader sees a conversion to a
pointer to void only as a store of its operand into an object of that type:
here too it is a site only where its value is stored so (an assignment, an
initializer, a return, an initializer list's element, through either arm of
a conditional), and never at a call's argument or a comparison.

A C++ unit is read as GIMPLE gives it to the gcc reader:
- its functions are those the IR defines, wherever the AST declares them
  (namespaces, classes, template instances, lambdas), each by its mangled
  name, and a constructor or destructor by any of its variants;
- a reference is a pointer, so an argument bound to one is passed by its
  address, and a method's object is passed as `this`;
- a type is looked up as C++ looks it up, from the scope it is written
  in, and a template instance clang prints without its default
  arguments, or through an alias, is the instance it names;
- a constexpr call the IR names nowhere was evaluated at compile time,
  and is no call;
- a parameterless constexpr function of the C++ library whose body
  returns a NaN (`std::numeric_limits<T>::quiet_NaN()`) is a NaN constant
  at each call, which is where gcc's front end, folding it, puts it.

clang's JSON gives a location's `file` only where it differs from the last
location written, and its `line` only where the file or the line does:
stamp_locations gives every location both, in the order clang wrote them.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import f2u_census as fc  # noqa: E402

REPO = fc.REPO
CensusError = fc.CensusError

Ty = tuple


# ── locations ────────────────────────────────────────────────────────────────

def stamp_locations(root) -> None:
    """Give each bare location (one with `offset` and `col`) its file and
    line as `_file` and `_line`, carried from the last location written."""
    file = line = None
    stack = [root]
    while stack:
        v = stack.pop()
        if isinstance(v, dict):
            if "col" in v and ("offset" in v or "tokLen" in v):
                if "file" in v:
                    file = v["file"]
                if "line" in v:
                    line = v["line"]
                v["_file"], v["_line"] = file, line
            stack.extend(reversed(list(v.values())))
        elif isinstance(v, list):
            stack.extend(reversed(v))


def _bare(loc: dict | None) -> dict | None:
    """A location's expansion point: where a macro's text lands."""
    if not loc:
        return None
    if "expansionLoc" in loc:
        return loc["expansionLoc"]
    return loc if "_file" in loc else None


def where(node: dict) -> tuple[str | None, int, int]:
    """A node's file, line and column: an expression's range's start, a
    declaration's location."""
    loc = _bare((node.get("range") or {}).get("begin")) or _bare(node.get("loc"))
    if loc is None:
        return None, 0, 0
    return loc.get("_file"), int(loc.get("_line") or 0), int(loc.get("col") or 0)


# ── types ────────────────────────────────────────────────────────────────────

_QUALS = {"const", "volatile", "restrict", "__restrict", "__restrict__", "_Atomic"}
_RECORD = re.compile(r"^(?:(?:const|volatile|restrict|_Atomic)\s+)*"
                     r"(?P<tag>struct|union|enum)\s+(?P<name>\([^)]*\)|[A-Za-z_]\w*(?!\w|::))")
# An anonymous record as an older clang prints it desugared, under the
# record that holds it: `struct ds_rete_val::(unnamed at ./rete/val.h:59:9)`.
_NESTED_UNNAMED = re.compile(r"\b(?P<tag>struct|union)\s+[A-Za-z_][\w:]*::"
                             r"\((?:unnamed|anonymous)(?:\s+(?:struct|union))?\s+at\s+"
                             r"(?P<loc>[^)]*)\)")
_VECTOR = re.compile(r"^(?:(?:const|volatile)\s+)*__attribute__\(\(__vector_size__\("
                     r"(?P<n>\d+)\s*\*\s*sizeof\((?P<elt>[^)]+)\)\)\)\)\s*(?P<rest>.*)$")
_INT_WORDS = {"unsigned", "signed", "long", "short", "int", "char", "__int128", "_Bool",
              "bool", "wchar_t", "char8_t", "char16_t", "char32_t"}
_NULLPTR = {"std::nullptr_t", "nullptr_t", "decltype(nullptr)"}
# The declarations C and C++ make a record with, and a function with.
_RECORD_DECLS = {"RecordDecl", "CXXRecordDecl", "ClassTemplateSpecializationDecl"}
FN_KINDS = frozenset({"FunctionDecl", "CXXMethodDecl", "CXXConstructorDecl",
                      "CXXDestructorDecl", "CXXConversionDecl"})
# A member a MemberExpr names that is no data member: no union's member, so
# no access a site is made of.
_NOT_FIELDS = FN_KINDS | {"VarDecl", "EnumConstantDecl"}
_TRAILING = re.compile(r"\s*(?:\*|&&|&|\bconst\b|\bvolatile\b|\brestrict\b|\b__restrict\b)$")


def _declarator(s: str) -> tuple[str, int]:
    """A type's spelling as its base and the pointer and reference
    declarators after it. A C++ reference (`T &`, `T &&`) is passed and
    stored as a pointer to T, as GIMPLE gives it."""
    depth = 0
    while True:
        m = _TRAILING.search(s)
        if m is None or s.endswith(">") or s.endswith(")"):
            return s.strip(), depth
        if m.group(0).strip() in ("*", "&", "&&"):
            depth += 1
        s = s[:m.start()]


def _pointee_consts(s: str, depth: int) -> list[bool]:
    """For a type spelled with `depth` pointer or reference declarators after
    its base, whether each level's pointee is const, innermost first: `const`
    written between the level's declarator and the one before it, outside
    any template's or function's brackets (`const char *const *`)."""
    top, d = [], 0
    for c in s:
        if c in "<(":
            d += 1
        elif c in ">)":
            d -= 1
        elif d == 0:
            top.append(c)
    # A C++ rvalue reference, `&&`, is one level.
    words = "".join(top).replace("&&", "*").replace("&", "*").replace("*", " * ").split()
    consts, start = [], 0
    for i, w in enumerate(words):
        if w == "*":
            consts.append("const" in words[start:i])
            start = i + 1
    return consts if len(consts) == depth else [False] * depth


def _strip_quals(s: str) -> str:
    words = s.split()
    while words and words[0] in _QUALS:
        words = words[1:]
    return " ".join(words)


def _template_name(s: str) -> str | None:
    """A class template instance's name without its arguments, `ns::vec` for
    `ns::vec<double, 2>`, whose first top-level `<` closes at its end."""
    i = s.find("<")
    if i <= 0 or not s.endswith(">"):
        return None
    depth = 0
    for j in range(i, len(s)):
        depth += {"<": 1, ">": -1}.get(s[j], 0)
        if depth == 0:
            return s[:i] if j == len(s) - 1 else None
    return None


def _split_top(text: str, sep: str) -> list[str]:
    """`text` split at each `sep` outside any template argument list or
    parentheses."""
    parts, depth, start, i = [], 0, 0, 0
    while i < len(text):
        ch = text[i]
        if ch in "<(":
            depth += 1
        elif ch in ">)":
            depth -= 1
        elif depth == 0 and text.startswith(sep, i):
            parts.append(text[start:i])
            start = i + len(sep)
            i += len(sep) - 1
        i += 1
    parts.append(text[start:])
    return parts


def _suffixes(name: str) -> list[str]:
    """`a::b<c::d>::e`, `b<c::d>::e` and `e`: a qualified name's suffixes,
    split at the `::` outside any template argument list."""
    parts = _split_top(name, "::")
    return ["::".join(parts[k:]) for k in range(len(parts)) if parts[k]]


def _enclosing(scopes: tuple[str, ...]) -> tuple[str, ...]:
    """The scopes a name written within `scopes` is looked up in, innermost
    first: `a::b<c>::` gives `a::b<c>::` and then `a::`."""
    out: list[str] = []
    for s in scopes:
        parts = [p for p in _split_top(s.rstrip(":"), "::") if p]
        for k in range(len(parts), 0, -1):
            p = "::".join(parts[:k]) + "::"
            if p not in out:
                out.append(p)
    return tuple(out)


def _template_arg_list(node: dict) -> list[str] | None:
    """A class template specialization's arguments as clang prints them."""
    out: list[str] = []
    for c in node.get("inner", []):
        if c.get("kind") != "TemplateArgument":
            continue
        if "type" in c:
            t = c["type"]
            out.append(t.get("desugaredQualType") or t.get("qualType") or "")
        elif "value" in c:
            out.append(str(c["value"]))
        elif c.get("inner"):
            sub = _template_arg_list(c)
            if sub is None:
                return None
            out.extend(sub)
        else:
            return None
    return out


def _default_arg(param: dict) -> str | None:
    """A template parameter's default argument as written, or None."""
    d = param.get("defaultArg")
    if not isinstance(d, dict):
        return None
    if "type" in d:
        return d["type"].get("qualType")
    if "value" in d:
        return str(d["value"])
    return None


def _template_args(node: dict) -> str | None:
    got = _template_arg_list(node)
    return None if got is None else ", ".join(got)


def _same_arg(written: str, full: str) -> bool:
    """A template argument as written (`string_view`) against one as an
    instance's declaration gives it (`std::basic_string_view<char>`): the
    same, or one a qualified suffix of the other."""
    a, b = written.replace(" ", ""), full.replace(" ", "")
    return a == b or a.endswith("::" + b) or b.endswith("::" + a)


class ClangTypes:
    """The unit's records and typedefs, from its AST, keyed as
    b2d_census.read_dwarf keys the debug information's: a record by its tag,
    else by its typedef, else by its container's key and the member it is
    the type of. A C++ record is keyed by its qualified name as clang prints
    it, a specialization's with its arguments, and its bases are members
    with no name. Its functions are each declaration's mangled name."""

    def __init__(self, ast: dict, cwd: str) -> None:
        import b2d_census as bc
        self.bc = bc
        self.cwd = cwd
        self.recs: dict[str, dict] = {}       # record id -> its facts
        self.by_text: dict[str, str] = {}     # clang's text of a record type -> record id
        self.fields: dict[str, tuple[str, str | None]] = {}   # field id -> (record id, name)
        self.typedefs: dict[str, str] = {}    # typedef name -> the type's text
        self.typedef_of: dict[str, str] = {}  # record id -> the typedef naming it
        self.enums: set[str] = set()          # an enumeration's names
        self.by_template: dict[str, list[str]] = {}   # a template's name -> its instances
        self.by_suffix: dict[str, list[str]] = {}     # a qualified name's suffix -> records
        self.fn_name: dict[str, str] = {}     # function decl id -> its mangled name
        self.not_fields: set[str] = set()     # ids of the members that are no data member
        self.bodies: dict[str, dict] = {}     # mangled name -> the definition, body and all
        self.ctors: dict[str, list[dict]] = {}   # record id -> its constructors' decls
        self.constexpr: set[str] = set()      # the constexpr functions' mangled names
        self.rec_scopes: dict[str, tuple[str, ...]] = {}   # record id -> its members' scopes
        # mangled name -> (the class it is a member of, when defined outside
        # it; the scopes its definition is in)
        self.fn_scopes: dict[str, tuple[str | None, tuple[str, ...]]] = {}
        # The scopes the names being typed are looked up in, innermost first.
        self.ctx: tuple[str, ...] = ()
        self._resolving: set[str] = set()     # the names record_named is resolving
        # A class template instance's id -> its template's parameters, each
        # (name, its default as written or None).
        self.spec_params: dict[str, list[tuple[str, str | None]]] = {}
        self.typedef_suffix: dict[str, str | None] = {}
        self.typedef_alt: dict[str, str] = {}   # a typedef -> its desugared type
        self._collect(ast)
        self.types = bc.Types()
        self._key: dict[str, str] = {}
        for rid in self.recs:
            self.key(rid)
        self.rid_of_key: dict[str, str] = {}
        for rid, r in self.recs.items():
            k = self.key(rid)
            if k not in self.rid_of_key or (r["complete"]
                                            and not self.recs[self.rid_of_key[k]]["complete"]):
                self.rid_of_key[k] = rid
        several: set[str] = set()
        for rid, r in self.recs.items():
            if not r["complete"]:
                continue
            k = self.key(rid)
            self.ctx = _enclosing(self.rec_scopes.get(rid, ()))
            fields = [(n, self.field_ty(t, d)) for n, t, d in r["fields"]]
            self.ctx = ()
            old = self.types.records.get(k)
            if k in several:
                continue
            if old is not None and old.fields is not None and old.fields != fields:
                several.add(k)
                self.types.records[k] = bc.Record(r["tag"], k, None)
            elif old is None or old.fields is None:
                self.types.records[k] = bc.Record(r["tag"], k, fields)
        for rid, r in self.recs.items():
            self.types.records.setdefault(self.key(rid), bc.Record(r["tag"], self.key(rid), None))

    def scope_of(self, fn: str) -> tuple[str, ...]:
        """The scopes a function's names are looked up in: its class's, for
        a member defined outside it, then those its definition is in."""
        parent, scopes = self.fn_scopes.get(fn, (None, ()))
        if parent in self.rec_scopes:
            scopes = self.rec_scopes[parent] + scopes
        return _enclosing(scopes)

    def typedef_ty(self, name: str, seen: frozenset) -> Ty:
        """A typedef's type: as written, else as desugared."""
        t = self.ty(self.typedefs[name], seen)
        alt = self.typedef_alt.get(name)
        if alt and "unknown" in repr(t):
            got = self.ty(alt, seen)
            if "unknown" not in repr(got):
                return got
        return t

    def _scoped(self, base: str, bare: str, seen: frozenset) -> Ty | None:
        """A name as C++ looks it up from within self.ctx: a typedef, an
        enumeration or a record of an enclosing scope, the innermost first."""
        for p in self.ctx:
            if p + base in self.typedefs:
                return self.typedef_ty(p + base, seen)
            if p + bare in self.enums:
                return ("int",)
            rid = self.by_text.get(p + bare)
            if rid is not None:
                return ("rec", self.key(rid))
        return None

    def field_ty(self, text: str, desugared: str | None) -> Ty:
        """A member's type: as written, else desugared where that names
        something the written type does not."""
        t = self.ty(text)
        if desugared and "unknown" in repr(t):
            return self.ty(desugared)
        return t

    def _register(self, rid: str, names: list[str]) -> None:
        """A record's names, each also by every qualified suffix of it: a
        clang that prints a type as it is written gives `wuint::uint128`
        or `adjusted_mantissa` for `ds::jkj::dragonbox::detail::wuint::uint128`
        or `fast_float::adjusted_mantissa`."""
        for n in names:
            self.by_text.setdefault(n, rid)
            for suffix in _suffixes(n):
                got = self.by_suffix.setdefault(suffix, [])
                if rid not in got:
                    got.append(rid)
            base = _template_name(n)
            if base is not None:
                for suffix in _suffixes(base):
                    got = self.by_template.setdefault(suffix, [])
                    if rid not in got:
                        got.append(rid)

    def _collect(self, ast: dict) -> None:
        # Each node with the record it is in and the scopes its names are
        # printed under: a namespace's or a class's name, `(anonymous
        # namespace)`, and an inline namespace both with its name and without.
        stack: list[tuple[dict, str | None, tuple[str, ...]]] = [(ast, None, ("",))]
        while stack:
            node, parent, scopes = stack.pop()
            kind = node.get("kind")
            here, inner_scopes = parent, scopes
            if kind in FN_KINDS and node.get("id"):
                # A template's instance is dumped whole under one declaration
                # of the template and as a bare reference, its id and name
                # alone, under each other: the whole one names it.
                name = node.get("mangledName") or node.get("name") or ""
                if node.get("mangledName") or node["id"] not in self.fn_name:
                    self.fn_name[node["id"]] = name
                if node.get("constexpr"):
                    self.constexpr.add(name)
                if any(c.get("kind") == "CompoundStmt" for c in node.get("inner", [])
                       if isinstance(c, dict)):
                    self.bodies.setdefault(name, node)
                    # Its names are looked up from its class's scope, for a
                    # member defined outside the class as well.
                    self.fn_scopes[name] = (node.get("parentDeclContextId"), scopes)
                elif node.get("mangledName"):
                    self.fn_scopes.setdefault(name, (node.get("parentDeclContextId"), scopes))
                if kind == "CXXConstructorDecl" and parent is not None and "type" in node:
                    got = self.ctors.setdefault(parent, [])
                    if all(c["id"] != node["id"] for c in got):
                        got.append(node)
            if kind in _NOT_FIELDS and node.get("id"):
                self.not_fields.add(node["id"])
            if kind == "NamespaceDecl":
                n = node.get("name") or "(anonymous namespace)"
                inner_scopes = tuple(s + n + "::" for s in scopes)
                if node.get("isInline"):
                    inner_scopes += scopes
            elif kind == "ClassTemplateDecl":
                # Its parameters and their defaults, for each instance dumped
                # under it: clang prints an instance without the arguments
                # that are its template's defaults.
                params = [(c.get("name") or "", _default_arg(c)) for c in node.get("inner", [])
                          if c.get("kind") in ("TemplateTypeParmDecl", "NonTypeTemplateParmDecl",
                                               "TemplateTemplateParmDecl")]
                for c in node.get("inner", []):
                    if c.get("kind") == "ClassTemplateSpecializationDecl" and "id" in c:
                        self.spec_params.setdefault(c["id"], params)
            elif kind == "EnumDecl" and node.get("name"):
                for s in scopes:
                    self.enums.update(_suffixes(s + node["name"]))
                self.enums.add(node["name"])
            elif kind in _RECORD_DECLS and node.get("tagUsed") in ("struct", "class", "union") \
                    and not (kind == "CXXRecordDecl" and node.get("isImplicit")
                             and node.get("name")):
                rid = node["id"]
                tag = "union" if node["tagUsed"] == "union" else "struct"
                file, line, col = where(node)
                complete = bool(node.get("completeDefinition"))
                name = node.get("name")
                args: list[str] | None = None
                if name and kind == "ClassTemplateSpecializationDecl":
                    for suffix in {x for s in scopes for x in _suffixes(s + name)}:
                        got = self.by_template.setdefault(suffix, [])
                        if rid not in got:
                            got.append(rid)
                    args = _template_arg_list(node)
                    name = f"{name}<{', '.join(args)}>" if args is not None else None
                qualified = [s + name for s in scopes] if name else []
                r = self.recs.setdefault(rid, {"tag": tag, "name": None,
                                               "file": file, "line": line, "col": col,
                                               "fields": [], "complete": complete,
                                               "member_of": None, "prev": node.get("previousDecl")})
                r["args"] = args
                # A record its container met first holds only where it is a
                # member: the record's own facts are its declaration's.
                r.update({"tag": tag, "name": qualified[0] if qualified else None,
                          "file": file, "line": line, "col": col})
                r["complete"] = r["complete"] or complete
                if name:
                    self.by_text[f"{node['tagUsed']} {name}"] = rid
                    self._register(rid, qualified)
                    inner_scopes = tuple(q + "::" for q in qualified)
                    self.rec_scopes.setdefault(rid, inner_scopes)
                elif (node.get("definitionData") or {}).get("isLambda") or node.get("isLambda"):
                    self._register(rid, [f"(lambda at {file}:{line}:{col})"])
                else:
                    # `(unnamed union at f:l:c)`, or, as a newer clang prints
                    # it, `union (unnamed at f:l:c)`.
                    for text in (f"(unnamed {node['tagUsed']} at {file}:{line}:{col})",
                                 f"(anonymous {node['tagUsed']} at {file}:{line}:{col})",
                                 f"(unnamed at {file}:{line}:{col})",
                                 f"(anonymous at {file}:{line}:{col})"):
                        self.by_text[f"{node['tagUsed']} {text}"] = rid
                        self._register(rid, [text] + [s + text for s in scopes])
                here = rid
                for b in node.get("bases", []):
                    t = b.get("type") or {}
                    r["fields"].append((None, t.get("qualType", ""), t.get("desugaredQualType")))
                # An anonymous record's member is the field after it in its
                # container that has its type; an unnamed member is
                # `<anonymous N>` among several, as read_dwarf names it.
                last_anon: str | None = None
                inner = node.get("inner", [])
                unnamed = sum(1 for c in inner if c.get("kind") == "FieldDecl"
                              and not c.get("name"))
                seen_unnamed = 0
                for c in inner:
                    if c.get("kind") in _RECORD_DECLS and not c.get("name"):
                        last_anon = c["id"]
                    elif c.get("kind") == "FieldDecl":
                        ct = c.get("type") or {}
                        t = ct.get("qualType", "")
                        fname = c.get("name")
                        if not fname:
                            seen_unnamed += 1
                            label = ("<anonymous>" if unnamed == 1
                                     else f"<anonymous {seen_unnamed}>")
                        else:
                            label = fname
                        r["fields"].append((fname, t, ct.get("desugaredQualType")))
                        self.fields[c["id"]] = (rid, fname)
                        if last_anon is not None and ("(unnamed " in t or "(anonymous " in t):
                            self.recs.setdefault(last_anon, {
                                "tag": "", "name": None, "file": None, "line": 0, "col": 0,
                                "fields": [], "complete": False, "member_of": None,
                                "prev": None})["member_of"] = (rid, label)
                            # The type's text, as every use of it prints it.
                            m = _RECORD.match(t)
                            if m:
                                self.by_text[f"{m['tag']} {m['name']}"] = last_anon
                            last_anon = None
            elif kind in ("TypedefDecl", "TypeAliasDecl") and node.get("name"):
                ty = node.get("type") or {}
                # Its type as written; its desugared type where that differs,
                # tried where the written one names nothing the census finds
                # (libc++'s `using string = basic_string<char>` desugars to
                # its own name).
                text = ty.get("qualType", "")
                if ty.get("desugaredQualType"):
                    for s in scopes:
                        self.typedef_alt.setdefault(s + node["name"], ty["desugaredQualType"])
                self.typedefs.setdefault(node["name"], text)
                for s in scopes:
                    self.typedefs.setdefault(s + node["name"], text)
                    # A qualified suffix (`RE2::Options`), where it names
                    # one type; None where it names several.
                    for suffix in _suffixes(s + node["name"])[:-1]:
                        old = self.typedef_suffix.get(suffix, text)
                        self.typedef_suffix[suffix] = text if old == text else None
                # A typedef of an anonymous record names it: `typedef union
                # { ... } f64_u;`. Its record is the one its RecordType names.
                rid = self._typedef_record(node)
                if rid is not None:
                    self.typedef_of.setdefault(rid, node["name"])
                    self.by_text.setdefault(text, rid)
            for c in reversed(node.get("inner", [])):
                if isinstance(c, dict):
                    stack.append((c, here, inner_scopes))

    @staticmethod
    def _typedef_record(node: dict) -> str | None:
        """The record a typedef names, by its RecordType's declaration, where
        that record has no name of its own."""
        stack = list(node.get("inner", []))
        while stack:
            c = stack.pop()
            if not isinstance(c, dict):
                continue
            if c.get("kind") == "RecordType":
                d = c.get("decl") or {}
                return d.get("id") if not d.get("name") else None
            stack.extend(c.get("inner", []))
        return None

    def key(self, rid: str) -> str:
        if rid in self._key:
            return self._key[rid]
        r = self.recs[rid]
        self._key[rid] = f"<anonymous {r['tag'] or 'record'} @{rid}>"
        if r.get("name"):
            k = r["name"]
        elif rid in self.typedef_of:
            k = self.typedef_of[rid]
        elif r.get("member_of"):
            outer, member = r["member_of"]
            k = f"{self.key(outer)}.{member}"
        else:
            k = f"<anonymous {r['tag']} @{rid}>"
        self._key[rid] = k
        return k

    def ty(self, text: str, seen: frozenset = frozenset()) -> Ty:
        """A type as clang prints it."""
        s = _NESTED_UNNAMED.sub(lambda m: f"{m['tag']} (unnamed {m['tag']} at {m['loc']})",
                                text.strip())
        if s in seen:
            return ("unknown", s)
        atomic = re.fullmatch(r"(?:(?:const|volatile)\s+)*_Atomic\((?P<t>.*)\)(?P<rest>[\s*&]*)", s)
        if atomic:
            # An atomic object holds a value of its type.
            t = self.ty(atomic["t"], seen)
            for _ in range(atomic["rest"].count("*") + atomic["rest"].count("&")):
                t = ("ptr", t)
            return t
        if "(*)[" in s or "(&)[" in s:
            return ("ptr", ("arr", self.ty(re.split(r"\([*&]\)", s, 1)[0], seen)))
        if re.search(r"\((?:[\w:<>, ]+::)?[*&]", s):
            # A pointer or reference to a function, or a pointer to a member.
            return ("ptr", ("fn", self.ty(s.split("(", 1)[0], seen)))
        v = _VECTOR.match(s)
        if v:
            t: Ty = ("vec", self.ty(v["elt"], seen))
            stars = v["rest"].count("*")
            for _ in range(stars):
                t = ("ptr", t)
            return t
        dims = len(re.findall(r"\[[^\]]*\]", s))
        s = re.sub(r"\[[^\]]*\]", " ", s).strip()
        base_text, depth = _declarator(s)
        m = _RECORD.match(base_text)
        if m:
            if m["tag"] == "enum":
                t = ("int",)
            else:
                rid = self.by_text.get(f"{m['tag']} {m['name']}")
                t = ("rec", self.key(rid)) if rid else ("unknown", f"{m['tag']} {m['name']}")
        else:
            words = [w for w in base_text.split() if w not in _QUALS]
            base = " ".join(words)
            # C++ prints a record with no keyword, unless it was written with one.
            bare = re.sub(r"^(?:struct|class|union|enum)\s+", "", base)
            if base in self.bc.REAL_NAMES:
                t = ("real", base)
            elif words and words[0] in ("_Complex", "__complex__"):
                t = ("cplx", self.ty(" ".join(words[1:]), seen))
            elif base == "void":
                t = ("void",)
            elif base and (set(words) <= _INT_WORDS or base in self.bc.INT_NAMES
                           or base in _NULLPTR
                           or re.fullmatch(r"(?:unsigned )?_BitInt\(\d+\)", base)):
                t = ("int",)
            elif (scoped := self._scoped(base, bare, seen | {s})) is not None:
                t = scoped
            elif base in self.typedefs:
                t = self.typedef_ty(base, seen | {s})
            elif self.typedef_suffix.get(base):
                t = self.ty(self.typedef_suffix[base] or "", seen | {s})
            elif bare in self.enums or base.startswith("enum "):
                t = ("int",)
            elif (rid := self.record_named(bare)) is not None:
                t = ("rec", self.key(rid))
            elif base == "__builtin_va_list" or base.startswith("__builtin_"):
                t = ("int",) if base == "__builtin_va_list" else ("unknown", base)
            else:
                t = ("unknown", base)
        for _ in range(dims):
            t = ("arr", t)
        for const in _pointee_consts(s, depth):
            t = self.bc.ptr_to(t, const)
        return t

    def record_named(self, name: str) -> str | None:
        """A C++ record by its qualified name. A class template's instance
        whose arguments print otherwise than the instance's declaration
        gives them is the template's one instance, or the first of several
        whose members' types are all one."""
        rid = self.by_text.get(name)
        if rid is not None:
            return rid
        rid = self._one(self.by_suffix.get(name, []))
        if rid is not None:
            return rid
        parts = _split_top(name, "::")
        if len(parts) > 1 and name not in self._resolving:
            # A member of a record its qualifier names as clang prints it
            # (`std::basic_string<char>::__rep`): the record, then the member
            # in its scope.
            self._resolving.add(name)
            try:
                outer = self.record_named("::".join(parts[:-1]))
            finally:
                self._resolving.discard(name)
            for scope in self.rec_scopes.get(outer or "", ()):
                rid = self.by_text.get(scope + parts[-1])
                if rid is not None:
                    return rid
        base = _template_name(name)
        found = self.by_template.get(base or "", [])
        if base is not None and name not in self._resolving:
            # clang prints an instance without the arguments that are its
            # template's defaults (`basic_string_view<char>`), and an
            # argument as written, through an alias (`std::string_view`).
            written = [a.strip() for a in _split_top(name[len(base) + 1:-1], ",")]
            self._resolving.add(name)
            try:
                hits = [r for r in found if self.recs[r]["complete"]
                        and len(written) <= len(self.recs[r].get("args") or [])
                        and all(self._same_arg(w, h)
                                for w, h in zip(written, self.recs[r]["args"]))]
                if len(hits) > 1:
                    hits = [r for r in hits if self._rest_default(r, len(written))]
            finally:
                self._resolving.discard(name)
            if len(hits) == 1:
                return hits[0]
        return self._one(found)

    def _rest_default(self, rid: str, written: int) -> bool:
        """Whether an instance's arguments after the first `written` are
        each its template's default, its own arguments put for the
        template's parameters (`allocator<_CharT>` is `allocator<char>`)."""
        args = self.recs[rid].get("args") or []
        params = self.spec_params.get(rid) or []
        if len(params) != len(args):
            return False
        names = {p: a for (p, _), a in zip(params, args) if p}
        word = re.compile(r"\b(" + "|".join(map(re.escape, names)) + r")\b") if names else None
        for (_, default), arg in list(zip(params, args))[written:]:
            if default is None:
                return False
            given = word.sub(lambda m: names[m.group(1)], default) if word else default
            if not self._same_arg(given, arg):
                return False
        return True

    def _same_arg(self, written: str, full: str) -> bool:
        """A template argument as written against one as an instance's
        declaration gives it: the same text, one a qualified suffix of the
        other, or two spellings of one record (`std::string_view`, an alias
        of `std::basic_string_view<char>`). Two scalar types are not one
        because the census types them alike: `char` and `wchar_t` are both
        an integer to it."""
        if _same_arg(written, full):
            return True
        a, b = self.ty(written), self.ty(full)
        return a[0] == "rec" and a == b

    def _one(self, found: list[str]) -> str | None:
        """The one complete record of several a name may mean, or the first
        of several whose members' types are all one."""
        complete = [r for r in found if self.recs[r]["complete"]]
        if len(complete) == 1:
            return complete[0]
        if complete and all([t for _, t, _ in self.recs[r]["fields"]]
                            == [t for _, t, _ in self.recs[complete[0]]["fields"]]
                            for r in complete):
            return complete[0]
        return None

    def ctor(self, rec: Ty, ctor_type: str) -> dict | None:
        """The constructor a CXXConstructExpr calls: the record's one
        constructor of its type."""
        if rec[0] != "rec":
            return None
        rid = self.rid_of_key.get(rec[1])
        got = [c for c in self.ctors.get(rid or "", [])
               if (c.get("type") or {}).get("qualType") == ctor_type]
        return got[0] if len(got) == 1 else None

    def of(self, node: dict) -> Ty:
        """An expression's type: its desugared type where clang gives one.
        clang desugars a type's top alone, so a pointer to an alias it
        prints unresolved (`typename std::conditional<...>::type *`) is
        typed from its operand: an address from what it addresses, a
        conversion that keeps its operand's type from the operand."""
        t = node.get("type") or {}
        text = t.get("desugaredQualType") or t.get("qualType") or ""
        got = self.ty(text)
        if "unknown" not in repr(got):
            return got
        inner = [c for c in node.get("inner", []) if isinstance(c, dict) and c]
        kind = node.get("kind")
        alt: Ty | None = None
        if kind in ("CallExpr", "CXXMemberCallExpr", "CXXOperatorCallExpr") and inner:
            # A result named in its callee's class (`value_type *` from
            # std::vector<T>::data()): typed from the callee's scope.
            c = inner[0]
            while c.get("kind") in ("ImplicitCastExpr", "ParenExpr") and c.get("inner"):
                c = c["inner"][0]
            fid = c.get("referencedMemberDecl") or (c.get("referencedDecl") or {}).get("id")
            name = self.fn_name.get(fid or "")
            if name:
                saved = self.ctx
                self.ctx = self.scope_of(name) + saved
                try:
                    alt = self.ty(text)
                finally:
                    self.ctx = saved
        elif kind == "UnaryOperator" and node.get("opcode") == "&" and inner:
            alt = ("ptr", self.of(inner[0]))
        elif kind == "ParenExpr" and inner:
            alt = self.of(inner[0])
        elif kind in _CASTS and inner and node.get("castKind") in ("NoOp", "LValueToRValue"):
            alt = self.of(inner[0])
        elif kind in _CASTS and inner and node.get("castKind") == "ArrayToPointerDecay":
            sub = self.of(inner[0])
            alt = ("ptr", sub[1]) if sub[0] == "arr" else None
        return alt if alt is not None and "unknown" not in repr(alt) else got


# ── the IR: the population, and the NaNs it spells ──────────────────────────

_DEFINE = re.compile(r"^define\b.*?@(?P<q>\"?)(?P<name>[^\"(]+)(?P=q)\(")
_GLOBAL = re.compile(r"^@(?P<q>\"?)(?P<name>[^\"\s=]+)(?P=q)\s*=")
_NAN64 = re.compile(r"\b0x([7F]FF[0-9A-F]{13})\b")
_WIDE = re.compile(r"\b0x[KLMHR][0-9A-F]+\b")
_DBG = re.compile(r"!dbg\s+!(\d+)")
_ASM = re.compile(r"call\s+(?P<ret>.+?)\s+asm(?:\s+(?:sideeffect|alignstack|inteldialect|unwind))*"
                  r"\s+\"(?P<tpl>(?:[^\"\\]|\\.)*)\",\s*\"(?P<cons>(?:[^\"\\]|\\.)*)\"\((?P<args>.*?)\)"
                  r"(?:\s*#\d+)?,\s*!")
_FLOAT_IR = re.compile(r"^(?:<\d+ x )?(?:half|bfloat|float|double|x86_fp80|fp128|ppc_fp128)>?$")
_MD = re.compile(r"^!(?P<id>\d+)\s*=\s*(?:distinct\s+)?(?P<body>!\w+\(.*\))\s*$")


_SYMBOL = re.compile(r'@(?:"([^"]+)"|([-\w.$]+))')
def _is_nan64(hexdigits: str) -> bool:
    v = int(hexdigits, 16)
    return (v >> 52) & 0x7FF == 0x7FF and v & ((1 << 52) - 1) != 0


class IR:
    """The functions a unit's IR defines, and each NaN constant in them or
    in the data it defines, with the location the debug information gives."""

    def __init__(self, text: str) -> None:
        self.defined: list[str] = []
        self.md: dict[str, str] = {}
        self.nans: list[tuple[str, str]] = []        # (function, !dbg id)
        self.data_nans: list[tuple[str, str]] = []   # (global, its !dbg id)
        self.wide: list[tuple[str, str]] = []        # (function, text) a wide float constant
        # (function, !dbg id, result type, template, constraints, arguments)
        self.asms: list[tuple[str, str, str, str, str, str]] = []
        consts: set[str] = set()
        fn: str | None = None
        lines = text.splitlines()
        # Every symbol the IR names: a function it neither defines nor
        # declares is called nowhere at run time.
        self.mentioned: set[str] = set()
        for line in lines:
            m = _MD.match(line)
            if m:
                self.md[m["id"]] = m["body"]
            else:
                self.mentioned.update(a or b for a, b in _SYMBOL.findall(line))
        for line in lines:
            if fn is None:
                d = _DEFINE.match(line)
                if d:
                    fn = d["name"]
                    self.defined.append(fn)
                    continue
                g = _GLOBAL.match(line)
                if g and any(_is_nan64(x) for x in _NAN64.findall(line)):
                    dbg = _DBG.search(line)
                    if dbg:
                        self.data_nans.append((g["name"], dbg.group(1)))
                    else:
                        consts.add(g["name"])
                continue
            if line.startswith("}"):
                fn = None
                continue
            if any(_is_nan64(x) for x in _NAN64.findall(line)) or \
                    any(f"@{c}" in line for c in consts):
                dbg = _DBG.search(line)
                self.nans.append((fn, dbg.group(1) if dbg else ""))
            a = _ASM.search(line)
            if a:
                dbg = _DBG.search(line)
                self.asms.append((fn, dbg.group(1) if dbg else "", a["ret"].strip(),
                                  a["tpl"], a["cons"], a["args"]))
            for w in _WIDE.findall(line):
                self.wide.append((fn, w))

    @staticmethod
    def _types(text: str) -> list[str]:
        """The types of an asm's results (`double`, `{ double, i64 }`) or
        of its arguments (`double %x, i64 %y`)."""
        text = text.strip()
        if text.startswith("{") and text.endswith("}"):
            text = text[1:-1]
        out, depth, cur = [], 0, ""
        for c in text:
            depth += {"<": 1, ">": -1}.get(c, 0)
            if c == "," and depth == 0:
                out.append(cur.strip())
                cur = ""
            else:
                cur += c
        if cur.strip():
            out.append(cur.strip())
        return [re.sub(r"\s+(?:noundef\s+)?%[\w.]+$", "", t).strip() for t in out
                if t and t != "void"]

    def moves_nothing(self, ret: str, tpl: str, cons: str, args: str) -> bool:
        """b2d_census.Reader.asm_moves_nothing's rule, on the IR's asm: an
        empty template whose every floating output is write-only (`=` and
        register letters) and tied to one input of its own type, or of its
        element type where the output is a vector."""
        if tpl != "":
            return False
        parts = [c for c in cons.split(",") if c and not c.startswith("~")]
        outs = [c for c in parts if c.startswith("=")]
        ins = [c for c in parts if not c.startswith("=")]
        out_types = self._types(ret) if ret != "void" else []
        in_types = self._types(args)
        if len(out_types) != len(outs) or len(in_types) != len(ins):
            return False
        for i, (c, t) in enumerate(zip(outs, out_types)):
            if not _FLOAT_IR.match(t):
                continue
            if not re.fullmatch(r"=[A-Za-z]+", c):
                return False
            tied = [in_types[j] for j, ic in enumerate(ins) if ic == str(i)]
            if len(tied) != 1:
                return False
            vec = re.fullmatch(r"<\d+ x (\w+)>", t)
            if tied[0] != t and not (vec and vec.group(1) == tied[0]):
                return False
        return True

    def _field(self, body: str, key: str) -> str | None:
        m = re.search(rf"\b{key}:\s*(!\d+|\d+|\"(?:[^\"\\]|\\.)*\")", body)
        if m is None:
            return None
        v = m.group(1)
        return v[1:-1] if v.startswith('"') else v

    def location(self, ref: str) -> tuple[str | None, int, int]:
        """A `!dbg` reference's file, line and column: a DILocation's, or a
        global's DIGlobalVariable's."""
        body = self.md.get(ref, "")
        if body.startswith("!DIGlobalVariableExpression"):
            var = self._field(body, "var")
            body = self.md.get((var or "").lstrip("!"), "")
        line = int(self._field(body, "line") or 0)
        col = int(self._field(body, "column") or 0)
        scope = self._field(body, "scope") or self._field(body, "file")
        seen: set[str] = set()
        while scope and scope.startswith("!") and scope not in seen:
            seen.add(scope)
            b = self.md.get(scope.lstrip("!"), "")
            if b.startswith("!DIFile"):
                return (os.path.join(self._field(b, "directory") or "",
                                     self._field(b, "filename") or ""), line, col)
            scope = self._field(b, "file") or self._field(b, "scope")
        return None, line, col


# ── the reader ───────────────────────────────────────────────────────────────

_PASS = {"ParenExpr", "ConstantExpr", "ExprWithCleanups", "FullExpr",
         "MaterializeTemporaryExpr", "CXXBindTemporaryExpr", "SubstNonTypeTemplateParmExpr"}
_STMTS = {"CompoundStmt", "IfStmt", "WhileStmt", "ForStmt", "DoStmt", "SwitchStmt",
          "CaseStmt", "DefaultStmt", "ReturnStmt", "LabelStmt", "GotoStmt", "BreakStmt",
          "ContinueStmt", "NullStmt", "AttributedStmt", "DeclStmt", "StmtExpr",
          "IndirectGotoStmt", "CXXTryStmt", "CXXCatchStmt", "CXXForRangeStmt"}
_LEAVES = {"IntegerLiteral", "FloatingLiteral", "CharacterLiteral", "StringLiteral",
           "PredefinedExpr", "FixedPointLiteral", "ImaginaryLiteral", "AddrLabelExpr",
           "ImplicitValueInitExpr", "NoInitExpr", "EnumConstantDecl",
           "CXXBoolLiteralExpr", "CXXNullPtrLiteralExpr", "CXXThisExpr", "GNUNullExpr",
           "CXXScalarValueInitExpr", "TypeTraitExpr", "ArrayTypeTraitExpr",
           "ExpressionTraitExpr", "SizeOfPackExpr", "ArrayInitIndexExpr", "SourceLocExpr",
           "CXXInheritedCtorInitExpr"}
_UNEVALUATED = {"UnaryExprOrTypeTraitExpr", "OffsetOfExpr", "StaticAssertDecl",
                "TypedefDecl", "RecordDecl", "EnumDecl", "FunctionDecl", "IndirectFieldDecl",
                "CXXNoexceptExpr", "ConceptSpecializationExpr", "RequiresExpr",
                "TypeAliasDecl", "TypeAliasTemplateDecl", "CXXRecordDecl", "UsingDecl",
                "UsingShadowDecl", "UsingDirectiveDecl", "NamespaceAliasDecl",
                "UsingEnumDecl", "EmptyDecl", "ClassTemplateDecl", "FunctionTemplateDecl",
                "NonTypeTemplateParmDecl"}
_VALUE_CASTS = {"BitCast", "LValueBitCast", "LValueToRValueBitCast"}
_CASTS = {"ImplicitCastExpr", "CStyleCastExpr", "CXXStaticCastExpr",
          "CXXReinterpretCastExpr", "CXXConstCastExpr", "CXXFunctionalCastExpr",
          "CXXDynamicCastExpr", "CXXAddrspaceCastExpr"}
# What a pointer passes through on its way to a call's argument: a
# conversion between pointer types, which GIMPLE does not keep, or brackets.
_POINTER_PASS = {"ImplicitCastExpr", "CStyleCastExpr", "ParenExpr", "CXXStaticCastExpr",
                 "CXXReinterpretCastExpr", "CXXConstCastExpr"}
_CALLS = {"CallExpr", "CXXMemberCallExpr", "CXXOperatorCallExpr", "UserDefinedLiteral"}
_CONSTRUCTS = {"CXXConstructExpr", "CXXTemporaryObjectExpr"}
# A cast that keeps its operand where it is: an access through it is the
# operand's own access.
_IN_PLACE = {"NoOp", "LValueBitCast", "DerivedToBase", "UncheckedDerivedToBase",
             "BaseToDerived"}
# The builtins clang evaluates to a constant: a call of one is no call. A NaN
# one makes is the IR's constant, and G's.
_CONSTANT_BUILTINS = re.compile(r"__builtin_(?:nans?|inf|huge_val)(?:f|l|f\d+|f\d+x)?$")


def _is_zero(node: dict) -> bool:
    """An integer zero or a null pointer constant, through casts and
    parentheses, or an initializer every scalar of which is one."""
    while node.get("kind") in ("ParenExpr", "ImplicitCastExpr", "CStyleCastExpr",
                               "ConstantExpr") and node.get("inner"):
        node = node["inner"][0]
    kind = node.get("kind")
    if kind in ("IntegerLiteral", "CharacterLiteral"):
        return str(node.get("value")) == "0"
    if kind == "ImplicitValueInitExpr":
        return True
    if kind == "InitListExpr":
        kids = [c for c in node.get("inner", []) if isinstance(c, dict) and c]
        return all(_is_zero(c) for c in kids) and \
            all(_is_zero(f) for f in ([node["array_filler"]] if isinstance(
                node.get("array_filler"), dict) else node.get("array_filler") or []))
    return False


class ClangReader:
    def __init__(self, ast: dict, ir: str, cwd: str, headers: set[str],
                 closure: set[str], shipped: frozenset[str] = frozenset(),
                 host_floats: dict[str, set[int]] | None = None) -> None:
        import b2d_census as bc
        self.bc = bc
        self.cwd = cwd
        self.closure = closure
        self.shipped = shipped
        self.host_floats = host_floats or {}
        stamp_locations(ast)
        self.ast = ast
        self.t = ClangTypes(ast, cwd)
        self.types = self.t.types
        self.ir = IR(ir)
        self.unit = bc.Unit(files=set(headers))
        self.unit.defined = set(self.ir.defined)
        self.fn = "<file scope>"
        mixed: dict[str, bool] = {}
        for k, r in self.types.records.items():
            if r.kind != "union" or not r.fields:
                continue
            got = [bc.holds_float(t, self.types) for _, t in r.fields]
            mixed[k] = True in got and (False in got or None in got)
        self.mixed = mixed
        self.decl_file = {self.t.key(rid): self.path(r["file"]) if r["file"] else None
                          for rid, r in self.t.recs.items()}
        self.lib_nan: set[str] = set()
        # Each variable of a pointer-to-void type made from a pointer to
        # floating storage, by its declaration's id, with that pointer's type.
        self.carried: dict[str, Ty] = {}
        # The members whose readers an entry names (b2d_census.watched_members),
        # and each variable assigned one's value, by its declaration's id.
        self.watched = bc.watched_members()
        self.member_vars: dict[str, str] = {}
        # Each variable assigned a watched member's address, by its
        # declaration's id, and the function's automatic variables.
        self.member_addrs: dict[str, str] = {}
        self.locals: set[str] = set()
        # The pointer conversions whose value is stored in an object of their
        # type: an assignment's, an initializer's, a return's, by node id.
        self.store_casts: set[int] = set()

    def path(self, file: str | None) -> str:
        return fc._repo_path(file, self.cwd) if file else "?"

    # sites
    def site(self, cat: str, node: dict, detail: str, subject: str = "",
             direction: str = "") -> None:
        file, line, col = where(node)
        self.unit.sites.append(self.bc.Site(cat, self.path(file), line, col, self.fn, detail,
                                            subject, direction))

    def unknown(self, node: dict | None, why: str) -> None:
        file, line, col = where(node) if node else (None, 0, 0)
        self.unit.unknown.append(self.bc.Site("?", self.path(file), line, col, self.fn, why))

    def library_nans(self) -> set[str]:
        """The C++ library's functions that yield a NaN, by mangled name:
        each constexpr, with no parameter, defined in a header outside the
        repository, its body one return of a NaN the IR spells or of a call
        of another such function (`std::numeric_limits<T>::quiet_NaN()`).
        gcc's front end folds a call of one to its value, so a call of one
        is a NaN constant at the call, and the function's own is no site."""
        nan_fns = {fn for fn, _ in self.ir.nans}
        returns: dict[str, dict] = {}
        for name, node in self.t.bodies.items():
            inner = [c for c in node.get("inner", []) if isinstance(c, dict)]
            if name not in self.t.constexpr or any(c.get("kind") == "ParmVarDecl"
                                                   for c in inner):
                continue
            if not os.path.isabs(self.path(where(node)[0])):
                continue
            body = next((c for c in inner if c.get("kind") == "CompoundStmt"), {})
            stmts = [c for c in body.get("inner", []) if isinstance(c, dict)]
            if len(stmts) == 1 and stmts[0].get("kind") == "ReturnStmt":
                returns[name] = stmts[0]
        out: set[str] = set()
        changed = True
        while changed:
            changed = False
            for name, ret in returns.items():
                if name in out:
                    continue
                if name in nan_fns or self._returns_call_of(ret, out):
                    out.add(name)
                    changed = True
        return out

    def _returns_call_of(self, ret: dict, fns: set[str]) -> bool:
        e = next((c for c in ret.get("inner", []) if isinstance(c, dict)), {})
        while (e.get("kind") in _PASS or e.get("kind") in _CASTS) and e.get("inner"):
            e = e["inner"][0]
        return e.get("kind") in _CALLS and self.callee(e)[0] in fns

    def read(self):
        bc = self.bc
        self.lib_nan = self.library_nans()
        for fn, ref in self.ir.nans:
            if fn in self.lib_nan:
                continue
            self.fn = fn
            file, line, col = self.ir.location(ref) if ref else (None, 0, 0)
            self.unit.sites.append(bc.Site("G", self.path(file), line, col, fn,
                                           "a NaN constant"))
        for g, ref in self.ir.data_nans:
            file, line, col = self.ir.location(ref)
            fn = g.split(".", 1)[0] if "." in g and g.split(".", 1)[0] in self.unit.defined \
                else "<file scope>"
            self.unit.sites.append(bc.Site("G", self.path(file), line, 0, fn,
                                           f"a NaN in {g}'s initializer"))
        for fn, text in self.ir.wide:
            self.fn = fn or "<file scope>"
            self.unknown(None, f"a constant of a floating type wider or narrower than "
                               f"double, which the census does not read: {text}")
        emitted = set(self.ir.defined)
        for name, node in self.t.bodies.items():
            body = next((c for c in node.get("inner", []) if c.get("kind") == "CompoundStmt"),
                        None)
            if body is None or not (bc.structor_variants(name) & emitted) or \
                    name in self.lib_nan:
                continue
            self.fn = name
            self.t.ctx = self.t.scope_of(name)
            params = [c for c in node.get("inner", []) if c.get("kind") == "ParmVarDecl"]
            for init in node.get("inner", []):
                if init.get("kind") == "CXXCtorInitializer":
                    self.ctor_init(init)
            for i in sorted(self.host_floats.get(name, ())):
                if i >= len(params) or not bc.is_floating(self.t.of(params[i])):
                    self.unknown(node, f"{name}'s parameter {i}, which the shipped header "
                                       f"gives as floating and its definition does not")
                    continue
                p = params[i]
                file, line, _ = where(p)
                self.unit.sites.append(bc.Site(
                    "E", self.path(file), line, 0, name,
                    f"the floating parameter {p.get('name')} of {name}",
                    f"{name}({p.get('name')})", "read"))
            self.carried = self.carry(body)
            self.stmt(body)
        self.t.ctx = ()
        return self.unit

    # the walk
    def stmt(self, node: dict) -> None:
        kind = node.get("kind")
        if kind == "CompoundStmt":
            for c in node.get("inner", []):
                # A call whose result is not used, C++'s under its cleanups.
                call = c
                while call.get("kind") == "ExprWithCleanups" and call.get("inner"):
                    call = call["inner"][0]
                if call.get("kind") in _CALLS:
                    self.call(call, discarded=True)
                else:
                    self.stmt(c)
            return
        if kind == "DeclStmt":
            for d in node.get("inner", []):
                self.var(d)
            return
        if kind in _STMTS:
            if kind == "ReturnStmt":
                # The returned value is stored in the function's result.
                self._stored(next((c for c in node.get("inner", [])
                                   if isinstance(c, dict) and c), None))
            # An absent child (a `for` with no condition variable) is `{}`.
            for c in node.get("inner", []):
                if isinstance(c, dict) and c:
                    if c.get("kind") in _STMTS:
                        self.stmt(c)
                    elif c.get("kind") in ("VarDecl", "DecompositionDecl"):
                        # A catch's exception, a condition's variable.
                        self.var(c)
                    else:
                        self.expr(c, "read")
            return
        if kind in ("GCCAsmStmt", "MSAsmStmt"):
            if all(self.bc.holds_float(self.t.of(op), self.types) is False
                   for op in node.get("inner", [])):
                return
            # The AST gives no constraint: the IR's asm at the statement's
            # line does, and the gcc reader's rule is applied to it.
            file, line, _ = where(node)
            here = [a for a in self.ir.asms if a[0] == self.fn and a[1]
                    and (lambda loc: loc[1] == line
                         and self.path(loc[0]) == self.path(file))(self.ir.location(a[1]))]
            if not here or not all(self.ir.moves_nothing(*a[2:]) for a in here):
                self.unknown(node, "an asm statement with an operand the census cannot "
                                   "show holds no floating value")
            return
        self.expr(node, "read")

    def var(self, d: dict) -> None:
        """A variable's initializer, read; a structured binding's too. A
        declaration of anything else holds nothing evaluated."""
        if d.get("kind") not in ("VarDecl", "DecompositionDecl"):
            return
        for init in d.get("inner", []):
            if isinstance(init, dict) and init and init.get("kind") not in _UNEVALUATED \
                    and init.get("kind") not in ("BindingDecl", "ParmVarDecl") \
                    and not init.get("kind", "").endswith("Attr"):
                self._stored(init)
                self.expr(init, "read")

    def ctor_init(self, init: dict) -> None:
        """A constructor's member initializer: a store to the member, and its
        initializer read."""
        field = init.get("anyInit") or {}
        fid = field.get("id")
        exprs = [c for c in init.get("inner", []) if isinstance(c, dict) and c]
        if fid in self.t.fields:
            rid, name = self.t.fields[fid]
            key = self.t.key(rid)
            r = self.types.record(key)
            mt = next((t for n, t in (r.fields or []) if n == name), None) if r else None
            # The initializer carries no location of its own: its value's.
            self.union_access(exprs[0] if exprs else init, key, name or "<anonymous>", mt,
                              "store")
        for c in exprs:
            self.expr(c, "read")

    def expr(self, node: dict, pos: str) -> None:
        bc = self.bc
        kind = node.get("kind")
        inner = [c for c in node.get("inner", []) if isinstance(c, dict) and c]
        if not kind:
            # A child with no kind (`catch (...)`'s exception, its id alone):
            # nothing evaluated.
            return
        if kind in _STMTS or kind in ("GCCAsmStmt", "MSAsmStmt"):
            self.stmt(node)
        elif kind in _LEAVES or kind in _UNEVALUATED:
            return
        elif (kind or "").endswith(("Attr", "Comment")):
            # A statement's attribute (`[[unlikely]]`) or a comment the
            # AST keeps: nothing evaluated.
            return
        elif kind in _PASS:
            for c in inner:
                self.expr(c, pos)
        elif kind in _CASTS:
            self.cast(node, inner)
            ck = node.get("castKind")
            sub = pos if ck in _IN_PLACE else {
                "LValueToRValue": "read", "ArrayToPointerDecay": "addr",
                "BuiltinFnToFnPtr": "fn"}.get(ck, "read")
            for c in inner:
                self.expr(c, sub)
        elif kind == "BuiltinBitCastExpr":
            if bc.holds_float(self.t.of(node), self.types):
                self.site("C", node, f"a view conversion to {bc.show(self.t.of(node))}")
            for c in inner:
                self.expr(c, "read")
        elif kind == "UnaryOperator":
            op = node.get("opcode")
            if op == "&":
                self.expr(inner[0], "addr")
            elif op in ("++", "--"):
                self.store_through_member(node, inner[0])
                self.expr(inner[0], "read")
                self.expr(inner[0], "store")
            elif op in ("__real", "__imag", "__extension__"):
                self.expr(inner[0], pos)
            else:
                self.expr(inner[0], "read")
        elif kind == "BinaryOperator":
            if node.get("opcode") == "=":
                self._stored(inner[1])
                self.store_through_member(node, inner[0])
                self.value_stored(node, inner[0], inner[1])
                self.expr(inner[0], "store")
                self.expr(inner[1], "read")
            else:
                for c in inner:
                    self.expr(c, "read")
        elif kind == "CompoundAssignOperator":
            self.store_through_member(node, inner[0])
            self.expr(inner[0], "read")
            self.expr(inner[0], "store")
            self.expr(inner[1], "read")
        elif kind in ("ConditionalOperator", "BinaryConditionalOperator", "OpaqueValueExpr",
                      "ChooseExpr", "ArrayInitLoopExpr", "CXXStdInitializerListExpr",
                      "CXXDefaultArgExpr", "CXXDefaultInitExpr", "CXXNewExpr",
                      "CXXDeleteExpr", "CXXThrowExpr", "CXXPseudoDestructorExpr"):
            for c in inner:
                self.expr(c, "read")
        elif kind == "CXXRewrittenBinaryOperator":
            # The operator it is rewritten to, as the call or comparison made.
            self.expr(inner[0], "read")
        elif kind == "LambdaExpr":
            # Its captures' initializers; its body is its call operator's,
            # a function of its own.
            for c in inner:
                if c.get("kind") not in ("CXXRecordDecl", "CompoundStmt"):
                    self.expr(c, "read")
        elif kind in _CONSTRUCTS:
            self.construct(node, inner)
        elif kind == "MemberExpr":
            if node.get("referencedMemberDecl") in self.t.not_fields:
                # A method or a static member: no data member is accessed.
                self.expr(inner[0], "read" if node.get("isArrow") else "addr")
                return
            self.member(node, inner[0], pos)
            self.expr(inner[0], "read" if node.get("isArrow") else pos)
        elif kind == "ArraySubscriptExpr":
            # An array's element is accessed in the array's own direction; a
            # pointer is read.
            base, rest = inner[0], inner[1:]
            if base.get("kind") == "ImplicitCastExpr" and \
                    base.get("castKind") == "ArrayToPointerDecay":
                for c in base.get("inner", []):
                    self.expr(c, pos)
            else:
                self.expr(base, "read")
            for c in rest:
                self.expr(c, "read")
        elif kind in _CALLS:
            self.call(node, discarded=False)
        elif kind == "DeclRefExpr":
            ref = node.get("referencedDecl") or {}
            name = self.t.fn_name.get(ref.get("id", ""), ref.get("name"))
            if ref.get("kind") in FN_KINDS and pos != "fn" and name in self.closure_fns():
                self.unit.calls[name] = self.unit.calls.get(name, 0) + 1
        elif kind == "InitListExpr":
            self.init_list(node, inner)
        elif kind == "CompoundLiteralExpr":
            for c in inner:
                self.expr(c, "read")
        elif kind == "VAArgExpr":
            if bc.holds_float(self.t.of(node), self.types) is not False:
                self.unknown(node, "a floating va_arg")
            for c in inner:
                self.expr(c, "read")
        elif kind == "GenericSelectionExpr":
            chosen = [c for c in inner if c.get("selected")]
            for c in chosen or inner[:1]:
                for cc in c.get("inner", []):
                    self.expr(cc, pos)
        else:
            self.unknown(node, f"an expression of a kind the census does not read: {kind}")

    def closure_fns(self) -> set[str]:
        return self.closure | self.unit.defined

    # each form
    def cast(self, node: dict, inner: list[dict]) -> None:
        """C: a pointer to a floating type from any other pointer or an
        integer, and a value's bits viewed as a floating type. A: what the gcc
        reader's `pointer_into` judges, by its rule: the pointer levels the two
        share peeled, a pointer to an integer type from a pointer to storage
        holding a floating value, and a pointer to an aggregate or to a
        pointer from a pointer to a floating scalar."""
        bc = self.bc
        ck = node.get("castKind")
        if ck not in _VALUE_CASTS and ck != "IntegralToPointer":
            return
        to, frm = self.t.of(node), self.t.of(inner[0]) if inner else None
        if to[0] == "ptr" and inner:
            # A pointer's source before the conversions between pointer types
            # it passes through, which GIMPLE does not keep: the gcc reader
            # sees `(unsigned char *)(void *)&d` as `&d`.
            frm = self.t.of(self._as_passed(inner[0]))
        if to[0] == "ptr":
            # A pointer from an integer constant addresses no storage the
            # unit writes; a null pointer constant (`(void *) 0`, NULL)
            # converted is one, which GIMPLE folds to its constant.
            if inner and (inner[0].get("kind") == "IntegerLiteral" or _is_zero(inner[0])):
                return
            if bc.is_floating(to[1]):
                if frm is None or frm[0] == "unknown":
                    self.unknown(node, f"a pointer to {bc.show(to[1])} from an operand the "
                                       f"census cannot type")
                elif not (frm[0] == "ptr" and (bc.canon(frm, self.types) == bc.canon(to, self.types)
                                              or frm[1][0] == "fn")):
                    self.site("C", node, f"{bc.show(to)} from {bc.show(frm)}")
                return
            target = to[1]
            while target[0] == "arr":
                target = target[1]
            # A conversion to void is a site only where its value is stored
            # in an object of its type (`store_casts`): GIMPLE, where a
            # conversion between pointer types is no operation, shows the gcc
            # reader such a conversion only as a store of the operand into
            # that object, never at a call's argument or a comparison.
            unstored = id(node) not in self.store_casts
            if target[0] == "void" and not unstored and not bc.points_to_const(to) and \
                    (frm is None or frm[0] == "unknown"):
                self.unknown(node, f"a pointer to void from an operand the census cannot type")
                return
            if target[0] not in ("int", "rec", "ptr", "void") or frm is None or frm[0] != "ptr":
                return
            into, elem = target, frm[1]
            into_const = bc.points_to_const(to)
            while elem[0] == "arr":
                elem = elem[1]
            while into[0] == "ptr" and elem[0] == "ptr":
                into_const = bc.points_to_const(into)
                into, elem = into[1], elem[1]
                while into[0] == "arr":
                    into = into[1]
                while elem[0] == "arr":
                    elem = elem[1]
            if bc.canon(elem, self.types) == bc.canon(into, self.types):
                return
            if into[0] == "void":
                if into_const or unstored:
                    return
                hf = bc.holds_float(elem, self.types)
                if hf is None:
                    self.unknown(node, f"a pointer to void from {bc.show(frm)}, whose storage "
                                       f"the census cannot type")
                    return
            elif into[0] == "int":
                hf = bc.holds_float(elem, self.types)
                if hf is None:
                    self.unknown(node, f"a pointer to {bc.show(target)} from {bc.show(frm)}, "
                                       f"whose storage the census cannot type")
                    return
            elif into[0] in ("rec", "ptr"):
                hf = bc.is_floating(elem)
            else:
                return
            if hf:
                self.site("A", node, f"a pointer to {bc.show(target)} from {bc.show(frm)}, "
                                     f"which stands for every store through it")
        elif ck in _VALUE_CASTS and to[0] != "ptr":
            hf = bc.holds_float(to, self.types)
            if hf is None:
                self.unknown(node, f"a view conversion to a type the census cannot read: "
                                   f"{bc.show(to)}")
            elif hf and frm is not None and bc.canon(frm, self.types) != bc.canon(to, self.types):
                self.site("C", node, f"a view conversion to {bc.show(to)}")

    def record_of(self, node: dict, base: dict) -> tuple[str | None, str | None, Ty | None]:
        """A member access's record key, member name and member type."""
        fid = node.get("referencedMemberDecl")
        rid, name = self.t.fields.get(fid, (None, node.get("name")))
        if rid is None:
            return None, node.get("name"), None
        return self.t.key(rid), name, self.t.of(node)

    def member_file(self, node: dict, key: str) -> str:
        """The file declaring the record a member access's member is a field
        of. Under a key with several declarations, `decl_file` holds one of
        them, which need not be the member's."""
        rid = self.t.fields.get(node.get("referencedMemberDecl"), (None, None))[0]
        if rid is not None and self.t.recs[rid]["file"]:
            return self.path(self.t.recs[rid]["file"])
        return self.decl_file.get(key) or "?"

    def member(self, node: dict, base: dict, pos: str) -> None:
        """B, D and E: a union's member, and a struct's floating member a
        wire or shipped header declares."""
        bc = self.bc
        key, name, mt = self.record_of(node, base)
        # A read of a member an entry names, by the function it is in, as
        # the gcc reader's `member_read`.
        member_name = name or node.get("name") or ""
        if pos in ("read", "addr") and \
                any(w.rsplit(".", 1)[-1] == member_name for w in self.watched):
            if key is None:
                self.unknown(node, f"a read of a member `{member_name}` of a record the census "
                                   f"cannot type, a name an entry watches")
            elif f"{key}.{member_name}" in self.watched:
                self.unit.member_reads.add((f"{key}.{member_name}", self.path(where(node)[0]),
                                            self.fn))
        if key is None:
            # A record clang's JSON declares nowhere (a compound literal's
            # own union) is not read; a read of a member holding no floating
            # value is no site whatever its record, and any other access is
            # UNKNOWN.
            if pos == "read" and bc.holds_float(self.t.of(node), self.types) is False:
                return
            self.unknown(node, f"a member `{node.get('name') or '<anonymous>'}` the census "
                               f"cannot place in a record")
            return
        r = self.types.record(key)
        if r is None or (r.kind == "union" and r.fields is None):
            # A union with two layouts under its key is neither's: as above.
            if not (pos == "read" and bc.holds_float(mt, self.types) is False):
                self.unknown(node, f"a member `{name or '<anonymous>'}` of {key}, whose "
                                   f"layout the census cannot tell")
            return
        member = name or "<anonymous>"
        if r.kind == "union":
            self.union_access(node, key, member, mt, pos)
            return
        # A struct's member is judged by its own type and the file of the
        # record it is a field of, neither of which is the layout: a struct
        # with two layouts under its key is judged as one with one.
        if r.fields is None and pos in ("read", "addr") and \
                bc.holds_float(mt, self.types) is None:
            self.unknown(node, f"a member `{member}` of {key}, whose layout and type the "
                               f"census cannot tell")
            return
        if pos not in ("read", "addr") or not bc.is_floating(mt):
            return
        file = self.member_file(node, key)
        if file.endswith(".pb-c.h"):
            self.site("D", node, f"read {key}.{member}", f"{bc.wire_message(key)}.{member}",
                      "read")
        elif file in self.shipped:
            self.site("E", node, f"read {key}.{member}", f"{key}.{member}", "read")

    def union_access(self, node: dict, key: str, member: str, mt: Ty | None,
                     pos: str) -> None:
        """B, D and E: a read of a mixed union's floating member, or a store
        to another of its members."""
        bc = self.bc
        r = self.types.record(key)
        if r is None or r.kind != "union" or not self.mixed.get(key):
            return
        hf = bc.holds_float(mt, self.types)
        if hf is None:
            self.unknown(node, f"the member `{member}` of {key}, which the census cannot "
                               f"type")
            return
        if hf and pos in ("read", "addr"):
            direction = "read"
        elif not hf and pos in ("store", "addr"):
            direction = "store"
        else:
            return
        file = self.decl_file.get(key)
        if file is None or file == "?":
            self.unknown(node, f"the union {key}, whose declaring file the census cannot "
                               f"find")
            return
        cat = "D" if file.endswith(".pb-c.h") else ("E" if file in self.shipped else "B")
        subject = f"{bc.wire_message(key)}.{member}" if cat == "D" else key
        self.site(cat, node, f"{direction} {key}.{member}", subject, direction)

    def init_list(self, node: dict, inner: list[dict]) -> None:
        """A union initialized at a member: a store to it."""
        bc = self.bc
        t = self.t.of(node)
        if t[0] != "rec" and node.get("field"):
            # A union the census cannot type, initialized at a member: a
            # floating one is no site whatever the union; any other is UNKNOWN.
            ft = self.t.of(node["field"])
            if bc.holds_float(ft, self.types) is not True:
                self.unknown(node, f"a union the census cannot type initialized at "
                                   f"`{node['field'].get('name')}`")
        elif t[0] == "rec" and self.mixed.get(t[1]) and node.get("field"):
            fid = node["field"].get("id")
            rid, name = self.t.fields.get(fid, (None, node["field"].get("name")))
            r = self.types.record(t[1])
            mt = next((ft for n, ft in (r.fields or []) if n == name), None) if r else None
            hf = bc.holds_float(mt, self.types)
            if hf is None:
                self.unknown(node, f"a union {t[1]} initialized at a member the census cannot "
                                   f"type")
            elif not hf:
                file = self.decl_file.get(t[1]) or "?"
                cat = "D" if file.endswith(".pb-c.h") else ("E" if file in self.shipped else "B")
                subject = f"{bc.wire_message(t[1])}.{name}" if cat == "D" else t[1]
                self.site(cat, node, f"store {t[1]}.{name}", subject, "store")
        for c in inner:
            # Each element is stored in its member, or its array's element.
            self._stored(c)
            self.expr(c, "read")

    def callee(self, node: dict) -> tuple[str | None, tuple[dict, bool] | None, list[dict]]:
        """A call's callee by its mangled name, or None for one through a
        pointer; the object a method is called on, with whether it is reached
        through a pointer; and the arguments."""
        inner = [c for c in node.get("inner") or [] if isinstance(c, dict)]
        c = inner[0] if inner else {}
        args = inner[1:]
        while c.get("kind") in ("ImplicitCastExpr", "ParenExpr") and c.get("inner"):
            c = c["inner"][0]
        if c.get("kind") == "DeclRefExpr":
            ref = c.get("referencedDecl") or {}
            if ref.get("kind") in FN_KINDS:
                name = self.t.fn_name.get(ref.get("id", ""), ref.get("name"))
                if node.get("kind") == "CXXOperatorCallExpr" and \
                        ref.get("kind") == "CXXMethodDecl" and args:
                    return name, (args[0], False), args[1:]
                return name, None, args
        if c.get("kind") == "MemberExpr" and c.get("referencedMemberDecl") in self.t.fn_name:
            name = self.t.fn_name[c["referencedMemberDecl"]]
            base = (c.get("inner") or [{}])[0]
            return name, (base, bool(c.get("isArrow"))), args
        return None, None, args

    @staticmethod
    def _by_ref(arg: dict) -> bool:
        """An argument bound to a reference: C++ passes its address."""
        return arg.get("valueCategory") in ("lvalue", "xvalue")

    def _passed(self, arg: dict) -> Ty:
        """An argument's type as GIMPLE passes it: an argument bound to a
        reference by its address, a pointer before its conversions, and a
        pointer to void by the storage it was made from (`storage_of`)."""
        if self._by_ref(arg):
            return ("ptr", self.t.of(arg))
        return self.storage_of(arg)

    def storage_of(self, e: dict) -> Ty:
        """A pointer operand's type before its conversions, with a variable
        of a pointer-to-void type taken back to the storage it was made from
        (`carried`): `void *v = &d;` then `v`, as the gcc reader's `storage`."""
        a = e
        while a.get("kind") in _POINTER_PASS and a.get("inner") and \
                a.get("castKind", "NoOp") in ("BitCast", "NoOp", "LValueToRValue"):
            a = a["inner"][0]
        if a.get("kind") == "DeclRefExpr":
            got = self.carried.get((a.get("referencedDecl") or {}).get("id", ""))
            if got is not None:
                return got
        return self.t.of(self._as_passed(e))

    def carry(self, body: dict) -> dict[str, Ty]:
        """Each variable of a pointer-to-void type that an initializer or an
        assignment in the function makes from a pointer to storage holding a
        floating value, by its declaration's id, with that pointer's type.
        Read over the whole function, as the gcc reader's `carry`."""
        bc = self.bc
        makes: list[tuple[str, Ty, dict]] = []
        self.locals = set()
        todo = [body]
        while todo:
            n = todo.pop()
            if not isinstance(n, dict):
                continue
            kind = n.get("kind")
            inner = [c for c in n.get("inner", []) if isinstance(c, dict) and c]
            inits = [c for c in inner if not c.get("kind", "").endswith("Attr")]
            if kind == "VarDecl" and n.get("id") and \
                    n.get("storageClass") not in ("static", "extern"):
                self.locals.add(n["id"])
            if kind == "VarDecl" and n.get("id") and inits and \
                    inits[-1].get("kind") not in _UNEVALUATED:
                makes.append((n["id"], self.t.of(n), inits[-1]))
            elif kind == "BinaryOperator" and n.get("opcode") == "=" and len(inner) == 2:
                lhs = inner[0]
                while lhs.get("kind") == "ParenExpr" and lhs.get("inner"):
                    lhs = lhs["inner"][0]
                if lhs.get("kind") == "DeclRefExpr":
                    ref = lhs.get("referencedDecl") or {}
                    if ref.get("kind") in ("VarDecl", "ParmVarDecl") and ref.get("id"):
                        makes.append((ref["id"], self.t.of(lhs), inner[1]))
            todo.extend(inner)
        carried: dict[str, Ty] = {}
        saved, self.carried = self.carried, carried
        self.member_vars = {}
        self.member_addrs = {}
        try:
            changed = True
            while changed:
                changed = False
                for did, dt, rhs in makes:
                    # A variable of a type that is not a pointer
                    # (`(uintptr_t) s->p`) holds no value written through.
                    if dt[0] not in ("ptr", "unknown"):
                        continue
                    if did not in self.member_vars and \
                            (m := self.member_value(rhs)) is not None:
                        self.member_vars[did] = m
                        changed = True
                    if did not in self.member_addrs and \
                            (m := self.member_address(rhs)) is not None:
                        self.member_addrs[did] = m
                        changed = True
                    if did in carried or dt[0] != "ptr":
                        continue
                    elem = dt[1]
                    while elem[0] == "arr":
                        elem = elem[1]
                    if elem != ("void",):
                        continue
                    rt = self.storage_of(rhs)
                    if rt[0] != "ptr":
                        continue
                    st = rt[1]
                    while st[0] == "arr":
                        st = st[1]
                    if bc.holds_float(st, self.types) is True:
                        carried[did] = rt
                        changed = True
        finally:
            self.carried = saved
        return carried

    def handed(self, node: dict, callee: str, i: int, arg: dict) -> None:
        """A's third form, as the gcc reader's `handed`: a pointer to storage
        holding a floating value handed to a function of the closure at a
        parameter that is a pointer to void and not const. The argument's own
        type, its last conversion's, is the parameter's."""
        bc = self.bc
        pt = self.t.of(arg)
        if self._by_ref(arg) or pt[0] != "ptr" or bc.points_to_const(pt) or \
                pt[1] != ("void",) or arg.get("kind") == "IntegerLiteral" or _is_zero(arg):
            return
        at = self.storage_of(arg)
        if at[0] == "unknown":
            self.unknown(node, f"an argument to {callee}'s parameter {i}, a pointer to void, "
                               f"the census cannot type")
            return
        if at[0] != "ptr":
            return
        storage = at[1]
        while storage[0] == "arr":
            storage = storage[1]
        hf = bc.holds_float(storage, self.types)
        if hf is None:
            self.unknown(node, f"{callee}'s parameter {i}, a pointer to void, handed "
                               f"{bc.show(at)}, whose storage the census cannot type")
        elif hf:
            self.site("A", node, f"{callee}'s parameter {i}, a pointer to void, handed "
                                 f"{bc.show(at)}", subject=f"{callee}({i})")

    def _mark_store(self, e: dict | None) -> None:
        """`e`'s value is stored in an object of its own type: an
        assignment's right side, an initializer, a returned value. Each
        pointer conversion it is made by is marked for `cast`, through
        brackets and both arms of a conditional, as GIMPLE stores each arm."""
        todo = [e]
        while todo:
            a = todo.pop()
            if not isinstance(a, dict) or not a:
                continue
            kind = a.get("kind")
            inner = [c for c in a.get("inner", []) if isinstance(c, dict) and c]
            if kind in _CASTS and a.get("castKind") in ("BitCast", "NoOp"):
                self.store_casts.add(id(a))
                todo.extend(inner[:1])
            elif kind in _PASS:
                todo.extend(inner[:1])
            elif kind == "ConditionalOperator" and len(inner) == 3:
                todo.extend(inner[1:])

    @staticmethod
    def _peel(e: dict) -> dict:
        """`e` before its brackets, its pointer conversions and its read."""
        a = e
        while a.get("kind") in _POINTER_PASS and a.get("inner") and \
                a.get("castKind", "NoOp") in ("BitCast", "NoOp", "LValueToRValue"):
            a = a["inner"][0]
        return a

    def member_value(self, e: dict) -> str | None:
        """The watched member (`record.member`) whose value `e` is: its read,
        through its conversions; one plus or minus an offset; either arm of
        a conditional; a read through the member's address
        (`member_address`); or a variable assigned one anywhere in its
        function (`member_vars`, made by `carry`). The gcc reader's
        `member_value`, which reads the same forms as GIMPLE writes them."""
        a = self._peel(e)
        kind = a.get("kind")
        inner = [c for c in a.get("inner", []) if isinstance(c, dict) and c]
        if kind == "DeclRefExpr":
            return self.member_vars.get((a.get("referencedDecl") or {}).get("id", ""))
        if kind == "BinaryOperator" and a.get("opcode") in ("+", "-") and \
                self.t.of(a)[0] == "ptr":
            ptrs = [c for c in inner if self.t.of(c)[0] == "ptr"]
            return self.member_value(ptrs[0]) if ptrs else None
        if kind == "ConditionalOperator" and len(inner) == 3:
            return self.member_value(inner[1]) or self.member_value(inner[2])
        if kind == "UnaryOperator" and a.get("opcode") == "*" and inner:
            return self.member_address(inner[0])
        return self.watched_member(a)

    def member_address(self, e: dict) -> str | None:
        """The watched member whose address `e` is: `&s->p`, through its
        conversions, or a variable assigned it anywhere in its function
        (`member_addrs`, made by `carry`)."""
        a = self._peel(e)
        inner = [c for c in a.get("inner", []) if isinstance(c, dict) and c]
        if a.get("kind") == "DeclRefExpr":
            return self.member_addrs.get((a.get("referencedDecl") or {}).get("id", ""))
        if a.get("kind") == "UnaryOperator" and a.get("opcode") == "&" and inner:
            m = inner[0]
            while m.get("kind") == "ParenExpr" and m.get("inner"):
                m = m["inner"][0]
            return self.watched_member(m)
        return None

    def watched_member(self, a: dict) -> str | None:
        """The watched member a member access `a` names."""
        if a.get("kind") != "MemberExpr":
            return None
        key, name, _ = self.record_of(a, (a.get("inner") or [{}])[0])
        got = f"{key}.{name or a.get('name') or ''}"
        return got if key is not None and got in self.watched else None

    def store_through_member(self, node: dict, lhs: dict) -> None:
        """A store through a watched member's value (member_value): `*p = x`,
        `p[i] = x` or `p->m = x`, by `=`, a compound assignment, `++` or
        `--`. It is a site unless the access is to an aggregate through a
        pointer of its own type with no written conversion (`struct T *t =
        s->p; *t = x;`, the header's bound for an aggregate): the gcc
        reader's store through MEM, which GIMPLE writes for an access through
        a converted pointer, and its `store_through_value` for any other."""
        bc = self.bc
        while lhs.get("kind") == "ParenExpr" and lhs.get("inner"):
            lhs = lhs["inner"][0]
        base = (lhs.get("inner") or [{}])[0]
        if lhs.get("kind") == "UnaryOperator" and lhs.get("opcode") == "*":
            at = self.t.of(lhs)
        elif lhs.get("kind") == "ArraySubscriptExpr":
            at = self.t.of(lhs)
        elif lhs.get("kind") == "MemberExpr" and lhs.get("isArrow"):
            at = bc.pointee(self.t.of(base)) or ("unknown", "")
        else:
            return
        a, converted = base, False
        while a.get("kind") in _CASTS | {"ParenExpr"} and a.get("inner") and \
                a.get("castKind", "NoOp") in ("BitCast", "NoOp"):
            converted = converted or a.get("castKind") == "BitCast"
            a = a["inner"][0]
        watched = self.member_value(a)
        if watched is None:
            return
        el = at
        while el[0] == "arr":
            el = el[1]
        if el[0] == "rec" and not converted:
            return
        if el[0] == "unknown":
            self.unknown(node, f"a store through the value of {watched} at a type the census "
                               f"cannot read")
            return
        self.site("A", node, f"a store at {bc.show(at)} through the value of {watched}")

    def value_stored(self, node: dict, lhs: dict, rhs: dict) -> None:
        """A watched member's value stored in an object the census does not
        follow, as the gcc reader's `value_stored`: one that is not a local
        of the function (`carry` follows those) nor the watched member
        itself."""
        watched = self.member_value(rhs)
        if watched is None or self.t.of(rhs)[0] != "ptr":
            return
        while lhs.get("kind") == "ParenExpr" and lhs.get("inner"):
            lhs = lhs["inner"][0]
        if self.watched_member(lhs) == watched:
            return
        ref = lhs.get("referencedDecl") or {}
        if lhs.get("kind") == "DeclRefExpr" and \
                (ref.get("kind") == "ParmVarDecl" or ref.get("id", "") in self.locals):
            return
        self.site("A", node, f"the value of {watched} stored in another object")

    def handed_value(self, node: dict, callee: str, i: int, arg: dict) -> None:
        """A watched member's value handed to a function of the closure at a
        parameter that is a pointer, not const, to anything but an aggregate,
        as the gcc reader's `handed_value`. The argument's own type, its last
        conversion's, is the parameter's."""
        bc = self.bc
        watched = self.member_value(arg)
        if watched is None or self._by_ref(arg):
            return
        pt = self.t.of(arg)
        if pt[0] != "ptr" or bc.points_to_const(pt):
            return
        el = pt[1]
        while el[0] == "arr":
            el = el[1]
        if el[0] == "rec":
            return
        self.site("A", node, f"{callee}'s parameter {i} handed the value of {watched}",
                  subject=f"{callee}({i})")

    def _stored(self, e: dict | None) -> None:
        """`_mark_store` for a value whose own type is a pointer to void that
        is not const: the object it is stored in has that type."""
        if not isinstance(e, dict) or not e:
            return
        t = self.t.of(e)
        if t[0] == "ptr" and t[1] == ("void",) and not self.bc.points_to_const(t):
            self._mark_store(e)

    @staticmethod
    def _as_passed(arg: dict) -> dict:
        """An argument before its pointer conversions, implicit or written:
        what a pointer operand points to, as GIMPLE, where a conversion
        between pointer types is no operation, passes it."""
        while arg.get("kind") in ("ImplicitCastExpr", "CStyleCastExpr", "ParenExpr",
                                  "CXXStaticCastExpr", "CXXReinterpretCastExpr",
                                  "CXXConstCastExpr") and \
                arg.get("castKind", "NoOp") in ("BitCast", "NoOp") and arg.get("inner"):
            arg = arg["inner"][0]
        return arg

    def construct(self, node: dict, inner: list[dict]) -> None:
        """A constructor's call: its object is passed by its address, and its
        arguments as a call's."""
        bc = self.bc
        for a in inner:
            self.expr(a, "addr" if self._by_ref(a) else "read")
        rec = self.t.of(node)
        # An array's constructor is its element's, run for each.
        elem = rec
        while elem[0] == "arr":
            elem = elem[1]
        ctor = self.t.ctor(elem, (node.get("ctorType") or {}).get("qualType", ""))
        name = self.t.fn_name.get(ctor["id"], "") if ctor else ""
        if ctor is not None and (ctor.get("isImplicit") or ctor.get("explicitlyDefaulted")
                                 or name in self.t.bodies
                                 or bc.structor_variants(name) & self.closure_fns()):
            # Defined in this unit, made by the compiler, or in the closure.
            return
        why = []
        hf = bc.holds_float(rec, self.types)
        if hf is not False:
            why.append(f"is passed {bc.show(('ptr', rec))}")
        for a in inner:
            at = self._passed(a)
            if at[0] == "unknown" or (at[0] == "ptr" and bc.holds_float(at[1], self.types)
                                      is not False):
                why.append(f"is passed {bc.show(at)}")
        if not why:
            return
        if ctor is None or hf is None:
            self.unknown(node, f"a constructor of {bc.show(rec)} the census cannot place, "
                               f"which {' and '.join(why)}")
            return
        self.site("F", node, f"{name} {' and '.join(why)}", subject=name)

    def call(self, node: dict, discarded: bool) -> None:
        bc = self.bc
        callee, obj, args = self.callee(node)
        if callee is not None and (_CONSTANT_BUILTINS.match(callee) or callee in bc.OBJECT_SIZE):
            return
        if callee in self.lib_nan:
            self.site("G", node, "a NaN constant")
            return
        if callee in self.t.constexpr and not (bc.structor_variants(callee)
                                               & self.ir.mentioned):
            # A constexpr call the compiler evaluated where it is written:
            # the IR calls it nowhere, so no call is made at run time.
            return
        indirect = callee is None
        if not indirect:
            self.unit.calls[callee] = self.unit.calls.get(callee, 0) + 1
        else:
            self.expr(node["inner"][0], "read")
        if obj is not None:
            self.expr(obj[0], "read" if obj[1] else "addr")
        if callee in bc.MEMCPY_FAMILY and len(args) >= 2 and \
                (watched := self.member_value(args[0])) is not None:
            # A copy into a watched member's value, as the gcc reader's `copy`.
            self.site("A", node, f"{bc.copy_name(callee)} into the value of {watched}")
            for a in args:
                self.expr(a, "read")
            return
        if callee in bc.MEMCPY_FAMILY and len(args) >= 2:
            dst, src = self._as_passed(args[0]), self._as_passed(args[1])
            dt = bc.pointee(self.storage_of(args[0]))
            st = bc.pointee(self.storage_of(args[1]))
            hf = bc.holds_float(dt, self.types)
            if hf is None:
                self.unknown(node, f"a copy into a destination the census cannot type")
            elif hf:
                de, se = dt, st
                while de and de[0] == "arr":
                    de = de[1]
                while se and se[0] == "arr":
                    se = se[1]
                if st is None or bc.canon(se, self.types) != bc.canon(de, self.types):
                    self.site("A", node, f"{bc.copy_name(callee)} into {bc.show(dt)} "
                                         f"from {bc.show(st)}")
            for n, a in enumerate(args):
                if n == 1 and src.get("kind") == "UnaryOperator" and src.get("opcode") == "&":
                    self.expr(src["inner"][0], "read")
                else:
                    self.expr(a, "read")
            return
        for a in args:
            self.expr(a, "addr" if self._by_ref(a) else "read")
        if callee in bc.MEMSET_FAMILY:
            return
        if not indirect and bc.structor_variants(callee) & self.closure_fns():
            # GIMPLE counts a method's object, `this`, as its first parameter.
            first = 1 if obj is not None and node.get("kind") != "CallExpr" else 0
            for i, a in enumerate(args):
                self.handed(node, callee, first + i, a)
                self.handed_value(node, callee, first + i, a)
            return
        why = []
        # A call that yields a reference yields a pointer, as GIMPLE gives it.
        if not discarded and node.get("valueCategory", "prvalue") == "prvalue":
            rt = self.t.of(node)
            hf = bc.holds_float(rt, self.types)
            if hf is None:
                self.unknown(node, f"the result of {callee or '(indirect)'}, of a type the "
                                   f"census cannot read")
                return
            if hf:
                why.append(f"returns {bc.show(rt)}")
        # A method's object is passed by its address (`this`).
        passed = [self._passed(a) for a in args]
        values: list[str | None] = [
            w if (w := self.member_value(a)) is not None and self.t.of(a)[0] == "ptr" else None
            for a in args]
        if obj is not None and node.get("kind") != "CallExpr":
            ot = self.t.of(obj[0])
            passed.insert(0, ot if obj[1] else ("ptr", ot))
            values.insert(0, None)
        for at, watched in zip(passed, values):
            if watched is not None:
                # A watched member's value handed out of the closure.
                why.append(f"is passed the value of {watched}")
                continue
            if at[0] == "unknown" or (at[0] == "ptr" and at[1][0] == "unknown"):
                self.unknown(node, f"an argument to {callee or '(indirect)'} the census cannot "
                                   f"type")
                return
            if at[0] == "ptr" and bc.holds_float(at[1], self.types):
                why.append(f"is passed {bc.show(at)}")
        if why:
            name = "(indirect)" if indirect else callee
            self.site("F", node, f"{name} {' and '.join(why)}", subject=name)


# ── one unit ────────────────────────────────────────────────────────────────

def direct(argv: list[str]) -> list[str]:
    """A compile as its compiler runs it: a release row's, through
    scripts/release/libds_row.py, as the command the wrapper runs, since
    clang writes the AST to standard output."""
    if len(argv) > 1 and Path(argv[1]).name == "libds_row.py":
        import libds_row
        return libds_row.command_of(argv[2:])
    return argv


def dump(unit: dict, into: Path) -> tuple[dict, str, set[str]]:
    """The unit's AST and IR, from its own argv, and the headers it read."""
    import b2d_census as bc
    shutil.rmtree(into, ignore_errors=True)
    into.mkdir(parents=True)
    argv = direct(bc._without_deps(fc._without_output(unit["argv"])))
    ast_out, ir_out, deps = into / "unit.ast.json", into / "unit.ll", into / "unit.d"
    cwd = REPO / unit["cwd"]
    with ast_out.open("w", encoding="utf-8") as fh:
        got = subprocess.run(argv + ["-fsyntax-only", "-Xclang", "-ast-dump=json"],
                             cwd=cwd, stdout=fh, stderr=subprocess.PIPE, text=True)
    if got.returncode != 0:
        raise CensusError(f"the census's AST compile failed (rc {got.returncode}): "
                          f"{shlex.join(argv)}\n{got.stderr[-3000:]}")
    cmd = argv + ["-S", "-emit-llvm", "-g", "-Xclang", "-disable-llvm-passes", "-o",
                  str(ir_out), "-MD", "-MF", str(deps)]
    got = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if got.returncode != 0 or not ir_out.is_file():
        raise CensusError(f"the census's IR compile failed (rc {got.returncode}): "
                          f"{shlex.join(cmd)}\n{got.stderr[-3000:]}")
    with ast_out.open(encoding="utf-8") as fh:
        ast = json.load(fh)
    headers = {p for ps in bc.read_deps(deps, unit["cwd"]).values() for p in ps}
    return ast, ir_out.read_text(encoding="utf-8", errors="replace"), headers


def read_unit(unit: dict, scratch: Path, closure: set[str],
              shipped: frozenset[str] = frozenset(),
              host_floats: dict[str, set[int]] | None = None):
    tag = re.sub(r"[^A-Za-z0-9_.-]", "_", unit["step"])
    old = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old, 20000))
    try:
        ast, ir, headers = dump(unit, scratch / tag)
        src = fc._repo_path(fc.source_of(unit["argv"]), unit["cwd"])
        got = ClangReader(ast, ir, unit["cwd"], headers | {src}, closure, shipped,
                          host_floats).read()
    finally:
        sys.setrecursionlimit(old)
    for s in got.sites + got.unknown:
        s.units.append(unit["step"])
    return got


def host_params(unit: dict, into: Path, shipped: frozenset[str]):
    """E's bound for a clang row: every function the shipped headers declare
    and each parameter's kind (b2d_census.classify_param's), read from the
    AST of one file including each, compiled with `unit`'s own argv."""
    import b2d_census as bc
    shutil.rmtree(into, ignore_errors=True)
    into.mkdir(parents=True)
    src = into / "shipped.c"
    order = sorted(shipped, key=lambda h: (h != "runtime/include/libds.h", h))
    src.write_text("".join(f'#include "{REPO / h}"\n' for h in order), encoding="utf-8")
    own = fc.source_of(unit["argv"])
    argv = direct(bc._without_deps(fc._without_output(
        [str(src) if a == own else a for a in unit["argv"]])))
    got = subprocess.run(argv + ["-fsyntax-only", "-Xclang", "-ast-dump=json"],
                         cwd=REPO / unit["cwd"], capture_output=True, text=True)
    if got.returncode != 0:
        raise CensusError(f"the shipped headers' AST compile failed (rc {got.returncode}): "
                          f"{shlex.join(argv)}\n{got.stderr[-3000:]}")
    ast = json.loads(got.stdout)
    stamp_locations(ast)
    t = ClangTypes(ast, unit["cwd"])
    out: dict[str, list[tuple[str, int, str]]] = {"floating": [], "holding": [],
                                                  "unknown": []}
    names = 0
    for node in ast.get("inner", []):
        if node.get("kind") != "FunctionDecl":
            continue
        file, _, _ = where(node)
        if not file or fc._repo_path(file, unit["cwd"]) not in shipped:
            continue
        names += 1
        for i, p in enumerate(c for c in node.get("inner", []) if c.get("kind") == "ParmVarDecl"):
            pt = t.of(p)
            text = (p.get("type") or {}).get("qualType", "")
            kind = _classify(pt, t.types, bc)
            if kind != "none":
                out[kind].append((node.get("name"), i, text))
    if not names:
        raise CensusError("the shipped headers' AST declares no function: the host "
                          "boundary's bound would be empty")
    return out


def _classify(t: Ty, types, bc) -> str:
    """b2d_census.classify_param, on a type this reader typed."""
    if t[0] == "unknown":
        return "unknown"
    if bc.is_floating(t):
        return "floating"
    target = t[1] if t[0] == "ptr" else t
    if target[0] == "fn":
        return "none"
    if target[0] == "rec":
        r = types.record(target[1])
        if r is None:
            return "unknown"
        if r.fields is None:
            return "none" if t[0] == "ptr" else "unknown"
    hf = bc.reaches_float(target, types)
    return "holding" if hf else ("unknown" if hf is None else "none")
