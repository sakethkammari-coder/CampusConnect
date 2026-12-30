import os
from threading import Lock
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, request
from postgrest import APIError
from supabase import Client, create_client


load_dotenv(Path(__file__).resolve().with_name(".env"))

app = Flask(__name__)

SUPABASE_URL = os.environ.get("SUPABASE_URL") or os.environ.get("NEXT_PUBLIC_SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_PUBLISHABLE_KEY") or os.environ.get(
    "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"
)

if not SUPABASE_URL or not SUPABASE_KEY:
    raise RuntimeError("Set SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY in the environment")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
registration_lock = Lock()


def error_response(message, status):
    return jsonify({"error": message}), status


@app.after_request
def add_cors_headers(response):
    """Allow browser clients hosted on any origin to call this API."""
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, PATCH, PUT, DELETE, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Accept"
    return response


def handle_api_error(error):
    # PostgREST details are useful for validation errors but shouldn't expose internals.
    return error_response(getattr(error, "message", "Database request failed"), 400)


def register_with_existing_schema(payload):
    """Fallback for installations that have not installed the atomic SQL RPC yet."""
    with registration_lock:
        existing = (supabase.table("registrations").select("id")
                    .eq("event_id", payload["event_id"])
                    .eq("user_id", payload["user_id"]).execute())
        if existing.data:
            return error_response("You are already registered for this event", 409)

        event_response = (supabase.table("events").select("*")
                          .eq("id", payload["event_id"]).maybe_single().execute())
        event = getattr(event_response, "data", None) if event_response is not None else None
        if event is None:
            return error_response("Event not found", 404)
        if event.get("is_closed") or str(event.get("status", "")).lower() in ("closed", "cancelled"):
            return error_response("Registration is closed for this event", 409)

        capacity = event.get("capacity", event.get("max_capacity"))
        if capacity is not None:
            regs = (supabase.table("registrations").select("id", count="exact")
                    .eq("event_id", payload["event_id"]).execute())
            if (regs.count if regs.count is not None else len(regs.data or [])) >= int(capacity):
                return error_response("This event is full", 409)

        try:
            response = supabase.table("registrations").insert(payload).execute()
        except APIError as error:
            message = str(getattr(error, "message", "")).lower()
            optional_fields = {"student_name", "student_email", "student_id", "department"}
            if not optional_fields.intersection(payload) or "column" not in message:
                raise
            # The current deployed schema only has event_id and user_id; keep registration usable.
            response = supabase.table("registrations").insert({
                "event_id": payload["event_id"], "user_id": payload["user_id"]
            }).execute()
        return jsonify(response.data[0] if response.data else payload), 201


def persist_event(payload, event_id=None):
    """Use the original event columns when optional descriptive columns are absent."""
    query = supabase.table("events")
    try:
        if event_id is None:
            return query.insert(payload).select("*").execute()
        return query.update(payload).eq("id", event_id).select("*").execute()
    except APIError as error:
        message = str(getattr(error, "message", "")).lower()
        optional_fields = {"category", "date", "start_time", "venue", "description", "organizer_name"}
        if not optional_fields.intersection(payload) or "column" not in message:
            raise
        core = {key: value for key, value in payload.items() if key in {"title", "capacity", "organizer_id", "status"}}
        if event_id is None:
            return query.insert(core).select("*").execute()
        return query.update(core).eq("id", event_id).select("*").execute()


@app.get("/")
def index():
    return jsonify({"service": "CampusConnect API"})


@app.route("/api/events", methods=["GET", "POST", "OPTIONS"])
def events():
    if request.method == "OPTIONS":
        return "", 204
    if request.method == "GET":
        try:
            response = supabase.table("events").select("*").execute()
            return jsonify(response.data)
        except APIError as error:
            return handle_api_error(error)

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not payload:
        return error_response("A JSON event object is required", 400)
    try:
        response = persist_event(payload)
        return jsonify(response.data[0] if response.data else None), 201
    except APIError as error:
        return handle_api_error(error)


@app.route("/api/events/<event_id>", methods=["GET", "PATCH", "PUT", "DELETE", "OPTIONS"])
def event_detail(event_id):
    if request.method == "OPTIONS":
        return "", 204
    try:
        if request.method in ("PATCH", "PUT"):
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict) or not payload:
                return error_response("A JSON event object is required", 400)
            response = persist_event(payload, event_id)
            if not response.data:
                return error_response("Event not found", 404)
            return jsonify(response.data[0])
        if request.method == "DELETE":
            supabase.table("registrations").delete().eq("event_id", event_id).execute()
            response = supabase.table("events").delete().eq("id", event_id).select("id").execute()
            if not response.data:
                return error_response("Event not found", 404)
            return jsonify({"deleted": True})
        response = supabase.table("events").select("*").eq("id", event_id).maybe_single().execute()
        event = getattr(response, "data", None) if response is not None else None
        if event is None:
            return error_response("Event not found", 404)
        return jsonify(event)
    except APIError as error:
        return handle_api_error(error)


@app.route("/api/registrations", methods=["POST", "OPTIONS"])
def create_registration():
    if request.method == "OPTIONS":
        return "", 204
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not payload.get("event_id"):
        return error_response("event_id is required", 400)

    if not payload.get("user_id"):
        return error_response("user_id is required", 400)
    try:
        response = supabase.rpc("register_for_event", {"p_payload": payload}).execute()
        result = response.data
        if isinstance(result, list) and result:
            result = result[0]
        if not isinstance(result, dict) or not result.get("ok"):
            return error_response((result or {}).get("error", "Registration could not be completed"), 409)
        return jsonify(result.get("registration") or payload), 201
    except APIError as error:
        message = str(getattr(error, "message", "")).lower()
        if "register_for_event" in message and "function" in message:
            try:
                return register_with_existing_schema(payload)
            except APIError as fallback_error:
                return handle_api_error(fallback_error)
        return handle_api_error(error)


@app.route("/api/registrations/<registration_id>", methods=["DELETE", "OPTIONS"])
def delete_registration(registration_id):
    if request.method == "OPTIONS":
        return "", 204
    user_id = request.args.get("user_id")
    try:
        query = supabase.table("registrations").delete().eq("id", registration_id)
        if user_id:
            query = query.eq("user_id", user_id)
        response = query.select("id").execute()
        if not response.data:
            return error_response("Registration not found", 404)
        return jsonify({"deleted": True})
    except APIError as error:
        return handle_api_error(error)


@app.route("/api/me/registrations", methods=["GET", "OPTIONS"])
def my_registrations():
    if request.method == "OPTIONS":
        return "", 204
    user_id = request.args.get("user_id")
    if not user_id:
        return error_response("user_id query parameter is required", 400)
    try:
        response = (
            supabase.table("registrations")
            .select("*")
            .eq("user_id", user_id)
            .execute()
        )
        return jsonify(response.data)
    except APIError as error:
        return handle_api_error(error)


@app.route("/api/events/<event_id>/registrations", methods=["GET", "OPTIONS"])
def event_registrations(event_id):
    if request.method == "OPTIONS":
        return "", 204
    try:
        response = (
            supabase.table("registrations")
            .select("*")
            .eq("event_id", event_id)
            .execute()
        )
        return jsonify(response.data)
    except APIError as error:
        return handle_api_error(error)


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true")
