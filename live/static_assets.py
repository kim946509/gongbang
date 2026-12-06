"""Files the authenticated gateway can serve, keyed by their public URL."""

STATIC_ASSETS = {
    "/": ("studio.html", "text/html; charset=utf-8"),
    "/preview": ("preview.html", "text/html; charset=utf-8"),
    "/style.css": ("../style.css", "text/css"),
    "/manager-characters.png": ("manager-characters.png", "image/png"),
    "/manager-credits.txt": ("manager-credits.txt", "text/plain; charset=utf-8"),
    "/studio-icons.svg": ("studio-icons.svg", "image/svg+xml"),
}

for filename in (
    "ui-components.css", "studio-ui.css", "design-layout.css", "source-ide.css",
    "catalog-room.css", "project-views.css", "project-graphs.css", "project-groups.css",
    "browser-panel.css", "chat-composer.css", "manager-room.css", "manager-office.css",
):
    STATIC_ASSETS["/" + filename] = (filename, "text/css")

for filename in (
    "browser_panel.js", "chat_composer.js", "studio.js", "manager_board.js", "manager_office.js", "manager_room.js",
    "project_groups.js", "personal_live.js", "reply_markdown.js", "runtime_live.js",
    "catalog_live.js", "terminal_live.js", "project_ops.js", "monitoring.js",
    "source_editor.js", "project_preview.js", "project_views.js", "cytoscape.js",
    "project_graphs.js", "insights_view.js", "environments.js", "discovery.js",
    "folder_import.js", "tool_assistant.js", "dev_services.js",
):
    STATIC_ASSETS["/" + filename] = (filename, "text/javascript")
