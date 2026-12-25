# HQP Remote · HQPlayer 手机遥控器

[English](https://github.com/masa17188/hqplayer-remote/blob/main/README.md) · **中文**

非官方的 **HQPlayer 手机遥控器**：切换系统和卷积、按听感选滤波器、调音色、盲听对比、浏览 **Roon** 曲库、关电脑。手机用浏览器打开就行，控制 Windows 电脑上的 **HQPlayer Desktop**；安卓 App 可装可不装。

**[下载](https://github.com/masa17188/hqplayer-remote/releases/latest)** · **[带截图的说明书（PDF）](https://github.com/masa17188/hqplayer-remote/blob/main/docs/HQP-Remote-Manual-v1.2.0-EN-ZH.pdf)**（中文从第 33 页开始；按 1.2.0 编写，手机投放见[下文](#手机投放qq-音乐b-站等-dlna-app)）

![HQP Remote：播放界面、切换卷积、Roon 曲库](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/zh/1-play.jpg)

版本 1.2.3 · 作者 [Marcus17](https://github.com/masa17188)，多伦多 · [MIT 许可](https://github.com/masa17188/hqplayer-remote/blob/main/LICENSE)；部分数据文件有各自的许可，见[致谢和许可](#致谢和许可)

> 非官方软件，与 Signalyst、Roon Labs 及文中提到的其他公司没有关系。名称和商标归各自所有者。

## 能做什么
- **正在播放**：封面、播放控制、进度、音量，还有一条用大白话写的信号链：音源、音色、滤波器、调制器、解码器。处理速度、切趾计数和削波随时可见。
- **系统**：保存的配置变成按钮，按系统分组（音箱、耳机……）。配置里有多套卷积或交叉馈送时，可以不重启直接切换。
- **播放设置**：PCM / SDM、输出倍率、听感方案；所有滤波器和调制器都有看得懂的名字、官方手册的评分，以及在**你这台电脑**上实测的速度。
- **音色 EQ**：15 种音乐和录音类型，每种三档；六个旋钮的"大师曲线"；空间效果、老录音修复、深夜响度。全部不用重启。
- **模拟味工坊**（1.2 新增）：在 HQPlayer 前面实时加入 VST 效果，Roon 和手机投来的歌都能用。胆机、磁带、黑胶、留声机、动态修正，带响度匹配和盲听。见[下文](#模拟味工坊vst-动态效果)。
- **手机投放**（1.2.1 新增）：QQ 音乐、B 站等 DLNA App 里的歌可以投到 HQPlayer 播放，页面还会告诉你这个文件到底是什么格式。见[下文](#手机投放qq-音乐b-站等-dlna-app)。
- **耳机曲线校准**：开源 OPRA 库里的 6000 多款耳机，也可以导入自己的 EQ。
- **传奇之耳**：借著名人工头的耳朵听音乐，或者坐到德国广播电台的控制室里。
- **盲听对比**：卷积、EQ、滤波器、调制器、PCM 和 DSD 都能做 A/B、盲听和 ABX。断音时间一样、循环同一段，结果按统计概率如实说明。EQ 之间、PCM 和 DSD 之间会对齐响度，卷积之间不会。
- **Roon**（可选）：队列、曲库、搜索、歌单、试音曲、播放记录。
- **定时、场景和电源**：睡眠定时、每周定时、一键场景、睡眠 / 重启 / 关机、节能开关。
- 四种外观（科学HIFI、金装脑放、香槟金、白玉银），中英文界面。

## 1.2.3 和 1.2.2 的变化
- 修复：有些电脑的 Windows 从 1024 开始分配端口号，HQP Remote 运行时可能占住 HQPlayer 的端口，HQPlayer 窗口能打开、引擎却启动不了。现在不会再占用了。（1.2.3）
- **加上 EQ** 不再需要先在 HQPlayer 里设置 Matrix。以前如果从没打开过 Matrix 窗口，或者勾了简单卷积却没选文件，就会提示加不了；现在点一下就行。
- 修复：手机投放的歌经过模拟味工坊时，如果上一首暂停期间投放助手重启过，下一首可能放不出来。

## 1.2.1 的变化，以及不用 Roon 怎么用
Roon 是可选的。不用 Roon 时，音乐可以从手机投放过来，也可以用 HQPlayer 自己的播放列表。用 HQPlayer 自己的播放列表时，页面会显示歌名和进度，声音设置都能调，但没有播放和暂停按钮，要在电脑上的 HQPlayer 里操作。队列、曲库、搜索、歌单、试音曲、听歌记录和循环播放一段需要 Roon。

<a href="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/whats-new-1.2.1-zh.jpg"><img src="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/whats-new-1.2.1-zh.jpg" width="49%" alt="HQP Remote 1.2.1 的变化：手机投放、正在播放、音源档案、投放的歌也能进模拟味工坊"></a> <a href="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/without-roon-zh.jpg"><img src="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/without-roon-zh.jpg" width="49%" alt="不用 Roon 也能用：手机投放或 HQPlayer 自己的播放列表，以及不需要 Roon 的全部功能"></a>

## 截图

![播放设置：DSD 倍率、听感方案、滤波微调和实测速度](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/zh/2-filters.jpg)

![音色 EQ 预设、大师曲线和耳机库](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/zh/3-tone.jpg)

![传奇之耳、空间音效、录音修复和聆听方式](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/zh/4-ears.jpg)

![A/B、盲听、ABX 和电脑电源](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/zh/5-compare.jpg)

![模拟味工坊：胆机、磁带、黑胶和动态均衡](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/zh/6-workshop.jpg)

## 需要什么
| | |
|---|---|
| 电脑 | Windows 10 或 11（64 位），装有 **HQPlayer Desktop 5 或 6**（在 Windows 11 + 6.3.1 上开发和测试） |
| 手机 | 任何较新的浏览器，和电脑在同一个网络 |
| Roon 功能（可选） | 同一网络里有 Roon 服务器 |
| 手机投放（可选） | HQPlayer Desktop 6；AAC 歌曲、视频和音源档案还需要 **ffmpeg** |
| 模拟味工坊（可选） | Roon 里打开“Squeezebox Support”，或者用手机投放；HQPlayer 和 HQP Remote 在同一台电脑上 |
| 手机开机（可选） | Releases 里的安卓 App、网络唤醒，电脑用网线连接 |

下载包自带 Python 和 Node.js；除了可选的 ffmpeg，不用另外安装别的。

## 安装
1. 从 [Releases](https://github.com/masa17188/hqplayer-remote/releases/latest) 下载 **HQP-Remote-v1.2.3.zip**，解压到固定位置，比如 `D:\HQP-Remote`。
2. 双击 **install.bat**，Windows 询问时点**是**，这样手机才能连上（只允许家里的网络）。服务会马上启动，以后也随 Windows 启动。
3. **用手机扫描**浏览器里自动打开的二维码，再把页面添加到主屏幕。

![三步装好](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/zh/0-install.jpg)

装好以后，各做一次：
- HQPlayer 里至少要有一套保存的配置：**File → Export settings…**，存到它打开的 `cfgs` 文件夹。
- 用 Roon 的话：在 Roon → **设置 → 扩展** 里启用 "HQP Remote"。
- 在手机上打开 **音色 EQ**，点 **加上 EQ**，不用先设置 HQPlayer 的 Matrix。它会先备份你的配置，再加入 EQ 并重启 HQPlayer。

如果 Windows 提示“未知发布者”（程序没有购买数字签名）：点**运行**，或**更多信息 → 仍要运行**。想再看二维码，在电脑上打开 `http://127.0.0.1:8765/start`。

**升级**：先双击 uninstall.bat（只是停止程序，你的设置会保留），把新版解压覆盖旧文件夹，再双击 install.bat。1.0.x 时写在 `config.json` 的 `"eq"` 里的预设不再使用，由新的内置预设代替。

完整的安装说明，一页看完（A4，可以打印）：

<a href="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/install-guide-zh.jpg"><img src="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/install-guide-zh.jpg" width="70%" alt="HQP Remote 安装说明，一页看完：三步安装、HQPlayer 和 Roon 里各做一次的设置、模拟味工坊、升级"></a>

**用 git 克隆的**：需要自己安装 Python 3.8 或更高版本（[python.org](https://www.python.org/downloads/)）。想用 Roon 功能，还要装 [Node.js](https://nodejs.org)，并在 `roon-ext` 里运行 `npm install`。

## 模拟味工坊：VST 动态效果
HQPlayer 里的 EQ 和卷积是固定的曲线。VST 插件能跟着音乐变化：越响谐波越多、磁带饱和、小提琴刺耳的那一刻才收高音。HQPlayer 不能加载 VST 插件，所以工坊在它前面处理：

`Roon → “VST”播放区 → 模拟味工坊 → HQPlayer（EQ、卷积、升频照常）→ 解码器`

`手机 App → HQPlayer Phone → 模拟味工坊 → HQPlayer → 解码器`

<a href="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/analog-workshop-1.jpg"><img src="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/analog-workshop-1.jpg" width="49%" alt="模拟味工坊海报 1（英文）：信号链路、四个工位、六套推荐套餐"></a> <a href="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/analog-workshop-2.jpg"><img src="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/analog-workshop-2.jpg" width="49%" alt="模拟味工坊海报 2（英文）：胆机、磁带、黑胶、动态均衡的手机界面和盲听"></a>

需要的东西都在下载包里。在手机上打开**模拟味工坊**并启动，然后在 Roon 里做一次：
1. **设置 → 设置（Setup）**：打开 **Enable Squeezebox Support**。
2. **设置 → 音频**：找到 **HQP Remote**，点启用，名字填 **VST**。
3. 播放区换成 **VST**，放一首歌。原来的 HQPlayer 区照常可用，不经过工坊。

只用手机投歌的话，不用做这三步：打开[手机投放](#手机投放qq-音乐b-站等-dlna-app)，再打开一个效果，投来的歌就会自动经过工坊。

| 工位 | 自带，直接能用 | 免费，到作者官网下载 |
|---|---|---|
| 胆机 | 单端胆、推挽胆（Airwindows），300B 胆机的频响 | Klanghelm IVGI、Voxengo Tube Amp、moenium Tube Simulator、TesslaSE mkIII |
| 磁带 | 清爽磁带（Airwindows ToTape）、真实开盘机（CHOW Tape Model） | FerricTDS mkIII |
| 趣味 | 黑胶、早期数码（Airwindows），留声机（参照 Gramophony） | |
| 修正 | 动态均衡（ZL Equalizer 2） | TDR Nova、TDR Kotelnikov、MJUC jr. |

- 右边一列免费但不开源，不能放进安装包。装 64 位 VST3 版，约 15 秒后会自动出现在页面上。
- 每个工位选一款。先点一个推荐套餐，再用大旋钮调，也可以打开插件的全部参数，存成自己的套餐。
- **响度匹配**避免“只是更响所以更好听”；**盲听**能告诉你是不是真的听得出来。
- 全部关闭时音乐数据不变，只统一低 3 dB 留余量。
- Roon 给这个播放区最高送 192 kHz 的 PCM，更高的采样率和 DSD 会先由 Roon 转换。想听原生 DSD，请用原来的 HQPlayer 区。
- 改动约 2 到 3 秒后听到，工坊大约占 350 MB 内存。它不向网络开放端口。不启动就不运行，点“关闭工坊程序”随时关掉。
- 动态均衡需要支持 AVX2 的处理器（2014 年以后的大多支持）。

## 手机投放：QQ 音乐、B 站等 DLNA App
在手机的音乐 App 里点投放，选 **HQPlayer Phone**，歌就从 HQPlayer 播出来，EQ、卷积和升频照常生效。

HQPlayer 自己也有 DLNA 接收功能。但有些手机 App 发来的歌曲说明不完整（比如 QQ 音乐把 FLAC 标成 Ogg），HQPlayer 就会拒收。HQP Remote 把说明补正，再交给 HQPlayer。

**怎么打开**：在页面上打开**电脑电源** → **手机投放**。默认是关的。

- **正在播放**会显示投放歌曲的歌名、封面和进度，可以暂停、拖动、从头播放、下一首。
- **音源档案**：点歌名下面那一行。能看到真实格式、FLAC 校验对不对、动态（DR）、响度、真峰值和余量，还有高频像不像有损或升频文件。最后这一项只是参考，不是证明：高质量的 AAC 和高码率的 VBR MP3 认不出来。
- **音质由 App 决定**。我们测试时，QQ 音乐发来的大多是 FLAC，最高 24bit/48kHz；网易云音乐不管在 App 里选什么音质，发来的都是 320k MP3。
- 模拟味工坊没有打开效果时，FLAC、MP3、WAV 原样转交，不转码。AAC 歌曲和视频要先转成 WAV，“音源档案”要先解码，这两件事都需要 **ffmpeg**，下载包里没有带。安装命令：`winget install Gyan.FFmpeg`。没有它，FLAC 和 MP3 照样能放，只是档案里只显示格式。
- **音量**：手机可以调低，调高时最多回到你在页面上设好的大小。Roon 正在放歌时，手机的停止和音量不起作用。
- “下一首”在 QQ 音乐里很快，别的 App 可能要等上一首放完。
- **配合模拟味工坊**：工坊在运行、又打开了效果时，投来的歌会先经过工坊，再照常进 HQPlayer。歌名、进度、暂停、拖动、下一首都和以前一样。歌放到一半也能打开效果，几秒后短暂断一下就接上。开始播放最多慢 1 秒左右，拖动约需 1 秒，整体低 3 dB 留余量。FLAC、MP3、WAV 走工坊不需要 ffmpeg。直播节目，以及没有 ffmpeg 时的多声道文件，会原样播放，不带效果。
- 手机和 Roon 共用一套效果，谁后开始播放就听谁的。
- 在 HQPlayer Desktop 6.3.1 上，用安卓版 QQ 音乐、B 站、网易云音乐测试过。没有在 HQPlayer 5 和 iPhone 上测试过。
- 使用 TCP 18019 和 UDP 1900 端口，只限家里的网络。PIN 码管不到它：打开以后，连着你家 WiFi 的人都能投放。

## 使用前了解
- **换配置会重启 HQPlayer**（10～20 秒）。HQPlayer 只接受官方客户端发来的"载入配置"命令，所以本程序用的是和 *File → Import settings* 一样的办法。在同一套配置里换滤波器、倍率、EQ 和卷积都不用重启，只会短暂断音。
- 放在 HQPlayer 简单 **Convolution** 窗口里的卷积文件不能和 EQ 一起用。请把它们放到 **Matrix** 里（左到左、右到右）。
- 速度是在你听歌时测的，所以滤波器播放约 20 秒以后才有数字，之前显示"未测"。
- 页面上的操作会真的改动 HQPlayer。音量大幅增加、打断音乐、关电脑之前都会先问你。

## config.json
安装时根据 `config.example.json` 生成。改完后重新运行一次 install.bat。每一项都有合适的默认值；有多套系统时，值得设置一下 `groups`。

| 项 | 说明 |
|---|---|
| `port` | 网页端口（8765） |
| `pin` | 可选的 PIN 码，手机第一次打开时输入 |
| `lan_only` | `true`：只允许内网设备访问 |
| `hqplayer_exe`、`settings_dir` | 留空表示自动查找 |
| `control_port` | HQPlayer 的控制端口（4321） |
| `cast_port` | 手机投放的端口（18019） |
| `allow_power` | `false`：不显示睡眠、重启、关机 |
| `full_speed` | `false`：不把 HQPlayer 放到快核上 |
| `eq_skip` | 不加 EQ 的矩阵配置名，比如测量用的那套 |
| `eq_headphone` | 带卷积、但其实是接耳机的矩阵配置名 |
| `roon` | `false`：关闭 Roon 部分 |
| `roon_core` | 留空表示自动查找；也可以写地址，如 `"192.168.1.10:9330"` |
| `vst3_folder` | 留空表示用 Windows 默认的 VST3 文件夹 |
| `groups` | 留空表示按名字开头自动分组；也可以自己定，写法见下面的例子 |

```json
"groups": [
  { "prefix": "音箱-", "title": "客厅音箱 · 网络解码器", "kind": "speakers",
    "naa": "192.168.1.50",
    "variants": ["标准", "夜间"],
    "variant_title": "卷积（房间校正）",
    "variant_labels": { "标准": "标准", "夜间": "小音量" },
    "variant_notes":  { "夜间": "低频多约 2 dB" },
    "variant_matrix": { "标准": "房间 标准", "夜间": "房间 夜间" } },
  { "prefix": "耳机-", "title": "耳机 · 桌面解码器", "kind": "headphones",
    "matrix_steps": { "label": "交叉馈送", "steps": [
      { "label": "关", "matrix": "耳机" },
      { "label": "中", "matrix": "耳机 交叉馈送" } ] } }
]
```

- `prefix`：名字以它开头的配置属于这套系统。名字末尾的 ★ 会显示成星级。
- `naa`：网桥的地址，页面会显示它是否在线。
- `variants`：配置名的结尾（如 `音箱-DSD512-夜间`），它们共用一组按钮。
- `variant_matrix`：每个版本对应的 HQPlayer 矩阵配置。当前配置里有它，就能不重启直接换卷积。
- `matrix_steps`：同一种效果的几个档位，每档对应一个矩阵配置，第一档是"关"。

## 安全和隐私
- 只有家里网络的设备能连接。不要把端口映射到外网；别人也用你的 WiFi 时，可以设一个 `pin`。
- 不会上传任何内容。只有两件你主动要求的事会联网：下载耳机库（约 13 MB，来自 GitHub 上的 OPRA 项目），以及"更新滤波器资料"（从本仓库下载一个小文件）。打开手机投放时，还会按手机 App 发来的地址读取歌曲。
- 添加 EQ 之前，会把 HQPlayer 的设置和配置复制到其设置文件夹里的 `backup-eq-<日期>`。

## 安卓 App（可选）
Releases 里的 `HQPRemote-v1.0.1.apk` 显示同样的页面，并加上网页做不到的事：给电脑开机（网络唤醒）、下拉菜单里的快捷开关，以及削波、解码器断开、速度不够时的通知。源代码在 `android/`。

## 卸载
双击 **uninstall.bat**，再删除文件夹。要把 EQ 从配置里去掉，请先关闭 HQPlayer，再把 `backup-eq-<日期>` 里的文件复制回去。

## 感谢 Jussi Laako
没有 Jussi Laako（Signalyst）的 [HQPlayer](https://www.signalyst.com)，就没有 HQP Remote。HQPlayer 是一款伟大的软件。本项目独立开发，和 Signalyst 没有关联。

<a href="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/christmas-2026.jpg"><img src="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/christmas-2026.jpg" width="60%" alt="2026 圣诞海报（英文）：HQP Remote 1.2.0 的新功能、软件链路和安装方法"></a>

## 致谢和许可
- 程序：MIT，© Marcus17。
- `spatial/`：人工头和控制室的测量数据，来自约克大学（Apache 2.0）、Meta Reality Labs 和柏林工业大学（CC BY 4.0）、科隆工业大学（CC BY-SA 3.0，改动后的文件沿用同一许可）以及 MIT。详见 [spatial/CREDITS.txt](https://github.com/masa17188/hqplayer-remote/blob/main/spatial/CREDITS.txt)。
- 耳机 EQ：[OPRA](https://github.com/opra-project/OPRA)，CC BY-SA 4.0，第一次打开耳机列表时下载。
- `vst/`：模拟味工坊本身也是 MIT 许可。下载包里带有别人的插件和程序库：Airwindows Consolidated、CHOW Tape Model 和 pedalboard（GPL-3.0）、ZL Equalizer 2（AGPL-3.0）、numpy（BSD）。版本、源代码地址和照片作者见 [vst/THIRD-PARTY.txt](vst/THIRD-PARTY.txt)、[vst/photos/CREDITS.txt](vst/photos/CREDITS.txt)。VST 是 Steinberg Media Technologies GmbH 的商标。
- `fonts/`：许可见该文件夹（SIL Open Font License）。
- `roon-ext/`：使用 Roon Labs 的 Roon API 组件（Apache 2.0），以及它们依赖的 `ws` 和 `node-uuid`（MIT）。
- 下载包里带有原版的 [Python](https://www.python.org) 3.13.17（PSF 许可）和 [Node.js](https://nodejs.org) 26.13.1（MIT 等许可），许可全文在 `runtime/` 里。
- 滤波器的名称和评分参考 Signalyst 的 HQPlayer 6 手册，用作者自己的话写成。
