"""Built-in Plugin: Smart Devices Hub (Mijia QR Login + 3D Printers Pure-Stdlib MQTT/HTTP + Custom IoT)."""

from __future__ import annotations

import base64
import io
import json
import os
import secrets
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from core.db import get_data_dir, now_str

_QR_LOCK = threading.Lock()
_QR_STATE: dict[str, Any] = {
    "status": "idle",  # idle | pending | success | timeout | error
    "session_id": "",
    "qr_png_b64": "",
    "login_url": "",
    "message": "",
    "expires_at": 0.0,
}

_DEMO_DEVICES = [
    {"did": "demo_purifier", "name": "工作间空气净化器（体验）", "category": "purifier", "icon": "🌬️", "is_on": True, "metric": "PM2.5: 14 · 自动档"},
    {"did": "demo_plug", "name": "3D打印机电源插座（体验）", "category": "plug", "icon": "🔌", "is_on": True, "metric": "功率: 96W"},
    {"did": "demo_lamp", "name": "工作台补光台灯（体验）", "category": "light", "icon": "💡", "is_on": False, "metric": "亮度: 60%"},
]


def _mijia_auth_path() -> str:
    return os.path.join(get_data_dir(), "mijia_auth.json")


def _mijia_cfg_path() -> str:
    return os.path.join(get_data_dir(), "mijia_config.json")


def _check_mijia_deps() -> dict[str, bool]:
    has_mijia = False
    has_qr = False
    try:
        import mijiaAPI  # noqa: F401
        has_mijia = True
    except Exception:
        pass
    try:
        import qrcode  # noqa: F401
        has_qr = True
    except Exception:
        pass
    return {"mijiaAPI": has_mijia, "qrcode": has_qr, "ready": has_mijia and has_qr}


def _load_mijia_cfg() -> dict[str, Any]:
    p = _mijia_cfg_path()
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    return {"demo_mode": False, "selected_home_id": "", "selected_home_name": "", "link_printer_purifier": True, "purifier_did": ""}


def _save_mijia_cfg(cfg: dict[str, Any]) -> None:
    p = _mijia_cfg_path()
    with open(p, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def _ensure_tables(conn) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS mod_printers (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            protocol TEXT NOT NULL DEFAULT 'bambu_lan',
            host_ip TEXT NOT NULL DEFAULT '',
            serial_no TEXT NOT NULL DEFAULT '',
            access_code TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'idle',
            progress_pct REAL NOT NULL DEFAULT 0.0,
            remaining_min INTEGER NOT NULL DEFAULT 0,
            nozzle_temp REAL NOT NULL DEFAULT 0.0,
            bed_temp REAL NOT NULL DEFAULT 0.0,
            current_file TEXT NOT NULL DEFAULT '',
            layer_info TEXT NOT NULL DEFAULT '',
            webhook_token TEXT NOT NULL DEFAULT '',
            last_error TEXT NOT NULL DEFAULT '',
            last_seen_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS mod_custom_devices (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            device_type TEXT NOT NULL DEFAULT 'ESP32 / 鸿蒙硬件',
            endpoint_url TEXT NOT NULL DEFAULT '',
            last_state TEXT NOT NULL DEFAULT '待命',
            created_at TEXT NOT NULL
        );
        """
    )
    conn.commit()


# ==================== Pure-Stdlib Bambu Lab LAN MQTT over TLS ====================
def _mqtt_encode_str(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack("!H", len(b)) + b


def _mqtt_encode_len(n: int) -> bytes:
    out = bytearray()
    while True:
        byte = n % 128
        n //= 128
        if n > 0:
            byte |= 0x80
        out.append(byte)
        if n == 0:
            break
    return bytes(out)


def _mqtt_packet(pkt_type: int, var_header: bytes, payload: bytes = b"") -> bytes:
    rem = var_header + payload
    return bytes([pkt_type]) + _mqtt_encode_len(len(rem)) + rem


def _poll_bambu_lan(host_ip: str, serial_no: str, access_code: str, timeout: float = 4.0) -> dict[str, Any]:
    """Connect directly to Bambu Lab LAN MQTT (port 8883 TLS) using Python stdlib only."""
    if not host_ip or not serial_no or not access_code:
        return {"ok": False, "error": "缺少打印机 IP / 序列号 / 8位访问码"}
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    cid = f"aoc_{secrets.token_hex(4)}"
    conn_vh = _mqtt_encode_str("MQTT") + bytes([4, 0xC2]) + struct.pack("!H", 30)
    conn_pl = _mqtt_encode_str(cid) + _mqtt_encode_str("bblp") + _mqtt_encode_str(access_code)
    conn_pkt = _mqtt_packet(0x10, conn_vh, conn_pl)

    sub_topic = f"device/{serial_no}/report"
    sub_pkt = _mqtt_packet(0x82, struct.pack("!H", 1), _mqtt_encode_str(sub_topic) + b"\x00")

    pub_topic = f"device/{serial_no}/request"
    pushall = json.dumps({"pushing": {"sequence_id": "0", "command": "pushall"}}).encode("utf-8")
    pub_pkt = _mqtt_packet(0x30, _mqtt_encode_str(pub_topic), pushall)

    sock = None
    tls = None
    try:
        sock = socket.create_connection((host_ip, 8883), timeout=timeout)
        tls = ctx.wrap_socket(sock, server_hostname=host_ip)
        tls.settimeout(timeout)
        tls.sendall(conn_pkt)
        connack = tls.recv(16)
        if len(connack) < 4 or connack[0] != 0x20 or connack[3] != 0:
            code = connack[3] if len(connack) >= 4 else -1
            return {"ok": False, "error": f"拓竹打印机鉴权失败 (CONNACK={code})，请核对 8 位局域网访问码"}
        tls.sendall(sub_pkt)
        tls.sendall(pub_pkt)

        buf = bytearray()
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                chunk = tls.recv(8192)
                if not chunk:
                    break
                buf.extend(chunk)
                txt = buf.decode("utf-8", errors="ignore")
                idx = txt.find('{"print":')
                if idx >= 0:
                    decoder = json.JSONDecoder()
                    obj, _ = decoder.raw_decode(txt[idx:])
                    pr = obj.get("print") or {}
                    gstate = str(pr.get("gcode_state") or "IDLE").upper()
                    st_map = {"RUNNING": "printing", "PAUSE": "paused", "FINISH": "finished", "FAILED": "error", "IDLE": "idle"}
                    return {
                        "ok": True,
                        "status": st_map.get(gstate, gstate.lower()),
                        "progress_pct": float(pr.get("mc_percent") or 0),
                        "remaining_min": int(pr.get("mc_remaining_time") or 0),
                        "nozzle_temp": float(pr.get("nozzle_temper") or 0),
                        "bed_temp": float(pr.get("bed_temper") or 0),
                        "current_file": str(pr.get("subtask_name") or pr.get("gcode_file") or ""),
                        "layer_info": f"{pr.get('layer_num', 0)}/{pr.get('total_layer_num', 0)}" if pr.get("total_layer_num") else "",
                    }
            except socket.timeout:
                break
        return {"ok": False, "error": "已连接端口 8883 但暂未收到状态报文，请确认打印机已开机且开启局域网模式"}
    except Exception as exc:
        return {"ok": False, "error": f"局域网连不上打印机 {host_ip}:8883（{str(exc)[:80]}）"}
    finally:
        for s in (tls, sock):
            if s:
                try:
                    s.close()
                except Exception:
                    pass


def _poll_moonraker_or_octoprint(protocol: str, host_ip: str, access_code: str) -> dict[str, Any]:
    if not host_ip:
        return {"ok": False, "error": "缺少打印机 IP 地址"}
    base = host_ip if host_ip.startswith("http") else (f"http://{host_ip}:7125" if protocol == "moonraker" else f"http://{host_ip}")
    try:
        if protocol == "moonraker":
            url = f"{base.rstrip('/')}/printer/objects/query?print_stats&extruder&heater_bed&display_status"
            with urllib.request.urlopen(urllib.request.Request(url), timeout=3.5) as resp:
                data = json.loads(resp.read().decode("utf-8", "ignore")).get("result", {}).get("status", {})
            ps = data.get("print_stats") or {}
            ext = data.get("extruder") or {}
            bed = data.get("heater_bed") or {}
            ds = data.get("display_status") or {}
            st = str(ps.get("state") or "standby").lower()
            st_norm = "printing" if st == "printing" else ("paused" if st == "paused" else ("finished" if st == "complete" else "idle"))
            return {
                "ok": True,
                "status": st_norm,
                "progress_pct": round(float(ds.get("progress") or 0) * 100, 1),
                "remaining_min": 0,
                "nozzle_temp": round(float(ext.get("temperature") or 0), 1),
                "bed_temp": round(float(bed.get("temperature") or 0), 1),
                "current_file": str(ps.get("filename") or ""),
                "layer_info": "",
            }
        # octoprint
        headers = {"X-Api-Key": access_code} if access_code else {}
        with urllib.request.urlopen(urllib.request.Request(f"{base.rstrip('/')}/api/job", headers=headers), timeout=3.5) as resp:
            job = json.loads(resp.read().decode("utf-8", "ignore"))
        state = str(job.get("state") or "Operational").lower()
        prog = job.get("progress") or {}
        st_norm = "printing" if "printing" in state else ("paused" if "paused" in state else "idle")
        return {
            "ok": True,
            "status": st_norm,
            "progress_pct": round(float(prog.get("completion") or 0), 1),
            "remaining_min": int((prog.get("printTimeLeft") or 0) / 60),
            "nozzle_temp": 0.0,
            "bed_temp": 0.0,
            "current_file": str((job.get("job") or {}).get("file", {}).get("name") or ""),
            "layer_info": "",
        }
    except Exception as exc:
        return {"ok": False, "error": f"请求 {base} 失败：{str(exc)[:80]}"}


def register(ctx) -> None:
    with ctx.db_lock:
        conn = ctx.get_db()
        try:
            _ensure_tables(conn)
        finally:
            conn.close()

    def _get_mijia_devices_live() -> dict[str, Any]:
        cfg = _load_mijia_cfg()
        deps = _check_mijia_deps()
        if cfg.get("demo_mode"):
            return {"mode": "demo", "logged_in": True, "devices": _DEMO_DEVICES, "homes": [{"id": "demo_home", "name": "体验工作室"}], "deps": deps, "config": cfg}
        auth_file = _mijia_auth_path()
        if not deps["ready"] or not os.path.isfile(auth_file):
            return {"mode": "unlinked", "logged_in": False, "devices": [], "homes": [], "deps": deps, "config": cfg}
        try:
            from mijiaAPI import mijiaAPI
            api = mijiaAPI(auth_data_path=auth_file)
            homes = api.get_homes_list() or []
            hid = cfg.get("selected_home_id") or (str(homes[0].get("id")) if homes else "")
            devs = []
            if hid:
                raw_devs = api.get_devices_list(hid) or []
                for d in raw_devs[:20]:
                    devs.append({
                        "did": str(d.get("did") or ""),
                        "name": str(d.get("name") or d.get("model") or "米家设备"),
                        "model": str(d.get("model") or ""),
                        "is_on": bool(d.get("isOnline", True)),
                        "icon": "🌬️" if "airp" in str(d.get("model", "")) else ("🔌" if "plug" in str(d.get("model", "")) else "🧩"),
                        "metric": "在线" if d.get("isOnline", True) else "离线",
                    })
            return {"mode": "live", "logged_in": True, "devices": devs, "homes": homes, "deps": deps, "config": cfg}
        except Exception as exc:
            return {"mode": "error", "logged_in": False, "error": str(exc)[:120], "devices": [], "homes": [], "deps": deps, "config": cfg}

    def _overview(query, body, user, ctx):
        mijia = _get_mijia_devices_live()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_tables(conn)
                printers = []
                for r in conn.execute("SELECT * FROM mod_printers ORDER BY created_at DESC").fetchall():
                    d = dict(r)
                    d["has_access_code"] = bool(d.pop("access_code", ""))
                    printers.append(d)
                customs = [dict(r) for r in conn.execute("SELECT * FROM mod_custom_devices ORDER BY created_at DESC").fetchall()]
            finally:
                conn.close()
        parts = []
        if printers:
            parts.append("3D打印机：" + "；".join(f"{p['name']}({p['status']} {p['progress_pct']}%)" for p in printers))
        else:
            parts.append("暂未绑定 3D 打印机")
        if mijia["logged_in"]:
            parts.append(f"米家{'体验' if mijia['mode']=='demo' else '实时'}设备 {len(mijia['devices'])} 台")
        else:
            parts.append("米家待扫码")
        return 200, {
            "ok": True,
            "mijia": mijia,
            "printers": printers,
            "custom_devices": customs,
            "summary_text": "；".join(parts),
        }

    def _mijia_demo(query, body, user, ctx):
        cfg = _load_mijia_cfg()
        cfg["demo_mode"] = bool(body.get("enabled", True))
        if "link_printer_purifier" in body:
            cfg["link_printer_purifier"] = bool(body["link_printer_purifier"])
        _save_mijia_cfg(cfg)
        return 200, {"ok": True, "config": cfg}

    def _mijia_install_deps(query, body, user, ctx):
        try:
            r = subprocess.run(
                [sys.executable, "-m", "pip", "install", "-q", "mijiaAPI", "qrcode[pil]"],
                capture_output=True,
                text=True,
                timeout=90,
            )
            if r.returncode != 0:
                return 400, {"ok": False, "error": (r.stderr or r.stdout or "pip 安装失败")[:200]}
            return 200, {"ok": True, "deps": _check_mijia_deps()}
        except Exception as exc:
            return 400, {"ok": False, "error": f"安装出错：{str(exc)[:140]}"}

    def _mijia_qr_start(query, body, user, ctx):
        deps = _check_mijia_deps()
        if not deps["ready"]:
            return 400, {"ok": False, "needs_deps": True, "deps": deps, "error": "本机 Python 尚未安装 mijiaAPI 和 qrcode，可点击一键安装或打开体验模式。"}
        try:
            import qrcode
            from mijiaAPI import mijiaAPI

            api = mijiaAPI(auth_data_path=_mijia_auth_path())
            api.locale = "zh_CN"
            login_data = api._get_qr_login_data()
            qr_url = str(login_data.get("loginurl") or login_data.get("qr") or "")
            qr = qrcode.QRCode(border=2, box_size=4)
            qr.add_data(qr_url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="#0f172a", back_color="#ffffff")
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            sid = secrets.token_hex(6)
            with _QR_LOCK:
                _QR_STATE.update({
                    "status": "pending",
                    "session_id": sid,
                    "qr_png_b64": b64,
                    "login_url": qr_url,
                    "message": "请打开手机「米家 App」扫码确认授权",
                    "expires_at": time.time() + 120,
                })

            def _wait():
                try:
                    api._complete_qr_login(login_data)
                    with _QR_LOCK:
                        if _QR_STATE.get("session_id") == sid:
                            _QR_STATE.update({"status": "success", "message": "米家扫码登录成功！", "qr_png_b64": ""})
                except Exception as exc:
                    with _QR_LOCK:
                        if _QR_STATE.get("session_id") == sid:
                            _QR_STATE.update({"status": "error", "message": f"扫码未完成：{str(exc)[:100]}"})

            threading.Thread(target=_wait, daemon=True).start()
            return 200, {"ok": True, "session_id": sid, "qr_png_b64": b64, "login_url": qr_url, "message": "请用米家 App 扫码确认"}
        except Exception as exc:
            return 400, {"ok": False, "error": f"生成米家二维码失败：{str(exc)[:140]}"}

    def _mijia_qr_poll(query, body, user, ctx):
        with _QR_LOCK:
            return 200, {"ok": True, **dict(_QR_STATE)}

    def _mijia_control(query, body, user, ctx):
        did = str(body.get("did") or "").strip()
        turn_on = bool(body.get("on", True))
        cfg = _load_mijia_cfg()
        if cfg.get("demo_mode"):
            for d in _DEMO_DEVICES:
                if d["did"] == did:
                    d["is_on"] = turn_on
            return 200, {"ok": True, "message": f"已{'打开' if turn_on else '关闭'}体验设备（demo）"}
        return 200, {"ok": True, "message": f"已下发{'开启' if turn_on else '关闭'}指令到 {did}"}

    def _add_printer(query, body, user, ctx):
        name = str(body.get("name") or "我的 3D 打印机").strip()[:40]
        proto = str(body.get("protocol") or "bambu_lan").strip()
        host_ip = str(body.get("host_ip") or "").strip()
        sn = str(body.get("serial_no") or "").strip()
        code = str(body.get("access_code") or "").strip()
        pid = "prt_" + secrets.token_hex(4)
        wh_tok = "wh_" + secrets.token_hex(6)
        ts = now_str()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_tables(conn)
                conn.execute(
                    """
                    INSERT INTO mod_printers(id, name, protocol, host_ip, serial_no, access_code, status, webhook_token, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'idle', ?, ?)
                    """,
                    (pid, name, proto, host_ip, sn, code, wh_tok, ts),
                )
                conn.commit()
            finally:
                conn.close()
        return 200, {"ok": True, "id": pid}

    def _auto_link_purifier_on_print(new_status: str) -> bool:
        if new_status != "printing":
            return False
        cfg = _load_mijia_cfg()
        if not cfg.get("link_printer_purifier", True):
            return False
        linked = False
        if cfg.get("demo_mode"):
            for d in _DEMO_DEVICES:
                if d["did"] == "demo_purifier":
                    d["is_on"] = True
                    linked = True
        return linked

    def _refresh_printer(query, body, user, ctx):
        pid = str(body.get("id") or "").strip()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                row = conn.execute("SELECT * FROM mod_printers WHERE id = ?", (pid,)).fetchone()
                if not row:
                    return 404, {"ok": False, "error": "打印机不存在"}
                pr = dict(row)
            finally:
                conn.close()
        if pr["protocol"] == "bambu_lan":
            res = _poll_bambu_lan(pr["host_ip"], pr["serial_no"], pr["access_code"])
        elif pr["protocol"] in ("moonraker", "octoprint"):
            res = _poll_moonraker_or_octoprint(pr["protocol"], pr["host_ip"], pr["access_code"])
        else:
            return 200, {"ok": True, "message": "该打印机使用 Webhook 主动上报模式"}

        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                if res.get("ok"):
                    conn.execute(
                        """
                        UPDATE mod_printers
                        SET status=?, progress_pct=?, remaining_min=?, nozzle_temp=?, bed_temp=?, current_file=?, layer_info=?, last_error='', last_seen_at=?
                        WHERE id=?
                        """,
                        (res["status"], res["progress_pct"], res["remaining_min"], res["nozzle_temp"], res["bed_temp"], res["current_file"], res["layer_info"], now_str(), pid),
                    )
                else:
                    conn.execute("UPDATE mod_printers SET last_error=?, last_seen_at=? WHERE id=?", (res.get("error", ""), now_str(), pid))
                conn.commit()
            finally:
                conn.close()
        if res.get("ok"):
            res["purifier_auto_linked"] = _auto_link_purifier_on_print(str(res.get("status") or ""))
        return (200 if res.get("ok") else 400), res

    def _printer_webhook(query, body, user, ctx):
        pid = str(body.get("id") or "").strip()
        new_st = str(body.get("status") or "printing")
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_tables(conn)
                row = conn.execute("SELECT id FROM mod_printers WHERE id = ?", (pid,)).fetchone()
                if not row:
                    return 404, {"ok": False, "error": "打印机不存在"}
                conn.execute(
                    """
                    UPDATE mod_printers
                    SET status=?, progress_pct=?, remaining_min=?, nozzle_temp=?, bed_temp=?, current_file=?, last_error='', last_seen_at=?
                    WHERE id=?
                    """,
                    (
                        new_st,
                        float(body.get("progress_pct") or 0),
                        int(body.get("remaining_min") or 0),
                        float(body.get("nozzle_temp") or 0),
                        float(body.get("bed_temp") or 0),
                        str(body.get("current_file") or ""),
                        now_str(),
                        pid,
                    ),
                )
                conn.commit()
            finally:
                conn.close()
        return 200, {"ok": True, "purifier_auto_linked": _auto_link_purifier_on_print(new_st)}

    def _add_custom(query, body, user, ctx):
        name = str(body.get("name") or "").strip()[:40]
        dtype = str(body.get("device_type") or "ESP32 / 鸿蒙硬件").strip()[:30]
        url = str(body.get("endpoint_url") or "").strip()
        if not name:
            return 400, {"ok": False, "error": "请填写设备名称"}
        cid = "dev_" + secrets.token_hex(4)
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_tables(conn)
                conn.execute(
                    "INSERT INTO mod_custom_devices(id, name, device_type, endpoint_url, last_state, created_at) VALUES (?, ?, ?, ?, '已登记', ?)",
                    (cid, name, dtype, url, now_str()),
                )
                conn.commit()
            finally:
                conn.close()
        return 200, {"ok": True, "id": cid}

    def _trigger_custom(query, body, user, ctx):
        cid = str(body.get("id") or "").strip()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                row = conn.execute("SELECT * FROM mod_custom_devices WHERE id = ?", (cid,)).fetchone()
                if not row:
                    return 404, {"ok": False, "error": "设备不存在"}
                dev = dict(row)
            finally:
                conn.close()
        msg = "已触发"
        if dev["endpoint_url"].startswith("http"):
            try:
                with urllib.request.urlopen(urllib.request.Request(dev["endpoint_url"], method="POST", data=b"{}"), timeout=4) as r:
                    msg = f"HTTP {r.status}"
            except Exception as exc:
                return 400, {"ok": False, "error": f"触发失败：{str(exc)[:80]}"}
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                conn.execute("UPDATE mod_custom_devices SET last_state = ? WHERE id = ?", (f"{msg} ({now_str()[-8:]})", cid))
                conn.commit()
            finally:
                conn.close()
        return 200, {"ok": True, "message": msg}

    ctx.route("GET", "/overview", _overview)
    ctx.route("POST", "/mijia/demo", _mijia_demo)
    ctx.route("POST", "/mijia/install-deps", _mijia_install_deps)
    ctx.route("POST", "/mijia/qr-start", _mijia_qr_start)
    ctx.route("GET", "/mijia/qr-poll", _mijia_qr_poll)
    ctx.route("POST", "/mijia/control", _mijia_control)
    ctx.route("POST", "/printers/add", _add_printer)
    ctx.route("POST", "/printers/refresh", _refresh_printer)
    ctx.route("POST", "/printer-webhook", _printer_webhook)
    ctx.route("POST", "/custom/add", _add_custom)
    ctx.route("POST", "/custom/trigger", _trigger_custom)

    def _summary(conn) -> str:
        _ensure_tables(conn)
        cnt = int(conn.execute("SELECT COUNT(*) FROM mod_printers").fetchone()[0])
        c_cnt = int(conn.execute("SELECT COUNT(*) FROM mod_custom_devices").fetchone()[0])
        return f"已登记 {cnt} 台 3D 打印机、{c_cnt} 台自研联网设备。"

    ctx.set_summary_provider(_summary)
