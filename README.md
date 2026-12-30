# CampusConnect API

Flask API backed by Supabase. Render serves it with Gunicorn.

## Run locally

Create `backend/.env` from `backend/.env.example`, fill in your Supabase project URL and publishable key, then run:

```bash
python -m pip install -r requirements.txt
python backend/app.py
```

The API starts at `http://127.0.0.1:5000`. Set `FLASK_DEBUG=true` only when developing locally.

## Frontend

Install and start the React app in a second terminal:

```bash
cd frontend
npm install
npm run dev
```

For local development, copy `frontend/.env.example` to `frontend/.env` and set `VITE_API_URL` to the Flask API URL. Production builds require `VITE_API_URL` and reject HTTP URLs when the site is loaded over HTTPS. Requests use JSON `Content-Type` and `Accept` headers; Flask permits the app's GET, POST, PATCH, DELETE and OPTIONS preflight requests.

## Deploy the frontend on Vercel

Import the GitHub repository in Vercel and set the project **Root Directory** to `frontend`.

| Setting | Value |
| --- | --- |
| Framework preset | Vite |
| Build command | `npm run build` |
| Output directory | `dist` |
| Install command | `npm install` (Vercel default) |

Add this Environment Variable for Production (and Preview if previews should use the API):

| Name | Value |
| --- | --- |
| `VITE_API_URL` | `https://campusconnect-f07c.onrender.com` (no trailing slash) |

Redeploy after adding or changing the variable. `frontend/vercel.json` provides the Vite build/output configuration and SPA fallback. The Render service must allow the request origin through its CORS headers; the current Flask API allows cross-origin requests without credentials.

The backend supports the existing `events` table keys (`id`, `title`, `capacity`, `organizer_id`, `status`) and `registrations` keys (`id`, `event_id`, `user_id`, `created_at`). Run `backend/campusconnect_setup.sql` in the Supabase SQL Editor to add optional event/student detail fields, the registration RPC, and the event insert policy needed by this app's publishable-key API. The current organizer profiles are local demo profiles rather than Supabase Auth identities, so that policy allows any visitor to publish an event. Add organizer authentication and replace the policy with an authenticated organizer check before using this app for restricted publishing.

The frontend role switch is a local demo identity selector, not authentication. Each role’s profile is kept in browser local storage.

## Endpoints

| Method | Path | Behavior |
| --- | --- | --- |
| GET | `/api/events` | List events |
| POST | `/api/events` | Create an event using a JSON object with event table column names |
| GET, PATCH, DELETE | `/api/events/{id}` | Read, update, or remove an event (deletion also removes its registrations) |
| POST | `/api/registrations` | Create a registration using registration table column names; `event_id` is required |
| DELETE | `/api/registrations/{id}?user_id={id}` | Remove a registration |
| GET | `/api/me/registrations?user_id={id}` | List registrations for the supplied user ID |
| GET | `/api/events/{id}/registrations` | List registrations for one event |

The API does not implement application-level authentication or authorization. CORS allows requests from any origin. Supabase still applies the database grants and Row Level Security policies configured for the publishable key, so configure those policies to permit the access this API needs.

## Deploy on Render

The root `render.yaml` defines the Python web service, build command, Gunicorn start command, and health check. Push this project to GitHub, then create a Render Blueprint from the repository. Set `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` when Render prompts for the unsynced environment values. Do not upload `backend/.env` or use a Supabase secret/service-role key.
