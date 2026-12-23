# HQP Remote · HQPlayer 手机遥控器

[English](https://github.com/masa17188/hqplayer-remote/blob/main/README.md) · **中文**

非官方的 **HQPlayer 手机遥控器**：切换系统和卷积、按听感选滤波器、调音色、盲听对比、浏览 **Roon** 曲库、关电脑。手机用浏览器打开就行，控制 Windows 电脑上的 **HQPlayer Desktop**；安卓 App 可装可不装。

**[下载](https://github.com/masa17188/hqplayer-remote/releases/latest)** · **[带截图的说明书（PDF）](https://github.com/masa17188/hqplayer-remote/blob/main/docs/HQP-Remote-Manual-v1.1.0-EN-ZH.pdf)**（中文从第 31 页开始）

![HQP Remote：播放界面、切换卷积、Roon 曲库](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/zh/1-play.jpg)

版本 1.1.0 · 作者 [Marcus17](https://github.com/masa17188)，多伦多 · [MIT 许可](https://github.com/masa17188/hqplayer-remote/blob/main/LICENSE)；部分数据文件有各自的许可，见[致谢和许可](#致谢和许可)

> 非官方软件，与 Signalyst、Roon Labs 及文中提到的其他公司没有关系。名称和商标归各自所有者。

## 能做什么
- **正在播放**：封面、播放控制、进度、音量，还有一条用大白话写的信号链：音源、音色、滤波器、调制器、解码器。处理速度、切趾计数和削波随时可见。
- **系统**：保存的配置变成按钮，按系统分组（音箱、耳机……）。配置里有多套卷积或交叉馈送时，可以不重启直接切换。
- **播放设置**：PCM / SDM、输出倍率、听感方案；所有滤波器和调制器都有看得懂的名字、官方手册的评分，以及在**你这台电脑**上实测的速度。
- **音色 EQ**：15 种音乐和录音类型，每种三档；六个旋钮的"大师曲线"；空间效果、老录音修复、深夜响度。全部不用重启。
- **耳机曲线校准**：开源 OPRA 库里的 6000 多款耳机，也可以导入自己的 EQ。
- **传奇之耳**：借著名人工头的耳朵听音乐，或者坐到德国广播电台的控制室里。
- **盲听对比**：卷积、EQ、滤波器、调制器、PCM 和 DSD 都能做 A/B、盲听和 ABX。断音时间一样、响度对齐、循环同一段，结果按统计概率如实说明。
- **Roon**（可选）：队列、曲库、搜索、歌单、试音曲、播放记录。
- **定时、场景和电源**：睡眠定时、每周定时、一键场景、睡眠 / 重启 / 关机、节能开关。
- 四种外观（科学HIFI、金装脑放、香槟金、白玉银），中英文界面。

## 截图

![播放设置：DSD 倍率、听感方案、滤波微调和实测速度](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/zh/2-filters.jpg)

![音色 EQ 预设、大师曲线和耳机库](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/zh/3-tone.jpg)

![传奇之耳、空间音效、录音修复和聆听方式](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/zh/4-ears.jpg)

![A/B、盲听、ABX 和电脑电源](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/zh/5-compare.jpg)

## 需要什么
| | |
|---|---|
| 电脑 | Windows 10 或 11（64 位），装有 **HQPlayer Desktop 5 或 6**（在 Windows 11 + 6.4.2 上开发和测试） |
| 手机 | 任何较新的浏览器，和电脑在同一个网络 |
| Roon 功能（可选） | 同一网络里有 Roon 服务器 |
| 手机开机（可选） | Releases 里的安卓 App、网络唤醒，电脑用网线连接 |

下载包自带 Python 和 Node.js，不用另外安装。

## 安装
1. 从 [Releases](https://github.com/masa17188/hqplayer-remote/releases/latest) 下载 **HQP-Remote-v1.1.0.zip**，解压到固定位置，比如 `D:\HQP-Remote`。
2. 双击 **install.bat**，Windows 询问时点**是**，这样手机才能连上（只允许家里的网络）。服务会马上启动，以后也随 Windows 启动。
3. **用手机扫描**浏览器里自动打开的二维码，再把页面添加到主屏幕。

![三步装好](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/zh/0-install.jpg)

装好以后，各做一次：
- HQPlayer 里至少要有一套保存的配置：**File → Export settings…**，存到它打开的 `cfgs` 文件夹。
- 用 Roon 的话：在 Roon → **设置 → 扩展** 里启用 "HQP Remote"。
- 在手机上打开 **音色 EQ**，点 **加上 EQ**。它会先备份你的配置，再加入 EQ 并重启 HQPlayer。

如果 Windows 提示“未知发布者”（程序没有购买数字签名）：点**运行**，或**更多信息 → 仍要运行**。想再看二维码，在电脑上打开 `http://127.0.0.1:8765/start`。

**升级**：先双击 uninstall.bat（只是停止程序，你的设置会保留），把新版解压覆盖旧文件夹，再双击 install.bat。1.0.x 时写在 `config.json` 的 `"eq"` 里的预设不再使用，由新的内置预设代替。

**用 git 克隆的**：需要自己安装 Python 3.8 或更高版本（[python.org](https://www.python.org/downloads/)）。想用 Roon 功能，还要装 [Node.js](https://nodejs.org)，并在 `roon-ext` 里运行 `npm install`。

## 使用前了解
- **换配置会重启 HQPlayer**（10～20 秒）。HQPlayer 只接受官方客户端发来的"载入配置"命令，所以本程序用的是和 *File → Import settings* 一样的办法。在同一套配置里换滤波器、倍率、EQ 和卷积都不用重启，只会短暂断音。
- HQPlayer 自带的简单 **Convolution** 页面不能和 EQ 一起用。请把卷积文件放到 **Matrix** 里（左到左、右到右）。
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
| `allow_power` | `false`：不显示睡眠、重启、关机 |
| `full_speed` | `false`：不把 HQPlayer 放到快核上 |
| `eq_skip` | 不加 EQ 的矩阵配置名，比如测量用的那套 |
| `eq_headphone` | 带卷积、但其实是接耳机的矩阵配置名 |
| `roon` | `false`：关闭 Roon 部分 |
| `roon_core` | 留空表示自动查找；也可以写地址，如 `"192.168.1.10:9330"` |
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
- 不会上传任何内容。只有两件你主动要求的事会联网：下载耳机库（约 13 MB，来自 GitHub 上的 OPRA 项目），以及"更新滤波器资料"（从本仓库下载一个小文件）。
- 添加 EQ 之前，会把 HQPlayer 的设置和配置复制到其设置文件夹里的 `backup-eq-<日期>`。

## 安卓 App（可选）
Releases 里的 `HQPRemote-v1.0.1.apk` 显示同样的页面，并加上网页做不到的事：给电脑开机（网络唤醒）、下拉菜单里的快捷开关，以及削波、解码器断开、速度不够时的通知。源代码在 `android/`。

## 卸载
双击 **uninstall.bat**，再删除文件夹。要把 EQ 从配置里去掉，请先关闭 HQPlayer，再把 `backup-eq-<日期>` 里的文件复制回去。

## 致谢和许可
- 程序：MIT，© Marcus17。
- `spatial/`：人工头和控制室的测量数据，来自约克大学（Apache 2.0）、Meta Reality Labs 和柏林工业大学（CC BY 4.0）、科隆工业大学（CC BY-SA 3.0，改动后的文件沿用同一许可）以及 MIT。详见 [spatial/CREDITS.txt](https://github.com/masa17188/hqplayer-remote/blob/main/spatial/CREDITS.txt)。
- 耳机 EQ：[OPRA](https://github.com/opra-project/OPRA)，CC BY-SA 4.0，第一次打开耳机列表时下载。
- `fonts/`：许可见该文件夹（SIL Open Font License）。
- `roon-ext/`：使用 Roon Labs 的 Roon API 组件（Apache 2.0），以及它们依赖的 `ws` 和 `node-uuid`（MIT）。
- 下载包里带有原版的 [Python](https://www.python.org) 3.13.17（PSF 许可）和 [Node.js](https://nodejs.org) 26.13.1（MIT 等许可），许可全文在 `runtime/` 里。
- 滤波器的名称和评分参考 Signalyst 的 HQPlayer 6 手册，用作者自己的话写成。
