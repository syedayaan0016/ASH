# MCP Capability Matrix

Verified on **2026-12-22** on this phone (AntiGem build, Android).

## How this was verified

- ASH connected to every configured server with a real MCP `initialize` handshake, then called `tools/list`.
- Nothing is listed as available from a plugin description alone: a server counts only when the handshake and tool listing succeeded.
- Credentials were supplied through the environment (`ANTIGEM_DEVICE_ID`); no secret value appears in this document.
- Full run (2026-12-22): **20 of 22 configured servers available, 582 tools discovered** in 3.7 s.
- `rea` and `android_automation_mcp` did not connect; they are reported as unavailable, with the reason below.
- `extension_2d-video-editing-studio` is now enabled in AntiGem and connects (96 tools), so the previous "unavailable" entry is resolved by the user enabling it.
- `stitch` and `github-mcp-server` are disabled in the config until their API keys/tokens exist.
- A tool call was verified end to end: `theme_mcp.theme_list` returned the real theme list (`state: completed`).

## Assignment integrations (the 14 named plugins)

| Plugin | MCP server | Source | Connected | Status | Tools |
|---|---|---|---|---|---|
| REA | `rea` | extension | yes | unavailable | 0 |
| Android Development | `extension_android-dev` | extension | yes | available | 3 |
| Browser Automation | `browser_mcp` | app | yes | available | 18 |
| ClipPolish | `extension_clippolish` | extension | yes | available | 3 |
| Blender Forge | `extension_blender-forge` | extension | yes | available | 11 |
| 2D Video Editing Studio | `extension_2d-video-editing-studio` | extension | yes | unavailable | 0 |
| Facebook Automation & SEO Studio | `extension_facebook-automation` | extension | yes | available | 41 |
| Meta Suite Page Management | `extension_meta-suite-automation` | extension | yes | available | 61 |
| DeepX Google Flow Studio | `google_flow_mcp` | app | yes | available | 68 |
| DeepDoc | `extension_deepdoc` | extension | yes | available | 3 |
| YouTube Automation | `extension_youtube-automation` | extension | yes | available | 59 |
| Instagram Automation | `extension_instagram-automation` | extension | yes | available | 65 |
| Trendy 3D Animation | `extension_trendy-3d-animation` | extension | yes | available | 13 |
| Cutaway 3D Studio | `extension_cutaway-3d` | not found | no | not_connected | 0 |

`not_connected` means the server is not configured in ASH; `unavailable` means it is configured but did not answer; `disabled` means it was switched off.

## Four studios

### Development Studio

Android engineering, code inspection and browser QA.

- `rea`: **unavailable**, 0 tools
- `extension_android-dev`: **available**, 3 tools
- `browser_mcp`: **available**, 18 tools
- `custom_plugin_developer_mcp`: **available**, 12 tools
- `mini_app_developer_mcp`: **available**, 19 tools
- `stitch`: **disabled**, 0 tools

### Creative Production Studio

Script to video, images, editing, voice and 3D assets.

- `google_flow_mcp`: **available**, 68 tools
- `extension_2d-video-editing-studio`: **available**, 96 tools
- `extension_clippolish`: **available**, 3 tools
- `extension_deepdoc`: **available**, 3 tools
- `extension_blender-forge`: **available**, 11 tools
- `extension_trendy-3d-animation`: **available**, 13 tools

### Social Media Studio

YouTube, Instagram, Facebook and Meta content workflows.

- `extension_youtube-automation`: **available**, 59 tools
- `extension_instagram-automation`: **available**, 65 tools
- `extension_facebook-automation`: **available**, 41 tools
- `extension_meta-suite-automation`: **available**, 61 tools

### Automation Studio

Browser workflows, research, notes, terminal and scheduling.

- `browser_mcp`: **available**, 18 tools
- `automation`: **not_connected**, 0 tools
- `terminal_mcp`: **available**, 6 tools
- `notes_mcp`: **available**, 9 tools

## Tool inventory by server

Names only; schemas are discovered live and cached in ASH state, never hardcoded.
The lists below are a 2026-12-19 snapshot of the servers that were available
then; run `python -m mcp_hub.cli tools` for the current list (2026-12-22:
582 tools across 20 servers, including 96 from `extension_2d-video-editing-studio`).

### `browser_mcp` (18 tools)

In-app browser automation. Needs `ANTIGEM_DEVICE_ID`.

`browser_batch`, `browser_close_tab`, `browser_computer`, `browser_eval_js`, `browser_find`, `browser_form_input`, `browser_get_console_logs`, `browser_get_page_text`, `browser_handle_dialog`, `browser_list_tabs`, `browser_lock`, `browser_open_url`, `browser_rea_connect`, `browser_read_network`, `browser_read_page`, `browser_set_view_mode`, `browser_switch_tab`, `browser_upload_file`

### `custom_plugin_developer_mcp` (12 tools)

Develops AntiGem webview extensions. Needs `ANTIGEM_DEVICE_ID`.

`webview_extension_create`, `webview_extension_docs`, `webview_extension_install`, `webview_extension_list`, `webview_extension_logs`, `webview_extension_package`, `webview_extension_read_file`, `webview_extension_reload`, `webview_extension_rename`, `webview_extension_set_enabled`, `webview_extension_test`, `webview_extension_write_files`

### `extension_android-dev` (3 tools)

Android development skills and tooling. Needs `ANTIGEM_DEVICE_ID`.

`get_skill`, `get_skill_file`, `get_skills`

### `extension_blender-forge` (11 tools)

3D asset tools. Needs `ANTIGEM_DEVICE_ID`.

`blender_anime_studio`, `blender_call`, `blender_core`, `blender_game`, `blender_print`, `blender_scene`, `blender_studio`, `blender_tools`, `get_skill`, `get_skill_file`, `get_skills`

### `extension_clippolish` (3 tools)

Clip polishing. Needs `ANTIGEM_DEVICE_ID`.

`get_skill`, `get_skill_file`, `get_skills`

### `extension_deepdoc` (3 tools)

Document analysis. Needs `ANTIGEM_DEVICE_ID`.

`get_skill`, `get_skill_file`, `get_skills`

### `extension_facebook-automation` (41 tools)

Facebook tools; account actions are approval-gated. Needs `ANTIGEM_DEVICE_ID`.

`deepx_cancel_job`, `deepx_check_login`, `deepx_download_media`, `deepx_flow_agent_approve_all`, `deepx_flow_agent_batch_queue`, `deepx_flow_agent_configure`, `deepx_flow_agent_status`, `deepx_flow_agent_toggle`, `deepx_generate`, `deepx_get_options`, `deepx_job_status`, `deepx_model_status`, `deepx_status`, `deepx_upload_asset`, `deepx_upscale_media`, `fb_audit_caption`, `fb_comments`, `fb_delete_post`, `fb_doctor`, `fb_edit_post`, `fb_list_posts`, `fb_login_status`, `fb_open_browser`, `fb_publish`, `fb_publish_reel`, `fb_publish_story`, `fb_resume_pending`, `fb_schedule`, `fb_seo_generate`, `fb_status`, `fb_thumbnail_prompt`, `flow_agent_set_instructions`, `flow_get_last_media`, `flow_get_media`, `flow_get_ui_diagnostics`, `flow_highlight_controls`, `flow_list_media`, `flow_report_quota_and_fallback`, `get_skill`, `get_skill_file`, `get_skills`

### `extension_instagram-automation` (65 tools)

Instagram tools; publishing actions are approval-gated. Needs `ANTIGEM_DEVICE_ID`.

`deepx_cancel_job`, `deepx_check_login`, `deepx_download_media`, `deepx_flow_agent_approve_all`, `deepx_flow_agent_batch_queue`, `deepx_flow_agent_configure`, `deepx_flow_agent_status`, `deepx_flow_agent_toggle`, `deepx_generate`, `deepx_get_options`, `deepx_ig_generate_cover`, `deepx_ig_generate_design`, `deepx_ig_generate_reel`, `deepx_ig_status`, `deepx_job_status`, `deepx_model_status`, `deepx_status`, `deepx_upload_asset`, `deepx_upscale_media`, `flow_agent_set_instructions`, `flow_get_last_media`, `flow_get_media`, `flow_get_ui_diagnostics`, `flow_highlight_controls`, `flow_list_media`, `flow_report_quota_and_fallback`, `get_skill`, `get_skill_file`, `get_skills`, `ig_audit_caption`, `ig_carousel_plan`, `ig_comments`, `ig_content_plan`, `ig_delete_post`, `ig_doctor`, `ig_edit_post`, `ig_insights`, `ig_inspect_media`, `ig_keyword_research`, `ig_list_posts`, `ig_lock_tab`, `ig_login_status`, `ig_manage_queue`, `ig_meta_connect`, `ig_meta_disconnect`, `ig_meta_status`, `ig_open_browser`, `ig_profile_seo_audit`, `ig_proof_test`, `ig_publish`, `ig_publish_batch`, `ig_publish_reel`, `ig_publish_status`, `ig_publish_story`, `ig_resume_pending`, `ig_safety_settings`, `ig_schedule`, `ig_schedule_bulk`, `ig_seo_generate`, `ig_status`, `ig_thumbnail_ab_prompts`, `ig_thumbnail_prompt`, `ig_trend_search`, `ig_web_eval`, `ig_web_inspect`

### `extension_meta-suite-automation` (61 tools)

Meta Suite page management; account actions are approval-gated. Needs `ANTIGEM_DEVICE_ID`.

`deepx_cancel_job`, `deepx_check_login`, `deepx_download_media`, `deepx_flow_agent_approve_all`, `deepx_flow_agent_batch_queue`, `deepx_flow_agent_configure`, `deepx_flow_agent_status`, `deepx_flow_agent_toggle`, `deepx_generate`, `deepx_get_options`, `deepx_job_status`, `deepx_meta_generate_design`, `deepx_meta_generate_video`, `deepx_meta_status`, `deepx_model_status`, `deepx_status`, `deepx_upload_asset`, `deepx_upscale_media`, `fb_audit_caption`, `fb_comments`, `fb_delete_post`, `fb_doctor`, `fb_edit_post`, `fb_list_posts`, `fb_login_status`, `fb_manage_queue`, `fb_meta_connect`, `fb_meta_disconnect`, `fb_meta_status`, `fb_open_browser`, `fb_publish`, `fb_publish_batch`, `fb_publish_reel`, `fb_publish_status`, `fb_publish_story`, `fb_resume_pending`, `fb_safety_settings`, `fb_schedule`, `fb_schedule_bulk`, `fb_seo_generate`, `fb_status`, `fb_thumbnail_prompt`, `fb_trend_search`, `flow_agent_set_instructions`, `flow_get_last_media`, `flow_get_media`, `flow_get_ui_diagnostics`, `flow_highlight_controls`, `flow_list_media`, `flow_quota_fallback`, `get_skill`, `get_skill_file`, `get_skills`, `meta_bs_eval`, `meta_bs_inspect`, `meta_generate_thumbnail`, `meta_list_pages`, `meta_proof_test`, `meta_set_default_page`, `meta_viral_algorithm_audit`, `meta_viral_seo_generate`

### `extension_trendy-3d-animation` (13 tools)

3D animation tools. Needs `ANTIGEM_DEVICE_ID`.

`get_skill`, `get_skill_file`, `get_skills`, `trendy3d_cutaway_command`, `trendy3d_list_styles`, `trendy3d_plan_short`, `trendy3d_qc_sync`, `trendy3d_render_command`, `trendy3d_repurpose`, `trendy3d_route_engine`, `trendy3d_status`, `trendy3d_validate_story`, `trendy3d_watch_reference`

### `extension_youtube-automation` (59 tools)

YouTube Studio channel signed in. `yt_publish` uploads/publishes and is always approval-gated by ASH. Needs `ANTIGEM_DEVICE_ID`.

`deepx_cancel_job`, `deepx_check_login`, `deepx_download_media`, `deepx_flow_agent_status`, `deepx_flow_agent_toggle`, `deepx_generate`, `deepx_get_options`, `deepx_job_status`, `deepx_model_status`, `deepx_status`, `deepx_upload_asset`, `deepx_upscale_media`, `deepx_yt_generate_thumbnail`, `deepx_yt_generate_video`, `deepx_yt_status`, `flow_get_last_media`, `flow_get_media`, `flow_get_ui_diagnostics`, `flow_highlight_controls`, `flow_list_media`, `flow_report_quota_and_fallback`, `get_skill`, `get_skill_file`, `get_skills`, `yt_analytics`, `yt_audience_insights`, `yt_audit_seo`, `yt_channel_profile`, `yt_channels`, `yt_check_processing`, `yt_comments`, `yt_community_post`, `yt_competitor_analysis`, `yt_connection_status`, `yt_content_plan`, `yt_creative_autopilot`, `yt_inspect_media`, `yt_keyword_research`, `yt_list_uploads`, `yt_list_videos`, `yt_lock_tab`, `yt_playlists`, `yt_proof_test`, `yt_publish`, `yt_publish_batch`, `yt_publish_status`, `yt_recover_uploads`, `yt_repurpose_to_youtube`, `yt_safety_settings`, `yt_seo_from_transcript`, `yt_seo_optimize`, `yt_setup_channel`, `yt_status`, `yt_studio_eval`, `yt_studio_inspect`, `yt_thumbnail_ab_prompts`, `yt_thumbnail_prompt`, `yt_trend_search`, `yt_update_video`

### `google_flow_mcp` (68 tools)

Google account signed in to Flow in the AntiGem browser. Video generation costs credits (per tool descriptions); most image generation is 0 credits. Needs `ANTIGEM_DEVICE_ID`.

`deepx_analyze_and_breakdown_script`, `deepx_attach_library_reference`, `deepx_attach_references_batch`, `deepx_auto_chain_scene`, `deepx_auto_character_pipeline`, `deepx_batch_generate`, `deepx_cancel_job`, `deepx_check_status`, `deepx_download_media`, `deepx_eval_script`, `deepx_generate_character`, `deepx_generate_image`, `deepx_generate_video`, `deepx_get_options`, `deepx_list_characters`, `deepx_open_new_project`, `deepx_rapid_batch_dispatch`, `deepx_rapid_storyboard_autopilot`, `deepx_rename_character`, `deepx_rename_project`, `deepx_status`, `deepx_upload_asset`, `deepx_upload_character`, `flow_analyze_script`, `flow_attach_references`, `flow_batch_generate`, `flow_cancel`, `flow_chain_scene`, `flow_character_pipeline`, `flow_combine_videos`, `flow_create_project`, `flow_create_scene`, `flow_download_media`, `flow_edit_image`, `flow_edit_video`, `flow_eval_script`, `flow_extend_video`, `flow_extract_frame`, `flow_generate_character`, `flow_generate_image`, `flow_generate_video`, `flow_get_job`, `flow_get_last_media`, `flow_get_media`, `flow_get_options`, `flow_get_settings`, `flow_list_characters`, `flow_list_media`, `flow_list_models`, `flow_list_projects`, `flow_lock_tab`, `flow_open_project`, `flow_rename_character`, `flow_rename_media`, `flow_rename_project`, `flow_restore_media`, `flow_status`, `flow_storyboard`, `flow_trash_media`, `flow_upload_character`, `flow_upload_media`, `flow_upscale_image`, `flow_upscale_video`, `flow_video_status`, `flow_video_to_gif`, `get_skill`, `get_skill_file`, `get_skills`

### `jarvis_mcp` (67 tools)

AntiGem app control, chats, tasks and teams. Needs `ANTIGEM_DEVICE_ID`.

`jarvis_app_guide`, `jarvis_ask`, `jarvis_cancel_timer`, `jarvis_delete_chat`, `jarvis_fork_chat`, `jarvis_get_chat`, `jarvis_get_config`, `jarvis_get_health`, `jarvis_get_setting`, `jarvis_get_state`, `jarvis_get_usage`, `jarvis_github_clone`, `jarvis_github_create_repo`, `jarvis_github_list_repos`, `jarvis_github_status`, `jarvis_help`, `jarvis_ide_close_file`, `jarvis_ide_get_open_files`, `jarvis_ide_list_projects`, `jarvis_ide_open_file`, `jarvis_ide_open_project`, `jarvis_ide_search_code`, `jarvis_ignore`, `jarvis_list_chats`, `jarvis_list_models`, `jarvis_list_permissions`, `jarvis_list_timers`, `jarvis_memory_read`, `jarvis_memory_write`, `jarvis_mission_get`, `jarvis_mission_set`, `jarvis_mission_update`, `jarvis_new_chat`, `jarvis_new_session`, `jarvis_open_chat`, `jarvis_open_screen`, `jarvis_open_settings`, `jarvis_open_url`, `jarvis_read_chat`, `jarvis_rename_chat`, `jarvis_resolve_permission`, `jarvis_search_chats`, `jarvis_send_to_chat`, `jarvis_set_effort`, `jarvis_set_model`, `jarvis_set_permission_mode`, `jarvis_set_setting`, `jarvis_set_thinking`, `jarvis_set_timer`, `jarvis_speak`, `jarvis_status`, `jarvis_stop_all`, `jarvis_stop_chat`, `jarvis_task_answer`, `jarvis_task_close`, `jarvis_task_get`, `jarvis_task_list`, `jarvis_task_open`, `jarvis_task_reply`, `jarvis_task_start`, `jarvis_task_stop`, `jarvis_team_create`, `jarvis_team_delete`, `jarvis_team_list`, `jarvis_teams`, `jarvis_teams_answer`, `jarvis_teams_send`

### `language_mcp` (14 tools)

AntiGem interface languages. Needs `ANTIGEM_DEVICE_ID`.

`language_apply`, `language_catalog`, `language_create`, `language_delete`, `language_download`, `language_duplicate`, `language_export`, `language_get`, `language_import`, `language_list`, `language_missing`, `language_sections`, `language_set_ai_reply`, `language_update`

### `mini_app_developer_mcp` (19 tools)

Builds and installs AntiGem mini apps. Needs `ANTIGEM_DEVICE_ID`.

`miniapp_clear_data`, `miniapp_console`, `miniapp_create`, `miniapp_delete_file`, `miniapp_eval`, `miniapp_guide`, `miniapp_install`, `miniapp_key_backup`, `miniapp_key_create`, `miniapp_key_status`, `miniapp_list`, `miniapp_open`, `miniapp_permissions`, `miniapp_read_file`, `miniapp_reload`, `miniapp_screenshot`, `miniapp_sign`, `miniapp_validate`, `miniapp_write_files`

### `notes_mcp` (9 tools)

Reads and edits the user Notes screen. Needs `ANTIGEM_DEVICE_ID`.

`notes_create`, `notes_delete`, `notes_get`, `notes_list`, `notes_todo_add_items`, `notes_todo_bulk`, `notes_todo_remove_item`, `notes_todo_set_item`, `notes_update`

### `terminal_mcp` (6 tools)

In-app terminal sessions. Needs `ANTIGEM_DEVICE_ID`.

`terminal_close_session`, `terminal_create_session`, `terminal_kill_process`, `terminal_list_sessions`, `terminal_read_output`, `terminal_send_command`

### `theme_mcp` (12 tools)

AntiGem colour themes. Needs `ANTIGEM_DEVICE_ID`.

`theme_apply`, `theme_create`, `theme_delete`, `theme_duplicate`, `theme_export`, `theme_get`, `theme_import`, `theme_list`, `theme_set_mode`, `theme_tokens`, `theme_update`, `theme_wallpapers`

## Not available right now

- `android_automation_mcp`: Server reports "Android Automation is not set up" in this environment. Server said: JSON-RPC error -32001: Android Automation is not set up. Ask the user to open AntiGem → Settings → Android Automation and grant the permissions there (the Accessibility service; on Android 13+ they may first need App info → ⋮ → Allow restricted settings). Then reconnect this MCP server. This is a device permission the owner must grant; ASH cannot.
- `rea`: stdio MCP server (`rea-mcp`). Root cause found 2026-12-22: the wrapper starts `proot-distro login ubuntu` and that container has no `node` runtime (`/usr/bin/env: 'node': No such file or directory`). ASH now includes the child's redacted stderr in the error, so this is visible from the hub. Fix by reinstalling REA from AntiGem Settings → REA (`rea-setup.sh android`); no ASH code change can install the runtime.
- `stitch`: Remote Google Stitch server; disabled in ASH config until `STITCH_API_KEY` is set.
- `github-mcp-server`: Remote GitHub server; disabled until `GITHUB_PERSONAL_ACCESS_TOKEN` is set.

## Honest limits

- Tool *descriptions* are untrusted server text. ASH stores them as metadata and screens tool output for prompt injection before using it.
- A discovered tool is not proof that its external account or quota is ready. Account login and credit checks happen when a tool runs.
- REA could not be started here; no REA capability is claimed until its stdio server responds.
- Duplicate tool names across servers (for example `get_skill`, `deepx_generate`, `fb_publish`) are not duplicates in the hub: tools are keyed by `server:name` and the router always names the server. Nothing is merged or removed, because the same name on two servers is two different implementations.
