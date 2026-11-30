# Garage Workshop on your office LAN

The laptop running this app is the host. It keeps the shared records in `data\garage.sqlite3`; the browser app remains the existing HTML/CSS/JavaScript application. The app uses one open-source Python dependency, `aiohttp`, for HTTP and WebSocket support. SQLite is included with Python.

## One-time setup

1. Install Python 3.12 or newer on the host laptop. Keep **Add Python to PATH** enabled in the installer.
2. Open PowerShell in this project folder and install the dependency:

   ```powershell
   python -m pip install -r requirements.txt
   ```

3. Before moving from the old `file://` page, download an **Excel backup** or use **Data transfer → Download JSON**. Browser storage for a `file://` page is isolated from the new `http://` address, so the old local records cannot be read automatically by the LAN server.
4. Double-click `start.bat`. If more than one private network adapter is detected, select the office Wi-Fi adapter. At the prompt, choose and confirm a shared password of at least eight characters. Keep the server window open.
5. The window prints the URL to use on both laptops. The server binds only to the selected private LAN address (or localhost if no private address is available). On the host laptop, open that URL first and sign in.
6. On the host's LAN page, choose **Import Excel** for an `.xlsx` backup or **Data transfer → Import JSON** for a JSON backup. Confirm the import. It replaces the data currently open in the app. Wait until the status says **Connected** before inviting the colleague.
7. Give the colleague a LAN URL and the shared password. They open it in a browser on the same trusted office network and sign in. Do not send the password in the URL or put it in a source file.

The first browser to connect initializes an empty database from the data in that browser origin. Import the old `file://` backup on the host before the colleague connects, so the host's saved records become the shared copy.

The Excel importer accepts the app's **Excel backup** format, including workbooks opened and saved in Excel. The importer validates the Vehicles, Cases, and Tasks sheets before replacing app data.

## Starting and stopping

- Start with `start.bat`; the console displays the selected application URL and any server errors.
- Keep the host laptop awake and connected to the office network. Both users can edit while the server is running.
- Press **Ctrl+C** in the server console to stop it. Restarting the server preserves data in `data\garage.sqlite3`.
- The app reconnects automatically after brief network interruptions. Changes made while disconnected remain in that browser's local cache; if the server changed meanwhile, the app asks whether to keep the local copy or load the latest shared copy.

## Firewall and network access

- On the first Windows Defender Firewall prompt, allow Python on **Private networks only**. Do not enable the Public-network checkbox.
- If there is no prompt or the colleague cannot connect, add a Windows Defender Firewall inbound rule for **TCP port 8000**, scoped to the **Private** profile only. Do not open UDP ports.
- Keep both laptops on the same trusted private network. Do not configure router port forwarding, publish the URL, or allow the app through the Public firewall profile. The server uses HTTP on the LAN, so use it only on a trusted network.
- If no private address is detected, run `ipconfig` on the host and enter the office Wi-Fi adapter's IPv4 address when prompted. If the printed URL does not match the office Wi-Fi adapter, stop the server with **Ctrl+C** and choose the correct address at startup.

## Verify live synchronization

1. Open the LAN URL in two browser windows or on both laptops and sign in.
2. Confirm both show **Connected**.
3. Create a test vehicle or case in one window. It should appear in the other without refreshing. Try changing case status, editing a task/result, adding a fault code, and deleting a test record.
4. Disconnect one laptop from Wi-Fi briefly, make a local change, reconnect, and confirm the app either syncs it or asks how to resolve a concurrent change.
5. Restart the server and verify the test data is still present.

The server stores one versioned shared snapshot and broadcasts accepted updates to other connected browsers. Simultaneous stale edits are rejected rather than silently overwriting one another; when necessary, the user chooses which complete snapshot to keep.
