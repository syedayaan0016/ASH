"""The four production studios and the integration inventory.

Studio membership is declarative; availability always comes from the live
registry. An extension that exists on disk but is not connected is reported as
"not connected", never as working.
"""
from __future__ import annotations

from pathlib import Path

from mcp_hub.registry import MCPRegistry

STUDIOS = {
    "development": {
        "label": "Development Studio",
        "description": "Android engineering, code inspection and browser QA.",
        "servers": ["rea", "extension_android-dev", "browser_mcp",
                    "custom_plugin_developer_mcp", "mini_app_developer_mcp", "stitch"],
        "capabilities": ["android-build", "code-analysis", "browser-qa", "ui-design"],
    },
    "creative": {
        "label": "Creative Production Studio",
        "description": "Script to video, images, editing, voice and 3D assets.",
        "servers": ["google_flow_mcp", "extension_2d-video-editing-studio",
                    "extension_clippolish", "extension_deepdoc",
                    "extension_blender-forge", "extension_trendy-3d-animation"],
        "capabilities": ["image-generation", "video-generation", "video-editing",
                         "voiceover", "3d-asset", "document-processing"],
    },
    "social": {
        "label": "Social Media Studio",
        "description": "YouTube, Instagram, Facebook and Meta content workflows.",
        "servers": ["extension_youtube-automation", "extension_instagram-automation",
                    "extension_facebook-automation", "extension_meta-suite-automation"],
        "capabilities": ["youtube-publish", "youtube-seo", "youtube-analytics",
                         "instagram", "facebook-meta"],
    },
    "automation": {
        "label": "Automation Studio",
        "description": "Browser workflows, research, notes, terminal and scheduling.",
        "servers": ["browser_mcp", "automation", "terminal_mcp", "notes_mcp"],
        "capabilities": ["web-browse", "web-research", "notes", "terminal", "scheduling"],
    },
}

# Every plugin named in the TITAN assignment, by human name.
ASSIGNMENT_INTEGRATIONS = {
    "REA": "rea",
    "Android Development": "extension_android-dev",
    "Browser Automation": "browser_mcp",
    "ClipPolish": "extension_clippolish",
    "Blender Forge": "extension_blender-forge",
    "2D Video Editing Studio": "extension_2d-video-editing-studio",
    "Facebook Automation & SEO Studio": "extension_facebook-automation",
    "Meta Suite Page Management": "extension_meta-suite-automation",
    "DeepX Google Flow Studio": "google_flow_mcp",
    "DeepDoc": "extension_deepdoc",
    "YouTube Automation": "extension_youtube-automation",
    "Instagram Automation": "extension_instagram-automation",
    "Trendy 3D Animation": "extension_trendy-3d-animation",
    "Cutaway 3D Studio": "extension_cutaway-3d",
}

# Extensions that ship their MCP worker from a directory on this phone.
_EXTENSION_DIRS = {
    "extension_android-dev": "android-dev",
    "extension_clippolish": "clippolish",
    "extension_2d-video-editing-studio": "2d-video-editing-studio",
    "extension_youtube-automation": "youtube-automation",
    "extension_blender-forge": "blender-forge",
    "extension_deepdoc": "deepdoc",
    "extension_facebook-automation": "facebook-automation",
    "extension_instagram-automation": "instagram-automation",
    "extension_meta-suite-automation": "meta-suite-automation",
    "extension_trendy-3d-animation": "trendy-3d-animation",
    "rea": "rea",
}


def default_extensions_dir() -> Path:
    return Path.home() / "extensions"


def integration_inventory(registry: MCPRegistry,
                          extensions_dir: Path | None = None) -> list:
    extensions_dir = Path(extensions_dir) if extensions_dir else default_extensions_dir()
    configured = set(registry.names())
    items = []
    for label, server in ASSIGNMENT_INTEGRATIONS.items():
        directory = _EXTENSION_DIRS.get(server)
        on_disk = bool(directory and (extensions_dir / directory).is_dir())
        item = {
            "name": label,
            "server": server,
            "on_disk": on_disk,
            "source": ("extension" if on_disk else
                       "app" if server in configured and "127.0.0.1" in registry.get(server).url
                       else "remote" if server in configured else "not_installed"),
            "connected": server in configured,
            "status": "not_connected",
            "tool_count": 0,
        }
        if server in configured:
            status = registry.status(server)
            item["status"] = status
            item["tool_count"] = len(registry.tools_for(server))
        items.append(item)
    return items


def studio_status(registry: MCPRegistry,
                  extensions_dir: Path | None = None) -> list:
    inventory = {item["server"]: item for item in integration_inventory(registry, extensions_dir)}
    result = []
    for studio_id, studio in STUDIOS.items():
        servers = []
        for name in studio["servers"]:
            if name in registry.names():
                servers.append({
                    "server": name,
                    "status": registry.status(name),
                    "tool_count": len(registry.tools_for(name)),
                })
            else:
                servers.append({"server": name, "status": "not_connected", "tool_count": 0})
        available = sum(1 for item in servers if item["status"] == "available")
        result.append({
            "id": studio_id,
            "label": studio["label"],
            "description": studio["description"],
            "capabilities": studio["capabilities"],
            "servers": servers,
            "available_servers": available,
            "total_servers": len(servers),
        })
    # Keep the inventory reference alive for callers that want it in one pass.
    result_inventory = list(inventory.values())
    for studio in result:
        studio["integrations"] = [
            item for item in result_inventory
            if item["server"] in STUDIOS[studio["id"]]["servers"]
        ]
    return result
