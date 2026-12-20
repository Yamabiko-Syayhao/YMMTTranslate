# YumeMita Translate 1.7.1

Windows x64 直播听译工具。默认在电脑上把日语翻译成简体中文。声音识别、翻译和界面分开运行，点击「开始识别」后才加载语音模型。
## 普通用户直接在这里下载即可
下载 [YumeMitaTranslate-1.7.1-Windows-x64.zip](https://github.com//Yamabiko-Syayhao/YMMTTranslate/releases/latest)

## 1.7.1 更新和验证

- 系统音频优先由 Rust 的 WASAPI 后端按默认端点跟随输出，也可从声音来源选具体耳机或扬声器。指定设备的配置值为 `speaker:<端点 ID>`。默认模式连接异常时重新枚举 PyAudioWPatch 回环，不会改录麦克风。已实测默认及指定播放端点，注入 -9996 后验证兼容通道也能收到非零数据。
- 清理列表显式适配深浅主题。主窗口和悬浮字幕上翻时各自出现回底按钮。新旧版本的用户目录互相独立。
- 使用本机 Ollama 与 Qwen2.5 1.5B Instruct Q4 验证模型目录、流式响应及三种源语言到其他目标的 12 个短句方向，另测 6 条带上下文译文。抽检不代表总体准确率，时间、口语和韩语仍有错译。未向付费云端发请求。可用 `tests/multilingual.py --model 本机模型ID --port 11434` 复测本机兼容服务。
- 短应答保留连续两包人声、能量门槛和 0.80 峰值检查。高置信且至少三包人声的日语片段即使初稿为空也可复核。低于 20 包人声时等待 22 个安静包，让停顿约半秒的相邻短词更容易连成一句。

**第一次使用**请看[图文使用教程](使用教程.md)。下面从安装和运行开始，依次说明项目结构、代码调整、测试、模型来源和许可。

## 新电脑能直接用吗？

普通用户下载 **Windows-x64.zip** 即可。下面是使用便携版的建议，只有从源码构建时才需要准备开发工具。

| 项目 | 使用条件和建议 |
| --- | --- |
| 系统 | Windows 10 或 11，64 位 x64 电脑。当前没有 macOS、Linux 或原生 ARM64 版本 |
| 内存 | 日常听译建议整机 8 GB 以上，同时看直播并使用 Whisper Large-v3 时建议 16 GB 以上。电脑卡顿时可选「轻量流式」 |
| 磁盘 | 标准 ZIP 和解压目录合计建议预留 3 GB。下载 Large-v3 还需约 1.65 GiB，建议在当前账户所在盘额外留 2 GB 以上。手动导入会另外保留原件 |
| 运行环境 | 便携版包含 Python 和识别、翻译组件，使用 CPU 推理，无需另装 Python、CUDA 或独立显卡 |
| 网络与密钥 | 内置日译中和随包的 Whisper Small 可离线使用，无需账号或 API 密钥。观看网络直播、在线下载模型或使用云端翻译需联网 |
| 换电脑或分享 | 复制完整便携 ZIP，在新电脑上解压。个人设置和已下载的可选模型不会随标准 ZIP 转移，使用云端服务时请各自填写密钥 |

内存是建议值，未在全新电脑上验证最低配置。文末的 1.7.0 旧版实测可用于估算不同模型的资源开销。

## 第一次打开

1. 直接使用请拿 **YumeMitaTranslate-1.7.1-Windows-x64.zip**。右键点「全部解压缩」，建议预留 3 GB 空间。保留 app、engine、models 三个文件夹。名字里有 source 的包是给想改代码的人用的。
2. 双击 **YumeMitaTranslate.exe**，选「系统声音」「日语」「简体中文」。点「开始识别」，再播放一段日语视频。内置日译中不用下载安装其他东西。首次启动识别会加载模型。
3. 点「悬浮字幕」。一句话没说完时会补字和修订，下一句另起一行。拖中间移动，拉四边或四角改大小，滚轮回看。主窗口保留最近 300 条，字幕框保留 32 条。点「停止识别」后可「导出」已完成的内容。长直播请分段导出。
4. 要换模型或声音来源，先停止。顶部窗口太窄时，三个图标依次是悬浮字幕、外观、翻译设置。上滚回看时可点向下箭头回到最新字幕。

## 怎么选模型和设置

| 你遇到的情况 | 操作 |
| --- | --- |
| 日语听错、字幕跳动 | 右下「识别模型」默认日语增强。Vosk 连续识别，ReazonSpeech 复核稳定的开头。低配机可选轻量流式 |
| 想试 Whisper | 选「Whisper 校正」→ 规格 →「使用此模式」或「下载并使用」。支持进度、暂停续传、校验。标准 ZIP 随附 Small，其他规格按需下载，三份手动导入文件详见下文的型号表 |
| 日语原文对，中文翻错 | 「翻译设置」→「模型市场」选内置日译中或模型接口。选服务商，填自己的密钥，点「获取模型」，搜索、选择、收藏并保存。也能手填模型 ID 或用本机 Ollama |
| 人名、昵称要固定 | 「翻译设置」→「术语表」中添加或批量粘贴「原文=译文」，按分类搜索，按词或按组启停。导入旧配置时保留当前同名词条及开关，点取消可放弃本次编辑 |
| 多人说话 | 「系统 + 麦克风」分两路实时处理。单个直播间轮流说话用「按声音标记」。重叠发言可试「双人分离」，先显示混合草稿，停顿后再尝试拆成 A、B。编号会话内有效，音乐和三人抢话可能分错 |
| 只听一个视频 | 选「浏览器标签页」，开始后在 Chrome 或 Edge 选择直播标签页并勾选共享音频 |
| 换风格或背景 | 「外观」中调主题、字号、字体、颜色、边框、描边、透明程度及双语顺序。主窗口和设置共用一张背景，字幕可另选一张。静态 JPG、PNG、WebP 每张限 5 MB、1600 万像素、长边 12000 像素。拖选框、拉边角或滚轮缩放，再点「使用裁剪」和「应用外观」 |

### 上下文和个人数据

- 每轮会话只保留少量已完成的双语句子，重新开始时重置。接口最多参考近 120 秒内的 3 对短句，本地日译中视情况借用上一对短句。当前草稿会随语音修订，下一句另起一条。片尾过滤可降低静音刷屏，也可能过滤真人说出的相同片尾。
- 使用在线服务时，当前字幕、说话人标签、命中的启用术语和有限前文会发送给所选服务商。获取模型只查目录，实际翻译的草稿和定稿均可能计费。固定人名请用术语表。批量输入每行一条，如 `配信=直播`。同一原文有多条启用记录时，以后添加的为准。关闭分类再重新启用时，各词保留原来的开关。
- 软件不自动保存录音或全文。「清空」清掉屏幕上的记录，磁盘文件和本轮上下文仍在。停止后再开始会重置上下文和声纹编号。导出内容按时间、发言人、原文、译文排列，界面调整顺序不改变导出格式。
- 当前用户数据目录为 `%LOCALAPPDATA%\YumeMitaTranslate-1.7.1`。设置和收藏在 `settings.json`，导入或下载的模型在 `models`，断点在 `cache`，背景副本在 `backgrounds`，默认导出在 `translations`。
- 停止后点「清理数据」，或退出后双击「清理数据.exe」。勾选类别或全选，检查完整路径和容量后再确认。清理设置会一起移除密钥、收藏、术语和外观并退出。只清翻译时限默认目录中的 `听译-*.txt`。不会清理原图、导入原件、另存的文件或旧版数据。删除无法撤销，请先备份。卸载时最后删除本版解压目录。

## 本地部署和运行源码

只用软件不需要下面这些步骤。准备一个独立的可写文件夹，例如 `D:\YumeDev`，把源码压缩包解压进去。打开能看到 build_release.ps1 的那层文件夹，在资源管理器地址栏输入 powershell，按回车。

**首次从 Git 或源码 ZIP 部署，先取模型资源。** 仓库不提交运行库、模型或第三方包。解压同版本 Windows ZIP，把其中 `app/local_mt` 和 `app/speaker_assets` 两个完整目录复制到源码中，与 desktop.py 并排。可选火箭图由本地自备，缺图时显示声波。

**已有 1.7.1 Windows 包，想离线跑源码**　把包内整个 engine 和 models 复制到源码文件夹的上一级，让它们和源码文件夹并排放。执行下面第二条命令就可以启动。需要打包时确保 Small 仍在。

**从头部署**　先装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，也可以把官方 Windows x64 压缩包中的 uv.exe 放在 build_release.ps1 旁边。打包 EXE 要用系统 .NET Framework 4.x 的 64 位 csc.exe。首次运行第一条命令需联网，会准备 Python 3.12.14、依赖、Vosk、ReazonSpeech 和 Whisper Small。翻译及多人模型请先按上方说明从便携版复制。逐行执行，等一条完成再运行下一条。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build_release.ps1 -PrepareOnly
..\engine\python.exe -E -s -B .\desktop.py
```

调试完成，关闭程序，执行下面命令生成 Windows 目录和 ZIP。加 -NoZip 只生成目录。输出在上一级的 release 文件夹。若已存在同名输出，先把旧产物移走，构建不会覆盖它们。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build_release.ps1
```

只下载到一半时可重新运行准备命令。Vosk 支持使用本地缓存，见下文的 Vosk 资源表。更换运行时版本请使用新的父目录。日译中量化文件随便携版提供。只有需要重新转换时才在单独环境准备 PyTorch、Transformers、SentencePiece 和 CTranslate2，执行 `convert_mt.py`。结果输出到 `../models/mt`，先比对译文及[校验表](docs/mt.sha256)，再决定是否替换 `local_mt`。提交 Git 时排除用户配置、密钥、音频、缓存和打包目录。

## 项目目录

```text
工作目录/
├─ source/                   Git 仓库或解压出来的源码目录
│  ├─ README.md、使用教程.md
│  ├─ Launcher.cs、desktop.py、各功能模块和构建脚本
│  ├─ assets/                图标和可选插图
│  ├─ browser_audio/         单标签页采集
│  ├─ local_mt/              本地翻译模型、分词和词表
│  ├─ speaker_assets/        声纹与分离模型
│  ├─ docs/、licenses/       截图、模型校验和许可
│  └─ tests/                 自动化测试与音频回放
├─ engine/                   精简运行环境和 packages.json
├─ models/                   bin、ja、en、zh、reazon、whisper-small
└─ release/                  发布目录和压缩包
   └─ YumeMitaTranslate-1.7.1-Windows-x64/
      ├─ YumeMitaTranslate.exe、清理数据.exe
      ├─ app/、engine/、models/
      └─ docs/、说明文档和 manifest.json
```

## 各模块功能与技术汇总

| 文件或目录 | 负责什么 | 语言、用到的包和上游技术 |
| --- | --- | --- |
| Launcher.cs、desktop.py | 双击启动、清理入口、会话控制、离屏自测 | C#、.NET Framework、Python、PyQt6 |
| ui.py、appearance.py | 主界面、滚动字幕、拖动缩放和文字排版 | Python、Qt Widgets、QPainter、QTextLayout |
| backgrounds.py、assets/ | 检查图片、裁剪、保存副本、界面图标 | Qt Gui、JPEG、WebP、PNG、SVG |
| preferences.py、market.py | 模型服务、接口校验、查询和收藏 | PyQt6、HTTPX、兼容 /models 的接口 |
| glossary.py、term_editor.py | 分类、搜索、批量导入、启用与匹配 | Python、PyQt6 表格 |
| settings.py | 保存设置、保护密钥、按需合并旧版词库 | JSON、ctypes、Windows DPAPI |
| data_dialogs.py、resources.py | 下载进度、续传、导入、校验与清理清单 | Qt、urllib、HTTP Range、SHA-256 |
| capture.py | 系统声音回环、麦克风采集和重采样 | Windows WASAPI、capture-system-or-process-audio（Rust）、PyAudioWPatch、NumPy、soxr |
| browser_audio/ | 单标签页共享、重采样和本机传输 | HTML、JavaScript、AudioWorklet、Qt WebSockets |
| recognition.py、speech_guard.py | 实时听写、分段、抑制静音误报和片尾重复 | Vosk C API、Silero VAD、ONNX Runtime |
| corrector.py、refinement.py | 日语句中复核、稳定前缀、定稿调度 | ReazonSpeech K2 v2、sherpa-onnx、Python 线程 |
| whisper_asr.py | 6 个型号的固定清单和本机语音校正 | OpenAI Whisper、csukuangfj 的 INT8 ONNX、sherpa-onnx |
| speaker_tracker.py、overlap_separator.py | 说话人编号、双人混音分离 | WeSpeaker、kaldi-native-fbank、Conv-TasNet、ONNX Runtime |
| pipeline.py | 音频队列、草稿替换、定稿优先、丢弃过期返回 | Python Queue、Condition、线程 |
| translate.py、local_mt/ | 逐步输出翻译、上下文与术语 | Marian、CTranslate2 C++、SentencePiece、HTTPX、SSE |
| fetch_models.py、fetch_reazon.py | 取得并校验语音资源 | Python 标准库、Vosk、Hugging Face |
| convert_mt.py | 可选的日中模型转换和量化 | PyTorch、Transformers、CTranslate2 |
| build_release.ps1、prepare_engine.py、requirements-portable.txt、build_release.py | 创建运行环境、编译、装配、生成文件清单和 ZIP | PowerShell、uv、Python、csc.exe |
| tests/、pyproject.toml | 端到端回放、窗口、模拟接口和脚本测试、格式规范 | unittest、Qt Test、Node.js、Ruff |

## 配置文件和字段

在资源管理器地址栏输入 `%LOCALAPPDATA%\YumeMitaTranslate-1.7.1`。首次保存设置后，这里会有 `settings.json`。开发测试时可用 `settings.home()` 中指定的环境变量指向新的绝对路径，让测试使用独立的模型、缓存、默认导出和设置目录。

1. 退出主程序和独立清理器，先把 `settings.json` 复制到其他位置备份。不要将含凭据或个人词库的配置提交到 Git。
2. 用支持 UTF-8 的编辑器修改已有字段。JSON 使用双引号、`true` 和 `false`，不允许注释和末尾多余的逗号。保存为 UTF-8 无 BOM。
3. 重启后检查选项是否正确。若无法读取设置，先退出并还原备份，再继续操作，避免新设置覆盖备份前的内容。

下面的片段展示如何让译文在上方、加一圈黑色描边，并保留一条暂时停用的人名。请将相应字段合并进已有配置，整份覆盖会丢失收藏和原有词条。

```json
{
  "language": "ja",
  "source": "system",
  "speakers": "off",
  "asr": "balanced",
  "whisper_variant": "small",
  "engine": "local",
  "translate": true,
  "target": "简体中文",
  "overlay": true,
  "terms": [
    {"source": "配信", "target": "直播", "category": "直播", "enabled": true},
    {"source": "桜", "target": "小樱", "category": "人名", "enabled": false}
  ],
  "disabled_categories": [],
  "appearance": {
    "translation_first": true,
    "source_size": 17,
    "target_size": 23,
    "outline_color": "#000000",
    "outline_width": 1
  }
}
```

| 字段 | 可用值与约束 |
| --- | --- |
| `source` | `system` 系统声音、`mic` 麦克风、`both` 两路、`tab` 标签页 |
| `speakers` | `off` 不区分、`identify` 标记、`separate` 双人分离 |
| `language`、`target` | 源语言用 `ja`、`en`、`zh`。目标填界面原文 `简体中文`、`繁體中文`、`英语`、`日语`、`韩语`。本地翻译仅支持日语译简中 |
| `asr`、`whisper_variant` | 模式为 `balanced`、`fast`、`whisper`。仅在 Whisper 模式使用规格 `tiny`、`base`、`small`、`medium`、`turbo`、`large-v3`。改字段不会自动安装模型 |
| `engine`、`api_base`、`model`、`profiles` | `local` 或 `api`。接口地址、模型 ID、收藏建议从模型市场维护。密钥请在界面填写 |
| `terms`、`disabled_categories` | 完整结构化词库和已停用分类名称列表。运行时的 `glossary` 从两者生成，保存时不保留它 |
| `appearance` | `theme` 取 `dark` 或 `light`。界面字号 `ui_size` 为 12–17，字幕 `source_size`、`target_size` 为 12–64，均以像素计。颜色可用 `#RRGGBB` |
| `appearance` 内的窗口参数 | `opacity` 为 0–100，`border_width` 为 0–6，`outline_width` 为 0–4。悬浮框 `geometry` 为 `[左, 上, 宽, 高]`，清为 `[]` 后重启可恢复初始位置 |

`settings.py` 的 `DEFAULT` 定义首次启动时的默认值和持久化字段。已有配置会优先于默认值。新增顶层字段时同步修改 `DEFAULT`、`load()` 的校验和对应界面读写逻辑。外观子字段在 `appearance.py` 的 `DEFAULTS` 和 `LIMITS` 维护。

当前连接和各收藏的密钥由 Windows DPAPI分别加密，磁盘字段为 `protected`。复制配置到其他账户后可能无法解密，需在界面重新填写。单条解密失败时会清空该条密钥并设置运行时提示 `credential_warning`，其他词条和收藏仍可读取。不要把明文密钥写进源码或 JSON。

## 修改代码时从哪里入手

`Desktop.start()` 校验配置，`Session.run()` 采集声音，`recognition.Lane` 产生草稿和语段，`refinement.Refiner` 控制复核，`pipeline.Subtitles` 调度翻译。Qt 信号将更新交给 `MainWindow.update_line()`。修改前先区分首段原文、首段译文和双语定稿的延迟。每次修改一个参数，使用同一份音频做对照。

### 采集、静音和多人识别

| 代码位置 | 当前参数与效果 | 修改注意 |
| --- | --- | --- |
| `capture.run()` | 每个输入单独重采样和分包。`RATE=16000`、`BLOCK=512`，每包 32 毫秒 | 更换设备后重新开始。只想缩短出字时间时，优先调读取草稿的间隔。采样规格还关联 `recognition.py` 的 `RATE`、`PACKET` 和 Silero 输入形状 |
| `browser_audio/__init__.py` 的 `run_tab()` 及 `capture-worklet.js` | 标签页音频走本机连接，按同一规格送入识别 | 调整分包需核对前端采样和后端允许的帧长度，保留本机地址、来源和会话校验 |
| `speech_guard.py` 的 `SIGNAL_FLOOR`、`has_audio_signal()` | 对归一化音频按 20 毫秒分帧，至少 4 帧标准差达到 0.00025 才算有声音信号 | 增大可压低弱底噪，也可能丢掉耳语。先检查系统音量和设备，再用静音、轻声、带音乐的录音分别验证 |
| `recognition.py` 的 `Voice.__call__()`、`Lane.push()` | 语音活动检测连续两包得分至少 0.48 才启动，`lead` 最多保留 6 包预录，避免吞掉开头。低于 0.32 开始累计安静帧 | 启动阈值越高越容易错过短应答。预录长度会影响句首完整度，别把预录当成强制等待 |
| `speech_guard.py` 的 `_OUTRO`、`_is_outro()`、`SpeechGuard.filter()` | 过滤已知的完整片尾套话及连写重复。相同说话人连续出现归一化后至少 10 字符的相同定稿，间隔小于 12 秒时抑制重复 | 真实说出的同款片尾句也可能被过滤。新增规则时保留整句匹配，用普通致谢、引用片尾词的长句做反例，避免误删整段 |
| `speaker_tracker.py` 的 `MAX_SPEAKERS`、`SpeakerTracker.identify()` | 每路最多维护 8 个会话内编号，相似度达到 0.40 才尝试匹配，两个候选差距小于 0.06 时暂不编号 | 降低匹配门槛可能混淆不同人，升高可能把同一人拆成多个编号。测试时加入短句、笑声和背景音乐 |
| `overlap_separator.py` 的 `OverlapSeparator.separate()`、`_distinct_tracks()` | 对 0.8 至 8.5 秒的单声道片段尝试分离，按能量和相关性排除两路重复或漏音 | 放宽分离判据可能把单人拆成两条，增加翻译开销。保留失败时返回原音轨的路径 |

### 流式识别和定稿

| 位置 | 当前逻辑和修改效果 |
| --- | --- |
| `recognition.Lane.push()`、`refinement.Agreement.accept()` | 累计 4 次语音命中后每 2 包尝试读取草稿，间隔约 64 毫秒。日语增强对比前后两次或两路识别的一致开头，至少 2 字且超过当前长度才推进。降低门槛能早出字，也更容易跳动 |
| `Lane.push()`、`Refiner.offer()` | 语音得分达标后，累计 24 包起每 12 包约 384 毫秒提交一次复核，每路只保留最新候选。改为每 16 包可减轻 CPU 开销，间隔变为 512 毫秒，首次也要满足整除条件 |
| `Lane.push()`、`Lane.__init__()` | 低于 20 包人声时等 22 个安静包。其余情况下，超过 120 包时等待 12 个安静包，否则等 17 个。若轻微停顿就断开，可把 17 增至 20，多等 96 毫秒。连续语音上限分别为双人分离 250 包、句中复核 300 包、其余 450 包 |
| `Refiner.run()`、`whisper_loop()` | 句尾先给出内置结果，空闲的 Whisper 只校正这一句。大模型忙时下一句由内置识别定稿。ReazonSpeech 和 Whisper 最多用 3 和 4 个 CPU 线程。负载高可降低各构造函数的 `num_threads`，扩大队列会增加积压 |
| `whisper_asr.CATALOG`、`WhisperCorrector.__call__()` | 新增规格时同时填写上游提交号、三个文件的大小与 SHA-256。`TAIL_FRAMES=400` 添加推理尾部空白，无需说话人额外等待。调低可能造成短句重复。快语速截断时检查 `max_tokens_per_second=10`，保留 `task="transcribe"` |

### 翻译、模型市场和术语

| 需求 | 修改入口 | 影响与验证 |
| --- | --- | --- |
| 增加接口预设 | `market.py` 的 `PROVIDERS` | 在自定义接口项前增加服务名与基础地址。地址应能拼接 `/models` 和 `/chat/completions`。远程用 HTTPS，本机回环地址可用 HTTP。不要写入密钥 |
| 兼容不同目录返回格式 | `market.service_base()`、`fetch_models()`、`model_list()` | 地址会去掉常见的完整请求后缀。目录读取兼容列表、`data` 或 `models`，优先取 `id`。保持拒绝重定向和响应大小限制。返回列表并不保证每个模型都能聊天 |
| 调整搜索或收藏 | `preferences.TranslationDialog` 的 `_filter_models()`、`_sync_favorite()`、`_toggle_favorite()` | 收藏按服务地址和模型 ID 匹配。保留 `_base_changed()` 清除旧密钥、`_display_models()` 丢弃过期响应的逻辑 |
| 调整导入冲突规则 | `settings.import_profile()`、`TranslationDialog.stage_import()` | 旧表中重复的原文取最后一条，保留现有同源词条。修改时测试已有禁用词、连续导入两次和取消 |
| 改词条格式或匹配数 | `term_editor.TermForm.accept()`、`glossary.make_term()`、`effective_glossary()`、`translate.terms()` | 原文最多 80 字，译文最多 100 字。按原文子串命中，长词优先，最多取 16 条。改长度限制须同步修改校验与匹配逻辑 |
| 减少重复翻译请求 | `pipeline.Subtitles.__init__()` 的 `self.interval` | 同一句草稿的接口请求间隔为 0.70 秒，本地为 0.24 秒。若接口经常限流，可先把接口间隔调到 1.0 秒。定稿优先，间隔不代表端到端延迟 |
| 调整日语片段开始翻译的时机 | `pipeline.Subtitles.submit()` 的 `incomplete` | 增强和 Whisper 日语草稿不足 5 字或以指定数字结尾时先显示原文。Whisper 模式的句尾先出完整的内置译文，再由空闲的大模型复核。把 5 调到 4 可能更早见到译文，也更容易改口。保留定稿不受此限制 |
| 调整提示词与流式解析 | `translate.request_body()`、`chunks()`、`Api.__call__()` | 提示词分别约束当前字幕、历史、术语和未完句。优先请求流式响应。服务只给完整 JSON 时，当前请求会一次返回。测试服务拒绝可选参数、断流和超时 |
| 调整本地译文生成 | `translate.Local.decode()` | `beam_size=1`、`no_repeat_ngram_size=4`，通过 `callback` 逐步显示。调整解码参数前先确认仍支持逐步回调，并测试重复专名、数字和短句 |

`translate.Context.add()` 只存本轮中已有译文的双语定稿，单条原译文合计超过 480 字符便跳过，最多保留 6 条。`Context.before()` 只取当前句之前、120 秒内、合计不超过 480 字符的最近 3 条，预算不含提示词和标签。并发时未完成的上句不会进入历史。若指代混淆可把条数改为 2 对照。提高上限需同时核对保留数、长度、总预算和模型市场说明，历史越长越容易带入过时主题，接口成本也会增加。

`Local.__call__()` 可复用同一说话人、同一原文的近期译文。没有命中术语且满足长度条件时，使用最近一对合计不超过 96 字符的短句作解码前缀。排查重复输出时检查 `Local.decode()` 的前缀截取及 `_repeats()`。接口的历史上限不影响本地模型。

### 窗口、背景与清理

| 代码位置 | 可以调整什么 | 留意什么 |
| --- | --- | --- |
| `ui.py` 的 `MAX_LINES`、`FloatingCaptions.MAX_ROWS` | 主窗口最多 300 条，悬浮字幕最多 32 条。实际可见数量受窗口高度、字号和换行影响 | 增大上限会增加内存与排版工作。保留以句子编号更新的 `MainWindow.update_line()`，避免同一人说下一句时覆盖上一句 |
| `FloatingCaptions._arrange()`、`_edges()`、`configure()` | 调整新句位置、句间距、拖拽热区与跨屏恢复。`GRIP=9` 控制边缘命中宽度，最小窗口为 280 × 90 | 热区过宽会挤占中间拖动区域。改完测试四边、四角、上下滚动和重新启动 |
| `appearance.py` 的 `color_scheme()`、`stylesheet()`、`text_parts()` 与 `ui._Line.prepare()` | 前两者控制主窗口和设置主题，后两处分别负责悬浮字幕与主窗口排版 | 新增顺序或字体样式时同时检查两处。若需要改变导出顺序，另改 `ui._Line.plain()`，它也影响复制记录 |
| `backgrounds.py` 的 `read_image()`、`encode_crop()`、`save_changes()` | `MAX_BYTES`、`MAX_PIXELS`、`MAX_SIDE` 控制输入限制，`SAVED_SIDE=1920` 控制保存副本的长边 | 超大图会增加解码内存。副本只放在数据目录下的 `backgrounds/main.jpg` 和 `backgrounds/caption.jpg`，配置仅保存开关 |
| `resources.py` 的 `whisper_folder()`、`install_whisper()` | 优先使用用户数据目录中的对应型号。Small 未完整安装时可使用便携包内版本。下载与本地导入使用不同临时文件 | `complete()` 快速检查大小，实际使用前仍须核验 SHA-256。保留用户选择的导入原件 |
| `resources.inventory()`、`clean()`、`data_dialogs.CleanupDialog`、`desktop.Desktop.cleanup()` | 新增可清理文件时，同步维护文件清单、对话框分类和清理后的状态重置。默认译文仅匹配 `translations/听译-*.txt` | 保留确认前的预览和删除前的二次校验。跳过链接、目录联接和预览后变化的文件。只在隔离测试目录验证删除行为 |
| `data_dialogs.cleanup_style()`、`CleanupDialog` | 让清理分类列表和禁用项使用当前主题的背景与文字色。在 `setWidget()` 之后关闭内容与视口的自动填充 | 用深浅主题、自选背景和独立清理入口检查真实底色，验证点击、滚动和文件预览 |

## 如何验证改动

在源码目录新开 PowerShell。离屏模式用于自动测试，关闭这个 PowerShell 后再正常启动软件。浏览器脚本测试需要 Node.js。先运行前 3 行，再将示例音频路径换成自己的文件。

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
..\engine\python.exe -E -s -B -m unittest discover -v -s tests
node --test tests/test_browser_audio.cjs
..\engine\python.exe -E -s -B tests\replay.py D:\audio\ja.wav --asr balanced
..\engine\python.exe -E -s -B tests\replay.py D:\audio\silence.wav --silence
..\engine\python.exe -E -s -B tests\replay.py D:\audio\ja.wav --exe ..\release\YumeMitaTranslate-1.7.1-Windows-x64\YumeMitaTranslate.exe
```

- 单独运行某个模块的测试，在 `unittest discover` 命令末尾加 `-p test_resources.py`。窗口、背景、模型市场对应 `test_ui.py`、`test_backgrounds.py`、`test_market.py`。音频、多人识别、流式、Whisper、接口分别对应 `test_capture.py`、`test_speaker_tracking.py`、`test_stream.py`、`test_whisper.py`、`test_api.py`。
- 回放使用 16 kHz 单声道 PCM16 WAV，最长 60 秒。用临时数据目录，按原速送入，不打开真实设备或付费接口。对比 `--asr fast`、`balanced`、`whisper`。静音应无字幕，连续两句应保留两条。准确度需另行核对参考文本，尤其是人名、金额、否定句和多人交叠处。
- Whisper 真实权重测试可设置 `YMMT_WHISPER_MODEL` 为模型目录、`YMMT_WHISPER_WAV` 为日语 WAV 完整路径、`YMMT_WHISPER_VARIANT` 为规格名，默认 `small`。未提供相应音频时，可选测试会跳过。
- 要同时运行真实人声测试，从 [sherpa-onnx 公开样本页](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models)下载名称以 `fangjun`、`leijun`、`liudehua` 开头、分别以 `-sr-1.wav` 和 `-test-sr-1.wav` 结尾的六个文件，保存在同一文件夹。设置环境变量 `$env:YMMT_SPEAKER_TEST_AUDIO` 为这个文件夹路径，再运行说话人测试。测试会检查三位说话人再次出现时的编号、单路回退和双路混音分离。每路分离结果与已知源音频的相关性只反映波形还原程度，不能代表识别或翻译准确率。
- 发布前另行核对 Windows 实际播放设备、麦克风权限、浏览器授权、悬浮字幕拖动与回看、清理文件预览。删除测试只用隔离的临时文件。

## 第三方组件、模型和许可

项目保留 Shiro 的 [MIT 版权声明](LICENSE)。使用开源 PyQt6 的完整桌面应用按 [GPLv3](licenses/GPL-3.0.txt) 提供。模型、动态库、图片各有自己的来源和使用条款。**准备公开上传源码或软件包时，请先核对下文的火箭插图授权。**

### 便携版内置模型

| 组件与固定来源 | 在哪里用、做什么 | 许可和处理方式 |
| --- | --- | --- |
| [Vosk API](https://github.com/alphacep/vosk-api) 0.3.45 和 [Alpha Cephei 语音模型](https://alphacephei.com/vosk/models) | `recognition.py` 通过 C 接口逐块听写。日语 Small 0.22、英语 Small US 0.15、中文 Small 0.22 分别放在 `models/ja`、`models/en`、`models/zh` | [Apache-2.0](licenses/Apache-2.0.txt)。模型和 Windows wheel 中的 4 个 DLL 原样提取。下文附校验值、[GCC 运行库例外](licenses/GCC-Runtime-Exception-3.1.txt)和 [winpthreads 声明](licenses/winpthreads.txt) |
| [Reazon Human Interaction Laboratory 的 ReazonSpeech K2 v2](https://huggingface.co/reazon-research/reazonspeech-k2-v2/tree/291488c8151be24d7da4bf7af26e533fad96e407) | `corrector.py`、`refinement.py` 在日语增强模式下复核句中预览和定稿 | [Apache-2.0](licenses/Apache-2.0.txt)。保留原版 INT8 编码器、解码器、联合网络及词表。校验值见 `fetch_reazon.py` |
| [OpenAI Whisper](https://github.com/openai/whisper) Small 多语言版 | `whisper_asr.py` 在选择 Whisper 时复核已说完的语音。其他五种型号见下一节 | [Whisper MIT](licenses/whisper-MIT.txt)。采用上游转换好的 ONNX INT8 文件 |
| [shun89 的日中 Marian 模型](https://huggingface.co/shun89/opus-mt-ja-zh/tree/0728b51b9be02330f7bce262a4d47f611fd3a2a4) | `translate.py` 用 `local_mt` 里的模型离线日译中 | 上游声明 [Apache-2.0](licenses/Apache-2.0.txt)。`convert_mt.py` 用 CTranslate2 4.9.0 转为 INT8，保留训练过的起始嵌入和两个原始 SentencePiece 文件。[转换结果校验表](docs/mt.sha256) |
| [WeSpeaker 团队的 VoxCeleb ResNet34-LM](https://github.com/wenet-e2e/wespeaker) | `speaker_tracker.py` 提取声纹，为同一场会话里的不同说话人暂时编号 | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。原版 ONNX 文件，按需加载 |
| [Joris Cosentino 的 Conv-TasNet](https://huggingface.co/JorisCos/ConvTasNet_Libri2Mix_sepclean_16k) 和 [welcomyou 的 16 kHz ONNX 版本](https://huggingface.co/welcomyou/convtasnet-libri2mix-16k-onnx/tree/da50e0fa7789356790994bc898290134fef5d42d) | `overlap_separator.py` 尝试把两个人同时说话的混音分成两路。音乐、音量差距或三人以上抢话都可能导致分错 | ONNX 版本采用 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)，文件未修改。原模型卡另有 3.0 署名说明 |

### Whisper 版本与手动下载

[OpenAI 发布的代码与模型权重](https://github.com/openai/whisper#license)采用 [MIT 许可](licenses/whisper-MIT.txt)。本程序使用 csukuangfj 在 Hugging Face 发布的多语言 ONNX INT8 版本，由 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) 在 CPU 上运行。上游另有 [Whisper 格式说明](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/whisper/index.html)和 [Large-v3 示例](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/whisper/large-v3.html)。

点击型号可打开与 1.7.1 校验值一致的文件列表。大小是该型号所需三个文件的合计磁盘空间，运行时内存用量会有所不同。

| 型号和固定版本链接 | 文件名前缀 | 合计大小 | 获取方式 |
| --- | --- | ---: | --- |
| [Tiny](https://huggingface.co/csukuangfj/sherpa-onnx-whisper-tiny/tree/65176e2deb88badc814a94058666cadccc29b61c) | `tiny` | 98.8 MiB | 可选，下载或导入 |
| [Base](https://huggingface.co/csukuangfj/sherpa-onnx-whisper-base/tree/bb53ee204431c90d314c1cc08d28d23e5b7927cc) | `base` | 153.2 MiB | 可选，下载或导入 |
| [Small](https://huggingface.co/csukuangfj/sherpa-onnx-whisper-small/tree/8f3c18b358db4d1f2fc1eae49d75cd20989e4309) | `small` | 358.1 MiB | 随包，位于 `models/whisper-small` |
| [Medium](https://huggingface.co/csukuangfj/sherpa-onnx-whisper-medium/tree/8c31d28503847560985df21f90e14f0c736e075e) | `medium` | 902.2 MiB | 可选，下载或导入 |
| [Large-v3 Turbo](https://huggingface.co/csukuangfj/sherpa-onnx-whisper-turbo/tree/2ca6ff69fc878651b770880507669577ac41c2ff) | `turbo` | 988.6 MiB | 可选，下载或导入 |
| [Large-v3](https://huggingface.co/csukuangfj/sherpa-onnx-whisper-large-v3/tree/2a6507094dd6020d939d78e3f1834a1d06267fca) | `large-v3` | 1693.5 MiB | 可选，下载或导入 |

手动下载 Large-v3 时，只需将 `large-v3-tokens.txt`、`large-v3-encoder.int8.onnx` 和 `large-v3-decoder.int8.onnx` 放进同一个文件夹。其他型号按表格更换前缀即可。导入方法见[使用教程](使用教程.md)。`whisper_asr.py` 中的 `CATALOG` 记录了每个仓库的提交号、文件长度和 SHA-256。原版 `.pt`、faster-whisper 的 `model.bin`、英文专用 `.en` 和普通浮点 ONNX 文件与这份清单不兼容。

软件内选择「识别模型」→「Whisper 校正」，选定规格后可下载续传或导入本地文件夹。程序从 Hugging Face 或 HF Mirror 取得文件，校验后才安装。

### Vosk 流式识别资源与离线缓存

Windows x64 版通过 [Vosk C 接口](https://github.com/alphacep/vosk-api/blob/v0.3.45/src/vosk_api.h) 逐块输入 16 kHz 单声道音频。音频到达时可以读取尚未定稿的文字，后续音频会改变这段文字。小模型适合本地实时预览，口音、专有名词、游戏音效和多人同时说话会影响准确度。

在源码目录运行 `..\engine\python.exe -B fetch_models.py` 准备资源。默认检查或安装 `../models/bin`、`ja`、`en` 和 `zh`。若已有目录内存在缺失、损坏或多余文件，脚本报错并保留目录。修复时先备份并移走该子目录。脚本在临时目录解包并校验，通过后再放到目标位置。

| 需要 | 在命令末尾添加的参数 |
| --- | --- |
| 仅准备日语及 Windows 动态库 | `--languages ja` |
| 优先使用国内镜像 | `--mirror-first` |
| 离线，使用按表中原名保存的原始 ZIP 和 wheel | `--cache D:\VoskCache` |
| 离线，核对已安装资源 | `--verify`，只核对日语和动态库再加 `--languages ja` |

语言目录应直接包含 `am/final.mdl`、`conf`、`graph`、`ivector`，避免重复嵌套模型名。

模型及下载地址来自 [Alpha Cephei 模型页](https://alphacephei.com/vosk/models) 和 [官方文件清单](https://alphacephei.com/vosk/models/model-list.json)。模型 ZIP 的 SHA-256 已与 [Rhasspy 保存的 Vosk 文件](https://huggingface.co/rhasspy/vosk-models/tree/main) 对照，并核对官方清单中的文件大小与 MD5。运行库 wheel 的 SHA-256 来源为 [PyPI 0.3.45](https://pypi.org/project/vosk/0.3.45/#files)。当默认下载地址不可用时，模型可从 Hugging Face、HF Mirror 获取，wheel 可从清华 PyPI 镜像获取。所有来源都使用同一套 SHA-256。

| 原始压缩包 | 目录 | SHA-256 |
| --- | --- | --- |
| [vosk-model-small-ja-0.22.zip](https://alphacephei.com/vosk/models/vosk-model-small-ja-0.22.zip) | ja | `efa092d280153a77615e9e0c7d7283e93e600de3d19d3bec686c57ef19d52eac` |
| [vosk-model-small-en-us-0.15.zip](https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip) | en | `30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498` |
| [vosk-model-small-cn-0.22.zip](https://alphacephei.com/vosk/models/vosk-model-small-cn-0.22.zip) | zh | `3af8b0e7e0f835ae9d414ce5df580237a3cfb08d586c9fbbb0f7ff29ad5b14ba` |
| [vosk-0.3.45-py3-none-win_amd64.whl](https://pypi.org/project/vosk/0.3.45/#files) | bin | `6994ddc68556c7e5730c3b6f6bad13320e3519b13ce3ed2aa25a86724e7c10ac` |

解包后的校验值见 源码中的 `fetch_models.py` 中的 `extracted_sha256`。脚本按使用正斜杠的相对路径排序，逐项写入小写文件 SHA-256、两个空格、相对路径和换行符 LF，最后计算整个 UTF-8 清单的 SHA-256。因此即使删除原始压缩包，仍可以检查安装文件。

- [Alpha Cephei Vosk API 0.3.45](https://github.com/alphacep/vosk-api/blob/v0.3.45/COPYING) 的 `libvosk.dll` 和上述三种[语言模型](https://alphacephei.com/vosk/models)采用 [Apache License 2.0](licenses/Apache-2.0.txt)。模型和 DLL 文件均保持原始内容，保留模型 README。
- `libgcc_s_seh-1.dll` 与 `libstdc++-6.dll` 属于 [GNU GCC 运行库](https://gcc.gnu.org/onlinedocs/libstdc++/manual/license.html)。参见 [GPLv3](licenses/GPL-3.0.txt) 及 [GCC Runtime Library Exception 3.1](licenses/GCC-Runtime-Exception-3.1.txt)。
- `libwinpthread-1.dll` 来自 [mingw-w64 winpthreads](https://github.com/mingw-w64/mingw-w64/blob/master/mingw-w64-libraries/winpthreads/COPYING)。随附的 [许可与版权声明](licenses/winpthreads.txt) 包括 mingw-w64 与 Lockless 等贡献者的条款。

仅从 Windows wheel 中提取以上四个 DLL，不安装 Python 包、命令行工具或其他 Python 依赖。重新分发时请一并保留本页及对应许可文件，并核对发行方式涉及的源码提供要求。

### 说话人模型、作者与训练数据

下列两个预训练模型按各自的许可随软件分发，均与来源文件逐字节相同。转发时请保留本说明和对应许可链接。项目的代码许可不替代这些模型的许可。模型作者未对本应用作出背书。

#### WeSpeaker VoxCeleb ResNet34-LM

- 文件为 `wespeaker_en_voxceleb_resnet34_LM.onnx`，共 26,530,589 字节，SHA-256 为 `ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b`。
- [WeSpeaker 团队](https://github.com/wenet-e2e/wespeaker)在 [VoxCeleb 数据集](https://mm.kaist.ac.kr/datasets/voxceleb/)上训练了此模型。[上游预训练模型许可说明](https://github.com/wenet-e2e/wespeaker/blob/master/docs/pretrained.md)指定 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。
- 本包采用 [k2-fsa/sherpa-onnx 的公开发行件](https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx)。[WeSpeaker 推理参考](https://github.com/wenet-e2e/wespeaker/blob/master/wespeaker/bin/infer_onnx.py)给出滤波器组和均值归一化参数。[sherpa-onnx 的说话人管理器](https://github.com/k2-fsa/sherpa-onnx/blob/master/sherpa-onnx/csrc/speaker-embedding-manager.cc)展示了归一化声纹相似度的用法。
- 应用将 16 kHz 单声道人声片段转成 80 维 Kaldi 滤波器组特征，用 ONNX Runtime 提取 256 维嵌入。每段最多处理中央 3.2 秒，少于 0.8 秒、相似度不明确或静音时不分配编号。新建编号需至少 1.2 秒，单次会话最多 8 个。只在内存中暂存编号对应的向量，字幕和历史可显示编号。

#### Conv-TasNet Libri2Mix sepclean 16 kHz

- 文件为 `convtasnet_16k.onnx`，共 20,154,131 字节，SHA-256 为 `22185d8e13bf5251c0eeab09e52099ac76c063cd9a5e5df1f5c242f535f6f151`。
- [welcomyou 发布的 ONNX 版本](https://huggingface.co/welcomyou/convtasnet-libri2mix-16k-onnx/tree/da50e0fa7789356790994bc898290134fef5d42d)将原 PyTorch 模型转换为 FP32 ONNX，采用 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)。本项目未改动该文件。再次分发修改后的模型时须遵守相同方式共享条款。
- 原作 [ConvTasNet_Libri2Mix_sepclean_16k](https://huggingface.co/JorisCos/ConvTasNet_Libri2Mix_sepclean_16k)由 Joris Cosentino 使用 [Asteroid](https://github.com/asteroid-team/asteroid) 和 [Libri2Mix](https://github.com/JorisCos/LibriMix) 训练。原作模型卡元数据列出 CC BY-SA 4.0，卡片正文另保留了 [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/) 的署名说明。其语料来源为 Vassil Panayotov 等人的 [LibriSpeech](https://www.openslr.org/12/)，采用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。模型架构见 [Luo 与 Mesgarani 的 Conv-TasNet 论文](https://arxiv.org/abs/1809.07454)。
- 此模型将一段单声道混音拆成两路。应用只在开启双人分离并且语音段长为 0.8 至 8.5 秒时运行。两路过于相似、一路太弱、单人特征明显或模型加载失败时沿用原音频。输出顺序可能逐段变化。背景音乐、三人以上抢话、音色相近或说话音量悬殊时可能误分或漏分。

两个模型均按需在本地校验和加载。它们不发起网络请求。如选择远程翻译，字幕文本仍会发送到所选服务。

### 运行时和第三方库

版本对应本次 Windows 便携包。完整的 Python 包清单在 `engine/packages.json`，许可证、版权和附加声明见 `engine/LICENSE.txt` 以及 `engine/Lib/site-packages` 下的 `*.dist-info`、`LICENSE` 和 `NOTICE` 文件。

| 模块及来源 | 用途 | 许可或随附声明 |
| --- | --- | --- |
| [CPython](https://www.python.org/downloads/source/) 3.12.14、[python-build-standalone](https://github.com/astral-sh/python-build-standalone) | 随程序启动的 Windows x64 Python 运行时，精简测试、缓存和闲置模块 | Python 的 PSF 许可及所含组件的单独条款见 `engine/LICENSE.txt` |
| [PyQt6](https://www.riverbankcomputing.com/software/pyqt/) 6.12.1、[Qt 6](https://code.qt.io/cgit/qt/)（PyQt6-Qt6 6.12.0）、[PyQt6-sip](https://github.com/Python-SIP/sip) 13.13.1 | 设置窗口、悬浮字幕、背景图裁剪、图像格式插件、浏览器音频的 WebSocket 接收和 Python 绑定 | PyQt6 为 [GPLv3](licenses/GPL-3.0.txt)，Qt 包为 [LGPLv3](licenses/LGPL-3.0.txt)，SIP 运行库为 BSD-2-Clause。参见 [PyQt 许可说明](https://www.riverbankcomputing.com/commercial/license-faq)和 [Qt 图像插件声明](https://doc.qt.io/qt-6/qtimageformats-index.html) |
| [s0d3s 的 capture-system-or-process-audio](https://github.com/s0d3s/capture-system-or-process-audio) 1.4.2 | Rust 扩展为 Python 提供 Windows 系统音频回环采集 | MIT 或 Apache-2.0，第三方声明见包内 `capture_system_or_process_audio-1.4.2.dist-info/licenses/THIRD_PARTY_NOTICES.md` |
| [PyAudioWPatch](https://github.com/s0d3s/PyAudioWPatch) 0.2.12.9、[PortAudio](https://portaudio.com/license.html) | 采集 Windows 扬声器回环声音及麦克风信号 | Apache-2.0、PortAudio MIT |
| [python-soxr](https://github.com/dofuuz/python-soxr) 1.1.0、[libsoxr](https://sourceforge.net/projects/soxr/) | 将采集到的音频转换为识别需要的采样率 | [LGPL 2.1 或更新版](licenses/LGPL-2.1.txt)。另见 `soxr` 包的 `LICENSE-libsoxr.txt` 和 `LICENSE-PFFFT.txt` |
| [NumPy](https://github.com/numpy/numpy) 2.2.6、[kaldi-native-fbank](https://github.com/csukuangfj/kaldi-native-fbank) 1.23.3 | 处理音频数组、计算能量与声纹特征 | BSD-3-Clause、Apache-2.0。NumPy 的 `LICENSE.txt` 另列 OpenBLAS、LAPACK 及运行库条款 |
| [Silero VAD](https://github.com/snakers4/silero-vad) 6.2.3、[ONNX Runtime](https://github.com/microsoft/onnxruntime) 1.32.0 | 使用 Silero 的 ONNX 文件判断是否有人说话。ONNX Runtime 也负责声纹和分离模型的 CPU 推理 | [Silero MIT](licenses/silero-vad-MIT.txt)、[ORT MIT](licenses/onnxruntime-MIT.txt)，另见 `onnxruntime/ThirdPartyNotices.txt` |
| [sherpa-onnx 与 sherpa-onnx-core](https://github.com/k2-fsa/sherpa-onnx) 2.0.4 | 提供 ReazonSpeech、Whisper 的 Python 接口与本地推理库 | [Apache-2.0](licenses/Apache-2.0.txt) |
| [CTranslate2](https://github.com/OpenNMT/CTranslate2) 4.9.0、[SentencePiece](https://github.com/google/sentencepiece) 0.2.3 | 日译中模型推理、分词和增量解码 | [MIT](licenses/CTranslate2-MIT.txt)、[Apache-2.0](licenses/Apache-2.0.txt) |
| [HTTPX](https://github.com/encode/httpx) 0.28.1、[httpcore](https://github.com/encode/httpcore) 1.0.9、[h11](https://github.com/python-hyper/h11) 0.16.0、[AnyIO](https://github.com/agronholm/anyio) 4.16.0 | 访问模型列表、发送翻译请求和接收流式响应 | HTTPX、httpcore 为 BSD-3-Clause，h11、AnyIO 为 MIT |
| [idna](https://github.com/kjd/idna) 3.20、[certifi](https://github.com/certifi/python-certifi) 2026.10.23 | 处理域名编码和 HTTPS 证书 | BSD-3-Clause、[MPL 2.0](licenses/MPL-2.0.txt) |
| [FlatBuffers](https://github.com/google/flatbuffers) 25.12.19、[Protobuf](https://github.com/protocolbuffers/protobuf) 7.36.2 | 模型运行库所需的数据格式支持 | Apache-2.0、BSD-3-Clause |
| [PyYAML](https://github.com/yaml/pyyaml) 6.0.3、[packaging](https://github.com/pypa/packaging) 26.3、[typing-extensions](https://github.com/python/typing_extensions) 4.16.0 | 依赖库使用的配置解析、版本判断和类型支持 | MIT、Apache-2.0 或 BSD-2-Clause、PSF-2.0，分别见各包声明 |

### 参考方法、外部服务和构建工具

- **字幕稳定方法**借鉴 [UFAL 的 Whisper-Streaming](https://github.com/ufal/whisper_streaming)（MIT）采用的 LocalAgreement 思路，详见 [Macháček、Dabre 和 Bojar 的论文](https://aclanthology.org/2023.ijcnlp-demo.3/)。在日语增强模式下，`refinement.py` 比较相邻识别结果或两个引擎都认可的开头，先显示相对稳定的部分。实时预览来自 Vosk，句中复核使用 ReazonSpeech，选中的 Whisper 参与定稿。便携包无需安装 Whisper-Streaming。
- **翻译模型市场**由 `market.py`、`translate.py` 对接 OpenAI 兼容接口，可选 OpenRouter、DeepSeek、硅基流动、OpenAI、本机 Ollama 或自定义服务。应用只预置服务地址。服务商的软件、账户和模型权重由用户另行配置，适用对应服务条款和模型许可。
- **构建与开发**可使用 [uv](https://github.com/astral-sh/uv)（Apache-2.0 或 MIT）准备 Python 环境，用 [Ruff](https://github.com/astral-sh/ruff)（MIT）整理代码。生成启动器会调用 Windows 上的 .NET Framework C# 编译器。重新转换日中模型才需要 [PyTorch](https://github.com/pytorch/pytorch)（BSD 风格）和 [Transformers](https://github.com/huggingface/transformers)（Apache-2.0）。这些开发工具无须随便携包安装。

### 界面素材和公开分发

- **火箭插图**仅在还没有字幕时显示。`assets/deco_kit-rocket.webp` 来自用户提供的本地文件 `front/yumemita-replica/dist/assets/images/deco_kit-rocket.webp`，保留原文件内容。[原图网址](https://anime.bang-dream.com/yumemita/wordpress/wp-content/themes/yumemita_v2/assets/images/deco_kit-rocket.webp)来自[梦限大みゅーたいぷ官网](https://anime.bang-dream.com/yumemita/)，原网页页脚署名为 **©BanG Dream! Project**。本工具为非官方项目，与官方无关联。
- **公开上传或分发前**，请确认拥有该插图的再分发授权。Git 和 Git 导出的源码 ZIP 已默认排除该插图。若 Windows 应用和便携 ZIP 包含该插图，也请保留以上说明。若未确认授权，请从待发布的本地源码中移除 `assets/deco_kit-rocket.webp`，再重新打包，检查成品的 `app/assets` 中也没有该文件。`ui.py` 在图片缺失或读取失败时会自动改用自绘声波，不影响使用。
- **程序图标**采用本项目自绘声波 `assets/yumemita.png`，用于启动器和窗口。用户自行选择的背景图由用户管理，不随原始发行包提供。

公开发布软件时，请保留适用的版权、许可和修改说明，提供与发布版本匹配的源码、相应第三方源码及构建说明。使用 LGPL 动态库时，请保留替换兼容库和为调试修改进行逆向工程的权利。具体条款参见 [GPLv3 第 6 节](https://www.gnu.org/licenses/gpl-3.0.html#section6)、[LGPLv3 第 4 节](https://www.gnu.org/licenses/lgpl-3.0.html#section4)及 [LGPL 2.1 第 6 节](https://www.gnu.org/licenses/old-licenses/lgpl-2.1.html#section6)。上游项目链接用于溯源，还需要对照实际发布的文件检查许可。

## 附录 · 旧版 1.7.0 本机实测参考

**本附录中的全部测试结果、时间和内存均来自旧版 1.7.0。** 1.7.1 的验证单独记录。不同电脑、音源和推理负载可能产生很大的差异。

Windows x64，CPU 推理，使用已打包的 YumeMitaTranslate.exe --self-test 和 Qt 离屏窗口。将 [SenseVoice](https://github.com/FunAudioLLM/SenseVoice) 的公开日语 ja.mp3 转为 16 kHz 单声道 PCM16 WAV，长度 7.224 秒，按真实时间送入。所有模式均使用内置日译中。临时设置与用户账户数据隔离。

### 旧版 1.7.0 单段日语回放

时间单位为秒，从送入音频开始算。首段译文是第一次出现非空中文，最终定稿包括句尾复核和翻译。工作集每约 120 毫秒采样一次。结果取同一轮各一次回放，仅供选型。

| 模式 | 开始识别到送入音频 | 首段原文 | 首段中文 | 双语定稿 | 预览原文状态数 | 峰值工作集 MiB |
| --- | --- | --- | --- | --- | --- | --- |
| 轻量 | 0.844 | 1.172 | 1.203 | 6.609 | 20 | 453.5 |
| 日语增强 | 0.828 | 1.422 | 1.969 | 6.781 | 15 | 751.5 |
| Whisper Tiny | 0.844 | 1.406 | 1.922 | 7.109 | 16 | 939.2 |
| Whisper Small | 0.828 | 1.407 | 1.954 | 8.985 | 16 | 1454.9 |
| Whisper Large-v3 | 0.812 | 1.407 | 2.016 | 26.500 | 16 | 3731.5 |

轻量把「弁当制」「五十円」听成「弁当声」「五十年」。日语增强和 Large-v3 在这两个词上都正确，Small 听出了 50 円但误作「弁当性」。Tiny 的错词更多。内置翻译仍有不自然的中文措辞。单个样本不能证明哪种模型整体准确率更高。

Large-v3 模式约 6.81 秒已有完整的内置译文，随后大模型在同一行修订。两段连续发言的测试中，第二条约 10.33 秒由内置识别完成，第一条约 15.77 秒才完成大模型校正，窗口最终保留两条。大模型繁忙时不会无限积压后续发言。

### 旧版 1.7.0 的其他检查

- 打包后的默认模式回放 10 秒全静音，字幕事件为零。两句测试保留两条双语记录。另测直流、弱噪声、持续音调和片尾句过滤。
- 79 项 Python 测试和 18 项 Node.js 测试通过，包含真实的声纹样本和混合音频、Small 日语和静音、模拟模型目录、本机 HTTP 流式接口、WebSocket、上下文、术语、字幕、图片和清理范围。Ruff 检查通过。
- Tiny 与 Large-v3 通过下载器实际下载并校验。Tiny 另在临时目录走通界面导入、进度到 100% 和选择性清理，原文件保留。Base、Medium 和 Turbo 核对了上游清单并模拟调用加载接口，未逐一加载真实权重。
- 没有采集个人直播、实际麦克风或真实浏览器分享，也没有调用付费翻译账号。现场音质、网络、电脑配置和同时说话人数都会影响结果。
