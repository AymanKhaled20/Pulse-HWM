"""Device-assignment storage — pure CRUD on the rgb_device_assignment blob.

The blob lives in the standard settings table as JSON:
    {"<driver_id>/<device_id>": {"effect": id, "params": {...}, "enabled": bool}}

Kept Qt-free and separate from the UI so add/remove/toggle are unit-tested;
the RGB tab (and later, sync/email exports) call these helpers. Corrupt
blobs are treated as empty — the settings loader already guards on load,
but a mid-session rewrite must not trust that alone.
"""

from __future__ import annotations

import json

from pulse_hwm.rgb.engine import DeviceAssignment


def _blob(data) -> dict:
    if isinstance(data, dict):
        return {
            str(key): value for key, value in data.items() if isinstance(value, dict)
        }
    return {}


def parse_blob(blob: str) -> dict:
    try:
        return _blob(json.loads(blob or "{}"))
    except ValueError:
        return {}


def _blob_text(entries: dict) -> str:
    import json

    return json.dumps(entries, indent=None)


def assign(
    blob: str,
    driver_id: str,
    device_id: str,
    effect_id: str,
    enabled: bool,
    params: dict | None = None,
) -> str:
    """One device's assignment upsert. Returns the NEW blob text (immutable
    flow: callers save the returned string via save_field).

    params=None keeps the device's stored params, so switching effects keeps
    e.g. the chosen color (keys the new effect doesn't use are simply
    ignored when the planner validates them)."""
    entries = parse_blob(blob)
    key = f"{driver_id}/{device_id}"
    kept = _safe_params(entries.get(key, {}))
    entries[key] = {
        "effect": effect_id,
        "params": dict(params) if isinstance(params, dict) else kept,
        "enabled": bool(enabled),
    }
    return _blob_text(entries)


def set_params(blob: str, driver_id: str, device_id: str, params: dict) -> str:
    """Merge params into one device's entry (e.g. a new color from the RGB
    tab). No entry yet → blob unchanged: params without an effect can't
    render anything. Values are NOT trusted here; the planner re-validates
    every param against the effect's ParamSpecs before rendering."""
    entries = parse_blob(blob)
    key = f"{driver_id}/{device_id}"
    if key not in entries:
        return blob
    merged = {**_safe_params(entries[key]), **dict(params)}
    entries[key] = {**entries[key], "params": merged}
    return _blob_text(entries)


def clear(blob: str, driver_id: str, device_id: str) -> str:
    entries = parse_blob(blob)
    entries.pop(f"{driver_id}/{device_id}", None)
    return _blob_text(entries)


def rename_driver(blob: str, old_driver_id: str, new_driver_id: str) -> str:
    """Re-key every "<old>/<device>" entry to "<new>/<device>".

    One-time repair: the RGB tab used to save assignments under the
    wrapper id "composite" while the planner looked them up under the
    device's own driver id "openrgb", so saved effects never applied. An
    entry that already exists under the new id wins (it is the newer one).
    """
    entries = parse_blob(blob)
    prefix = f"{old_driver_id}/"
    renamed = False
    for key in [k for k in entries if k.startswith(prefix)]:
        new_key = f"{new_driver_id}/{key[len(prefix):]}"
        value = entries.pop(key)
        entries.setdefault(new_key, value)
        renamed = True
    return _blob_text(entries) if renamed else blob


def drop_unreachable(blob: str, driver_id: str, device_prefix: str) -> str:
    """Keep only "<driver_id>/<device_prefix>..." entries.

    Anything else is a leftover of a retired driver (e.g. "aula_f75/aula:0",
    or the "openrgb/aula:0" the composite repair produced). No driver can
    ever report those devices again, so left in place they look "missing"
    and force a 5 s OpenRGB rescan on every launch.
    """
    entries = parse_blob(blob)
    keep_prefix = f"{driver_id}/{device_prefix}"
    kept = {key: value for key, value in entries.items() if key.startswith(keep_prefix)}
    return _blob_text(kept) if len(kept) != len(entries) else blob


def entry_of(blob: str, driver_id: str, device_id: str) -> dict | None:
    return parse_blob(blob).get(f"{driver_id}/{device_id}")


def assignments_from_blob(blob: str, catalog, driver_id: str) -> dict:
    """Validation pass across the WHOLE blob → {device_id: DeviceAssignment}
    for one driver. Drops unknown effects + unparseable entries; used by
    tests and (later) a bulk editor. The live path uses the planner's
    loader in manager.py. `catalog=None` skips effect-id validation."""
    from pulse_hwm.rgb.manager import parse_assignment_blob

    result: dict = {}
    if catalog is None:
        for key, value in parse_blob(blob).items():
            key_driver, _, device = key.partition("/")
            if key_driver == driver_id:
                result[device] = DeviceAssignment(
                    str(value.get("effect", "")),
                    params=_safe_params(value),
                    enabled=bool(value.get("enabled", True)),
                )
        return result
    result = {}
    for key, value in parse_blob(blob).items():
        key_driver, _, device = key.partition("/")
        if key_driver == driver_id:
            assignment = parse_assignment_blob(blob, catalog, driver_id, device)
            if assignment is not None:
                result[device] = assignment
    return result


def _safe_params(entry: dict) -> dict:
    params = entry.get("params")
    return params if isinstance(params, dict) else {}
