"""CogMem-Gherkin: Four-stage Cognitive Memory Engine with FTS5, Spreading Activation & Approval Gate."""

from __future__ import annotations

import datetime
import json
import math
import re
import secrets
import sqlite3
from typing import Any

from core.db import now_str
from core import llm_gateway

TIER_LABELS = {
    "principle": "核心原则",
    "procedure": "办事方法",
    "experience": "实战经验",
}

ORIGIN_LABELS = {
    "prototype_seed": "出厂自带",
    "instance_learned": "对话学到的",
}


def gherkin_to_plain_card(gherkin_text: str, title: str = "") -> dict[str, str]:
    """Translate internal Gherkin rules into plain beginner-friendly Chinese scene + rule text."""
    lines = [ln.strip() for ln in str(gherkin_text or "").splitlines() if ln.strip()]
    scen = ""
    givens: list[str] = []
    whens: list[str] = []
    thens: list[str] = []

    for ln in lines:
        low = ln.lower()
        if low.startswith("feature:"):
            continue
        if low.startswith("scenario:"):
            scen = ln.split(":", 1)[1].strip()
        elif low.startswith("given "):
            givens.append(ln[6:].strip())
        elif low.startswith("when "):
            whens.append(ln[5:].strip())
        elif low.startswith("then "):
            thens.append(ln[5:].strip())
        elif low.startswith("and "):
            body = ln[4:].strip()
            if thens:
                thens.append(body)
            elif whens:
                whens.append(body)
            else:
                givens.append(body)
        elif low.startswith("but "):
            thens.append(ln[4:].strip())
        else:
            thens.append(ln)

    scene_parts = []
    if whens:
        scene_parts.append("、".join(whens))
    elif scen:
        scene_parts.append(scen)
    if givens and (not whens or len(givens[0]) <= 36):
        scene_parts.append("且" + "、".join(givens) if scene_parts else "、".join(givens))

    plain_scene = "当" + "（".join(scene_parts[:1]) if scene_parts else ""
    if whens and givens:
        plain_scene = f"当{'、'.join(whens)}（前提：{'；'.join(givens)}）"
    elif whens:
        plain_scene = f"当{'、'.join(whens)}"
    elif scen:
        plain_scene = f"场景：{scen}"
    elif givens:
        plain_scene = f"前提：{'；'.join(givens)}"
    else:
        plain_scene = f"适用场景：{title or '日常通用任务'}"

    plain_rule = "；".join(thens) if thens else (str(title or "").strip() or "按该岗位标准习惯执行。")
    plain_summary = f"{plain_scene} → {plain_rule}"
    return {
        "plain_scene": plain_scene,
        "plain_rule": plain_rule,
        "plain_summary": plain_summary,
    }

_STOP_WORDS = {
    "什么", "怎么", "如何", "我们", "你们", "他们", "这个", "那个", "一个", "一些", "需要",
    "可以", "应该", "进行", "通过", "使用", "时候", "事情", "工作", "问题", "方案", "情况",
    "feature", "scenario", "given", "when", "then", "and", "but", "the", "for", "with",
}

_HIGH_RISK_PATTERNS = (
    "修改职责", "改职责", "变更岗位", "删除原则", "覆盖原型", "绕过审核", "跳过草稿",
    "自动发布", "自动转账", "资金转账", "导出密钥", "删除全部记忆",
)

_FTS5_AVAILABLE: bool | None = None


def init_cogmem_schema(conn: sqlite3.Connection) -> None:
    global _FTS5_AVAILABLE
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS cog_encounters (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            source_type TEXT NOT NULL DEFAULT 'user_note',
            title TEXT NOT NULL,
            gherkin_text TEXT NOT NULL,
            concepts_json TEXT NOT NULL DEFAULT '[]',
            consumed_by_id TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS cog_memories (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            tier TEXT NOT NULL DEFAULT 'procedure',
            origin TEXT NOT NULL DEFAULT 'instance_learned',
            title TEXT NOT NULL,
            gherkin_text TEXT NOT NULL,
            concepts_json TEXT NOT NULL DEFAULT '[]',
            base_weight REAL NOT NULL DEFAULT 1.0,
            access_count INTEGER NOT NULL DEFAULT 0,
            last_activated_at TEXT NOT NULL,
            trust_state TEXT NOT NULL DEFAULT 'trusted',
            replaced_by_id TEXT NOT NULL DEFAULT '',
            source_encounter_ids_json TEXT NOT NULL DEFAULT '[]',
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS cog_edges (
            agent_id TEXT NOT NULL,
            concept_a TEXT NOT NULL,
            concept_b TEXT NOT NULL,
            weight REAL NOT NULL DEFAULT 1.0,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (agent_id, concept_a, concept_b)
        );

        CREATE TABLE IF NOT EXISTS cog_approval_queue (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            action_type TEXT NOT NULL,
            risk_level TEXT NOT NULL DEFAULT 'high',
            summary TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'pending',
            decided_by TEXT NOT NULL DEFAULT '',
            decided_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_cog_enc_agent ON cog_encounters(agent_id, consumed_by_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_cog_mem_agent ON cog_memories(agent_id, active, trust_state, updated_at DESC);
        CREATE INDEX IF NOT EXISTS idx_cog_app_status ON cog_approval_queue(status, created_at DESC);
        """
    )

    if _FTS5_AVAILABLE is None:
        try:
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS cog_memories_fts USING fts5(
                    memory_id UNINDEXED,
                    agent_id UNINDEXED,
                    title,
                    gherkin_text,
                    concepts
                )
                """
            )
            _FTS5_AVAILABLE = True
        except Exception:
            _FTS5_AVAILABLE = False
    elif _FTS5_AVAILABLE:
        try:
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS cog_memories_fts USING fts5(
                    memory_id UNINDEXED,
                    agent_id UNINDEXED,
                    title,
                    gherkin_text,
                    concepts
                )
                """
            )
        except Exception:
            pass
    conn.commit()


def extract_concepts(text: str, extra_tags: list[str] | None = None, limit: int = 12) -> list[str]:
    raw = str(text or "")
    tokens: list[str] = []
    if extra_tags:
        for t in extra_tags:
            s = str(t or "").strip()
            if s and s not in tokens:
                tokens.append(s)

    # Extract English / alphanumeric terms (e.g. ESP32, ASA, PETG, GB/T 7714, DfAM)
    for m in re.findall(r"[A-Za-z][A-Za-z0-9_.\-/]{1,20}", raw):
        low = m.lower()
        if low not in _STOP_WORDS and m not in tokens:
            tokens.append(m)

    # Extract Chinese chunks and 2-3 char phrases
    for chunk in re.findall(r"[\u4e00-\u9fff]{2,12}", raw):
        if chunk in _STOP_WORDS:
            continue
        if len(chunk) <= 4:
            if chunk not in tokens:
                tokens.append(chunk)
        else:
            # Add sliding 2-char and 3-char meaningful slices plus full chunk up to 6 chars
            head = chunk[:4]
            if head not in _STOP_WORDS and head not in tokens:
                tokens.append(head)
            for i in range(0, min(len(chunk) - 1, 6), 2):
                sub = chunk[i : i + 2]
                if sub not in _STOP_WORDS and sub not in tokens:
                    tokens.append(sub)
        if len(tokens) >= limit:
            break

    return tokens[:limit]


def reinforce_concept_edges(conn: sqlite3.Connection, agent_id: str, concepts: list[str], delta: float = 0.5) -> None:
    clean = [str(c).strip() for c in concepts if str(c).strip()][:10]
    if len(clean) < 2:
        return
    ts = now_str()
    for i in range(len(clean)):
        for j in range(i + 1, len(clean)):
            a, b = sorted((clean[i], clean[j]))
            if a == b:
                continue
            conn.execute(
                """
                INSERT INTO cog_edges(agent_id, concept_a, concept_b, weight, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(agent_id, concept_a, concept_b)
                DO UPDATE SET weight = MIN(10.0, cog_edges.weight + ?), updated_at = excluded.updated_at
                """,
                (agent_id, a, b, 1.0 + delta, ts, delta),
            )


def ensure_gherkin_format(
    title: str,
    raw_text: str | dict[str, Any],
    tier: str = "procedure",
) -> str:
    """Deterministically normalize prose or structured JSON into clean compact Chinese Gherkin."""
    if isinstance(raw_text, dict):
        feat = str(raw_text.get("feature") or title or "认知条目").strip()
        scenarios = raw_text.get("scenarios") or []
        lines = [f"Feature: {feat}"]
        if isinstance(scenarios, list) and scenarios:
            for sc in scenarios[:3]:
                if not isinstance(sc, dict):
                    continue
                sname = str(sc.get("name") or "执行场景").strip()
                given = str(sc.get("given") or "已明确当前业务上下文").strip()
                when = str(sc.get("when") or "触发相关任务或决策").strip()
                then = str(sc.get("then") or "严格按既定规范执行").strip()
                lines.append(f"  Scenario: {sname}")
                lines.append(f"    Given {given}")
                lines.append(f"    When {when}")
                lines.append(f"    Then {then}")
                for extra in (sc.get("and_steps") or [])[:3]:
                    es = str(extra or "").strip()
                    if es:
                        lines.append(f"    And {es}")
        if len(lines) == 1:
            lines.extend(["  Scenario: 通用执行", "    Given 已激活对应岗位身份", "    When 处理相关任务", f"    Then 遵循：{feat}"])
        return "\n".join(lines)

    text = str(raw_text or "").strip()
    if re.search(r"^\s*Feature\s*:", text, flags=re.IGNORECASE | re.MULTILINE):
        return text

    clean_title = str(title or "").strip() or (text.splitlines()[0][:36] if text else "核心认知")
    # Split prose sentences into Scenario steps cleanly
    parts = [p.strip() for p in re.split(r"[。\n；;]+", text) if p.strip()]
    scenario_label = "原则约束" if tier == "principle" else ("经验复盘" if tier == "experience" else "标准做法")
    lines = [f"Feature: {clean_title}", f"  Scenario: {scenario_label}"]
    if not parts:
        lines.extend([
            "    Given 当前岗位已上岗就绪",
            "    When 遇到匹配该主题的请求",
            f"    Then 执行：{clean_title}",
        ])
    elif len(parts) == 1:
        lines.extend([
            "    Given 当前处于对应业务情境",
            "    When 收到相关任务或指令",
            f"    Then {parts[0]}",
        ])
    else:
        lines.append(f"    Given {parts[0]}")
        lines.append(f"    When 推进「{clean_title}」相关工作")
        lines.append(f"    Then {parts[1]}")
        for p in parts[2:5]:
            lines.append(f"    And {p}")
    return "\n".join(lines)


def _sync_fts(conn: sqlite3.Connection, memory_id: str, agent_id: str, title: str, gherkin_text: str, concepts: list[str], active: int) -> None:
    if not _FTS5_AVAILABLE:
        return
    try:
        conn.execute("DELETE FROM cog_memories_fts WHERE memory_id = ?", (memory_id,))
        if active:
            conn.execute(
                "INSERT INTO cog_memories_fts(memory_id, agent_id, title, gherkin_text, concepts) VALUES (?, ?, ?, ?, ?)",
                (memory_id, agent_id, title, gherkin_text, " ".join(concepts)),
            )
    except Exception:
        pass


def upsert_memory(
    conn: sqlite3.Connection,
    *,
    agent_id: str,
    title: str,
    content: str | dict[str, Any],
    tier: str = "procedure",
    origin: str = "instance_learned",
    concepts: list[str] | None = None,
    base_weight: float | None = None,
    source_encounter_ids: list[str] | None = None,
    memory_id: str = "",
    force_direct: bool = False,
) -> dict[str, Any]:
    init_cogmem_schema(conn)
    clean_tier = tier if tier in TIER_LABELS else "procedure"
    clean_origin = origin if origin in ORIGIN_LABELS else "instance_learned"
    clean_title = str(title or "").strip()[:80]
    gherkin = ensure_gherkin_format(clean_title, content, tier=clean_tier)
    concept_list = extract_concepts(f"{clean_title} {gherkin}", extra_tags=concepts)
    ts = now_str()

    # Check high-risk gate unless explicitly forced (e.g. seed onboarding or admin approval)
    if not force_direct:
        combined = f"{clean_title} {gherkin}"
        is_prototype_override = False
        if memory_id:
            old_row = conn.execute("SELECT origin FROM cog_memories WHERE id = ?", (memory_id,)).fetchone()
            if old_row and str(old_row["origin"]) == "prototype_seed":
                is_prototype_override = True
        hit_risk = next((kw for kw in _HIGH_RISK_PATTERNS if kw in combined), "")
        if is_prototype_override or hit_risk:
            qid = "apr_" + secrets.token_hex(5)
            reason = "尝试修改系统自带的核心底线" if is_prototype_override else f"命中重要底线关键词「{hit_risk}」"
            conn.execute(
                """
                INSERT INTO cog_approval_queue(id, agent_id, action_type, risk_level, summary, payload_json, status, created_at)
                VALUES (?, ?, ?, 'high', ?, ?, 'pending', ?)
                """,
                (
                    qid,
                    agent_id,
                    "memory_update",
                    f"{reason}：{clean_title}",
                    json.dumps(
                        {
                            "memory_id": memory_id,
                            "title": clean_title,
                            "tier": clean_tier,
                            "gherkin_text": gherkin,
                            "concepts": concept_list,
                        },
                        ensure_ascii=False,
                    ),
                    ts,
                ),
            )
            conn.commit()
            return {"ok": True, "queued_for_approval": True, "approval_id": qid, "reason": reason}

    if base_weight is None:
        base_weight = 2.2 if clean_origin == "prototype_seed" else (1.5 if clean_tier == "principle" else 1.1)

    if memory_id:
        existing = conn.execute("SELECT * FROM cog_memories WHERE id = ? AND agent_id = ?", (memory_id, agent_id)).fetchone()
    else:
        existing = conn.execute(
            "SELECT * FROM cog_memories WHERE agent_id = ? AND title = ? AND active = 1",
            (agent_id, clean_title),
        ).fetchone()

    if existing:
        mid = str(existing["id"])
        conn.execute(
            """
            UPDATE cog_memories
            SET tier = ?, title = ?, gherkin_text = ?, concepts_json = ?, base_weight = ?, updated_at = ?, last_activated_at = ?
            WHERE id = ?
            """,
            (clean_tier, clean_title, gherkin, json.dumps(concept_list, ensure_ascii=False), base_weight, ts, ts, mid),
        )
    else:
        mid = memory_id or ("mem_" + secrets.token_hex(5))
        conn.execute(
            """
            INSERT INTO cog_memories
                (id, agent_id, tier, origin, title, gherkin_text, concepts_json, base_weight, access_count,
                 last_activated_at, trust_state, replaced_by_id, source_encounter_ids_json, active, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 'trusted', '', ?, 1, ?, ?)
            """,
            (
                mid,
                agent_id,
                clean_tier,
                clean_origin,
                clean_title,
                gherkin,
                json.dumps(concept_list, ensure_ascii=False),
                base_weight,
                ts,
                json.dumps(source_encounter_ids or [], ensure_ascii=False),
                ts,
                ts,
            ),
        )

    reinforce_concept_edges(conn, agent_id, concept_list, delta=0.45)
    _sync_fts(conn, mid, agent_id, clean_title, gherkin, concept_list, 1)
    conn.commit()
    return {"ok": True, "queued_for_approval": False, "id": mid, "title": clean_title, "gherkin_text": gherkin}


def capture_encounter(
    conn: sqlite3.Connection,
    *,
    agent_id: str,
    title: str,
    raw_text: str,
    source_type: str = "user_note",
) -> dict[str, Any]:
    init_cogmem_schema(conn)
    clean_title = str(title or "").strip()[:80] or "工作经历"
    gherkin = ensure_gherkin_format(clean_title, raw_text, tier="experience")
    concepts = extract_concepts(f"{clean_title} {gherkin}")
    eid = "enc_" + secrets.token_hex(5)
    ts = now_str()
    conn.execute(
        """
        INSERT INTO cog_encounters(id, agent_id, source_type, title, gherkin_text, concepts_json, consumed_by_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?, '', ?)
        """,
        (eid, agent_id, source_type[:32], clean_title, gherkin, json.dumps(concepts, ensure_ascii=False), ts),
    )
    conn.commit()
    return {"id": eid, "agent_id": agent_id, "title": clean_title, "gherkin_text": gherkin, "concepts": concepts, "created_at": ts}


def list_encounters(conn: sqlite3.Connection, agent_id: str, include_consumed: bool = True, limit: int = 40) -> list[dict[str, Any]]:
    init_cogmem_schema(conn)
    sql = "SELECT * FROM cog_encounters WHERE agent_id = ?"
    if not include_consumed:
        sql += " AND consumed_by_id = ''"
    sql += " ORDER BY created_at DESC LIMIT ?"
    rows = conn.execute(sql, (agent_id, limit)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["concepts"] = _safe_json_list(d.pop("concepts_json", "[]"))
        out.append(d)
    return out


def list_memories(conn: sqlite3.Connection, agent_id: str, include_inactive: bool = False) -> list[dict[str, Any]]:
    init_cogmem_schema(conn)
    sql = "SELECT * FROM cog_memories WHERE agent_id = ?"
    if not include_inactive:
        sql += " AND active = 1"
    sql += " ORDER BY CASE origin WHEN 'prototype_seed' THEN 0 ELSE 1 END, base_weight DESC, updated_at DESC"
    rows = conn.execute(sql, (agent_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["active"] = bool(d.get("active", 1))
        d["concepts"] = _safe_json_list(d.pop("concepts_json", "[]"))
        d["source_encounter_ids"] = _safe_json_list(d.pop("source_encounter_ids_json", "[]"))
        d["tier_label"] = TIER_LABELS.get(d.get("tier", "procedure"), "办事方法")
        d["origin_label"] = ORIGIN_LABELS.get(d.get("origin", "instance_learned"), "对话学到的")
        plain = gherkin_to_plain_card(str(d.get("gherkin_text") or ""), str(d.get("title") or ""))
        d.update(plain)
        out.append(d)
    return out


def list_edges(conn: sqlite3.Connection, agent_id: str, limit: int = 40) -> list[dict[str, Any]]:
    init_cogmem_schema(conn)
    rows = conn.execute(
        "SELECT concept_a, concept_b, weight, updated_at FROM cog_edges WHERE agent_id = ? ORDER BY weight DESC LIMIT ?",
        (agent_id, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def deactivate_memory(conn: sqlite3.Connection, agent_id: str, memory_id: str) -> dict[str, Any]:
    init_cogmem_schema(conn)
    row = conn.execute("SELECT * FROM cog_memories WHERE id = ? AND agent_id = ?", (memory_id, agent_id)).fetchone()
    if not row:
        return {"ok": False, "error": "记忆不存在"}
    if str(row["origin"]) == "prototype_seed":
        qid = "apr_" + secrets.token_hex(5)
        conn.execute(
            """
            INSERT INTO cog_approval_queue(id, agent_id, action_type, risk_level, summary, payload_json, status, created_at)
            VALUES (?, ?, 'memory_deactivate', 'high', ?, ?, 'pending', ?)
            """,
            (
                qid,
                agent_id,
                f"尝试删除自带底线经验：{row['title']}",
                json.dumps({"memory_id": memory_id, "title": str(row["title"])}, ensure_ascii=False),
                now_str(),
            ),
        )
        conn.commit()
        return {"ok": True, "queued_for_approval": True, "approval_id": qid, "reason": "系统自带的核心工作底线需由你本人点一下确认才能删除"}
    conn.execute("UPDATE cog_memories SET active = 0, updated_at = ? WHERE id = ?", (now_str(), memory_id))
    _sync_fts(conn, memory_id, agent_id, "", "", [], 0)
    conn.commit()
    return {"ok": True, "queued_for_approval": False}


def recall_cognition(
    conn: sqlite3.Connection,
    agent_id: str,
    query_text: str = "",
    *,
    max_items: int = 7,
    max_chars: int = 2400,
    bump_access: bool = True,
) -> dict[str, Any]:
    """Retrieve activated Gherkin memories via FTS5 + 1-hop Spreading Activation + ACT-R decay."""
    init_cogmem_schema(conn)
    total_row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM cog_memories WHERE agent_id = ? AND active = 1 AND trust_state = 'trusted'",
        (agent_id,),
    ).fetchone()
    total_active_count = int(total_row["cnt"]) if total_row else 0

    rows = conn.execute(
        "SELECT * FROM cog_memories WHERE agent_id = ? AND active = 1 AND trust_state = 'trusted'",
        (agent_id,),
    ).fetchall()
    if not rows:
        return {"total_active_count": 0, "recalled": [], "prompt_block": "", "activated_concepts": []}

    query_concepts = extract_concepts(query_text, limit=10)
    # 1-hop spreading activation across cog_edges
    spread_scores: dict[str, float] = {c: 1.0 for c in query_concepts}
    if query_concepts:
        edge_rows = conn.execute(
            "SELECT concept_a, concept_b, weight FROM cog_edges WHERE agent_id = ?",
            (agent_id,),
        ).fetchall()
        for er in edge_rows:
            ca, cb, w = str(er["concept_a"]), str(er["concept_b"]), float(er["weight"] or 1.0)
            if ca in spread_scores:
                spread_scores[cb] = max(spread_scores.get(cb, 0.0), min(1.5, w * 0.45))
            if cb in spread_scores:
                spread_scores[ca] = max(spread_scores.get(ca, 0.0), min(1.5, w * 0.45))

    # FTS5 candidate boost if query has terms
    fts_hits: set[str] = set()
    if _FTS5_AVAILABLE and query_concepts:
        try:
            q_expr = " OR ".join(f'"{c.replace(chr(34), "")}"' for c in query_concepts[:6] if c)
            if q_expr:
                frows = conn.execute(
                    "SELECT memory_id FROM cog_memories_fts WHERE agent_id = ? AND cog_memories_fts MATCH ? LIMIT 20",
                    (agent_id, q_expr),
                ).fetchall()
                fts_hits = {str(r["memory_id"]) for r in frows}
        except Exception:
            pass

    now_dt = datetime.datetime.now()
    scored: list[tuple[float, dict[str, Any]]] = []
    for r in rows:
        item = dict(r)
        concepts = _safe_json_list(item.get("concepts_json") or "[]")
        item["concepts"] = concepts
        tier = str(item.get("tier") or "procedure")
        origin = str(item.get("origin") or "instance_learned")
        base_w = float(item.get("base_weight") or 1.0)
        acc = int(item.get("access_count") or 0)

        tier_boost = 0.6 if tier == "principle" else (0.35 if tier == "procedure" else 0.15)
        origin_boost = 0.45 if origin == "prototype_seed" else 0.0
        fts_boost = 1.1 if str(item["id"]) in fts_hits else 0.0

        # Direct & spread concept overlap
        spread_hit = 0.0
        haystack = f"{item.get('title', '')} {item.get('gherkin_text', '')}".lower()
        for c in concepts:
            if c in spread_scores:
                spread_hit += spread_scores[c] * 0.75
        for qc in query_concepts:
            if qc.lower() in haystack:
                spread_hit += 0.55

        # ACT-R frequency & recency decay
        freq_boost = 0.25 * math.log1p(acc)
        hours_ago = 1.0
        try:
            last_dt = datetime.datetime.strptime(str(item.get("last_activated_at") or now_str()), "%Y-%m-%d %H:%M:%S")
            hours_ago = max(0.1, (now_dt - last_dt).total_seconds() / 3600.0)
        except Exception:
            pass
        recency_penalty = 0.10 * math.log1p(hours_ago)

        total_score = round(base_w + tier_boost + origin_boost + fts_boost + min(3.2, spread_hit) + freq_boost - recency_penalty, 3)
        item["tier_label"] = TIER_LABELS.get(tier, "做法")
        item["origin_label"] = ORIGIN_LABELS.get(origin, "个体记忆")
        item["activation_score"] = total_score
        scored.append((total_score, item))

    scored.sort(key=lambda x: x[0], reverse=True)
    selected: list[dict[str, Any]] = []
    char_used = 0
    for _, item in scored[: max(1, max_items)]:
        blk = f"# [{item['tier']}|{item['origin']}] (score={item['activation_score']})\n{item['gherkin_text']}"
        if selected and char_used + len(blk) + 2 > max_chars:
            continue
        selected.append(item)
        char_used += len(blk) + 2

    if bump_access and selected:
        ts = now_str()
        for it in selected:
            conn.execute(
                "UPDATE cog_memories SET access_count = access_count + 1, last_activated_at = ? WHERE id = ?",
                (ts, it["id"]),
            )
        conn.commit()

    prompt_block = "\n\n".join(
        f"# [{it['tier']}] {it['title']} (激活度 {it['activation_score']})\n{it['gherkin_text']}"
        for it in selected
    )
    activated_concepts = sorted(spread_scores.keys(), key=lambda k: spread_scores[k], reverse=True)[:10]
    return {
        "total_active_count": total_active_count,
        "loaded_count": len(selected),
        "recalled": selected,
        "prompt_block": prompt_block,
        "activated_concepts": activated_concepts,
    }


def reflect_and_distill(
    conn: sqlite3.Connection,
    agent_id: str,
    *,
    allow_llm: bool = True,
) -> dict[str, Any]:
    """Distill unconsumed Encounters into durable Gherkin Principles / Procedures / Experiences."""
    init_cogmem_schema(conn)
    pending = conn.execute(
        "SELECT * FROM cog_encounters WHERE agent_id = ? AND consumed_by_id = '' ORDER BY created_at ASC LIMIT 8",
        (agent_id,),
    ).fetchall()
    if not pending:
        return {"ok": True, "distilled_count": 0, "message": "暂无待整理的新增工作经历"}

    enc_ids = [str(r["id"]) for r in pending]
    enc_dump = "\n\n".join(f"[{r['id']}] ({r['source_type']}) {r['title']}\n{r['gherkin_text']}" for r in pending)

    distilled_items: list[dict[str, Any]] = []
    used_llm = False
    if allow_llm and llm_gateway.is_llm_ready(slot="fast"):
        prompt = (
            "你是数字员工认知蒸馏引擎。请把以下零散工作经历(Encounter)提炼为 1~2 条可复用的认知资产。\n"
            "必须严格输出 JSON 对象，格式如下：\n"
            '{"items":[{"tier":"procedure|principle|experience","title":"简短标题","feature":"Feature 名称","scenarios":[{"name":"情境","given":"前置条件","when":"触发动作","then":"核心做法或准则"}]}]}\n\n'
            f"待整理经历：\n{enc_dump[:2600]}"
        )
        res = llm_gateway.chat_completion(
            [{"role": "user", "content": prompt}],
            slot="fast",
            temperature=0.3,
            max_tokens=1024,
            timeout=25,
        )
        if res.get("ok"):
            parsed = _extract_json_obj(str(res.get("content") or ""))
            if isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
                distilled_items = [x for x in parsed["items"] if isinstance(x, dict)][:3]
                used_llm = bool(distilled_items)

    # Deterministic offline fallback distillation
    if not distilled_items:
        for r in pending[:2]:
            st = str(r["source_type"] or "")
            tier = "principle" if "rework" in st or "correct" in st else "procedure"
            distilled_items.append(
                {
                    "tier": tier,
                    "title": f"沉淀：{str(r['title'])[:36]}",
                    "raw_gherkin": str(r["gherkin_text"]),
                }
            )

    created_ids: list[str] = []
    queued_ids: list[str] = []
    for item in distilled_items:
        tier = str(item.get("tier") or "procedure")
        title = str(item.get("title") or "经验沉淀")[:60]
        content = item.get("raw_gherkin") if item.get("raw_gherkin") else item
        up = upsert_memory(
            conn,
            agent_id=agent_id,
            title=title,
            content=content,
            tier=tier,
            origin="instance_learned",
            source_encounter_ids=enc_ids,
        )
        if up.get("queued_for_approval"):
            queued_ids.append(str(up.get("approval_id") or ""))
        elif up.get("id"):
            created_ids.append(str(up["id"]))

    marker = created_ids[0] if created_ids else (queued_ids[0] if queued_ids else "distilled")
    for eid in enc_ids:
        conn.execute("UPDATE cog_encounters SET consumed_by_id = ? WHERE id = ?", (marker, eid))
    conn.commit()
    return {
        "ok": True,
        "used_llm": used_llm,
        "consumed_encounters": len(enc_ids),
        "distilled_count": len(created_ids),
        "created_ids": created_ids,
        "queued_approval_ids": queued_ids,
    }


def reflect_and_distill_with_lock(
    db_lock,
    get_db_fn,
    agent_id: str,
    *,
    allow_llm: bool = True,
) -> dict[str, Any]:
    """Run encounter distillation with external LLM call completely outside db_lock."""
    with db_lock:
        conn = get_db_fn()
        try:
            init_cogmem_schema(conn)
            pending = conn.execute(
                "SELECT * FROM cog_encounters WHERE agent_id = ? AND consumed_by_id = '' ORDER BY created_at ASC LIMIT 8",
                (agent_id,),
            ).fetchall()
            pending_dicts = [dict(r) for r in pending]
        finally:
            conn.close()

    if not pending_dicts:
        return {"ok": True, "distilled_count": 0, "message": "暂无待整理的新增工作经历"}

    enc_ids = [str(r["id"]) for r in pending_dicts]
    enc_dump = "\n\n".join(f"[{r['id']}] ({r['source_type']}) {r['title']}\n{r['gherkin_text']}" for r in pending_dicts)

    distilled_items: list[dict[str, Any]] = []
    used_llm = False
    if allow_llm and llm_gateway.is_llm_ready(slot="fast"):
        prompt = (
            "你是数字员工认知蒸馏引擎。请把以下零散工作经历(Encounter)提炼为 1~2 条可复用的认知资产。\n"
            "必须严格输出 JSON 对象，格式如下：\n"
            '{"items":[{"tier":"procedure|principle|experience","title":"简短标题","feature":"Feature 名称","scenarios":[{"name":"情境","given":"前置条件","when":"触发动作","then":"核心做法或准则"}]}]}\n\n'
            f"待整理经历：\n{enc_dump[:2600]}"
        )
        res = llm_gateway.chat_completion(
            [{"role": "user", "content": prompt}],
            slot="fast",
            temperature=0.3,
            max_tokens=1024,
            timeout=25,
        )
        if res.get("ok"):
            parsed = _extract_json_obj(str(res.get("content") or ""))
            if isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
                distilled_items = [x for x in parsed["items"] if isinstance(x, dict)][:3]
                used_llm = bool(distilled_items)

    if not distilled_items:
        for r in pending_dicts[:2]:
            st = str(r["source_type"] or "")
            tier = "principle" if "rework" in st or "correct" in st else "procedure"
            distilled_items.append(
                {
                    "tier": tier,
                    "title": f"沉淀：{str(r['title'])[:36]}",
                    "raw_gherkin": str(r["gherkin_text"]),
                }
            )

    with db_lock:
        conn = get_db_fn()
        try:
            created_ids: list[str] = []
            queued_ids: list[str] = []
            for item in distilled_items:
                tier = str(item.get("tier") or "procedure")
                title = str(item.get("title") or "经验沉淀")[:60]
                content = item.get("raw_gherkin") if item.get("raw_gherkin") else item
                up = upsert_memory(
                    conn,
                    agent_id=agent_id,
                    title=title,
                    content=content,
                    tier=tier,
                    origin="instance_learned",
                    source_encounter_ids=enc_ids,
                )
                if up.get("queued_for_approval"):
                    queued_ids.append(str(up.get("approval_id") or ""))
                elif up.get("id"):
                    created_ids.append(str(up["id"]))

            marker = created_ids[0] if created_ids else (queued_ids[0] if queued_ids else "distilled")
            for eid in enc_ids:
                conn.execute("UPDATE cog_encounters SET consumed_by_id = ? WHERE id = ?", (marker, eid))
            conn.commit()
        finally:
            conn.close()

    return {
        "ok": True,
        "used_llm": used_llm,
        "consumed_encounters": len(enc_ids),
        "distilled_count": len(created_ids),
        "created_ids": created_ids,
        "queued_approval_ids": queued_ids,
    }


def list_approval_queue(conn: sqlite3.Connection, status: str = "") -> list[dict[str, Any]]:
    init_cogmem_schema(conn)
    sql = "SELECT * FROM cog_approval_queue"
    params: list[Any] = []
    if status:
        sql += " WHERE status = ?"
        params.append(status)
    sql += " ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, created_at DESC LIMIT 80"
    rows = conn.execute(sql, params).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["payload"] = json.loads(d.pop("payload_json", "{}") or "{}")
        except Exception:
            d["payload"] = {}
        out.append(d)
    return out


def decide_approval(conn: sqlite3.Connection, approval_id: str, decision: str, actor_name: str = "admin") -> dict[str, Any]:
    init_cogmem_schema(conn)
    row = conn.execute("SELECT * FROM cog_approval_queue WHERE id = ?", (approval_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "审批项不存在"}
    if str(row["status"]) != "pending":
        return {"ok": False, "error": "该审批项已处理"}
    dec = "approved" if decision == "approve" else "rejected"
    ts = now_str()
    conn.execute(
        "UPDATE cog_approval_queue SET status = ?, decided_by = ?, decided_at = ? WHERE id = ?",
        (dec, actor_name, ts, approval_id),
    )
    if dec == "approved":
        payload = json.loads(str(row["payload_json"] or "{}"))
        aid = str(row["agent_id"])
        atype = str(row["action_type"])
        if atype == "memory_update":
            upsert_memory(
                conn,
                agent_id=aid,
                title=str(payload.get("title") or "审批通过记忆"),
                content=str(payload.get("gherkin_text") or ""),
                tier=str(payload.get("tier") or "procedure"),
                concepts=payload.get("concepts") or [],
                memory_id=str(payload.get("memory_id") or ""),
                force_direct=True,
            )
        elif atype == "memory_deactivate":
            mid = str(payload.get("memory_id") or "")
            if mid:
                conn.execute("UPDATE cog_memories SET active = 0, updated_at = ? WHERE id = ?", (ts, mid))
                _sync_fts(conn, mid, aid, "", "", [], 0)
    conn.commit()
    return {"ok": True, "status": dec, "id": approval_id}


def _safe_json_list(raw: str) -> list[str]:
    try:
        v = json.loads(raw or "[]")
        return [str(x) for x in v] if isinstance(v, list) else []
    except Exception:
        return []


def _extract_json_obj(text: str) -> dict[str, Any] | None:
    s = str(text or "").strip()
    m = re.search(r"\{[\s\S]*\}", s)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None
