#!/usr/bin/env python3
"""Small owner-only CLI for licences, plans and discount codes.

Credentials come from a file or environment variables. No key is hard-coded.
The SQL migration must be applied before these commands can work.
"""

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from client.orbit import plans  # noqa: E402


class AdminError(Exception):
    """A safe error shown to the owner without printing a secret key."""


def _credential_file(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise AdminError(f"Cannot read key file: {exc}") from exc
    stripped = text.strip()
    if not stripped:
        raise AdminError("Key file is empty.")
    try:
        data = json.loads(stripped)
    except ValueError:
        data = {}
        for line in stripped.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            data[key.strip()] = value.strip().strip("'\"")
    if not isinstance(data, dict):
        raise AdminError("Key file must hold a JSON object or KEY=value lines.")
    return {str(key).upper(): value for key, value in data.items()}


def load_credentials(env=None, key_file=None, url=None):
    """Return ``(supabase_url, service_key)`` from a file or environment."""
    env = os.environ if env is None else env
    file_data = _credential_file(key_file) if key_file else {}
    env_data = {str(key).upper(): value for key, value in env.items()}
    resolved_url = (
        url
        or file_data.get("SUPABASE_URL")
        or env_data.get("SUPABASE_URL")
        or env_data.get("SUPABASE_PROJECT_URL")
    )
    key = None
    for name in (
        "SUPABASE_SERVICE_ROLE_KEY",
        "SUPABASE_SERVICE_KEY",
        "SERVICE_ROLE_KEY",
        "SUPABASE_KEY",
    ):
        key = file_data.get(name) or env_data.get(name)
        if key:
            break
    resolved_url = str(resolved_url or "").strip()
    key = str(key or "").strip()
    if not resolved_url or not key:
        raise AdminError(
            "Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY (or pass --key-file)."
        )
    if not resolved_url.lower().startswith("https://"):
        raise AdminError("SUPABASE_URL must start with https://.")
    return resolved_url, key


def _common_options(parser):
    parser.add_argument(
        "--url",
        default=argparse.SUPPRESS,
        help="Supabase project URL (otherwise SUPABASE_URL or key file).",
    )
    parser.add_argument(
        "--key-file",
        default=argparse.SUPPRESS,
        help="JSON or KEY=value file with SUPABASE_URL and a service key.",
    )


def build_parser():
    parser = argparse.ArgumentParser(
        description=(
            "Manage OrbitAutoPilot licences and discount codes. "
            "Use a privileged Supabase key from the environment or --key-file."
        )
    )
    _common_options(parser)
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create-licence", help="Create one licence row.")
    _common_options(create)
    create.add_argument("--username", required=True, help="GlobalExam app username.")
    create.add_argument("--password", required=True, help="Login password.")
    create.add_argument("--license-key", required=True, help="Licence key.")
    create.add_argument("--plan", required=True, choices=plans.PLAN_ORDER)
    create.add_argument("--start", default=None, help="Start date YYYY-MM-DD (default today).")
    create.add_argument(
        "--end",
        default=None,
        help="End date YYYY-MM-DD. Required for exam; optional for week/month.",
    )
    create.add_argument(
        "--device-limit",
        type=int,
        default=3,
        help="Device slots, 1 to 5 (default 3).",
    )
    create.add_argument("--ge-email", default="", help="GlobalExam account email.")

    extend = sub.add_parser("extend-licence", help="Move a licence end date.")
    _common_options(extend)
    extend.add_argument("--license-key", required=True)
    extend.add_argument("--end", required=True, help="New end date YYYY-MM-DD.")

    block = sub.add_parser("block-licence", help="Block a licence.")
    _common_options(block)
    block.add_argument("--license-key", required=True)

    unblock = sub.add_parser("unblock-licence", help="Make a licence active again.")
    _common_options(unblock)
    unblock.add_argument("--license-key", required=True)

    set_plan = sub.add_parser("set-plan", help="Change one licence plan.")
    _common_options(set_plan)
    set_plan.add_argument("--license-key", required=True)
    set_plan.add_argument("--plan", required=True, choices=plans.PLAN_ORDER)

    set_slots = sub.add_parser("set-device-slots", help="Set the device slots of a licence.")
    _common_options(set_slots)
    set_slots.add_argument("--license-key", required=True)
    set_slots.add_argument("--limit", type=int, required=True, help="1 or more.")

    code = sub.add_parser("create-code", help="Create a discount code.")
    _common_options(code)
    code.add_argument("--code", required=True)
    code.add_argument("--percent", type=int, required=True, help="1 to 100.")
    code.add_argument("--max-uses", type=int, required=True, help="Total uses allowed.")
    code.add_argument("--expires", required=True, help="Expiry date YYYY-MM-DD.")
    code.add_argument("--inactive", action="store_true", help="Create disabled.")

    list_licences = sub.add_parser("list-licences", help="List licences.")
    _common_options(list_licences)
    list_codes = sub.add_parser("list-codes", help="List discount codes.")
    _common_options(list_codes)

    list_accounts = sub.add_parser(
        "list-account-requests", help="List account requests for owner review."
    )
    _common_options(list_accounts)

    approve = sub.add_parser("approve-account", help="Accept one pending account request.")
    _common_options(approve)
    approve.add_argument("--request-id", type=int, required=True)
    approve.add_argument("--license-key", default=None, help="Override the requested key.")
    approve.add_argument("--plan", choices=plans.PLAN_ORDER, default=None)
    approve.add_argument("--start", default=None, help="Start date YYYY-MM-DD.")
    approve.add_argument("--end", default=None, help="End date YYYY-MM-DD.")
    approve.add_argument("--note", default="")
    approve.add_argument("--decided-by", default=None)

    for name, help_text in (
        ("refuse-account", "Refuse one pending account request."),
        ("block-account", "Block an account request or approved account."),
    ):
        parser_cmd = sub.add_parser(name, help=help_text)
        _common_options(parser_cmd)
        parser_cmd.add_argument("--request-id", type=int, required=True)
        parser_cmd.add_argument("--note", default="")
        parser_cmd.add_argument("--decided-by", default=None)
    device_code = sub.add_parser(
        "create-device-code",
        help="Create a one-time approval code for a new computer.",
    )
    _common_options(device_code)
    device_code.add_argument("--license-key", required=True)
    device_code.add_argument(
        "--hwid", required=True, help="Machine code shown in the app."
    )
    device_code.add_argument(
        "--hours", type=int, default=24, help="Hours before the code expires (default 24)."
    )

    list_devices = sub.add_parser("list-devices", help="List the computers on a licence.")
    _common_options(list_devices)
    list_devices.add_argument("--license-key", required=True)

    remove_device = sub.add_parser(
        "remove-device", help="Free a device slot by removing one computer."
    )
    _common_options(remove_device)
    remove_device.add_argument("--license-key", required=True)
    remove_device.add_argument("--hwid", required=True, help="Machine code to remove.")

    set_limit = sub.add_parser(
        "set-device-limit", help="Set the device slots of one licence (1 to 5)."
    )
    _common_options(set_limit)
    set_limit.add_argument("--license-key", required=True)
    set_limit.add_argument("--limit", type=int, required=True, help="1 to 5.")
    return parser


def parse_args(argv=None):
    return build_parser().parse_args(argv)


def _required_date(value, label):
    parsed = plans.parse_date(value)
    if parsed is None:
        raise AdminError(f"{label} must be a date like 2026-12-31.")
    return parsed


def build_rpc(args):
    """Return ``(rpc_name, params)`` for one parsed command."""
    command = args.command
    if command == "create-licence":
        start = _required_date(args.start, "--start") if args.start else date.today()
        plan = plans.normalise_plan(args.plan)
        if plan is None:
            raise AdminError("Plan must be week, month or exam.")
        end = _required_date(args.end, "--end") if args.end else plans.plan_end_date(plan, start)
        if end is None:
            raise AdminError("--end is required for the exam plan.")
        if end < start:
            raise AdminError("--end cannot be before --start.")
        if not 1 <= args.device_limit <= 5:
            raise AdminError("--device-limit must be between 1 and 5.")
        return "admin_create_licence", {
            "p_username": args.username.strip(),
            "p_password": args.password,
            "p_license_key": args.license_key.strip(),
            "p_plan": plan,
            "p_start_date": start.isoformat(),
            "p_end_date": end.isoformat(),
            "p_device_limit": int(args.device_limit),
            "p_ge_email": (args.ge_email or "").strip() or None,
        }
    if command == "extend-licence":
        end = _required_date(args.end, "--end")
        return "admin_extend_licence", {
            "p_license_key": args.license_key.strip(),
            "p_end_date": end.isoformat(),
        }
    if command in ("block-licence", "unblock-licence"):
        status = "blocked" if command == "block-licence" else "active"
        return "admin_set_licence_status", {
            "p_license_key": args.license_key.strip(),
            "p_status": status,
        }
    if command == "set-plan":
        plan = plans.normalise_plan(args.plan)
        if plan is None:
            raise AdminError("Plan must be week, month or exam.")
        return "admin_set_plan", {
            "p_license_key": args.license_key.strip(),
            "p_plan": plan,
        }
    if command == "set-device-slots":
        if args.limit < 1:
            raise AdminError("--limit must be at least 1.")
        return "admin_set_device_limit", {
            "p_license_key": args.license_key.strip(),
            "p_device_limit": int(args.limit),
        }
    if command == "create-code":
        code = args.code.strip().upper()
        if not code:
            raise AdminError("--code cannot be empty.")
        if not 1 <= args.percent <= 100:
            raise AdminError("--percent must be between 1 and 100.")
        if args.max_uses < 1:
            raise AdminError("--max-uses must be at least 1.")
        expires = _required_date(args.expires, "--expires")
        return "admin_create_discount_code", {
            "p_code": code,
            "p_percent": int(args.percent),
            "p_max_uses": int(args.max_uses),
            "p_expires_at": expires.isoformat(),
            "p_active": not bool(args.inactive),
        }
    if command == "list-licences":
        return "admin_list_licences", {}
    if command == "list-codes":
        return "admin_list_discount_codes", {}
    if command == "list-account-requests":
        return "admin_list_account_requests", {}
    if command in ("approve-account", "refuse-account", "block-account"):
        if args.request_id is None or args.request_id < 1:
            raise AdminError("--request-id must be a positive number.")
        decision = {
            "approve-account": "approved",
            "refuse-account": "refused",
            "block-account": "blocked",
        }[command]
        params = {
            "p_request_id": int(args.request_id),
            "p_decision": decision,
            "p_license_key": None,
            "p_plan": None,
            "p_start_date": None,
            "p_end_date": None,
            "p_note": (getattr(args, "note", "") or "").strip(),
            "p_decided_by": (getattr(args, "decided_by", None) or None),
        }
        if decision == "approved":
            license_key = (getattr(args, "license_key", None) or "").strip()
            if license_key:
                params["p_license_key"] = license_key
            if getattr(args, "plan", None):
                plan = plans.normalise_plan(args.plan)
                if plan is None:
                    raise AdminError("Plan must be week, month or exam.")
                params["p_plan"] = plan
            if getattr(args, "start", None):
                params["p_start_date"] = _required_date(args.start, "--start").isoformat()
            if getattr(args, "end", None):
                params["p_end_date"] = _required_date(args.end, "--end").isoformat()
        return "decide_account", params
    if command == "create-device-code":
        hwid = args.hwid.strip()
        if not hwid:
            raise AdminError("--hwid cannot be empty.")
        if not 1 <= args.hours <= 168:
            raise AdminError("--hours must be between 1 and 168.")
        return "admin_create_device_code", {
            "p_license_key": args.license_key.strip(),
            "p_hwid": hwid,
            "p_hours": int(args.hours),
        }
    if command == "list-devices":
        return "admin_list_licence_devices", {
            "p_license_key": args.license_key.strip(),
        }
    if command == "remove-device":
        return "admin_remove_licence_device", {
            "p_license_key": args.license_key.strip(),
            "p_hwid": args.hwid.strip(),
        }
    if command == "set-device-limit":
        if not 1 <= args.limit <= 5:
            raise AdminError("--limit must be between 1 and 5.")
        return "admin_set_device_limit", {
            "p_license_key": args.license_key.strip(),
            "p_device_limit": int(args.limit),
        }
    raise AdminError(f"Unknown command: {command}")


def _value(args, name):
    return getattr(args, name, None)


def execute(args, env=None, client_factory=None):
    url, key = load_credentials(
        env=env,
        key_file=_value(args, "key_file"),
        url=_value(args, "url"),
    )
    name, params = build_rpc(args)
    if client_factory is None:
        try:
            from supabase import create_client
        except Exception as exc:
            raise AdminError("The supabase package is not installed.") from exc
        client_factory = create_client
    try:
        client = client_factory(url, key)
        response = client.rpc(name, params).execute()
        data = getattr(response, "data", response)
    except Exception as exc:
        raise AdminError(f"Request failed: {exc}") from exc
    if isinstance(data, (dict, list)):
        print(json.dumps(data, indent=2, sort_keys=True, default=str))
        if isinstance(data, dict) and data.get("ok") is False:
            return 1
        return 0
    print(data)
    return 0


def main(argv=None, env=None, client_factory=None):
    args = parse_args(argv)
    try:
        return execute(args, env=env, client_factory=client_factory)
    except AdminError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
