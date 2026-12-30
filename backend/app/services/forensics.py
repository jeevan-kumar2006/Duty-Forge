"""Override Forensics: directional burden Δ, Gini, local embedder + k-means clustering.

Uses clean offline deterministic hashing/TF-IDF embeddings when
`sentence-transformers` model weights are not cached locally (no SaaS calls).
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np
from sklearn.cluster import KMeans
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from engine import gini as engine_gini

from ..models.dynamic import Override, StrainLedger
from ..models.static import Personnel, Station

VAGUE_PHRASES = (
    "as per order",
    "admin",
    "admin reason",
    "routine",
    "requested",
    "adjustment",
    "office order",
    "verbal",
    "misc",
    "other",
    "ok",
    "changed",
)

EMBED_DIM = 384


def _tokenize(text: str) -> List[str]:
    return re.findall(r"[a-zA-Z0-9\u0C80-\u0CFF]+", (text or "").lower())


def embed_reason_local(text: str, dim: int = EMBED_DIM) -> List[float]:
    """Deterministic local 384-d signed-hash embedding (offline fallback for MiniLM).

    Captures lexical + bigram similarity cleanly with zero external network calls.
    """
    vec = np.zeros(dim, dtype=np.float32)
    tokens = _tokenize(text)
    if not tokens:
        return vec.tolist()
    grams = list(tokens) + [f"{tokens[i]}_{tokens[i+1]}" for i in range(len(tokens) - 1)]
    for g in grams:
        h = hashlib.blake2b(g.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % dim
        sign = 1.0 if (h[4] & 1) == 0 else -1.0
        vec[idx] += sign
    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return [round(float(x), 6) for x in vec]


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    va = np.asarray(a, dtype=np.float32)
    vb = np.asarray(b, dtype=np.float32)
    na = float(np.linalg.norm(va))
    nb = float(np.linalg.norm(vb))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return float(np.dot(va, vb) / (na * nb))


def _is_vague_text(text: str, vague_tau: float = 0.8) -> bool:
    t = (text or "").strip().lower()
    if len(t) < 20:
        return True
    if any(p in t for p in VAGUE_PHRASES) and len(t) < 40:
        return True
    v_text = embed_reason_local(t)
    v_ref = embed_reason_local("as per order admin reason routine adjustment")
    return _cosine(v_text, v_ref) >= (vague_tau * 0.5)


async def compute_burden(
    db: AsyncSession,
    *,
    station_ids: Optional[Set[int]] = None,
    days: int = 60,
) -> Dict[str, Any]:
    """Directional override burden B_o = Σ su_added - Σ su_removed per officer."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    q = select(Override).where(Override.at >= since)
    if station_ids is not None:
        if not station_ids:
            return {"days": days, "officers": [], "flags": []}
        q = q.where(Override.station_id.in_(station_ids))
    overrides = list((await db.execute(q)).scalars().all())

    p_res = await db.execute(select(Personnel))
    people = {p.id: p for p in p_res.scalars().all()}
    st_res = await db.execute(select(Station))
    stations = {s.id: s for s in st_res.scalars().all()}

    su_added: Dict[str, float] = defaultdict(float)
    su_removed: Dict[str, float] = defaultdict(float)
    removals_count: Dict[str, int] = defaultdict(int)
    additions_count: Dict[str, int] = defaultdict(int)
    actor_beneficiary: Dict[Tuple[str, str], int] = defaultdict(int)
    actor_total_rem: Dict[str, int] = defaultdict(int)

    for ov in overrides:
        if ov.removed_personnel:
            su_removed[ov.removed_personnel] += float(ov.burden_su_removed or 0)
            removals_count[ov.removed_personnel] += 1
            actor_beneficiary[(ov.actor, ov.removed_personnel)] += 1
            actor_total_rem[ov.actor] += 1
        if ov.added_personnel:
            su_added[ov.added_personnel] += float(ov.burden_su_added or 0)
            additions_count[ov.added_personnel] += 1

    touched_ids = sorted(set(su_added.keys()) | set(su_removed.keys()))
    net_values = [su_added[pid] - su_removed[pid] for pid in touched_ids]
    mean = float(np.mean(net_values)) if net_values else 0.0
    std = float(np.std(net_values)) if len(net_values) > 1 else 0.0

    rows: List[Dict[str, Any]] = []
    flags: List[Dict[str, Any]] = []
    for pid in touched_ids:
        p = people.get(pid)
        st = stations.get(p.station_id) if p else None
        radar_cfg = ((st.rule_config_json or {}).get("radar") if st else None) or {}
        z_thresh = float(radar_cfg.get("z_flag", 2.0))
        net = round(su_added[pid] - su_removed[pid], 2)
        z = round((net - mean) / std, 2) if std > 1e-6 else 0.0
        flag_kind: Optional[str] = None
        if z <= -z_thresh or removals_count[pid] >= 8:
            flag_kind = "REPEATEDLY_RELIEVED"
        elif z >= z_thresh or additions_count[pid] >= 8:
            flag_kind = "BURDEN_ABSORBER"
        row = {
            "personnel_id": pid,
            "label": p.label if p else pid,
            "belt_no": p.belt_no if p else "",
            "rank": p.rank if p else "",
            "station_id": p.station_id if p else None,
            "station_name": st.name_en if st else None,
            "su_added": round(su_added[pid], 2),
            "su_removed": round(su_removed[pid], 2),
            "net_burden_su": net,
            "additions": additions_count[pid],
            "removals": removals_count[pid],
            "z_score": z,
            "flag": flag_kind,
        }
        rows.append(row)
        if flag_kind:
            flags.append(
                {
                    "kind": flag_kind,
                    "advisory": True,
                    "station_id": row["station_id"],
                    "station_name": row["station_name"],
                    "personnel_id": pid,
                    "label": row["label"],
                    "metric": net,
                    "z_score": z,
                    "detail": (
                        f"{row['label']} removed {removals_count[pid]}x (-{round(su_removed[pid],1)} SU)"
                        if flag_kind == "REPEATEDLY_RELIEVED"
                        else f"{row['label']} absorbed {additions_count[pid]}x (+{round(su_added[pid],1)} SU)"
                    ),
                }
            )

    # Actor beneficiary concentration flags (reads station.rule_config_json["radar"]["concentration"])
    for (actor_id, ben_id), cnt in actor_beneficiary.items():
        tot = actor_total_rem.get(actor_id, 0)
        p = people.get(ben_id)
        st = stations.get(p.station_id) if p else None
        conc_thresh = float((((st.rule_config_json or {}).get("radar") if st else None) or {}).get("concentration", 0.6))
        if tot >= 5 and (cnt / tot) > conc_thresh:
            flags.append(
                {
                    "kind": "BENEFICIARY_CONCENTRATION",
                    "advisory": True,
                    "station_id": p.station_id if p else None,
                    "personnel_id": ben_id,
                    "label": p.label if p else ben_id,
                    "metric": round(cnt / tot, 2),
                    "detail": f"Actor {actor_id} directed {cnt}/{tot} ({round(100*cnt/tot)}%) removals to {p.label if p else ben_id}",
                }
            )

    rows.sort(key=lambda r: r["net_burden_su"])
    return {"days": days, "mean_net_su": round(mean, 2), "std_net_su": round(std, 2), "officers": rows, "flags": flags}


async def compute_station_gini(
    db: AsyncSession,
    *,
    station_ids: Optional[Set[int]] = None,
    days: int = 28,
) -> Dict[str, Any]:
    """Station Equity Gini on 28-d SU across active non-auxiliary officers."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).date()
    st_q = select(Station)
    if station_ids is not None:
        st_q = st_q.where(Station.id.in_(station_ids))
    stations = list((await db.execute(st_q)).scalars().all())

    results: List[Dict[str, Any]] = []
    for st in stations:
        p_res = await db.execute(
            select(Personnel.id).where(
                Personnel.station_id == st.id,
                Personnel.active.is_(True),
                Personnel.is_auxiliary.is_(False),
            )
        )
        p_ids = list(p_res.scalars().all())
        if not p_ids:
            results.append({"station_id": st.id, "station_code": st.code, "station_name": st.name_en, "gini": 0.0, "alert": False, "mean_su": 0.0})
            continue
        sl_res = await db.execute(
            select(StrainLedger).where(
                StrainLedger.personnel_id.in_(p_ids),
                StrainLedger.on_date >= since,
            )
        )
        totals = {pid: 0.0 for pid in p_ids}
        for sl in sl_res.scalars().all():
            totals[sl.personnel_id] = totals.get(sl.personnel_id, 0.0) + float(sl.su or 0)
        vals = list(totals.values())
        g = round(float(engine_gini(vals)), 4)
        gini_thresh = float(((st.rule_config_json or {}).get("radar") or {}).get("gini_alert", 0.15))
        results.append(
            {
                "station_id": st.id,
                "station_code": st.code,
                "station_name": st.name_en,
                "station_name_kn": st.name_kn,
                "gini": g,
                "alert": g > gini_thresh,
                "gini_alert_threshold": gini_thresh,
                "mean_su": round(float(np.mean(vals)), 2) if vals else 0.0,
                "min_su": round(float(min(vals)), 2) if vals else 0.0,
                "max_su": round(float(max(vals)), 2) if vals else 0.0,
                "officer_count": len(p_ids),
            }
        )
    return {"days": days, "gini_alert_threshold": 0.15, "stations": results}


async def compute_reason_clusters(
    db: AsyncSession,
    *,
    station_ids: Optional[Set[int]] = None,
    days: int = 60,
) -> Dict[str, Any]:
    """Cluster override reasons via k-means over local 384-d embeddings."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    q = select(Override).where(Override.at >= since)
    if station_ids is not None:
        if not station_ids:
            return {"days": days, "clusters": [], "vague_ratio": 0.0, "embedder": "local-hash-384"}
        q = q.where(Override.station_id.in_(station_ids))
    overrides = list((await db.execute(q)).scalars().all())
    if not overrides:
        return {"days": days, "clusters": [], "vague_ratio": 0.0, "embedder": "local-hash-384"}

    vecs: List[List[float]] = []
    texts: List[str] = []
    vague_flags: List[bool] = []
    for ov in overrides:
        v = ov.reason_vec if isinstance(ov.reason_vec, list) and len(ov.reason_vec) == EMBED_DIM else embed_reason_local(ov.reason_text)
        vecs.append(v)
        texts.append(ov.reason_text)
        vague_flags.append(_is_vague_text(ov.reason_text))

    mat = np.asarray(vecs, dtype=np.float32)
    k = min(3, max(1, len(overrides) // 3))
    if len(overrides) < 3:
        labels = [0] * len(overrides)
    else:
        km = KMeans(n_clusters=k, random_state=2026, n_init=10)
        labels = km.fit_predict(mat).tolist()

    clusters_raw: Dict[int, List[int]] = defaultdict(list)
    for idx, cid in enumerate(labels):
        clusters_raw[cid].append(idx)

    clusters: List[Dict[str, Any]] = []
    for cid, idxs in sorted(clusters_raw.items()):
        c_texts = [texts[i] for i in idxs]
        c_vague = sum(1 for i in idxs if vague_flags[i])
        vague_share = c_vague / len(idxs)
        tok_counts = Counter(t for txt in c_texts for t in _tokenize(txt) if len(t) > 2)
        top_terms = [w for w, _ in tok_counts.most_common(4)]
        tag = "VAGUE" if vague_share >= 0.5 else "SPECIFIC"
        clusters.append(
            {
                "cluster_id": cid,
                "label": tag,
                "count": len(idxs),
                "vague_count": c_vague,
                "vague_share": round(vague_share, 2),
                "top_terms": top_terms,
                "samples": list(dict.fromkeys(c_texts))[:4],
            }
        )

    total_vague = sum(1 for f in vague_flags if f)
    return {
        "days": days,
        "total_overrides": len(overrides),
        "vague_count": total_vague,
        "vague_ratio": round(total_vague / len(overrides), 2),
        "embedder": "local-hash-384 (offline deterministic fallback for MiniLM-L12-v2)",
        "clusters": clusters,
    }
