"""Conservation twin bucket map, Δ=0 invariant verification, and D1–D4 drift checks."""

from __future__ import annotations

from collections import defaultdict
from typing import Mapping, Sequence

from .types import (
    Assign,
    BUCKET_ABSENT,
    BUCKET_ACTIVE,
    BUCKET_AWAY,
    BUCKET_LEAVE_WOFF,
    BUCKET_RESERVE,
    BUCKET_REST,
    ConservationReport,
    DriftFlag,
    Officer,
    StationSnapshot,
)

STATUS_TO_BUCKET: dict[str, str] = {
    "ACTIVE_DUTY": BUCKET_ACTIVE,
    "POST_NIGHT_REST": BUCKET_REST,
    "W_OFF": BUCKET_LEAVE_WOFF,
    "CL": BUCKET_LEAVE_WOFF,
    "EL": BUCKET_LEAVE_WOFF,
    "C_OFF": BUCKET_LEAVE_WOFF,
    "COM_LEAVE": BUCKET_LEAVE_WOFF,
    "ABSENT": BUCKET_ABSENT,
    "TRAINING": BUCKET_AWAY,
    "OOD": BUCKET_AWAY,
    "OUT_OF_DISTRICT": BUCKET_AWAY,
    "SPL_DUTY": BUCKET_AWAY,
    "AVAILABLE": BUCKET_RESERVE,
    "DUE_FROM_LEAVE": BUCKET_RESERVE,
}


def bucket_for_status(status: str) -> str:
    """Map a personnel duty_status_t to its single conservation bucket."""
    return STATUS_TO_BUCKET.get(status, BUCKET_RESERVE)


def check_conservation(
    snap: StationSnapshot,
    assignments: Sequence[Assign],
    buckets: Mapping[tuple[str, str], str],
    *,
    rollcall_ids: frozenset[str] | None = None,
    dual_charge_ids: frozenset[tuple[str, str]] | None = None,
) -> ConservationReport:
    """Verify Σ_b count(bucket=b, rank) == actual[rank] for every block (Δ=0 invariant).

    Auxiliary HG/WHG officers are excluded from regular sanctioned/actual counts.
    """
    non_aux: list[Officer] = [o for o in snap.officers if not o.aux]
    non_aux_by_id: dict[str, Officer] = {o.id: o for o in non_aux}
    actual_ids: frozenset[str] = frozenset(non_aux_by_id.keys())
    rc_ids = rollcall_ids if rollcall_ids is not None else snap.rollcall_ids

    assigns_by_block_officer: dict[tuple[str, str], list[Assign]] = defaultdict(list)
    for a in assignments:
        assigns_by_block_officer[(a.block_id, a.officer_id)].append(a)

    missing: list[tuple[str, str]] = []
    double: list[tuple[str, str]] = []
    unrecorded_transitions: list[tuple[str, str]] = []
    not_in_rollcall: list[tuple[str, str]] = []
    per_block: dict[str, dict[str, int]] = {}
    per_rank: dict[str, dict[str, int]] = {}

    total_delta = 0
    dc_override = dual_charge_ids or frozenset()

    for blk in snap.blocks:
        bucket_counts: dict[str, int] = defaultdict(int)
        rank_counts: dict[str, int] = defaultdict(int)
        actual_rank_counts: dict[str, int] = defaultdict(int)
        for o in non_aux:
            actual_rank_counts[o.rank] += 1

        seen_in_blk: set[str] = set()
        for oid in sorted(actual_ids):
            key = (oid, blk.id)
            if key not in buckets:
                missing.append((blk.id, oid))
                total_delta += 1
                continue
            b = buckets[key]
            bucket_counts[b] += 1
            rank_counts[non_aux_by_id[oid].rank] += 1
            seen_in_blk.add(oid)

            # Check overlapping assignments without dual_charge (D2)
            alist = assigns_by_block_officer.get((blk.id, oid), [])
            if len(alist) > 1:
                for i in range(len(alist)):
                    for j in range(i + 1, len(alist)):
                        a1, a2 = alist[i], alist[j]
                        if a1.start < a2.end and a1.end > a2.start:
                            allowed = (
                                a1.dual_charge
                                or a2.dual_charge
                                or ((blk.id, oid) in dc_override)
                            )
                            if not allowed:
                                pair = (blk.id, oid)
                                if pair not in double:
                                    double.append(pair)
                                    total_delta += 1

            # Check unrecorded DUE_FROM_LEAVE -> ACTIVE transition (D3)
            if alist:
                o = non_aux_by_id[oid]
                for sp in o.statuses:
                    if sp.status == "DUE_FROM_LEAVE" and sp.overlaps(blk.start, blk.end):
                        unrecorded_transitions.append((blk.id, oid))
                        break

            # Check day assignment not present in roll-call pool (D4)
            if alist and rc_ids is not None and not blk.is_night and oid not in rc_ids:
                not_in_rollcall.append((blk.id, oid))

        # Check rank-wise deltas
        for r, act_n in actual_rank_counts.items():
            if rank_counts.get(r, 0) != act_n:
                total_delta += abs(act_n - rank_counts.get(r, 0))
            per_rank[f"{blk.id}:{r}"] = {
                "actual": act_n,
                "bucketed": rank_counts.get(r, 0),
                "delta": act_n - rank_counts.get(r, 0),
            }

        per_block[blk.id] = {
            "actual": len(actual_ids),
            "bucketed": len(seen_in_blk),
            "delta": len(actual_ids) - len(seen_in_blk),
            **dict(bucket_counts),
        }

    ok = total_delta == 0 and not missing and not double
    return ConservationReport(
        delta=total_delta,
        ok=ok,
        missing=tuple(missing),
        double=tuple(double),
        unrecorded_transitions=tuple(unrecorded_transitions),
        not_in_rollcall=tuple(not_in_rollcall),
        per_block=per_block,
        per_rank=per_rank,
    )


def detect_drifts(
    snap: StationSnapshot,
    assignments: Sequence[Assign],
    buckets: Mapping[tuple[str, str], str],
    *,
    rollcall_ids: frozenset[str] | None = None,
) -> tuple[DriftFlag, ...]:
    """Return structured D1–D4 board drift flags."""
    report = check_conservation(
        snap, assignments, buckets, rollcall_ids=rollcall_ids
    )
    flags: list[DriftFlag] = []
    for blk_id, oid in report.missing:
        flags.append(
            DriftFlag(
                kind="MISSING",
                block_id=blk_id,
                officer_id=oid,
                detail={"rule": "D1", "message": "officer missing from bucket map"},
            )
        )
    for blk_id, oid in report.double:
        flags.append(
            DriftFlag(
                kind="DOUBLE",
                block_id=blk_id,
                officer_id=oid,
                detail={
                    "rule": "D2",
                    "message": "double-booked without dual_charge flag",
                },
            )
        )
    for blk_id, oid in report.unrecorded_transitions:
        flags.append(
            DriftFlag(
                kind="UNRECORDED_TRANSITION",
                block_id=blk_id,
                officer_id=oid,
                detail={
                    "rule": "D3",
                    "message": "DUE_FROM_LEAVE->ACTIVE transition not recorded at roll-call",
                },
            )
        )
    for blk_id, oid in report.not_in_rollcall:
        flags.append(
            DriftFlag(
                kind="NOT_IN_ROLLCALL",
                block_id=blk_id,
                officer_id=oid,
                detail={
                    "rule": "D4",
                    "message": "day assignment absent from roll-call pool",
                },
            )
        )
    return tuple(flags)
