"""Unambiguous inputs for Folio's API routes."""

from flask import abort, current_app, request

MAX_SQLITE_ID = 2**63 - 1


def query_args(*allowed):
    for key, values in request.args.lists():
        if key not in allowed:
            abort(400, "This endpoint does not accept that query parameter.")
        if len(values) != 1:
            abort(400, "Supply each query parameter only once.")
    return request.args


def unique_json_fields(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            abort(400, "Supply each JSON field only once.")
        value[key] = item
    return value


def json_body():
    if not request.is_json:
        abort(415, "Send the request body as JSON.")
    try:
        value = current_app.json.loads(request.get_data(), object_pairs_hook=unique_json_fields)
    except (ValueError, RecursionError):
        abort(400, "Send a valid JSON object.")
    if not isinstance(value, dict):
        abort(400, "Send a valid JSON object.")
    return value
