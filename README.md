# AmbientKit

Turn an Android projector into ambient lighting for your Windows desktop. Pick a nearby PC by name using the projector remote. AmbientKit sends small grids of colours over your local network. No browser, manual IP entry, account or cloud relay is required.

[Download the latest release](https://github.com/exypher-tech/AmbientKit/releases/latest)

## Quick start

1. On Windows 11, install 64-bit Python 3.11 or newer with Tcl/Tk, pip and the Python launcher. Python 3.15.2 was tested.
2. Extract all of **AmbientKit-Server.zip** to a writable folder. Double-click **Launch.cmd**. The first launch needs internet access to create a local Python environment and install dependencies. Later launches reuse it unless requirements.txt changes.
3. Allow Python on trusted **Private** networks if Windows Firewall prompts. The panel shows the name of your PC.
4. Install **AmbientKit-Client.apk** on your Android projector (Android 6 or newer). Open AmbientKit, connect both devices to the same home network and select the PC name with the remote or touch screen.
5. Select the monitor on Windows and click **Start capture**. The projector stays black until the first frame. **Stop** clears the projection and releases capture. Press Back on Android to switch PCs. Closing the PC panel ends the server.

## Use AmbientKit as the Android launcher (v1.1+)

Install the client update over v1.0.0, open AmbientKit and choose **Home app**. Select **AmbientKit** as the default launcher. If Android shows a chooser when you press Home, select AmbientKit and choose **Always**. Some projector firmware locks the default launcher or uses its own startup screen.

Home returns to the nearby PC list. Choose **Apps** to open another app or **Settings** for device settings. To restore your old launcher, open **Home app** and select it again. If the shortcut opens general settings, look under Apps → Default apps → Home app. The Windows server is unchanged.

## Adjust the light

Start with 16x9 at 30 FPS. Try **Oval**, **95% mask size** and **45% edge feather** for a soft wash. Rectangle, Rounded, Oval, Circle and Diamond are available. Rectangle at 100% with zero feather restores the full viewport. Size changes the illuminated area. Feather fades the edges inward. Colour blur blends the grid independently. Brightness and saturation use 100% as neutral. Adjustments apply to all connected clients.

The 16:9 preview approximates the client. The Android app calculates the mask for its actual display. A projector may still cast faint light in black areas.

## Connection and capture troubleshooting

- **PC missing** — Confirm the server shows its PC name, then choose Search again on Android. Avoid guest Wi-Fi, client isolation, VPN interference and routers that block multicast. Use the same LAN and subnet. A wired PC can work with a Wi-Fi projector. If using multiple adapters, check the Windows default route.
- **Firewall** — Use a trusted Private network. Allow the server Python executable on the Private profile, scoped to the local subnet. Discovery uses mDNS (UDP 5353). The local TCP listener tries 8080, 8090, 8888 and finally an OS-assigned port. For a fixed alternative after setup, run `.venv\Scripts\python.exe ambientkit.py --port 8095` in the extracted directory. Do not forward ports.
- **Blank screen** — Confirm Live status, monitor choice and brightness. The client goes black when stopped or disconnected. It retries after a dropped connection and returns to discovery after repeated failures. Use Back to reselect a PC.
- **Capture stopped** — Check for display changes, a locked desktop or protected content. Restart after unplugging monitors. The server stops on capture errors, a changed monitor count, no initial frame for five seconds or sustained all-black output. A genuinely black scene may also trigger this. Some masked or frozen surfaces cannot be distinguished from normal content. Leave capture off when restricted.
- **Slow output** — Try 8x4 at 15 FPS. Check the local network. The client performs blur on a small grid and interpolates it to fullscreen.
- **Launcher errors** — Check Python version and internet access for installation. Extract the ZIP fully. If Python was moved or upgraded, extract a fresh copy to a new folder and launch again.

## Architecture and privacy

The Windows Tkinter panel runs DXcam Desktop Duplication in a capture worker and asyncio networking on another thread. OpenCV uses area interpolation and converts the reduced BGRA grid to RGB. The Android Java app uses Network Service Discovery to browse `_ambientkit._tcp.local.` services. Selecting a PC opens a TCP connection and sends the four-byte handshake `AK01`. The server accepts no settings from clients.

Packets start with a type byte and a two-byte big-endian payload length. F contains one-byte width and height and row-major RGB triples. E contains JSON effects. H is a keepalive and S clears the display. The server shares the latest frame among viewers. The Android Canvas renderer applies blur, colour adjustments and a cached mask. No audio or conventional video stream is sent.

Use only on a trusted LAN. Discovery advertises your PC name. Streams are unencrypted and unauthenticated. Other LAN users may see the colours and large shapes may be recognisable, especially at 64x36 with low blur. Stop capture before showing sensitive material.

Capture runs in user mode and reads the monitor through DXGI. AmbientKit does not interact with game processes, inject code, hook game rendering, install drivers, simulate input or bypass capture restrictions. Anti-cheat compatibility and provider approval are not guaranteed. Follow game and tournament rules.

## Build from source

Run `Server\Launch.cmd` for Windows. The release ZIP contains Launch.cmd, ambientkit.py and requirements.txt.

To build the Android client on Windows, set JAVA_HOME to JDK 17 and ANDROID_HOME to an Android SDK containing platform 35 and build-tools 35.0.0. Set AMBIENTKIT_KEY to your own PKCS#12 keystore path and AMBIENTKIT_PASSWORD_FILE to a private file containing its password. Keep both outside the checkout. Run `python Client\build.py` from the repository root. The build uses the supplied PNG, compiles Java and resources, aligns the APK, signs it and verifies it before writing dist/AmbientKit-Client.apk.

## Verification

Windows tests covered DXGI capture, the controls, local discovery, two simulated TCP clients, grid sizes, mask updates and stopping. The release APK was compiled and signature-verified. Physical Android projector discovery, remote interaction, rendering, cross-device firewall behaviour and gaming performance still need device testing.
