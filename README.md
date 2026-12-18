# B站缓存合并工具（BiliMergeTool）

把 B站 客户端 / App 缓存里的 `.m4s` 音视频流合成普通 MP4（或带弹幕的 MKV），顺带支持在线下载、仅提取音频。

纯 Python + CustomTkinter 写的单窗口小工具，打包成一个 exe，双击即用，不需要装 Python。

[![release](https://img.shields.io/github/v/release/NAXD-naxd/BiliMergeTool?sort=semver&label=release)](https://github.com/NAXD-naxd/BiliMergeTool/releases)
[![tests](https://github.com/NAXD-naxd/BiliMergeTool/actions/workflows/ci.yml/badge.svg)](https://github.com/NAXD-naxd/BiliMergeTool/actions/workflows/ci.yml)
[![license](https://img.shields.io/github/license/NAXD-naxd/BiliMergeTool)](LICENSE)
[![python](https://img.shields.io/badge/python-3.10%2B-blue)](BiliMergeTool.py)
[![platform](https://img.shields.io/badge/platform-Windows-lightgrey)](#)

![界面截图](docs/screenshot.png)

## 功能

- **本地缓存合并**：选一个包含 `.m4s` 的文件夹，自动识别音视频流并合并为 MP4
- **弹幕封装**：读 `.entry.json` / `.videoInfo` 拿到 CID → 拉在线弹幕 → 转 ASS → 封装成 MKV
- **仅提取音频**：直接把音轨转成 MP3
- **在线下载**：贴 B站链接 / `BV` 号 / `av` 号，调 yt-dlp 下载（可只下音频）
- **清晰度选择**：自动（最高）/ 8K / 4K / 1080P 60帧 / 1080P 高码率 / 1080P / 720P / 480P / 360P
- **B站扫码登录**：用 B站 App 扫码获取 Cookie，解锁 1080P 及以上和大会员内容；Cookie 用 Windows DPAPI 加密保存，可退出登录
- **进度条**：解析 ffmpeg 的 `time=` 和 yt-dlp 的百分比
- 同名输出自动加 `(1)`，不再静默覆盖
- 设置持久化（下载路径、勾选状态）、完成后 Windows 通知、可换背景图
- 关窗保护：任务进行中退出会确认，并结束 ffmpeg / yt-dlp 子进程

## 快速开始

### 方式一：直接用打包好的 exe

到 [Releases](https://github.com/NAXD-naxd/BiliMergeTool/releases) 下载 `BiliMergeTool-v3.2.0.exe`（约 80 MB，已内置 ffmpeg / yt-dlp / DanmakuFactory），双击运行——窗口标题是「B站缓存合并工具」。

> 未做代码签名，首次运行 Windows SmartScreen 可能提示一次；PyInstaller + yt-dlp 的组合也偶尔被杀软误报，加信任即可。

### 方式二：从源码运行

```powershell
python -m pip install customtkinter pillow requests winotify qrcode
# 然后把三个外部程序放到 Bin\ 目录，见 Bin\README.md
python BiliMergeTool.py
```

需要 Python 3.10+。

## 使用说明

### 本地合并

1. 选择缓存目录——要一路选到**直接包含 `.m4s` 文件的那层**（通常是 `...\download\<id>\<cid>\`）
2. 输出文件名会自动从 `.videoInfo` 里读标题，也可以勾「自定义名称」
3. 点「开始执行」

音视频流怎么识别：

| 优先级 | 依据 | 说明 |
|---|---|---|
| 1 | 文件名里的流 ID | `xxx-1-30080.m4s` → 视频，`xxx-1-30280.m4s` → 音频 |
| 2 | 文件名关键字 | `video.m4s` / `audio.m4s` |
| 3 | 文件体积 | 视频通常远大于音频 |

识别方式会写进日志，出问题先看那一行。

### 弹幕

勾选「合并弹幕(MKV)」后，需要缓存目录里的 `.entry.json` 或 `.videoInfo` 能提供 CID。拿不到 CID、B站返回异常、ASS 转换失败，都会自动降级成普通 MP4，不会中断任务。

### 在线下载

贴链接 / `BV1xx411c7mD` / `av170001` 都行，回车或点「在线下载」。下载位置就是上面那条路径框。

### 电影 / 番剧

B站 电影、番剧的页面地址形如 `https://www.bilibili.com/bangumi/play/epXXXXXXXX`，
把**整条链接**粘进来就行，需要你的账号有观看权限（大会员 / 已购买）。
电影画面常是宽银幕（比如 3840×1608、1920×804），分辨率高度不是 1080/720 那种整数：
清晰度选择先用 B站流 ID 精确匹配，匹配不到再按「高度上限」回退，所以选 1080P 拿到的是 1080P 那一档，
不会直接跳到最高画质（yt-dlp 的 BiliBiliBangumi 解析器，实测可用）。

### 登录与清晰度

1080P 及以上、4K / 8K / HDR 和大会员内容需要登录**你自己的** B站 账号：

登录弹窗里有两种方式：

1. **扫码登录**：用 B站 App 扫一扫二维码并在手机上确认
2. **浏览器登录（密码 / 短信验证码）**：点「🌐 浏览器登录（密码 / 短信验证码）」，
   会弹出一个临时 Edge 窗口到 B站 官方登录页；你用密码或短信验证码登录（包括极验人机验证），
   程序从浏览器读回 Cookie 后自动关窗，临时浏览器配置用完即删。**密码不经过本程序。**

登录成功后主界面显示昵称（大会员会标出来），下载时自动带上 Cookie。
- 「清晰度」下拉可选：自动（最高）/ 8K / 4K / 1080P 60帧 / 1080P 高码率 / 1080P / 720P / 480P / 360P
  - 所选清晰度不可用时会自动回退到最高可用画质
- 点「退出」删除本机保存的 Cookie

> 为什么密码/短信要绕道浏览器？B站 网页端密码登录与短信登录都强制极验人机验证，
> 纯 HTTP 调用走不通，所以只能让真实浏览器页面完成验证，程序只负责读回登录态。

**注意**：程序只读取它自己弹出的那个 Edge 临时窗口的登录态。你在平时用的浏览器里登录，
工具是看不到的（读不到那个浏览器配置的 Cookie）。这种情况可以：

- 重新点「🌐 浏览器登录」，在**新弹出的 Edge 窗口**里登录；或
- 在弹窗底部「导入 Cookie」里粘贴 Cookie 字符串（`F12 → Application → Cookies → bilibili.com`
  或从 Network 请求头里的 `Cookie:` 复制整段）

如果浏览器登录后弹窗状态一直停在「等待扫码...」：那是扫码轮询还在刷状态；看弹窗里有没有
变成「请在刚刚弹出的 Edge 窗口里登录」，以及主界面日志里有没有「已启动临时 Edge」。
没点那个按钮、或在别的浏览器里登录，是不会有反应的。

扫码走 B站 官方接口，**密码不经过本程序**；Cookie 存在
`%LOCALAPPDATA%\BiliMergeTool\cookies.dat`，用 Windows DPAPI 按当前用户加密。
下载时会生成一份临时 Cookie 文件交给 yt-dlp，任务结束即删除。

请只下载你**有权观看**的内容（例如自己的大会员订阅），遵守平台条款与版权法。

### 无损音频（Hi-Res FLAC）

B站部分音乐/影视提供 Hi-Res 无损音轨（stream `30251`，FLAC、96kHz 起、约 2.7 Mbps）。

1. 取消勾选「下载后自动合并为MP4」
2. 把「仅音频格式」选成 **FLAC（无损，不转码）**
3. 程序用 `-f "ba[acodec=flac]"` + `--audio-format flac`：若源本身是 FLAC，yt-dlp 直接复制成 `.flac`，不重编码
4. 视频没有 Hi-Res 流时会自动回退：保存最高码率原始音频（AAC `.m4a`，不转码），日志里会提示

仍选「MP3（有损）」时是 libmp3lame 编码，Hi-Res 会被再压一次，别用它追求无损。
也要注意：合并成 MP4 时（默认模式）音频默认会用 `ba`——有 Hi-Res 时会自动带 FLAC 进 MP4。

### 输出位置

默认写在所选缓存目录里；勾选「输出到下载路径」则写到上面设置的下载文件夹。

## 常见问题

**选到哪一层目录？**
选**直接放 `.m4s` 文件**的那一层。选上一层会提示「未找到任何 .m4s 文件」。

**合并出来的视频没声音 / 画面不对？**
看日志里的 `识别方式`：显示「文件体积」说明没识别出流 ID，两者体积接近时就可能挑错。换一个带流 ID 的缓存目录即可。

**为什么勾了弹幕，输出还是 mp4？**
拿不到 CID，或 B站弹幕接口返回异常，程序会降级成普通 MP4（日志里有 `⚠️` 提示）。

**提示找不到 FFmpeg / yt-dlp？**
源码运行时它们在 `Bin\`（相对当前目录）；打包后的 exe 用内置的。`yt-dlp` 支持外部覆盖：把新版 `yt-dlp.exe` 放到 exe 同目录，程序会优先用它，B站改接口时不用重新打包。

**杀软报毒 / SmartScreen 拦截？**
PyInstaller 单文件 + 网络下载类程序的老问题，没有签名必然出现，加信任即可。也可以直接跑源码。

## 构建

```powershell
python -m pip install pyinstaller customtkinter pillow requests winotify qrcode
python -m PyInstaller "B站缓存合并工具.spec" --noconfirm --clean
```

或者一键：`powershell -ExecutionPolicy Bypass -File build.ps1`

产物：`dist\B站缓存合并工具.exe`。

`Bin\` 目录不随仓库提供（体积大，且各有各的许可证），按 [Bin/README.md](Bin/README.md) 自行下载放置。

## 测试

测试会真的调用 ffmpeg，需要 `Bin\ffmpeg.exe` 就位：

```powershell
python tests\test_core.py      # 流识别 / 工具函数 / 真实 ffmpeg 合并（需要 ffprobe.exe）
python tests\test_ui_flow.py   # 真建 GUI（隐藏窗口）跑完整流程：合并、提音频、弹幕降级、重名、输出路径
```

也可以用环境变量指定 ffmpeg 位置，避免往 `Bin\` 里放东西：

```powershell
$env:BILI_FFMPEG  = "C:\ffmpeg\bin\ffmpeg.exe"
$env:BILI_FFPROBE = "C:\ffmpeg\bin\ffprobe.exe"
```

`test_ui_flow.py` 需要一个可用的桌面会话（会建真实窗口，只是隐藏起来）；CI 里只跑 `test_core.py`。

## 项目结构

```
BiliMergeTool.py           主程序（单文件，约 900 行）
B站缓存合并工具.spec        PyInstaller 配置
version_info.txt           exe 版本信息资源
favicon.ico                图标
build.ps1                  一键打包脚本
Bin/                       外部程序放这里（不入库）
docs/screenshot.png        界面截图
tests/                     测试脚本
CHANGELOG.md               版本改动记录
```

## 已知限制

- 音频提取固定走 `libmp3lame -q:a 2`，AAC → MP3 是二次有损；要无损请自行改成 `-c:a copy` 输出 `.m4a`
- AV1 / HEVC 直接封进 MP4，很老的播放器可能放不了
- 只处理 B站 DASH 缓存的 `.m4s`；FLV 缓存、已加密的付费缓存不支持
- 没有数字签名

## 第三方组件

仓库本身**不包含**这些二进制，只在打好的 exe 里内置。

| 组件 | 用途 | 许可证 | 来源 |
|---|---|---|---|
| [FFmpeg](https://ffmpeg.org/) | 音视频合并 / 转码 | GPL（gyan.dev essentials 构建含 x264） | https://www.gyan.dev/ffmpeg/builds/ |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | 在线下载 | Unlicense（公有领域） | https://github.com/yt-dlp/yt-dlp/releases |
| [DanmakuFactory](https://github.com/hihkm/DanmakuFactory) | 弹幕 XML → ASS | GPL-3.0 | https://github.com/hihkm/DanmakuFactory/releases |
| [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) | GUI 控件 | MIT | PyPI |
| [Pillow](https://python-pillow.org/) | 背景图处理 | MIT-CMU | PyPI |
| [requests](https://requests.readthedocs.io/) | 拉取弹幕 XML | Apache-2.0 | PyPI |
| [winotify](https://github.com/versa-syahptr/winotify) | Windows 通知 | MIT | PyPI |
| [qrcode](https://github.com/lincolnloop/python-qrcode) | 登录二维码生成 | BSD | PyPI |

> Releases 里内置了 FFmpeg / DanmakuFactory 的 exe 属于 GPL 组件的再分发：
> 需要一并提供许可证文本和对应源码的获取方式，上面的官方链接即可满足。
> 如果你要自己分发，请保留这一节。

## 免责声明

- 本工具只做**格式转换**：把你自己设备上已经缓存好的文件合成可播放的 MP4，或者下载你有权观看的内容。
- 请勿用于二次分发、商业用途或任何侵犯版权 / 平台条款的场景，后果自负。
- 与哔哩哔哩（Bilibili）官方无关。

## License

代码以 [MIT](LICENSE) 授权。

图标 `favicon.ico` **不在 MIT 范围内**，其版权归原权利人所有；如果你要商用或再分发，请换成自己的图。

---

## English

A small Windows GUI that merges Bilibili's cached DASH streams (`.m4s`) into a playable MP4/MKV, with optional danmaku subtitles, MP3 extraction, online downloads via yt-dlp, quality selection (360P–8K), and Bilibili QR-code login for higher resolutions.

Python + CustomTkinter, packaged as a single exe. Source is MIT-licensed; bundled FFmpeg / yt-dlp / DanmakuFactory keep their own licenses (see [Third-party components](#第三方组件)).
