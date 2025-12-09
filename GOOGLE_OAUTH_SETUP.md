# Quick Google OAuth Setup for Supabase

## Step 1: Create Google OAuth Client (3 minutes)

1. Go to: https://console.cloud.google.com/apis/credentials
2. Make sure you're using the same project as before (or create new one)
3. Click **+ CREATE CREDENTIALS** → **OAuth client ID**
4. If prompted, configure consent screen:
   - User Type: **External**
   - App name: **GP Direct**
   - User support email: **your email**
   - Developer contact: **your email**
   - Click **Save and Continue** through all screens
   
5. Create OAuth Client ID:
   - Application type: **Web application**
   - Name: **GP Direct Supabase**
   
6. **Authorized redirect URIs** - Add this EXACT URL:
   ```
   https://htugccalbztxtxlkiusn.supabase.co/auth/v1/callback
   ```
   
7. Click **CREATE**
8. Copy the **Client ID** and **Client Secret** (you'll need both!)

## Step 2: Configure Supabase with Google Credentials

1. Go back to Supabase: Authentication → Providers → Google
2. Toggle **Google Enabled** to ON
3. Paste your **Client ID** from Google
4. Paste your **Client Secret** from Google
5. Click **Save**

## That's it! 

Now visit http://localhost:5000 and click "Sign in with Google" - it should work!

---

## Your Supabase Redirect URL (needed for Step 1):
```
https://htugccalbztxtxlkiusn.supabase.co/auth/v1/callback
```
