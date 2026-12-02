<p align="center">
  <img src="assets/logo.png" alt="IRAS, Intelligent Railways Announcement System" width="320">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white" alt="Python 3.13">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-SFL-E8730C" alt="License: SFL"></a>
  <img src="https://img.shields.io/badge/uv-managed-DE5FE9?logo=uv&logoColor=white" alt="Managed with uv">
  <img src="https://img.shields.io/badge/Qt-PySide6-41CD52?logo=qt&logoColor=white" alt="Qt: PySide6">
</p>

# IRAS-New

IRAS (Intelligent Railways Announcement System) is an automated train announcement system modelled on the announcements heard at Indian Railways stations. It monitors live arrivals and departures at a selected station and plays announcements in Tamil, Hindi, and English through local speakers, following the conventions described in RDSO (Research Design and Standards Organization) documentation.

It is the successor to the [Indian\_Railways\_Announcement\_System](https://github.com/sairam4123/Indian_Railways_Announcement_System), first built in 2020 as the announcement system for ITS, an earlier personal train simulator project. Its development is described under [History](#history).

<p align="center">
  <img src="assets/screenshots/dashboard.png" alt="The IRAS dashboard at Vijayawada Junction, playing an arrival announcement, with the live board and the announcement queue" width="900">
</p>

## Features

- **Live station monitoring**: tracks real-time arrivals and departures at any Indian Railways station.
- **Multilingual announcements**: every announcement is delivered in Tamil, Hindi, and English, each following its own natural word order.
- **Context-aware messages**: announces expected arrivals, imminent arrivals, trains on platform, and departures, based on each train's timings and whether it originates, terminates, or passes through the station.
- **Running status**: announcements say whether a train is running on time or late, and by how much.
- **Authentic announcement content**: train numbers are read digit by digit, significant via stations are chosen using the RDSO station classification, and coach positions are announced in advance.
- **Priority scheduling**: urgent announcements take precedence. Each stage of a train's approach is announced a set number of times, repeated at intervals while the stage lasts, and promoted in priority if it waits too long to play. Announcements of equal priority take turns.
- **Operator corrections**: a train's platform and expected times can be set by hand.
- **Train details**: any train's current position and route, with scheduled and actual times.
- **Configurable stages**: the priority, number of plays, spacing, repeat interval, ageing, and coach position announcements of every stage can be changed without editing code.
- **Desktop dashboard**: a Qt window showing the live board, the announcement queue, and the announcement being played, with a map for choosing the station and a page for settings.
- **Console interface**: a command prompt offering the same functions as the dashboard, for use without a graphical environment.
- **Phrase-level audio caching**: announcements are assembled from individually cached phrases, minimising text-to-speech requests.

## History

**Indian Railways Announcement System (2020).** The first version, [Indian\_Railways\_Announcement\_System](https://github.com/sairam4123/Indian_Railways_Announcement_System), was developed from around May to July 2020 as the announcement system for ITS, an earlier personal train simulator project. Trains and stations were read from hand-written JSON files, and a single English message per train was machine-translated into Tamil and Hindi with Google Translate, spoken with gTTS, and played through pygame after a chime. Platforms and times were fixed placeholders rather than live data.

**IRAS-New as a Discord bot (December 2024).** IRAS-New began as a Discord bot that played announcements into a voice channel. It introduced the elements that remain at the core of the project: live station data from etrain.info through `etrainlib`, and announcements chosen from each train's real timings. Speech was generated with gTTS and eSpeak NG, and captchas were posted to the Discord channel as images.

**Authentic announcements (2025).** Machine translation was replaced by hand-written Tamil and Hindi announcements (March 2025). After studying the RDSO documentation, the station classification was extracted from the RDSO publications to choose significant via stations, and speech moved to Google Cloud Text-to-Speech (October 2025).

**Console application (2026).** Announcements were rebuilt from individually cached phrases and per-language templates that follow each language's own word order (June and July 2026). The project became a console application for use at a station rather than in Discord, with repeat limits and cooldowns governing playback, and station selection with autocomplete (August 2026).

**Shared engine and dashboard (November 2026).** The Discord bot was retired, and the announcement logic was moved into a shared engine that drives both the console and a new Qt desktop dashboard. Scheduling was redesigned around an editable stage table, and spoken station names were drawn from Wikidata.

**Running status and operator corrections (2026).** Announcements began to state whether a train is running on time or late. A details panel showing a train's position and route was added, expected times could be set by hand, and announcing could be stopped and started.

## Getting Started

### Dependencies

1. [FFmpeg](https://www.ffmpeg.org/), used to decode and encode audio.
2. A Google Cloud Text-to-Speech service account. Announcement audio is synthesised with Google Cloud TTS (see `iras/speaker.py`). Provide the service account key base64-encoded in the `GEN_LANG_JSON_KEY` environment variable, or place it at `gen-lang-client.json` in the data folder (see [Building the Applications](#building-the-applications)). The environment variable takes precedence.
3. [uv](https://docs.astral.sh/uv/), which manages the Python dependencies. If uv is not installed, see the [installation guide](https://docs.astral.sh/uv/getting-started/installation/).

### Running the Project

1. **Install the Python dependencies**:

   ```bash
   uv sync
   ```

2. **Start an interface**:

   - **Dashboard**:
     ```bash
     uv run python -m gui
     ```
     Select the station on the map, or search for it by name or code.
   - **Console**:
     ```bash
     uv run console.py
     ```
     At the `Select station:>` prompt, type a station name (e.g. `TAMBARAM`) or code (e.g. `TBM`) and press **Enter**.

### Building the Applications

The dashboard and the console are packaged separately with [PyInstaller](https://pyinstaller.org/):

```bash
uv run pyinstaller app.spec       # dist/IRAS.app on macOS, dist/IRAS/ elsewhere
uv run pyinstaller console.spec   # dist/iras-console/
```

FFmpeg is not bundled and must be installed on the machine that runs the application. An application opened from the Finder does not inherit the shell's `PATH`, so on macOS the built application also looks in the usual Homebrew (`/opt/homebrew/bin`, `/usr/local/bin`) and MacPorts (`/opt/local/bin`) locations; FFmpeg installed elsewhere must be on the system `PATH`. The text-to-speech key is not bundled either, so that it is not distributed with the application; it is supplied as described under [Dependencies](#dependencies).

**Data folder.** Everything IRAS writes is kept in a data folder: the settings, the station list (which grows as train schedules are fetched), the generated announcements and their phrase cache, and the etrain.info session. When IRAS is run from source, the data folder is the project root. A built application uses a per-user folder instead, so that its data survives updates:

| System | Data folder |
| --- | --- |
| macOS | `~/Library/Application Support/IRAS` |
| Windows | `%APPDATA%\IRAS` |
| Linux | `~/.local/share/IRAS` |

On first launch, a built application copies its station list and phrase cache into the data folder and adds to them from then on.

## Using the Dashboard

The dashboard is divided into three areas:

- **Now playing**: the announcement being played, with its progress, pause and skip buttons, and the volume. Selecting the speaker icon mutes and unmutes playback; moving the volume slider also unmutes it.
- **Trains**: the live board, with each train's platform, scheduled and expected times, delay, and current announcement stage. Double-clicking a platform or an expected time sets it by hand (shown in bold, see [Scheduling](#scheduling)); double-clicking elsewhere on a row opens the train's details. The play button announces the train immediately; a spinner replaces it while the announcement is being made.
- **Queue**: the announcements waiting to be played, in playing order, with the number of plays left and the time until the next one. Selecting a train in either the board or the queue highlights all of its entries in both.

**Train details** replace the queue while open: the train's route as a timeline, with scheduled times above actual or expected ones (red when late, green when early), stations without a halt folded away, and a marker at the current position. The panel refreshes with every fetch.

<p align="center">
  <img src="assets/screenshots/train-details.png" alt="The details panel for 12840 Howrah Mail, running about an hour late, with the train marker between Ongole and Chirala" width="900">
</p>

**Stop** ends fetching and announcing and clears the board and queue; **Start** resumes the same station. **Back** opens the map, which marks the announcing station with a speaker and has its own **Stop** button.

<p align="center">
  <img src="assets/screenshots/map.png" alt="The station map around Vijayawada Junction, with the announcing station marked by a speaker" width="900">
</p>

## Using the Console

The console prints log lines as they occur and keeps a status line showing the announcement being played. Commands are typed at the prompt:

| Command | Action |
| --- | --- |
| `trains`, `queue`, `log [n]` | Show the board, the announcements waiting to be played, or the latest log lines. |
| `pause`, `resume`, `skip` | Hold, continue, or stop the announcement being played. |
| `vol [0-100]`, `mute` | Show or set the volume, or mute and unmute playback. |
| `announce <train>` | Announce a train immediately. |
| `info <train>` | Show a train's running status and route; `>>` marks its current position. |
| `pf <train> [pf]` | Set a train's platform by hand, or clear it. |
| `arr <train> [HH:MM]`, `dep <train> [HH:MM]` | Set a train's expected arrival or departure by hand, or clear it. |
| `fetch`, `clear` | Fetch the board now, or empty the queue. |
| `ignore [word]` | List the words that exclude a train from the board, or switch one on or off. |
| `settings`, `set <name> <value>`, `defaults` | Show, change, or reset the settings described under [Settings](#settings). |
| `station <name>` | Switch to another station, starting it if announcing was stopped. |
| `stop`, `start` | Stop fetching and announcing, or start the same station again. |

Type `help` for the complete list. In the output of `trains`, an asterisk marks a platform or time set by hand.

Example output at Vijayawada Junction (shortened):

```text
iras> trains
 17248  DMM NS EXP               DMM → NS     PF 4    arr 01:25 / 01:25  dep 01:35 / 01:35  On time          SHORTLY
 12761  TPTY KRMR  EXP           TPTY → KRMR  PF 10   arr 01:40 / 01:40  dep 01:50 / 01:50  On time          ARRIVAL
 12840  HOWRAH MAIL              MAS → HWH    PF 7    arr 01:20 / 02:13  dep 01:30 / 02:18  53 min late
iras> info 12840
12840  HOWRAH MAIL
Train is running late by 1:07 Hours when it departed JANDRAPETA (JAQ) at 01:12 03-Dec-2026.
      4  ONGOLE                 PF 1   arr         22:58 / 00:33          dep         23:00 / 00:38          1 h 35 min late
 >>   -  JANDRAPETA –
      5  CHIRALA                PF 4   arr         23:38 / 00:47          dep         23:40 / 00:48          1 h 9 min late
      8  VIJAYAWADA JN          PF 7   arr 01:20 (Day 2) / 02:13          dep 01:30 (Day 2) / 02:18          53 min late
```

## Settings

Settings are changed on the dashboard's settings page, or with the console's `settings`, `set`, and `defaults` commands. They are saved to `settings.json` in the data folder; only values that differ from the defaults are stored, so a changed default still takes effect for every value left untouched.

| Page | Settings |
| --- | --- |
| **Board** | Words that exclude a train from the board (e.g. `EMU`, `MEMU`, `LOCAL`), and how often the board is fetched (70 s by default). |
| **Announcements** | The stage table described under [Scheduling](#scheduling), and the stages that also announce coach positions. |
| **Languages** | The spoken languages and their order, the pause between languages, and the speech speed. |
| **Sounds** | The chime played before train and coach position announcements, how many times it is played, and its gain. |

Changes to the languages, pause, speed, or chimes rebuild the audio of the announcements already queued. Explanations of each setting are available from the information icon beside each heading.

<p align="center">
  <img src="assets/screenshots/settings.png" alt="The Announcements page of the settings, showing the editable stage table" width="900">
</p>

## Architecture

The system is organised in three stages: train data is acquired from etrain.info, converted into multilingual announcement audio, and scheduled for playback. The engine (`iras/engine.py`) runs all three; the console and the dashboard are interfaces over it, sending it commands and displaying the events it reports.

```mermaid
flowchart TD
    subgraph DATA["1 · Data acquisition"]
        WEB[("etrain.info")] -->|HTTP| ET["etrainlib<br/>etrain.info client"]
    end

    subgraph GEN["2 · Announcement generation (iras/)"]
        TIM["timing.py<br/>Stage classification"]
        NAM["names.py<br/>Via stations,<br/>spoken names"]
        STN[("stations.json<br/>Station names")] --> NAM
        NSG[("nsg_data.json<br/>RDSO station categories")] --> NAM
        TPL["templates.py<br/>Per-language templates"] --> BLD
        TIM --> BLD["build.py<br/>Announcement assembly"]
        NAM --> BLD
        BLD -->|filled templates| VOX["vox.py<br/>Phrase caching and stitching"]
        VOX <--> CACHE[("anns/cache<br/>Cached phrases")]
        VOX -->|uncached phrases| SPK["speaker.py<br/>Google Cloud TTS"]
    end

    subgraph PLAY["3 · Scheduling and playback (iras/engine.py)"]
        FETCH["Fetch loop<br/>Every 70 s"] --> QUEUE[["Queue<br/>One entry per train"]]
        FETCH --> BLOOP["Build loop<br/>Audio, in playing order"]
        STG[("stages.py<br/>Stage table")] --> QUEUE
        QUEUE --> PLY["Play loop<br/>Priority, ageing, repeats"]
        PLY --> PLR["player.py<br/>Playback"]
    end

    ET -->|live board, schedules,<br/>coach positions, running status| FETCH
    FETCH --> TIM
    BLOOP --> BLD
    BLD -->|announcement audio| QUEUE
    UI(["console.py / gui/"]) <-->|commands, events| FETCH
    PLR --> OUT(["Local / station speakers"])
```

## Methodology

This section describes the pipeline from live train data to a played announcement.

### Execution Model

The `Engine` class in `iras/engine.py` runs three concurrent asyncio tasks:

- **Fetch loop** (`fetch_loop`): every 70 seconds (configurable), or immediately when requested, fetches the live arrivals/departures board for the selected station, determines each train's announcement stage, and queues every train whose stage or details have changed, replacing its earlier entry.
- **Build loop** (`build_loop`): makes the audio of the queued trains, the one that will play first being made first. Until a train's new audio is ready, its previous audio, if any, continues to play.
- **Play loop** (`play_loop`): selects the next announcement that is due, according to the rules described under [Scheduling](#scheduling), and plays it through `iras/player.py`.

Audio generation runs in worker threads, so the loops operate independently: making announcements delays neither playback nor the next fetch.

The engine has no user interface of its own. The console and the dashboard send it commands (fetch, skip, pause, play a train now, set a platform, change the volume or settings) and display the events it reports (log lines, the board, the queue, the announcement being played).

### Data Acquisition

Live station data is fetched from [etrain.info](https://etrain.info) over HTTP. BeautifulSoup parses the HTML embedded in the JSON responses into structured fields: train number, name, source, destination, timings, and platform. A train's running status is fetched in the same way for the train details. If etrain.info requests a captcha, it is displayed in the terminal, or as a dialog in the dashboard, for the user to solve.

### Announcement Classification

Trains whose names contain an excluded word (local, MEMU, fast EMU, and parcel services by default, see [Settings](#settings)) are left off the board, and trains without an assigned platform are not announced. For each remaining train, `choose_msg` in `iras/timing.py` compares the expected arrival and departure times with the current time and selects an announcement type:

| Train at this station | Time until event | Announcement |
| --- | --- | --- |
| **Originating** (departure only) | < 3 min to departure | Ready for departure |
| | < 60 min to departure | Scheduled to depart |
| **Terminating** (arrival only) | < 2 min to arrival | Arriving on platform |
| | < 7 min | Will arrive shortly |
| | < 30 min | Expected to arrive |
| **Passing through** (arrival and departure) | < 2 min to arrival | Arriving on platform |
| | < 7 / < 30 min to arrival | Arriving shortly / Expected |
| | Arrived, > 2 min to departure | Is on platform |
| | < 3 min to departure | Ready for departure |

Passing-through trains use the `*_middle` templates, which state both the origin and the destination of the train. Records with inconsistent timings (arrival after departure, or both times in the past) are discarded.

### Running Status

From 30 to 12 minutes before its expected arrival, a train's "Expected to arrive" announcement also states its running status; from 12 to 7 minutes it gives only the time and platform. A train more than 5 minutes late is announced as running late, by its delay in hours and minutes; otherwise it is announced as running on time. "Ready for departure" states the delay only when the departure is more than 5 minutes late. `ann_type_for` in `iras/timing.py` chooses the template, so the stages themselves are unchanged. For example:

> Your kind attention please! Train number one two eight four zero, howrah mail, bound for howrah, coming from chennai central, via …, is running late by 53 minutes and is expected to arrive here on platform number 7 at 2 hours 13 minutes.

### Via Station Selection

Announcements name only a few significant intermediate stations rather than every stop. `build_via_stations` in `iras/names.py` uses the train's schedule, takes the stops between the current station and the destination, and:

1. Ranks them by **NSG category** from the RDSO station classification (`dataset/station/nsg_data.json`, extracted from the RDSO PDFs by `tools/dataset_parser.py`). NSG (non-suburban) stations rank above SG (suburban) and HG (halt) stations, with distance used as a tie-breaker.
2. Selects the top five.
3. Re-orders the selection by distance, so stations are announced in travel order.

Each retrieved schedule is also merged into `stations.json`, so the station list expands with use.

### Text Normalisation

Names returned by etrain.info contain abbreviations that would otherwise be spelled out letter by letter by the TTS engine. `iras/names.py` expands train-name abbreviations (`SF` → Superfast, `EXP` → Express, `JS` → Jan Shatabdi, `VB EXP` → Vande Bharat Express, …) and station-name abbreviations (`CNTL` → Central, `CANTT` → Cantonment, `RD` → Road, …), and replaces station codes in train names with full station names, so that `MS QLN EXP` is announced as "Chennai Egmore Kollam Express". Train names are expanded word by word, so an abbreviation is never replaced inside a longer word. A word that is said as written but looks like a code or abbreviation is logged once per run (e.g. `Unknown word in train name VSKP GARIB RATH: RATH, said as is`), so that an entry can be added for it.

The spoken name of a station is chosen in the following order:

1. A manual override in `SPOKEN_NAMES`, for names that are written correctly but are wrong when read aloud (e.g. `STM` → "Saint Thomas Mount").
2. The station's display name from `dataset/station/stations_geo.json`, taken from Wikidata.
3. The name used by etrain.info, with its abbreviations expanded.

The word "Junction" is omitted from spoken station names in every language, whether it appears as `JN` or `J` in English or as जंक्शन or சந்திப்பு in Hindi and Tamil. Most major stations are junctions, so retaining it would produce announcements such as "via Madurai Junction, Dindigul Junction, Virudhunagar Junction, Tirunelveli Junction, Nagercoil Junction", where the repeated suffix obscures the station names and reduces intelligibility.

### Announcement Templates

Each announcement in `iras/templates.py` is defined as an ordered list of tokens for each language:

```python
"en": ["{cache[attention]}", "{cache[train_number]}", "{train[no]}", "{train[name]}",
       "{cache[coming_from]}", "{train[src]}", "{cache[arriving_on]}",
       "{cache[platform_label]}", "{train[pf]}"],
```

- `{cache[key]}` refers to a fixed phrase (e.g. "Your kind attention please!", "platform number"), defined per language in `iras/vox.py`.
- `{train[key]}` is substituted with live train data. The train number is expanded into individual digits, each mapped to a cached phrase (`{cache[one]}`, `{cache[two]}`, …), so that `12635` is announced as "one two six three five", in line with standard railway practice.

Token order is defined independently for each language rather than translated from English. Tamil and Hindi are verb-final (e.g. "…platform number 4 *-இல் வந்து கொண்டிருக்கிறது*"), and their templates follow that word order.

### Phrase-Level Audio Caching

`iras/vox.py` synthesises **each token individually** rather than whole announcements, and caches the results under `anns/cache/<lang>/`:

- Fixed phrases are cached by key (e.g. `attention.mp3`).
- Dynamic text (train names, station names, platform numbers) is cached under the first 10 hexadecimal characters of its SHA-512 hash.
- Leading and trailing silence is trimmed from each phrase before caching. Phrases are joined with 50 ms gaps so that the result is heard as a continuous sentence.
- Fixed phrases are preloaded into memory at startup using a thread pool.

Once the cache is populated, most announcements require no TTS requests. A previously unseen train typically requires only a few new phrases, such as its name or a new via station. Timings (hours and minutes) are synthesised on first use like other dynamic text, and may therefore trigger TTS requests. As the set of possible values is small (24 hours and 60 minutes per language), the cache can be pre-filled with every timing value ahead of time, eliminating these requests.

### Announcement Assembly

For each train, `iras/build.py` generates the language versions in parallel (`asyncio.to_thread`) and speeds them up by a factor of 1.1 to match the pace of station announcements. They are concatenated in the order **Tamil → Hindi → English**, separated by 500 ms of silence, and prefixed with the signature station chime ("ting ting"). The result is exported to `anns/trains/<train_no>_<train_name>_<stage>.mp3`, one file per train and stage, so that a newer announcement never overwrites audio still waiting in the queue; each language version is also saved to `anns/final/`.

The languages and their order, the silence between them, the speed, and the chime are the defaults described here, and can be changed under [Settings](#settings).

Speech is synthesised with a Google Cloud **WaveNet** female voice for each language (`en-IN`, `hi-IN`, `ta-IN`), selected in `iras/speaker.py`.

### Example: Generating an Announcement

Consider train 12635 Vaigai Express (Chennai Egmore → Madurai), due at Tambaram on platform 7 in under two minutes. As the train passes through the station, it is classified as **Arriving on platform** and the `arrival_on_middle` template is used.

**1. Template filling.** `fill_train_details` resolves each token of the English template into one or more audio segments, each backed by a file in `anns/cache/en/`:

| Template token | Segment | Cache file |
| --- | --- | --- |
| `{cache[attention]}` | "Your kind attention please!" | `attention.mp3` |
| `{cache[train_number]}` | "Train number" | `train_number.mp3` |
| `{train[no]}` | "one", "two", "six", "three", "five" | `one.mp3`, `two.mp3`, `six.mp3`, … |
| `{train[name]}` | "vaigai express" | `085f4d429c.mp3` |
| `{cache[bound_for]}` | "bound for" | `bound_for.mp3` |
| `{train[dest]}` | "madurai" | `367c34213d.mp3` |
| `{cache[coming_from]}` | "coming from" | `coming_from.mp3` |
| `{train[src]}` | "chennai egmore" | `450c2ba700.mp3` |
| `{cache[arriving_on]}` | "is arriving on" | `arriving_on.mp3` |
| `{cache[platform_label]}` | "platform number" | `platform_label.mp3` |
| `{train[pf]}` | "7" | `f05210c5b4.mp3` |

Fixed phrases and digits are cached by key. Dynamic segments are cached by the SHA-512 hash of their text.

**2. Cache lookup and synthesis.** Each segment is looked up in memory, then on disk. Only segments absent from both are sent to Google Cloud TTS, trimmed, and written to the cache. With the fixed phrases already cached, at most four segments in this announcement require synthesis: the train name, the two station names, and the platform number. Subsequent announcements for this train are assembled entirely from the cache.

**3. Stitching.** The segments are joined with 50 ms gaps and sped up by a factor of 1.1, producing:

> Your kind attention please! Train number one two six three five, vaigai express, bound for madurai, coming from chennai egmore, is arriving on platform number 7.

**4. Other languages.** The Tamil and Hindi versions are produced in parallel in the same way, from their own templates and caches (`anns/cache/ta/`, `anns/cache/hi/`). Their templates are verb-final, so the platform and the verb come last:

```
attention → train_number → digits → name → src → coming_from → dest → bound_for → train → platform → pf → arriving_on
```

Tamil:

> பயணிகளின் கனிவான கவனத்திற்கு! வண்டி எண் ஒன்று இரண்டு ஆறு மூன்று ஐந்து, vaigai express, chennai egmore இலிருந்து madurai வரை செல்லும் இரயில் பிளாட்பாரம் நம்பர் 7-இல் வந்து கொண்டிருக்கிறது.

Hindi:

> यात्रिगण कृपया ध्यान दें! गाड़ी संख्या एक दो छह तीन पांच, vaigai express, chennai egmore से आने वाली madurai तक जाने वाली गाड़ी प्लेटफॉर्म नंबर 7 पर आ रही है।

Both translate to: *"Passengers' kind attention! Train number one two six three five, Vaigai Express, the train from Chennai Egmore bound for Madurai, is arriving on platform number 7."* Train and station names are passed to each language's voice as written, so all three versions use the same names.

**5. Final assembly.** The language versions are combined behind the chime:

```
[chime] [500 ms] [Tamil] [500 ms] [Hindi] [500 ms] [English] [500 ms]
```

The result is exported to `anns/trains/12635_VAIGAI_EXP_arrival_on_middle.mp3` and queued at priority 1 (see [Scheduling](#scheduling)).

### Scheduling

How each stage is played is defined by the stage table in `iras/stages.py`, which can also be edited under [Settings](#settings):

| Stage | Priority | Plays | Gap | Repeat | Age | Coach positions |
| --- | --- | --- | --- | --- | --- | --- |
| Arriving on platform | 1 | 3 | 5–10 s | 70 s | never | yes |
| Ready for departure | 2 | 3 | 0 s | 70 s | 5 min | no |
| Is on platform | 3 | 2 | 10 s | 3 min | never | no |
| Arriving shortly | 4 | 2 | 30 s | 3 min | 10 min | no |
| Expected to arrive | 5 | 2 | 1 min | 5 min | 10 min | yes |
| Scheduled to depart | 6 | 2 | 90 s | 7 min | 10 min | yes |
| Coach positions | 5 | 1 | 0 s | 5 min | 10 min | – |

- **Priority**: among the announcements that are due, the one with the lowest priority number plays first. Among equal priorities, the announcement with the fewest plays so far in its current set plays first, so that trains take turns; remaining ties go to the train due soonest.
- **Plays and gap**: on entering a stage, the announcement is played the given number of times, with the gap between plays.
- **Repeat**: after the last play, the announcement is played again after this interval, for as long as the train remains in the stage. The repeat interval is therefore the longest time a passenger who has just arrived at the station waits to hear about a train.
- **Age**: an announcement that has been due for this long without playing, because higher-priority announcements kept playing first, is promoted by one priority level, and by one more level for each further interval, up to priority 1. This prevents lower-priority announcements from being held back indefinitely when the queue is busy.

The queue holds one entry per train, and a second for its coach positions. When a train's stage changes (e.g. from "arriving shortly" to "arriving on platform"), its entry is replaced and the new announcement is due at once. When only its details change, such as a new platform or expected time, the audio is rebuilt and later plays use it, without restarting the count of plays. A train is removed from the queue once it has no stage left to announce, such as after it departs.

For the stages marked above, the engine also retrieves the train's **coach positions**, once per train, and queues an announcement giving the position of each coach from the engine. Entering another of those stages plays the coach positions again.

Announcing a train immediately, from the dashboard's play button or the console's `announce` command, interrupts the announcement being played. The requested announcement plays once, and the interrupted announcement then plays again from the beginning.

**Times and platforms set by hand** replace etrain.info's values on the board, in the choice of stage, and in the announcements. The delay is worked out again from a time set by hand. An arrival after the departure, or a departure before the arrival, is refused. A value set by hand lasts until it is cleared, the train leaves the board, the station changes, or IRAS restarts; a time is also cleared when etrain.info's own value for it changes.

## Future Improvements

- Announcements for platform changes, rescheduled departures, cancellations, and diversions.
- Enhanced polling mechanism for optimised API calls based on train proximity.
- Improved batching of announcements to minimise redundancy.
- Fuller operator control, such as holding or editing individual announcements.
- Advanced error handling for network issues or incomplete data.
- Multi-station management for more complex scenarios.

## Acknowledgements

- [Indian Railways](https://indianrailways.gov.in/)
- [RDSO Documentation](https://rdso.indianrailways.gov.in/)
- [etrain.info](https://etrain.info/)

## License

IRAS-New is released under the Sairam Free License (SFL). It may be used and modified free of charge for personal, educational, or organisational purposes. Modified versions may be shared only under a different name and clearly marked as modified, the unmodified software may not be redistributed, and no version may be sold or used for commercial gain. See [LICENSE](LICENSE) for the full terms.

