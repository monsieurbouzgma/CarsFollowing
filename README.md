# Garage Workshop

Garage Workshop is a browser-based vehicle and repair-case tracker. It can run locally, on the existing LAN server, or as a GitHub Pages frontend connected to Supabase for authenticated, real-time collaboration.

## Supabase setup

1. Create a Supabase project.
2. In the Supabase SQL Editor, run [`supabase/schema.sql`](./supabase/schema.sql) once. It creates the garage tables, membership-scoped row-level security, revision-checked snapshot functions, and the Realtime publication. The schema seeds an empty `Garage Workshop`; it does not import or overwrite browser, SQLite, or Excel data.
3. Edit [`supabase-config.js`](./supabase-config.js) and replace the project URL and publishable key with the values from **Project Settings → API**. The publishable key is intended for browser use. Never put a secret or service-role key in this file.
4. Configure Supabase Auth's site URL and redirect allow-list to include your eventual GitHub Pages URL, for example `https://OWNER.github.io/REPOSITORY/`. Email confirmation may be required by the project's Auth settings.
5. Open the app and create the first user. After any required email confirmation, add that user to the seeded garage from the SQL Editor:

   ```sql
   INSERT INTO public.garage_members (garage_id, user_id, role)
   SELECT garage.id, auth_user.id, 'owner'
   FROM public.garages AS garage
   JOIN auth.users AS auth_user
     ON lower(auth_user.email) = lower('owner@example.com')
   WHERE garage.slug = 'garage-workshop'
   ON CONFLICT (garage_id, user_id) DO NOTHING;
   ```

   Replace `owner@example.com` with the first user's account email. Sign out and back in if the app was already open when membership was added.
6. The colleague creates an account in the app. Add them using the same SQL with their email and `'member'` instead of `'owner'`. Only accounts present in `garage_members` can read or change the shared garage.

All data-changing operations go through a membership-checked, revision-checked database function. The browser does not receive direct table write permissions. Realtime broadcasts revision changes; clients fetch the authorized snapshot and defer applying it while a user is editing.

## Preserve and import existing records

Migration is deliberately explicit; signing in does not upload local data or replace the shared garage.

1. In the existing app, use **Data transfer → Download JSON** (or the Excel backup) to save the records you want to migrate. Browser storage from `file://`, localhost, LAN, and GitHub Pages belongs to different browser origins, so it is not automatically visible at the new URL.
2. Sign in to the configured Supabase app as an authorized member.
3. Use **Data transfer → Import JSON** and select the saved backup. Confirming replaces the shared garage for all members. Export a backup first if the shared garage already contains records.

The app also preserves a browser-local pre-Supabase backup when one is available on the same origin; it can be downloaded from the Data transfer dialog. It does not replace a separately downloaded migration file.

## Deploy to GitHub Pages

1. Push the project to a GitHub repository. The included workflow supports the `main` and `master` branches.
2. In the repository's **Settings → Pages**, choose **GitHub Actions** as the build and deployment source.
3. Ensure `supabase-config.js` contains the project URL and publishable key before the workflow runs. These are public frontend configuration values; access control is enforced by Supabase Auth and RLS.
4. After the `Deploy Garage Workshop to GitHub Pages` workflow succeeds, open the Pages URL and sign in. The colleague uses that same URL with their own authorized account.

The workflow publishes only `index.html`, `app.js`, `styles.css`, and `supabase-config.js`. It does not publish the LAN server, SQLite database, Excel workbooks, or Supabase SQL file. Browser asset URLs are relative, so a repository project URL is supported.

## Test collaboration

1. Sign in on two browsers or laptops with two member accounts.
2. Add or edit a vehicle, case, fault code, or diagnosis task in one browser.
3. Confirm the other browser updates without a manual refresh. Repeat in the other direction, then test deletion and case-status changes.
4. Temporarily disconnect one browser from the network and reconnect it. The Supabase client reconnects its subscription; compare both clients after the connection status returns to **Connected**.
5. Test conflicting edits to the same data. The app checks the shared revision and asks whether to keep the local snapshot or load the latest shared snapshot.

## Dependencies and local use

The GitHub Pages frontend has no build step or npm dependency. It loads the Supabase JavaScript client v2 from jsDelivr. The existing LAN server still uses the Python dependencies in [`requirements.txt`](./requirements.txt); its setup is documented in [`LAN_SETUP.md`](./LAN_SETUP.md).

Supabase collaboration requires internet access to the configured Supabase project. For a local-only browser session, open `index.html`; for the existing password-protected LAN mode, follow `LAN_SETUP.md`. In local-only mode, data is stored in that browser's local storage.
