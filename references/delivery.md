# Delivery: Drive, Frame.io, Notion

## Google Drive (review video, loose parts)
- rclone remote `gdrive:`. Upload with `rclone copy <file> "gdrive:<folder>"` (slow, so run it in the background).
- `rclone link` can be blocked in auto mode. Instead, build the link from the file ID:
  `rclone lsjson "gdrive:<folder>"`, then `https://drive.google.com/file/d/<ID>/view`.
- Drive's browser preview compresses video. Judge quality only from the file itself.

## Frame.io (v1 MCP)
Call `mandatory_init` first in every conversation. IDs from the last project (if it is the same client):
account `40d23879-893b-49fc-add0-5c545d5113c5`, project `3d0985a0-cbbd-4c9a-bf81-a06e55945ccb`.
Create one folder per batch, named like the batch, for example `07.12 ads daryna`.

**Upload**
1. `upload_media` action=file (name, size, parent folder). It returns presigned parts as "start len url".
2. PUT the parts: `printf "%s\n" "0 <len> <url>" ... | scripts/put.sh "<file.mp4>"`.
   The script prints `DONE`, or `FAIL` for a part.
3. Check with `get_upload_status`.
- **Never call upload_media again to retry.** It creates a second empty file. Re-PUT the failed part to the SAME URL.
- Log every file ID in `fio_ids.tsv` (name, id). You need the IDs for the versions and the Notion links.

**New version of a video that is already on Frame.io** (after feedback)
- The item is already a stack: upload the new file, then `manage_assets` `move_file` with parent_id = the stack ID.
- The item is a single file: `manage_versions` `create_version_stack` with [old, new].
  This works only for files that are not in a stack yet.
- Version stacks keep Daryna's comments on the old version. Then reply to each of her comments with what you changed.

**Deleting** (only after the user's explicit "yes")
- `delete_resources` `delete_file` moves the file to the project trash.
- Deleting the head of a stack makes the next version the head. Delete every version until the stack is gone.

**Comments**
- `read_comments` gives the timecode and the text. Turn each comment into a concrete fix in spec.json or in render
  settings, and say which comment it answers.

## Notion: one separate table per batch
- Create a new database (name = batch name, for example `07.12 ads daryna`).
  Columns: `#` (title, 01..N), `Name`, `Hook` (select), `Body` (select), `CTA` (select),
  `Length` (s), `Frame.io` (url), `Status` (select: Ready for review / Changes / Approved).
- One row per finished ad: `notion-create-pages` with the data_source_id.
- The Frame.io link is the file or stack view URL, built from the ID you logged.
  After a re-upload, update the link (`notion-update-page` update_properties) and check it opens.
- If the real number of bodies or hooks changes, update the select options as well (`notion-update-data-source`).
