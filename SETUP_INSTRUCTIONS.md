# GP Direct - Google OAuth Setup Instructions

## Step 1: Create Google Cloud Project

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Click "Select a project" → "New Project"
3. Name it "GP Direct" and click "Create"

## Step 2: Enable Google Sign-In API

1. In the Google Cloud Console, go to **APIs & Services** → **Library**
2. Search for "Google Identity Services"
3. Click "Enable"

## Step 3: Create OAuth 2.0 Credentials

1. Go to **APIs & Services** → **Credentials**
2. Click **"Create Credentials"** → **"OAuth client ID"**
3. If prompted, configure the OAuth consent screen:
   - User Type: **External**
   - App name: **GP Direct**
   - User support email: Your email
   - Developer contact: Your email
   - Click **Save and Continue** through all steps
4. Back to Create OAuth client ID:
   - Application type: **Web application**
   - Name: **GP Direct Web Client**
   - **Authorized JavaScript origins:**
     - `http://localhost:5000`
     - `http://127.0.0.1:5000`
   - **Authorized redirect URIs:**
     - `http://localhost:5000/login`
     - `http://127.0.0.1:5000/login`
   - Click **Create**

## Step 4: Copy Your Client ID

1. After creating, you'll see a dialog with:
   - **Client ID** (looks like: `123456789-abcdefg.apps.googleusercontent.com`)
   - Client Secret (you won't need this for our implementation)
2. **Copy the Client ID**

## Step 5: Update app.py

1. Open `app.py`
2. Find this line:
   ```python
   GOOGLE_CLIENT_ID = "YOUR_GOOGLE_CLIENT_ID.apps.googleusercontent.com"
   ```
3. Replace with your actual Client ID:
   ```python
   GOOGLE_CLIENT_ID = "123456789-abcdefg.apps.googleusercontent.com"
   ```

## Step 6: Install Dependencies

```powershell
pip install -r requirements.txt
```

## Step 7: Run the Application

```powershell
python app.py
```

## Step 8: Test Login

1. Open browser to: `http://localhost:5000`
2. You should see the login page
3. Click "Sign in with Google"
4. Choose your Google account
5. After successful login, you'll see the main triage page with your name and profile picture!

## Troubleshooting

### Error: "redirect_uri_mismatch"
- Make sure `http://localhost:5000/login` is in your Authorized redirect URIs
- The URL must match exactly (including http vs https)

### Error: "invalid_client"
- Check that you copied the Client ID correctly
- Make sure there are no extra spaces

### Error: "access_denied"
- Make sure your OAuth consent screen is configured
- Try using a different Google account

## Security Notes

⚠️ **For Production:**
1. Replace `app.secret_key = os.urandom(24)` with a permanent secret key
2. Verify the Google token on the backend (see Google's token verification docs)
3. Use HTTPS instead of HTTP
4. Add proper error handling and logging
5. Store user data in a database instead of sessions

## Next Steps

Once login is working, you can:
- Add voice input with Whisper API
- Integrate AI triage with OpenAI/Anthropic
- Connect to Flink delivery API
- Add appointment booking system
- Implement emergency alert system
