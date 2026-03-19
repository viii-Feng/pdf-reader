# PDF Reader TTS

一个桌面 PDF 朗读器：读取 PDF 文本并朗读，支持本地语音与在线语音、调速、目标时长自动配速、定时暂停、剩余时间显示等功能。

## 功能亮点
- PDF 文本提取与展示（页面标题仅显示不朗读）
- 本地语音（pyttsx3）+ 在线语音（Edge TTS）
- 朗读速度调节，滑动实时更新
- 目标时长自动配速（可设置中英文基准语速）
- 定时暂停（相当于 Pause，不会 Stop）
- 剩余时间显示（优先显示暂停倒计时）
- 语音切换、设置持久化（QSettings）

## 运行环境
- Windows 10/11
- Python 3.10+（建议 3.11）

## 快速开始（开发运行）
在项目根目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
# 可选：Edge 在线语音
pip install edge-tts

# 运行
.\run.ps1
```

## 在线语音说明
- 选择 `Engine = Edge (Online)` 需要联网。
- Edge 语音由 `edge-tts` 提供，若未安装会提示。
- 在线语音比本地语音更自然，但受网络影响会有轻微缓冲。

## 打包（Windows）
使用 PyInstaller 生成可分发应用：

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller app\main.py --noconsole --name "PDF Reader TTS" --add-data "app\assets\app_icon.png;app\assets"
```

生成目录：
```
D:\ff\Documents\pdf-reader\dist\PDF Reader TTS\PDF Reader TTS.exe
```

分发时把整个 `PDF Reader TTS` 文件夹打包（zip），解压后双击 exe 运行。

## 目录结构
```
app/
  main.py
  assets/
  services/
  state/
  ui/
  utils/
```

## 常见问题
- 控制台出现 `Estimating duration from bitrate`：这是 FFmpeg 对 mp3 时长的提示，不影响播放。
- 在线语音偶发卡顿：网络波动或生成速度导致，已做预取缓存优化。

## License
未指定（如需开源协议可补充）。