"""Route physical zoom to the active plots and maps, including under menus."""


def zoom_factor(steps):
    """One clockwise detent increases magnification by ten percent."""
    return 1.10 ** max(-100, min(100, int(steps)))


class ContinuousHomeZoom:
    """Fractional viewport span without pretending SDR protocol levels are fractional."""
    def __init__(self):
        self.context = None
        self.target_span = None

    def span(self, source, level, native_span):
        if self.context != (source, level):
            self.context = None
            self.target_span = None
        return native_span if self.target_span is None else self.target_span

    def step(self, source, level, current_span, steps, minimum, maximum, span_at):
        target = max(span_at(maximum), min(span_at(minimum), current_span / zoom_factor(steps)))
        # Request only integer protocol levels. Keep a source at least as wide
        # as the viewport; the renderer performs the remaining fine cropping.
        source_level = minimum
        for candidate in range(minimum, maximum + 1):
            if span_at(candidate) + 1e-12 >= target:
                source_level = candidate
        self.context = (source, source_level)
        self.target_span = target
        return source_level, target


def workspace_zoom_context(workspace, kind):
    if kind == "scan":
        if workspace is not None and workspace.open and workspace.page == "history" and not workspace.keyboard:
            return ("scan", "history")
    elif kind == "adsb":
        target = workspace.zoom_target()
        if target is not None:
            return ("adsb", target)
    elif kind == "vhf" and workspace.mode == "spectrum":
        view = workspace.spectrum
        if (view.overlay not in ("label", "number") and view.screen in ("survey", "activity", "compare")
                and view.view and view.state.get("data", {}).get("settings", view.state.get("settings", {}))):
            return ("spectrum", view.screen)
    elif kind == "vhf" and workspace.view == "map" and workspace.overlay not in ("number", "image"):
        return ("vhf", workspace.mode, "map")
    return None


def zoom_workspace(workspace, kind, steps):
    """Return feedback for a supported action."""
    steps = max(-100, min(100, int(steps)))
    if not steps or (context := workspace_zoom_context(workspace, kind)) is None:
        return None
    factor = zoom_factor(steps)
    if kind == "scan":
        left, _top, right, _bottom = workspace.plot_box()
        workspace.zoom_at(factor, (left + right) / 2)
        return f"SCAN HISTORY  {workspace.zoom:.2f}×"
    if kind == "adsb":
        if not workspace.zoom_knob(steps):
            return None
        if context[1] == "coverage":
            return f"COVERAGE  {workspace.coverage_view.zoom:.1%}"
        return f"ADS-B MAP  {workspace.scale:.2f}×"
    if context[0] == "spectrum":
        view = workspace.spectrum
        view.zoom(1 / factor)
        return f"SPECTRUM  {(view.view[1] - view.view[0]) / 1e6:g} MHz"
    workspace.map.zoom(factor)
    return f"{workspace.mode.upper()} MAP  {workspace.map.scale:.2f}×"
