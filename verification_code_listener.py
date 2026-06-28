"""
Windows 通知监听器 —— 自动提取验证码到剪贴板 (v2.0)

监听 Windows 右下角弹出的通知弹窗，当通知内容包含验证码时，
自动提取数字验证码并复制到剪贴板，让你直接 Ctrl+V 粘贴。

v2.0 新增:
  - 轻柔三连音提示（不再刺耳）
  - 鼠标长时间不动 → 自动降频检测（省资源）
  - 全屏应用（游戏/视频）→ 自动暂停检测（避免冲突）

实现方式: 通过 Windows Runtime API 轮询通知列表，检测新通知。
鼠标和窗口检测使用 ctypes（标准库，无需额外安装）。

运行方式:
    python verification_code_listener.py

依赖安装:
    pip install winrt-Windows.UI.Notifications
    pip install winrt-Windows.UI.Notifications.Management
    pip install winrt-Windows.Foundation.Collections
    pip install pyperclip
"""

import asyncio
import ctypes
import logging
import math
import os
import random
import re
import struct
import sys
import tempfile
import time
import traceback
import wave
import winsound
from datetime import datetime

import pyperclip

# ── Windows Runtime imports ──────────────────────────────────────────
from winrt.windows.ui.notifications.management import (
    UserNotificationListener,
    UserNotificationListenerAccessStatus,
)
from winrt.windows.ui.notifications import NotificationKinds

# ── 配置 ──────────────────────────────────────────────────────────────
POLL_ACTIVE = 1         # 正常模式：每秒检测
POLL_IDLE = 30          # 鼠标空闲：每 30 秒检测
POLL_FULLSCREEN = 120   # 全屏模式：每 120 秒检测

IDLE_TIMEOUT = 30       # 鼠标空闲判定：多少秒没动算空闲
FULLSCREEN_RATIO = 0.92 # 全屏判定：窗口覆盖屏幕面积 ≥ 此比例

# ── 验证码正则 ────────────────────────────────────────────────────────
VERIFICATION_PATTERNS = [
    (re.compile(r'验证码[：:\s]{1,3}(\d{4,8})'), '验证码-冒号'),
    (re.compile(r'验证码[是为]\s*(\d{4,8})'), '验证码-动词'),
    (re.compile(r'验证码\s*(\d{4,8})'), '验证码-紧贴'),
    (re.compile(r'verification\s+code[：:\s]+(\d{4,8})', re.IGNORECASE), '英文验证码'),
    (re.compile(r'(?:security\s+)?code[：:\s]+(\d{4,8})', re.IGNORECASE), 'code'),
]

EXCLUDE_PATTERNS = [
    re.compile(r'^\d{4}-\d{2}-\d{2}'),
    re.compile(r'^\d{2}:\d{2}'),
    re.compile(r'^\d{10,}'),
    re.compile(r'^[01]{4,8}$'),
]


def extract_verification_code(text: str) -> tuple[str | None, str | None]:
    """从文本中提取验证码。返回 (验证码, 匹配模式名)"""
    if not text:
        return None, None
    for pattern, name in VERIFICATION_PATTERNS:
        match = pattern.search(text)
        if match:
            code = match.group(1)
            if any(excl.match(code) for excl in EXCLUDE_PATTERNS):
                continue
            return code, name
    return None, None


def get_notification_text(notification) -> str:
    """从 UserNotification 对象提取所有文本"""
    texts = []
    try:
        notif = notification.notification
        if notif and notif.visual and notif.visual.bindings:
            for binding in notif.visual.bindings:
                try:
                    for elem in binding.get_text_elements():
                        if elem and elem.text:
                            texts.append(elem.text)
                except Exception:
                    pass
    except Exception:
        pass
    return ' '.join(texts)


def get_app_name(notification) -> str:
    """获取发送通知的应用名称"""
    try:
        return notification.app_info.display_info.display_name
    except Exception:
        try:
            return notification.app_info.package_family_name or "未知"
        except Exception:
            return "未知"


# ── 提示音（水滴声合成 + 播放）────────────────────────────────────

_chime_wav_path: str | None = None


def _generate_water_drop_wav() -> str:
    """合成水滴/气泡声 WAV 文件

    分两段：
    1. 撞击瞬间：极短白噪声（模拟水面破裂）
    2. 气泡振荡：低频阻尼正弦波（模拟气泡回弹）

    总长约 90ms，听起来像轻轻一滴水落入杯中。
    """
    global _chime_wav_path
    if _chime_wav_path and os.path.exists(_chime_wav_path):
        return _chime_wav_path

    sample_rate = 44100
    duration = 0.09

    all_samples = []
    n = int(sample_rate * duration)

    for i in range(n):
        t = i / sample_rate

        noise = 0.0
        if t < 0.012:
            noise = (random.random() * 2 - 1) * math.exp(-t * 250)

        freq = 250
        tone_env = math.exp(-t * 45)
        tone = math.sin(2 * math.pi * freq * t) * tone_env

        sample = noise * 0.35 + tone * 0.25
        all_samples.append(int(sample * 32767))

    total = len(all_samples)

    fd, tmp_path = tempfile.mkstemp(suffix='.wav')
    os.close(fd)

    with wave.open(tmp_path, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack('<' + 'h' * total, *all_samples))

    _chime_wav_path = tmp_path
    return tmp_path


def play_gentle_chime():
    """播放水滴提示音"""
    try:
        wav_path = _generate_water_drop_wav()
        winsound.PlaySound(wav_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
    except Exception:
        pass


# ── ctypes Windows API 封装 ───────────────────────────────────────────

class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

SM_CXSCREEN = 0
SM_CYSCREEN = 1
GWL_STYLE = -16
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000

_user32 = ctypes.windll.user32


def _get_cursor_pos() -> tuple[int, int]:
    pt = POINT()
    _user32.GetCursorPos(ctypes.byref(pt))
    return (pt.x, pt.y)


def _get_foreground_hwnd() -> int:
    return _user32.GetForegroundWindow()


def _get_window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return (rect.left, rect.top, rect.right, rect.bottom)


def _get_system_metrics(index: int) -> int:
    return _user32.GetSystemMetrics(index)


def _get_window_style(hwnd: int) -> int:
    return _user32.GetWindowLongW(hwnd, GWL_STYLE)


# ── 鼠标空闲检测 ──────────────────────────────────────────────────────

_last_mouse_pos: tuple[int, int] | None = None
_last_mouse_move_time: float = 0.0


def update_mouse_state() -> float:
    """更新鼠标状态，返回距上次移动的秒数"""
    global _last_mouse_pos, _last_mouse_move_time
    try:
        pos = _get_cursor_pos()
    except Exception:
        return 0.0

    now = time.time()
    if _last_mouse_pos is None:
        _last_mouse_pos = pos
        _last_mouse_move_time = now
        return 0.0

    if pos != _last_mouse_pos:
        _last_mouse_pos = pos
        _last_mouse_move_time = now

    return now - _last_mouse_move_time


# ── 全屏检测 ──────────────────────────────────────────────────────────

def is_fullscreen() -> bool:
    """检测前台窗口是否处于全屏状态（游戏、视频全屏等）"""
    try:
        hwnd = _get_foreground_hwnd()
        if not hwnd:
            return False

        # 核心判断：真正的全屏应用没有标题栏
        style = _get_window_style(hwnd)
        if style & WS_CAPTION:
            return False

        # 获取窗口和屏幕尺寸
        left, top, right, bottom = _get_window_rect(hwnd)
        win_w = right - left
        win_h = bottom - top

        screen_w = _get_system_metrics(SM_CXSCREEN)
        screen_h = _get_system_metrics(SM_CYSCREEN)

        if screen_w <= 0 or screen_h <= 0:
            return False

        area_ratio = (win_w * win_h) / (screen_w * screen_h)
        return area_ratio >= FULLSCREEN_RATIO

    except Exception:
        return False


# ── 主循环 ────────────────────────────────────────────────────────────

_DEBUG = False  # 诊断模式已关闭

def _dbg(msg: str):
    if _DEBUG:
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "debug.log"), "a", encoding="utf-8") as f:
                f.write(f"{datetime.now().strftime('%H:%M:%S')} {msg}\n")
        except Exception:
            pass

async def main():
    log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "listener_errors.log")
    logging.basicConfig(
        filename=log_path,
        level=logging.WARNING,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    print("=" * 60)
    print("  [*] Windows Verification Code Extractor v2.0")
    print("  通知弹窗 → 提取验证码 → 复制到剪贴板")
    print("=" * 60)
    print(f"  智能模式: 活跃 {POLL_ACTIVE}s | 空闲 {POLL_IDLE}s | 全屏 {POLL_FULLSCREEN}s")
    print(f"  Sound:      water drop")
    print()

    listener = UserNotificationListener.current
    if not listener:
        print("[X] Cannot access notification listener.")
        print("    Requires Windows 10 Build 14393+.")
        return 1

    print("正在请求通知访问权限...")
    access = await listener.request_access_async()
    if access == UserNotificationListenerAccessStatus.DENIED:
        print("[X] Notification access denied!")
        print("    Go to Windows Settings > System > Notifications to allow.")
        return 1
    status_str = {0: "未指定", 1: "已允许", 2: "已拒绝"}.get(int(access), str(access))
    print(f"[OK] Notification access: {status_str}")
    print()

    print("[OK] Listener started, waiting for verification codes...")
    print("   (code auto-copied to clipboard, just Ctrl+V)")
    print("   Press Ctrl+C to stop")
    print()

    known_ids: set[str] = set()
    last_code: str | None = None
    last_code_time: float = 0
    current_mode = "active"
    prev_mode = ""

    update_mouse_state()

    try:
        existing = await listener.get_notifications_async(NotificationKinds.TOAST)
        if existing:
            for n in existing:
                if n.id:
                    known_ids.add(str(n.id))
            print(f"[startup] Skipped {len(known_ids)} existing notifications")
    except Exception as e:
        print(f"[启动] 读取已有通知出错: {e}")

    print()

    try:
        while True:
            # 1. 检测环境状态
            if is_fullscreen():
                new_mode = "fullscreen"
            elif update_mouse_state() > IDLE_TIMEOUT:
                new_mode = "idle"
            else:
                new_mode = "active"

            if new_mode != current_mode:
                ts = datetime.now().strftime('%H:%M:%S')
                mode_names = {"active": "[>] ACTIVE", "idle": "[-] IDLE", "fullscreen": "[!] FULLSCREEN"}
                print(f"[{ts}] {mode_names.get(new_mode, new_mode)}")
                current_mode = new_mode

            # 2. 确定轮询间隔
            if current_mode == "fullscreen":
                poll_interval = POLL_FULLSCREEN
            elif current_mode == "idle":
                poll_interval = POLL_IDLE
            else:
                poll_interval = POLL_ACTIVE

            # 3. 检查通知
            try:
                notifications = await listener.get_notifications_async(NotificationKinds.TOAST)
                total = len(notifications) if notifications else 0
                new_count = 0
                if notifications:
                    for n in notifications:
                        nid = str(n.id) if n.id else ""
                        if nid and nid in known_ids:
                            continue
                        new_count += 1

                        text = get_notification_text(n)
                        if not text:
                            if nid:
                                known_ids.add(nid)
                            continue

                        code, pattern = extract_verification_code(text)
                        if nid:
                            known_ids.add(nid)

                        if code:
                            now = time.time()
                            if code == last_code and now - last_code_time < 3:
                                _dbg(f"SKIP duplicate code {code}")
                                continue
                            last_code = code
                            last_code_time = now

                            pyperclip.copy(code)
                            _dbg(f"COPIED: {code} (from: {get_app_name(n)}, pattern: {pattern})")
                            play_gentle_chime()

                            ts = datetime.now().strftime('%H:%M:%S')
                            app = get_app_name(n)
                            print(f"[{ts}] [OK] Code copied to clipboard: {code}")
                            print(f"  来源: {app}")
                            print(f"  文本: {text[:150]}")
                            print()
                            sys.stdout.flush()

                if len(known_ids) > 500:
                    known_ids = set(list(known_ids)[-200:])

                _dbg(f"mode={current_mode} poll={poll_interval}s total={total} new={new_count} known={len(known_ids)}")

            except Exception as e:
                dt = datetime.now().strftime('%H:%M:%S')
                print(f"[{dt}] [WARN] Polling error: {e}")
                logging.warning(f"轮询出错: {e}\n{traceback.format_exc()}")

            await asyncio.sleep(poll_interval)

    except KeyboardInterrupt:
        print("\n[BYE] Listener stopped")

    return 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except Exception as e:
        log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "listener_errors.log")
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now()} [FATAL] {e}\n{traceback.format_exc()}\n")
        raise
