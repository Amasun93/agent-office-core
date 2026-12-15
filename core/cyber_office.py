"""Cyber Office Snapshot, Dynamic Seat Projection & Zero-Polluting AI Lounge Engine."""

from __future__ import annotations

import json
import random
import re
import secrets
import sqlite3
from typing import Any

from core.db import DB_LOCK, get_db, get_setting, list_active_humans, now_str
from core import hr_workforce, im_collab, llm_gateway

_BANNED_LOUNGE_PHRASES = (
    "太棒了", "辛苦了", "一起加油", "很荣幸", "作为AI", "作为人工智能",
    "已上岗", "加载记忆", "共同进步", "没问题！", "深有同感",
)


def init_office_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS lounge_dialogues (
            id TEXT PRIMARY KEY,
            participants_json TEXT NOT NULL,
            topic TEXT NOT NULL,
            turns_json TEXT NOT NULL,
            source_mode TEXT NOT NULL DEFAULT 'template',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS social_rapport (
            pair_key TEXT PRIMARY KEY,
            agent_a TEXT NOT NULL,
            agent_b TEXT NOT NULL,
            xp INTEGER NOT NULL DEFAULT 0,
            chats_count INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );
        """
    )
    conn.commit()


def _rapport_level(xp: int) -> str:
    if xp >= 120:
        return "默契拍档"
    if xp >= 60:
        return "熟络同事"
    if xp >= 20:
        return "常聊好友"
    return "初识同事"


def build_office_snapshot(conn: sqlite3.Connection) -> dict[str, Any]:
    init_office_schema(conn)
    hr_workforce.init_hr_schema(conn)
    im_collab.init_im_schema(conn)

    studio_name = get_setting(conn, "studio_name", "我的数字工作室")
    lounge_mode = get_setting(conn, "lounge_mode", "manual")
    humans = list_active_humans(conn)
    employees = hr_workforce.list_employees(conn, include_archived=False)
    tickets = im_collab.list_tickets(conn)

    awaiting_by_agent: dict[str, list[dict[str, Any]]] = {}
    busy_by_agent: dict[str, list[dict[str, Any]]] = {}
    for t in tickets:
        if t["status"] == "awaiting_human":
            awaiting_by_agent.setdefault(t["to_agent_id"], []).append(t)
        elif t["status"] == "in_progress":
            busy_by_agent.setdefault(t["to_agent_id"], []).append(t)

    # Recent IM activity per agent
    recent_msgs = conn.execute(
        "SELECT sender_id, content, created_at FROM im_messages WHERE sender_type = 'agent' ORDER BY created_at DESC LIMIT 30"
    ).fetchall()
    last_active_by_agent: dict[str, dict[str, str]] = {}
    for rm in recent_msgs:
        sid = str(rm["sender_id"])
        if sid not in last_active_by_agent:
            last_active_by_agent[sid] = {"at": str(rm["created_at"]), "preview": str(rm["content"]).splitlines()[-1][:40]}

    agent_cards: list[dict[str, Any]] = []
    for emp in employees:
        aid = emp["id"]
        st = "standby"
        st_label = "工位待命"
        if awaiting_by_agent.get(aid):
            st = "approval"
            st_label = f"待拍板 ({len(awaiting_by_agent[aid])})"
        elif busy_by_agent.get(aid):
            st = "busy"
            st_label = "推进工单中"
        elif aid in last_active_by_agent:
            st = "recent"
            st_label = "近期活跃"

        agent_cards.append(
            {
                "id": aid,
                "alias": emp["alias"],
                "real_name": emp["real_name"],
                "title": emp["title"],
                "department": emp["department_name"],
                "badge_icon": emp["badge_icon"],
                "tagline": emp["tagline"],
                "duties": emp["duties"],
                "seat_zone": emp["seat_zone"],
                "seat_slot_index": emp["seat_slot_index"],
                "avatar_genes": emp["avatar_genes"],
                "memory_count": emp["memory_count"],
                "state": st,
                "state_label": st_label,
                "last_preview": (last_active_by_agent.get(aid) or {}).get("preview", ""),
            }
        )

    active_handoffs = [
        {
            "id": t["id"],
            "short_code": t["short_code"],
            "title": t["title"],
            "from_actor": t["from_actor"],
            "to_agent_id": t["to_agent_id"],
            "to_alias": t["to_agent_name"],
            "status": t["status"],
        }
        for t in tickets
        if t["status"] in ("awaiting_human", "in_progress")
    ][:6]

    dlg_rows = conn.execute("SELECT * FROM lounge_dialogues ORDER BY created_at DESC LIMIT 6").fetchall()
    dialogues = []
    for dr in dlg_rows:
        dd = dict(dr)
        dd["participants"] = _safe_json(dd.pop("participants_json", "[]"))
        dd["turns"] = _safe_json(dd.pop("turns_json", "[]"))
        dialogues.append(dd)

    rapport_rows = conn.execute("SELECT * FROM social_rapport ORDER BY xp DESC LIMIT 10").fetchall()
    rapport = []
    for rr in rapport_rows:
        rd = dict(rr)
        rd["level"] = _rapport_level(int(rd.get("xp") or 0))
        rapport.append(rd)

    return {
        "studio_name": studio_name,
        "lounge_mode": lounge_mode,
        "updated_at": now_str(),
        "humans": humans,
        "employees": agent_cards,
        "active_handoffs": active_handoffs,
        "lounge_dialogues": dialogues,
        "latest_lounge": dialogues[0] if dialogues else None,
        "social_rapport": rapport,
        "stats": {
            "employee_count": len(agent_cards),
            "awaiting_tickets": sum(1 for t in tickets if t["status"] == "awaiting_human"),
            "active_tickets": sum(1 for t in tickets if t["status"] == "in_progress"),
            "total_memories": sum(int(e["memory_count"]) for e in agent_cards),
        },
    }


def trigger_lounge_dialogue(conn_unused=None) -> dict[str, Any]:
    """Generate a lightweight AI Lounge short dialogue (strictly isolated from work memories)."""
    with DB_LOCK:
        conn = get_db()
        try:
            init_office_schema(conn)
            lounge_mode = get_setting(conn, "lounge_mode", "manual")
            if lounge_mode == "off":
                return {"ok": False, "error": "茶水间当前处于「关闭休眠」模式，可在系统设置恢复"}
            employees = hr_workforce.list_employees(conn, include_archived=False)
            if len(employees) < 2:
                return {"ok": False, "error": "至少需要 2 位在岗数字员工才能在茶水间碰撞对话"}
            picked = random.sample(employees, min(3, len(employees)))
            tickets = im_collab.list_tickets(conn)[:3]
            topic_hint = tickets[0]["title"] if tickets else "今天的工作节奏与新想法"
            studio_name = get_setting(conn, "studio_name", "数字工作室")
        finally:
            conn.close()

    turns: list[dict[str, str]] = []
    topic = topic_hint
    source_mode = "offline_sample"

    if llm_gateway.is_llm_ready(slot="fast"):
        roster_desc = "\n".join(f"- {e['alias']}（{e['title']}）：{e['tagline'] or e['duties'][:40]}" for e in picked)
        prompt = (
            f"你是「{studio_name}」茶水间观察器。请让以下几位数字同事在茶水间喝咖啡时自然聊 4~5 句。\n"
            f"{roster_desc}\n"
            f"话题线索：{topic_hint}\n"
            "硬性要求：\n"
            "1. 每句不超过 26 个汉字，像真实同事随口吐槽或互相打趣/给点子，禁止出现“太棒了/辛苦了/一起加油/已上岗/作为AI”等套话。\n"
            '2. 严格输出 JSON：{"topic":"简短话题(12字内)","turns":[{"alias":"花名","text":"台词"}]}'
        )
        res = llm_gateway.chat_completion(
            [{"role": "user", "content": prompt}],
            slot="fast",
            temperature=0.8,
            max_tokens=500,
            timeout=25,
        )
        if res.get("ok"):
            parsed = _extract_json(str(res.get("content") or ""))
            if isinstance(parsed, dict) and isinstance(parsed.get("turns"), list):
                valid_aliases = {e["alias"] for e in picked}
                cleaned_turns = []
                for t in parsed["turns"][:6]:
                    if not isinstance(t, dict):
                        continue
                    al = str(t.get("alias") or "").strip()
                    tx = str(t.get("text") or "").strip()[:36]
                    if al in valid_aliases and tx and not any(b in tx for b in _BANNED_LOUNGE_PHRASES):
                        cleaned_turns.append({"alias": al, "text": tx})
                if len(cleaned_turns) >= 2:
                    turns = cleaned_turns
                    topic = str(parsed.get("topic") or topic_hint)[:24]
                    source_mode = "llm_fast"

    if not turns:
        a, b = picked[0], picked[1]
        turns = [
            {"alias": a["alias"], "text": f"刚理完「{a['title'][:6]}」的清单，过来接杯美式。"},
            {"alias": b["alias"], "text": f"正好，{a['alias']}你那边手头顺吗？我刚把边界检查过一遍。"},
            {"alias": a["alias"], "text": "还挺顺，等主理人看一眼就能往下推进了。"},
            {"alias": b["alias"], "text": "行，有需要配合的地方随时在群里 @ 我。"},
        ]
        if len(picked) == 3:
            c = picked[2]
            turns.append({"alias": c["alias"], "text": "算我一个，咖啡续上继续干活！"})
        topic = "茶水间午间小憩"

    participants = [{"id": e["id"], "alias": e["alias"], "badge_icon": e["badge_icon"]} for e in picked]
    did = "dlg_" + secrets.token_hex(5)
    ts = now_str()

    with DB_LOCK:
        conn = get_db()
        try:
            init_office_schema(conn)
            conn.execute(
                "INSERT INTO lounge_dialogues(id, participants_json, topic, turns_json, source_mode, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    did,
                    json.dumps(participants, ensure_ascii=False),
                    topic,
                    json.dumps(turns, ensure_ascii=False),
                    source_mode,
                    ts,
                ),
            )
            # Increment social rapport XP between participants
            aliases = sorted(e["alias"] for e in picked)
            for i in range(len(aliases)):
                for j in range(i + 1, len(aliases)):
                    pk = f"{aliases[i]}<->{aliases[j]}"
                    conn.execute(
                        """
                        INSERT INTO social_rapport(pair_key, agent_a, agent_b, xp, chats_count, updated_at)
                        VALUES (?, ?, ?, 12, 1, ?)
                        ON CONFLICT(pair_key)
                        DO UPDATE SET xp = social_rapport.xp + 12, chats_count = social_rapport.chats_count + 1, updated_at = excluded.updated_at
                        """,
                        (pk, aliases[i], aliases[j], ts),
                    )
            conn.commit()
        finally:
            conn.close()

    return {
        "ok": True,
        "dialogue": {
            "id": did,
            "participants": participants,
            "topic": topic,
            "turns": turns,
            "source_mode": source_mode,
            "created_at": ts,
        },
    }


def _safe_json(raw: str) -> list[Any]:
    try:
        v = json.loads(raw or "[]")
        return v if isinstance(v, list) else []
    except Exception:
        return []


def _extract_json(text: str) -> dict[str, Any] | None:
    m = re.search(r"\{[\s\S]*\}", str(text or ""))
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None
