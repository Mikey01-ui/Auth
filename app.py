from flask import Flask, render_template, request, jsonify, send_file, session, redirect, url_for, Response
from datetime import datetime, timedelta
import io
import sqlite3
import os
from functools import wraps
import requests
from dotenv import load_dotenv
import base64
from werkzeug.middleware.proxy_fix import ProxyFix

# LLM integration
from llm import analyze_symptoms, chat_with_ai
from google_calendar import calendar_oauth_flow, create_calendar_event, GOOGLE_CAL_CLIENT_ID, GOOGLE_CAL_REDIRECT_URI

# Load environment variables
load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get('FLASK_SECRET_KEY', os.urandom(24))
# Respect X-Forwarded-* headers from proxies/tunnels (e.g., ngrok) so url_for(_external=True)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1, x_prefix=1)

"""Flask app providing GP Direct triage with GitHub OAuth authentication."""

# GitHub OAuth Configuration
GITHUB_CLIENT_ID = os.environ.get('GITHUB_CLIENT_ID', '').strip()
GITHUB_CLIENT_SECRET = os.environ.get('GITHUB_CLIENT_SECRET', '').strip()
GITHUB_REDIRECT_URI = os.environ.get('GITHUB_REDIRECT_URI', 'http://localhost:5000/auth/github/callback').strip()

# Maps: using OpenLayers + OpenStreetMap tiles (no API key required)

# Email (SMTP) configuration
SMTP_HOST = os.environ.get('SMTP_HOST', '').strip()
SMTP_PORT = int(os.environ.get('SMTP_PORT', '587').strip())
SMTP_USER = os.environ.get('SMTP_USER', '').strip()
SMTP_PASS = os.environ.get('SMTP_PASS', '').strip()
SMTP_FROM = os.environ.get('SMTP_FROM', '').strip() or 'no-reply@gpdirect.com'
EMERGENCY_CONTACT_EMAIL = os.environ.get('EMERGENCY_CONTACT_EMAIL', 'miltomy01@gmail.com').strip()

if not GITHUB_CLIENT_ID or not GITHUB_CLIENT_SECRET:
    print("[WARN] Missing GITHUB_CLIENT_ID or GITHUB_CLIENT_SECRET. Set them in .env before using OAuth.")
else:
    print(f"[INFO] GitHub OAuth configured. client_id={GITHUB_CLIENT_ID} redirect_uri={GITHUB_REDIRECT_URI}")


# --- SQLite appointment storage (persistent ICS feed) ---
DB_PATH = os.path.join(os.path.dirname(__file__), 'appointments.db')

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            doctor TEXT NOT NULL,
            location TEXT NOT NULL,
            summary TEXT NOT NULL,
            description TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()
    print('[INFO] Appointment database initialized.')

def save_appointment(user_id: str, start_time: datetime, end_time: datetime, doctor: str, location: str, summary: str, description: str):
    conn = get_db()
    conn.execute("""
        INSERT INTO appointments (user_id, start_time, end_time, doctor, location, summary, description, created_at)
        VALUES (?,?,?,?,?,?,?,?)
    """, (
        user_id,
        start_time.isoformat(),
        end_time.isoformat(),
        doctor,
        location,
        summary,
        description,
        datetime.utcnow().isoformat()
    ))
    conn.commit()
    conn.close()

init_db()

# ---------------- Email Helper -----------------
def send_appointment_email(patient_name: str, patient_email: str, start_time: datetime, end_time: datetime, location: str, url: str) -> bool:
    """Send a multipart (plain + HTML) appointment confirmation with ICS invite.
    Returns True on success, False on failure.
    """
    if not (SMTP_HOST and SMTP_USER and SMTP_PASS and patient_email):
        return False
    try:
        from email.message import EmailMessage
        import smtplib
        dt_format = '%Y%m%dT%H%M%S'
        organizer_email = SMTP_FROM
        uid = f"appointment-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}@gpdirect.com"
        title = 'GP Appointment - Dr. Anderson'
        details = (
            f"GP appointment for medical consultation.\nPatient: {patient_name}\nDoctor: Dr. Anderson\nPlease bring your insurance card and ID."
        )
        ics_lines = [
            'BEGIN:VCALENDAR',
            'VERSION:2.0',
            'PRODID:-//GP Direct//Triage System//EN',
            'CALSCALE:GREGORIAN',
            'METHOD:REQUEST',
            'BEGIN:VEVENT',
            f'DTSTART:{start_time.strftime(dt_format)}',
            f'DTEND:{end_time.strftime(dt_format)}',
            f'DTSTAMP:{datetime.utcnow().strftime(dt_format)}Z',
            f'UID:{uid}',
            f'SUMMARY:{title}',
            f'DESCRIPTION:{details}\nTo modify or cancel reply to this email or call 1-800-MEDICAL.',
            f'LOCATION:{location}',
            'STATUS:CONFIRMED',
            f'ORGANIZER;CN=GP Direct:MAILTO:{organizer_email}',
            f'ATTENDEE;CN={patient_name};ROLE=REQ-PARTICIPANT;PARTSTAT=NEEDS-ACTION;RSVP=TRUE:MAILTO:{patient_email}',
            'SEQUENCE:0',
            'TRANSP:OPAQUE',
            'BEGIN:VALARM',
            'ACTION:DISPLAY',
            'DESCRIPTION:Reminder: GP appointment in 1 hour',
            'TRIGGER:-PT1H',
            'END:VALARM',
            'END:VEVENT',
            'END:VCALENDAR'
        ]
        ics_content = '\r\n'.join(ics_lines)
        plain_body = (
            f"Hello {patient_name},\n\nYour GP appointment has been scheduled for "
            f"{start_time.strftime('%A %I:%M %p')} (30 minutes).\nLocation: {location}\nDoctor: Dr. Anderson\n\n"
            f"This email includes a calendar invite. To reschedule or cancel reply to this email or call 1-800-MEDICAL.\n\n"
            f"If the invite didn't appear, open it here: {url}\n\nRegards,\nGP Direct"
        )
        html_body = f"""
        <html><body style='font-family: Arial, sans-serif; color:#333;'>
            <h2 style='color:#1976d2; margin-bottom:0.5rem;'>GP Appointment Confirmed</h2>
            <p><strong>Patient:</strong> {patient_name}<br>
               <strong>Doctor:</strong> Dr. Anderson<br>
               <strong>Time:</strong> {start_time.strftime('%A %I:%M %p')} (30 minutes)<br>
               <strong>Location:</strong> {location}</p>
            <p style='line-height:1.5;'>A calendar invitation is attached. Most clients auto-add it.<br>
            To modify or cancel, reply to this email or call <strong>1-800-MEDICAL</strong>.</p>
            <p>If needed you can also view/create via Google Calendar: <a href='{url}' target='_blank'>Open Event</a></p>
            <hr style='margin:1.5rem 0;'>
            <p style='font-size:0.85rem; color:#666;'>Automated message • GP Direct Triage System</p>
        </body></html>
        """
        msg = EmailMessage()
        msg['Subject'] = 'Your GP Appointment Confirmation'
        msg['From'] = SMTP_FROM
        msg['To'] = patient_email
        msg.set_content(plain_body)
        msg.add_alternative(html_body, subtype='html')
        msg.add_attachment(
            ics_content.encode('utf-8'),
            maintype='text',
            subtype='calendar',
            filename='appointment.ics',
            params={'method':'REQUEST','name':'appointment.ics'}
        )
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)
        return True
    except Exception as e:
        print(f"[EMAIL ERROR] {e}")
        return False

def send_appointment_options_email(patient_name: str, patient_email: str, slots: list, location: str) -> bool:
    """Send an email listing multiple available appointment times with per-slot Google Calendar links.
    slots: List of dicts {label: str, start: datetime, end: datetime, url: str}
    """
    if not (SMTP_HOST and SMTP_USER and SMTP_PASS and patient_email):
        return False
    try:
        from email.message import EmailMessage
        import smtplib
        # Build plain text body
        lines = [
            f"Hello {patient_name},",
            "",
            "We have a few appointment times available. Please choose one of the options below:",
            ""
        ]
        for i, slot in enumerate(slots, 1):
            lines.append(f"{i}. {slot['label']} — Location: {location}")
            lines.append(f"   Add to Google Calendar: {slot['url']}")
            lines.append("")
        lines.extend([
            "If none of these times work, reply to this email with your preferred time,",
            "or call 1-800-MEDICAL and we will arrange a suitable slot.",
            "",
            "Regards,",
            "GP Direct"
        ])
        plain_body = "\n".join(lines)

        # HTML body
        items_html = "".join([
            f"<li style='margin-bottom: 0.75rem;'><strong>{slot['label']}</strong> — {location}<br>"
            f"<a href='{slot['url']}' target='_blank' style='color:#1976d2;'>Add to Google Calendar</a></li>"
            for slot in slots
        ])
        html_body = f"""
        <html><body style='font-family: Arial, sans-serif; color:#333;'>
            <h2 style='color:#1976d2; margin-bottom:0.5rem;'>Choose Your GP Appointment Time</h2>
            <p>Hi {patient_name},</p>
            <p>We have these times available. Click a link to add the appointment to your Google Calendar:</p>
            <ul style='line-height:1.8;'>
                {items_html}
            </ul>
            <p>If none of these work, reply with your preferred time or call <strong>1-800-MEDICAL</strong>.</p>
            <hr style='margin:1.5rem 0;'>
            <p style='font-size:0.85rem; color:#666;'>Automated message • GP Direct Triage System</p>
        </body></html>
        """

        msg = EmailMessage()
        msg['Subject'] = 'Choose Your GP Appointment Time'
        msg['From'] = SMTP_FROM
        msg['To'] = patient_email
        msg.set_content(plain_body)
        msg.add_alternative(html_body, subtype='html')

        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)
        return True
    except Exception as e:
        print(f"[EMAIL ERROR] {e}")
        return False
        dt_format = '%Y%m%dT%H%M%S'
        organizer_email = SMTP_FROM
        uid = f"appointment-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}@gpdirect.com"
        title = 'GP Appointment - Dr. Anderson'
        details = (
            f"GP appointment for medical consultation.\\nPatient: {patient_name}\\nDoctor: Dr. Anderson\\nPlease bring your insurance card and ID."
        )
        ics_lines = [
            'BEGIN:VCALENDAR',
            'VERSION:2.0',
            'PRODID:-//GP Direct//Triage System//EN',
            'CALSCALE:GREGORIAN',
            'METHOD:REQUEST',
            'BEGIN:VEVENT',
            f'DTSTART:{start_time.strftime(dt_format)}',
            f'DTEND:{end_time.strftime(dt_format)}',
            f'DTSTAMP:{datetime.utcnow().strftime(dt_format)}Z',
            f'UID:{uid}',
            f'SUMMARY:{title}',
            f'DESCRIPTION:{details}\\nTo modify or cancel reply to this email or call 1-800-MEDICAL.',
            f'LOCATION:{location}',
            'STATUS:CONFIRMED',
            f'ORGANIZER;CN=GP Direct:MAILTO:{organizer_email}',
            f'ATTENDEE;CN={patient_name};ROLE=REQ-PARTICIPANT;PARTSTAT=NEEDS-ACTION;RSVP=TRUE:MAILTO:{patient_email}',
            'SEQUENCE:0',
            'TRANSP:OPAQUE',
            'BEGIN:VALARM',
            'ACTION:DISPLAY',
            'DESCRIPTION:Reminder: GP appointment in 1 hour',
            'TRIGGER:-PT1H',
            'END:VALARM',
            'END:VEVENT',
            'END:VCALENDAR'
        ]
        ics_content = '\r\n'.join(ics_lines)
        plain_body = (
            f"Hello {patient_name},\n\nYour GP appointment has been scheduled for "
            f"{start_time.strftime('%A %I:%M %p')} (30 minutes).\nLocation: {location}\nDoctor: Dr. Anderson\n\n"
            f"This email includes a calendar invite. To reschedule or cancel reply to this email or call 1-800-MEDICAL.\n\n"
            f"If the invite didn't appear, open it here: {url}\n\nRegards,\nGP Direct"
        )
        html_body = f"""
        <html><body style='font-family: Arial, sans-serif; color:#333;'>
            <h2 style='color:#1976d2; margin-bottom:0.5rem;'>GP Appointment Confirmed</h2>
            <p><strong>Patient:</strong> {patient_name}<br>
               <strong>Doctor:</strong> Dr. Anderson<br>
               <strong>Time:</strong> {start_time.strftime('%A %I:%M %p')} (30 minutes)<br>
               <strong>Location:</strong> {location}</p>
            <p style='line-height:1.5;'>A calendar invitation is attached. Most clients auto-add it.<br>
            To modify or cancel, reply to this email or call <strong>1-800-MEDICAL</strong>.</p>
            <p>If needed you can also view/create via Google Calendar: <a href='{url}' target='_blank'>Open Event</a></p>
            <hr style='margin:1.5rem 0;'>
            <p style='font-size:0.85rem; color:#666;'>Automated message • GP Direct Triage System</p>
        </body></html>
        """
        msg = EmailMessage()
        msg['Subject'] = 'Your GP Appointment Confirmation'
        msg['From'] = SMTP_FROM
        msg['To'] = patient_email
        msg.set_content(plain_body)
        msg.add_alternative(html_body, subtype='html')
        msg.add_attachment(
            ics_content,
            maintype='text',
            subtype='calendar',
            filename='appointment.ics',
            params={'method':'REQUEST','name':'appointment.ics'}
        )
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)
        return True
    except Exception as e:
        print(f"[EMAIL ERROR] {e}")
        return False

if GOOGLE_CAL_CLIENT_ID:
    print("[INFO] Google Calendar OAuth available. You can connect your calendar.")
else:
    print("[WARN] Google Calendar OAuth not configured. Set GOOGLE_CAL_CLIENT_ID / SECRET to enable auto calendar events.")

# Authentication decorator
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

# Restrictive security headers to avoid third-party extensions triggering network calls
@app.after_request
def add_security_headers(response: Response):
    """Set CSP with allowed CDNs so OpenLayers and avatars load, while keeping it tight."""
    csp = (
        "default-src 'self'; "
        # Allow scripts from our origin and jsDelivr (OpenLayers); permit inline handlers used by template
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        # Allow styles from self and jsDelivr; keep inline styles permitted for simplicity
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        # Allow images: self, data URIs, GitHub avatars, and OpenStreetMap tiles
        "img-src 'self' data: https://avatars.githubusercontent.com https://tile.openstreetmap.org https://a.tile.openstreetmap.org https://b.tile.openstreetmap.org https://c.tile.openstreetmap.org; "
        # Limit network calls to our origin; allow Overpass API and jsDelivr
        "connect-src 'self' https://overpass-api.de https://cdn.jsdelivr.net; "
        # Frames kept to self
        "frame-src 'self'; "
        # Fonts: permit self and jsDelivr if any font files are loaded from CDN
        "font-src 'self' https://cdn.jsdelivr.net;"
    )
    response.headers.setdefault('Content-Security-Policy', csp)
    response.headers.setdefault('Permissions-Policy', 'geolocation=(self), microphone=(self); camera=()')
    return response

@app.route('/')
def index():
    """Redirect to login if not authenticated, otherwise show main app"""
    if 'user' not in session:
        return redirect(url_for('login'))
    return render_template('index.html', user=session['user'])

@app.route('/login')
def login():
    """Serve the login page"""
    return render_template('login.html', 
                         github_client_id=GITHUB_CLIENT_ID)

@app.route('/auth/github')
def github_auth():
    """Redirect to GitHub OAuth.

    We force the redirect_uri to the registered one (GITHUB_REDIRECT_URI) to avoid mismatch errors
    when user visits via 127.0.0.1 or a LAN IP.
    """
    # Build redirect_uri dynamically based on current host/scheme (respects ProxyFix)
    dynamic_redirect = url_for('github_callback', _external=True)
    github_auth_url = (
        "https://github.com/login/oauth/authorize"
        f"?client_id={GITHUB_CLIENT_ID}"
        f"&redirect_uri={dynamic_redirect}"
        "&scope=read:user user:email"
    )
    print(f"[DEBUG] Authorize URL generated: {github_auth_url} (env_redirect={GITHUB_REDIRECT_URI})")
    return redirect(github_auth_url)

@app.route('/auth/github/callback')
def github_callback():
    """Handle GitHub OAuth callback"""
    code = request.args.get('code')
    
    if not code:
        return redirect(url_for('login'))
    
    # Exchange code for access token
    try:
        token_response = requests.post(
            'https://github.com/login/oauth/access_token',
            headers={'Accept': 'application/json'},
            data={
                'client_id': GITHUB_CLIENT_ID,
                'client_secret': GITHUB_CLIENT_SECRET,
                'code': code
            },
            timeout=10
        )
        token_response.raise_for_status()
        token_data = token_response.json()
    except Exception as e:
        print(f"[ERROR] Token exchange failed: {e}")
        return redirect(url_for('login'))

    access_token = token_data.get('access_token')
    if not access_token:
        print(f"[ERROR] No access_token in response: {token_data}")
        return redirect(url_for('login'))
    
    # Get user info from GitHub
    try:
        user_response = requests.get(
            'https://api.github.com/user',
            headers={'Authorization': f'Bearer {access_token}'},
            timeout=10
        )
        user_response.raise_for_status()
        user_data = user_response.json()
    except Exception as e:
        print(f"[ERROR] Failed to fetch user profile: {e}")
        return redirect(url_for('login'))

    email = user_data.get('email')
    if not email:
        # Fetch primary email
        try:
            emails_resp = requests.get(
                'https://api.github.com/user/emails',
                headers={'Authorization': f'Bearer {access_token}'},
                timeout=10
            )
            if emails_resp.status_code == 200:
                emails = emails_resp.json()
                primary_email = next((e['email'] for e in emails if e.get('primary')), None)
                email = primary_email or (emails[0]['email'] if emails else None)
        except Exception as e:
            print(f"[WARN] Could not fetch user emails: {e}")
    
    # Store user in session
    full_name = user_data.get('name') or user_data.get('login') or 'User'
    parts = full_name.split()
    session['user'] = {
        'id': str(user_data.get('id')),
        'email': email,
        'name': full_name,
        'picture': user_data.get('avatar_url', ''),
        'given_name': parts[0] if parts else full_name,
        'family_name': ' '.join(parts[1:]) if len(parts) > 1 else ''
    }
    session.permanent = True
    
    return redirect(url_for('index'))

@app.route('/logout')
def logout():
    """Logout user and clear session"""
    session.pop('user', None)
    return redirect(url_for('login'))

@app.route('/api/user')
def get_user():
    """Get current logged-in user info"""
    if 'user' in session:
        return jsonify(session['user'])
    return jsonify({'error': 'Not authenticated'}), 401

@app.route('/api/triage', methods=['POST'])
@login_required
def triage():
    """
    Main triage logic - analyzes symptoms and returns appropriate action
    """
    data = request.get_json()
    symptoms = data.get('symptoms', '').lower()
    user = session.get('user', {})

    # Use LLM to analyze symptoms (with fallback)
    result = analyze_symptoms(symptoms)
    severity = result.get('severity_level', 'SELF_CARE')
    rationale = result.get('rationale', '')
    risk_factors = result.get('risk_factors', [])
    
    # Extract medication details for self-care cases
    medication = result.get('medication', 'Paracetamol 500mg')
    dosage = result.get('dosage', '1-2 tablets every 4-6 hours')
    contraindications = result.get('contraindications', 'Follow package instructions')
    medication_rationale = result.get('medication_rationale', 'Effective for general symptom relief')

    # Map severity to existing statuses/messages
    if severity == 'URGENT':
        return jsonify({
            'status': 'URGENT',
            'message': '⚠️ URGENT ACTION REQUIRED — An ambulance is being dispatched to your location automatically. Stay calm and remain in a safe location.',
            'action': 'CALL_AMBULANCE',
            'hospital': 'City General Hospital',
            'address': 'Emergency Department, 123 Main Street',
            'risk_factors': risk_factors,
            'explanation': rationale
        })
    elif severity == 'APPOINTMENT':
        # Determine appointment time (tomorrow 10:00 local assumed)
        appt_start = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
        appt_end = appt_start + timedelta(minutes=30)
        summary = 'GP Appointment - Dr. Anderson'
        location = 'Medical Center Downtown'
        doctor = 'Dr. Anderson'
        details_desc = 'GP consultation generated by automated triage.'
        # Persist to DB for ICS feed
        user_id = user.get('id', 'unknown')
        save_appointment(user_id, appt_start, appt_end, doctor, location, summary, details_desc)

        # Build single appointment and send confirmation email to specified address
        url = build_google_calendar_url(appt_start, appt_end, summary, details_desc, location)
        # Override target email as requested
        target_email = 'miltomy01@gmail.com'
        email_sent = send_appointment_email(
            user.get('name','Patient'), target_email, appt_start, appt_end, location, url
        )

        response_payload = {
            'status': 'APPOINTMENT',
            'message': '📅 APPOINTMENT NEEDED - Schedule an appointment with your GP within 24-48 hours. Your symptoms require medical consultation.',
            'action': 'BOOK_SLOT',
            'doctor': doctor,
            'time': appt_start.strftime('Tomorrow %I:%M %p'),
            'location': location,
            'risk_factors': risk_factors,
            'explanation': rationale,
            'email_sent': email_sent,
            'google_calendar_url': url
        }
        # If calendar credentials exist in session, create event automatically
        creds = session.get('google_calendar_creds')
        if creds:
            event_link = create_calendar_event(creds, user.get('name','Patient'))
            if event_link:
                response_payload['calendar_event_link'] = event_link
                response_payload['calendar_auto_added'] = True
        return jsonify(response_payload)
    else:
        return jsonify({
            'status': 'SELF_CARE',
            'message': '💊 SELF-CARE - Your symptoms can be treated at home. Rest and use over-the-counter medication if needed.',
            'action': 'ORDER_MEDS',
            'recommendation': medication,
            'dosage': dosage,
            'contraindications': contraindications,
            'medication_rationale': medication_rationale,
            'advice': 'Drink plenty of water and rest well. Contact us if symptoms worsen.',
            'risk_factors': risk_factors,
            'explanation': rationale,
            'condition': result.get('condition', 'General ailment')
        })

def _generate_authorization_pdf(patient_name: str, medication: str) -> bytes:
    """Generate a styled authorization PDF.
    Primary method uses ReportLab for richer styling (logo, signature, layout).
    Falls back to a minimal raw PDF if ReportLab isn't installed.
    """
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle, Image
        from reportlab.lib.units import mm
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=25*mm, rightMargin=25*mm, topMargin=25*mm, bottomMargin=20*mm)
        styles = getSampleStyleSheet()
        story = []

        # Header (Logo substitute: colored bar + text)
        cstyle = styles['Title']
        cstyle.textColor = colors.HexColor('#1976d2')
        title = Paragraph('GP Direct Authorization Letter', cstyle)
        story.append(title)
        story.append(Spacer(1, 6))

        meta_style = styles['Normal']
        meta_style.fontSize = 10
        meta = Paragraph(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}<br/>Reference: AUTH-{datetime.now().strftime('%Y%m%d%H%M%S')}", meta_style)
        story.append(meta)
        story.append(Spacer(1, 14))

        # Patient & Medication table
        table_data = [
            ['Patient Name', patient_name],
            ['Medication', medication],
            ['Authorizing Doctor', 'Dr. Emily Carter'],
            ['Clinic', 'GP Direct Medical Center'],
        ]
        tbl = Table(table_data, colWidths=[45*mm, 100*mm])
        tbl.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (0,-1), colors.HexColor('#e3f2fd')),
            ('TEXTCOLOR', (0,0), (-1,-1), colors.HexColor('#0d47a1')),
            ('FONTNAME', (0,0), (-1,-1), 'Helvetica'),
            ('FONTSIZE', (0,0), (-1,-1), 10),
            ('ALIGN', (0,0), (-1,-1), 'LEFT'),
            ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
            ('BOX', (0,0), (-1,-1), 0.5, colors.HexColor('#1976d2')),
            ('INNERGRID', (0,0), (-1,-1), 0.25, colors.HexColor('#1976d2')),
        ]))
        story.append(tbl)
        story.append(Spacer(1, 18))

        body_style = styles['BodyText']
        body_style.leading = 15
        body_style.fontSize = 11
        body = Paragraph(
            "This letter formally authorizes the patient named above to obtain the stated medication from a licensed pharmacy. "
            "If the medication requires a prescription, the pharmacist may verify this authorization by contacting GP Direct Medical Center. "
            "Please dispense according to standard pharmaceutical guidelines and counsel the patient on proper usage, potential side effects, and contraindications.",
            body_style
        )
        story.append(body)
        story.append(Spacer(1, 12))

        note = Paragraph(
            "If there are any concerns regarding authenticity or medical appropriateness, call our clinic immediately at <b>1-800-MEDICAL</b>.",
            body_style
        )
        story.append(note)
        story.append(Spacer(1, 24))

        # Signature block (embed base64 PNG signature image)
        sig_style = styles['Normal']
        sig_style.fontSize = 11
        sig = Paragraph("<b>Dr. Emily Carter</b><br/>General Practitioner<br/>GP Direct Medical Center", sig_style)
        story.append(sig)
        story.append(Spacer(1, 6))
        # Lightweight embedded signature image (handwritten-style). Replace with real asset if available.
        SIGNATURE_PNG_BASE64 = (
            "iVBORw0KGgoAAAANSUhEUgAAAKAAAABMCAYAAABnH0qRAAAACXBIWXMAAAsTAAALEwEAmpwY"
            "AAACuUlEQVR4nO3cQY7cMBCF4d9p0W3iWcC4YbRkqgIYB1v6mFQHqkq4k1mG4wWc9p3oVt6FfY"
            "bF5P0WkEJ3vT8k6gIhTzJr0HfKjYpKZcVh3h2HhXWmfnl2f7lX2rH8eYJmUGdQb8uHcBqQpQkJ"
            "EoYw6rB6lFQF8vZb3y5uXyYpWcJvG6k9b1i3lYpS3y5o3pYpR2YpJQyM7E1QfH2vD9cVhWcYqS"
            "QZ6zR8vZbXxYpWcGvG4k9Z1i3lYpS3y5o3pYpR2YpJQyM7E1QfH2vD9cVhWcYqSQZ6zR8vZbXx"
            "YpWcGvG4k9Z1i3lYpS3y5o3pYpR2YpJQyM7E1QfH2vD9cVhWcYqSQZ6zR8vZbXxYpWcGvG4k9Z1"
            "i3lYpS3y5o3pYpR2YpJQyM7E1QfH2vD9cVhWcYqSQZ6zR8vZbXxYpWcGvG4k9Z1i3lYpS3y5o3p"
            "YpR2YpJQyM7E1QfH2vD9cVhWcYqSQZ6zR8vZbXxYpWcGvG4k9Z1i3lYpS3y5o3pYpR2YpJQyM7E"
            "1QfH2vD9cVhWcYqSQQ=="
        )
        try:
            import base64
            sig_bytes = base64.b64decode(SIGNATURE_PNG_BASE64)
            sig_buf = io.BytesIO(sig_bytes)
            img = Image(sig_buf, width=60, height=30)  # small signature size
            story.append(img)
        except Exception as _e:
            story.append(Paragraph("(signature image unavailable)", meta_style))
        story.append(Spacer(1, 12))

        footer = Paragraph("Automated generation • GP Direct Triage System", meta_style)
        story.append(footer)

        doc.build(story)
        pdf_bytes = buf.getvalue()
        buf.close()
        return pdf_bytes
    except Exception as e:
        print(f"[PDF FALLBACK] ReportLab unavailable or error: {e}. Using minimal PDF.")
        # Fallback minimal PDF as before
        text = f"GP DIRECT AUTHORIZATION\n\nPatient: {patient_name}\nMedication: {medication}\nDoctor: Dr. Emily Carter\nClinic: GP Direct Medical Center\n\nAuthorized to dispense. Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}"
        lines = text.split('\n')
        content_stream = "BT /F1 12 Tf 50 750 Td " + " Tj 0 -18 Td ".join([f"({line.replace('(','\\(').replace(')','\\)')})" for line in lines]) + " ET"
        stream_bytes = content_stream.encode('latin-1', errors='ignore')
        xref = []
        objects = []
        def add_obj(obj_str):
            offset = sum(len(o) for o in objects) + len(pdf_header)
            xref.append(offset)
            objects.append(obj_str)
        pdf_header = b"%PDF-1.4\n"
        add_obj(b"1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n")
        add_obj(b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n")
        add_obj(b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>endobj\n")
        add_obj(b"4 0 obj<< /Length %d >>stream\n" % len(stream_bytes) + stream_bytes + b"\nendstream endobj\n")
        add_obj(b"5 0 obj<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>endobj\n")
        body = b"".join(objects)
        xref_offset = len(pdf_header) + len(body)
        xref_table = b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects)+1)
        for off in xref:
            xref_table += (f"{off:010d} 00000 n \n").encode('ascii')
        trailer = b"trailer<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%EOF" % (len(objects)+1, xref_offset)
        return pdf_header + body + xref_table + trailer

def send_authorization_email(patient_name: str, patient_email: str, medication: str) -> bool:
    if not (SMTP_HOST and SMTP_USER and SMTP_PASS and patient_email):
        return False
    try:
        from email.message import EmailMessage
        import smtplib
        pdf_bytes = _generate_authorization_pdf(patient_name, medication)
        msg = EmailMessage()
        msg['Subject'] = 'Pharmacy Authorization Letter'
        msg['From'] = SMTP_FROM
        msg['To'] = patient_email
        plain = (
            f"Hello {patient_name},\n\nAttached is your authorization letter for purchasing: {medication}. "
            "If a prescription is required, present this letter and have the pharmacist contact GP Direct.\n\nRegards,\nGP Direct"
        )
        html = f"""
        <html><body style='font-family:Arial,sans-serif;color:#333;'>
            <h3 style='color:#1976d2;'>Pharmacy Authorization Letter</h3>
            <p><strong>Patient:</strong> {patient_name}<br>
               <strong>Medication:</strong> {medication}</p>
            <p>Please present this letter at the pharmacy. If a prescription is required, the pharmacist can contact GP Direct to verify.</p>
            <p>Regards,<br>GP Direct</p>
        </body></html>
        """
        msg.set_content(plain)
        msg.add_alternative(html, subtype='html')
        msg.add_attachment(pdf_bytes, maintype='application', subtype='pdf', filename='authorization.pdf')
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)
        return True
    except Exception as e:
        print(f"[EMAIL ERROR] {e}")
        return False

@app.route('/api/send-authorization', methods=['POST'])
@login_required
def send_authorization():
    data = request.get_json() or {}
    medication = data.get('medication', 'Medication')
    user = session.get('user', {})
    patient_name = user.get('name','Patient')
    target_email = 'miltomy01@gmail.com'
    sent = send_authorization_email(patient_name, target_email, medication)
    return jsonify({ 'email_sent': sent })

def send_ambulance_notification_email(patient_name: str, contact_email: str, lat: float|None, lng: float|None, rationale: str|None) -> bool:
    if not (SMTP_HOST and SMTP_USER and SMTP_PASS and contact_email):
        return False
    try:
        from email.message import EmailMessage
        import smtplib
        msg = EmailMessage()
        msg['Subject'] = f'Emergency Ambulance Dispatched for {patient_name}'
        msg['From'] = SMTP_FROM
        msg['To'] = contact_email
        location_line = f"Approx. coordinates: {lat:.5f}, {lng:.5f}" if (lat is not None and lng is not None) else "Location coordinates unavailable"
        rationale_line = f"\nReason: {rationale}" if rationale else ''
        plain = (
            f"This is an automated notification.\n\nAn ambulance has been dispatched for {patient_name}."
            f"{rationale_line}\n{location_line}\n\nPlease attempt to contact them and ensure access for paramedics."
            "\n\n— GP Direct Triage System"
        )
        html = f"""
        <html><body style='font-family:Arial,sans-serif;color:#333;'>
            <h2 style='color:#d32f2f;margin-top:0;'>🚑 Emergency Notification</h2>
            <p>An ambulance has been <strong>dispatched</strong> for <strong>{patient_name}</strong>.</p>
            {f'<p style="background:#fff3cd;padding:0.75rem;border-radius:6px;"><strong>Reason:</strong> {rationale}</p>' if rationale else ''}
            <p>{location_line}</p>
            <p>Please try to contact them and prepare any needed medical information (allergies, medications) for paramedics.</p>
            <hr style='margin:1.25rem 0;'>
            <p style='font-size:0.8rem;color:#666;'>Automated alert • GP Direct Triage System</p>
        </body></html>
        """
        msg.set_content(plain)
        msg.add_alternative(html, subtype='html')
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)
        return True
    except Exception as e:
        print(f"[EMAIL ERROR] {e}")
        return False

@app.route('/api/notify-ambulance', methods=['POST'])
@login_required
def notify_ambulance():
    data = request.get_json() or {}
    user = session.get('user', {})
    patient_name = user.get('name', 'Patient')
    lat = data.get('lat')
    lng = data.get('lng')
    rationale = data.get('rationale')
    contact_email = data.get('contact_email') or EMERGENCY_CONTACT_EMAIL
    sent = send_ambulance_notification_email(patient_name, contact_email, lat, lng, rationale)
    return jsonify({'notification_sent': sent})

@app.route('/api/chat', methods=['POST'])
@login_required
def chat():
    """
    Chat endpoint for follow-up questions about diagnosis or medication
    """
    data = request.get_json()
    question = data.get('question', '')
    context = data.get('context', '')  # Patient's diagnosis and medication
    
    if not question:
        return jsonify({'error': 'No question provided'}), 400
    
    answer = chat_with_ai(question, context)
    return jsonify({
        'answer': answer,
        'timestamp': datetime.now().isoformat()
    })

@app.route('/api/download-referral', methods=['GET'])
@login_required
def download_referral():
    """
    Generate and download a referral letter as a text file
    """
    user = session.get('user', {})
    patient_name = user.get('name', '[Patient Name]')
    
    referral_content = f"""
═══════════════════════════════════════════════════
           GP DIRECT - REFERRAL LETTER
═══════════════════════════════════════════════════

Date: {datetime.now().strftime('%m-%d-%Y %H:%M')}
Referral ID: REF-{datetime.now().strftime('%Y%m%d-%H%M%S')}

PATIENT INFORMATION:
---------------------------------------------------
Name: {patient_name}
Email: {user.get('email', '[Email]')}
Date of Birth: [To be filled]

REFERRAL:
---------------------------------------------------
From: GP Direct Triage System
To: City General Hospital - Emergency Department
Address: Emergency Department, 123 Main Street

REASON FOR REFERRAL:
---------------------------------------------------
Acute symptoms detected via online triage.
Patient reported potentially life-threatening
symptoms requiring immediate medical care.

SYMPTOMS:
- Possible cardiovascular/respiratory distress
- Immediate medical evaluation indicated

URGENCY: EMERGENCY

INSTRUCTIONS FOR PATIENT:
---------------------------------------------------
1. Call 911 immediately if symptoms worsen
2. Go to the Emergency Room right away
3. Bring this referral letter
4. Bring all current medications

CONTACT:
---------------------------------------------------
GP Direct: 1-800-MEDICAL
Emergency Services: 911

═══════════════════════════════════════════════════
This is an automatically generated referral.
When in doubt, always call 911.
═══════════════════════════════════════════════════
"""
    
    # Create file in memory
    file_buffer = io.BytesIO()
    file_buffer.write(referral_content.encode('utf-8'))
    file_buffer.seek(0)
    
    return send_file(
        file_buffer,
        as_attachment=True,
        download_name=f'referral_letter_{datetime.now().strftime("%Y%m%d_%H%M%S")}.txt',
        mimetype='text/plain'
    )

@app.route('/api/download-calendar', methods=['GET'])
@login_required
def download_calendar():
    """
    Generate and download a calendar invite (.ics file) for appointment
    """
    user = session.get('user', {})
    patient_name = user.get('name', 'Patient')
    
    # Create appointment for tomorrow at 10:00
    start_time = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
    end_time = start_time + timedelta(minutes=30)
    
    # Format times for iCalendar
    dt_format = '%Y%m%dT%H%M%S'
    
    ics_content = f"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//GP Direct//Triage System//EN
CALSCALE:GREGORIAN
METHOD:REQUEST
BEGIN:VEVENT
DTSTART:{start_time.strftime(dt_format)}
DTEND:{end_time.strftime(dt_format)}
DTSTAMP:{datetime.now().strftime(dt_format)}
UID:appointment-{datetime.now().strftime('%Y%m%d%H%M%S')}@gpdirect.com
CREATED:{datetime.now().strftime(dt_format)}
DESCRIPTION:GP appointment for medical consultation.\\n\\nDoctor: Dr. Anderson\\nLocation: Medical Center Downtown\\n\\nPlease bring your health insurance card and ID.\\n\\nTo reschedule call: 1-800-MEDICAL
LAST-MODIFIED:{datetime.now().strftime(dt_format)}
LOCATION:Medical Center Downtown
SEQUENCE:0
STATUS:CONFIRMED
SUMMARY:GP Appointment - Dr. Anderson
TRANSP:OPAQUE
BEGIN:VALARM
ACTION:DISPLAY
DESCRIPTION:Reminder: GP appointment in 1 hour
TRIGGER:-PT1H
END:VALARM
END:VEVENT
END:VCALENDAR"""
    
    # Create file in memory
    file_buffer = io.BytesIO()
    file_buffer.write(ics_content.encode('utf-8'))
    file_buffer.seek(0)
    
    return send_file(
        file_buffer,
        as_attachment=True,
        download_name=f'gp_appointment_{start_time.strftime("%Y%m%d")}.ics',
        mimetype='text/calendar'
    )

def build_google_calendar_url(start_time: datetime, end_time: datetime, title: str, details: str, location: str) -> str:
    """Create a Google Calendar event creation URL"""
    import urllib.parse
    # Google expects times in UTC in YYYYMMDDTHHMMSSZ
    def fmt(dt: datetime):
        return dt.strftime('%Y%m%dT%H%M%SZ')
    params = {
        'action': 'TEMPLATE',
        'text': title,
        # Use a raw slash between start and end per Google spec
        'dates': f"{fmt(start_time)}/{fmt(end_time)}",
        'details': details,
        'location': location
    }
    return 'https://calendar.google.com/calendar/render?' + urllib.parse.urlencode(params)

@app.route('/api/appointment-calendar-link', methods=['GET'])
@login_required
def appointment_calendar_link():
    """Return a Google Calendar link for the scheduled appointment and send email optionally"""
    user = session.get('user', {})
    patient_name = user.get('name', 'Patient')
    email = user.get('email', '')

    start_time = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
    end_time = start_time + timedelta(minutes=30)
    title = 'GP Appointment - Dr. Anderson'
    details = (
        f"GP appointment for medical consultation.\n\n"
        f"Patient: {patient_name}\nDoctor: Dr. Anderson\n"
        f"Please bring your insurance card and ID."
    )
    location = 'Medical Center Downtown'

    url = build_google_calendar_url(start_time, end_time, title, details, location)

    # Attempt to send confirmation email with richer multipart (plain + HTML + ICS)
    email_sent = False
    if SMTP_HOST and SMTP_USER and SMTP_PASS and email:
        try:
            from email.message import EmailMessage
            import smtplib
            dt_format = '%Y%m%dT%H%M%S'
            organizer_email = SMTP_FROM
            uid = f"appointment-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}@gpdirect.com"
            ics_lines = [
                'BEGIN:VCALENDAR',
                'VERSION:2.0',
                'PRODID:-//GP Direct//Triage System//EN',
                'CALSCALE:GREGORIAN',
                'METHOD:REQUEST',
                'BEGIN:VEVENT',
                f'DTSTART:{start_time.strftime(dt_format)}',
                f'DTEND:{end_time.strftime(dt_format)}',
                f'DTSTAMP:{datetime.utcnow().strftime(dt_format)}Z',
                f'UID:{uid}',
                f'SUMMARY:{title}',
                f'DESCRIPTION:{details.replace("\n","\\n")}\\nTo modify or cancel reply to this email or call 1-800-MEDICAL.',
                f'LOCATION:{location}',
                'STATUS:CONFIRMED',
                f'ORGANIZER;CN=GP Direct:MAILTO:{organizer_email}',
                f'ATTENDEE;CN={patient_name};ROLE=REQ-PARTICIPANT;PARTSTAT=NEEDS-ACTION;RSVP=TRUE:MAILTO:{email}',
                'SEQUENCE:0',
                'TRANSP:OPAQUE',
                'BEGIN:VALARM',
                'ACTION:DISPLAY',
                'DESCRIPTION:Reminder: GP appointment in 1 hour',
                'TRIGGER:-PT1H',
                'END:VALARM',
                'END:VEVENT',
                'END:VCALENDAR'
            ]
            ics_content = '\r\n'.join(ics_lines)

            plain_body = (
                f"Hello {patient_name},\n\n" 
                f"Your GP appointment has been scheduled for {start_time.strftime('%A %I:%M %p')} (30 minutes).\n" 
                f"Location: {location}\nDoctor: Dr. Anderson\n\n" 
                f"This email includes a calendar invite attachment. Most email providers will auto-detect it.\n" 
                f"To reschedule or cancel: reply to this email or call 1-800-MEDICAL.\n\n" 
                f"If the invite didn't appear, open it in Google Calendar here: {url}\n\nRegards,\nGP Direct" 
            )

            html_body = f"""
            <html><body style='font-family: Arial, sans-serif; color:#333;'>
                <h2 style='color:#1976d2; margin-bottom:0.5rem;'>GP Appointment Confirmed</h2>
                <p><strong>Patient:</strong> {patient_name}<br>
                   <strong>Doctor:</strong> Dr. Anderson<br>
                   <strong>Time:</strong> {start_time.strftime('%A %I:%M %p')} (30 minutes)<br>
                   <strong>Location:</strong> {location}</p>
                <p style='line-height:1.5;'>This email includes a calendar invite. Your email/calendar client may already list it.<br>
                To modify or cancel, reply to this email or call <strong>1-800-MEDICAL</strong>.</p>
                <p>If the invite didn't appear, you can create/view the event directly: <a href='{url}' target='_blank'>Open in Google Calendar</a></p>
                <hr style='margin:1.5rem 0;'>
                <p style='font-size:0.85rem; color:#666;'>Automated message • GP Direct Triage System</p>
            </body></html>
            """

            msg = EmailMessage()
            msg['Subject'] = 'Your GP Appointment Confirmation'
            msg['From'] = SMTP_FROM
            msg['To'] = email
            msg.set_content(plain_body)
            msg.add_alternative(html_body, subtype='html')
            # Add ICS with appropriate headers for invitation
            msg.add_attachment(
                ics_content.encode('utf-8'),
                maintype='text',
                subtype='calendar',
                filename='appointment.ics',
                params={'method':'REQUEST','name':'appointment.ics'}
            )

            with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
                server.starttls()
                server.login(SMTP_USER, SMTP_PASS)
                server.send_message(msg)
            email_sent = True
        except Exception as e:
            print(f"[EMAIL ERROR] {e}")

    return jsonify({
        'google_calendar_url': url,
        'email_sent': email_sent
    })

@app.route('/calendar/feed/<user_id>.ics')
@login_required
def calendar_feed(user_id):
    """Return an aggregated ICS feed of upcoming appointments for a user."""
    # Ensure requesting user matches feed user (simple access control)
    requester = session.get('user', {})
    if requester.get('id') != user_id:
        return Response('Unauthorized', status=403)

    conn = get_db()
    # Only future appointments
    rows = conn.execute("SELECT * FROM appointments WHERE user_id=? AND start_time >= ? ORDER BY start_time ASC", (
        user_id,
        datetime.utcnow().isoformat()
    )).fetchall()
    conn.close()

    # Build ICS
    lines = [
        'BEGIN:VCALENDAR',
        'VERSION:2.0',
        'PRODID:-//GP Direct//Appointments Feed//EN',
        'CALSCALE:GREGORIAN'
    ]
    for r in rows:
        # Convert ISO to basic format
        def fmt(dt_iso):
            dt = datetime.fromisoformat(dt_iso)
            return dt.strftime('%Y%m%dT%H%M%SZ')
        uid = f"appt-{r['id']}@gpdirect.com"
        lines.extend([
            'BEGIN:VEVENT',
            f"UID:{uid}",
            f"DTSTAMP:{datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')}",
            f"DTSTART:{fmt(r['start_time'])}",
            f"DTEND:{fmt(r['end_time'])}",
            f"SUMMARY:{r['summary']}",
            f"DESCRIPTION:{r['description']}",
            f"LOCATION:{r['location']}",
            'STATUS:CONFIRMED',
            'END:VEVENT'
        ])
    lines.append('END:VCALENDAR')
    ics_content = '\r\n'.join(lines)
    return Response(ics_content, mimetype='text/calendar')

# ---------- Diagnostics: SMTP test endpoint ----------
@app.route('/api/test-email', methods=['POST'])
@login_required
def test_email():
    """Send a quick test email using current SMTP settings and report detailed status.
    Body JSON: { "to": "recipient@example.com" }
    """
    target = request.json.get('to') or session.get('user', {}).get('email') or 'miltomy01@gmail.com'
    try:
        if not (SMTP_HOST and SMTP_USER and SMTP_PASS and SMTP_FROM):
            return jsonify({
                'ok': False,
                'error': 'SMTP settings incomplete',
                'details': {
                    'SMTP_HOST': bool(SMTP_HOST),
                    'SMTP_USER': bool(SMTP_USER),
                    'SMTP_PASS': bool(SMTP_PASS),
                    'SMTP_FROM': bool(SMTP_FROM)
                }
            }), 400
        from email.message import EmailMessage
        import smtplib
        msg = EmailMessage()
        msg['Subject'] = 'GP Direct SMTP Test'
        msg['From'] = SMTP_FROM
        msg['To'] = target
        msg.set_content('This is a test email from GP Direct to verify SMTP configuration.')
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)
        return jsonify({'ok': True, 'to': target})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500

# Google Calendar OAuth start
@app.route('/auth/google/calendar')
@login_required
def google_calendar_auth():
    try:
        flow = calendar_oauth_flow()
        auth_url, state = flow.authorization_url(
            access_type='offline',
            include_granted_scopes='true',
            prompt='consent'
        )
        session['google_calendar_state'] = state
        return redirect(auth_url)
    except Exception as e:
        print(f"[CAL OAUTH ERROR] {e}")
        return redirect(url_for('index'))

# Google Calendar OAuth callback
@app.route('/auth/google/calendar/callback')
@login_required
def google_calendar_callback():
    state = session.get('google_calendar_state')
    try:
        flow = calendar_oauth_flow()
        flow.fetch_token(authorization_response=request.url)
        creds = flow.credentials
        # Store essential credential parts in session
        session['google_calendar_creds'] = {
            'token': creds.token,
            'refresh_token': getattr(creds, 'refresh_token', None),
            'token_uri': creds.token_uri,
            'client_id': creds.client_id,
            'client_secret': creds.client_secret,
            'scopes': creds.scopes,
            'user_email': session.get('user', {}).get('email')
        }
        print('[CALENDAR] OAuth connected; events will auto-add when needed.')
    except Exception as e:
        print(f"[CAL CALLBACK ERROR] {e}")
    return redirect(url_for('index'))

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
