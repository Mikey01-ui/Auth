import os
from datetime import datetime, timedelta

# Attempt Google imports; degrade gracefully if unavailable
try:
    from google.oauth2.credentials import Credentials  # type: ignore
    from googleapiclient.discovery import build  # type: ignore
    from google_auth_oauthlib.flow import Flow  # type: ignore
    GOOGLE_LIBS_AVAILABLE = True
except ModuleNotFoundError:
    GOOGLE_LIBS_AVAILABLE = False
    Credentials = None  # type: ignore
    Flow = None  # type: ignore
    def build(*args, **kwargs):  # type: ignore
        raise RuntimeError("Google API libraries not installed. Run: pip install -r requirements.txt")

# Scopes for inserting events
SCOPES = ["https://www.googleapis.com/auth/calendar.events"]

GOOGLE_CAL_CLIENT_ID = os.environ.get("GOOGLE_CAL_CLIENT_ID", "").strip()
GOOGLE_CAL_CLIENT_SECRET = os.environ.get("GOOGLE_CAL_CLIENT_SECRET", "").strip()
GOOGLE_CAL_REDIRECT_URI = os.environ.get("GOOGLE_CAL_REDIRECT_URI", "http://localhost:5000/auth/google/calendar/callback").strip()


def calendar_oauth_flow():
    """Build an OAuth Flow object for Google Calendar."""
    if not GOOGLE_LIBS_AVAILABLE:
        raise RuntimeError("Google Calendar libraries missing. Install dependencies first.")
    if not GOOGLE_CAL_CLIENT_ID or not GOOGLE_CAL_CLIENT_SECRET:
        raise RuntimeError("Google Calendar OAuth not configured. Set GOOGLE_CAL_CLIENT_ID and GOOGLE_CAL_CLIENT_SECRET in .env")
    return Flow(
        client_type="web",
        client_config={
            "web": {
                "client_id": GOOGLE_CAL_CLIENT_ID,
                "client_secret": GOOGLE_CAL_CLIENT_SECRET,
                "redirect_uris": [GOOGLE_CAL_REDIRECT_URI],
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token"
            }
        },
        scopes=SCOPES,
        redirect_uri=GOOGLE_CAL_REDIRECT_URI
    )


def create_calendar_event(creds_dict: dict, patient_name: str):
    """Create the GP appointment event using stored credentials.
    Returns the htmlLink if successful, otherwise None.
    """
    if not GOOGLE_LIBS_AVAILABLE:
        print('[CALENDAR] Skipping event creation (Google libs not installed).')
        return None
    try:
        creds = Credentials(
            token=creds_dict.get("token"),
            refresh_token=creds_dict.get("refresh_token"),
            token_uri="https://oauth2.googleapis.com/token",
            client_id=GOOGLE_CAL_CLIENT_ID,
            client_secret=GOOGLE_CAL_CLIENT_SECRET,
            scopes=SCOPES
        )
        service = build("calendar", "v3", credentials=creds)

        # Appointment tomorrow 10:00 local (assume UTC for simplicity, could use timezone later)
        start_time = datetime.utcnow().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
        end_time = start_time + timedelta(minutes=30)

        event_body = {
            "summary": "GP Appointment - Dr. Anderson",
            "location": "Medical Center Downtown",
            "description": "Automated GP appointment for medical consultation. Bring insurance card, ID, and medication list.",
            "start": {"dateTime": start_time.isoformat() + "Z"},
            "end": {"dateTime": end_time.isoformat() + "Z"},
            "attendees": [
                {"email": creds_dict.get("user_email", "")}
            ],
            "reminders": {
                "useDefault": False,
                "overrides": [
                    {"method": "email", "minutes": 60},
                    {"method": "popup", "minutes": 10}
                ]
            }
        }

        event = service.events().insert(calendarId="primary", body=event_body, sendUpdates="all").execute()
        return event.get("htmlLink")
    except Exception as e:
        print(f"[CALENDAR ERROR] {e}")
        return None
