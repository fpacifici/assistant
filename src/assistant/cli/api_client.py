"""Simple CLI client for the Assistant REST API."""

from __future__ import annotations

import argparse
import json
import sys
import uuid

import httpx

DEFAULT_BASE_URL = "http://localhost:8000"
_NO_CONTENT = 204
_TIMEOUT = 10.0


def _print_response(response: httpx.Response) -> None:
    if response.status_code == _NO_CONTENT:
        print(f"Status: {response.status_code} No Content")  # noqa: T201
        return
    print(f"Status: {response.status_code}")  # noqa: T201
    try:
        print(json.dumps(response.json(), indent=2))  # noqa: T201
    except Exception:
        print(response.text)  # noqa: T201


def cmd_create_user(args: argparse.Namespace) -> None:
    body: dict[str, str | int] = {
        "email": args.email,
        "firstname": args.firstname,
        "lastname": args.lastname,
    }
    if args.invite_quota is not None:
        body["invite_quota"] = args.invite_quota
    if args.invite_id is not None:
        body["invite_id"] = args.invite_id
    response = httpx.post(f"{args.base_url}/user", json=body, timeout=_TIMEOUT)
    _print_response(response)


def cmd_get_user(args: argparse.Namespace) -> None:
    response = httpx.get(f"{args.base_url}/user/{args.uid}", timeout=_TIMEOUT)
    _print_response(response)


def cmd_update_user(args: argparse.Namespace) -> None:
    body: dict[str, str] = {}
    if args.email:
        body["email"] = args.email
    if args.firstname:
        body["firstname"] = args.firstname
    if args.lastname:
        body["lastname"] = args.lastname
    response = httpx.patch(
        f"{args.base_url}/user/{args.uid}", json=body, timeout=_TIMEOUT
    )
    _print_response(response)


def cmd_create_notebook(args: argparse.Namespace) -> None:
    response = httpx.post(
        f"{args.base_url}/notebook",
        json={"name": args.name},
        headers={"X-User-Id": args.user_id},
        timeout=_TIMEOUT,
    )
    _print_response(response)


def cmd_list_notebooks(args: argparse.Namespace) -> None:
    response = httpx.get(
        f"{args.base_url}/notebook",
        headers={"X-User-Id": args.user_id},
        params={"offset": args.offset, "limit": args.limit},
        timeout=_TIMEOUT,
    )
    _print_response(response)


def cmd_get_notebook(args: argparse.Namespace) -> None:
    response = httpx.get(f"{args.base_url}/notebook/{args.notebook_id}", timeout=_TIMEOUT)
    _print_response(response)


def cmd_delete_notebook(args: argparse.Namespace) -> None:
    response = httpx.delete(
        f"{args.base_url}/notebook/{args.notebook_id}", timeout=_TIMEOUT
    )
    _print_response(response)


def cmd_create_note(args: argparse.Namespace) -> None:
    response = httpx.post(
        f"{args.base_url}/notebook/{args.notebook_id}/note",
        json={"title": args.title},
        headers={"X-User-Id": args.user_id},
        timeout=_TIMEOUT,
    )
    _print_response(response)


def cmd_list_notes(args: argparse.Namespace) -> None:
    response = httpx.get(
        f"{args.base_url}/notebook/{args.notebook_id}/note",
        params={"offset": args.offset, "limit": args.limit},
        timeout=_TIMEOUT,
    )
    _print_response(response)


def cmd_get_note(args: argparse.Namespace) -> None:
    response = httpx.get(
        f"{args.base_url}/notebook/{args.notebook_id}/note/{args.note_id}",
        timeout=_TIMEOUT,
    )
    _print_response(response)


def cmd_delete_note(args: argparse.Namespace) -> None:
    response = httpx.delete(
        f"{args.base_url}/notebook/{args.notebook_id}/note/{args.note_id}",
        timeout=_TIMEOUT,
    )
    _print_response(response)


def cmd_search(args: argparse.Namespace) -> None:
    params: dict[str, str | int] = {
        "q": args.q,
        "offset": args.offset,
        "limit": args.limit,
    }
    if args.sort is not None:
        params["sort"] = args.sort
    response = httpx.get(
        f"{args.base_url}/search/notes",
        params=params,
        headers={"X-User-Id": args.user_id},
        timeout=_TIMEOUT,
    )
    _print_response(response)


def cmd_list_tags(args: argparse.Namespace) -> None:
    response = httpx.get(
        f"{args.base_url}/tag",
        headers={"X-User-Id": args.user_id},
        timeout=_TIMEOUT,
    )
    _print_response(response)


def cmd_create_tag(args: argparse.Namespace) -> None:
    response = httpx.post(
        f"{args.base_url}/tag",
        json={"name": args.name},
        headers={"X-User-Id": args.user_id},
        timeout=_TIMEOUT,
    )
    _print_response(response)


def cmd_tag_note(args: argparse.Namespace) -> None:
    body = {"tag_id": args.tag_id} if args.tag_id else {"name": args.name}
    response = httpx.post(
        f"{args.base_url}/notebook/{args.notebook_id}/note/{args.note_id}/tag",
        json=body,
        headers={"X-User-Id": args.user_id},
        timeout=_TIMEOUT,
    )
    _print_response(response)


def cmd_untag_note(args: argparse.Namespace) -> None:
    response = httpx.delete(
        f"{args.base_url}/notebook/{args.notebook_id}/note/{args.note_id}/tag/{args.tag_id}",
        headers={"X-User-Id": args.user_id},
        timeout=_TIMEOUT,
    )
    _print_response(response)


def cmd_create_node(args: argparse.Namespace) -> None:
    body: dict[str, str] = {"payload": args.payload}
    if args.after_node_id:
        body["after_node_id"] = args.after_node_id
    if args.before_node_id:
        body["before_node_id"] = args.before_node_id
    response = httpx.post(
        f"{args.base_url}/notebook/{args.notebook_id}/note/{args.note_id}/node",
        json=body,
        headers={"X-User-Id": args.user_id},
        timeout=_TIMEOUT,
    )
    _print_response(response)


def cmd_update_node(args: argparse.Namespace) -> None:
    response = httpx.patch(
        f"{args.base_url}/notebook/{args.notebook_id}/note/{args.note_id}/node/{args.node_id}",
        json={
            "type": "update",
            "payload": args.payload,
            "expected_version": args.expected_version,
        },
        timeout=_TIMEOUT,
    )
    _print_response(response)


def cmd_merge_node(args: argparse.Namespace) -> None:
    response = httpx.patch(
        f"{args.base_url}/notebook/{args.notebook_id}/note/{args.note_id}/node/{args.node_id}",
        json={
            "type": "merge",
            "source_node_id": args.source_node_id,
            "expected_version": args.expected_version,
            "source_expected_version": args.source_expected_version,
        },
        timeout=_TIMEOUT,
    )
    _print_response(response)


def cmd_split_node(args: argparse.Namespace) -> None:
    response = httpx.post(
        f"{args.base_url}/notebook/{args.notebook_id}/note/{args.note_id}/node/{args.node_id}/split",
        json={
            "offset": args.offset,
            "expected_version": args.expected_version,
        },
        headers={"X-User-Id": args.user_id},
        timeout=_TIMEOUT,
    )
    _print_response(response)


def cmd_delete_node(args: argparse.Namespace) -> None:
    response = httpx.delete(
        f"{args.base_url}/notebook/{args.notebook_id}/note/{args.note_id}/node/{args.node_id}",
        timeout=_TIMEOUT,
    )
    _print_response(response)


def _bearer_headers(user_id: str) -> dict[str, str]:
    """Sign an access token for `user_id` with this machine's `JWT_SECRET`.

    For a local server sharing the secret, as in development.
    """
    from assistant.auth.service import create_access_token  # noqa: PLC0415

    return {"Authorization": f"Bearer {create_access_token(uuid.UUID(user_id))}"}


def cmd_add_link(args: argparse.Namespace) -> None:
    response = httpx.post(
        f"{args.base_url}/reading/link",
        json={"url": args.url, "user_notes": args.notes, "tags": args.tag},
        headers=_bearer_headers(args.user_id),
        timeout=_TIMEOUT,
    )
    _print_response(response)


def cmd_list_links(args: argparse.Namespace) -> None:
    params: dict[str, str | int] = {"state": args.state, "limit": args.limit}
    if args.category_id:
        params["category_id"] = args.category_id
    if args.unfiled:
        params["unfiled"] = "true"
    if args.cursor:
        params["cursor"] = args.cursor
    response = httpx.get(
        f"{args.base_url}/reading/link",
        params=params,
        headers=_bearer_headers(args.user_id),
        timeout=_TIMEOUT,
    )
    _print_response(response)


def _register_user_commands(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    p = subparsers.add_parser("create-user")
    p.add_argument("--email", required=True)
    p.add_argument("--firstname", required=True)
    p.add_argument("--lastname", required=True)
    p.add_argument("--invite-quota", type=int, default=None)
    p.add_argument("--invite-id", default=None)
    p.set_defaults(func=cmd_create_user)

    p = subparsers.add_parser("get-user")
    p.add_argument("uid")
    p.set_defaults(func=cmd_get_user)

    p = subparsers.add_parser("update-user")
    p.add_argument("uid")
    p.add_argument("--email")
    p.add_argument("--firstname")
    p.add_argument("--lastname")
    p.set_defaults(func=cmd_update_user)


def _register_notebook_commands(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    p = subparsers.add_parser("create-notebook")
    p.add_argument("--name", required=True)
    p.add_argument("--user-id", required=True)
    p.set_defaults(func=cmd_create_notebook)

    p = subparsers.add_parser("list-notebooks")
    p.add_argument("--user-id", required=True)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_list_notebooks)

    p = subparsers.add_parser("get-notebook")
    p.add_argument("notebook_id")
    p.set_defaults(func=cmd_get_notebook)

    p = subparsers.add_parser("delete-notebook")
    p.add_argument("notebook_id")
    p.set_defaults(func=cmd_delete_notebook)


def _register_note_commands(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    p = subparsers.add_parser("create-note")
    p.add_argument("--notebook-id", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--user-id", required=True)
    p.set_defaults(func=cmd_create_note)

    p = subparsers.add_parser("list-notes")
    p.add_argument("--notebook-id", required=True)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_list_notes)

    p = subparsers.add_parser("get-note")
    p.add_argument("--notebook-id", required=True)
    p.add_argument("--note-id", required=True)
    p.set_defaults(func=cmd_get_note)

    p = subparsers.add_parser("delete-note")
    p.add_argument("--notebook-id", required=True)
    p.add_argument("--note-id", required=True)
    p.set_defaults(func=cmd_delete_note)


def _register_tag_commands(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    p = subparsers.add_parser("list-tags")
    p.add_argument("--user-id", required=True)
    p.set_defaults(func=cmd_list_tags)

    p = subparsers.add_parser("create-tag")
    p.add_argument("--name", required=True)
    p.add_argument("--user-id", required=True)
    p.set_defaults(func=cmd_create_tag)

    p = subparsers.add_parser("tag-note", help="Tag a note by tag id or by name")
    p.add_argument("--notebook-id", required=True)
    p.add_argument("--note-id", required=True)
    p.add_argument("--user-id", required=True)
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--tag-id")
    target.add_argument("--name", help="Created on the fly if missing")
    p.set_defaults(func=cmd_tag_note)

    p = subparsers.add_parser("untag-note")
    p.add_argument("--notebook-id", required=True)
    p.add_argument("--note-id", required=True)
    p.add_argument("--tag-id", required=True)
    p.add_argument("--user-id", required=True)
    p.set_defaults(func=cmd_untag_note)


def _register_reading_commands(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    p = subparsers.add_parser("add-link", help="Save a link to the reading list")
    p.add_argument("--url", required=True)
    p.add_argument("--user-id", required=True)
    p.add_argument("--notes", help="Your notes on the link")
    p.add_argument(
        "--tag",
        action="append",
        default=[],
        help="A tag, created if you don't have it (repeatable)",
    )
    p.set_defaults(func=cmd_add_link)

    p = subparsers.add_parser("list-links", help="List reading links of one state")
    p.add_argument("--user-id", required=True)
    p.add_argument(
        "--state", choices=["to_read", "discarded", "promoted"], default="to_read"
    )
    category = p.add_mutually_exclusive_group()
    category.add_argument("--category-id")
    category.add_argument("--unfiled", action="store_true")
    p.add_argument("--cursor", help="next_cursor of the previous page")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_list_links)


def _register_node_commands(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    p = subparsers.add_parser("create-node")
    p.add_argument("--notebook-id", required=True)
    p.add_argument("--note-id", required=True)
    p.add_argument("--payload", required=True)
    p.add_argument("--user-id", required=True)
    p.add_argument("--after-node-id")
    p.add_argument("--before-node-id")
    p.set_defaults(func=cmd_create_node)

    p = subparsers.add_parser("update-node")
    p.add_argument("--notebook-id", required=True)
    p.add_argument("--note-id", required=True)
    p.add_argument("--node-id", required=True)
    p.add_argument("--payload", required=True)
    p.add_argument("--expected-version", type=int, required=True)
    p.set_defaults(func=cmd_update_node)

    p = subparsers.add_parser("merge-node")
    p.add_argument("--notebook-id", required=True)
    p.add_argument("--note-id", required=True)
    p.add_argument("--node-id", required=True, help="Target node (survives)")
    p.add_argument("--source-node-id", required=True, help="Source node (absorbed)")
    p.add_argument("--expected-version", type=int, required=True)
    p.add_argument("--source-expected-version", type=int, required=True)
    p.set_defaults(func=cmd_merge_node)

    p = subparsers.add_parser("split-node")
    p.add_argument("--notebook-id", required=True)
    p.add_argument("--note-id", required=True)
    p.add_argument("--node-id", required=True)
    p.add_argument("--offset", type=int, required=True)
    p.add_argument("--expected-version", type=int, required=True)
    p.add_argument("--user-id", required=True)
    p.set_defaults(func=cmd_split_node)

    p = subparsers.add_parser("delete-node")
    p.add_argument("--notebook-id", required=True)
    p.add_argument("--note-id", required=True)
    p.add_argument("--node-id", required=True)
    p.set_defaults(func=cmd_delete_node)


def main() -> int:
    """Run the API client CLI."""
    parser = argparse.ArgumentParser(
        description="Assistant API client",
    )
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help=f"API base URL (default: {DEFAULT_BASE_URL})",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    _register_user_commands(subparsers)
    _register_notebook_commands(subparsers)
    _register_note_commands(subparsers)
    _register_tag_commands(subparsers)
    _register_node_commands(subparsers)
    _register_reading_commands(subparsers)

    p = subparsers.add_parser("search")
    p.add_argument("--q", required=True, help="Search string, e.g. 'berlin tag:travel'")
    p.add_argument("--user-id", required=True)
    p.add_argument("--sort", choices=["relevance", "updated"])
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_search)

    args = parser.parse_args()
    args.func(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
