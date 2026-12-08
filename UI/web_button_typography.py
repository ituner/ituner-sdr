"""Theme-sized text actions for first-party pages, independent of page layout.

This applies only to actual text controls. Map symbols, data rows, document
links and embedded third-party applications retain their own presentation.
"""
from urllib.parse import urlsplit

_FIRST_PARTY_PATHS = frozenset((
    '/', '/weather', '/compare', '/spectrum', '/settings', '/station.html',
    '/dongles', '/usb-radios', '/sstv', '/wspr', '/hell', '/qrss', '/cw', '/search',
))
_FONT_FAMILIES = {
    'current': 'Roboto, Arial, sans-serif',
    'clean': '"Liberation Sans", Arial, sans-serif',
    'instrument': '"Liberation Mono", monospace',
    'readable': '"DejaVu Sans", sans-serif',
}
_MARKER = b'id="ituner-button-typography"'


def inject_button_typography(data, path='/', *, theme=None):
    """Inject once into known local UI documents, using current theme on load."""
    route = urlsplit(path).path.rstrip('/') or '/'
    if route not in _FIRST_PARTY_PATHS and not route.startswith('/apps/'):
        return data
    insertion = b'</head>' if b'</head>' in data else b'</html>'
    if insertion not in data or _MARKER in data:
        return data
    if theme is None:
        from theme_system import runtime_theme
        theme = runtime_theme
    scale = max(80, min(120, int(theme.get('text_scale_percent', 100)))) / 100
    family = _FONT_FAMILIES.get(theme.get('font_style'), _FONT_FAMILIES['current'])
    # Absolute pixels avoid compounding with inherited page font-size/zoom.
    style = f'''<style id="ituner-button-typography">
.ituner-text-action {{font-family:{family} !important;font-size:{18 * scale:g}px !important;font-weight:700 !important;}}
.ituner-text-action > b,.ituner-text-action > strong,.ituner-text-action > .button-title,.ituner-text-action.mode-button > span > strong {{font-family:inherit !important;font-size:inherit !important;font-weight:700 !important;}}
.ituner-text-action > small,.ituner-text-action > .subtitle,.ituner-text-action > .button-subtitle,.ituner-text-action.band > span,.ituner-text-action.mode-button > span > small {{font-family:inherit !important;font-size:{14 * scale:g}px !important;font-weight:400 !important;}}
</style>'''
    script = r'''<script>
(() => {
  const selector = 'button, input[type="button"], input[type="submit"], input[type="reset"], a.button, a[role="button"], a.back-link, a.scanner-navigation, a#back';
  const excluded = '.aircraft-row, .leaflet-control, .maplibregl-ctrl, .mapboxgl-ctrl, [data-typography="instrument"], [data-typography="icon"]';
  function update(control) {
    const text = control.tagName === 'INPUT' ? control.value : control.textContent;
    // Symbol-only +/-/close controls keep their larger, purpose-built glyphs.
    control.classList.toggle('ituner-text-action', !control.closest(excluded) && /[\p{L}\p{N}]/u.test(text || ''));
  }
  function scan(node) {
    if (node.nodeType !== 1) return;
    if (node.matches(selector)) update(node);
    node.querySelectorAll(selector).forEach(update);
  }
  function start() {
    scan(document.body);
    new MutationObserver(records => {
      for (const record of records) {
        const parent = record.target.nodeType === 1 ? record.target : record.target.parentElement;
        const control = parent && parent.closest(selector);
        if (control) update(control);
        record.addedNodes.forEach(scan);
      }
    }).observe(document.body, {subtree:true, childList:true, characterData:true});
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, {once:true});
  else start();
})();
</script>'''
    return data.replace(insertion, (style + script).encode() + insertion, 1)
