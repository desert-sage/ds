# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""GENERATED — do not edit; regenerate it. A drift check fails if this
file and its sources have drifted apart.

The atom registry for pyds: the map the C reader gets from
atom_registry.{h,c}. Sources: proto/atom.proto (number <-> body message,
[RFCS.16.1]), [RFCS.3.1] + [RDSC.7.1] (container-legality column).

An atom is named by its body message: `AtomKind.FACT_ASSERT`,
value 1, `.message` "FactAssert". The field number is the whole of an
atom's wire identity ([RFCS.16.1]).
"""

import enum

# [RFCS.17.1] container-legality. A bitmask: an atom may be legal in both.
LEGAL_DSC = 0x1
LEGAL_STREAM = 0x2
LEGAL_BOTH = LEGAL_DSC | LEGAL_STREAM

# field number -> (body message, legality bitmask).
REGISTRY: dict[int, tuple[str, int]] = {
       1: ("FactAssert", LEGAL_STREAM),
       2: ("FactRetract", LEGAL_STREAM),
       3: ("ClockAdvance", LEGAL_STREAM),
       4: ("PumpBoundary", LEGAL_STREAM),
       5: ("ExternalAssert", LEGAL_STREAM),
       6: ("CacheSeed", LEGAL_STREAM),
     128: ("RealtimeContract", LEGAL_DSC),
     129: ("SeriesBackendIntervalPulse", LEGAL_DSC),
     130: ("SeriesBackendNumericIntegral", LEGAL_DSC),
     131: ("InitialFact", LEGAL_DSC),
     132: ("InitialCacheSeed", LEGAL_DSC),
     256: ("SchemaDef", LEGAL_BOTH),
     257: ("Slot", LEGAL_BOTH),
     258: ("StreamHeader", LEGAL_STREAM),
     261: ("RuleFireAnnotation", LEGAL_STREAM),
     262: ("CallIssued", LEGAL_STREAM),
     263: ("DscHeader", LEGAL_DSC),
     264: ("DialectInfo", LEGAL_DSC),
     265: ("CapabilityInfo", LEGAL_DSC),
     267: ("DsSource", LEGAL_DSC),
     268: ("AlphaNode", LEGAL_DSC),
     269: ("BetaNode", LEGAL_DSC),
     270: ("TerminalNode", LEGAL_DSC),
     287: ("OracleActivated", LEGAL_DSC),
     288: ("OracleEmit", LEGAL_DSC),
     289: ("OraclePublish", LEGAL_DSC),
     290: ("OracleCall", LEGAL_DSC),
     291: ("OracleCacheSet", LEGAL_DSC),
     292: ("OracleCacheDelete", LEGAL_DSC),
     294: ("OracleLog", LEGAL_DSC),
     296: ("OracleRetract", LEGAL_DSC),
     297: ("OracleWorkingMemory", LEGAL_DSC),
     298: ("CompiledCode", LEGAL_DSC),
     299: ("SchemaLogical", LEGAL_DSC),
     300: ("SchemaTtl", LEGAL_DSC),
     301: ("Hydration", LEGAL_DSC),
     302: ("SchemaSource", LEGAL_DSC),
     303: ("LineSpan", LEGAL_DSC),
     304: ("DocString", LEGAL_DSC),
     307: ("RuleCooldown", LEGAL_DSC),
     309: ("RuleSource", LEGAL_DSC),
     310: ("RuleDebugName", LEGAL_DSC),
     311: ("ServiceDef", LEGAL_DSC),
     312: ("SeriesBackendWelfordEwma", LEGAL_DSC),
     313: ("SeriesBackendRingBuffer", LEGAL_DSC),
     314: ("SeriesBackendMonotonicDeque", LEGAL_DSC),
     315: ("SeriesBackendFifoDeque", LEGAL_DSC),
     316: ("SeriesBackendReservoir", LEGAL_DSC),
     317: ("TestCase", LEGAL_DSC),
     318: ("TestFact", LEGAL_DSC),
     319: ("TestCacheSeed", LEGAL_DSC),
     320: ("TestResponse", LEGAL_DSC),
     321: ("TestReply", LEGAL_DSC),
     324: ("OracleExclusive", LEGAL_DSC),
     325: ("ComputationError", LEGAL_STREAM),
     326: ("FactEmit", LEGAL_STREAM),
     327: ("FactWithdraw", LEGAL_STREAM),
     328: ("TypeError", LEGAL_STREAM),
     329: ("BoundsError", LEGAL_STREAM),
     330: ("EngineError", LEGAL_STREAM),
     331: ("FactPublish", LEGAL_STREAM),
}

# field number -> the proto message its body parses as ([RFCS.16.1]).
MESSAGE_BY_FIELD: dict[int, str] = {
    number: message for number, (message, _) in REGISTRY.items()
}

FIELD_BY_MESSAGE: dict[str, int] = {
    message: number for number, message in MESSAGE_BY_FIELD.items()
}


class AtomKind(enum.IntEnum):
    """An allocated atom: its value is the field number, its name the
    body message in constant spelling, `.message` the body message."""

    FACT_ASSERT                     = 1
    FACT_RETRACT                    = 2
    CLOCK_ADVANCE                   = 3
    PUMP_BOUNDARY                   = 4
    EXTERNAL_ASSERT                 = 5
    CACHE_SEED                      = 6
    REALTIME_CONTRACT               = 128
    SERIES_BACKEND_INTERVAL_PULSE   = 129
    SERIES_BACKEND_NUMERIC_INTEGRAL = 130
    INITIAL_FACT                    = 131
    INITIAL_CACHE_SEED              = 132
    SCHEMA_DEF                      = 256
    SLOT                            = 257
    STREAM_HEADER                   = 258
    RULE_FIRE_ANNOTATION            = 261
    CALL_ISSUED                     = 262
    DSC_HEADER                      = 263
    DIALECT_INFO                    = 264
    CAPABILITY_INFO                 = 265
    DS_SOURCE                       = 267
    ALPHA_NODE                      = 268
    BETA_NODE                       = 269
    TERMINAL_NODE                   = 270
    ORACLE_ACTIVATED                = 287
    ORACLE_EMIT                     = 288
    ORACLE_PUBLISH                  = 289
    ORACLE_CALL                     = 290
    ORACLE_CACHE_SET                = 291
    ORACLE_CACHE_DELETE             = 292
    ORACLE_LOG                      = 294
    ORACLE_RETRACT                  = 296
    ORACLE_WORKING_MEMORY           = 297
    COMPILED_CODE                   = 298
    SCHEMA_LOGICAL                  = 299
    SCHEMA_TTL                      = 300
    HYDRATION                       = 301
    SCHEMA_SOURCE                   = 302
    LINE_SPAN                       = 303
    DOC_STRING                      = 304
    RULE_COOLDOWN                   = 307
    RULE_SOURCE                     = 309
    RULE_DEBUG_NAME                 = 310
    SERVICE_DEF                     = 311
    SERIES_BACKEND_WELFORD_EWMA     = 312
    SERIES_BACKEND_RING_BUFFER      = 313
    SERIES_BACKEND_MONOTONIC_DEQUE  = 314
    SERIES_BACKEND_FIFO_DEQUE       = 315
    SERIES_BACKEND_RESERVOIR        = 316
    TEST_CASE                       = 317
    TEST_FACT                       = 318
    TEST_CACHE_SEED                 = 319
    TEST_RESPONSE                   = 320
    TEST_REPLY                      = 321
    ORACLE_EXCLUSIVE                = 324
    COMPUTATION_ERROR               = 325
    FACT_EMIT                       = 326
    FACT_WITHDRAW                   = 327
    TYPE_ERROR                      = 328
    BOUNDS_ERROR                    = 329
    ENGINE_ERROR                    = 330
    FACT_PUBLISH                    = 331

    @property
    def message(self) -> str:
        return MESSAGE_BY_FIELD[self.value]
