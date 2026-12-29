"""0/1/2-hop augmenting-path domino relief solver for CRITICAL_HANDOVER posts (§4.9)."""

from __future__ import annotations

from typing import Sequence

from .gates import first_failing_gate
from .rules import RuleConfig
from .strain import slot_strain_su
from .types import (
    Assign,
    CRITICALITY_ORDER,
    Cliff,
    DominoMove,
    DominoPlan,
    Officer,
    RosterProposal,
    SlotSpec,
    StationSnapshot,
)


def _disrupt_cost(
    officer: Officer,
    from_slot: SlotSpec | None,
    to_slot: SlotSpec,
    cfg: RuleConfig,
    *,
    handover_gap_minutes: float = 0.0,
) -> tuple[float, float]:
    to_su = slot_strain_su(to_slot, cfg)
    from_su = slot_strain_su(from_slot, cfg) if from_slot is not None else 0.0
    delta_su = round(to_su - from_su, 4)
    crit_loss = (
        float(CRITICALITY_ORDER.get(from_slot.criticality, 1))
        if from_slot is not None
        else 0.0
    )
    cost = (
        cfg.domino_alpha * abs(delta_su)
        + cfg.domino_beta * crit_loss
        + cfg.domino_gamma * handover_gap_minutes
    )
    return (round(cost, 4), delta_su)


def _eligible_ignoring_slot(
    officer: Officer,
    target_slot: SlotSpec,
    cfg: RuleConfig,
    all_assigns: Sequence[Assign],
    *,
    ignore_slot_ids: frozenset[str] = frozenset(),
    absent_id: str = "",
) -> bool:
    if officer.id == absent_id:
        return False
    remaining = [
        a
        for a in all_assigns
        if a.officer_id == officer.id and a.slot_id not in ignore_slot_ids
    ]
    fail = first_failing_gate(
        officer,
        target_slot,
        cfg,
        existing_assignments=remaining,
    )
    return fail is None


def domino(
    snap: StationSnapshot,
    proposal: RosterProposal,
    broken_slot: SlotSpec | str,
    absent_officer_id: str,
    *,
    max_hops: int | None = None,
) -> DominoPlan | None:
    """Find minimum-disruption 0/1/2-hop relief plan for a broken critical slot.

    Deterministic donor ordering: (criticality ASC, score ASC, officer_id ASC).
    """
    cfg: RuleConfig = snap.cfg
    hops_limit = cfg.domino_max_hops if max_hops is None else max_hops
    slots_by_id = {s.id: s for s in snap.slots}
    officers_by_id = {o.id: o for o in snap.officers}

    if isinstance(broken_slot, str):
        target = slots_by_id.get(broken_slot)
        if target is None:
            return DominoPlan(
                trigger_slot_id=broken_slot,
                absent_officer_id=absent_officer_id,
                hops=0,
                moves=(),
                cost=0.0,
                ok=False,
                reason=f"unknown slot {broken_slot}",
            )
    else:
        target = broken_slot

    active_assigns = [
        a
        for a in proposal.assignments
        if not (a.slot_id == target.id and a.officer_id == absent_officer_id)
    ]
    assigned_ids_in_blk = {
        a.officer_id
        for a in active_assigns
        if a.block_id == target.block_id
    }
    reserves = sorted(
        (
            o
            for o in snap.officers
            if o.id != absent_officer_id and o.id not in assigned_ids_in_blk
        ),
        key=lambda o: (o.history.su_28d, o.belt_no, o.id),
    )

    # ---- Hop 0: Direct reserve replacement ----
    eligible_reserves = [
        o
        for o in reserves
        if _eligible_ignoring_slot(
            o, target, cfg, active_assigns, absent_id=absent_officer_id
        )
    ]
    if eligible_reserves:
        r0 = eligible_reserves[0]
        return DominoPlan(
            trigger_slot_id=target.id,
            absent_officer_id=absent_officer_id,
            hops=0,
            moves=(
                DominoMove(
                    officer_id=r0.id,
                    from_slot_id=None,
                    to_slot_id=target.id,
                    action="ASSIGN_RESERVE",
                    disruption_cost=0.0,
                    delta_su=slot_strain_su(target, cfg),
                    detail=f"reserve {r0.id} covers {target.tpl_code}",
                ),
            ),
            cost=0.0,
            ok=True,
            reason="0-hop reserve replacement",
        )

    if hops_limit < 1:
        return None

    target_crit = CRITICALITY_ORDER.get(target.criticality, 1)

    def donors_for(slot: SlotSpec, exclude_officers: frozenset[str]) -> list[tuple[Officer, SlotSpec, Assign]]:
        s_crit = CRITICALITY_ORDER.get(slot.criticality, 1)
        out: list[tuple[Officer, SlotSpec, Assign]] = []
        for a in active_assigns:
            if a.officer_id in exclude_officers or a.officer_id == absent_officer_id:
                continue
            t = slots_by_id.get(a.slot_id)
            if t is None:
                continue
            # Overlapping or same block, strictly lower criticality
            if not (t.start < slot.end and t.end > slot.start):
                continue
            if CRITICALITY_ORDER.get(t.criticality, 1) >= s_crit:
                continue
            o = officers_by_id.get(a.officer_id)
            if o is None:
                continue
            out.append((o, t, a))
        out.sort(
            key=lambda item: (
                CRITICALITY_ORDER.get(item[1].criticality, 1),
                float(item[2].explain.get("score", 0.0)),
                item[0].id,
            )
        )
        return out

    best: DominoPlan | None = None

    def consider(plan: DominoPlan) -> None:
        nonlocal best
        if best is None or (plan.cost, plan.hops, plan.moves[0].officer_id) < (
            best.cost,
            best.hops,
            best.moves[0].officer_id,
        ):
            best = plan

    # ---- Hop 1 & Hop 2 augmenting paths ----
    for b, t, _ in donors_for(target, frozenset()):
        if not _eligible_ignoring_slot(
            b,
            target,
            cfg,
            active_assigns,
            ignore_slot_ids=frozenset({t.id}),
            absent_id=absent_officer_id,
        ):
            continue
        c1, dsu1 = _disrupt_cost(b, t, target, cfg)

        # Hop 1: reserve covers donor slot t
        t_reserves = [
            o
            for o in reserves
            if o.id != b.id
            and _eligible_ignoring_slot(
                o, t, cfg, active_assigns, absent_id=absent_officer_id
            )
        ]
        if t_reserves:
            c = t_reserves[0]
            c2, dsu2 = _disrupt_cost(c, None, t, cfg)
            total = round(c1 + c2, 4)
            consider(
                DominoPlan(
                    trigger_slot_id=target.id,
                    absent_officer_id=absent_officer_id,
                    hops=1,
                    moves=(
                        DominoMove(
                            officer_id=b.id,
                            from_slot_id=t.id,
                            to_slot_id=target.id,
                            action="MOVE",
                            disruption_cost=c1,
                            delta_su=dsu1,
                            detail=f"{b.id}: {t.tpl_code} -> {target.tpl_code}",
                        ),
                        DominoMove(
                            officer_id=c.id,
                            from_slot_id=None,
                            to_slot_id=t.id,
                            action="ASSIGN_RESERVE",
                            disruption_cost=c2,
                            delta_su=dsu2,
                            detail=f"reserve {c.id} covers {t.tpl_code}",
                        ),
                    ),
                    cost=total,
                    ok=True,
                    reason="1-hop augmenting swap",
                )
            )
            continue

        if hops_limit < 2:
            continue

        # Hop 2: donor d leaves u -> covers t; reserve e covers u (or drop u if GENERAL)
        for d, u, _ in donors_for(t, frozenset({b.id})):
            if not _eligible_ignoring_slot(
                d,
                t,
                cfg,
                active_assigns,
                ignore_slot_ids=frozenset({u.id}),
                absent_id=absent_officer_id,
            ):
                continue
            cd, dsud = _disrupt_cost(d, u, t, cfg)

            u_reserves = [
                o
                for o in reserves
                if o.id not in (b.id, d.id)
                and _eligible_ignoring_slot(
                    o, u, cfg, active_assigns, absent_id=absent_officer_id
                )
            ]
            if u_reserves:
                e = u_reserves[0]
                ce, dsue = _disrupt_cost(e, None, u, cfg)
                total = round(c1 + cd + ce, 4)
                consider(
                    DominoPlan(
                        trigger_slot_id=target.id,
                        absent_officer_id=absent_officer_id,
                        hops=2,
                        moves=(
                            DominoMove(
                                officer_id=b.id,
                                from_slot_id=t.id,
                                to_slot_id=target.id,
                                action="MOVE",
                                disruption_cost=c1,
                                delta_su=dsu1,
                                detail=f"{b.id}: {t.tpl_code} -> {target.tpl_code}",
                            ),
                            DominoMove(
                                officer_id=d.id,
                                from_slot_id=u.id,
                                to_slot_id=t.id,
                                action="MOVE",
                                disruption_cost=cd,
                                delta_su=dsud,
                                detail=f"{d.id}: {u.tpl_code} -> {t.tpl_code}",
                            ),
                            DominoMove(
                                officer_id=e.id,
                                from_slot_id=None,
                                to_slot_id=u.id,
                                action="ASSIGN_RESERVE",
                                disruption_cost=ce,
                                delta_su=dsue,
                                detail=f"reserve {e.id} covers {u.tpl_code}",
                            ),
                        ),
                        cost=total,
                        ok=True,
                        reason="2-hop augmenting path",
                    )
                )
            elif u.criticality == cfg.domino_drop_allowed_criticality and target_crit > 1:
                drop_cost = float(cfg.domino_drop_penalty)
                total = round(c1 + cd + drop_cost, 4)
                consider(
                    DominoPlan(
                        trigger_slot_id=target.id,
                        absent_officer_id=absent_officer_id,
                        hops=2,
                        moves=(
                            DominoMove(
                                officer_id=b.id,
                                from_slot_id=t.id,
                                to_slot_id=target.id,
                                action="MOVE",
                                disruption_cost=c1,
                                delta_su=dsu1,
                                detail=f"{b.id}: {t.tpl_code} -> {target.tpl_code}",
                            ),
                            DominoMove(
                                officer_id=d.id,
                                from_slot_id=u.id,
                                to_slot_id=t.id,
                                action="MOVE",
                                disruption_cost=cd,
                                delta_su=dsud,
                                detail=f"{d.id}: {u.tpl_code} -> {t.tpl_code}",
                            ),
                            DominoMove(
                                officer_id="",
                                from_slot_id=u.id,
                                to_slot_id=None,
                                action="DROP",
                                disruption_cost=drop_cost,
                                delta_su=0.0,
                                detail=f"drop {u.criticality} slot {u.tpl_code} ({u.id})",
                            ),
                        ),
                        cost=total,
                        ok=True,
                        reason="2-hop augmenting path with GENERAL slot drop",
                        dropped_slots=(u.id,),
                    )
                )

    return best


def domino_preview(cliffs: Sequence[Cliff]) -> tuple[str, ...]:
    """Lightweight suggestions for shockwave cliffs without mutating any proposal."""
    if not cliffs:
        return ()
    suggestions: list[str] = []
    for c in cliffs[:3]:
        suggestions.append(
            f"pre-arrange domino/harvest relief for {c.tpl_code} on {c.start:%Y-%m-%d %H:%M} (slack {c.new_slack})"
        )
    return tuple(suggestions)
