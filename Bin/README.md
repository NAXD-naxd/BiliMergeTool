# Bin 目录：放三个外部程序

仓库不带这些二进制（加起来 220 MB 左右，且各有许可证）。从源码运行或重新打包前，
按下面下载放到本目录，**文件名要完全一致**：

| 文件名 | 下载地址 | 说明 |
|---|---|---|
| `ffmpeg.exe` | https://www.gyan.dev/ffmpeg/builds/ → 下 `ffmpeg-release-essentials.zip` → 解压取 `bin\ffmpeg.exe` | 合并/转码都用它 |
| `ffprobe.exe` | 同一个压缩包里的 `bin\ffprobe.exe` | **只有跑测试要用**，程序本身不调用，打包也不会打进去 |
| `yt-dlp.exe` | https://github.com/yt-dlp/yt-dlp/releases/latest → `yt-dlp.exe` | 在线下载；更新频繁，B站改接口时换个新版本即可 |
| `DanmakuFactory.exe` | https://github.com/hihkm/DanmakuFactory/releases → `DanmakuFactory.exe` | 弹幕 XML 转 ASS |

放好之后目录结构应该是：

```
Bin/
├── DanmakuFactory.exe
├── ffmpeg.exe
├── ffprobe.exe      # 可选，仅测试用
└── yt-dlp.exe
```

## 说明

- 打包时只会把这 3 个文件收进 exe（`B站缓存合并工具.spec` 里写死的），放别的东西不会被打进去。
- 源码运行时程序按**当前工作目录**找 `bin/ffmpeg.exe`（Windows 路径不区分大小写，所以 `Bin` 也行），
  所以要在项目根目录执行 `python BiliMergeTool.py`。
- 打好的 exe 会优先用**自己同目录**下的 `yt-dlp.exe`（如果存在），方便单独更新下载器。
