# Companion knowledge bundle

Shared, portable knowledge about the Companion voice assistant and the method
it uses. Plain folders + markdown: any agent harness or model can read it.
Content leaves this bundle as note text in answers; nothing here is executable.

## Where things live

| Folder | What it holds |
|---|---|
| `companion/` | notes about this project: what it is, how it is built, how to set it up |
| `methods/` | notes about working methods the project adopts (ICM, tool harness) |
| `_index.md` | generated catalog — rebuild with `python -m companion.knowledge index` |

## Route by what you need

| If | Go to | Then |
|---|---|---|
| what is Companion? | [overview](companion/overview.md) | stop |
| how is it built? | [architecture](companion/architecture.md) | stop |
| how do I set it up? | [setup](companion/setup.md) | stop |
| what is ICM? | [icm](methods/icm.md) | stop |
| full catalog | [_index.md](_index.md) | stop |

## The rules

- One idea per note; the file is a kebab-case slug of the idea.
- Every note has frontmatter: `title`, `description`, `tags`, `updated`, `source`.
- The first heading names the note.
- `_index.md` is script-generated; never hand-edit it.
- Keep secrets, voice samples and `.env` contents **out** of this bundle.
