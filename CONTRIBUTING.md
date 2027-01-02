# Contributing to Wayside Table

Thank you for helping. Wayside Table lives in two places:

- **The main copy** is at [git.rhoving.com](https://git.rhoving.com/rbrooks/Wayside-Table). The work, the plans and the tests are there.
- **A copy on [GitHub](https://github.com/Rhambling-Software/Wayside-Table)** has the same code and final releases. Report problems and ideas there.

## Report a problem

[Open an issue on GitHub](https://github.com/Rhambling-Software/Wayside-Table/issues/new). Include:

- the version, which is in the app under **Admin** and in `docker-compose.images.yml`
- what you did, what you expected, and what happened
- any error in the logs: `docker compose logs --since=10m backend recordings`

Before you paste a log or a screenshot, take out names, email addresses, keys, and anything your group said in a session. Never attach a recording of real people.

If you found a security problem, don't open an issue. See [SECURITY.md](SECURITY.md).

## Suggest an idea

Open an issue and describe what you want to do at your table, and what gets in the way today.

## Send code

**Wayside Table can't accept code from others yet.** The terms for contributions are still being checked. Until they are, please send problems and ideas only. This page will say when that changes.

When it does, you'll be able to open a pull request on GitHub. It will be read first, then tested and merged in the main copy with your name kept as its author, and it will reach GitHub from there.

## Run it yourself

The [developer guide](docs/DEVELOPMENT.md) explains how to start a development copy and run the tests. Wayside Table's license is the [AGPL](LICENSE): you can change your own copy and run it for others, as long as you offer them your source code.
