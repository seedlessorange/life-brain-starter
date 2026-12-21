# Start here: a Mac mini, a MacBook and an iPhone

This guide sets up one brain across three Apple devices. The brain lives on the Mac mini, because the mini is the one that stays on. The MacBook and the iPhone open the same page over a private network, so what you capture on the phone is on the laptop a few seconds later.

Keep a single copy of the folder, on the mini. The brain has no way to merge two copies, so a second one on the MacBook would soon drift from the first.

| Device | What it does |
|---|---|
| Mac mini | Holds the folder, runs the page and Claude Code, writes the 7:00 plan and runs the 1:00 night shift |
| MacBook | Opens the page in Safari, and shares the mini's screen when you need its Terminal |
| iPhone | Opens the page from the Home Screen, sends voice memos, and can text the brain through Telegram |

You need a Claude subscription (Pro is enough, and the Mac guide covers ChatGPT and Gemini plans), the same Apple ID on all three devices, and a free Tailscale account, which Part 2 creates.

## Part 1: the Mac mini

Do this part sitting at the mini, with its screen and keyboard.

### 1. Put the folder in your home folder

On the starter's GitHub page, click the green Code button, then Download ZIP. Double-click the zip in Downloads, rename the folder it makes to `life-brain`, and move it into your home folder (in Finder, Go > Home).

Choose the home folder over Desktop or Documents. If iCloud Drive syncs those two (System Settings > your name > iCloud > Drive > Desktop & Documents Folders), iCloud will move files around underneath a program that is writing to them all day, and the brain's undo history can break.

### 2. Do the Mac setup

Open `START HERE (Mac).md` in the folder and follow Steps 2 to 7 on the mini. They cover Terminal, Python, Claude Code, the Start talking conversation on the page that builds your brain, and the morning and night jobs. Come back here when the page opens in the mini's browser and shows your own projects.

Two things differ on a mini. In Step 7d, set up the night shift, since a mini is plugged in and on at 1:00. You can skip the `sudo pmset` line it prints, because the next step stops the mini from sleeping at all. And in Step 7a, Careful mode means the 7:00 job syncs and rebuilds the page and skips the Claude run that writes your plan. Leave it on Careful for the first few days and look at what your own runs use (under the gear, Usage). The same place lets you switch on the morning run alone, or move everything to Full.

### 3. Keep the mini awake and the brain running

In System Settings > Energy, turn on "Prevent automatic sleeping when the display is off" and "Start up automatically after a power failure".

Then give the brain its own small app, so it runs without a Terminal window and starts again if it stops. Close the Terminal window that `Open Brain.command` opened, and in a Terminal at the folder (Step 2 of the Mac guide) run:

```
zsh brain/tools/make_brain_app.sh
```

An app called Brain Server appears in the folder. Double-click it. From now on it replaces `Open Brain.command`, and clicking its Dock icon opens the page.

Add it to System Settings > General > Login Items & Extensions, under Open at Login, with the + button. After a restart or a power cut the brain then comes back as soon as someone has logged in on the mini.

Last, add Brain Server under System Settings > Privacy & Security > Full Disk Access, then quit it and open it again. The brain uses that access for two things, both optional: reading the Voice Memos you record on your iPhone, and seeing who has emailed you in the Mail app. Skip this if you want neither.

## Part 2: the private network

Tailscale connects your own devices to each other and to nothing else. The page has no password, so this is what keeps it yours: only devices signed in to your Tailscale account can reach it.

1. On the mini, install Tailscale from the Mac App Store, open it, and create an account or sign in. In its settings, set it to start at login.
2. Install Tailscale on the MacBook and on the iPhone, and sign in to the same account on both.
3. On the mini, in Terminal, run:

   ```
   /Applications/Tailscale.app/Contents/MacOS/Tailscale serve --bg 7718
   ```

   It prints an address that looks like `https://mac-mini.something.ts.net`. That is your brain's address on the other two devices. The first time, Tailscale may print a link asking you to switch on HTTPS for your account. Open the link, accept, and run the line again.
4. Tell the brain its new address. The page refuses requests that arrive under a name it does not know, and after a restart of the mini it can start before Tailscale has told it the name. Run this line once, with your own address in place of the example and without the `https://`:

   ```
   echo 'export BRAIN_ALLOWED_HOSTS=mac-mini.something.ts.net' >> ~/.zprofile
   ```

   Then quit Brain Server and open it again.

## Part 3: the iPhone

Check that Tailscale is switched on in the phone's Tailscale app, then open the address from Part 2 in Safari. Tap Share, then Add to Home Screen. The brain now opens from its own icon, full screen, at home or away, as long as the mini is on and Tailscale is on.

Three things are worth setting up for the phone. For the first and third, run `claude` in the folder on the mini and ask it to set them up. Connections, under the gear on the page, shows whether each one is working.

- Telegram. A bot of your own lets you text a thought to the brain without opening the page, and the morning plan arrives as a message. The 7:00 notification otherwise appears on the mini's screen, where you may not be looking.
- Voice memos. On the mini, run `python3 brain/tools/hear.py --setup` once in a Terminal at the folder. Turn on Voice Memos in iCloud on both the iPhone (Settings > your name > iCloud) and the mini (System Settings > your name > iCloud), and open the Voice Memos app on the mini once. A memo you record on the phone then shows up on the mini. Twice a day the brain transcribes the new ones, on the mini itself, and queues them to be filed as tasks and notes. The Recordings section under the gear lists what has come in.
- Your calendar. If the mini's Calendar app shows the same calendars as your phone, which it does when both use the same iCloud account, the morning plan fits itself around your day once the brain has Calendar access.

The orb on the page, which you talk to, needs the microphone, and Safari only gives a page the microphone at an `https` address. Use the address from Part 2 everywhere.

## Part 4: the MacBook

Open the same address in Safari. File > Add to Dock turns it into an app with its own icon.

Almost everything happens on the page: capturing, ticking things off, asking Claude for something, catching up and tidying the brain, reading and sending drafts. For the few jobs that need the mini's Terminal (an update, a repair), share the mini's screen instead of walking over to it:

1. On the mini, turn on System Settings > General > Sharing > Screen Sharing.
2. On the MacBook, open the Screen Sharing app and connect to the mini by name. Away from home, connect to its Tailscale name, which is the address from Part 2 without the `https://`.

Two limits to know about. The brain can only follow project folders that are on the mini. A project you work on from the MacBook is visible to it if that folder is in iCloud Drive, which keeps it on both Macs. And Brain Pen, the rewriter you call with a keyboard shortcut, talks to the brain on the same Mac, so it works on the mini only.

## What still needs you at the mini

A few actions ask for your fingerprint: sending an email from the page, loosening a privacy setting, approving a change to the brain's own safety code. A mini has no Touch ID unless you use an Apple keyboard that has it, so macOS asks for your Mac password instead.

That dialog opens on the mini's screen, even when you pressed the button on your phone. If a button on the phone seems to hang, the mini is waiting for you. Answer it at the mini, or from the MacBook through Screen Sharing.

## Check that it worked

1. On the mini, double-click `Check My Setup.command`. It should report nothing unfinished.
2. Restart the mini and log in. Give it a minute, then open the brain on the iPhone without touching the mini again.
3. Type a line into the box on the iPhone. It should appear on the MacBook's page within a few seconds.
4. The next morning, open the page. With the morning run switched on, the day's plan is already there. In Careful mode the page is synced and rebuilt, and the plan waits for you to ask.

## When something goes wrong

| What you see | What to do |
|---|---|
| The iPhone or MacBook cannot reach the address | Check that Tailscale is on, on that device and on the mini, and that the mini is on and logged in. |
| The page works on the mini, and the phone gets "cross-site request refused" | The brain does not know its Tailscale name. Check the line from Part 2, step 4 (`cat ~/.zprofile` shows it), then quit Brain Server and open it again. |
| The orb does not hear you on the phone | You opened an `http://100.` address. Use the `https` one from Part 2. |
| No plan in the morning | Run `zsh brain/tools/setup_morning.sh` on the mini if you have not, and see the note on Careful mode in Part 1. |
| A button on the phone never finishes | The mini is showing a password dialog. See the section above. |
| Voice memos never arrive | Check that Voice Memos is on in iCloud on both devices, and that Brain Server has Full Disk Access. |

For anything else, share the mini's screen, run `claude` in the folder, and describe what happened. `START HERE (Mac).md` has its own table for problems with the basic setup.
