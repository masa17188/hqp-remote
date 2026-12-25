# HQP Remote · Maestro Console for HQPlayer

**English** · [中文](https://github.com/masa17188/hqplayer-remote/blob/main/README.zh-CN.md)

An unofficial **HQPlayer remote control** for your phone. Switch systems and convolutions, choose filters by how they sound, shape the tone, compare in a blind test, browse **Roon** and switch the PC off. It runs in the phone's browser and controls **HQPlayer Desktop** on Windows; nothing has to be installed on the phone. An Android app is optional.

**[Download](https://github.com/masa17188/hqplayer-remote/releases/latest)** · **[Manual with screenshots (PDF)](https://github.com/masa17188/hqplayer-remote/blob/main/docs/HQP-Remote-Manual-v1.2.0-EN-ZH.pdf)** (written for 1.2.0; phone casting is explained [below](#phone-casting-qq-music-bilibili-and-other-dlna-apps))

![HQP Remote: now playing, convolution switching and the Roon library](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/en/1-play.jpg)

Version 1.2.3 · by [Marcus17](https://github.com/masa17188), Toronto · [MIT licence](https://github.com/masa17188/hqplayer-remote/blob/main/LICENSE); some data files have their own licences, see [Credits](#credits-and-licences)

> Not affiliated with Signalyst, Roon Labs or any other company named here. All names and trademarks belong to their owners.

## What it does
- **Now playing**: cover, transport, position, volume, and the signal chain in plain words: source, tone, filter, modulator, DAC. Processing speed, apodizing counter and clips are always visible.
- **Systems**: your saved profiles as buttons, grouped by system (speakers, headphones …), with live convolution switching and cross-feed strength where your profile has them.
- **Playback settings**: PCM / SDM, output rate, listening plans, and every filter and modulator with a readable name, the manual's rating and the speed measured on *your* PC.
- **Tone EQ**: 15 kinds of music and recordings in three strengths, a Master Curve with six knobs, space effects, fixes for old recordings, night loudness. No restart.
- **Analog Workshop** (new in 1.2): live VST effects in front of HQPlayer, for Roon and for songs cast from a phone. Tubes, tape, vinyl, a gramophone and dynamic correction, with level matching and a blind test. See [below](#analog-workshop-live-vst-effects).
- **Phone casting** (new in 1.2.1): songs from QQ Music, Bilibili and other DLNA apps play through HQPlayer, and the page shows what the file really is. See [below](#phone-casting-qq-music-bilibili-and-other-dlna-apps).
- **Headphone calibration**: more than 6000 headphones from the open OPRA library, or your own EQ text.
- **Legendary Ears**: hear music with the ears of well-known dummy heads, or from the chair of a broadcaster's control room.
- **Compare**: A/B, blind test and ABX for convolutions, EQ, filters, modulators, PCM against DSD. Equal gaps, a repeated passage and an honest statistical result. Loudness is matched for EQ and for PCM against DSD, not for convolutions.
- **Roon** (optional): queue, library, search, playlists, test tracks and a listening history.
- **Timers, scenes and PC power**: sleep timer, weekly timers, one-tap scenes, sleep / restart / shut down, energy saver.
- Four looks (Scientific HiFi, Gold & Marble, Champagne, Jade & Silver), English and Chinese.

## New in 1.2.3 and 1.2.2
- **HQPlayer could refuse to start** (its window opened, but the engine did not) while HQP Remote was running, on PCs where Windows hands out port numbers from 1024 upwards. HQP Remote no longer takes HQPlayer's port. (1.2.3)
- **Add EQ** no longer needs a matrix that was set up in HQPlayer before: if you never opened HQPlayer's Matrix window, or ticked simple convolution without a file, it used to refuse. Now one tap is enough.
- A song cast from the phone through the Analog Workshop could fail to start if the casting helper had restarted while the song before was paused. Fixed.

## New in 1.2.1, and using it without Roon
Roon is optional. Without it, music comes from your phone (casting) or from HQPlayer's own playlist. For HQPlayer's own playlist the page shows title and progress and all sound settings work, but it has no play or pause buttons: start and stop the music in HQPlayer on the PC. Queue, library, search, playlists, test tracks, the listening history and repeating a passage need Roon.

<a href="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/whats-new-1.2.1-en.jpg"><img src="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/whats-new-1.2.1-en.jpg" width="49%" alt="What is new in HQP Remote 1.2.1: phone casting, now playing, source file, Analog Workshop for cast songs"></a> <a href="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/without-roon-en.jpg"><img src="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/without-roon-en.jpg" width="49%" alt="HQP Remote without Roon: phone casting or the playlist of HQPlayer, and every function that works without Roon"></a>

## Screenshots

![HQPlayer filter and modulator settings: DSD rate, listening plans, filter fine-tuning with measured speed](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/en/2-filters.jpg)

![Tone EQ presets, Master Curve and the headphone EQ library](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/en/3-tone.jpg)

![Legendary Ears, space effects, recording fixes and listening style](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/en/4-ears.jpg)

![A/B, blind and ABX tests, and PC power](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/en/5-compare.jpg)

![Analog Workshop: tubes, tape, vinyl and dynamic EQ as live VST effects for HQPlayer and Roon](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/en/6-workshop.jpg)

## Requirements
| | |
|---|---|
| PC | Windows 10 or 11 (64-bit) with **HQPlayer Desktop 5 or 6** (developed and tested with 6.3.1 on Windows 11) |
| Phone | any current browser, on the same network as the PC |
| Roon functions (optional) | a Roon server in the same network |
| Phone casting (optional) | HQPlayer Desktop 6; **ffmpeg** for AAC songs, videos and the file check |
| Analog Workshop (optional) | Roon with "Squeezebox Support" switched on, or phone casting; HQPlayer and HQP Remote on the same PC |
| Power-on from the phone (optional) | the Android app from Releases, Wake-on-LAN and a wired PC |

Python and Node.js come with the download; apart from the optional ffmpeg nothing else has to be installed.

## Install
1. Download **HQP-Remote-v1.2.3.zip** from [Releases](https://github.com/masa17188/hqplayer-remote/releases/latest) and unpack it to a permanent place, e.g. `D:\HQP-Remote`.
2. Double-click **install.bat** and choose **Yes** when Windows asks. That lets your phone connect, in your home network only. The service starts, and from now on it starts with Windows.
3. **Scan the QR code** that opens in the browser with your phone, then add the page to the home screen.

![Installation in three steps](https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/screenshots/en/0-install.jpg)

Once after that:
- HQPlayer needs at least one saved profile: **File → Export settings…**, into the `cfgs` folder it opens.
- Roon: **Settings → Extensions** → enable "HQP Remote".
- Open **Tone EQ** on the phone and tap **Add EQ**. You don't have to set up HQPlayer's Matrix first. It backs up your profiles, adds the EQ and restarts HQPlayer.

If Windows warns about an unknown publisher (the program is not signed): **Run**, or **More info → Run anyway**. The QR code page stays at `http://127.0.0.1:8765/start` on the PC.

**Updating**: double-click uninstall.bat (it stops the program, your settings stay), unpack the new version over the old folder and double-click install.bat. Presets that you defined under `"eq"` in `config.json` for 1.0.x are no longer used; the built-in ones replace them.

The whole installation on one page (A4, also for printing):

<a href="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/install-guide-en.jpg"><img src="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/install-guide-en.jpg" width="70%" alt="Installation guide for HQP Remote on one page: three steps, what to do once in HQPlayer and Roon, Analog Workshop, updating"></a>

**From a git clone**: you need Python 3.8 or newer from [python.org](https://www.python.org/downloads/). For the Roon functions also [Node.js](https://nodejs.org), and `npm install` in `roon-ext`.

## Analog Workshop: live VST effects
The EQ and convolution in HQPlayer are fixed curves. VST plugins can react to the music: harmonics that grow with the level, tape saturation, a treble cut that only acts while a violin is harsh. HQPlayer cannot load VST plugins, so the workshop does it in front of HQPlayer:

`Roon → zone "VST" → Analog Workshop → HQPlayer (your EQ, convolution, upsampling) → DAC`

`Phone app → HQPlayer Phone → Analog Workshop → HQPlayer → DAC`

<a href="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/analog-workshop-1.jpg"><img src="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/analog-workshop-1.jpg" width="49%" alt="Poster: the Analog Workshop for HQPlayer, signal path, four stations and six recommended sets"></a> <a href="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/analog-workshop-2.jpg"><img src="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/analog-workshop-2.jpg" width="49%" alt="Poster: tube, tape, vinyl and dynamic EQ controls, blind test and combining effects on the phone"></a>

Everything it needs is in the download. Open **Analog Workshop** on the phone, start it, then once in Roon:
1. **Settings → Setup**: switch **Enable Squeezebox Support** to Yes.
2. **Settings → Audio**: find **HQP Remote**, enable it and name it **VST**.
3. Choose the zone **VST** and play something. Your usual HQPlayer zone still plays without the workshop.

Only casting from a phone? Then skip these three steps: with [phone casting](#phone-casting-qq-music-bilibili-and-other-dlna-apps) on and an effect switched on, the songs you cast pass through the workshop by themselves.

| Station | Included, ready to use | Free, from the author's website |
|---|---|---|
| Tubes | single-ended and push-pull (Airwindows), response of a 300B amplifier | Klanghelm IVGI, Voxengo Tube Amp, moenium Tube Simulator, TesslaSE mkIII |
| Tape | clean tape (Airwindows ToTape), a real recorder (CHOW Tape Model) | FerricTDS mkIII |
| Fun | vinyl, early digital (Airwindows), gramophone (after Gramophony) | |
| Correction | dynamic EQ (ZL Equalizer 2) | TDR Nova, TDR Kotelnikov, MJUC jr. |

- The free plugins on the right are not open source, so they cannot be included. Install the 64-bit VST3 version; it appears on the page within about 15 seconds.
- One effect per station. Start with a recommended set, then use the big knob or open all of a plugin's controls. Save your own sets.
- **Level match** keeps effects from winning just because they are louder. The **blind test** tells you whether you really hear the difference.
- With everything off the music data is untouched, only 3 dB lower to leave headroom.
- Roon sends this zone PCM up to 192 kHz; higher rates and DSD are converted by Roon first. For bit-perfect DSD use your usual HQPlayer zone.
- Changes are heard after about 2–3 seconds, and the workshop needs roughly 350 MB of memory. It opens no port to the network. It is off until you start it; "Stop the workshop" switches it off again.
- The dynamic EQ needs a processor with AVX2 (most from 2014 on).

## Phone casting: QQ Music, Bilibili and other DLNA apps
Tap the cast button in a music app on your phone, choose **HQPlayer Phone**, and the song plays through HQPlayer with your EQ, convolution and upsampling.

HQPlayer has a DLNA renderer of its own. Some phone apps describe their songs incompletely, though (QQ Music, for example, labels FLAC files as Ogg), and HQPlayer then refuses them. HQP Remote puts the description right and hands the song on.

**Switch it on**: on the page, open **PC power** → **Phone casting**. It is off until you do.

- **Now playing** shows title, cover and progress of the cast song, with pause, seek, "from the beginning" and "next".
- **Source file**: tap the row under the song. It shows the real format, whether the FLAC checksum is right, dynamics (DR), loudness, true peak and headroom, and whether the treble looks like a lossy or upsampled file. That last point is a hint, not proof: a good AAC file or a high variable bit rate cannot be recognised.
- **The app decides about the quality.** In our tests QQ Music sent mostly FLAC, up to 24-bit/48 kHz. NetEase Cloud Music always sent 320k MP3, whatever quality was chosen in the app.
- FLAC, MP3 and WAV are passed on unchanged while no effect of the Analog Workshop is on. AAC songs and videos have to be converted to WAV, and "Source file" has to decode the song; both need **ffmpeg**, which is not included. Install it with `winget install Gyan.FFmpeg`. Without it, FLAC and MP3 still play, but only their format is shown.
- **Volume**: a phone can turn it down, and up again only to the level you set on the page. While Roon is playing, stop and volume from the phone are ignored.
- "Next" is quick with QQ Music. Other apps may first wait for the end of the song.
- **With the Analog Workshop**: while it runs and an effect is on, cast songs go through it, then through HQPlayer as usual. Title, progress, pause, seek and "next" work as before. You can switch an effect on in the middle of a song; after a few seconds and a short gap it goes on with the effect. Songs start up to about a second later, a jump takes about a second, and everything is 3 dB lower to leave headroom. FLAC, MP3 and WAV need no ffmpeg for this. Live programmes, and without ffmpeg also multichannel files, play as they are, without effects.
- The phone and Roon share one set of effects; whichever started last is heard.
- Tested with HQPlayer Desktop 6.3.1 and the Android apps of QQ Music, Bilibili and NetEase Cloud Music. Not tested with HQPlayer 5 or iPhones.
- It uses TCP port 18019 and UDP port 1900, in the home network only. The PIN does not cover it: while it is on, anyone in your Wi-Fi can cast.

## Good to know
- **Changing the profile restarts HQPlayer** (10–20 s). HQPlayer accepts the "load configuration" command only from Signalyst's own client, so HQP Remote does the same as *File → Import settings*. Filters, rates, EQ and convolutions inside a profile change without a restart; the sound only drops out for a moment.
- Convolution files in HQPlayer's simple **Convolution** window cannot be combined with the EQ. Put them under **Matrix** (left to left, right to right) instead.
- Speeds are measured while you listen, so a filter shows "not measured" until it has played for about 20 seconds.
- The page changes HQPlayer's settings for real. It asks first before a large volume step, before stopping the music and before switching the PC off.

## config.json
Created from `config.example.json` by the installer. Run install.bat again after editing. Everything has a sensible default; `groups` is worth a look if you have several systems.

| Key | Meaning |
|---|---|
| `port` | port of the web page (8765) |
| `pin` | optional PIN; the phone asks for it once |
| `lan_only` | `true`: only devices in private networks may connect |
| `hqplayer_exe`, `settings_dir` | empty = found automatically |
| `control_port` | HQPlayer's control port (4321) |
| `cast_port` | port of phone casting (18019) |
| `allow_power` | `false` hides sleep, restart and shut down |
| `full_speed` | `false`: never move HQPlayer to the fast cores |
| `eq_skip` | names of matrix profiles that must stay without EQ, e.g. one for measurements |
| `eq_headphone` | matrix profiles with a convolution that are for headphones all the same |
| `roon` | `false` switches the Roon part off |
| `roon_core` | empty = search; or an address such as `"192.168.1.10:9330"` |
| `vst3_folder` | empty = Windows' usual VST3 folders |
| `groups` | empty = grouped by the first part of the name. Or your own, see below |

```json
"groups": [
  { "prefix": "Speakers-", "title": "Living room · Network DAC", "kind": "speakers",
    "naa": "192.168.1.50",
    "variants": ["Standard", "Night"],
    "variant_title": "Convolution (room correction)",
    "variant_labels": { "Standard": "Standard", "Night": "Low volume" },
    "variant_notes":  { "Night": "About 2 dB more bass" },
    "variant_matrix": { "Standard": "Room Standard", "Night": "Room Night" } },
  { "prefix": "Headphones-", "title": "Headphones · Desk DAC", "kind": "headphones",
    "matrix_steps": { "label": "Cross-feed", "steps": [
      { "label": "Off",    "matrix": "HP" },
      { "label": "Medium", "matrix": "HP Crossfeed" } ] } }
]
```

- `prefix`: profiles whose names begin like this belong to the system. ★ at the end of a name is shown as a rating.
- `naa`: address of the network bridge; the page shows whether it is online.
- `variants`: endings of the profile names (`Speakers-DSD512-Night`). They share one set of buttons.
- `variant_matrix`: the HQPlayer matrix profile of each variant. If the loaded profile has it, the convolution changes live.
- `matrix_steps`: a row of buttons for steps of one effect, each with its matrix profile. The first is "off".

## Safety and privacy
- Only devices in your home network can connect. Do not forward the port to the internet; set a `pin` if others use your Wi-Fi.
- Nothing is sent anywhere. The service goes online only for two things you ask for: the headphone library (about 13 MB, from the OPRA project on GitHub) and "Update filter descriptions" (one small file from this repository). While phone casting is on, it also loads the songs from the addresses that your phone app sends.
- Before the EQ is added, HQPlayer's settings and profiles are copied to `backup-eq-<date>` in HQPlayer's settings folder.

## Android app (optional)
`HQPRemote-v1.0.1.apk` under Releases shows the same page and adds what a web page cannot do: power the PC on (Wake-on-LAN), a quick-settings tile and notifications for clipping, a lost DAC or too little speed. The source is in `android/`.

## Uninstall
Double-click **uninstall.bat**, then delete the folder. To take the EQ out of your profiles, copy the files from `backup-eq-<date>` back while HQPlayer is closed.

## Thank you, Jussi Laako
HQP Remote only exists because of [HQPlayer](https://www.signalyst.com) by Jussi Laako (Signalyst), a truly great piece of software. This project is independent and not affiliated with Signalyst.

<a href="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/christmas-2026.jpg"><img src="https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/docs/posters/christmas-2026.jpg" width="60%" alt="Christmas poster 2026: HQP Remote 1.2.0, how the music travels from Roon through the Analog Workshop and HQPlayer to the DAC, and how to install it"></a>

## Credits and licences
- Program: MIT, © Marcus17.
- `spatial/`: measurements of dummy heads and control rooms by the University of York (Apache 2.0), Meta Reality Labs and TU Berlin (CC BY 4.0), TH Köln (CC BY-SA 3.0; the changed files stay under CC BY-SA 3.0) and MIT. Details in [spatial/CREDITS.txt](spatial/CREDITS.txt).
- Headphone EQ: [OPRA](https://github.com/opra-project/OPRA), CC BY-SA 4.0, downloaded when you first open the headphone list.
- `vst/`: the Analog Workshop is MIT too. The release zip brings plugins and libraries by others: Airwindows Consolidated, CHOW Tape Model and pedalboard (GPL-3.0), ZL Equalizer 2 (AGPL-3.0), numpy (BSD). Versions, source code and photo credits: [vst/THIRD-PARTY.txt](vst/THIRD-PARTY.txt), [vst/photos/CREDITS.txt](vst/photos/CREDITS.txt). VST is a trademark of Steinberg Media Technologies GmbH.
- `fonts/`: see the licence files in that folder (SIL Open Font License).
- `roon-ext/`: uses the Roon API packages by Roon Labs (Apache 2.0) and their dependencies `ws` and `node-uuid` (MIT).
- The release zip contains unchanged copies of [Python](https://www.python.org) 3.13.17 (PSF licence) and [Node.js](https://nodejs.org) 26.13.1 (MIT and others); their licences are in `runtime/`.
- The filter names and ratings follow the HQPlayer 6 manual by Signalyst, in the author's own words.
