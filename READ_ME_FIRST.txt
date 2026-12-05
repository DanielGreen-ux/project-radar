Radar kit — everything still outstanding, in the order to run it
===============================================================

FOUR SCRIPTS. Two of them you have already run; they are safe to run again and
will simply report that there is nothing left to do.

    1  profiledoctor    read only. Answers the 404. RUN THIS FIRST.
    2  notify_fix       the Notify 500, proven from your log.
    3  profile_v6_17    the copy control, beside the field. (already run: 23/23)
    4  handles_free     no cooldown, nothing can clear a handle. (may not be run)

------------------------------------------------------------------
STEP 1  THE DIAGNOSTIC - before any more patching
------------------------------------------------------------------
    cd C:\Users\USER\radar-win
    Expand-Archive -Path "$env:USERPROFILE\Downloads\radar_kit_all.zip" -DestinationPath "$env:USERPROFILE\Downloads\kitall" -Force
    Copy-Item "$env:USERPROFILE\Downloads\kitall\*" "C:\Users\USER\radar-win\" -Force

    & "C:\Users\USER\radar-win\.venv312\Scripts\python.exe" profiledoctor --handle danielgreen-ux

    Writes nothing. Prints the routes this build registers, the handle as the
    database really holds it, the route's own query, and the real status code of
    the request in-process. Send me that block.

------------------------------------------------------------------
STEP 2  THE NOTIFY 500
------------------------------------------------------------------
    & "C:\Users\USER\radar-win\.venv312\Scripts\python.exe" notify_fix --check
    & "C:\Users\USER\radar-win\.venv312\Scripts\python.exe" notify_fix

    Your log:
        INSERT ... $3::TIMESTAMP WITHOUT TIME ZONE
        DataError: can't subtract offset-naive and offset-aware datetimes

    The value is right, the type is wrong. created_at was declared as a bare
    `datetime`, so the installed SQLModel decided its type. It is now declared
    explicitly, the way this app's own models already do it. The check asks the
    model in YOUR venv what the driver will be told.

    7/7.

------------------------------------------------------------------
STEP 3  THE COPY CONTROL  (already applied - expect "already")
------------------------------------------------------------------
    & "C:\Users\USER\radar-win\.venv312\Scripts\python.exe" profile_v6_17
    23/23.

------------------------------------------------------------------
STEP 4  THE HANDLES
------------------------------------------------------------------
    & "C:\Users\USER\radar-win\.venv312\Scripts\python.exe" handles_free
    23/23.

------------------------------------------------------------------
STEP 5  THE ONLY STEP THAT CHANGES THE LIVE SITE
------------------------------------------------------------------
    Restart the app. Then:

        git status --short
        git add -A
        git commit -m "Notify: timezone-aware created_at, no 500 from a button; copy control beside the field; no handle cooldown"
        git push origin HEAD:staging/vercel-hobby

WHAT YOUR LOG ALREADY PROVED
    An INSERT into notification_alerts reached the database, and that table and
    its route only exist in code from 6.10 onwards. So the deployed build HAS
    the people router and HAS the profile page. The 404 on your own link is
    therefore not a missing route - something about that one URL differs, and
    profiledoctor is what names it.

WHAT IS STILL NOT ON THE SITE
    The copy control, the button's appearance, the share link, the handle rules,
    and this notify fix. All of it is on your disk. None of it is live. A patch
    cannot change what Railway is running.
