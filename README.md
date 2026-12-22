![Radix](images/radix-logo.png)

# Radix for Home Assistant

Your [Radix](https://radix.ruggles.us) lists as Home Assistant to-do lists, synced both ways.

## Install

[![Open your Home Assistant instance and add this repository to the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Radix-Shared-Lists&repository=radix-home-assistant&category=integration)

Or by hand:

1. In Home Assistant, open **Settings → Marketplace → Add from link** and enter `Radix-Shared-Lists/radix-home-assistant`.
2. Choose **Download**, then restart Home Assistant.

Needs Home Assistant 2026.11 or later. On an older version with HACS, add the same repository in HACS as a custom
repository (category **Integration**).

## Set up

1. In Radix, open **Settings → Apps and tokens**. Under **New token**, name it (for example "Home Assistant"), tick
   **Home Assistant and lists**, and choose **Create token**. Copy it: Radix shows it only once.
2. In Home Assistant, open **Settings → Devices & services → Add integration → Radix**. Enter `https://radix.ruggles.us`
   and the token.

## What you get

Each Radix list you can use becomes a `todo` entity. Adding, renaming, checking and deleting items works both ways. Home
Assistant checks Radix every 30 seconds and refreshes at once after its own changes. "Add milk to the grocery list" works
with Assist when the entity is exposed to Assist.

An item's description shows the list's other fields as `Label: value` lines, and its due date comes from the list's due
field. Both are read-only in Home Assistant: edit fields in Radix.

## Import from another to-do list

**Radix → Configure → Import from another to-do list**: choose a source to-do list and a Radix list. Every new (not
completed) item on the source is added to Radix and then removed from the source. The account needs Radix's **list
import** feature; without it the option says so.

An item added to Radix whose removal from the source then fails is remembered and is not added again. Pointing the import
at a list that another integration fills (for example a voice assistant's shopping list) captures what is said to that
assistant. Such integrations can break when their vendor changes, and Radix does not depend on them.

## Help

- Guide: <https://radix.ruggles.us/support/home-assistant>
- Bugs and requests: [Issues](https://github.com/Radix-Shared-Lists/radix-home-assistant/issues)

This repository is published automatically from Radix's source. Pull requests are welcome; the maintainers port them
into the source, and they arrive here with the next release.
