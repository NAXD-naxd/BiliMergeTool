# B站缓存合并工具

把 B站 客户端 / App 缓存里的 `.m4s` 音视频流合成普通 MP4（或带弹幕的 MKV），顺便支持在线下载、仅提取音频。

纯 Python + CustomTkinter 写的单窗口小工具，打包成一个 exe，双击即用，不需要装 Python。

## 功能

- **本地缓存合并**：选一个包含 `.m4s` 的文件夹，自动识别音视频流并合并为 MP4
- **弹幕封装**：读 `.entry.json` / `.videoInfo` 拿到 CID → 拉在线弹幕 → 转 ASS → 封装成 MKV
- **仅提取音频**：直接把音轨转成 MP3
- **在线下载**：贴 B站链接 / `BV` 号 / `av` 号，调 yt-dlp 下最高画质（可只下音频）
- **进度条**：解析 ffmpeg 的 `time=` 和 yt-dlp 的百分比
- 同名输出自动加 `(1)`，不再静默覆盖
- 设置持久化（下载路径、勾选状态）、完成后 Windows 通知、可换背景图
- 关窗保护：任务进行中退出会确认，并结束 ffmpeg / yt-dlp 子进程

## 快速开始

### 方式一：直接用打包好的 exe

到 [Releases](../../releases) 下载 `B站缓存合并工具.exe`（约 80 MB，已内置 ffmpeg / yt-dlp / DanmakuFactory），双击运行。

> 未做代码签名，首次运行 Windows SmartScreen 可能提示一次；PyInstaller + yt-dlp 的组合也偶尔被杀软误报，加信任即可。

### 方式二：从源码运行

```powershell
python -m pip install customtkinter pillow requests winotify
# 然后把三个外部程序放到 Bin\ 目录，见 Bin\README.md
python BiliMergeTool.py
```

## 使用说明

**本地合并**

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

**弹幕**：勾选「合并弹幕(MKV)」后，需要缓存目录里的 `.entry.json` 或 `.videoInfo` 能提供 CID。拿不到 CID、B站返回异常、ASS 转换失败，都会自动降级成普通 MP4，不会中断任务。

**输出位置**：默认写在所选缓存目录里；勾选「输出到下载路径」则写到上面设置的下载文件夹。

## 构建

```powershell
python -m pip install pyinstaller customtkinter pillow requests winotify
python -m PyInstaller "B站缓存合并工具.spec" --noconfirm --clean
```

产物：`dist\B站缓存合并工具.exe`。

`Bin\` 目录不随仓库提供（体积大，且各有各的许可证），按 `Bin\README.md` 自行下载放置。
`yt-dlp` 支持外部覆盖：把新版 `yt-dlp.exe` 放在 exe 同目录，程序会优先用它——B站改接口时不用重新打包。

## 测试

测试会真的调用 ffmpeg，需要 `Bin\ffmpeg.exe` 就位：

```powershell
python tests\test_core.py      # 流识别 / 工具函数 / 真实 ffmpeg 合并
python tests\test_ui_flow.py   # 真建 GUI（隐藏窗口）跑完整流程：合并、提音频、弹幕降级、重名、输出路径
```

## 项目结构

```
BiliMergeTool.py           主程序（单文件，约 800 行）
B站缓存合并工具.spec         PyInstaller 配置
version_info.txt           exe 版本信息资源
favicon.ico                图标
Bin/                       外部程序放这里（不入库）
tests/                     测试脚本
改动说明.md                 v3.0 → v3.1 的改动清单
```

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

> 如果要在 Releases 里分发**内置了 FFmpeg / DanmakuFactory 的 exe**，请注意这两个是 GPL 组件，
> 需要一并提供许可证文本和对应源码的获取方式（通常就是在 README 里给出上面的官方链接）。

## 免责声明

- 本工具只做**格式转换**：把你自己设备上已经缓存好的文件合成可播放的 MP4，或者下载你有权观看的内容。
- 请勿用于二次分发、商业用途或任何侵犯版权 / 平台条款的场景，后果自负。
- 与 Bilibili 官方无关。

## License

[MIT](LICENSE)
