"""
moin_all_in_one_accessibility/plugin.py
========================================
Core Flask Blueprint for All-in-One Accessibility widget in MoinMoin 2.0.

This module:
  - Registers a Flask Blueprint with MoinMoin's application
  - Injects the AIOA widget <script> tag into every page via a Jinja2
    context processor (analogous to Django's context_processors.py)
  - Provides a /+accessibility/ admin UI for configuring widget settings
  - Persists settings in a JSON file (no DB dependency — pure Flask/MoinMoin)
  - Registers the domain on first startup via add-user-domain API
    (called ONCE per domain, mirrors Django apps.py / registration.py)
  - On Save Settings, calls widget-setting-update-platform API
    (mirrors Django admin.py save_model logic)
"""

import os
import json
import threading
import base64
from datetime import datetime
from urllib.parse import urlparse

import requests
from flask import (
    Blueprint, render_template, request,
    redirect, url_for, flash, current_app,
)

# ---------------------------------------------------------------------------
# Blueprint
# ---------------------------------------------------------------------------

blueprint = Blueprint(
    "all_in_one_accessibility",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/+accessibility/static",
    url_prefix="/+accessibility",
)

# ---------------------------------------------------------------------------
# Settings helpers  (mirrors Django models.py + admin.py save_model logic)
# ---------------------------------------------------------------------------

SETTINGS_FILE_NAME = "aioa_settings.json"
SETTINGS_VERSION   = 1   

DEFAULTS = {
    "aioa_color_code":             "420083",
    "aioa_place":                  "bottom_right",
    "aioa_size":                   "oversize",
    "aioa_icon_type":              "aioa-icon-type-1",
    "aioa_icon_size":              "aioa-default-icon",
    "enable_widget_icon_position": False,
    "to_the_right_px":             20,
    "to_the_right":                "to_the_left",
    "to_the_bottom_px":            20,
    "to_the_bottom":               "to_the_bottom",
    "enable_icon_custom_size":     False,
    "aioa_size_value":             50,
}

POSITION_CHOICES = [
    ("top_left",      "Top Left"),
    ("top_center",    "Top Center"),
    ("top_right",     "Top Right"),
    ("middle_left",   "Middle Left"),
    ("middle_right",  "Middle Right"),
    ("bottom_left",   "Bottom Left"),
    ("bottom_center", "Bottom Center"),
    ("bottom_right",  "Bottom Right"),
]

SIZE_CHOICES = [
    ("regular",  "Regular Size"),
    ("oversize", "Oversize"),
]

ICON_SIZE_CHOICES = [
    ("aioa-big-icon",         "Big"),
    ("aioa-medium-icon",      "Medium"),
    ("aioa-default-icon",     "Default"),
    ("aioa-small-icon",       "Small"),
    ("aioa-extra-small-icon", "Extra Small"),
]

ICON_CHOICES = [
    (f"aioa-icon-type-{i}",
     f"https://www.skynettechnologies.com/sites/default/files/aioa-icon-type-{i}.svg")
    for i in range(1, 30)
]


def _settings_path():
    """
    Return absolute path for aioa_settings.json.
    Priority: app.instance_path → package directory (always writable in venv).
    The caller (save_settings) ensures the directory exists via makedirs.
    """
    try:
        app = current_app._get_current_object()
        instance = getattr(app, "instance_path", None)
        if instance:
            return os.path.join(instance, SETTINGS_FILE_NAME)
    except RuntimeError:
        pass
    # Fallback: store next to plugin.py — always writable in a venv install
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), SETTINGS_FILE_NAME)


def load_settings():
    """Return settings dict, falling back to DEFAULTS for missing keys."""
    path = _settings_path()
    if os.path.exists(path):
        try:
            with open(path) as f:
                stored = json.load(f)
            merged = dict(DEFAULTS)
            merged.update(stored)
            return merged
        except Exception:
            pass
    return dict(DEFAULTS)


def save_settings(data: dict):
    """Persist settings dict to JSON file, creating the directory if needed.
    Never mutates the caller's dict — stamps _version into a copy only."""
    path = _settings_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    payload = dict(data)                  # copy — never mutate caller's dict
    payload["_version"] = SETTINGS_VERSION
    with open(path, "w") as f:
        json.dump(payload, f, indent=2)


# ---------------------------------------------------------------------------
# Domain registration  (mirrors Django registration.py + apps.py)
#
# add-user-domain is called ONCE per domain on plugin install/startup.
# The flag file (.aioa_registered.json) prevents duplicate calls across
# server restarts — identical behaviour to Django's post_migrate signal + flag.
# ---------------------------------------------------------------------------

_REG_FILE_NAME = ".aioa_registered.json"


def _reg_path():
    try:
        app = current_app._get_current_object()
        instance = getattr(app, "instance_path", None)
        if instance:
            return os.path.join(instance, _REG_FILE_NAME)
    except RuntimeError:
        pass
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), _REG_FILE_NAME)


def _read_registered():
    path = _reg_path()
    if not os.path.exists(path):
        return {}
    try:
        with open(path) as f:
            data = json.load(f)
        return data.get("domains", {})
    except Exception:
        return {}


def _write_registered(domains: dict):
    path = _reg_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump({"domains": domains}, f, indent=2)


def _detect_eu():
    """Returns True if the server is running in an EU country."""
    try:
        r = requests.get("https://ipapi.co/json/", timeout=5)
        if r.status_code == 200:
            return r.json().get("in_eu", False)
    except Exception:
        pass
    return False


def register_domain(domain_url: str, domain_name: str):
    """
    Registers a single domain with the Skynet AIOA add-user-domain API.

    Called once per domain via a background daemon thread in init_app().
    Subsequent startups skip already-registered domains (flag-file guard),
    matching Django's registration.py register_domain_on_install() behaviour.

    Parameters
    ----------
    domain_url  : Full URL, e.g. "https://wiki.example.com"
    domain_name : Hostname,   e.g. "wiki.example.com"
    """
    registered = _read_registered()
    if domain_name in registered:
        print(f"[AIOA] Domain already registered: {domain_name} — skipping.")
        return  # Guard: call API only once per domain

    in_eu = _detect_eu()
    no_required_eu = 0 if in_eu else 1

    payload = {
        "name":            domain_name,
        "email":           f"no-reply@{domain_name}",
        "company_name":    "",
        "website":         base64.b64encode(domain_url.encode()).decode(),
        "package_type":    "basic",
        "start_date":      datetime.utcnow().isoformat(),
        "end_date":        "",
        "price":           "",
        "discount_price":  "0",
        "platform":        "MoinMoin",        # platform identifier
        "api_key":         "",
        "is_trial_period": "",
        "is_free_widget":  "1",
        "bill_address":    "",
        "country":         "",
        "state":           "",
        "city":            "",
        "post_code":       "",
        "transaction_id":  "",
        "subscr_id":       "",
        "payment_source":  "",
        "no_required_eu":  no_required_eu,
    }

    try:
        resp = requests.post(
            "https://ada.skynettechnologies.us/api/add-user-domain",
            data=payload,
            timeout=10,
        )
        registered[domain_name] = {
            "api_called":     True,
            "registered_at":  datetime.utcnow().isoformat(),
            "domain_url":     domain_url,
            "no_required_eu": no_required_eu,
            "status_code":    resp.status_code,
        }
        print(f"[AIOA] ✓ Registered: {domain_name} (HTTP {resp.status_code})")
    except Exception as e:
        registered[domain_name] = {
            "api_called":    True,
            "registered_at": datetime.utcnow().isoformat(),
            "error":         str(e),
        }
        print(f"[AIOA] ✗ Registration failed for {domain_name}: {e}")

    _write_registered(registered)


# ---------------------------------------------------------------------------
# Widget URL helper  (mirrors Django context_processors.py)
# ---------------------------------------------------------------------------

EU_SCRIPT_URL   = "https://eu.skynettechnologies.com/accessibility/js/all-in-one-accessibility-js-widget-minify.js?colorcode="
BASE_SCRIPT_URL = "https://www.skynettechnologies.com/accessibility/js/all-in-one-accessibility-js-widget-minify.js?colorcode="


def get_widget_url():
    """
    Returns the correct widget JS URL (EU or global) based on registration data.
    Falls back to global (non-EU) if no registration info is available.
    """
    try:
        reg = _read_registered()
        if reg:
            first = next(iter(reg.values()))
            if first.get("no_required_eu", 1) == 0:
                return EU_SCRIPT_URL
    except Exception:
        pass
    return BASE_SCRIPT_URL


# ---------------------------------------------------------------------------
# Context processor — injects AIOA_SCRIPT into every Jinja2 template
# ---------------------------------------------------------------------------

def build_widget_src(settings: dict) -> str:
    """
    Build the widget <script src> URL exactly as the Django plugin does.

    Django reference (context_processors.py + base.html):
      AIOA_URL = "...all-in-one-accessibility-js-widget-minify.js?colorcode=<color>"
      Template: <script id="aioa-adawidget" src="{{ AIOA_URL }}"></script>

    Only the colorcode is appended to the URL.
    All other settings (position, icontype, iconsize, size) are fetched
    by the Skynet loader from the server-side API using the registered
    domain token — they are NOT passed as URL params.
    """
    base_url = get_widget_url()   # ends with "colorcode="
    color    = settings.get("aioa_color_code", DEFAULTS["aioa_color_code"])
    return f"{base_url}{color}"


def aioa_context_processor():
    """
    Injected into Flask app via init_app().
    Mirrors Django's admin_AIOA context processor exactly:
      returns AIOA_WIDGET_SRC = "...?colorcode=<hex>"
    The template emits: <script id="aioa-adawidget" src="{{ AIOA_WIDGET_SRC }}"></script>
    """
    settings = load_settings()
    return {
        "AIOA_WIDGET_SRC": build_widget_src(settings),
        "AIOA_SETTINGS":   settings,
    }


def _inject_widget_script(response):
    """
    After-request hook: injects the AIOA <script> tag directly into the
    HTML <head> of every MoinMoin page response.

    This is the fallback injection path — it works even if the user's
    wiki_local/snippets.html is outdated or missing the AIOA macro call.
    Skips non-HTML responses and the /+accessibility/ admin pages.
    Uses a simple string insert before </head> — no HTML parser needed
    since </head> appears exactly once in every MoinMoin page.
    """
    # Only process HTML pages, skip admin UI, skip non-200
    content_type = response.content_type or ""
    if "text/html" not in content_type:
        return response
    if response.status_code != 200:
        return response

    from flask import request as flask_request
    try:
        if flask_request.path.startswith("/+accessibility"):
            return response
    except Exception:
        return response

    body = response.get_data(as_text=True)

    # Skip if widget already injected (by snippets.html macro or previous hook)
    if 'id="aioa-adawidget"' in body:
        return response

    # Build the script tag
    settings   = load_settings()
    widget_src = build_widget_src(settings)
    script_tag = (
        f'\n    <script id="aioa-adawidget" src="{widget_src}" '
        f'defer type="module"></script>'
    )

    # Insert before </head>
    if "</head>" in body:
        body = body.replace("</head>", script_tag + "\n</head>", 1)
        response.set_data(body)

    return response


# ---------------------------------------------------------------------------
# Admin views — /+accessibility/
# ---------------------------------------------------------------------------

@blueprint.route("/", methods=["GET"])
def admin_index():
    settings = load_settings()

    return render_template(
        "aioa_admin.html",
        settings=settings,
        position_choices=POSITION_CHOICES,
        size_choices=SIZE_CHOICES,
        icon_choices=ICON_CHOICES,
        icon_size_choices=ICON_SIZE_CHOICES,
    )


@blueprint.route("/save", methods=["POST"])
def admin_save():
    """
    Save settings from the admin form and sync to Skynet platform API.

    Two API calls are made (matching Django admin.py save_model):
      1. Local JSON file save (always)
      2. widget-setting-update-platform (non-fatal if it fails)

    The add-user-domain call is NOT made here — it runs once at startup
    via init_app() background thread (matching Django apps.py ready()).
    """
    settings = load_settings()

    # Read form values
    settings["aioa_color_code"]             = request.form.get("aioa_color_code", "420083").lstrip("#")
    settings["aioa_place"]                  = request.form.get("aioa_place", "bottom_right")
    settings["aioa_size"]                   = request.form.get("aioa_size", "oversize")
    settings["aioa_icon_type"]              = request.form.get("aioa_icon_type", "aioa-icon-type-1")
    settings["aioa_icon_size"]              = request.form.get("aioa_icon_size", "aioa-default-icon")
    settings["enable_widget_icon_position"] = "enable_widget_icon_position" in request.form
    settings["to_the_right_px"]             = int(request.form.get("to_the_right_px", 20))
    settings["to_the_right"]                = request.form.get("to_the_right", "to_the_left")
    settings["to_the_bottom_px"]            = int(request.form.get("to_the_bottom_px", 20))
    settings["to_the_bottom"]              = request.form.get("to_the_bottom", "to_the_bottom")
    settings["enable_icon_custom_size"]     = "enable_icon_custom_size" in request.form
    settings["aioa_size_value"]             = int(request.form.get("aioa_size_value", 50))

    # 1. Save locally
    save_settings(settings)

    # 2. Sync to Skynet platform API (widget-setting-update-platform)
    #    Non-fatal — settings are saved locally regardless
    _sync_widget_settings(settings)

    flash("Accessibility settings saved successfully.", "success")
    return redirect(url_for("all_in_one_accessibility.admin_index"))


def _sync_widget_settings(settings: dict):
    """
    Push widget settings to the Skynet platform API.
    Mirrors Django admin.py save_model() exactly.

    Endpoint: POST https://ada.skynettechnologies.us/api/widget-setting-update-platform
    """
    try:
        domain = urlparse(request.url_root.rstrip("/"))
        domain_url = f"{domain.scheme}://{domain.hostname}"

        data = {
            "u":                         domain_url,
            "widget_color_code":         settings["aioa_color_code"],
            "is_widget_custom_position": int(settings["enable_widget_icon_position"]),
            "is_widget_custom_size":     int(settings["enable_icon_custom_size"]),
            "widget_icon_type":          settings["aioa_icon_type"],
            "widget_size":               1 if settings["aioa_size"] == "oversize" else 0,
        }

        if not settings["enable_widget_icon_position"]:
            data.update({
                "widget_position_top":    None,
                "widget_position_right":  None,
                "widget_position_bottom": None,
                "widget_position_left":   None,
                "widget_position":        settings["aioa_place"],
            })
        else:
            pos = {"top": None, "right": None, "bottom": None, "left": None}
            if settings["to_the_right"] == "to_the_left":
                pos["left"]  = settings["to_the_right_px"]
            else:
                pos["right"] = settings["to_the_right_px"]
            if settings["to_the_bottom"] == "to_the_top":
                pos["top"]    = settings["to_the_bottom_px"]
            else:
                pos["bottom"] = settings["to_the_bottom_px"]
            data.update({f"widget_position_{k}": v for k, v in pos.items()})
            data["widget_position"] = ""

        if not settings["enable_icon_custom_size"]:
            data["widget_icon_size"]        = settings["aioa_icon_size"]
            data["widget_icon_size_custom"] = 0
        else:
            data["widget_icon_size"]        = ""
            data["widget_icon_size_custom"] = settings["aioa_size_value"]

        resp = requests.post(
            "https://ada.skynettechnologies.us/api/widget-setting-update-platform",
            json=data,
            headers={"Content-Type": "application/json"},
            timeout=10,
        )
        print(f"[AIOA] ✓ Widget settings synced (HTTP {resp.status_code})")
    except Exception as e:
        print(f"[AIOA] ✗ Widget settings sync failed (non-fatal): {e}")


# ---------------------------------------------------------------------------
# init_app — call this from wikiconfig.py or a Flask app factory
# ---------------------------------------------------------------------------

def init_app(app, domain_url: str = None, domain_name: str = None):
    """
    Register the AIOA blueprint and context processor with a Flask/MoinMoin app.

    Mirrors Django's AccessibilityConfig.ready() in apps.py:
      - Registers the blueprint (= Django app registration)
      - Injects context processor (= Django context_processors.py)
      - Fires add-user-domain registration ONCE in a background thread
        (= Django post_migrate signal + background thread in apps.py)

    Usage in wikiconfig.py::

        from moin_all_in_one_accessibility.plugin import init_app
        init_app(
            application,
            domain_url="https://mywiki.example.com",
            domain_name="mywiki.example.com",
        )

    Parameters
    ----------
    app         : Flask application object (MoinMoin's WSGI app)
    domain_url  : Full URL of the wiki, e.g. "https://wiki.example.com"
    domain_name : Hostname only,           e.g. "wiki.example.com"
    """
    app.register_blueprint(blueprint)
    app.context_processor(aioa_context_processor)
    app.after_request(_inject_widget_script)

    # ── Write default settings on first install ONLY ────────────────────────
    # Rules:
    #   • File does not exist → fresh install → write defaults once.
    #   • File exists but has old _version → migrate: merge stored values
    #     over defaults so existing user settings are preserved.
    #   • File exists and version matches → do nothing, never overwrite.
    #   • File exists but is corrupt → warn and leave it; load_settings()
    #     will fall back to DEFAULTS at runtime without destroying the file.
    with app.app_context():
        path = _settings_path()
        if not os.path.exists(path):
            # Genuine first install — safe to write defaults
            save_settings(dict(DEFAULTS))
            print("[AIOA] ✓ Fresh install: default settings written.")
        else:
            try:
                with open(path) as f:
                    stored = json.load(f)
                if stored.get("_version") != SETTINGS_VERSION:
                    # Version upgrade: carry forward existing values, fill gaps with defaults
                    merged = dict(DEFAULTS)
                    merged.update({k: v for k, v in stored.items() if k != "_version"})
                    save_settings(merged)
                    print("[AIOA] ✓ Settings migrated to version", SETTINGS_VERSION)
                # else: version matches — leave the file untouched
            except Exception as e:
                print(f"[AIOA] ⚠ Could not read settings file (leaving unchanged): {e}")
    # ─────────────────────────────────────────────────────────────────────────
 
    # Fire add-user-domain registration once in a background thread.
    # The register_domain() function has its own flag-file guard so the
    # API is called only once per domain regardless of restarts.
    if domain_url and domain_name:
        t = threading.Thread(
            target=register_domain,
            args=(domain_url, domain_name),
            daemon=False,  # must complete — not killed on process exit
        )
        t.start()
    else:
        print("[AIOA] ⚠ No domain_url/domain_name provided to init_app() — "
              "add-user-domain registration skipped. Pass them in wikiconfig.py.")

    print("[AIOA] ✓ All-in-One Accessibility plugin loaded.")
