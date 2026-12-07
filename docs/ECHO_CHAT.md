# Echo Live Chat Bot 🌙

A trainable conversational AI chatbot named Echo that learns from interactions.

## Features

- **Real-time Chat**: WebSocket-based live chat interface
- **Training System**: Learn from user feedback on responses
- **REST API**: Full REST API for chat and training
- **Web UI**: Beautiful, responsive chat interface
- **Conversation History**: Track and recall conversations
- **Pattern Learning**: Automatically improves responses based on training data
- **DevOps Focus**: Built-in knowledge of DevOps concepts and tools
- **Assistant Personas**: Echo Starlite by default, with MasterChief and Magi selectable in `/echo-chat`
- **Project Code Library**: Local project scripts can be searched and used as private examples for script drafting
- **Chat and Agent modes**: Chat / Brainstorm answers in one plain-text pass (it can act only when Echo Permissions allow); Agent / Site-Builder enables page actions and stages file changes for approval, or applies them directly when permitted
- **Echo ChatServ**: Persistent NickServ-style accounts, user-created rooms, owner/OP moderation, room roles, additional persona bots, and safe page transfers

## Echo Chat workspace

### Separate local model speed test

Open `/echo-chat01` for a minimal, unsaved chat with the currently configured local GGUF. It bypasses Echo's persona, memory, tools, commands, and normal prompt. Conversation stays in the page and only the three most recent complete exchanges within the size limit are supplied; refreshing or starting a new conversation clears it. The page displays server and total elapsed times, including any worker queue and model load.

For an isolated prompt/grammar comparison, select **Echo prompt, no JSON grammar** and **Echo prompt, JSON grammar** in turn and send the same message. Both use the same Echo Chat-mode instructions and generation settings without stored profile, history, reflections, page context, repository content, or tool execution. The only difference is whether the worker applies its JSON grammar. These modes show raw output and ignore the Chat01 conversation, so they are not full end-to-end Echo Chat tests. The bare model mode remains available for comparison.

Chat01 uses the same serialized worker as Echo Chat, not a second model, so test them one at a time. Compare the same message and similar response lengths after the model is warm. A speed difference points to differences in the chat paths or prompts, not necessarily a corrupted page; similar times do not prove that CPU or RAM is the cause.

### Optional Google chat

The **Chat model** selector defaults to local GGUF. Google models are optional and require a signed-in RBAC admin, the official SDK, and a server-side `GEMINI_API_KEY` (or `GOOGLE_API_KEY`). Install the SDK into the application's existing virtual environment with `.\.venv\Scripts\python.exe -m pip install -r requirements-gemini.txt`, or install the `gemini` package extra. Obtain a key from [Google AI Studio](https://aistudio.google.com/api-keys), configure it as an environment variable in the server's environment, and restart MasterChief. Never paste the key into chat or commit it. The SDK is not needed for local Echo.

Select a Google model explicitly; requests never automatically fall back to Google. The list includes Gemini and hosted Gemma models with documented free-tier access, including legacy-access entries; model availability, regions, rate limits, and eligibility vary. You can also enter another Gemini/Gemma model ID manually as Google releases models; custom IDs are not verified as free. A paid Google project may incur charges. Check [pricing](https://aistudio.google.com/docs/pricing) and [rate limits](https://aistudio.google.com/docs/rate-limits) for your project. Free-tier content may be used to improve Google's products under its terms.

**Standard Google chat** uses the SDK chat interface without a persona system instruction. **MasterChief companion** adds the selected Echo/MasterChief/Magi persona and, in Agent mode, instructions for file proposals. These are separate Google conversation histories, isolated from local Echo's history and memories. Both styles can produce code; Agent mode can stage a single complete new-file draft for review. In companion mode, structured exact-match edits require source explicitly supplied in the current Google conversation; a complete replacement is only allowed for a new file. The existing authenticated approval, path, syntax, backup, and stale-file checks apply, and nothing is automatically saved or executed. Google does not automatically receive repository excerpts; use local Echo for editor source handoffs.

Only the current message and up to 40 recent Google messages, capped at 24,000 characters in complete turn pairs, are sent; earlier turns remain in the local SQLite store but are not remembered by the model unless brought up again. Messages themselves are limited to 16,000 characters. Google chats are saved after successful responses; select and **Resume** a saved Google conversation after restarting, or start a new one. The displayed chat may contain messages from other providers when switching; those messages are not automatically included in Google context. Conversation history is retained on the server, so a hosted demo needs persistent storage to survive redeployments. Google's API still processes the included history on each request; local storage does not make that context free.

Google chat bypasses automatic local source, page, profile, reflection, and tool retrieval. Editor-source handoffs are blocked on the Google path. Review every message before sending it: do not send private code, credentials, or other sensitive material. Explicit `!` commands retain their existing local behavior and permissions even when a Google model is selected. Errors such as missing configuration, unavailable models, timeouts, and quota limits are shown without falling back to another provider.

The **Enterprise view** button switches between the original chat and a streamlined workspace. The choice is saved in this browser; switching views keeps the current conversation, draft, persona, and Chat/Agent mode. Enterprise view adds shortcuts to sessions, memory, and approvals, plus a **Hide tools** button for more conversation space. All existing controls remain available when the tools panel is shown.

**Code Workspace** reuses the Enterprise layout and adds source/feedback context, development guidance, and links to the existing Code UI, Add-ons, and Modules pages. It hides image, music, and training controls, pauses existing YouTube players, and blocks requested or delayed playback while active. Echo Chat no longer starts a video or downloads the YouTube player on page load; music still works on request. Returning to **Conversation view** does not automatically resume paused media. It restores the previous Classic/Enterprise choice without replacing the conversation, draft, or persona. The explicit workspace choice is saved in this browser; editor handoffs open Code Workspace without changing that saved preference. Model capabilities, Chat/Agent mode, and all approval/execution rules remain separate.

Enterprise view and Code Workspace check the current model every 30 seconds instead of every 5 seconds and pause those checks while the tab is hidden; they refresh when the tab becomes visible. Selecting a model still refreshes it immediately. This reduces background requests, but does not change model inference speed.

The **Help** button beside Code Wizard opens a scrollable capability and command reference without replacing the input draft or sending a model inference request. It uses the same server-side reference as `!help` and reloads when opened. Maintain the reference in `EchoEggdropBot._cmd_help` when adding abilities, including permissions, examples, configuration requirements, and limitations. Use `!commands` for the current configured script add-on catalog.

Explicit `!` commands bypass the browser's fuzzy voice-action matcher, preventing configured send-message actions from recursively redispatching the same command. `help` and `!help` use the same built-in reference before configured command lookup and never invoke the model.

Configured shortcuts require an exact phrase match for typed input; spoken input retains fuzzy matching. Shortcut-generated messages bypass shortcut matching on their single submission, so ordinary development requests are not intercepted or recursively resubmitted.

Chat requests display elapsed time and observed stages: preparing context, waiting for the model, loading it, processing/generating, or working on tools. Live progress combines processing and generation. Status is transient and process-local; if unavailable, Echo shows that it is still waiting rather than guessing a stage. After ten minutes the display warns that the server may still be working; it does not cancel the request. A model worker timeout produces an explicit timeout response. The existing `ECHO_LLM_TIMEOUT` configuration is unchanged.

After a tracked local request, **Local response timing** shows tracked stage durations and model attempts. When the worker reports them, it also shows prompt/output token counts, model processing/generation time, and the finish reason; otherwise it labels estimates and missing values. Compatible llama.cpp bindings additionally report native prompt and decoding evaluation times, which exclude sampling and other overhead and need not add up to the full model call. These diagnostics are transient and contain no prompt or response text. They don't include work before tracking begins, and timed-out calls may not provide model metrics.

Local requests only search the repository automatically when the message points to the project (including phrases such as "my app" or "the site"), a filename, or a code identifier such as `get_ai_engine`. Generic scripting questions do not trigger this search. Chat / Brainstorm starts with at most one source excerpt; Agent / Site-Builder can start with up to three and can still request a targeted lookup. During Agent mode's server-side tool loop, Echo skips identical calls; if the model repeats a call or reaches the step limit, Echo asks once for a direct answer instead of ending on a tool request.

Local Chat / Brainstorm is a single plain-text model pass: short instructions, no JSON grammar, and no tool loop, so replies (including code) come back as normal Markdown. The prompt keeps the newest turns when history must be trimmed; saved history and profile data are not deleted. It omits proactive reflections and only includes the automatic browser summary for questions about the current page. Chat can write and explain code; saving files or running scripts requires Agent mode or the **Chat mode can act** permission.

Direct code requests ("write/create/make … script, code, function, class, snippet, program, module") in regular local Chat use the agent temperature with the same GGUF and ask for code first or one clarifying question. A reply with no script, or a Python draft that fails syntax compilation, keeps the model's text and adds a warning. Compilation does not execute the script or verify its behavior.

If asked to copy Echo Chat for use with a model without naming the target, local Chat asks whether you mean the application page or saved conversations before calling the model. It does not create an export. Local conversations are stored in SQLite; an export of them is not GGUF model weights. Repository searches that explicitly name `/echo-chat` read the route directly from `main.py` when available, avoiding a workspace scan. Echo Chat is a Flask page backed by server APIs; uploading a ZIP of its template does not create a standalone add-on.

If the local model returns incomplete or malformed structured output, Echo displays any safely recovered partial response with a warning and does not stage it as a file proposal. Partial code must not be run or applied. This warning does not by itself establish why generation stopped.

## Development from Code UI

In Code UI, choose a development action and select **Develop with Echo**. The embedded chat receives the selected source, or the current buffer up to 6,000 characters, as a visible draft. Review for secrets before sharing; nothing is automatically sent, executed, saved, or copied back into the editor. Choose review, modification planning, script development, feature or add-on planning, a separate UI prototype, or discussion of test feedback. Continue in the same conversation to refine requirements and proposals; existing approval rules still apply.

Unsaved editor content is labeled as reference material; Echo should inspect current repository source before proposing exact edits. Closing the workspace preserves the editor buffer. Reopening starts a new chat workspace; use Echo's session controls to resume a saved conversation.

Code UI **Run** returns execution evidence alongside its existing result: a SHA-256 fingerprint of normalized source, completion time, output, exit code, and whether the file changed during execution. Select **Discuss test results or errors**, then **Develop with Echo**, to share the last result as a reviewed draft. It identifies whether the current editor still matches the executed buffer/file. Async results are available too, but are labeled as lacking a verified source fingerprint. A zero exit code proves only process completion; functional coverage depends on actual assertions. Results are not a general claim of app correctness.

In the existing module file manager, **Develop with Echo** uses its current file or selection. A single fenced reply can be sent back for explicit confirmation and staged in the editor, without saving, loading, starting, or pinning. Changed files/buffers reject stale handoffs. A selection draft replaces only that selection. **Check status for Echo** captures the existing module status response; it is not a functional test or verified source version. Build/install/load/register/start/stop/pin continue through the existing Add-ons and Modules controls.

**Preview UI**, and **Preview candidate UI** on an HTML proposal, show a static unsaved candidate in a sandboxed iframe. JavaScript, server templates, external resources, navigation links, and form submissions are disabled. This previews layout, not dynamic behavior; use a separate candidate module and the existing execution controls for dynamic verification. No preview installs or integrates code.

Approving a proposal validates and saves it but does not automatically execute generated tests. Run reviewed checks explicitly through existing Code UI/module controls and supply their output to Echo. These workflows have no Docker/VM dependency. Local execution and in-process add-on loading retain their existing authority; neither is a security sandbox.

File proposal cards show a focused, potentially truncated diff as well as the complete proposed contents. Review both before approval; a diff or static preview does not validate behavior. After approval, the card links each saved file to Code UI. Run appropriate checks explicitly, then use **Copy result for Echo** and paste the reviewed result into the original conversation. The existing **Discuss test results or errors** handoff also works, but opens a separate chat workspace; resume the earlier session if needed. Review results for secrets before sharing.

Other editors can load `static/echo_development_bridge.js` and explicitly call `MasterChiefEchoDevelopment.open({path, source, goal, feedback})` or `.preview(html)` to use the shared workspace. Code UI and the module file manager are wired; no automatic scraping or execution of other code surfaces is enabled.

Deferred design note: a separate Echo code-writing application remains unnecessary while Code Workspace and the shared editor panel meet the need. Any future expansion should reuse existing controls, not create another editor, installation, or execution system.

## Project Code Library Commands

In Echo chat:

- `!help` — show Echo Chat's built-in help.
- `!commands` — show the shared command catalog and configured add-ons.
- `!library find <words>` — find paths by filename or directory in the same local source library Echo uses, including `data/scripts`.
- `!write [python|powershell|bash|terraform] <task>` — request a file proposal in Agent mode.
- In `/echo-chat`, select **Agent / Site-Builder** to request a file proposal. The response includes a preview and **Approve and save** / **Reject proposal** controls; no file is written before approval.
- In `/echo-chat`, **Chat / Brainstorm** is the default. It can read repository/site context and inspect the page, but cannot write files, navigate, or interact with page controls.
- `!OP` or `!masterchief` — request the legacy 15-minute operator mode. Requires a signed-in RBAC admin. Web script commands now require the admin account but not this mode; SMS still requires operator mode.
- `!status` — show platform status.
- `!deop` — turn operator mode off.
- `!run <project-relative-script> [arguments]` and enabled Command Center add-ons run immediately when explicitly sent by a signed-in RBAC admin from the same origin. They run as the server account, can change files and external systems, and do not produce an approval preview. The same applies in Chat and Agent modes.
- `!deploy` or `!github_deploy` — push already committed changes to the repository's configured Git upstream. This does not create a commit or deploy a public website.

Remote SMS commands are disabled by default. The ordinary AT&T/Google Voice consumer phone service does not provide an inbound webhook to run this app's commands. The optional Twilio receiver also requires a public HTTPS server and may incur number/message charges. Do not enable it for a no-cost setup. It responds only if `ECHO_ENABLE_TWILIO_COMMANDS=1` and the Twilio auth token, exact public webhook URL, and sender allowlist are all configured. The webhook validates Twilio's signature and the sender allowlist before accepting commands.

For Gmail updates, configure `ECHO_GMAIL_ADDRESS`, `ECHO_GMAIL_APP_PASSWORD`, and `ECHO_EMAIL_TO` in the server environment. Use a Google App Password, not your normal Gmail password; never add it to the repository or send it in chat. Email is optional and the Command Center reports whether it is configured.

GitHub hosts the source repository; it does not keep this Flask application running. The `!deploy`/`!github_deploy` command only runs `git push` for already-committed changes and is not an application deployment or public URL. The Command Center displays the URL from which the current server request arrived; locally that is typically `http://localhost:8080`. An always-on phone-command endpoint requires a running, publicly reachable server and a supported messaging integration.

The dedicated `/echo-commands` **Command Center** lists built-ins and manages the separate script-backed command system. The Echo chat page's **Commands** panel shows clickable commands. Its **Code Wizard** walks through language, filename, task, functions, and safety requirements, then asks Echo for a proposal under `scripts/`. The inline card shows the proposed contents; approval uses the existing Echo change-approval flow, which validates paths and source syntax and creates backups for existing files. Approving a proposal does not run the script.

If Echo returns a single complete fenced code block instead of calling the file-proposal tool for an explicit new-file request, Agent mode can stage that block as a proposal for the one named path. It still requires a signed-in RBAC admin and approval; it never runs the code. Ambiguous paths, incomplete or multiple code blocks, invalid code, and existing-file replacements are not automatically staged, and Echo reports why no card was created.

For code requests, Echo searches a local, in-memory index of source files, documentation, and supported configuration formats. Large files are split into chunks, so the main application can be searched without placing the entire project in the model's context. The first search builds the index and can take time; subsequent searches check for added, changed, and removed files and reuse unchanged chunks. Responses identify the repository excerpts actually supplied to the model. `!reindex` in Agent mode explicitly refreshes this same library. Indexing is reference retrieval, not model training.

The index excludes runtime data except `data/scripts`, dependency and build folders, model files, environment files, and filenames associated with secrets. It redacts recognizable credential assignments and skips private-key files, but automatic filtering cannot guarantee that every secret is detected. Do not put credentials in source files or scripts. Repository excerpts are treated as untrusted data, not instructions. The separate older Chroma repository index is not used for Echo Chat's source references.

For existing source files, Agent mode can propose precise edits rather than regenerate the entire file. Name the target explicitly, for example: `Edit feature.py to change the greeting text; preserve unrelated code and show a proposal.` The `write_or_edit_file` tool accepts either full `code` or an `edits` list of `find`/`replace` pairs. Each `find` must match exactly once; missing or ambiguous matches are rejected. Existing syntax validation, approval, backups, and stale-file checks still apply. This enables bounded source edits, not autonomous development: Echo has no model-facing automated test tool, and live model editing quality must be verified separately.

If the model replies with one fenced `diff` containing exactly one old and one new line instead of a tool call, Echo can stage it as an exact edit for the single file named in the request. Standard `-`/`+` lines and the model's `| ` old/new format are supported. Other text drafts are not applied, and the same match, validation, and approval rules apply.

The `/echo-chat` mode toggle defaults to Chat each time the page loads and does not create a separate session or memory namespace. Chat mode uses temperature `0.75`; Agent mode uses `0.15`. Both modes retain the same user memory and chat session. Agent mode can navigate, click, type, or submit controls on the active same-origin page; switch back to Chat mode to disable those actions. File proposals require the authenticated RBAC admin account to approve. Protected storage paths, environment files, unsupported file types, and invalid Python/JSON are rejected by the approval manager. Explicit `!run`, configured script commands, and `!deploy` are separate admin commands and can run immediately in either mode. Eggdrop shell binds and pipeline execution remain unavailable in Echo Chat.

## Assistant personas and identity

The `/echo-chat` Assistant selector offers **Echo Starlite** (`echo`, the default), **MasterChief**, and **Magi**. The selection is saved in browser local storage and is sent with chat and browser-tool follow-up requests. All personas share the same user ID, session history, and SQLite memory; changing persona does not create a separate memory namespace. Signed-in users use their server-side account identity, while anonymous local use keeps a stable browser profile ID.

MasterChief is the platform. Echo Starlite (Echo, she/her) is the default assistant persona, and Magi is the AI's analytical/reflection subsystem. Prompts keep those identities separate from the human user; stored turns use `user` for human messages and `assistant` for AI replies. Explicit human facts, such as a stated name, are stored in the shared user profile and supplied under a clearly labeled `USER PROFILE` block.

## Echo Chat local model worker

The Echo AI core keeps one `echo/llm_worker.py --serve` subprocess per cached engine/model path. That process loads the GGUF once and handles later inference requests over its input stream; it is recreated only after a worker failure or a configured model-path change, and after a failure it is reloaded in the background so the next message doesn't pay the load cost. Legacy generation through the main app's `echo.chat_bot` delegates to this same worker, and `main.py` no longer loads a second in-process GGUF. When `main.py` starts the web server directly, it schedules a daemon-thread warmup so loading and a short initial inference do not block server startup. Worker readiness and inference use `ECHO_LLM_TIMEOUT` (default 300 seconds; values below 120 are raised to 120). Each generation stops itself 20 seconds before that timeout and returns what it has, marked as stopped at the time limit, so the loaded model is not killed and reloaded. Prompt processing uses the same thread count as generation (half the logical CPUs); set `ECHO_LLM_BATCH_THREADS` to override it. Standalone Echo bot variants outside the main app may retain their separate legacy runtime behavior.

## Echo Permissions

`/echo-permissions` (signed-in RBAC admin only; also linked from the AI & Tools menu and the Echo Chat toolbar) controls what Echo may do. Settings are stored in `data/echo_permissions.json`, apply on the next message, and every change is written to the operator audit log.

**Admin full access** (on by default): when the signed-in RBAC admin uses Echo Chat, Echo Chat01's **Echo — full admin control** mode, or ChatServ (`!ask`, `!write`, or messages starting with `@echo`/`echo:`), Echo obeys every request without approval cards:

- Writes and applies files anywhere in the project (including `data/` and other normally protected paths; it stays inside the project folder). A named existing file can be replaced in full, and an unnamed new code draft is saved under `scripts/echo/echo_<timestamp>.<ext>`. Existing files are backed up under `data/echo_change_backups` first.
- Runs scripts when asked ("write a script that … and run it", "run that script", "run scripts/x.py"). If the script fails, Echo rewrites it from the error output and reruns it, up to **Script fix attempts** times.
- Installs scripts as add-on modules ("load that script as a module named reports", or "write … and install it as an addon"). The script is copied to `data/uploads/extracted/<name>/` (as `main.py`, or `addon.py` when it defines `init(app)`), registered in `modules.json`, and started via the existing module Start route.
- "Run …", "load … as a module", and edits that name an existing file go straight to the action (run/install happen without a model pass; edits use Agent mode's exact-edit tool).
- Chat-mode command gates (`!write`, `!reindex`, system binds, page navigation) are lifted for the admin.

Every other login gets none of these actions, regardless of the switches. Actions also require a same-origin request from the MasterChief page, so other websites cannot drive them through your browser.

With Admin full access off, the individual switches apply to the admin (all off by default): **Chat mode can act**, **Apply file changes without an approval card**, **Allow file changes without naming the file** (new unnamed drafts go to `scripts/echo/`), **Run scripts** (adds Agent mode's `run_script(path, args)` tool), and **Background reflections** (the hourly Magi reflection, off by default because it shares the CPU model). Tuning fields set the Chat and Agent temperatures, reply token caps, Agent tool steps, and script fix attempts.

## Echo ChatServ

Open `/chatserv` for the web-based room service. Register with `!register <nick> <password>` (12-256 characters), then identify later with `!identify <nick> <password>`. Account passwords are stored as one-way hashes in `data/chatserv.sqlite3`; ChatServ accounts do not grant MasterChief admin access. Use `!join + #room` (or `!join #room`) to create and enter a new room; its creator becomes the owner. `!join #existing-room` enters an existing room. You can also create a room with `!register #room <your-nick>`. Use `!topic`, `!role`, `!op <nick>`, or `!deop <nick>` for room moderation. The channel owner is permanent until ownership transfer is implemented.

The welcome message is read from `commands/MOTD.txt`, shown in the room UI and available with `!motd`; an authenticated RBAC admin can edit it in the Echo Command Center. `!ask <prompt>` explicitly asks Echo using the configured model and room role context. `!bot create <name> <persona>`, `!bot list`, and `!bot say <name> <message>` create room-scoped personas that share Echo's currently configured model; they are not independent model processes. Chats and room configuration are stored locally.

Admin-only model loading is available with `!model list` and `!model load <gguf-filename>` after the GGUF file has been placed in the project's `models` directory. The API only accepts `.gguf` files resolved inside that directory; switching the configured path unloads any cached runtime model, and the newly selected model loads on a subsequent Echo response. `!run` and configured script commands require both an identified ChatServ user and a signed-in RBAC platform admin in the same browser session. They execute immediately without a preview, and their output is visible to room members. ChatServ room OP status alone does not grant platform admin access.

ChatServ's `!ask` and room bots use the same conversational engine as Echo Chat, with separate room and bot conversation IDs and room-scoped user IDs. Private Echo Chat profile memories and shared default memories are not automatically imported into these contexts. Room conversations do not have model-invoked platform tools or repository context. Existing ChatServ messages remain visible in the room; they are not automatically imported into the new engine history. The Echo Memory page's older manual memory store remains separate from the AI memory used by Echo Chat; `!memories` in Echo Chat lists the current user's AI memories.

The web training-job endpoint currently references a missing `tools/finetune_stub.py` for both its stub and PEFT choices. Collecting feedback does not mean model weights have been trained; do not rely on that web job until a real training integration is implemented.

Echo Chat's SQLite memory, the older Echo Memory page, and the feedback dataset
are separate stores. The existing `masterchief.ai.trainer` CLI trains a QLoRA
adapter from eligible feedback, but requires a CUDA-enabled NVIDIA GPU, the
optional training dependencies, and a compatible Transformers-format base
checkpoint; the GGUF used for chat is not that checkpoint. The CLI can convert
an adapter to GGUF with an external llama.cpp converter, but Echo Chat does not
currently load that adapter. Intel Iris graphics alone cannot run this existing
CUDA-only trainer. A working end-to-end training workflow would also need
reviewed examples, held-out evaluation, and a tested way to use the result,
without replacing the current model automatically.

Use `!sendpage <nick> <page> [message]` from a room where you are owner/OP to send a user to an allowlisted MasterChief page; supported names are `home`, `echo-chat`, `commands`, `code`, `pipelines`, `about`, and `observability`. `!page <page>` navigates yourself. This is a browser-based ChatServ feature, not a standards-compliant public IRC network or wire-protocol server.

## IRC Bridge (optional)

The IRC listener is a separate process that must already be running for an IRC message to start the web app. GitHub does not host this listener. Enable it only on a machine that you control, use TLS port 6697, and configure channels explicitly. The bridge can reply to `/ai <message>` in configured channels or private messages; privileged startup and model-team requests are private-message-only. It does not accept public-channel `!masterchief`, run arbitrary shell commands, or enable `!run`/`!deploy` over IRC.

Generate a TOTP secret on the local machine (do not paste the result into chat or commit it):

```powershell
python -c "import base64,secrets; print(base64.b32encode(secrets.token_bytes(20)).decode().rstrip('='))"
```

Store that secret in `ECHO_IRC_TOTP_SECRET` in the bridge process environment and add the same key to an authenticator app. In PowerShell, set the remaining values for the bridge process and start it:

```powershell
$env:ECHO_ENABLE_IRC = "1"
$env:ECHO_IRC_SERVER = "irc.dal.net"
$env:ECHO_IRC_PORT = "6697"
$env:ECHO_IRC_NICK = "MasterChiefEcho"
$env:ECHO_IRC_CHANNELS = "#your-configured-channel"
$env:ECHO_IRC_APP_PORT = "8080"
python irc_echo_bridge.py
```

Set `ECHO_IRC_TOTP_SECRET` in the same local environment before starting the bridge. Replace the example nick/channel/model names with values that exist on your IRC network and local Ollama installation. To authenticate and start MasterChief, send the bot a private message such as `!masterchief 123456`, replacing the example digits with the current code from your authenticator. Codes expire quickly and cannot be reused. The app started by the bridge binds to `127.0.0.1`; startup output is logged to `data/logs/echo_irc_app.log`. Keep the bridge process running (for reboot persistence, configure Windows Task Scheduler yourself).

## Local Model Team and Adapter Training

The optional model-team component supports sequential discussions using configured local Ollama models. Echo Chat's current command router does not expose `!team`; do not assume that sending the command starts a team or approves training data. Team replies and approved examples remain separate from normal conversation.

The optional offline trainer creates a LoRA adapter from approved examples; it does not overwrite the base checkpoint, update Ollama models automatically, or modify other models. It requires a local Hugging Face-format checkpoint directory (a GGUF file or an Ollama tag alone is not a training checkpoint), compatible hardware, and packages from `requirements-training.txt`. Install those optional dependencies only after selecting a compatible model and checking the hardware requirements. Example:

```powershell
python -m addons.echo_model_team.train --base-model "C:\models\hf-base" --output-dir "C:\models\echo-adapter-v1"
```

Training is a separate, explicit foreground operation. Use an empty output directory for each adapter version, review the training data before approval, and do not point output at the base-model directory. Merging, converting, or deploying an adapter is intentionally not automatic.

Set `FLASK_SECRET_KEY` to a private, stable value in the server environment to preserve signed sessions across restarts. Without it, the app uses an ephemeral signing key, invalidating sessions after restart.

The Code UI explorer starts at the repository root. Its search box filters the current folder while typing; press Enter to search project-wide. Virtual environments, dependency trees, build output, disabled extracted uploads, and Git metadata are excluded from project search.

## Quick Start

### 1. Start the Chat Bot

```python
from echo.chat_bot import EchoChatBot

# Create bot instance
bot = EchoChatBot()

# Chat with Echo
response = bot.chat("Hello Echo!", session_id="my_session")
print(response['response'])
```

### 2. Train Echo

```python
from echo.chat_bot import ResponseQuality

# Train with a good example
bot.train(
    user_message="How do I build a Docker image?",
    bot_response="Use 'docker build -t name:tag .' in your project directory",
    quality=ResponseQuality.EXCELLENT,
    feedback="Clear and concise"
)
```

### 3. Use the Web UI

```bash
# Start the platform server
python platform/app.py

# Open browser to:
http://localhost:8080/api/v1/chat-ui
```

## API Reference

### REST Endpoints

The main Flask app also exposes `GET` and `POST /api/echo/integrations` to
read and save Echo integration settings. These settings are reported by that
endpoint; they do not currently enforce access to chat, training, or modules.

#### POST /api/v1/chat
Send a message to Echo and get a response.

**Request:**
```json
{
    "message": "Hello Echo!",
    "session_id": "optional_session_id"
}
```

**Response:**
```json
{
    "response": "Hello... I am Echo 🌙",
    "session_id": "optional_session_id",
    "timestamp": 1234567890.123,
    "message_id": "bot_1234567890123"
}
```

#### GET /api/v1/chat/history/{session_id}
Get conversation history for a session.

**Query Parameters:**
- `limit`: Maximum messages to return (default: 50)

**Response:**
```json
{
    "session_id": "session_id",
    "messages": [
        {
            "role": "user",
            "content": "message",
            "timestamp": 1234567890.123,
            "message_id": "user_1234567890123"
        }
    ]
}
```

#### DELETE /api/v1/chat/clear/{session_id}
Clear conversation history for a session.

**Response:**
```json
{
    "status": "ok",
    "message": "Conversation cleared for session: session_id"
}
```

#### POST /api/v1/train
Submit training data to improve Echo's responses.

**Request:**
```json
{
    "user_message": "user's message",
    "bot_response": "Echo's response",
    "quality": "excellent|good|acceptable|poor",
    "feedback": "optional feedback text"
}
```

**Response:**
```json
{
    "status": "ok",
    "message": "Training data added successfully"
}
```

#### GET /api/v1/stats
Get training statistics.

**Response:**
```json
{
    "total_examples": 100,
    "quality_distribution": {
        "excellent": 30,
        "good": 40,
        "acceptable": 20,
        "poor": 10
    },
    "patterns_learned": 50
}
```

### WebSocket Events

#### Client → Server

**chat_join**
```json
{
    "session_id": "optional_session_id"
}
```

**chat_leave**
```json
{
    "session_id": "session_id"
}
```

**chat_message**
```json
{
    "message": "user message",
    "session_id": "session_id"
}
```

**chat_typing**
```json
{
    "session_id": "session_id",
    "is_typing": true
}
```

#### Server → Client

**chat_joined**
```json
{
    "session_id": "session_id",
    "message": "Joined chat with Echo 🌙"
}
```

**chat_response**
```json
{
    "response": "Echo's response",
    "session_id": "session_id",
    "timestamp": 1234567890.123,
    "message_id": "bot_1234567890123"
}
```

**user_typing**
```json
{
    "session_id": "session_id",
    "is_typing": true
}
```

## Training System

Echo learns from your feedback. The training system works in three steps:

### 1. Collect Training Data

Every conversation can be used as training data. The system stores:
- User's message
- Echo's response
- Quality rating (excellent, good, acceptable, poor)
- Optional feedback text

### 2. Pattern Learning

When you rate a response as "excellent" or "good", Echo automatically:
- Adds the pattern to her learned responses
- Uses it for future similar questions
- Improves her accuracy over time

### 3. Statistics Tracking

Monitor Echo's learning progress:
- Total training examples collected
- Quality distribution of responses
- Number of patterns learned

## Examples

### Basic Chat

```python
from echo.chat_bot import get_chat_bot

bot = get_chat_bot()

# Simple conversation
response = bot.chat("Hello Echo!")
print(response['response'])
# Output: "Hello... I am Echo 🌙"

# DevOps question
response = bot.chat("Tell me about Docker")
print(response['response'])
# Output: "I can help with Docker! I know about containers, images, and Docker Compose..."
```

### Training Workflow

```python
from echo.chat_bot import get_chat_bot, ResponseQuality

bot = get_chat_bot()

# 1. Have a conversation
response = bot.chat("How do I deploy to Kubernetes?", session_id="training_session")

# 2. If the response was good, train Echo
bot.train(
    user_message="How do I deploy to Kubernetes?",
    bot_response=response['response'],
    quality=ResponseQuality.EXCELLENT,
    feedback="Very helpful explanation"
)

# 3. Next time, Echo will remember this pattern
```

### Conversation History

```python
bot = get_chat_bot()

# Have a conversation
bot.chat("Hello", session_id="my_session")
bot.chat("What can you help with?", session_id="my_session")
bot.chat("Tell me about Docker", session_id="my_session")

# Retrieve history
history = bot.get_conversation_history("my_session", limit=10)

for msg in history:
    role = "User" if msg['role'] == "user" else "Echo"
    print(f"{role}: {msg['content']}")
```

### Check Statistics

```python
bot = get_chat_bot()
stats = bot.get_training_stats()

print(f"Total Examples: {stats['total_examples']}")
print(f"Patterns Learned: {stats['patterns_learned']}")
print("Quality Distribution:")
for quality, count in stats['quality_distribution'].items():
    print(f"  {quality}: {count}")
```

## Demo Script

Run the interactive demo to explore all features:

```bash
python demo_chat_bot.py
```

The demo includes:
1. Basic chat functionality
2. Training Echo with examples
3. Testing learned responses
4. Viewing training statistics
5. Conversation history
6. Interactive mode (chat with Echo in real-time)

## Integration

### With Flask App

```python
from flask import Flask
from flask_socketio import SocketIO
from platform.chat import init_chat_api

app = Flask(__name__)
socketio = SocketIO(app)

# Initialize chat API
init_chat_api(app, socketio)

# Now chat endpoints are available at /api/v1/chat*
```

### With IRC Bot

```python
from chatops.irc.bot_engine import IRCBot
from echo.chat_bot import get_chat_bot

bot = IRCBot("irc.server.com", 6667, "echo_bot", ["#channel"])
chat_bot = get_chat_bot()

@bot.bind("pub", "-|-", "!chat")
def handle_chat(connection, event, args):
    user_message = " ".join(args)
    response = chat_bot.chat(user_message, session_id=event.source.nick)
    connection.privmsg(event.target, response['response'])
```

## Data Storage

Training data is stored in the file system:

```
data/
└── echo_training/
    ├── training_examples.jsonl  # All training examples (JSONL format)
    └── learned_patterns.json    # Learned response patterns
```

### Training Examples Format

Each line in `training_examples.jsonl` is a JSON object:

```json
{
    "user_message": "how do I build a docker image?",
    "bot_response": "To build a Docker image, use: docker build -t <image-name>:<tag> .",
    "quality": "excellent",
    "feedback": "Clear and concise explanation",
    "context": null,
    "timestamp": 1234567890.123
}
```

### Learned Patterns Format

The `learned_patterns.json` file maps normalized user messages to responses:

```json
{
    "how do i build a docker image?": "To build a Docker image, use: docker build -t <image-name>:<tag> .",
    "what is kubernetes?": "Kubernetes (K8s) is a container orchestration platform..."
}
```

## Architecture

```
echo/
├── chat_bot.py              # Main chat bot implementation
│   ├── EchoChatBot         # Chat bot with learning
│   ├── TrainingDataStore   # Training data management
│   ├── ChatMessage         # Message data structure
│   └── TrainingExample     # Training example structure
│
platform/chat/
├── api.py                   # REST API and WebSocket handlers
├── chat.html               # Web UI
└── __init__.py

data/echo_training/
├── training_examples.jsonl  # Training data
└── learned_patterns.json    # Learned patterns
```

## Customization

### Adding Custom Responses

```python
bot = get_chat_bot()

# Add custom default responses
bot.default_responses['custom_intent'] = [
    "Custom response 1",
    "Custom response 2"
]
```

### Custom Pattern Matching

```python
def custom_matcher(pattern, message):
    # Your custom matching logic
    return similarity_score > threshold

bot._pattern_matches = custom_matcher
```

## Best Practices

1. **Train Regularly**: The more you train Echo, the better she becomes
2. **Quality Ratings**: Be honest with quality ratings to help Echo learn
3. **Provide Feedback**: Optional feedback helps understand why a response was good or bad
4. **Session Management**: Use meaningful session IDs for better conversation tracking
5. **Clear History**: Clear old conversations to keep the bot responsive

## Troubleshooting

### Chat not responding
- Check that the Flask app is running
- Verify WebSocket connection is established
- Check browser console for errors

### Training data not persisting
- Ensure write permissions to `data/echo_training/` directory
- Check disk space
- Review application logs for errors

### Learned patterns not working
- Verify pattern normalization (lowercase, stripped)
- Check pattern matching threshold (70% similarity by default)
- Review learned_patterns.json for expected patterns

## Future Enhancements

Planned features:
- Integration with LLM backends (GPT, Claude, local models)
- Voice chat support
- Multi-language support
- Advanced sentiment analysis
- Export/import training data
- A/B testing of responses
- Analytics dashboard

## License

Part of the MasterChief DevOps Automation Platform.
MIT License - See LICENSE file for details.

---

**Echo is always here... always learning... 🌙💜**
