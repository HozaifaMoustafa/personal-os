# The website (trial)

The same page and the same rules as on a computer, for people who only have a phone. Everyone signs in
with Google, answers a few questions and gets a workspace of their own. They can download their notes
or delete their account at any time. It is a trial: only invited people can sign in.

This folder is separate from the rest of personal-os. `setup.py` never copies it into a workspace, and
the tools on your computer do not need it.

## Try it on this computer

```
python website/try_locally.py
```

Open http://localhost:8800 and pick a made-up person. Nothing to install and no accounts needed. The
notes are fictional and are forgotten when you stop it. Never put `try_locally.py` on the internet.

## How it differs from personal-os on a computer

| | On a computer | Website |
|---|---|---|
| Notes | Files in your folder | The same files, in a MongoDB database |
| Who can read them | You | You, and technically whoever runs the site |
| Network | No outbound calls | Google for sign-in, MongoDB for storage |
| Extra packages | None | `pymongo` (see `pyproject.toml`) |

## How it works

- `web_app.py`: sign-in pages, sessions and the API. The person always comes from the session.
- `web_pages.py` and `site.css`: the sign-in, first-use and account pages.
- `web_login.py`: sign in with Google. It asks for the account id and email address only.
- `web_space.py`: opens one person's files in a temporary folder and runs the normal tools on them.
- `web_store.py`: saves workspaces and sessions. A save is refused if another device saved first, and
  the change is then made again on the newer notes.
- `wsgi.py`: the real site. It reads its settings from environment variables and will not start if one
  is missing.

## What is left

In this order. Nothing below exists yet.

1. **First friends.** Two or three invited people on different phones. Fix what they do not understand first.
2. **Change your answers.** Edit the goal, field and stage after the workspace is made.
3. **Weekly review on the phone.** Today the written review needs a computer.
4. **Your own AI tool, optional.** Connect the assistant you already use, with your own account. The site itself
   never calls an AI, and nobody uses the maintainer's account.
5. **Before opening it to everyone.** A privacy page, a check of Egypt's data protection law (151 of 2020), limits
   against abuse, and a tested backup.

## Tests

`python -m pytest tests/test_website.py` uses a store in memory. To run the same tests on a real MongoDB as
well, install `pymongo` and set `POS_TEST_MONGODB_URI`. Each run makes its own database
and removes it.
