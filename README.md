# HQP Remote — 手机切换 HQPlayer 配置 / Phone remote for HQPlayer profiles

用手机浏览器切换 HQPlayer Desktop（Windows）里保存的配置。不用装 App（另有可选的安卓 App 用来开机），不用装第三方库。
Switch saved HQPlayer Desktop (Windows) profiles from your phone's browser. No app needed (an optional Android app adds power-on), no extra libraries.

作者 / Author：**Marcus17** · Toronto · https://github.com/masa17188
许可 / License：MIT（见 LICENSE） · 版本 / Version：1.0.1

> 非 Signalyst 官方软件。HQPlayer 是 Signalyst 的商标。
> Not affiliated with Signalyst. HQPlayer is a trademark of Signalyst.

---

## 中文

### 需要什么
- Windows 电脑上装了 **HQPlayer Desktop 5 或 6**。
- 在 HQPlayer 里已经存好配置：**File → Export settings…**，保存到它默认打开的 `cfgs` 文件夹。
- **Python 3.8 或更高版本**（[python.org](https://www.python.org/downloads/)，安装时勾选 "Add python.exe to PATH"）。
- 手机和电脑连同一个 WiFi。

### 安装
1. 把整个文件夹放到一个固定的位置，比如 `D:\HQP-Remote`。安装后不要再移动它。
2. 双击 **install.bat**。它会：
   - 设置开机自动运行，在后台运行，不会弹出窗口；
   - 立刻启动遥控服务；
   - 询问是否让 Windows 防火墙放行局域网访问。选 Y，再在弹窗里点"是"。
3. 窗口最后会显示网址，比如 `http://192.168.1.20:8765`。用手机浏览器打开它，再选择"添加到主屏幕"。

### 怎么用
- 页面上半部分：当前配置、输出格式、播放状态、音量 ＋／−。
- 页面下半部分：你的配置按钮。名字里开头相同的配置会自动排成一组，名字里的 ★ 会单独显示。
- **播放设置**（点开折叠栏）：可以切换 跟随音源 / PCM / SDM，并选择 1x 滤波器、Nx 滤波器、调制器（PCM 模式下是噪声整形）和输出采样率。改动立即生效，不用重启 HQPlayer，也不会改动已保存的配置；再点一次配置按钮就恢复。播放中修改，声音会短暂中断。
- 点配置按钮就会切换。**每次切换 HQPlayer 都会重启（约 10–20 秒），会打断正在播放的音乐。** 播放中切换会先弹窗确认。切换完在 Roon 或播放器里按一下播放就能继续。

### 为什么切换要重启 HQPlayer
HQPlayer 5/6 只接受 Signalyst 官方客户端（带加密验证）发来的"切换配置"命令。本程序会先试一次这个命令，被拒绝后改用和 **File → Import settings** 一样的办法：
1. 正常关闭 HQPlayer；
2. 用选中的配置替换当前设置（原设置先备份为 `settings.xml.remote-bak`）；
3. 重新打开 HQPlayer。

### 设置（config.json）
安装时会根据 `config.example.json` 生成 `config.json`。改完以后，重新运行一次 install.bat 生效。

| 项 | 说明 |
|---|---|
| `port` | 网页端口，默认 8765 |
| `pin` | PIN 码。留空表示不用 PIN；填了以后，手机第一次打开会要求输入 |
| `lan_only` | `true` 表示只允许家里局域网的设备访问 |
| `hqplayer_exe` | 留空表示自动查找；找不到时，填 `HQPlayer6Desktop.exe` 的完整路径 |
| `settings_dir` | 留空表示用默认位置 `%LOCALAPPDATA%\HQPlayer` |
| `groups` | 留空表示自动分组。也可以自己定，见下面 |

自定义分组示例：

```json
"groups": [
  { "prefix": "Speakers-", "title": "客厅音箱",
    "variants": ["Normal", "Night"], "variant_labels": { "Normal": "标准", "Night": "夜间" } },
  { "prefix": "HP-", "title": "耳机" }
]
```

分组里还可以加：`"naa": "网桥IP"`（显示网桥在线/离线，离线时按钮变灰）；`"variant_matrix": { "Normal": "矩阵配置名", ... }`（如果当前配置里同时存了这几个矩阵配置，点切换条会直接换卷积，不重启 HQPlayer）。

还有：正在播放的曲目和削波提示、音量滑块和静音、场景（保存/一键应用"配置+滤波器+调制器+采样率"）、定时切换（每天定时切配置/场景/卷积）、电脑睡眠和关机（`allow_power` 可关闭）。

`variants` 的作用：名字以 `-Normal`、`-Night` 结尾的配置，会合并成同一组按钮，上面加一个切换条。

切换条可以放任意多个选项，放不下时自动换行（比如 7 种卷积对比）。只要当前配置里存了对应的矩阵配置，任何一个选项都能不重启直接切换。

#### 播放控制和定时
- **启动 / 关闭 HQPlayer**：HQPlayer 没运行时显示"启动"按钮，配置按钮也能直接用来启动。解码器没开机导致启动失败时，会等解码器接上 USB 后自动再启动（最多等 15 分钟）。
- **实时播放速率**：点"⏱ 实时播放速率（10 秒）"，每秒读一次 HQPlayer 的处理速度（几倍实时）和输出缓冲，最后给出最低值和平均值。接近 1× 就会断音。
- **分组滑块**：分组里加 `"matrix_steps": { "label": "交叉馈送", "steps": [ { "label": "关", "matrix": "矩阵配置名A" }, { "label": "标准", "matrix": "矩阵配置名B" }, ... ] }`，分组标题下面会出现一个分档滑块，拖到哪一档就切到对应的矩阵配置，不重启（适合耳机交叉馈送的强弱）。第一档当作"关"。选的档位会记住，下次加载这组配置时自动恢复。只有开/关两档时也可以写成 `"matrix_toggle": { "label": ..., "off": ..., "on": ... }`。
- **电源**：关机、重启前先停止播放、正常关闭 HQPlayer（手机上切换过的卷积会被保存），再倒计时 15 秒；倒计时显示在页面顶部，可以取消。点"睡眠"后如果电脑 45 秒内没睡下去，页面会提示。
- **定时任务**：新增倒计时（睡眠定时，到点停止播放 / 睡眠 / 关机）；按时间执行的任务可以选星期几，动作多了设定音量、停止播放、启动/关闭 HQPlayer、睡眠、关机；"正在播放时"可选照常执行、跳过、等播放停止后再执行；列表显示下次执行时间，可以修改。

#### 对比、开机和提醒
- **盲听对比**：可以比较卷积（当前配置里存了 2 个以上矩阵配置时）、EQ 预设，或**滤波器 + 调制器组合**：
  - 比较滤波：A、B 各选 1x 滤波器、Nx 滤波器和调制器（PCM 模式下是噪声整形），只改其中一项就是单独比较那一项。播放中直接切换，不重启 HQPlayer。HQPlayer 每次设置都会重新初始化（即使值没变），所以每次切换的断音一样，不会泄露答案；盲听期间页面不显示正在用的滤波器和调制器。较重的组合先用"实时播放速率"测一下，低于 1.1× 会断音。
  - A/B：选两个，用两个大按钮来回切，不重启。
  - 盲听：A、B 每轮随机叫做 X 和 Y。两个都听过才能选；选完马上揭晓。结束时显示每边几票，以及"随便选也能出现这么一边倒"的概率（二项检验）：低于 5% 才说明真的听得出差别。可以选择改用胜出的那个，或恢复测试前的。最近 20 次结果保存在 `blind_results.json`。
- **开机后自动启动 HQPlayer**（"电脑电源"里设置）：用 App 开机时启动（默认）/ 每次开机都启动 / 不启动，可以指定用哪套配置（默认用上次的）。需要 Windows 自动登录，遥控服务才会在开机后运行。
- **问题提醒**：服务每 5 秒看一次 HQPlayer，遇到削波（每首歌提醒一次）、处理速度连续 3 次低于 1.1× 实时、网桥上的解码器断开超过 20 秒、在等解码器开机、定时任务失败，就记一条提醒。手机 App 通过 `GET /api/alerts?since=<上次的编号>&boot=<boot>` 读取并弹通知。
- **安卓 App**（可选，`HQPRemote-v1.0.1.apk`，在 Releases 里下载）：把遥控页面包成 App，并加上网页做不到的三件事：电脑关着时一键**开机 / 唤醒**（网络唤醒）、下拉菜单里的"HQP 开机"快捷开关、出问题时的手机通知。第一次打开会让你填电脑地址（install.bat 显示的那个）和用来开机的网卡 MAC。
  - 开机需要：电脑用**有线网卡**连路由器，BIOS 里打开网络唤醒（Wake on LAN / Power On By PCI-E），Windows 关闭"快速启动"；开机后要自动运行遥控服务，Windows 需要设置成自动登录。
  - 源代码在 `android/`，用 `android/build.ps1` 编译（JDK 17 + Android SDK 35，不需要 Gradle）。自己编译要用自己的签名密钥，见脚本开头的说明。

#### 音色 EQ
- **音色 EQ**：在 config.json 的 `"eq": {"presets": [...]}` 里定义预设，每个预设有 `id`、`label`（名称）、`hint`（适合的音乐）、`process`（HQPlayer 的 IIR 写法，例如 `iir:type=peak;f=7000;q=2;g=-2;p=m`，多段用逗号连接）、`gain`（预留余量，dB）；`"mono": true` 表示左右合成单声道，`"crossmix": 0.25` 表示每个声道混入 25% 的另一侧。页面上的"盲听对比"可以比较卷积，也可以比较 EQ 预设；EQ 盲听会自动调音量补偿预设的余量。卷积切换条可以用 `variant_title` 加标题、`variant_notes` 给每套写说明。`id` 为空的那个是"原声"。
- 用 **make_eq.py** 给配置文件生成 EQ 副本：每个指定的矩阵配置复制一份，名字是"`<原名> +<id>`"，在原来的卷积后面接上预设的滤波器。例如：`python make_eq.py --base "My Conv" --skip night "%LOCALAPPDATA%\HQPlayer\cfgs\MyDAC-*.xml"`。可以重复运行（会替换上次生成的）。运行前先备份配置文件；改完要重新加载一次配置，HQPlayer 才会读到新的矩阵配置。
- 页面上的 EQ 选择所有系统共用，切换不重启。切换卷积或交叉馈送时，会自动用同一个 EQ 的副本；当前矩阵配置没有这个副本时显示为不可用，播放原声。场景会一起保存 EQ。
- HQPlayer 没在运行时，状态查询立即返回。

### 卸载
双击 **uninstall.bat**，再把整个文件夹删掉。

### 安全
- 默认只接受局域网内设备的访问。不要把 8765 端口映射到外网。
- 同一个 WiFi 下的任何人都能切换配置，需要防范的话就设置 `pin`。

---

## English

### Requirements
- Windows PC with **HQPlayer Desktop 5 or 6**.
- Profiles saved in HQPlayer via **File → Export settings…** into its default `cfgs` folder.
- **Python 3.8+** ([python.org](https://www.python.org/downloads/), tick "Add python.exe to PATH").
- Phone on the same Wi-Fi as the PC.

### Install
1. Put this folder somewhere permanent, e.g. `D:\HQP-Remote`. Don't move it after installing.
2. Double-click **install.bat**. It:
   - sets the server to start with Windows, in the background with no window;
   - starts the server now;
   - offers to allow LAN access in Windows Firewall. Answer Y, then click Yes in the admin prompt.
3. It prints an address such as `http://192.168.1.20:8765`. Open it on your phone, then choose "Add to Home screen".

### Use
- Top section: current profile, output format, play state, volume ＋／−.
- Below: one button per profile. Profiles whose names start the same are grouped automatically; ★ marks in names are shown separately.
- **Playback settings** (expand the panel): switch Source / PCM / SDM and pick the 1x filter, Nx filter, modulator (dither / noise shaping in PCM mode) and output rate. Changes apply at once without restarting HQPlayer and don't touch saved profiles; tap a profile to go back. Changing while playing briefly interrupts the sound.
- Tap a profile button to switch. **Each switch restarts HQPlayer (about 10–20 s) and stops playback**, so you're asked to confirm while playing. Press play in Roon or your player afterwards.

### Why switching restarts HQPlayer
HQPlayer 5/6 accepts the "load configuration" command only from Signalyst's own authenticated client. HQP Remote tries that command first. When it's refused, it does what **File → Import settings** does:
1. closes HQPlayer normally;
2. puts the chosen profile in place as `settings.xml` (the old one is kept as `settings.xml.remote-bak`);
3. starts HQPlayer again.

### Settings (config.json)
Created from `config.example.json` on install. Run install.bat again after editing.

| Key | Meaning |
|---|---|
| `port` | Web page port (default 8765) |
| `pin` | Optional PIN. Leave empty for no PIN; if set, the phone asks for it the first time |
| `lan_only` | `true` allows only devices on your home network |
| `hqplayer_exe` | Empty = auto-detect; if not found, set the full path to `HQPlayer6Desktop.exe` |
| `settings_dir` | Empty = default `%LOCALAPPDATA%\HQPlayer` |
| `groups` | Empty = automatic grouping, or define your own (example above) |

A group can also have `"naa": "bridge IP"` (shows the bridge online/offline and greys out its buttons when offline) and `"variant_matrix": { "Normal": "matrix profile name", ... }` (if the profile in use holds those matrix profiles, the toggle swaps the convolution live, without restarting HQPlayer).

Also: now playing and clip warnings, a volume slider and mute, scenes (save / apply profile + filters + modulator + rate in one tap), daily timers (load a profile, apply a scene or switch convolution), and PC sleep / shutdown (`allow_power` turns it off).

With `variants`, profiles whose names end in `-Normal` or `-Night` share one set of buttons, with a toggle above them.

The toggle takes any number of options and wraps onto more lines when they do not fit (for example, comparing seven convolutions). Any option whose matrix profile is stored in the current profile switches live, without a restart.

#### Playback control and timers
- **Start / close HQPlayer**: when HQPlayer is not running, a Start button appears and the profile buttons start it too. If it fails because the DAC is off, it starts again by itself once the DAC appears on USB (waits up to 15 minutes).
- **Live processing speed**: "⏱ Live processing speed (10 s)" reads HQPlayer's processing speed (× realtime) and output buffer once a second, then shows the minimum and average. Near 1× the sound drops out.
- **Group slider**: add `"matrix_steps": { "label": "Crossfeed", "steps": [ { "label": "Off", "matrix": "matrix profile A" }, { "label": "Normal", "matrix": "matrix profile B" }, ... ] }` to a group to get a stepped slider under its heading; each step switches to its matrix profile live, without a restart (useful for headphone cross-feed strength). The first step counts as "off". The chosen step is remembered and restored the next time a profile of that group is loaded. For just off/on you can write `"matrix_toggle": { "label": ..., "off": ..., "on": ... }`.
- **Power**: shut down and restart first stop playback and close HQPlayer normally (so a convolution switched from the phone is saved), then count down 15 s; the countdown shows at the top of the page and can be cancelled. If the PC has not gone to sleep within 45 s of "Sleep", the page says so.
- **Timers**: a countdown (sleep timer: stop playback / sleep / shut down when it ends); timed tasks can run on chosen weekdays and can also set the volume, stop playback, start or close HQPlayer, sleep or shut down the PC; "while playing" can run anyway, skip, or wait until playback stops; the list shows the next run and entries can be edited.

#### Comparison, power-on and alerts
- **Compare / blind test**: convolutions (when the current profile holds two or more matrix profiles), EQ presets, or **filter + modulator combinations**:
  - Filters: pick a 1x filter, Nx filter and modulator (noise shaper in PCM mode) for A and for B; change just one of them to compare only that. Switched live, without restarting HQPlayer. HQPlayer reinitializes on every Set command, even to the same value, so every switch drops out the same way and gives nothing away; during a blind test the page hides the filter and modulator in use. Check heavy combinations with the live processing speed first: below 1.1x the sound drops out.
  - A/B: pick two and switch between them with two big buttons, without a restart.
  - Blind: A and B are randomly called X and Y each round. You can pick only after hearing both, and each pick is revealed at once. At the end you see the votes and how likely so one-sided a split is from pure guessing (binomial test); below 5% means you really hear a difference. You can then keep the winner or restore what was in use. The last 20 results are kept in `blind_results.json`.
- **Start HQPlayer after power-on** (under PC power): when the app powers the PC on (default) / after every boot / never, with a chosen profile (default: the last one). Windows must sign in automatically for the remote service to run after a boot.
- **Problem alerts**: the service checks HQPlayer every 5 s and records an alert for clipping (once per track), processing speed under 1.1× realtime three times in a row, a bridge's DAC disconnected for over 20 s, waiting for the DAC, and failed timers. A phone app reads them with `GET /api/alerts?since=<last id>&boot=<boot>` and shows notifications.
- **Android app** (optional, `HQPRemote-v1.0.1.apk` under Releases): wraps the remote page and adds what a web page cannot do: one-tap **power on / wake** for the PC (Wake-on-LAN), an "HQP power on" quick-settings tile, and phone notifications for problems. On first launch it asks for the PC's address (the one install.bat shows) and the MAC of the network card used for waking.
  - Power-on needs: the PC on a **wired** network card, Wake-on-LAN enabled in the BIOS (Wake on LAN / Power On By PCI-E), Windows Fast Startup off; for the remote service to run after power-on, Windows must sign in automatically.
  - Source is in `android/`, built with `android/build.ps1` (JDK 17 + Android SDK 35, no Gradle). Building it yourself needs your own signing key; see the notes at the top of the script.

#### Tone EQ
- **Tone EQ**: define presets in config.json under `"eq": {"presets": [...]}`, each with `id`, `label`, `hint` (suitable music), `process` (HQPlayer IIR syntax such as `iir:type=peak;f=7000;q=2;g=-2;p=m`, sections joined by commas) and `gain` (headroom in dB); `"mono": true` sums left and right, `"crossmix": 0.25` mixes 25% of each channel into the other. The "Compare / blind test" panel compares convolutions or EQ presets; the EQ blind test adjusts the volume to make up for each preset's headroom. `variant_title` and `variant_notes` add a heading and per-convolution notes to the convolution bar. The preset with an empty `id` is "off".
- **make_eq.py** adds EQ copies to profile files: each named matrix profile is copied as "`<name> +<id>`" with the preset's filters after its convolution. Example: `python make_eq.py --base "My Conv" --skip night "%LOCALAPPDATA%\HQPlayer\cfgs\MyDAC-*.xml"`. Re-running replaces earlier copies. Back up first, and load the profile once afterwards so HQPlayer reads the new matrix profiles.
- One EQ choice on the page for all systems, switched without a restart. Switching convolution or cross-feed keeps the EQ by using the matching copy; where none exists the preset shows as unavailable and EQ is off. Scenes save the EQ too.
- The status check answers at once while HQPlayer is closed.

### Uninstall
Double-click **uninstall.bat**, then delete the folder.

### Security
- By default only devices on your home network are allowed. Don't forward port 8765 to the internet.
- Anyone on the same Wi-Fi can switch profiles; set a `pin` if that matters.
