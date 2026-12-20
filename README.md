# sloopsynth

在自己電腦上跑的合成器，聲音來自 [SLOOP 3](https://github.com/isod89/sloop3-fm1)（M-VAVE FM-1 的開源韌體）的合成器引擎。主要給 AI 用：寫一份 JSON 樂譜，得到一個 WAV，拿去當影片配樂。不模擬 FM-1 的面板，也沒有組合鍵：每條音軌用名字叫，每個音色用名字選。

A synth that runs on your computer, with the sound engine of [SLOOP 3](https://github.com/isod89/sloop3-fm1) (the open-source firmware for the M-VAVE FM-1). Made mainly for AI agents: write a JSON score, get a WAV for a video soundtrack. No FM-1 panel, no button combos: tracks have names, sounds are chosen by name.

## 安裝 · Install (macOS)

```sh
xcode-select --install            # C 編譯器（裝過就跳過）· a C compiler, once
git clone --recursive https://github.com/TingyuHuang/sloopsynth
cd sloopsynth
make                              # 編譯引擎 · builds the engine (libsloopsynth)
uv sync                           # Python 環境 · https://docs.astral.sh/uv/
uv run sloopsynth render examples/hello.json -o hello.wav
uv run sloopsynth play hello.wav
```

`uv tool install .` 會把 `sloopsynth` 指令裝到系統裡（安裝時自動 `make`）。

`uv tool install .` puts the `sloopsynth` command on your PATH (it runs `make` itself).

## 用法 · Usage

```sh
sloopsynth sounds              # 194 個原廠音色與鼓組 · every factory sound and kit
sloopsynth sounds PAD          # 篩選 · filter by name, kind or engine
sloopsynth render song.json -o song.wav [--sr 48000] [--bits 24] [--json]
sloopsynth play song.wav       # macOS: afplay
```

## 樂譜 · Score (v0.1)

```json
{
  "tempo": 100, "meter": "4/4", "length": "8bar",
  "tracks": {
    "bass":  { "sound": "BASS GTR", "level": 0.8, "notes": [["1.1", "C2", "1.5b"], ["1.3", "C3", "1b", 0.9]] },
    "keys":  { "sound": "RHODES", "reverb": 0.3, "notes": [["1.1", "E4", "2b"], ["1.1", "G4", "2b"]] },
    "drums": { "sound": "ACOUSTIC", "notes": [["1.1", "kick"], ["1.3", "snare"], ["1.2", "hat"]] }
  }
}
```

- 音符 `[開始, 音高, 長度, 力度]`。開始：`"小節.拍"`（`"1.1"` 是開頭，`"3.2.5"` 是第 3 小節第 2.5 拍）或秒數 `"12.4s"`。長度：`"1.5b"` 拍、`"2bar"` 小節、`"0.3s"` 秒。力度 0–1（或 1–127），預設 0.8。
- A note is `[start, pitch, length, velocity]`. Start: `"bar.beat"` (`"1.1"` is the top, `"3.2.5"` = bar 3, beat 2.5) or seconds `"12.4s"`. Length: `"1.5b"` beats, `"2bar"` bars, `"0.3s"` seconds. Velocity 0–1 (or 1–127), default 0.8.
- 音高 `C4` = 60（中央 C）、`F#2`、`Bb3`，或 MIDI 號碼。鼓：`kick snare hat open pedal clap rim crash ride tom-l tom-h shake conga bell`，或 General MIDI 鼓號（36 = kick）。
- Pitch `C4` = 60 (middle C), `F#2`, `Bb3`, or a MIDI number. Drums: the names above or General MIDI drum notes.
- 音軌最多 8 條。`level` 0–1、`pan` −1 到 1、`reverb` / `delay` / `chorus` 傳送量 0–1。沒寫 `length` 時，音樂結束後多留 2 秒。
- Up to 8 tracks. `level` 0–1, `pan` −1..1, sends `reverb` / `delay` / `chorus` 0–1. Without `length`, 2 s are added after the last note.
- 輸出 24-bit WAV，預設 48 kHz（引擎本身是 44.1 kHz，輸出前重新取樣）。
- Output: 24-bit WAV, 48 kHz by default (the engine runs at 44.1 kHz and is resampled).

## 進度 · Roadmap

- [x] **M1** 引擎能出聲：C 介面、Python 綁定、CLI、音高與時間測試（`uv run pytest`）。約 120–200 倍即時速度。
- [ ] **M2** 樂譜：段落與重複、和弦名稱展開、鼓格子、具名參數（濾波器、包絡、LFO…）、MIDI 讀寫
- [ ] **M3** 給 AI：MCP 伺服器、試聽、聲音分析、影片長度與 hit point、分軌、響度（−16 LUFS）
- [ ] **M4** 本機試聽網頁（選用）

## 怎麼做的 · How it works

`vendor/sloop3-fm1` 是上游原始碼（git submodule，固定在 v3.4.4 `c49c4b9`，原樣不改）。`csrc/sloopsynth.c` 只把它的合成器引擎（`engine/`、`app/preset_data.c`、`app/presets.c`）包成一個小小的 C 介面；韌體、螢幕、按鈕都不包含。`src/sloopsynth/` 是 Python：樂譜解析、時間換算、送音符、重新取樣、寫 WAV。

`vendor/sloop3-fm1` is the upstream source (a submodule pinned at v3.4.4, unchanged). `csrc/sloopsynth.c` wraps only its synth engine in a small C interface: no firmware, screen or buttons. `src/sloopsynth/` is the Python side.

## 授權 · License

GPL-3.0，與 SLOOP 3 相同。SLOOP 3 © isod89。原廠取樣是 CC0（VCSL、VSCO-2 CE、Sonic Pi，見 `vendor/sloop3-fm1/assets/CREDITS-SAMPLES.txt`）。用它做出來的音樂是你的，不受 GPL 限制。這不是 M-VAVE 或 isod89 的官方產品。

GPL-3.0, like SLOOP 3 (© isod89). The factory samples are CC0. Music you make with it is yours. Not an official M-VAVE or isod89 product.
