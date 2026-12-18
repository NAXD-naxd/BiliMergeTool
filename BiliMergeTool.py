import os
import sys
import re
import json
import queue
import shutil
import ctypes
import tempfile
import subprocess
import threading
import time
import socket
import base64
import struct
import urllib.request
import requests
import customtkinter as ctk
from tkinter import filedialog, messagebox
from PIL import Image
from urllib.parse import urlparse, parse_qs

try:
    from winotify import Notification, audio
    HAS_WINOTIFY = True
except ImportError:
    HAS_WINOTIFY = False

APP_TITLE = "B站缓存合并工具"
APP_VERSION = "3.4.0"
APP_ID = "BiliMergeTool.Desktop"

# B站 DASH 流 ID（文件名形如 123456-1-30080.m4s）
# 音频：30216=64K / 30232=132K / 30280=192K / 30250、30251=杜比 / 30255=Hi-Res
AUDIO_STREAM_IDS = ("30216", "30232", "30250", "30251", "30255", "30280")
# 视频：30011=240P / 30016=360P / 30032=480P / 30064=720P / 30077=1080P+
#       30080=1080P / 30112=1080P60 / 30120=4K / 30125、30126=HDR、杜比视界 / 30127=8K
VIDEO_STREAM_IDS = ("30011", "30016", "30032", "30064", "30074", "30077",
                    "30080", "30112", "30116", "30120", "30125", "30126", "30127")
AUDIO_NAME_HINTS = ("audio", "音频")
VIDEO_NAME_HINTS = ("video", "视频")
TEMP_PREFIX = "temp_"

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_TIME_RE = re.compile(r"time=\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_YTDLP_PCT_RE = re.compile(r"\[download\]\s+(\d+(?:\.\d+)?)%")

ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")

if sys.platform == "win32":
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


def resource_path(relative_path):
    """获取资源的绝对路径，兼容 PyInstaller 打包后的单文件/单目录模式"""
    if hasattr(sys, '_MEIPASS'):
        return os.path.join(sys._MEIPASS, relative_path)
    return os.path.join(os.path.abspath("."), relative_path)


def _get_startupinfo():
    if sys.platform == "win32":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE
        return si
    return None


def settings_path():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "BiliMergeTool", "settings.json")


def load_settings():
    try:
        with open(settings_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_settings(data):
    try:
        path = settings_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# ================= B站登录（扫码）与清晰度 =================
BILI_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
           "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
BILI_HEADERS = {"User-Agent": BILI_UA, "Referer": "https://www.bilibili.com/"}
BILI_QR_GENERATE = "https://passport.bilibili.com/x/passport-login/web/qrcode/generate?source=main-fe-header"
BILI_QR_POLL = "https://passport.bilibili.com/x/passport-login/web/qrcode/poll?qrcode_key=%s&source=main-fe-header"
BILI_NAV = "https://api.bilibili.com/x/web-interface/nav"
COOKIE_NAMES = ("SESSDATA", "bili_jct", "DedeUserID", "DedeUserID__ckMd5", "sid")

# 清晰度 -> B站 DASH 流 ID（yt-dlp 的 format_id）
QUALITY_CHOICES = [
    ("自动（最高画质）", None),
    ("8K 超高清", "30127"),
    ("4K 超清", "30120"),
    ("1080P 60帧", "30112"),
    ("1080P 高码率", "30077"),
    ("1080P 高清", "30080"),
    ("720P 高清", "30064"),
    ("480P 标清", "30032"),
    ("360P 流畅", "30016"),
]
QUALITY_LABELS = [q[0] for q in QUALITY_CHOICES]
AUDIO_FORMAT_LABELS = ["MP3（有损）", "FLAC（无损，不转码）"]
QUALITY_FORMAT_IDS = dict(QUALITY_CHOICES)
# 电影/番剧的画面高度常是 3840x1608、1920x804 这种宽银幕比例，
# 选清晰度时先用流 ID 精确命中，命中不到再按高度上限回退，避免一选 1080P 就跳到 4K
QUALITY_HEIGHT_CAPS = {
    "8K 超高清": 4320,
    "4K 超清": 2160,
    "1080P 60帧": 1080,
    "1080P 高码率": 1080,
    "1080P 高清": 1080,
    "720P 高清": 720,
    "480P 标清": 480,
    "360P 流畅": 360,
}


def cookies_path():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "BiliMergeTool", "cookies.dat")


def _dpapi(protect, data):
    """用 Windows DPAPI 加密/解密本机用户的数据；失败返回 None"""
    if sys.platform != "win32" or not data:
        return None
    try:
        class BLOB(ctypes.Structure):
            _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.c_void_p)]

        fn = (ctypes.windll.crypt32.CryptProtectData if protect
              else ctypes.windll.crypt32.CryptUnprotectData)
        fn.argtypes = [ctypes.POINTER(BLOB), ctypes.c_wchar_p, ctypes.POINTER(BLOB),
                       ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
                       ctypes.POINTER(BLOB)]
        fn.restype = ctypes.c_int
        buf = ctypes.create_string_buffer(data, len(data))
        in_blob = BLOB(len(data), ctypes.cast(buf, ctypes.c_void_p))
        out_blob = BLOB()
        ok = fn(ctypes.byref(in_blob), None, None, None, None, 0,
                ctypes.byref(out_blob))
        if not ok:
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32 = ctypes.windll.kernel32
            kernel32.LocalFree.argtypes = [ctypes.c_void_p]
            kernel32.LocalFree.restype = ctypes.c_void_p
            kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None


def save_cookies(cookies):
    data = json.dumps(cookies, ensure_ascii=False).encode("utf-8")
    enc = _dpapi(True, data)
    payload = (b"DPAPI1" + enc) if enc is not None else (b"PLAIN1" + data)
    path = cookies_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(payload)


def load_cookies():
    path = cookies_path()
    if not os.path.isfile(path):
        return None
    try:
        raw = open(path, "rb").read()
        if raw[:6] == b"DPAPI1":
            dec = _dpapi(False, raw[6:])
            if dec is None:
                return None
            raw = dec
        elif raw[:6] == b"PLAIN1":
            raw = raw[6:]
        else:
            return None
        data = json.loads(raw.decode("utf-8"))
        if isinstance(data, dict) and data.get("SESSDATA"):
            return data
        return None
    except Exception:
        return None


def clear_cookies():
    try:
        os.remove(cookies_path())
    except OSError:
        pass


def cookies_to_netscape(cookies, expiry=None):
    """转成 yt-dlp --cookies 读取的 Netscape 格式"""
    if expiry is None:
        expiry = int(time.time()) + 30 * 86400
    lines = ["# Netscape HTTP Cookie File"]
    for name, value in cookies.items():
        if not value:
            continue
        lines.append("\t".join([".bilibili.com", "TRUE", "/", "TRUE",
                                 str(expiry), name, str(value)]))
    return "\n".join(lines) + "\n"


def bili_qr_generate():
    r = requests.get(BILI_QR_GENERATE, headers=BILI_HEADERS, timeout=15)
    r.raise_for_status()
    data = r.json()
    if data.get("code") != 0:
        raise RuntimeError("生成二维码失败：%s" % data.get("message"))
    d = data.get("data") or {}
    return d.get("url", ""), d.get("qrcode_key", "")


def bili_qr_poll(qrcode_key):
    r = requests.get(BILI_QR_POLL % qrcode_key, headers=BILI_HEADERS, timeout=15)
    r.raise_for_status()
    data = r.json()
    if data.get("code") != 0:
        return {"state": "error", "message": data.get("message", "未知错误")}
    d = data.get("data") or {}
    code = d.get("code")
    if code == 0:
        cookies = {}
        qs = parse_qs(urlparse(d.get("url") or "").query)
        for name in COOKIE_NAMES:
            # 优先 Set-Cookie 的原始值（和浏览器实际发送的一致），没有再退到 URL 参数
            if r.cookies.get(name):
                cookies[name] = r.cookies.get(name)
            elif name in qs and qs[name]:
                cookies[name] = qs[name][0]
        return {"state": "ok", "cookies": cookies, "url": d.get("url")}
    if code == 86101:
        return {"state": "waiting", "message": "等待扫码"}
    if code == 86090:
        return {"state": "scanned", "message": "已扫码，请在手机上确认"}
    if code == 86038:
        return {"state": "expired", "message": "二维码已过期"}
    return {"state": "error", "message": d.get("message") or ("code %s" % code)}


def bili_nav(cookies):
    """用 Cookie 查账号信息；登录失效返回 None"""
    try:
        r = requests.get(BILI_NAV, headers=BILI_HEADERS, cookies=cookies, timeout=15)
        data = r.json()
    except Exception:
        return None
    if data.get("code") != 0:
        return None
    d = data.get("data") or {}
    if not d.get("isLogin"):
        return None
    return {"uname": d.get("uname") or "",
            "vip": bool(d.get("vipStatus")),
            "vip_type": d.get("vipType", 0)}


def parse_cookie_text(text):
    """解析 'SESSDATA=..; bili_jct=..'（也认 Cookie: 前缀 / 多行），只取登录相关项"""
    out = {}
    if not text:
        return out
    text = text.strip()
    if text.lower().startswith("cookie:"):
        text = text[7:]
    for part in re.split(r"[;\n\r]+", text):
        part = part.strip()
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        key, value = key.strip(), value.strip().strip('"')
        if key in COOKIE_NAMES and value:
            out[key] = value
    return out


def find_edge():
    """找系统里的 Edge（Windows 10/11 自带）"""
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""),
                     r"Microsoft\Edge\Application\msedge.exe"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


class MiniWebSocket:
    """够用的最小 WebSocket 客户端（RFC6455），只用来调 CDP，纯标准库实现"""

    def __init__(self, url):
        rest = url[len("ws://"):]
        hostport, path = rest.split("/", 1)
        host, port = hostport.split(":")
        self.s = socket.create_connection((host, int(port)), timeout=15)
        self.s.settimeout(15)
        key = base64.b64encode(os.urandom(16)).decode()
        req = ("GET /%s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\n"
               "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
               "Sec-WebSocket-Version: 13\r\n\r\n" % (path, hostport, key))
        self.s.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.s.recv(4096)
            if not chunk:
                raise ConnectionError("handshake closed")
            buf += chunk
        head, _, self.buf = buf.partition(b"\r\n\r\n")
        if b"101" not in head.split(b"\r\n")[0]:
            raise ConnectionError("bad handshake")
        self._id = 0

    def _recv_exact(self, n):
        while len(self.buf) < n:
            chunk = self.s.recv(65536)
            if not chunk:
                raise ConnectionError("closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send(self, text):
        data = text.encode()
        mask = os.urandom(4)
        n = len(data)
        if n < 126:
            header = bytes([0x81, 0x80 | n])
        elif n < 65536:
            header = bytes([0x81, 0x80 | 126]) + struct.pack(">H", n)
        else:
            header = bytes([0x81, 0x80 | 127]) + struct.pack(">Q", n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.s.sendall(header + mask + masked)

    def recv(self):
        while True:
            h = self._recv_exact(2)
            opcode = h[0] & 0x0F
            masked = h[1] & 0x80
            n = h[1] & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._recv_exact(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._recv_exact(8))[0]
            m = self._recv_exact(4) if masked else None
            payload = self._recv_exact(n)
            if m:
                payload = bytes(b ^ m[i % 4] for i, b in enumerate(payload))
            if opcode == 9:
                self.s.sendall(bytes([0x8A, 0x80 | len(payload)]) + os.urandom(4))
                continue
            return opcode, payload.decode("utf-8", "replace")

    def call(self, method, params=None, timeout=15):
        self._id += 1
        self.send(json.dumps({"id": self._id, "method": method, "params": params or {}}))
        end = time.time() + timeout
        while time.time() < end:
            op, text = self.recv()
            if op != 1:
                continue
            try:
                msg = json.loads(text)
            except Exception:
                continue
            if msg.get("id") == self._id:
                return msg
        raise TimeoutError("CDP 调用超时: %s" % method)

    def close(self):
        try:
            self.s.close()
        except Exception:
            pass


def cookies_from_cdp(cookies):
    """从 CDP 返回的 cookie 列表里挑出 B站 登录相关的"""
    out = {}
    for c in cookies or []:
        domain = (c.get("domain") or "").lower()
        name = c.get("name")
        if "bilibili.com" in domain and name in COOKIE_NAMES and c.get("value"):
            out[name] = c.get("value")
    return out


class BrowserLogin:
    """用 Edge 的远程调试端口读登录后的 Cookie；密码/短信验证在官方页面里完成"""

    def __init__(self, edge_path):
        self.edge = edge_path
        self.proc = None
        self.port = None
        self.profile = None

    def start(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.port = s.getsockname()[1]
        s.close()
        self.profile = tempfile.mkdtemp(prefix="bili_login_")
        self.proc = subprocess.Popen(
            [self.edge, "--remote-debugging-port=%d" % self.port,
             "--user-data-dir=%s" % self.profile,
             "--no-first-run", "--no-default-browser-check",
             "https://passport.bilibili.com/login"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def read_cookies(self):
        """连上 CDP 读全部 cookie；失败返回 None"""
        try:
            with urllib.request.urlopen(
                    "http://127.0.0.1:%d/json/list" % self.port, timeout=2) as r:
                targets = json.load(r)
            wsurl = None
            for t in targets:
                if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                    wsurl = t["webSocketDebuggerUrl"]
                    break
            if not wsurl:
                return None
            ws = MiniWebSocket(wsurl)
            try:
                ws.call("Network.enable", timeout=5)
                resp = ws.call("Network.getAllCookies", timeout=8)
                raw = (resp.get("result") or {}).get("cookies") or []
                return cookies_from_cdp(raw)
            finally:
                ws.close()
        except Exception:
            return None

    def close(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        if self.profile:
            # Edge 退出后可能还短暂占用文件，重试几次再删临时配置
            for _ in range(6):
                try:
                    shutil.rmtree(self.profile)
                    break
                except OSError:
                    time.sleep(0.3)


def build_format_selector(quality_label):
    """清晰度 -> yt-dlp -f 表达式。

    顺序：精确流 ID（普通视频的 AVC 流）→ 该高度上限内优先 AVC → 该高度上限内任意编码 → 最高。
    这样电影/番剧（宽银幕、流 ID 和普通视频不同）选 1080P 时也能拿到 1080P 一档，而不是直接跳到最高画质。
    """
    fid = QUALITY_FORMAT_IDS.get(quality_label)
    cap = QUALITY_HEIGHT_CAPS.get(quality_label)
    if not fid or not cap:
        return "bv+ba/b"
    return ("%s+ba/bv*[height<=%d][vcodec^=avc1]+ba/"
            "bv*[height<=%d]+ba/bv+ba/b" % (fid, cap, cap))


def build_download_cmd(ytdlp_path, ffmpeg_path, url, download_dir, merge_av,
                       quality_label="自动（最高画质）", cookie_file=None,
                       audio_format="MP3（有损）"):
    base = [ytdlp_path, "--no-playlist", "--newline"]
    if cookie_file:
        base += ["--cookies", cookie_file]
    out_template = os.path.join(download_dir, "%(title)s.%(ext)s")
    ff = ["--ffmpeg-location", ffmpeg_path]
    if merge_av:
        cmd = base + ["-f", build_format_selector(quality_label),
                      "--merge-output-format", "mp4"] + ff + ["-o", out_template, "--", url]
    elif "FLAC" in (audio_format or ""):
        # 只接受 Hi-Res FLAC 流；没有的时候由 run_download 回退成「原样保存最佳音频」
        cmd = base + ["-f", "ba[acodec=flac]", "-x", "--audio-format", "flac"] + ff + ["-o", out_template, "--", url]
    elif "原样" in (audio_format or ""):
        cmd = base + ["-f", "ba"] + ff + ["-o", out_template, "--", url]
    else:
        cmd = base + ["-f", "ba", "-x", "--audio-format", "mp3"] + ff + ["-o", out_template, "--", url]
    return cmd


def sanitize_filename(name):
    """去掉 Windows 非法字符，以及结尾的点和空格"""
    name = re.sub(r'[\\/:*?"<>|\r\n\t]', '_', name).strip()
    name = name.rstrip(". ")
    return name


def unique_path(path):
    """目标已存在时自动加 (1)、(2)……，不再静默覆盖"""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    i = 1
    while os.path.exists(f"{base} ({i}){ext}"):
        i += 1
    return f"{base} ({i}){ext}"


def classify_m4s(filename):
    """按文件名里的流 ID / 关键字判断是音频还是视频，判断不出返回 None"""
    low = filename.lower()
    for sid in AUDIO_STREAM_IDS:
        if sid in low:
            return "audio"
    for sid in VIDEO_STREAM_IDS:
        if sid in low:
            return "video"
    for hint in AUDIO_NAME_HINTS:
        if hint in low:
            return "audio"
    for hint in VIDEO_NAME_HINTS:
        if hint in low:
            return "video"
    return None


def pick_streams(folder):
    """找出音视频两个 m4s 文件，返回 (视频文件名, 音频文件名, 识别方式说明)"""
    try:
        names = [f for f in os.listdir(folder)
                 if f.lower().endswith('.m4s') and not f.startswith(TEMP_PREFIX)]
    except OSError as e:
        raise ValueError(f"无法读取文件夹: {e}")

    if not names:
        raise ValueError("未找到任何 .m4s 文件。")

    sizes = {}
    for f in names:
        try:
            sizes[f] = os.path.getsize(os.path.join(folder, f))
        except OSError:
            sizes[f] = 0

    videos = [f for f in names if classify_m4s(f) == "video"]
    audios = [f for f in names if classify_m4s(f) == "audio"]

    if videos and audios:
        video = max(videos, key=lambda f: sizes[f])
        audio = max(audios, key=lambda f: sizes[f])
        how = "文件名流ID" if len(names) == 2 else f"文件名流ID（{len(names)} 个文件）"
        return video, audio, how

    if len(names) < 2:
        raise ValueError("文件数量不足，无法区分音视频。")

    ordered = sorted(names, key=lambda f: sizes[f], reverse=True)
    video, audio = ordered[0], ordered[-1]
    if sizes[video] >= 2 * max(1, sizes[audio]):
        return video, audio, "文件体积（视频明显更大）"
    return video, audio, "文件体积（两者体积接近，如结果异常请改用带流ID的缓存目录）"


def build_merge_cmd(ffmpeg_path, video, audio, output, subtitle=None):
    """拼 ffmpeg 合并命令；有字幕时封装为带 ASS 字幕的 MKV"""
    cmd = [ffmpeg_path, "-y", "-hide_banner", "-nostdin", "-i", video, "-i", audio]
    if subtitle:
        cmd += ["-i", subtitle,
                "-map", "0", "-map", "1", "-map", "2",
                "-c", "copy", "-c:s", "ass", output]
    else:
        cmd += ["-c", "copy", output]
    return cmd


def build_audio_cmd(ffmpeg_path, audio, output, quality="2"):
    return [ffmpeg_path, "-y", "-hide_banner", "-nostdin", "-i", audio,
            "-vn", "-c:a", "libmp3lame", "-q:a", quality, output]


def normalize_url(text):
    """把裸 BV 号 / av 号 / 无协议链接补全成完整 URL"""
    t = text.strip()
    if not t:
        return t
    if re.fullmatch(r"[Bb][Vv][0-9A-Za-z]{10}", t):
        return "https://www.bilibili.com/video/" + t
    if re.fullmatch(r"[Aa][Vv]\d+", t):
        return "https://www.bilibili.com/video/" + t
    if re.match(r"^(www\.|b23\.tv|bilibili\.com|m\.bilibili\.com)", t, re.I):
        return "https://" + t
    return t


def find_ytdlp():
    """优先用 exe 同目录的 yt-dlp（方便自己更新），否则用内置的"""
    try:
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        external = os.path.join(exe_dir, "yt-dlp.exe")
        if os.path.exists(external):
            return external
    except Exception:
        pass
    return resource_path(os.path.join("bin", "yt-dlp.exe"))


def _hms_to_seconds(h, m, s):
    return int(h) * 3600 + int(m) * 60 + float(s)


class LoginDialog(ctk.CTkToplevel):
    """B站扫码登录窗口：二维码登录，密码不经过本程序"""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("登录 B站")
        self.geometry("360x680")
        self.resizable(False, False)
        self.transient(app)
        try:
            self.grab_set()
        except Exception:
            pass
        self.qr_key = None
        self._stop = False
        self._browser = None

        ctk.CTkLabel(self, text="使用 B站 App 扫码登录",
                     font=ctk.CTkFont(size=16, weight="bold")).pack(pady=(14, 6))
        self.lbl_img = ctk.CTkLabel(self, text="", width=240, height=240)
        self.lbl_img.pack(pady=4)
        self.lbl_status = ctk.CTkLabel(self, text="正在获取二维码...", text_color="#6cb6ff")
        self.lbl_status.pack(pady=(6, 2))
        ctk.CTkLabel(self, text="登录后可下载 1080P 及以上清晰度与大会员内容。\n"
                                "Cookie 仅保存在本机（Windows DPAPI 加密）；密码不经过本程序",
                     text_color="gray", justify="center",
                     font=ctk.CTkFont(size=11)).pack(pady=(2, 8))
        self.btn_browser = ctk.CTkButton(
            self, text="🌐 浏览器登录（密码 / 短信验证码）", width=240,
            command=self.browser_login)
        self.btn_browser.pack(pady=4)
        ctk.CTkLabel(self, text="— 或 —", text_color="gray").pack(pady=(2, 0))
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(pady=4)
        self.btn_refresh = ctk.CTkButton(row, text="刷新二维码", width=110, command=self.refresh)
        self.btn_refresh.pack(side="left", padx=(0, 6))
        ctk.CTkButton(row, text="关闭", width=110, fg_color="gray",
                      command=self.close).pack(side="left")

        ctk.CTkLabel(self, text="已在浏览器登录？复制 Cookie 粘贴到这里：", text_color="gray",
                     font=ctk.CTkFont(size=11)).pack(pady=(6, 1))
        self.entry_cookie = ctk.CTkEntry(
            self, width=310, placeholder_text="SESSDATA=...; bili_jct=...; DedeUserID=...")
        self.entry_cookie.pack(pady=(2, 2))
        ctk.CTkButton(self, text="导入 Cookie", width=140,
                      command=self.import_cookie).pack(pady=(0, 4))
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()

    def import_cookie(self):
        data = parse_cookie_text(self.entry_cookie.get())
        if not data.get("SESSDATA"):
            self._set_status("没解析到 SESSDATA，请粘贴完整的 Cookie 字符串")
            return
        full = {k: data[k] for k in COOKIE_NAMES if data.get(k)}
        try:
            save_cookies(full)
        except Exception as e:
            self._set_status("保存登录失败: %s" % e)
            return
        self._log("[*] 已从手动粘贴导入 B站 Cookie")
        self._login_done()

    # ---------- 浏览器登录（密码 / 短信验证码） ----------
    def browser_login(self):
        if self._browser is not None:
            return
        edge = find_edge()
        if not edge:
            self._set_status("没找到 Edge 浏览器（Windows 10/11 自带）")
            return
        self.btn_browser.configure(state="disabled")
        self._set_status("正在打开浏览器...")
        self._stop = False
        browser = BrowserLogin(edge)
        try:
            browser.start()
        except Exception as e:
            self._set_status("启动浏览器失败: %s" % e)
            self.btn_browser.configure(state="normal")
            return
        self._browser = browser
        self._log("[*] 登录弹窗：已启动临时 Edge（CDP 端口 %d），请在弹出的窗口里登录" % browser.port)
        threading.Thread(target=self._browser_poll, args=(browser,), daemon=True).start()

    def _log(self, msg):
        try:
            self.app.log(msg)
        except Exception:
            pass

    def _browser_poll(self, browser):
        self._ui(lambda: self._set_status(
            "请在刚刚弹出的 Edge 窗口里登录（密码或短信验证码），登录后自动读取"))
        end = time.time() + 300
        detected = False
        while not self._stop and time.time() < end:
            if not browser.alive():
                self._ui(lambda: self._set_status("浏览器已关闭，可重新点浏览器登录"))
                self._log("[!] 临时浏览器已关闭，但没有检测到 B站 登录态")
                break
            cookies = browser.read_cookies()
            if cookies and cookies.get("SESSDATA"):
                detected = True
                full = {k: cookies[k] for k in COOKIE_NAMES if cookies.get(k)}
                self._log("[*] 检测到 B站 登录态（SESSDATA），正在保存...")
                try:
                    save_cookies(full)
                except Exception as e:
                    self._ui(lambda e=e: self._set_status("保存登录失败: %s" % e))
                    break
                browser.close()
                self._browser = None
                self._ui(self._login_done)
                return
            time.sleep(2)
        if not detected and not self._stop:
            if self._browser is not None and self._browser.alive():
                self._log("[!] 浏览器登录等待超时（%d 秒）" % 300)
                self._ui(lambda: self._set_status("等待超时，请重新点浏览器登录"))
            elif self._browser is not None:
                self._ui(lambda: self._set_status("浏览器已关闭，可重新点浏览器登录"))
        if self._browser is not None:
            try:
                self._browser.close()
            except Exception:
                pass
            self._browser = None
        self._ui(lambda: self._safe_btn_enable())

    def _safe_btn_enable(self):
        try:
            if self.winfo_exists():
                self.btn_browser.configure(state="normal")
        except Exception:
            pass

    def _set_status(self, text):
        try:
            if self.winfo_exists():
                self.lbl_status.configure(text=text)
        except Exception:
            pass

    def _qr_status(self, text):
        """二维码轮询的状态更新；浏览器登录进行中时不覆盖提示"""
        try:
            if self._browser is None and self.winfo_exists():
                self.lbl_status.configure(text=text)
        except Exception:
            pass

    def _login_done(self):
        try:
            self.lbl_status.configure(text="登录成功！")
            self.app.refresh_login_state()
            self.after(600, self.close)
        except Exception:
            pass

    def refresh(self):
        self.btn_refresh.configure(state="disabled")
        self.lbl_status.configure(text="正在获取二维码...")
        threading.Thread(target=self._fetch, daemon=True).start()

    def _fetch(self):
        try:
            url, key = bili_qr_generate()
        except Exception as e:
            self._ui(lambda e=e: self.lbl_status.configure(text="获取二维码失败: %s" % e))
            return
        if not url or not key:
            self._ui(lambda: self.lbl_status.configure(text="接口没有返回二维码"))
            return
        self.qr_key = key
        try:
            img = self._make_qr(url)
        except Exception as e:
            self._ui(lambda e=e: self.lbl_status.configure(text="生成二维码失败: %s" % e))
            return

        def show():
            self.lbl_img.configure(image=img)
            self.lbl_img.image = img
            self.lbl_status.configure(text="请用 B站 App 扫一扫")
            self.btn_refresh.configure(state="normal")

        self._ui(show)
        threading.Thread(target=self._poll_loop, args=(key,), daemon=True).start()

    def _make_qr(self, text):
        import qrcode
        qr = qrcode.QRCode(border=2, box_size=6)
        qr.add_data(text)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
        return ctk.CTkImage(light_image=img, dark_image=img, size=(240, 240))

    def _poll_loop(self, key):
        while not self._stop:
            time.sleep(2)
            if self._stop:
                break
            try:
                res = bili_qr_poll(key)
            except Exception as e:
                self._ui(lambda e=e: self.lbl_status.configure(text="轮询失败: %s" % e))
                continue
            st = res.get("state")
            if st == "waiting":
                self._ui(lambda: self._qr_status("等待扫码..."))
            elif st == "scanned":
                self._ui(lambda: self._qr_status("已扫码，请在手机上确认登录"))
            elif st == "expired":
                self._ui(lambda: self._qr_status("二维码已过期，请点刷新"))
                break
            elif st == "ok":
                cookies = res.get("cookies") or {}
                if not cookies.get("SESSDATA"):
                    self._ui(lambda: self.lbl_status.configure(
                        text="登录成功但没拿到 Cookie，请刷新重试"))
                    break
                try:
                    save_cookies(cookies)
                except Exception as e:
                    self._ui(lambda e=e: self.lbl_status.configure(text="保存登录失败: %s" % e))
                    break

                def done():
                    self.lbl_status.configure(text="登录成功！")
                    self.app.refresh_login_state()
                    self.after(600, self.close)

                self._ui(done)
                break
            else:
                msg = res.get("message") or "未知错误"
                self._ui(lambda m=msg: self.lbl_status.configure(text="登录失败: %s" % m))
                break

    def _ui(self, fn):
        try:
            self.app.safe_ui(fn)
        except Exception:
            pass

    def close(self):
        self._stop = True
        if self._browser is not None:
            try:
                self._browser.close()
            except Exception:
                pass
            self._browser = None
        try:
            self.grab_release()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass


class BiliMergeApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_TITLE} v{APP_VERSION}")
        self.geometry("680x740")
        self.resizable(False, False)

        try:
            self.iconbitmap(resource_path("favicon.ico"))
        except Exception:
            pass

        self.folder_path = ctk.StringVar()
        self.output_name = ctk.StringVar(value="")
        self.include_danmaku = ctk.BooleanVar(value=True)
        self.extract_audio = ctk.BooleanVar(value=False)
        self.use_custom_name = ctk.BooleanVar(value=False)
        self.dl_merge = ctk.BooleanVar(value=True)
        self.output_to_download = ctk.BooleanVar(value=False)
        self.quality = ctk.StringVar(value=QUALITY_LABELS[0])
        self.audio_format = ctk.StringVar(value="MP3（有损）")

        default_dl = os.path.join(os.path.expanduser("~"), "Desktop", "B站下载")
        self.download_dir = ctk.StringVar(value=default_dl)

        self.bg_image_ref = None
        self.bg_label = ctk.CTkLabel(self, text="")
        self.bg_label.place(x=0, y=0, relwidth=1, relheight=1)

        self.log_queue = queue.Queue()
        self.ui_queue = queue.Queue()

        self._busy = False
        self._proc = None
        self._last_pct = -1
        self._last_output_dir = ""

        self._apply_settings(load_settings())
        self.setup_ui()
        self._save_settings()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._drain_queues)

    # ================= 配置持久化 =================
    def _apply_settings(self, data):
        if not isinstance(data, dict):
            return
        dl = data.get("download_dir")
        if isinstance(dl, str) and dl.strip():
            self.download_dir.set(dl)
        for key, var in (
            ("dl_merge", self.dl_merge),
            ("include_danmaku", self.include_danmaku),
            ("extract_audio", self.extract_audio),
            ("output_to_download", self.output_to_download),
        ):
            if key in data:
                try:
                    var.set(bool(data[key]))
                except Exception:
                    pass
        q = data.get("quality")
        if q in QUALITY_LABELS:
            try:
                self.quality.set(q)
            except Exception:
                pass
        af = data.get("audio_format")
        if af in AUDIO_FORMAT_LABELS:
            try:
                self.audio_format.set(af)
            except Exception:
                pass

    def _save_settings(self):
        save_settings({
            "download_dir": self.download_dir.get(),
            "dl_merge": bool(self.dl_merge.get()),
            "include_danmaku": bool(self.include_danmaku.get()),
            "extract_audio": bool(self.extract_audio.get()),
            "output_to_download": bool(self.output_to_download.get()),
            "quality": self.quality.get(),
            "audio_format": self.audio_format.get(),
        })

    def setup_ui(self):
        # --- 顶部标题区 ---
        self.title_label = ctk.CTkLabel(self, text=APP_TITLE, font=ctk.CTkFont(size=24, weight="bold"), fg_color="transparent")
        self.title_label.pack(pady=(15, 5))

        # ================= 在线下载区 =================
        self.frame_url = ctk.CTkFrame(self, fg_color="transparent")
        self.frame_url.pack(fill="x", padx=20, pady=(10, 2))
        self.entry_url = ctk.CTkEntry(self.frame_url, placeholder_text="在此粘贴B站视频链接、BV号或av号...", width=450)
        self.entry_url.pack(side="left", padx=(0, 10))
        self.entry_url.bind("<Return>", lambda e: self.start_download_thread())
        self.btn_download = ctk.CTkButton(self.frame_url, text="📥 在线下载", width=100, command=self.start_download_thread)
        self.btn_download.pack(side="left")

        # 保存路径选择
        self.frame_dl_path = ctk.CTkFrame(self, fg_color="transparent")
        self.frame_dl_path.pack(fill="x", padx=20, pady=(2, 2))
        self.entry_dl_path = ctk.CTkEntry(self.frame_dl_path, textvariable=self.download_dir, width=450, state="readonly")
        self.entry_dl_path.pack(side="left", padx=(0, 10))
        self.btn_dl_browse = ctk.CTkButton(self.frame_dl_path, text="📂 路径", width=100, fg_color="gray", command=self.select_download_dir)
        self.btn_dl_browse.pack(side="left")

        # 下载合并选项
        self.frame_dl_options = ctk.CTkFrame(self, fg_color="transparent")
        self.frame_dl_options.pack(fill="x", padx=20, pady=(2, 10))
        self.chk_dl_merge = ctk.CTkCheckBox(self.frame_dl_options, text="下载后自动合并为MP4 (取消勾选则仅下载并转换音频为MP3)", variable=self.dl_merge)
        self.chk_dl_merge.pack(side="left")

        self.frame_audio_fmt = ctk.CTkFrame(self, fg_color="transparent")
        self.frame_audio_fmt.pack(fill="x", padx=20, pady=(0, 2))
        ctk.CTkLabel(self.frame_audio_fmt, text="仅音频格式:").pack(side="left")
        self.opt_audio_format = ctk.CTkOptionMenu(
            self.frame_audio_fmt, values=AUDIO_FORMAT_LABELS,
            variable=self.audio_format, width=190)
        self.opt_audio_format.pack(side="left", padx=(6, 8))
        ctk.CTkLabel(self.frame_audio_fmt, text="取消勾选「合并为MP4」时生效",
                     text_color="gray").pack(side="left")

        # 清晰度 + 登录
        self.frame_quality = ctk.CTkFrame(self, fg_color="transparent")
        self.frame_quality.pack(fill="x", padx=20, pady=(0, 8))
        ctk.CTkLabel(self.frame_quality, text="清晰度:").pack(side="left")
        self.opt_quality = ctk.CTkOptionMenu(self.frame_quality, values=QUALITY_LABELS,
                                             variable=self.quality, width=170,
                                             command=self._on_quality_change)
        self.opt_quality.pack(side="left", padx=(6, 12))
        self.lbl_login = ctk.CTkLabel(self.frame_quality, text="未登录", text_color="gray")
        self.lbl_login.pack(side="left")
        self.btn_login = ctk.CTkButton(self.frame_quality, text="登录 B站", width=80,
                                       command=self.open_login_dialog)
        self.btn_login.pack(side="right")
        self.btn_logout = ctk.CTkButton(self.frame_quality, text="退出", width=55,
                                        fg_color="gray", command=self.logout, state="disabled")
        self.btn_logout.pack(side="right", padx=(0, 6))

        # 分割线
        ctk.CTkLabel(self, text="——————————————————— 或者合并本地缓存 ———————————————————", text_color="gray", fg_color="transparent").pack(pady=5)

        # ================= 本地缓存合并区 =================
        self.frame_path = ctk.CTkFrame(self, fg_color="transparent")
        self.frame_path.pack(fill="x", padx=20, pady=5)
        self.entry_path = ctk.CTkEntry(self.frame_path, textvariable=self.folder_path, width=450, placeholder_text="请选择包含 .m4s 的文件夹...", state="readonly")
        self.entry_path.pack(side="left", padx=(0, 10))
        self.btn_browse = ctk.CTkButton(self.frame_path, text="📁 浏览", width=100, command=self.select_folder)
        self.btn_browse.pack(side="left")

        # --- 设置区（第一行：文件名） ---
        self.frame_settings = ctk.CTkFrame(self, fg_color="transparent")
        self.frame_settings.pack(fill="x", padx=20, pady=(10, 2))

        self.lbl_name = ctk.CTkLabel(self.frame_settings, text="输出文件名:", fg_color="transparent")
        self.lbl_name.pack(side="left")

        self.entry_name = ctk.CTkEntry(
            self.frame_settings,
            textvariable=self.output_name,
            width=250,
            state="disabled",
            text_color=("gray70", "gray50")
        )
        self.entry_name.pack(side="left", padx=(5, 10))

        self.chk_custom_name = ctk.CTkCheckBox(self.frame_settings, text="自定义名称",
                                               variable=self.use_custom_name, command=self.toggle_custom_name)
        self.chk_custom_name.pack(side="left", padx=(0, 5))

        # --- 设置区（第二行：处理选项） ---
        self.frame_settings2 = ctk.CTkFrame(self, fg_color="transparent")
        self.frame_settings2.pack(fill="x", padx=20, pady=(2, 6))

        self.chk_danmaku = ctk.CTkCheckBox(self.frame_settings2, text="合并弹幕(MKV)", variable=self.include_danmaku)
        self.chk_danmaku.pack(side="left", padx=(0, 15))

        self.chk_audio = ctk.CTkCheckBox(self.frame_settings2, text="仅提取音频(MP3)", variable=self.extract_audio)
        self.chk_audio.pack(side="left", padx=(0, 15))

        self.chk_out_dir = ctk.CTkCheckBox(self.frame_settings2, text="输出到下载路径", variable=self.output_to_download)
        self.chk_out_dir.pack(side="left")

        # --- 操作按钮区 ---
        self.frame_btns = ctk.CTkFrame(self, fg_color="transparent")
        self.frame_btns.pack(pady=(6, 4))

        self.btn_start = ctk.CTkButton(self.frame_btns, text="🚀 开始执行", font=ctk.CTkFont(size=16, weight="bold"), height=40, width=170, command=self.start_merge_thread)
        self.btn_start.pack(side="left", padx=(0, 10))

        self.btn_bg = ctk.CTkButton(self.frame_btns, text="🖼️ 换背景", height=40, width=90, fg_color="#555555", command=self.change_background)
        self.btn_bg.pack(side="left", padx=5)

        self.btn_reset_bg = ctk.CTkButton(self.frame_btns, text="🔙 还原", height=40, width=70, fg_color="#555555", command=self.reset_background)
        self.btn_reset_bg.pack(side="left", padx=5)

        self.btn_open = ctk.CTkButton(self.frame_btns, text="📂 打开目录", height=40, width=100, fg_color="#555555", command=self.open_output_dir)
        self.btn_open.pack(side="left", padx=5)

        # --- 进度条 ---
        self.progress_bar = ctk.CTkProgressBar(self, height=8, corner_radius=4)
        self.progress_bar.pack(fill="x", padx=20, pady=(2, 0))
        self.progress_bar.set(0)

        # --- 日志输出区 ---
        self.log_box = ctk.CTkTextbox(self, height=150, width=620, font=("Consolas", 13), text_color="#00FF00", fg_color="#1E1E1E")
        self.log_box.pack(padx=20, pady=(8, 18), fill="both", expand=True)
        self.log("系统就绪。可自定义背景、在线下载或本地合并...\n")
        self.refresh_login_state()

    # ================= 登录 / 清晰度 =================
    def _on_quality_change(self, _value):
        self._save_settings()

    def open_login_dialog(self):
        try:
            LoginDialog(self)
        except Exception as e:
            messagebox.showerror("登录", "打开登录窗口失败: %s" % e)

    def refresh_login_state(self):
        cookies = load_cookies()
        if not cookies:
            self.lbl_login.configure(text="未登录（1080P+ / 大会员不可用）", text_color="gray")
            self.btn_login.configure(text="登录 B站", state="normal")
            self.btn_logout.configure(state="disabled")
            return
        self.lbl_login.configure(text="已登录：读取中...", text_color="#6cb6ff")
        self.btn_login.configure(text="切换账号", state="normal")
        self.btn_logout.configure(state="normal")
        threading.Thread(target=self._fetch_login_info, args=(cookies,),
                         daemon=True).start()

    def _fetch_login_info(self, cookies):
        info = bili_nav(cookies)

        def apply():
            if info:
                vip = "（大会员）" if info.get("vip") else ""
                self.lbl_login.configure(
                    text="已登录：%s%s" % (info.get("uname", ""), vip),
                    text_color="#7FE08A")
            else:
                self.lbl_login.configure(
                    text="已登录（Cookie 可能已失效，点登录重新登录）",
                    text_color="#f0ad4e")
                self.log("[!] 读取账号信息失败：Cookie 可能已失效，请重新登录")

        self.safe_ui(apply)

    def logout(self):
        clear_cookies()
        self.refresh_login_state()
        self.log("[*] 已退出 B站 登录")

    # ================= 线程安全核心 =================
    def _drain_queues(self):
        while not self.ui_queue.empty():
            fn = self.ui_queue.get_nowait()
            try:
                fn()
            except Exception as e:
                self.log(f"[❌] UI 回调异常: {e}")

        while not self.log_queue.empty():
            msg = self.log_queue.get_nowait()
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
            if int(self.log_box.index('end-1c').split('.')[0]) > 2000:
                self.log_box.delete("1.0", "500.0")

        self.after(100, self._drain_queues)

    def safe_ui(self, fn):
        self.ui_queue.put(fn)

    def log(self, message):
        self.log_queue.put(message)

    def set_progress(self, percent):
        """进度百分比（0~100），1% 一档，避免刷爆 UI 队列"""
        try:
            pct = int(max(0.0, min(100.0, float(percent))))
        except (TypeError, ValueError):
            return
        if pct == self._last_pct:
            return
        self._last_pct = pct
        self.safe_ui(lambda: self.progress_bar.set(pct / 100.0))

    def reset_progress(self):
        self._last_pct = -1
        self.safe_ui(lambda: self.progress_bar.set(0))

    def show_notification(self, title, msg):
        self.log(f"[🔔] {title}: {msg}")
        if not HAS_WINOTIFY:
            return
        try:
            toast = Notification(app_id=APP_ID, title=title, msg=msg, duration="short")
            toast.set_audio(audio.Default, loop=False)
            toast.show()
        except Exception:
            pass

    # ================= 通用：跑 ffmpeg 并回传进度 =================
    def _run_ffmpeg(self, cmd):
        """跑 ffmpeg，按 stderr 里的 Duration/time= 推进度，返回 (returncode, 尾部输出)"""
        tail = []
        duration = None
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="ignore",
            startupinfo=_get_startupinfo(),
            bufsize=1,
        )
        self._proc = proc
        try:
            for line in proc.stderr:
                tail.append(line.rstrip())
                if len(tail) > 60:
                    del tail[0]
                if duration is None:
                    m = _DURATION_RE.search(line)
                    if m:
                        duration = _hms_to_seconds(*m.groups())
                m2 = _TIME_RE.search(line)
                if m2 and duration:
                    cur = _hms_to_seconds(*m2.groups())
                    self.set_progress(min(99.0, cur / duration * 100.0))
            proc.wait()
        finally:
            self._proc = None
        if proc.returncode == 0:
            self.set_progress(100)
        return proc.returncode, "\n".join(tail[-12:])

    # ================= UI 交互 =================
    def change_background(self):
        img_path = filedialog.askopenfilename(title="选择背景图片", filetypes=[("Image files", "*.jpg *.jpeg *.png")])
        if img_path:
            try:
                img = Image.open(img_path)
                self.bg_label.configure(image=None)
                self.bg_image_ref = ctk.CTkImage(light_image=img, dark_image=img, size=(680, 740))
                self.bg_label.configure(image=self.bg_image_ref)
                self.log("[✅] 背景图片已更换！")
            except Exception as e:
                self.log(f"[❌] 更换背景失败: {e}")

    def reset_background(self):
        self.bg_label.configure(image=None)
        self.bg_image_ref = None
        self.log("[✅] 背景已还原为默认纯色。")

    def toggle_custom_name(self):
        if self.use_custom_name.get():
            self.entry_name.configure(state="normal", text_color=("black", "white"))
            self.entry_name.focus()
        else:
            self.entry_name.configure(state="disabled", text_color=("gray70", "gray50"))
            self.get_video_title_and_set()

    def get_video_title_and_set(self):
        folder = self.folder_path.get()
        if not folder:
            return
        for info_file in ['.videoInfo', 'videoInfo.json']:
            info_path = os.path.join(folder, info_file)
            if os.path.exists(info_path):
                try:
                    with open(info_path, 'r', encoding='utf-8') as f:
                        content = f.read()
                    try:
                        data = json.loads(content)
                        title = data.get("title", "")
                    except json.JSONDecodeError:
                        if content.startswith('000000000'):
                            content = content[9:]
                        match = re.search(r'"title"\s*:\s*"([^"]+)"', content)
                        title = match.group(1) if match else ""

                    if title:
                        self.output_name.set(sanitize_filename(title))
                        return
                except Exception:
                    pass
        self.output_name.set("合并完成")

    def select_folder(self):
        folder = filedialog.askdirectory(title="请选择B站缓存文件夹")
        if folder:
            self.folder_path.set(folder)
            self.log(f"[*] 已选择目录:\n{folder}\n")
            self.get_video_title_and_set()
            if self.use_custom_name.get():
                self.output_name.set("")

    def select_download_dir(self):
        folder = filedialog.askdirectory(title="请选择视频保存位置")
        if folder:
            self.download_dir.set(folder)
            self._save_settings()
            self.log(f"[*] 下载路径已修改为:\n{folder}\n")

    def open_output_dir(self):
        target = self._last_output_dir or self.download_dir.get().strip() or self.folder_path.get()
        if not target or not os.path.isdir(target):
            messagebox.showinfo("提示", "还没有可打开的输出目录。")
            return
        try:
            os.startfile(target)
        except Exception as e:
            messagebox.showwarning("提示", f"打开目录失败: {e}")

    # ================= 在线下载逻辑 =================
    def start_download_thread(self):
        url = normalize_url(self.entry_url.get())
        if not url:
            return messagebox.showwarning("提示", "请先粘贴链接！")
        if self._busy:
            return messagebox.showwarning("提示", "还有任务在进行中，请稍候。")

        out_dir = self.download_dir.get().strip()
        merge_av = bool(self.dl_merge.get())
        quality_label = self.quality.get()
        audio_format = self.audio_format.get()

        self._busy = True
        self.btn_download.configure(state="disabled", text="⏳ 下载中...")
        self.log("\n--- 开始在线下载 ---")
        threading.Thread(target=self.run_download,
                         args=(url, out_dir, merge_av, quality_label, audio_format),
                         daemon=True).start()

    def run_download(self, url, download_dir, merge_av, quality_label="自动（最高画质）",
                     audio_format="MP3（有损）"):
        cookie_file = None
        try:
            ytdlp_path = find_ytdlp()
            ffmpeg_path = resource_path(os.path.join("bin", "ffmpeg.exe"))

            if not os.path.exists(ytdlp_path):
                self.log(f"[❌] 找不到 yt-dlp.exe！\n路径: {ytdlp_path}")
                return

            if not os.path.exists(ffmpeg_path):
                self.log(f"[❌] 找不到内置 FFmpeg！\n路径: {ffmpeg_path}")
                return

            if not os.path.exists(download_dir):
                os.makedirs(download_dir)

            self.log(f"[*] 正在解析: {url}")
            self.reset_progress()

            cookies = load_cookies()
            if cookies:
                try:
                    cookie_file = os.path.join(tempfile.gettempdir(),
                                               "bili_merge_cookies_%d.txt" % os.getpid())
                    with open(cookie_file, "w", encoding="utf-8", newline="\n") as f:
                        f.write(cookies_to_netscape(cookies))
                    self.log("[*] 已使用 B站 登录 Cookie（更高清晰度 / 大会员内容可用）")
                except OSError as e:
                    self.log("[!] 写临时 Cookie 文件失败: %s" % e)
                    cookie_file = None
            elif merge_av and quality_label != QUALITY_LABELS[0]:
                self.log("[!] 未登录：1080P 及以上清晰度通常需要登录，会自动回退到可用画质")

            if merge_av:
                self.log("[*] 模式：下载「%s」并合并为 MP4" % quality_label)
            elif "FLAC" in audio_format:
                self.log("[*] 模式：仅音频 · 优先 Hi-Res FLAC（无损，不转码）")
            else:
                self.log("[*] 模式：下载最高音质音频并转换为 MP3")

            cmd = build_download_cmd(ytdlp_path, ffmpeg_path, url, download_dir,
                                     merge_av, quality_label, cookie_file, audio_format)

            attempts = 3
            success = False
            for attempt in range(1, attempts + 1):
                if attempt > 1:
                    self.log("[*] 第 %d/%d 次重试（已下载的部分会自动续传）..." % (attempt, attempts))

                child_env = dict(os.environ)
                child_env["PYTHONIOENCODING"] = "utf-8"
                child_env["PYTHONUTF8"] = "1"
                process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    startupinfo=_get_startupinfo(),
                    bufsize=1,
                    env=child_env,
                )
                self._proc = process
                last_logged = -100
                tail = []

                for line in process.stdout:
                    m = _YTDLP_PCT_RE.search(line)
                    if m:
                        pct = float(m.group(1))
                        if pct < last_logged - 1:
                            # 切到下一个流（视频下完开始下音频）时进度会回到 0
                            last_logged = -100
                        self.set_progress(pct)
                        if pct - last_logged >= 10:
                            last_logged = pct
                            self.log(f"[*] 下载进度 {pct:.1f}%")
                    elif "[ExtractAudio]" in line:
                        self.log("[*] yt-dlp 正在调用 ffmpeg 转换 MP3...")
                    elif "[Merger]" in line:
                        self.log("[*] yt-dlp 正在合并音视频流...")
                    elif "[download] Destination:" in line:
                        last_logged = -100
                    elif "[error]" in line.lower() or "ERROR:" in line:
                        s2 = line.strip()
                        self.log(f"[!] {s2[:160]}")
                        tail.append(s2)
                        if len(tail) > 8:
                            tail = tail[-8:]
                    else:
                        s2 = line.strip()
                        if s2:
                            tail.append(s2)
                            if len(tail) > 8:
                                tail = tail[-8:]

                process.wait()
                self._proc = None

                if process.returncode == 0:
                    success = True
                    break

                self.log("[!] yt-dlp 退出码 %d" % process.returncode)
                for ln in tail[-5:]:
                    self.log("    %s" % ln[:200])

                if (not merge_av and "FLAC" in (audio_format or "")
                        and "requested format is not available" in " ".join(tail).lower()):
                    self.log("[!] 这个视频没有 Hi-Res FLAC 流，改为保存最高码率原始音频（不转码）...")
                    audio_format = "原样（不转码）"
                    cmd = build_download_cmd(ytdlp_path, ffmpeg_path, url, download_dir,
                                             merge_av, quality_label, cookie_file, audio_format)
                    continue
                if attempt < attempts:
                    time.sleep(2)

            if success:
                self.set_progress(100)
                self.log("[🎉] 下载成功！")
                self._last_output_dir = download_dir
                self.show_notification("下载完成", "文件已成功下载到指定文件夹！")
            else:
                self.log("[❌] 下载失败（已尝试 %d 次）。" % attempts)
                self.log("    已下载的 .part 文件保留着，重新点「在线下载」同一链接会自动续传；"
                         "也可能是网络抖动或磁盘空间不够。")
        except Exception as e:
            self.log(f"[❌] 下载异常: {e}")
        finally:
            if cookie_file:
                try:
                    os.remove(cookie_file)
                except OSError:
                    pass
            self._busy = False
            self.safe_ui(self.reset_download_btn)
            self.safe_ui(lambda: self.progress_bar.set(0))

    def reset_download_btn(self):
        self.btn_download.configure(state="normal", text="📥 在线下载")

    # ================= 本地合并逻辑 =================
    def clean_bilibili_m4s(self, input_path, output_path):
        """去掉 B站缓存文件开头 9 字节的 '000000000'（有就剥，没有就原样复制）"""
        try:
            with open(input_path, 'rb') as f_in:
                header = f_in.read(9)
                with open(output_path, 'wb') as f_out:
                    if header != b'000000000':
                        f_out.write(header)
                    shutil.copyfileobj(f_in, f_out, 1024 * 1024)
            return True
        except Exception as e:
            self.log(f"[❌] 净化失败: {e}")
            return False

    def _make_temp_dir(self, base_dir):
        """在缓存目录下建临时子目录，避免临时文件混进 .m4s 列表"""
        try:
            path = os.path.join(base_dir, ".bili_merge_tmp")
            shutil.rmtree(path, ignore_errors=True)
            os.makedirs(path, exist_ok=True)
            return path
        except Exception:
            return tempfile.mkdtemp(prefix="bili_merge_")

    def _prepare_danmaku(self, folder, tmp_dir):
        """找 CID → 下载弹幕 XML → 转 ASS，成功返回 ass 路径，失败返回 None"""
        dm_factory_path = resource_path(os.path.join("bin", "DanmakuFactory.exe"))
        temp_xml = os.path.join(tmp_dir, "danmaku.xml")
        temp_ass = os.path.join(tmp_dir, "danmaku.ass")

        cid = None
        entry_path = os.path.join(folder, ".entry.json")
        if os.path.exists(entry_path):
            try:
                with open(entry_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                cid = data.get("cid") or data.get("page_data", {}).get("cid")
            except Exception:
                pass

        if not cid:
            for info_file in ['.videoInfo', 'videoInfo.json']:
                info_path = os.path.join(folder, info_file)
                if not os.path.exists(info_path):
                    continue
                try:
                    with open(info_path, 'r', encoding='utf-8') as f:
                        content = f.read()
                except Exception:
                    continue
                try:
                    data = json.loads(content)
                    cid = data.get("cid")
                except json.JSONDecodeError:
                    if content.startswith('000000000'):
                        content = content[9:]
                    match = re.search(r'"cid"\s*:\s*(\d+)', content)
                    if match:
                        cid = match.group(1)
                except Exception:
                    pass
                if cid:
                    break

        if not cid:
            self.log("[⚠️] 未找到CID，退化为普通合并。")
            return None

        if not os.path.exists(dm_factory_path):
            self.log("[⚠️] bin 目录下缺少 DanmakuFactory.exe，退化为普通合并。")
            return None

        headers = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://www.bilibili.com/'}
        try:
            last_err = None
            for _ in range(2):
                try:
                    response = requests.get(f"https://comment.bilibili.com/{cid}.xml",
                                            headers=headers, timeout=15)
                    last_err = None
                    break
                except Exception as e:
                    last_err = e
            if last_err:
                raise last_err

            if response.status_code != 200 or not response.content.startswith(b'<?xml'):
                self.log("[⚠️] B站返回错误数据，退化为普通合并。")
                return None

            with open(temp_xml, 'wb') as f:
                f.write(response.content)
            self.log("[✅] 弹幕XML下载成功！")

            dm_cmd = [dm_factory_path, "-i", temp_xml, "-o", temp_ass]
            dm_result = subprocess.run(dm_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       text=True, encoding="utf-8", errors="ignore",
                                       startupinfo=_get_startupinfo())
            if dm_result.returncode == 0 and os.path.exists(temp_ass):
                self.log("[✅] ASS字幕生成成功！")
                return temp_ass

            self.log("[⚠️] 弹幕转换失败，退化为普通合并。")
            return None
        except Exception as e:
            self.log(f"[❌] 联网失败: {e}")
            return None

    def start_merge_thread(self):
        folder = self.folder_path.get()
        if not folder:
            return messagebox.showwarning("提示", "请先选择文件夹！")
        if self._busy:
            return messagebox.showwarning("提示", "还有任务在进行中，请稍候。")

        out_name = sanitize_filename(self.output_name.get())
        if not out_name:
            out_name = "合并完成"
            self.output_name.set(out_name)

        # 所有 Tk 变量都在主线程读好再传进线程，工作线程不碰控件和变量
        to_download = bool(self.output_to_download.get())
        opts = {
            "danmaku": bool(self.include_danmaku.get()),
            "audio_only": bool(self.extract_audio.get()),
            "to_download": to_download,
            "out_dir": self.download_dir.get().strip() if to_download else "",
        }

        self._busy = True
        self.btn_start.configure(state="disabled", text="⏳ 处理中...")
        self.log("\n--- 开始本地处理 ---")
        threading.Thread(target=self.run_merge, args=(folder, out_name, opts), daemon=True).start()

    def run_merge(self, folder, out_name, opts):
        tmp_dir = None
        try:
            ffmpeg_path = resource_path(os.path.join("bin", "ffmpeg.exe"))
            if not os.path.exists(ffmpeg_path):
                self.log(f"[❌] 找不到内置 FFmpeg！\n路径: {ffmpeg_path}")
                return

            video_file, audio_file, how = pick_streams(folder)
            self.log(f"[*] 识别方式：{how}")
            self.log(f"[*] 视频流 -> {video_file}")
            self.log(f"[*] 音频流 -> {audio_file}")

            video_path = os.path.join(folder, video_file)
            audio_path = os.path.join(folder, audio_file)

            out_dir = folder
            if opts.get("to_download"):
                candidate = (opts.get("out_dir") or "").strip()
                if candidate:
                    try:
                        os.makedirs(candidate, exist_ok=True)
                        out_dir = candidate
                    except Exception as e:
                        self.log(f"[⚠️] 下载路径不可用（{e}），输出到缓存目录。")

            tmp_dir = self._make_temp_dir(folder)
            temp_video = os.path.join(tmp_dir, "video.m4s")
            temp_audio = os.path.join(tmp_dir, "audio.m4s")

            self.reset_progress()

            if not opts.get("audio_only"):
                self.log("[*] 正在净化视频流...")
                if not self.clean_bilibili_m4s(video_path, temp_video):
                    return

            self.log("[*] 正在净化音频流...")
            if not self.clean_bilibili_m4s(audio_path, temp_audio):
                return

            if opts.get("audio_only"):
                self.log("[*] 已勾选仅提取音频，正在转换为 MP3...")
                output_file = unique_path(os.path.join(out_dir, f"{out_name}.mp3"))
                cmd = build_audio_cmd(ffmpeg_path, temp_audio, output_file)
                rc, tail = self._run_ffmpeg(cmd)
                if rc == 0:
                    self._last_output_dir = out_dir
                    self.log(f"[🎉] 提取成功！\n保存在: {output_file}")
                    self.show_notification("提取完成", f"音频已保存为: {os.path.basename(output_file)}")
                else:
                    self.log(f"[❌] 提取失败: {tail}")
                return

            subtitle = None
            ext = ".mkv" if opts.get("danmaku") else ".mp4"
            if opts.get("danmaku"):
                self.log("[*] 获取在线弹幕...")
                subtitle = self._prepare_danmaku(folder, tmp_dir)
                if subtitle is None:
                    ext = ".mp4"

            output_file = unique_path(os.path.join(out_dir, f"{out_name}{ext}"))
            cmd = build_merge_cmd(ffmpeg_path, temp_video, temp_audio, output_file, subtitle)

            self.log(f"[*] 正在调用 FFmpeg 合并为 {ext}...")
            rc, tail = self._run_ffmpeg(cmd)

            if rc != 0 and subtitle is not None:
                self.log("[⚠️] 带弹幕的 MKV 封装失败，改用无弹幕 MP4 重试...")
                try:
                    if os.path.exists(output_file):
                        os.remove(output_file)
                except Exception:
                    pass
                ext = ".mp4"
                output_file = unique_path(os.path.join(out_dir, f"{out_name}{ext}"))
                cmd = build_merge_cmd(ffmpeg_path, temp_video, temp_audio, output_file)
                rc, tail = self._run_ffmpeg(cmd)

            if rc == 0:
                self._last_output_dir = out_dir
                self.log(f"[🎉] 合并成功！\n保存在: {output_file}")
                self.show_notification("合并完成", f"视频已保存为: {os.path.basename(output_file)}")
            else:
                self.log(f"[❌] 合并失败: {tail}")
        except ValueError as e:
            self.log(f"[❌] {e}")
        except Exception as e:
            self.log(f"[❌] 处理异常: {e}")
        finally:
            if tmp_dir:
                shutil.rmtree(tmp_dir, ignore_errors=True)
            self._busy = False
            self.log("--- 执行结束 ---")
            self.safe_ui(self.reset_btn)
            self.safe_ui(lambda: self.progress_bar.set(0))

    def reset_btn(self):
        self.btn_start.configure(state="normal", text="🚀 开始执行")

    # ================= 关闭窗口 =================
    def _on_close(self):
        if self._busy:
            if not messagebox.askyesno("确认退出", "还有任务正在进行，退出会中断下载/合并。\n确定要退出吗？"):
                return
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
        self._save_settings()
        self.destroy()


if __name__ == "__main__":
    app = BiliMergeApp()
    app.mainloop()
