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

`uv tool install .` puts the `sloopsynth` command on your PATH (it runs `make` itself). Python 3.11+. Video features need ffmpeg (`brew install ffmpeg`).

## 用法 · Usage

```sh
sloopsynth sounds              # 194 個原廠音色與鼓組 · every factory sound and kit
sloopsynth sounds PAD          # 篩選 · filter by name, kind or engine
sloopsynth describe "WARM PAD" # 音色的所有參數：目前的值、範圍、用途 · a sound's parameters [--json]
sloopsynth check song.json     # 只檢查，不產生聲音 · check a score without rendering [--json]
sloopsynth render song.json -o song.wav [--sr 48000] [--bits 24] [--lufs -16|off] [--stems] [--midi song.mid] [--json]
sloopsynth render song.json -o song.wav --video clip.mp4 --mux clip.mp4   # 跟影片一樣長，並輸出一份配好音樂的影片
sloopsynth audition "ACID 303" --notes "C2 C3 Eb2 G2" --param filter.cutoff=400 --play   # 試聽一個音色
sloopsynth analyze song.wav    # 「聽」音檔：響度、峰值、速度、調性、高中低頻比例 · loudness, peaks, tempo, key, bands
sloopsynth fit song.json --video clip.mp4      # 要多快、要幾小節才剛好等於影片長度 · tempo or bars to fit a video
sloopsynth mcp                 # MCP 伺服器（給 Claude 用）· MCP server for AI tools
sloopsynth render song.mid --map "1=bass:BASS GTR,10=drums:ACOUSTIC"   # MIDI 檔直接出聲
sloopsynth midi song.json -o song.mid          # 樂譜 → MIDI（GarageBand 等）
sloopsynth from-midi song.mid -o song.json     # MIDI → 樂譜，可再編輯
sloopsynth play song.wav       # macOS: afplay
```

## 樂譜 · Score (v0.2)

完整範例 · full example: [`examples/sections.json`](examples/sections.json)

```json
{
  "tempo": 110, "meter": "4/4", "key": "C",
  "tracks": {
    "keys":  { "sound": "RHODES", "level": "-5dB", "send.reverb": 0.25 },
    "pad":   { "sound": "WARM PAD", "amp.attack": 400, "amp.release": "1.5s", "filter.cutoff": 900 },
    "bass":  { "sound": "BASS GTR" },
    "drums": { "kit": "ACOUSTIC" }
  },
  "sections": [
    { "name": "A", "chords": "1 57 6m 4 | 1 6m 4 57", "repeat": 2,
      "parts": {
        "keys":  { "style": "block", "rhythm": "x--x--x-" },
        "pad":   { "style": "block" },
        "bass":  { "style": "root5", "rhythm": "x--x--x-" },
        "drums": { "pattern": "kick: x.....x. snare: ....x... hat: x.x.x.x." }
      } },
    { "name": "B", "chords": "F G7 Em Am", "parts": { "keys": { "style": "arp", "rhythm": "xxxxxxxx" } } },
    { "use": "A" }
  ],
  "automation": [ { "path": "track.pad.filter.cutoff", "from": "1.1", "to": "9.1", "values": [300, 4000] } ]
}
```

**音軌 · tracks**（最多 8 條 · up to 8）

- `sound`（或鼓組用 `kit`）：原廠音色名稱，見 `sloopsynth sounds`。
- `level`：`0.7`（預設）這種倍數，或分貝 `"-6dB"` / `-6`。`pan` −1（左）到 1（右）。`send.reverb` / `send.delay` / `send.chorus` 0–1。
- `octave` / `transpose`：整條音軌移八度、移半音。
- 其他鍵都是**具名參數**，用真實單位：`amp.attack: 400`（ms，也可寫 `"1.2s"`）、`filter.cutoff: 800`（Hz）、`voice.mode: "mono"`、`lfo.pitch: 0.2`。`sloopsynth describe <音色>` 列出那個音色的全部參數、目前的值和範圍。超出範圍會報錯，並說明允許的範圍，不會偷偷夾住。
- `notes`：從歌曲開頭算的音符 `[開始, 音高, 長度?, 力度?]`。
- A track: `sound` (or `kit`), `level` (gain like `0.7`, or `"-6dB"`), `pan`, `send.*`, `octave`, `transpose`, `notes`, and any **named parameter** in real units (`describe` lists them with their ranges; out of range is an error, never clamped).

**段落 · sections**（照順序播放 · played in order）

- `chords`：一小節一個和弦，`|` 只是分隔好讀。一小節兩個和弦寫 `[Am F]` 或 `Am,F`；`.` 延續前一個和弦一小節，`%` 重複前一小節，`N.C.` 無和弦。和弦行比段落短時會重複。
- 和弦名稱：`C G7 Am F/A Bbmaj7 Dm7b5 Csus4 Cadd9 ...`；有 `key` 時也可以寫級數：`1 5 6m 4`、`57`（5 級加七度 = G7）、`5⁷`、`b7`、`4/6`（轉位）。小調 `"key": "Am"` 用自然小音階的級數。
- `bars`：小節數（沒寫就用和弦數）。`repeat`：重複次數。`{"use": "A"}` 再播一次前面的段落 A。
- `parts`：每條音軌在這段做什麼，可以混用：
  - `style`：`block`（柱狀和弦，會自動選最近的轉位）、`strum`（刷弦，`"strum": "20ms"`）、`arp`（琶音，`"arp": "up" | "down" | "updown" | "random"`、`"arp_octaves": 2`）、`root`（根音）、`root5`（根音、五度交替）、`octave`（根音、高八度交替）。`octave` 選音域（和弦預設 4，貝斯預設 2），`spread: true` 開放式排列。
  - `rhythm`：節奏格子，一小節一格串。`x` 打、`X` 重音、`o` 輕音、`-` 延長前一個音、`.` 休止；`|` 分隔小節。有空格時以空格分步（`"1 . 3 ."`）。沒寫 `rhythm` 時每個和弦彈一次並延長到下一個和弦。
  - `pattern`（鼓）：`"kick: x...x... snare: ....x..."` 或 `{"kick": "x...x...", "hat": "x.x.x.x."}`。
  - `notes`：從段落開頭算的音符。`velocity`：整段的力度倍數。`swing`：0–0.5，把每個偶數步往後推。`params`：段落開始時改的參數。
- Sections play in order. `chords` gives one chord per bar (`[Am F]` splits a bar, `.` holds, `%` repeats a bar); with a `key`, scale degrees work (`1 5 6m 4`, `57` = 5 with a 7th). Each part can play the chords with a `style` (block strum arp root root5 octave) to a `rhythm` grid (`x` hit, `X` accent, `o` ghost, `-` hold, `.` rest, `|` next bar), a drum `pattern`, or its own `notes` (from the section's start).

**自動化 · automation**：`{"path": "track.<名>.<參數>", "from": "1.1", "to": "9.1", "values": [起, 迄, ...]}`，也能用在 `level`、`pan`、`send.*`。時間和頻率類參數照對數變化（聽起來平均）。

**音符與時間 · notes and time**

- 音符 `[開始, 音高, 長度, 力度]`。開始：`"小節.拍"`（`"1.1"` 是開頭，`"3.2.5"` 是第 3 小節第 2.5 拍）或秒數 `"12.4s"`。長度：`"1.5b"` 拍、`"2bar"` 小節、`"0.3s"` 秒。力度 0–1（或 1–127），預設 0.8。音高寫成 `["C4", "E4", "G4"]` 就是同時彈的和弦。
- 音高 `C4` = 60（中央 C）、`F#2`、`Bb3`，或 MIDI 號碼。鼓：`kick kick2 snare clap hat open pedal rim snr2 tom-l tom-h crash ride shake conga bell`，或 General MIDI 鼓號（36 = kick）。
- `length`：`"8bar"`、`"42s"`、`{"seconds": 42}`。沒寫時，音樂結束後多留 2 秒（`"tail"` 可改）。
- A note is `[start, pitch, length, velocity]`; start `"bar.beat"` or `"12.4s"`; length `"1.5b"`, `"2bar"`, `"0.3s"`; a list of pitches plays them together.

**影片 · video**

- `"length": {"video": "clip.mp4"}`（或 `render --video clip.mp4`）：音樂和影片一樣長（用 ffprobe 讀，`brew install ffmpeg`）。有設定 `length` 時結尾自動淡出（預設 2 秒，`"fade": "4s"` 可改，`0` 不淡出）。
- `"markers": [{"at": "12.4s", "name": "logo", "accent": true}]`：影片的重點時刻。時間會對到最近的拍（`"snap": "bar" | "beat" | "16th" | "none"`），`accent` 在那裡加大鼓和鈸（`"hit": ["kick", "crash"]` 可改）。結果會列出每個 marker 實際落在幾秒、第幾小節。
- 輸出：混音預設調到 −16 LUFS、真峰值不超過 −1 dBTP（`--lufs off` 不調）。`--stems` 每條音軌一個 WAV，長度和增益與混音相同，放進剪輯軟體第 0 秒就對齊。音檔旁邊會寫一個 `.render.json`，記錄樂譜、音色、響度和版本，可以重做一樣的結果。`--mux clip.mp4` 另外輸出 `clip.music.mp4`（畫面不重新壓縮，原本的聲音換成音樂）。
- Video: `"length": {"video": ...}` matches a video's length (with a fade-out); `markers` land on the nearest beat and can add a hit; the mix is set to −16 LUFS / −1 dBTP; `--stems` writes one WAV per track, aligned; `--mux` writes the video with the music; a `.render.json` record sits beside each WAV.

**MIDI**：`render --midi` 或 `midi` 匯出（每條音軌一個 MIDI 軌，鼓在第 10 頻道，段落變成 marker）。讀 MIDI 時每個 MIDI 軌/頻道變一條音軌，音色照 GM 音色號挑最接近的原廠音色，`--map` 可以指定：鍵是頻道（`1`–`16`）、MIDI 軌（`t2`）或軌名，值是 `名稱:音色` 或 `skip`。只讀音符和力度（不讀 pitch bend、CC、延音踏板）。
MIDI out: one MIDI track per track, drums on channel 10, sections as markers. MIDI in: notes and velocities only; sounds are picked from the GM program, or set with `--map`.

輸出 24-bit WAV，預設 48 kHz（引擎本身是 44.1 kHz，輸出前重新取樣）。 · Output: 24-bit WAV, 48 kHz by default.

## 給 AI 用（MCP）· For AI agents (MCP)

`sloopsynth mcp` 是一個 MCP 伺服器（stdio），工具：`list_sounds`、`describe`、`score_format`、`validate_score`、`render`、`audition`、`analyze`、`fit_to_video`、`export_midi`、`import_midi`。產生的檔案預設放在 `~/Music/sloopsynth`（`--out-dir` 或環境變數 `SLOOPSYNTH_OUT` 可改）。

```sh
# Claude Code
claude mcp add sloopsynth -- uv --directory ~/Projects/sloopsynth run sloopsynth mcp
```

Claude Desktop（`claude_desktop_config.json`）:

```json
{ "mcpServers": { "sloopsynth": { "command": "uv",
    "args": ["--directory", "/Users/you/Projects/sloopsynth", "run", "sloopsynth", "mcp"] } } }
```

`sloopsynth mcp` is an MCP server (stdio) with the tools above; files go to `~/Music/sloopsynth` by default.

## 進度 · Roadmap

- [x] **M1** 引擎能出聲：C 介面、Python 綁定、CLI、音高與時間測試（`uv run pytest`）。約 120–200 倍即時速度。
- [x] **M2** 樂譜：段落與重複、和弦名稱展開、鼓格子、具名參數（濾波器、包絡、LFO…）、自動化、MIDI 讀寫
- [x] **M3** 給 AI：MCP 伺服器、試聽、聲音分析、影片長度與 marker、分軌、響度（−16 LUFS）
- [ ] **M4** 本機試聽網頁（選用）

## 怎麼做的 · How it works

`vendor/sloop3-fm1` 是上游原始碼（git submodule，固定在 v3.4.4 `c49c4b9`，原樣不改）。`csrc/sloopsynth.c` 只把它的合成器引擎（`engine/`、`app/preset_data.c`、`app/presets.c`）包成一個小小的 C 介面；韌體、螢幕、按鈕都不包含。`src/sloopsynth/` 是 Python：樂譜解析、時間換算、送音符、重新取樣、寫 WAV。

`vendor/sloop3-fm1` is the upstream source (a submodule pinned at v3.4.4, unchanged). `csrc/sloopsynth.c` wraps only its synth engine in a small C interface: no firmware, screen or buttons. `src/sloopsynth/` is the Python side.

## 授權 · License

GPL-3.0，與 SLOOP 3 相同。SLOOP 3 © isod89。原廠取樣是 CC0（VCSL、VSCO-2 CE、Sonic Pi，見 `vendor/sloop3-fm1/assets/CREDITS-SAMPLES.txt`）。用它做出來的音樂是你的，不受 GPL 限制。這不是 M-VAVE 或 isod89 的官方產品。

GPL-3.0, like SLOOP 3 (© isod89). The factory samples are CC0. Music you make with it is yours. Not an official M-VAVE or isod89 product.
