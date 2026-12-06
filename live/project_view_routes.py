"""Project workspace views behind the authenticated HTTP gateway."""


def request(method, parts, body, run):
    if len(parts) < 2 or parts[0] != "api":
        return None
    resource = parts[1]
    if resource == "project-preview":
        import client_preview
        return client_preview.request(method, parts, body)
    if resource == "project-views":
        import project_views
        return project_views.request(method, parts, body)
    if resource == "project-graphs":
        import project_graphs
        return project_graphs.request(method, parts, body, run)
    if resource == "dev-services":
        import dev_services
        return dev_services.request(method, parts, body)
    return None
