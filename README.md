# CampusConnect API

Flask API backed by Supabase. Render serves it with Gunicorn.

## Run locally

Create `backend/.env` from `backend/.env.example`, fill in your Supabase project URL and publishable key, then run:

```bash
python -m pip install -r requirements.txt
python backend/app.py
```

The API starts at `http://127.0.0.1:5000`. Set `FLASK_DEBUG=true` only when developing locally.

## Endpoints

| Method | Path | Behavior |
| --- | --- | --- |
| GET | `/api/events` | List events |
| POST | `/api/events` | Create an event using a JSON object with event table column names |
| GET | `/api/events/{id}` | Get one event |
| POST | `/api/registrations` | Create a registration using registration table column names; `event_id` is required |
| GET | `/api/me/registrations?user_id={id}` | List registrations for the supplied user ID |
| GET | `/api/events/{id}/registrations` | List registrations for one event |

The API does not implement application-level authentication or authorization. CORS allows requests from any origin. Supabase still applies the database grants and Row Level Security policies configured for the publishable key, so configure those policies to permit the access this API needs.

## Deploy on Render

The root `render.yaml` defines the Python web service, build command, Gunicorn start command, and health check. Push this project to GitHub, then create a Render Blueprint from the repository. Set `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` when Render prompts for the unsynced environment values. Do not upload `backend/.env` or use a Supabase secret/service-role key.
