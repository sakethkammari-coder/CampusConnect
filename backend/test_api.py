import unittest
from types import SimpleNamespace

import app as api_module
from postgrest import APIError


class Query:
    def __init__(self, database, table):
        self.database = database
        self.table_name = table
        self.operation = "select"
        self.payload = None
        self.filters = {}
        self.single = False

    def select(self, *_args, **_kwargs):
        return self

    def insert(self, payload):
        self.operation, self.payload = "insert", payload
        return self

    def update(self, payload):
        self.operation, self.payload = "update", payload
        return self

    def delete(self):
        self.operation = "delete"
        return self

    def eq(self, key, value):
        self.filters[key] = str(value)
        return self

    def maybe_single(self):
        self.single = True
        return self

    def execute(self):
        rows = self.database.rows.setdefault(self.table_name, [])
        matches = [row for row in rows if all(str(row.get(k)) == v for k, v in self.filters.items())]
        if self.operation == "insert":
            if self.table_name == "events" and self.database.strict_event_columns and set(self.payload) - {"title", "capacity", "organizer_id", "status"}:
                raise APIError({"message": "Could not find the venue column in the schema cache"})
            if self.table_name == "registrations" and self.database.strict_registration_columns and set(self.payload) - {"event_id", "user_id"}:
                raise APIError({"message": "Could not find the student_name column in the schema cache"})
            row = dict(self.payload)
            row.setdefault("id", str(len(rows) + 1))
            rows.append(row)
            matches = [row]
        elif self.operation == "update":
            if self.table_name == "events" and self.database.strict_event_columns and set(self.payload) - {"title", "capacity", "organizer_id", "status"}:
                raise APIError({"message": "Could not find the venue column in the schema cache"})
            for row in matches:
                row.update(self.payload)
        elif self.operation == "delete":
            self.database.rows[self.table_name] = [row for row in rows if row not in matches]
        if self.single and not matches:
            return None
        data = matches[0] if self.single else matches
        return SimpleNamespace(data=data, count=len(matches))


class FakeDatabase:
    def __init__(self):
        self.rows = {"events": [], "registrations": []}
        self.strict_registration_columns = False
        self.strict_event_columns = False

    def table(self, name):
        return Query(self, name)

    def rpc(self, _name, args):
        payload = args["p_payload"]
        event = next((e for e in self.rows["events"] if str(e["id"]) == str(payload["event_id"])), None)
        regs = self.rows["registrations"]
        if event is None:
            result = {"ok": False, "error": "Event not found"}
        elif event.get("status") == "closed":
            result = {"ok": False, "error": "Registration is closed for this event"}
        elif any(str(r["event_id"]) == str(event["id"]) and str(r["user_id"]) == str(payload["user_id"]) for r in regs):
            result = {"ok": False, "error": "You are already registered for this event"}
        elif len([r for r in regs if str(r["event_id"]) == str(event["id"])]) >= int(event["capacity"]):
            result = {"ok": False, "error": "This event is full"}
        else:
            row = {**payload, "id": str(len(regs) + 1), "created_at": "2026-12-29"}
            regs.append(row)
            result = {"ok": True, "registration": row}
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=result))


class MissingRpcDatabase(FakeDatabase):
    def rpc(self, *_args):
        def fail():
            raise APIError({"message": "Could not find the function public.register_for_event(p_payload) in the schema cache"})
        return SimpleNamespace(execute=fail)


class CampusConnectApiTests(unittest.TestCase):
    def setUp(self):
        self.database = FakeDatabase()
        self.original = api_module.supabase
        api_module.supabase = self.database
        self.client = api_module.app.test_client()

    def tearDown(self):
        api_module.supabase = self.original

    def test_event_registration_and_seat_lifecycle(self):
        event_response = self.client.post("/api/events", json={"title": "Studio night", "capacity": 1, "status": "open"})
        self.assertEqual(event_response.status_code, 201)
        event_id = event_response.get_json()["id"]

        payload = {"event_id": event_id, "user_id": "student-a", "student_name": "A Student"}
        first = self.client.post("/api/registrations", json=payload)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(self.client.post("/api/registrations", json=payload).status_code, 409)
        self.assertEqual(len(self.client.get("/api/me/registrations?user_id=student-a").get_json()), 1)
        self.assertEqual(len(self.client.get(f"/api/events/{event_id}/registrations").get_json()), 1)
        self.assertEqual(self.client.post("/api/registrations", json={**payload, "user_id": "student-b"}).status_code, 409)

        registration_id = first.get_json()["id"]
        self.assertEqual(self.client.delete(f"/api/registrations/{registration_id}?user_id=student-a").status_code, 200)
        self.assertEqual(self.client.post("/api/registrations", json={**payload, "user_id": "student-b"}).status_code, 201)

        self.assertEqual(self.client.patch(f"/api/events/{event_id}", json={"status": "closed"}).status_code, 200)
        self.assertEqual(self.client.post("/api/registrations", json={**payload, "user_id": "student-c"}).status_code, 409)
        self.assertEqual(self.client.delete(f"/api/events/{event_id}").status_code, 200)
        self.assertEqual(self.client.get("/api/events").get_json(), [])
        self.assertEqual(self.database.rows["registrations"], [])

    def test_cors_preflight_allows_frontend_methods_and_headers(self):
        for path, method in (("/api/events", "POST"), ("/api/events/event-1", "PATCH"), ("/api/registrations/registration-1", "DELETE")):
            response = self.client.options(path, headers={
                "Origin": "https://campusconnect.vercel.app",
                "Access-Control-Request-Method": method,
                "Access-Control-Request-Headers": "content-type,accept",
            })
            self.assertEqual(response.status_code, 204)
            self.assertEqual(response.headers["Access-Control-Allow-Origin"], "*")
            self.assertIn(method, response.headers["Access-Control-Allow-Methods"])
            self.assertIn("Content-Type", response.headers["Access-Control-Allow-Headers"])

    def test_registration_fallback_works_without_rpc_or_detail_columns(self):
        self.database = MissingRpcDatabase()
        self.database.strict_registration_columns = True
        api_module.supabase = self.database

        missing = self.client.post("/api/registrations", json={"event_id": "missing", "user_id": "student-1"})
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(self.client.get("/api/events/missing").status_code, 404)
        self.database.rows["events"] = [{"id": "event-1", "title": "Workshop", "capacity": 1, "status": "open"}]
        payload = {"event_id": "event-1", "user_id": "student-1", "student_name": "Campus Student"}
        response = self.client.post("/api/registrations", json=payload)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.database.rows["registrations"][0], {"event_id": "event-1", "user_id": "student-1", "id": "1"})
        self.assertEqual(self.client.post("/api/registrations", json=payload).status_code, 409)
        self.assertEqual(self.client.post("/api/registrations", json={**payload, "user_id": "student-2"}).status_code, 409)

    def test_event_writes_fall_back_to_existing_event_columns(self):
        self.database.strict_event_columns = True
        payload = {"title": "Campus workshop", "capacity": 8, "organizer_id": "organizer-1", "status": "open", "venue": "Lab 1"}
        created = self.client.post("/api/events", json=payload)
        self.assertEqual(created.status_code, 201)
        self.assertNotIn("venue", created.get_json())
        event_id = created.get_json()["id"]
        updated = self.client.patch(f"/api/events/{event_id}", json={**payload, "status": "closed"})
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.get_json()["status"], "closed")


if __name__ == "__main__":
    unittest.main()
