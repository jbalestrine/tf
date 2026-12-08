# Editing the MasterChief Roku App

This guide covers changing the Roku IPTV app, either from the web (**Roku Studio**) or by editing the source directly.

## Quick path: Roku Studio

Open **`/media/roku/studio`** (or click **Studio** in the Builder header).

| Section | What it changes on the TV |
| --- | --- |
| Branding | Title and tagline at the top left, accent color (tabs, highlights, Top 10 chip, nebula tint), starfield or plain background |
| Explore menu | Order of the rows in the left **EXPLORE** panel, and which rows are hidden |
| Custom categories | New Explore rows built from rules (provider groups, title keywords, content types) and/or hand-picked titles |
| Playlist library | A searchable, paged view of the saved playlist (title, group, type, year, IMDb rating, URL). Use the star button to hand-pick titles into a custom category |
| Live preview | A scaled mock of the TV screen. Click an area to jump to its editor |

Settings are saved to `data/roku_studio.json`. **Save & Rebuild** creates a new package from:

- the latest saved playlist
- the previous build's Builder settings (channel name, bundle ID, logo, guide URL)
- your Studio settings

Then download the zip and use **Install with zip** on `http://<roku-ip>` as usual. Builds made in the Builder also apply the saved Studio settings.

### Live TV view

In the Builder, open **Settings > Live TV view** and save the Roku IP address. **Turn on TV** sends a power-on request to a reachable, compatible Roku TV. Fast TV Start and mobile-app network access may be needed; a TV disconnected from the network cannot receive the request. **Open app on Roku / dismiss screensaver** launches the installed sideloaded app without rebuilding it. After the TV and app are ready, select **Start live view**; screenshots do not start automatically and require the Developer Mode password.

### XMLTV guide

The Builder accepts an XMLTV URL or an uploaded guide. URL guides are parsed as streams (including gzip), so a large source does not need to be held in memory as one XML string. Roku guide builds match live channels by exact or case-insensitive `tvg-id`, network and call letters, then normalized names; radio groups and movie/series URLs are excluded. The build packages matched programme records and the XMLTV source URL. The TV displays Now/Next and refreshes directly from the packaged URL about every 30 minutes, without contacting MasterChief. Direct refresh requires an uncompressed XMLTV response under 5 MiB with a Content-Length; otherwise the packaged schedule remains available. Uploaded guides provide build-time listings only. In Builder validation, the EPG match count appears in the summary, and selecting a channel shows its Now/Next titles when available.

When a saved-playlist rebuild reuses the existing guide without scanning XMLTV again, the Builder reports the saved match count rather than a source-channel total. The previous package's guide URL and schedule are retained when no new guide is supplied.

For the full grid, open the **Guide** tab on Roku. Up/Down moves between channels, Left/Right moves through the schedule, Rewind/Fast Forward pages through channels, and OK plays the selected channel. Press `*` to search by channel or group. The grid opens showing only channels with EPG data (a saved XMLTV match or live Now/Next listings); choose **Show all live channels** in the `*` menu to include the rest. If nothing in the playlist has EPG yet, the grid falls back to all live channels. The Builder's **Live TV > TV Guide** button opens a searchable, paged schedule preview for the latest saved playlist. Duplicate titles remain separate numbered rows; selecting one on Roku plays that exact stream.

Both grids display two-hour windows in the device's local time zone and use up to three days of packaged programme data. Listings can end sooner if the source is stale or has gaps. The XMLTV channel IDs must match the playlist's saved EPG or TVG IDs. Channels without a match show **No listings**. The app builds its guide locally; no MasterChief server is needed. An uploaded guide supplies the packaged schedule but cannot be refreshed by the TV. Rebuild and reinstall the Roku package after updating the grid code.

### Series grouping and title buttons

Series lists (the **Series** row, its categories, provider categories, years and genres) show one tile per show, built from the `Show S01E02` names in the playlist. OK opens the show: season tiles when it has several seasons, otherwise its episodes in season/episode order. BACK steps out. Same-named episodes with different URLs stay as separate entries. Search, Favorites, Continue Watching, Multi-View Slots and All Channels stay flat, and a show with only one episode appears as a normal title.

In list view each title has a **+ Fav** button (RIGHT from the title). Movies and series also get a **TMDB** button beside it when TMDB is on: press RIGHT once more and OK to open TMDB details.

TMDB details and trending requests go directly from Roku to the TMDB v3 API at `https://api.themoviedb.org/3`. The credential is included in the package so the TV does not need the MasterChief server; anyone with the package can extract it.

### Intro animation

The **Intro animation** card in Roku Studio controls two separate intros:

- **Web splash:** a 4–5 second canvas intro that uses the Studio title, tagline, accent color, and the MC logo. **Cinema Glitch** recreates the TV intro, including its sound when the browser allows audio. **Hyperspace** is a warp jump, shockwave, and logo slam. **Digital Rain** shows falling code that decodes the title. **Neon Sign** flickers the logo and letters on with sparks and a floor reflection. **Particle Assembly** swirls particles into the logo and title, then bursts them apart. **Lightning Strike** sends storm bolts into the logo and arcs them across the title. **Shattered Glass** flies shards into a glass pane that heals and gleams. **Black Hole** pulls an accretion disk into an event horizon before the logo erupts out. **Fire Forge** pours molten metal into the logo and cools the title after hammer blows. **Synthwave Grid** is an 80s sunset with a neon grid and a chrome title. **Hologram** projects the logo with rings, data readouts, and a typed title. **Random** picks a different scene each time. Older saved style names map to the closest scene. The logo and sound are copies of the TV assets in `static/splash/`.
  - **Creator controls:** a splash-only title and tagline, accent and backdrop colors (blank uses Branding), speed (0.5x–2x), sound on/off, and effects layered over any scene (cinema bars, vignette, film grain, scanlines).
  - Tick **Roku web pages** (Builder, Studio, Multiview) and/or **MasterChief web app** to choose where it plays. **Plays** sets once per browser session, once a day, or every page load. Click or press any key to skip it. It doesn't play when the system asks for reduced motion. **▶ Preview** plays it immediately with the current settings.
- **TV intro:** **Upload MP4…** (20 MiB maximum, H.264/AAC recommended) packages the video into the app as `pkg:/intro/intro.mp4`. The Roku plays it from the package, so it works without the MasterChief server. If the video errors, doesn't start within 8 seconds, or runs longer than 2 minutes, the app continues normally. Any key skips it. Choosing **Use built-in** goes back to the glitch intro. The TV's own intro on/off/silent setting still applies.

Save, then **Rebuild** and **Install** the package. Uploaded videos are stored in `data/roku_intro/`, which git ignores.
### How custom category rules match

- A hand-picked title is always included.
- Otherwise a title must match **every** rule you set:
  - **Groups:** the title's group or category is one of the listed names, matched exactly.
  - **Keywords:** the title contains at least one keyword (not case-sensitive).
  - **Types:** the title's content type is one of Live TV, Movies, or Series.
- A category with no rules and no picks is empty.

Matching runs on the server at build time. Each matching title gets the category name added to its `browse.collections`. The TV only receives the category names in `app_config.json`, so there's no extra work on the Roku.

## Project layout

```
roku/
  manifest                 (generated per build)
  source/main.brs          app entry point, creates the scene
  components/
    MainScene.xml          root scene (MainScene.brs shows the intro, then hands focus to the panel)
    IPTVPanel.xml          the entire UI and its logic (BrightScript in a <script> block)
    IntroSplash.xml        launch intro: glitch MC logo animation and sound; any key skips it
    M3UTask.xml            background playlist loader (reads the data shards)
  images/                  icons, backgrounds (bg_*), intro_* layers, splash_hd.png, round.9.png
  sounds/intro.wav         intro sound effect
  make_intro_assets.py     regenerates intro_*.png, splash_hd.png and sounds/intro.wav from cinema_logo.png
core/roku_app.py           build_roku_project(): copies roku/, writes data/*.json, zips it
core/roku_studio.py        Studio settings, category rules, library search
core/roku_playlist.py      M3U/JSON parsing, browse metadata (content type, year, genres, collections)
core/roku_imdb.py          IMDb ratings index and Top 10
roku_builder.html          Builder wizard (/media/roku)
roku_studio.html           Studio editor (/media/roku/studio)
```

Each build writes these into the package's `data/` folder:

- `channels_NNNN.json`: 500 entries per shard, each with a precomputed `browse` block
- `channels_index.json`
- `top10.json`
- `app_config.json`

## Where things are in `IPTVPanel.xml`

| Function | Purpose |
| --- | --- |
| `init` | State, sizes (`m.rowH`, `m.maxRows`, `m.leftW`), the tab list, and the built-in collection names (`m.collectionNames`, which must stay in sync with `ROKU_COLLECTIONS` in `core/roku_app.py`) |
| `loadAppConfig` / `loadStudioConfig` | Read `pkg:/data/app_config.json` |
| `applyThemeColors` | The Azure, Classic Gold, Midnight and High contrast palettes (`m.cBg`, `m.cCard`, `m.cTile`, `m.cSel`, `m.cBlue` = accent, and so on) |
| `buildChrome` | Background layers, panels, header, title, tagline, clock |
| `renderTabs` | The boxed top tabs |
| `onPlaylistComplete` | Builds the root Explore list, then applies `applyExploreLayout` |
| `channelsForGroup` / `countGroup` | Resolve which titles a row shows |
| `renderGroups` | The Explore panel rows (letter badge, count pill, highlight) |
| `renderStreams` | The title tiles in the middle panel |
| `renderGridTile` | Poster-grid tiles (5?2) used when `m.viewMode = "grid"`; navigation uses `m.streamCols` (2 for the list, 5 for the grid) |
| `updateDetails` / `channelInfoText` / `tileMetaText` | The Now Selected details card and the one-line tile metadata (IMDb, S01E02, year, resume time) |
| `openQuickMenu` | The `*` quick menu: letter jump, search, voice, sort, grid/list, TV Shows, Continue Watching |
| `sortedChannels` / `sortedEpisodes` | Sort copies of a list (A-Z, IMDb rating, newest) with a small cache; TV Shows episodes sort by `browse.episode_order` |
| `openLetterJump` / `handleLetterJumpKey` | The A?Z letter strip |
| `recordRecent` / `playStream` / `openResumeDialog` | Continue Watching (registry section `MasterChiefRecents`, max 15) and resume prompts; `MainScene.brs` reports positions through `playbackProgress` |
| `upNextEpisode` / `playUpNext` | Up Next: when a series episode finishes full screen, `MainScene.brs` (`showUpNext`) shows a 10 s countdown for the show's next episode (OK plays now, Back cancels) |
| `openVoiceDialog` / `runVoiceCommand` | Voice-enabled keyboard and the spoken command parser |
| `renderTop10` / `handleTop10Key` | The bottom IMDb Top 10 strip |
| `roundBox` | Rounded, tinted panel helper |

### Coordinates and drawing

- The design space is **1280×720**, with `translation = [x, y]` measured from the top left.
- Main areas:
  - Explore panel: `[32,108]`, size 260×438
  - Title area: `[306,108]`, size 552×438
  - Now Selected: `[872,108]`, size 376×438
  - Status line: y = 572
  - Top 10 strip: y = 600
- Rounded shapes use a `Poster` with the 9-patch `pkg:/images/round.9.png`. Tint it with `.blendColor`, not `.color`. Use `roundBox(parent, x, y, w, h, color)`.

## Gotchas (these have broken real builds)

1. **Reserved words.** The device refuses to compile variables named `tab`, `box`, `pos`, `type`, `line_num`, `run`, `stop`, `eval` and similar. The `brs` test runner accepts them, so tests can pass while the TV fails to compile.
2. **CRLF line endings.** `IPTVPanel.xml` uses CRLF. Some editors or tools can merge two statements onto one line, which compiles as garbage. After editing, check that no line contains two statements.
3. **Unquoted associative-array keys** (`{title: "x"}`) are the safest style.
4. **`GetKeyList()` returns `roList`**, which has no `sort()`. Copy it into an array first.
5. Only the device does a full compile check. The tests extract individual functions, so stub any new helper a tested function calls.
6. **Built-in rows.** `BUILTIN_ROWS` in `core/roku_studio.py` must list the same names as `builtinRootRows()` on the device.
7. **Registry size.** Roku gives a channel about 16 KB of registry; keep saved lists (favorites, slots, recents) small.

## Build, sideload, and debug loop

1. Rebuild with **Save & Rebuild** in Studio, or from the Builder.
2. Open `http://<roku-ip>`, sign in as `rokudev`, and use **Install with zip**.
3. To watch the debug console, run `telnet <roku-ip> 8085`. Look for `Playlist loaded:` and any `BRIGHTSCRIPT: ERROR`. The console can replay output from an earlier launch, so watch the timestamps.
4. Run the tests:

   ```
   python -m pytest tests/test_roku_studio.py tests/test_roku_playlist.py tests/test_roku_app.py tests/test_roku_routes.py -q
   ```

   The BrightScript tests need Node.js (`npx brs`).

## `app_config.json` keys read by the TV

`web_app_url`, `guide_api_url`, `custom_logo`, `collection_order`, `title`, `tagline`, `accent` (`0xRRGGBBFF`), `background` (`starfield` or `plain`), `custom_categories`, `explore_rows`, `hidden_rows`, `intro_video` (`pkg:/intro/intro.mp4` or empty).
