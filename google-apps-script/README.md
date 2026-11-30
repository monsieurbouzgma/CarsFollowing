# Google Sheets shared app setup

The shared version uses the Google Sheet with ID `1AQCnRZ7i5DSsNtNK81YSozfhu49GaDeSruZul-7_EBY`. It creates four app-specific tabs prefixed with `_GarageApp`; other tabs are left alone.

## Prepare the Apps Script project

1. Open that spreadsheet and choose **Extensions → Apps Script**.
2. Replace `Code.gs` with this folder's `Code.gs`.
3. In Apps Script project settings, enable **Show "appsscript.json" manifest file in editor**, then replace the manifest with this folder's `appsscript.json`.
4. Run `.\google-apps-script\build.ps1` from the workspace folder in PowerShell. It creates `google-apps-script\Index.html` with the app's HTML, CSS, and JavaScript bundled together.
5. In Apps Script, add an HTML file named `Index` and paste in the generated `Index.html`.

## Deploy and share

1. Choose **Deploy → New deployment → Web app**.
2. Set **Execute as** to **User accessing the web app** and access to signed-in Google users.
3. Deploy, review and authorize the requested Google Sheets access, then copy the web app URL.
4. Share the spreadsheet with your friend as an **Editor**. They must open the web app URL while signed in and authorize it too.
5. Both of you must use that deployed URL. Opening the original `index.html` remains local-only.

The app checks for changes every five seconds. If both people edit from an outdated copy, it will ask before replacing the latest shared data.

## Move existing local data

On the current local app, use **Data transfer → Download JSON**. Open the deployed web app, choose **Data transfer → Import JSON**, and select that file. Import replaces the data currently shown, so confirm the prompt only when the file is the data you want to share.

After changing the app code, run the build again, replace the Apps Script `Index.html`, and update the deployment to a new version.
