# MasterChief TV Roku app

- Playlist entries: 100,000
- Categories: 122
- Theme: dark
- MasterChief Render connection: not configured

The package contains a native Roku SceneGraph player and the complete normalized playlist split into small JSON shards for reliable loading on Roku devices.
The channel icon text and accent color are configurable in the Builder; curated sidebar collections can be reordered or hidden without removing the provider playlist categories.
The Roku browser caches searchable metadata and per-category channel indexes at load time so searches and category counts avoid reprocessing the full playlist.
Search also uses a three-character title/metadata prefix index to narrow typical queries; the left sidebar includes Web Tools Links, sports collections, XXX, Jackie Chan Films, Transporter, Two and a Half Men, Batman, The Big Bang Theory, Curb Your Enthusiasm, BBC Earth, 24/7 Channels, HBO, CINEMAX, SHOWTIME, STARZ, NETFLIX, News Channels, and Series.
Roku cannot run HTML or JavaScript pages. Web Tools Links lists the MasterChief pages to open in a browser on another device; configure a URL reachable from the Roku to show complete links.
The About Me screen identifies the Roku edition and notes that server-backed features remain in the MasterChief web app; JOEY BALLZ appears at the bottom of that screen.
Original non-empty provider group-title labels are kept as separate Roku categories rather than merged into generic genres.
When EXTINF does not provide a group-title, categories are inferred from provider path folders such as movie, series, and live.
Leading numeric labels such as '24/7 X-MEN' are displayed as category '24/7' and title 'X-MEN' when no explicit group-title is supplied.
The Roku browser opens on All Channels, with About Me, Search, Favorites, and the configured smart collections in the sidebar.
Choose Search channels in the category list to open Roku's on-screen keyboard. Press OK on a category to play its first channel, or press Right to browse individual channels.
Press * for search, All Channels, Favorites, favorite management, and the dashboard; press Play to toggle a channel favorite.
Favorites are saved in Roku storage. Channel details include available EXTINF metadata.
HLS/M3U8 and MPEG-TS (mp2ts) are detected and the player retries the alternate HLS/TS format after a playback error. A recognized container does not guarantee its audio/video codecs are supported by every Roku model.
Enable Roku Developer Mode, upload this ZIP through the Roku Developer web page, and install it.
The channel loads only streams you supplied; confirm you have rights to use each stream.
