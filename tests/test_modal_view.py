"""Tests for ModalTextBuilder.for_click."""

from typing import Any

import pytest
from dash import html

from tapmap.model.model import Model
from tapmap.state.connection_state import ConnectionState
from tapmap.ui.formatting import elide_path_middle
from tapmap.ui.modal_view import ModalTextBuilder
from tapmap.ui.service_point_view import ServicePointViewBuilder


def _click_data(idx: int = 0) -> dict:
    return {"points": [{"customdata": {"kind": "geo_point", "idx": idx}, "lon": 1.0, "lat": 2.0}]}


def _builder() -> ModalTextBuilder:
    return ModalTextBuilder(app_name="TapMap", app_version="1.0", app_author="Author")


def test_for_click_does_not_prepend_its_own_coordinate_line() -> None:
    """for_click renders detail as-is; it no longer prepends its own lon/lat line.

    The Technical Details view's own 'Coordinates:' line is now built by
    service_point_view.py as part of detail itself, not injected here.
    """
    view = {"details": {"0": "Location: US\nSomething"}}

    result = _builder().for_click(_click_data(), view, is_docker=False)

    assert isinstance(result, html.Pre)
    rendered = "".join(c if isinstance(c, str) else c.children for c in result.children)
    assert "lon=" not in rendered
    assert "lat=" not in rendered


def test_for_click_renders_color_span_as_html_span() -> None:
    """Embedded '<span style=color>' markup becomes a real colored html.Span, not literal text."""
    detail = 'Network operator: Org A\n    <span style="color:#00ff66">■</span> App A'
    view = {"details": {"0": detail}}

    result = _builder().for_click(_click_data(), view, is_docker=False)

    children = result.children
    span = next(c for c in children if isinstance(c, html.Span))
    assert span.children == "■"
    assert span.style == {"color": "#00ff66"}
    assert not any(isinstance(c, str) and "<span" in c for c in children)


def test_for_click_renders_multi_character_color_span_as_html_span() -> None:
    """A multi-character colored span (e.g. verification status text) renders as one html.Span."""
    detail = 'Firefox (Mozilla Corporation, <span style="color:#00ff66">Trusted and signed</span>)'
    view = {"details": {"0": detail}}

    result = _builder().for_click(_click_data(), view, is_docker=False)

    children = result.children
    span = next(c for c in children if isinstance(c, html.Span))
    assert span.children == "Trusted and signed"
    assert span.style == {"color": "#00ff66"}
    assert "Firefox (Mozilla Corporation, " in children
    assert ")" in children


def test_for_click_renders_exe_tag_as_clickable_span_with_tooltip() -> None:
    """Embedded '<exe full=...>' markup becomes a tooltip-bearing, clickable html.Span."""
    full_path = r"C:\Program Files\WindowsApps\...\MicrosoftStartFeedProvider.exe"
    detail = f'Executable:  <exe full="{full_path}">C:\\...\\Feed.exe</exe>'
    view = {"details": {"0": detail}}

    result = _builder().for_click(_click_data(), view, is_docker=False)

    children = result.children
    span = next(c for c in children if isinstance(c, html.Span))
    assert span.children == "C:\\...\\Feed.exe"
    assert span.title == full_path
    assert span.id == {"type": "reveal-exe", "path": full_path, "idx": 0}
    assert span.n_clicks == 0
    assert not any(isinstance(c, str) and "<exe" in c for c in children)


def test_for_click_assigns_distinct_ids_to_multiple_exe_tags() -> None:
    """Multiple executable entries in one panel get unique pattern-matching ids."""
    detail = '<exe full="C:\\a.exe">C:\\a.exe</exe>\n<exe full="C:\\b.exe">C:\\b.exe</exe>'
    view = {"details": {"0": detail}}

    result = _builder().for_click(_click_data(), view, is_docker=False)

    spans = [c for c in result.children if isinstance(c, html.Span)]
    ids = [s.id for s in spans]
    assert ids == [
        {"type": "reveal-exe", "path": "C:\\a.exe", "idx": 0},
        {"type": "reveal-exe", "path": "C:\\b.exe", "idx": 1},
    ]


def test_for_click_docker_path_tooltip() -> None:
    """In Docker, '<exe full=...>' markup renders as plain text with the full path as tooltip."""
    full_path = r"C:\Program Files\WindowsApps\...\MicrosoftStartFeedProvider.exe"
    detail = f'Executable:  <exe full="{full_path}">C:\\...\\Feed.exe</exe>'
    view = {"details": {"0": detail}}

    result = _builder().for_click(_click_data(), view, is_docker=True)

    spans = [c for c in result.children if not isinstance(c, str)]
    assert [_props(s) for s in spans] == [{"children": "C:\\...\\Feed.exe", "title": full_path}]


def test_for_click_decodes_text_after_the_last_markup() -> None:
    """Escaped text following the last markup displays its original characters."""
    detail = '<path full="/opt/app">/opt/app</path> AT&amp;amp;T &lt;b&gt;'
    view = {"details": {"0": detail}}

    result = _builder().for_click(_click_data(), view, is_docker=False)

    assert result.children[-1] == " AT&amp;T <b>"


def _find_kv_value(result: list, label: str) -> str | None:
    """Find the value for a given key across every kv_table row in result."""
    for component in result:
        if not isinstance(component, html.Table):
            continue
        tbody = next((c for c in component.children if isinstance(c, html.Tbody)), None)
        if tbody is None:
            continue
        for tr in tbody.children:
            key_cell, value_cell = tr.children
            if key_cell.children == label:
                return value_cell.children.children
    return None


def test_for_action_menu_about_passes_notifications_enabled_through() -> None:
    """menu_about forwards the live notifications toggle state into render_about."""
    snapshot = {"runtime_info": {"desktop_notifications_available": True}}
    enabled_result = _builder().for_action(
        "menu_about", snapshot=snapshot, is_docker=False, notifications_enabled=True
    )
    disabled_result = _builder().for_action(
        "menu_about", snapshot=snapshot, is_docker=False, notifications_enabled=False
    )

    assert _find_kv_value(enabled_result, "Desktop notifications") == "On"
    assert _find_kv_value(disabled_result, "Desktop notifications") == "Off"


def test_for_action_menu_unmapped_routes_to_unmapped_view() -> None:
    """menu_unmapped renders from unmapped_cache via unmapped_view, not the latest snapshot."""
    unmapped_cache = {
        "203.0.113.7|8443": {
            "ip": "203.0.113.7",
            "port": 8443,
            "protocols": ["tcp"],
            "service": "https",
            "applications": {},
        }
    }

    result = _builder().for_action(
        "menu_unmapped",
        snapshot={"connections": []},
        is_docker=False,
        unmapped_cache=unmapped_cache,
        technical_details_enabled=True,
    )

    table = next(c for c in result if isinstance(c, html.Table))
    assert table is not None


def _open_port_row(
    ip: str, port: int, *, proto: str = "TCP", process: str = "app", pid: int = 1
) -> dict[str, Any]:
    """Return an Open ports row built with the model's address and scope helpers."""
    return {
        "proto": proto,
        "local_address": Model._format_local_address(ip, port),
        "bind_scope": Model._bind_scope(ip),
        "process_label": process,
        "process_status": "OK",
        "pid": pid,
    }


def _open_ports_cells(rows: list[dict[str, Any]]) -> list[list[html.Td]]:
    """Render Open ports for rows and return the cells of each body row."""
    result = _builder().for_action(
        "menu_open_ports", snapshot={"open_ports": rows}, show_system=True, is_docker=False
    )
    table = next(c for c in result if isinstance(c, html.Table))
    tbody = next(c for c in table.children if isinstance(c, html.Tbody))
    return [tr.children for tr in tbody.children]


@pytest.mark.parametrize(
    ("ip", "expected_scope", "expected_local_ip"),
    [
        ("0.0.0.0", "ALL", "ALL (IPv4)"),
        ("::", "ALL", "ALL (IPv6)"),
        ("0:0:0:0:0:0:0:0", "ALL", "ALL (IPv6)"),
        ("8.8.8.8", "PUBLIC", "8.8.8.8"),
        ("fe80::1", "LAN", "fe80::1"),
    ],
)
def test_open_ports_scope_and_local_ip_are_consistent(
    ip: str, expected_scope: str, expected_local_ip: str
) -> None:
    """Show wildcard bindings as ALL in both columns and keep the full address as tooltip."""
    row = _open_port_row(ip, 8080)
    scope_cell, _proto, _port, local_ip_cell, *_ = _open_ports_cells([row])[0]

    assert scope_cell.children.children == expected_scope
    assert local_ip_cell.children.children == expected_local_ip
    assert local_ip_cell.children.title == row["local_address"]


def test_open_ports_sorts_by_bind_scope_then_protocol_port_process_and_pid() -> None:
    """Order rows ALL, PUBLIC, LAN, LOCAL, UNKNOWN, then unrecognized scopes."""
    rows = [
        {**_open_port_row("10.0.0.1", 80), "bind_scope": "OTHER"},
        {**_open_port_row("10.0.0.1", 80), "bind_scope": "UNKNOWN"},
        _open_port_row("127.0.0.1", 80),
        _open_port_row("192.168.1.10", 80),
        _open_port_row("8.8.8.8", 80),
        _open_port_row("0.0.0.0", 53, proto="UDP"),
        _open_port_row("0.0.0.0", 443),
        _open_port_row("0.0.0.0", 80, process="b", pid=2),
        _open_port_row("0.0.0.0", 80, pid=3),
        _open_port_row("::", 80, pid=1),
    ]

    order = [
        tuple(cells[i].children.children for i in (0, 1, 2, 6, 5))
        for cells in _open_ports_cells(rows)
    ]

    assert order == [
        ("ALL", "TCP", "80", "app", "1"),
        ("ALL", "TCP", "80", "app", "3"),
        ("ALL", "TCP", "80", "b", "2"),
        ("ALL", "TCP", "443", "app", "1"),
        ("ALL", "UDP", "53", "app", "1"),
        ("PUBLIC", "TCP", "80", "app", "1"),
        ("LAN", "TCP", "80", "app", "1"),
        ("LOCAL", "TCP", "80", "app", "1"),
        ("UNKNOWN", "TCP", "80", "app", "1"),
        ("OTHER", "TCP", "80", "app", "1"),
    ]


def test_geodb_management_maxmind_links_open_maxmind_pages() -> None:
    """MaxMind signup and license key links open MaxMind pages in a new tab."""
    result = _builder().geodb_management(
        status={"provider": "none"},
        runtime_provider="none",
        has_maxmind_credentials=False,
        geo_data_dir="/data/geo",
        is_docker=False,
    )
    rendered = repr(result)

    assert (
        "href='https://www.maxmind.com/en/create-account', "
        "rel='noopener noreferrer', target='_blank'"
    ) in rendered
    assert (
        "href='https://www.maxmind.com/en/accounts/current/license-key', "
        "rel='noopener noreferrer', target='_blank'"
    ) in rendered


def test_geodb_management_presents_dbip_first_with_account_requirements() -> None:
    """Without a provider, offer DB-IP Lite before MaxMind GeoLite2 with factual account texts."""
    rendered = repr(
        _builder().geodb_management(
            status={"provider": "none"},
            runtime_provider="none",
            has_maxmind_credentials=False,
            geo_data_dir="/data/geo",
            is_docker=False,
        )
    )

    assert rendered.index("btn_install_dbip") < rendered.index("btn_install_maxmind")
    assert "No account required" in rendered
    assert "Requires a free MaxMind account" in rendered
    assert "Recommended" not in rendered


# Displayed values rendered from the service point view

_DISPLAY_VALUES = [
    '<span style="color:#00ff66">Package verified</span>',
    '<exe full="/etc/hostname">x</exe>',
    "AT&amp;T &lt;b&gt; &#39; &#x27; &quot; &copy &",
    "<b>bold</b> <i>it</i> 'single' \"double\"",
    "line1\nline2",
]


def _candidate(value: str, exe: str, filesystem_key: str | None = None) -> dict[str, Any]:
    """Return a map candidate with configurable display values and executable identity."""
    return {
        "app_filesystem_key": filesystem_key,
        "ip": "203.0.113.5",
        "port": 443,
        "proto": "tcp",
        "process_name": "proc",
        "pid": 42,
        "exe": exe,
        "lon": 10.7,
        "lat": 59.9,
        "city": f"place {value}",
        "country": "Norway",
        "country_code": "NO",
        "asn": 64500,
        "asn_org": f"operator {value}",
        "app_name": f"name {value}",
        "app_creator": f"creator {value}",
        "app_verification_status": "unknown",
        "app_signature_state": "Unpackaged",
        "app_signature_state_details": f"details {value}",
    }


def _render_details(
    value: str,
    exe: str,
    *,
    technical: bool,
    is_docker: bool,
    filesystem_key: str | None = None,
) -> list[Any]:
    """Build the details text for one candidate and render it as the map click modal does."""
    cache = ConnectionState().merge([_candidate(value, exe, filesystem_key)])
    view = ServicePointViewBuilder(is_docker=is_docker).build_view_from_cache(
        cache, technical_details_enabled=technical
    )
    return _builder().for_click(_click_data(), view, is_docker=is_docker).children


def _props(component: Any) -> dict[str, Any]:
    """Return the properties set on a Dash component."""
    return component.to_plotly_json()["props"]


def _displayed_text(children: list[Any]) -> str:
    """Return the text a user sees in rendered modal children."""
    return "".join(c if isinstance(c, str) else c.children for c in children)


@pytest.mark.parametrize("value", _DISPLAY_VALUES)
@pytest.mark.parametrize("technical", [False, True])
def test_for_click_displays_values_exactly_without_injected_markup(
    value: str, technical: bool
) -> None:
    """Each displayed field keeps its exact value, and only TapMap's own components appear."""
    children = _render_details(value, "/opt/app/bin/app", technical=technical, is_docker=False)

    text = _displayed_text(children)
    for field in ("place", "operator", "name"):
        assert f"{field} {value}" in text
    spans = [c for c in children if not isinstance(c, str)]
    if technical:
        assert [(s.className, s.id["path"]) for s in spans] == [("mx-exe-link", "/opt/app/bin/app")]
    else:
        assert f"creator {value}" in text
        assert [(s.children, s.style) for s in spans] == [
            ("■", {"color": "#ffff00"}),
            (f"Unpackaged: details {value}", {"color": "#ffff00"}),
        ]


@pytest.mark.parametrize("value", _DISPLAY_VALUES)
def test_for_click_displays_values_exactly_for_another_filesystem(value: str) -> None:
    """Technical details for another filesystem display values exactly and add only a tooltip."""
    exe = f"/opt/{value}/app"

    children = _render_details(value, exe, technical=True, is_docker=False, filesystem_key="2050:2")

    spans = [c for c in children if not isinstance(c, str)]
    assert [_props(s) for s in spans] == [{"children": elide_path_middle(exe), "title": exe}]
    assert f"name {value}" in _displayed_text(children)


@pytest.mark.parametrize(
    "exe",
    [
        '/opt/a"b/app',
        "/opt/x</exe>y/app",
        "/opt/&amp;'&#39;/app",
        '/opt/a<span style="color:#00ff66">b</span>/app',
        "/opt/a\nb/app",
    ],
)
@pytest.mark.parametrize(
    ("is_docker", "filesystem_key", "is_revealable"),
    [(False, None, True), (True, None, False), (False, "2050:2", False), (True, "2050:2", False)],
)
def test_for_click_executable_path_rendering(
    exe: str, is_docker: bool, filesystem_key: str | None, is_revealable: bool
) -> None:
    """The shortened path has the exact full path as tooltip; only revealable paths are links."""
    children = _render_details(
        "App", exe, technical=True, is_docker=is_docker, filesystem_key=filesystem_key
    )

    expected = {"children": elide_path_middle(exe), "title": exe}
    if is_revealable:
        expected |= {
            "className": "mx-exe-link",
            "id": {"type": "reveal-exe", "path": exe, "idx": 0},
            "n_clicks": 0,
        }
    assert [_props(c) for c in children if not isinstance(c, str)] == [expected]
