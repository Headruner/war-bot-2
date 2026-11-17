# 06 · Operations

| Task | Command |
| --- | --- |
| Health | `curl http://localhost:8080/api/health` (status, RSS, ESI stats, universe build, war watcher, scout, alert feed, notification lag summary, event-loop lag) |
| Notification delay | `docker exec evedm evedm notifications lag [--hours 24]` (database only, no network; see "A notification arrives late") |
| Launch history | `docker exec evedm evedm launches` or `GET /api/launches` |
| Logs | `/app/data/logs/evedm.log` (rotating), `docker logs evedm` |
| Self-check | `docker exec evedm evedm check` (dependencies, absolute resource paths, data dir writable) |
| Rank from the console | `docker exec evedm evedm rank Tama` |
| Export characters (backup of tokens) | Characters page > Export JSON, or `docker exec evedm evedm export --out /app/data/backup.json` |
| Backup the DB | stop the container (the WAL is checkpointed on shutdown, so `evedm.sqlite3` is one complete file) and copy it; while running use `sqlite3 evedm.sqlite3 ".backup b.sqlite3"` |
| Update the universe after a game update | `docker exec evedm evedm universe fetch --out /app/data/universe.json.gz` then set `EVEDM_UNIVERSE_FILE=/app/data/universe.json.gz` and restart |

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `missing required settings` at start | set `EVEDM_SECRET_KEY`, `EVE_CLIENT_ID`, `EVE_CLIENT_SECRET` (demo needs only the key) |
| `cannot decrypt token: wrong EVEDM_SECRET_KEY?` | the key changed; restore it or re-add the characters |
| Character shows Re-auth required | its refresh token was revoked (EVE website, password change); use Add character again |
| Sign-in refused (`not_allowed`) | add your character ID to `EVEDM_ALLOWED_LOGIN_CHARACTERS` |
| `invalid_state` after sign-in | the login took longer than 10 minutes or the page was reloaded; start again |
| Log says `journal_mode=WAL unavailable` | the mounted filesystem cannot share WAL memory (some Windows bind mounts); the app already fell back to `delete`. Use a named volume to get WAL |
| Alerts page says "live feed not running" or shows `last error` | `docker logs evedm` for `zKillboard`: no internet from the container, or 403/429 (the feed pauses 10 minutes by itself). `GET /api/health` shows `alerts.polls` growing while it works |
| No **combat** alerts for a structure | combat needs the structure's position: it comes from the Structures page (a registered character has assets there) or the public dataset. Destroyed and firing work without it |
| **Set destination** greyed out | offline character, or it has not granted `esi-ui.write_waypoint.v1`: tick the scope on the EVE application, then Add character again |
| **Set destination** answers "ESI refused (404): is the character online?" | ESI only accepts waypoints for a logged-in character; the online state shown can be up to a minute old |
| Ranking row shows `esi:420` | ESI's error limit was exhausted (often by the structure scout hitting 403s). The client pauses all ESI calls until the window resets and the rows recover by themselves; the scout stops at 60 errors left, the Resolve unknown job pauses there and goes on when the window resets |
| Resolve unknown says "Stopped: ESI error limit reached" (old versions) or shows "Waiting N s for ESI's error window" | No repeated clicks are needed any more: the button starts a background job that waits for ESI's error window and goes on until every structure is done. Leave the page open or come back later (the page shows a running job again after a reload); **Stop** cancels it. A long run is normal when most structures are refused: `evedm structures stats` shows how many unknown structures can still be asked (`askable`) and how many refusals are remembered (`refusal_pairs`); a refused (structure, character) pair is not asked again for `structures.no_access_refresh_hours` (336) |
| Thousands of unknown structures, nearly all refused by ESI (403) | Older versions stored the characters' own ships and containers as structures (fittings, cargo and drone bays point at them). The scout now takes only Hangar, Deliveries and AssetSafety locations that are not the character's own items; every character is read again after the upgrade and the false entries are purged automatically on that scout run. `evedm structures stats` shows `filter_pending` (characters not yet re-read) and `purged_own_items` / `purged_orphans`; `evedm structures probe` shows what the asset locations are |
| Resolve unknown ends with "ESI kept answering with errors" | three passing ESI failures in a row (network, 5xx, 429): nothing was marked checked; start it again later |
| Thera / Turnur shows no systems for a hub | `GET /api/evescout`: check the per-hub counts, `EVEDM_EVESCOUT_URL` and `evescout.hubs`; the list is cached 15 minutes and J-space exits are skipped |
| A notification arrives late | run `docker exec evedm evedm notifications lag --hours 24` and read `reading`. The delay is the sum of: **ESI's cache window** (a character's list is asked again when ESI's copy expires, 600 s: median about 300 s, at most about 600 s, nothing can be done about it); **ESI data age** (`data_age_s`: how old the list already was when ESI sent it; high means ESI itself is late); **late reads** (`late_s` and the `read_late` split: the read started later than planned, because the app was down or restarted, the event loop was blocked (`/api/health` `event_loop.max_s`, WARNING `event loop blocked` in the log) or ESI answered slowly); **errors** (`reads.errors`, `characters.not_read_last_hour`: the character was not read at all; a 420 waits exactly until the error limit ends, other passing errors `retry_s` 60); **the gate** (`characters.excluded_by_gate`: see the next row). The timestamp of a notification is to the minute, so the measured delay is up to a minute too long. **Reading the report:** `delivery_delay_s` (the headline, with `histogram`, `read_on_time` and `read_late`) counts only notifications matched to a read in the log whose delay is at most 1200 s (two windows); `backlog` (matched but older: a character that had not been read for hours), `unmatched` (stored before the read log existed) and `history_ignored` (older than a day) are counted separately and never reach the percentiles; with fewer than 20 notifications in the headline `reading` says "too few samples: N". `data_age_s.ge_300` counts the reads whose data was already 300 s or more old when ESI sent it (share of all reads with a data age); a share of 5 % or more is named `ESI data age`. A WARNING `event loop blocked for N s during <activity>` in the log names the job that held the loop |
| Some characters get no notifications | `evedm notifications lag` lists them in `characters.excluded_by_gate`: a character with fewer than `notifications.min_structures` (default 1; it was 10 earlier) player structures holding assets is not read (`EVEDM_NOTIFICATIONS_MIN_STRUCTURES=0` reads everybody, also before the first asset scan). Also needed: the Notifications tick on the Characters page, the scope `esi-characters.read_notifications.v1` and a valid token. The log says `notifications: reading N of M registered characters` whenever the count changes; `GET /api/health` shows `notifications.lag.excluded_by_gate` |
| An asset safety notification says "zKillboard: no <Type> kill in <System> within 5 min" | the check looked in the live feed and in the zKillboard API every minute for 5 minutes after the notification was stored. "No kill" does not prove nothing was destroyed: the owner may have **unanchored** the structure or it was **abandoned** (items go to safety without a killmail), or zKillboard never received the killmail. Look at `evedm notifications lag` under `zkb_check` (`api_errors`, `api.blocked`): errors mean the API could not be asked and only the feed decided. Settings: `notifications.zkb_check.enabled`, `types` (default `StructureItemsMovedToSafety`), `window_s` 300, `interval_s` 60, `duration_s` 300, `api_enabled` (`EVEDM_NOTIFICATIONS_ZKB_CHECK_API_ENABLED`), `api_url` (`https://zkillboard.com/api`), `min_api_gap_s` 10, `max_resolve` 3 (killmail times read from ESI per check). The three lines: "checking… (n of N)" while pending, "<Type> destroyed in <System> at HH:MM (UTC)" with the kill link, "no <Type> kill in <System> within 5 min". |
| A notification shows Structure type "Unknown" | the notification names no type and neither the scout nor the public structure history knows the structure; a type whose name ESI could not give is asked again after an hour. Discord leaves the field out |
| `evedm structures stats` shows `dock_search.capped` above 0, `first_pass_incomplete` stays above 0, or "can dock, no assets" looks incomplete | `capped_terms` counts terms (a full system name) that still returned `dock_search_cap` structures or more: what came back is kept but the list for that system may be cut off. A character needs about 21 runs for its first pass (`structures.dock_search_max_terms` 200 per run); `characters_searched`, `passes` and `with_errors` show progress (403/401: the scope is missing or the token was revoked, Add character again). Prefixes with punctuation (H-PA29 gives "H-P") are not verified live: run `evedm structures search-probe --self-test` and apply its `recommendation` (`dock_search_punctuated: full`) |
| The mail scan finds nothing | the character has not granted `esi-mail.read_mail.v1` (it must be ticked on the EVE application first, then use Add character again); `evedm structures stats` shows `mail.readers` (characters with the scope), `mail.characters_scanned`, `mail.with_errors` and `mail.finds`; a mail is only used when it holds a structure link of an Upwell type with an ID of at least 1e12 and is not older than `structures.mail_max_age_days` |
| Ansiblex mode shows no gates | the character has not granted `esi-search.search_structures.v1` (Add character again) or sees no gate in the structure search; `ansiblex.refresh_hours` (6) controls re-reading |
| `data directory /app/data is not writable by uid 10001` | Linux host folder owned by another user: `sudo chown -R 10001:10001 data`, or use a named volume |

## Settings page

The **Settings** page (`/settings`) changes the configuration without editing files. Only a main named in
`web.admin_characters` (names or character IDs; `EVEDM_ADMIN_CHARACTERS`, comma-separated; the shipped example sets
`Shadowed Mio`) can see it, and only when signed in through EVE SSO; with `web.auth: none` nobody can. Everyone else
gets 404 for the page and `/api/settings` and sees no menu entry.

- **Where the values go**: `data/settings.yaml` on the host (`/app/data/settings.yaml` in the container), next to the
  database. It holds only the values that differ from the configuration files. Precedence, lowest to highest: defaults,
  YAML files, environment variables (`.env`), `settings.yaml`.
- **Undo**: **Reset** next to a field (then Save), or stop the app, delete `data/settings.yaml` and start it: the
  configuration files apply again. If the file makes the configuration invalid at start-up (edited by hand, or after an
  upgrade), the whole file is ignored, an error is logged and the page shows a note.
- **Applied at once**: most values, and the three Discord notifiers are rebuilt after every save (new token, channel,
  role or switch is used by the next post). A **restart** badge marks a setting read only at start-up (for example
  `log_level`, `eve.client_id`, `web.session_days`, the `enabled` switches of whole features); the save result lists
  the changed ones that need a restart.
- **Restart app**: stops the process cleanly (SIGTERM). Under Docker Compose (`restart: unless-stopped`) the container
  is back within seconds; a process run outside Docker just stops and must be started by hand.
- **Not editable here**: `data_dir`, `universe_file`, `demo`, `sqlite_journal`, `web.host`, `web.port`, `web.auth`,
  `web.admin_characters`; `web.allowed_login_characters` must keep the administrator's own character ID.
- **Secrets** (`discord.bot_token`, `eve.client_secret`) are never sent to the browser and are stored encrypted with
  `EVEDM_SECRET_KEY`. Every save is logged at WARNING level with the administrator's name and the names (not the
  values) of the changed settings.
- **Secrets in Git**: `data/settings.yaml` (any `settings.yaml`), `.env` variants, `config/evedm.yaml`, local and secret config files, key and certificate files and `*.sqlite3*` are listed in `.gitignore` and are never committed (the demo database `data/demo/*.sqlite3` is the exception). `config/wars.yaml` is tracked and holds only `${EVEDM_DISCORD_BOT_TOKEN}`. A literal Discord bot token in a file or a test makes GitHub push protection reject the push; build test tokens at run time. A token that was committed or pasted anywhere shared must be reset in the Discord developer portal.
- **Backup**: copy `data/settings.yaml` with the database. Its secrets can be decrypted only with the same
  `EVEDM_SECRET_KEY`.

## Notification channels

Every character notification type has **its own channel or webhook**: the **Notification channels** card of the Settings
page lists the types of the groups (asset safety, structure attacked, structure state, starbases, customs offices /
skyhooks / dens, sovereignty), each headed by the short name of its Discord message (`ABANDONED`, `ASSET SAFETY`,
`UNDER ATTACK`, ... ; a type without a short name shows its first two words) with the ESI type under it. Per row:

- a **channel ID** (the bot posts; needs `EVEDM_DISCORD_BOT_TOKEN` and access to the channel) or a **webhook URL**
  (`https://discord.com/api/webhooks/<id>/<token>`: posted without the bot, so it works with no bot token). A webhook URL
  holds a token: it is saved to `data/settings.yaml` (mode 600) and, in the database, only its ID is remembered;
- an optional **role ID**, pinged with every message of that type;
- **Test**, which posts a test message to that destination.

A row left empty means the type is not posted (there is no fallback to the wars channel). **Fill: Structure
notifications** fills the empty rows with the example channels, **Reset channels** goes back to the configuration files.
The same data is `notifications.discord.channels` in `evedm.yaml`:

```yaml
notifications:
  discord:
    channels:
      StructureUnderAttack: {channel_id: "111111111111111111", mention_role_id: "333333333333333333"}
      StructureImpendingAbandonmentAssetsAtRisk: {channel_id: "https://discord.com/api/webhooks/<id>/<token>"}
```

**Upgrading**: when `channels` is empty and the configuration still has notification rules or a single
`notifications.discord.channel_id`, they are turned into channels once at start-up (the first rule wins; place filters are
dropped, a type has one channel) and a warning is logged. After that, delete the old values from `evedm.yaml`.
`notifications.discord.max_age_min` still applies: nothing older than an hour is posted.

## Discord rules

**Discord rules** send structure **alerts** to several channels, each with its own filter. Edit
them on the Settings page, in the **Discord rules** editor (add alerts rule, duplicate, move,
delete), or as `discord.rules` in `evedm.yaml`; the page saves them to `data/settings.yaml` like every other setting and
they take effect at once, without a restart.

- **Rules and the single-channel settings**: while alerts have no rule, their single channel (`alerts.discord.*`) works
  as before. As soon as there is one rule, even a switched-off one, only the rules count for alerts: the single channel,
  its switch, its kinds and its role are not used. Wars are not affected (one channel). Delete all rules to go back to
  the single alert channel.
- **Keys** (an empty list means "any"): `name`, `source` (`alerts`), `enabled`, `channel_id`
  (numeric), `mention_role_id` (pinged with every message of the rule), `space` (high, low, null, wormhole), `regions`,
  `exclude_regions`, `systems`, `exclude_systems` (names; unknown names are refused on the page; exclusions always win;
  an item without a solar system passes only rules that ask for no place). Alerts only: `kinds` (destroyed, combat,
  firing), `min_isk`, `core_drops_only`, `capitals_only`, `owners`, `exclude_owners` (corporation or alliance IDs of the
  structure's owner; alliance members come from the war census, so an alliance it has never seen does not match yet).
  At most 50 rules.
- **Example**:

  ```yaml
  discord:
    rules:
      - name: Null-sec kills
        source: alerts
        channel_id: "111111111111111111"
        mention_role_id: "333333333333333333"
        kinds: [destroyed]
        space: [null]
      - name: Home kills
        source: alerts
        channel_id: "222222222222222222"
        kinds: [destroyed, combat]
        regions: [Delve, Querious]
  ```

- **Several rules**: what matches several rules is posted to each of their channels, once per channel (two rules with the
  same channel give one message). A notification keeps one message per event and channel, edited when more characters
  receive it or the zKillboard line changes. `alerts.big_kills_only`, `alerts.min_value_isk`, `alerts.ignore_group_ids`
  and the combat cooldown (now per structure and channel) still apply before the rules.
- **A broken channel**: a channel that refuses the bot (403 no access, 404 deleted) is skipped for that item and logged
  (`discord`, WARNING); the other channels still get it. A temporary Discord failure or a rejected token keeps the item
  queued and the retry posts only to the channels still missing. Fix the channel or the bot's permissions
  (View Channel, Send Messages, Embed Links) and use the rule's **Send test message**.
- **Test a rule**: press **Send test message** on the rule (it posts to the rule's channel); then wait for a matching alert
  or notification. A rule that is wrong is refused on save, and the message names it ("rule 2 (Home attacks): ...");
  the same check runs at start-up for `evedm.yaml`.
- **Data**: `alert_posts` records where each alert was posted (schema v21; channel empty = the single channel); for
  notifications `notification_posts.event_key` ends with `|<channel id>` for a rule's channel.

## Structure scout diagnostics

`docker exec evedm evedm structures stats` prints the resolver's numbers from the database (no network). `docker exec evedm evedm structures probe` reads the asset pages of a few characters (`--characters 5`, `--character ID`, `--max-pages 50`, `--samples 5`) and prints, per `location_type` and `location_flag`, how many distinct location IDs are resolved, refused, new, gone or unknown to the database, and how many are the character's own items, to show which asset locations are really Upwell structures; it only reads ESI asset pages and writes nothing to the structure tables.

**Dock search.** Besides assets, the scout asks ESI's character search for the structures each character may dock at (`esi-search.search_structures.v1` and `esi-universe.read_structures.v1` both needed). Live ESI matches the **start** of a structure name, needs 3 or more characters and finds nothing for punctuation-only terms (" - " and " » " return 0), so each character is searched with the 3-character prefixes of all solar system names (about 4 100 distinct prefixes), its own region first. Settings under `structures:` in `config/evedm.yaml` (an old `dock_search_term` is ignored with a log line):

| Setting | Default | Meaning |
|---|---|---|
| `dock_search_enabled` | true | switch the search off (rows already stored age out) |
| `dock_search_hours` | 24 | after its first complete pass a character is searched this often; until then every scout run goes on (a passing ESI error does not hold it back) |
| `dock_search_prefix_len` | 3 | prefix length of system names, 3 or more |
| `dock_search_cap` | 500 | a result this long counts as cut off: the prefix is split into the full system names behind it |
| `dock_search_max_terms` | 200 | searches per character and due run; a stored cursor goes on at the next one, the end of the list completes a pass |
| `dock_search_punctuated` | `prefix` | `full`: systems whose prefix has punctuation (H-PA29) are searched by full name instead |

Load with the defaults: 200 searches per character and hourly run, so 38 characters send about 7 600 calls per hour (2 per second) until the first pass is done, about 21 runs or 21 hours; afterwards one due run per day, 7 600 calls per day (about 320 per hour), and each character is fully refreshed about every 21 days. If that refresh is too slow lower `dock_search_hours` (6 gives about 5 days at 30 000 calls per day). Searches are not cached in memory and are plain 200 answers (they cost no ESI errors).

`evedm structures stats` has a `dock_search` block (`terms`, `eligible_characters`, `characters_searched`, `first_pass_incomplete`, `passes`, `capped`, `capped_terms`, `with_errors`, `access_rows`, `dockable`, `dockable_without_assets`, `dockable_unresolved`). `docker exec evedm evedm structures search-probe --character ID [--term TEXT ...]` runs the given terms (default: " » ", the prefix and the full name of the character's last known system) and prints the `count`, `hit_cap` and 5 `sample` IDs per term. `evedm structures search-probe --self-test [--character ID ...] [--limit 12]` (default: up to 5 characters with the most sightings) searches resolved structures the character sights or may dock at by their 3- and 4-character system prefix and full system name, grouped by name shape (plain letters, hyphen early or late, space, leading digit, J-space), reports for each shape how often the known structure ID was found, and prints a `recommendation` and `recommended_settings` (for example `dock_search_punctuated: full`) plus an `ansiblex` section: the live " » " count for up to 3 characters with stored gates next to the gates stored for them. A miss can also mean the character lost docking there (assets do not prove access), so only shapes where the full name hits and the prefix misses count against the prefix. Nothing is stored (a token refresh may be written).

## Mail scan (structures named in in-game mails)

The scout opens the mails of every registered character that granted `esi-mail.read_mail.v1`, looks for a structure link
followed by its owner corporation's link (what a pilot gets by dragging both into a mail) and adds the structure to the
shared list with the source "named in mails". It reads the headers (`GET /characters/{id}/mail/`, 50 per page) and the
body (`GET /characters/{id}/mail/{mail_id}/`) of each mail not parsed before, once per mail even when it went to several
characters, and keeps only structure, type and corporation IDs, the link text, the mail ID and the mail's timestamp; no
mail body, subject, sender or recipient is stored or logged. It runs in every scout run after the dock search for each
character that is due, and first in **Resolve unknown** (whatever `mail_refresh_minutes` says).

| Setting (`structures:`) | Default | Meaning |
|---|---|---|
| `mail_enabled` | true | `false` switches the scan off: no mail is read or asked for, finds already stored stay in the list |
| `mail_refresh_minutes` | 60 | a character's mail is read again after this long |
| `mail_max_pages` | 4 | header pages (50 mails each) read per character and run |
| `mail_max_age_days` | 30 | older mails are never opened |

There is no environment variable for these; set them in the YAML file (`config/evedm.example.yaml`, `EVEDM_CONFIG`).

What an operator sees: the scout's last run (`scout.last_run` in `GET /api/structures`, the "structure scout:" log line)
has `mail_characters` (characters read in that run), `mails_read` (bodies opened), `mail_found` (structures found) and
`mail_errors` (characters whose read failed); the Resolve unknown state has `mails_read` and `mail_found`;
`GET /api/structures/stats` and `docker exec evedm evedm structures stats` have a `mail` block with `enabled`,
`readers`, `characters_scanned`, `with_errors`, `mails_parsed`, `finds`, `finds_with_owner` and `finds_read_by_esi`
(the finds ESI has read since). The scan stops while ESI's error window has 60 or fewer errors left; a passing ESI error
keeps the character due for the next run, a refusal (401, 403) waits the whole interval. A character without
the scope (added before the upgrade and not added again) is never read. EVE SSO grants all requested scopes or none,
so a player cannot decline this one alone; an operator switches the scan off for the whole instance with
`structures.mail_enabled: false`, or by leaving `esi-mail.read_mail.v1` out of `EVE_OPTIONAL_SCOPES`.

## Local structure index (names for structures nobody here may read)

`python -m evedm.structure_index_build` (also `scripts/build_structure_index.py`; Python 3.10+, standard library only) builds `data/structure-index.jsonl`, the flat
list the Structures page falls back on. Run it on a machine that can reach the dataset hosts; the `data/` folder is
not in git and not in the Docker image. **Daily rebuild inside the container:** set `EVEDM_STRUCTURE_INDEX_JOB=1` in `.env` and run `docker compose up -d`; the app then rebuilds the list every 24 h (`EVEDM_STRUCTURE_INDEX_JOB_HOURS`), the first run downloads about 700 MB into `data/structure-sources/`, later runs only the new daily files (about 5 MB a day). Check it at `GET /api/health` (`structure_index_job`) and in the log (`evedm.index_job`). Or build it elsewhere and copy the result into the volume mounted at `/app/data`.

```
python scripts/build_structure_index.py              # download everything, then build
python scripts/build_structure_index.py download     # only download; finished files are skipped on a re-run
python scripts/build_structure_index.py build        # only merge what is on disk
python scripts/build_structure_index.py --year 2025 --only everef,sde
python scripts/build_structure_index.py --list-file urls.txt   # EVE Ref history URLs, one per line, if the listing fails
```

| Downloaded to `data/structure-sources/` | From |
| --- | --- |
| `adam4eve/*.csv` | every file of `https://static.adam4eve.eu/IDs/` (refreshed on each run, one at a time: the host answers 429 to bursts) |
| `everef/structures-latest.v2.json` | `https://data.everef.net/structures/structures-latest.v2.json` (refreshed with If-Modified-Since) |
| `everef/history/<year>/...` | every file in every folder of `https://data.everef.net/structures/history/<year>/` (a finished file is never fetched again) |
| `sde/eve-online-static-data-<build>-jsonl.zip` | the latest CCP Static Data Export (`static-data/tranquility/latest.jsonl` names the build; older copies are removed) |

A structure ID seen in several files becomes one line: the newest observation wins field by field and older ones only
fill what it lacks. `data/structure-index.meta.json` records when it was built and how many observations each source
gave. The scout reads the list on every run; `structures.index_file` points elsewhere.
