# GP Direct - Supabase Authentication Setup Guide

## Why Supabase?
- ✅ No complex OAuth configuration
- ✅ Google Sign-In works instantly
- ✅ Also supports: Email/Password, Magic Links, GitHub, etc.
- ✅ Built-in user management dashboard
- ✅ Free tier: 50,000 monthly active users
- ✅ No ngrok/localhost headaches

## Step 1: Create Supabase Project (2 minutes)

1. Go to https://supabase.com
2. Click **Start your project** → Sign in with GitHub
3. Click **New Project**
   - Name: `GP Direct`
   - Database Password: (generate a strong one, save it)
   - Region: Choose closest to you
   - Click **Create new project**
4. Wait 1-2 minutes for project to provision

## Step 2: Get Your API Keys

1. In your Supabase dashboard, go to **Settings** (gear icon) → **API**
2. Copy these two values:
   - **Project URL** (looks like: `https://abcdefgh.supabase.co`)
   - **anon public** key (long string starting with `eyJ...`)

## Step 3: Enable Google OAuth Provider

1. In Supabase dashboard, go to **Authentication** → **Providers**
2. Find **Google** in the list
3. Toggle **Enable Sign in with Google**
4. **For testing (easiest):** Leave "Use built-in Google credentials" enabled
5. Click **Save**

That's it! No Google Cloud Console needed for testing.

### Optional: Use Your Own Google OAuth (for production)
If you want your own branding:
1. Create OAuth client in Google Cloud Console (Web application)
2. Authorized redirect URI: `https://YOUR-PROJECT.supabase.co/auth/v1/callback`
3. Copy Client ID and Client Secret into Supabase Google provider settings
4. Save

## Step 4: Configure Your App

1. Copy `.env.example` to `.env`:
   ```powershell
   cp .env.example .env
   ```

2. Edit `.env` and paste your Supabase credentials:
   ```
   SUPABASE_URL=https://your-project-id.supabase.co
   SUPABASE_KEY=your-anon-key-here
   FLASK_SECRET_KEY=any-random-string-here
   ```

## Step 5: Install Dependencies

```powershell
pip install -r requirements.txt
```

This installs:
- Flask
- supabase-py (Python client)
- python-dotenv (environment variables)

## Step 6: Run Your App

```powershell
python app.py
```

Visit: http://localhost:5000

Click **Sign in with Google** → Should redirect to Google → Back to your app logged in!

## Step 7: Test on Mobile/Public (Optional)

### With ngrok:
```powershell
ngrok http 5000
```

Add the ngrok URL to Supabase:
1. **Authentication** → **URL Configuration**
2. **Site URL**: `https://your-ngrok-url.ngrok-free.app`
3. **Redirect URLs**: Add `https://your-ngrok-url.ngrok-free.app/*`
4. Save

Now anyone with the ngrok link can sign in!

## How It Works

1. User clicks "Sign in with Google"
2. Supabase handles the OAuth flow (redirects to Google)
3. Google authenticates user
4. Supabase creates session and redirects back
5. JavaScript stores session in Flask backend
6. User is logged in!

## Supabase Features You Get Free

- **Authentication:** Google, email, magic links, phone, etc.
- **User Dashboard:** See all signed-up users
- **Database:** PostgreSQL database included
- **Storage:** File uploads (profile pictures, etc.)
- **Real-time:** WebSocket subscriptions
- **Row-level security:** Secure data per user

## Viewing Users

In Supabase dashboard:
- **Authentication** → **Users**
- See all users who signed in
- Their email, name, profile picture
- Last sign-in time

## Troubleshooting

### "Invalid redirect URL"
- Make sure Site URL and Redirect URLs are configured in Supabase
- Include trailing `/*` for redirects

### "Provider not enabled"
- Go to Authentication → Providers → Enable Google

### ".env file not found"
- Copy `.env.example` to `.env`
- Fill in your Supabase URL and Key

### Module not found errors
- Run: `pip install -r requirements.txt`

## Production Deployment

When deploying (Vercel, Heroku, etc.):
1. Set environment variables in platform settings
2. Add production URL to Supabase **Redirect URLs**
3. Keep localhost for local dev

## Next Steps

Once auth works, you can:
- Store user triage history in Supabase database
- Upload medical documents to Supabase Storage
- Add real-time notifications
- Implement appointment booking with calendar integration

## Support

- Supabase Docs: https://supabase.com/docs
- Supabase Discord: https://discord.supabase.com
- Your project dashboard: https://app.supabase.com/project/YOUR-PROJECT-ID
