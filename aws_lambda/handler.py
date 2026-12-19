"""WarmRoute AWS Lambda API backed by DynamoDB.

Implements the same /api routes used by the local WarmRoute frontend.
The Lambda runtime provides boto3; no third-party package is required.
"""

import base64
import json
import os
import uuid
from datetime import datetime, timezone

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import ClientError

TABLE_NAME = os.environ["WARMROUTE_TABLE"]
table = boto3.resource("dynamodb").Table(TABLE_NAME)
client = table.meta.client

URGENCY_SCORE = {"Critical": 100, "High": 75, "Medium": 50, "Low": 25}
URGENCY_ORDER = {"Critical": 1, "High": 2, "Medium": 3, "Low": 4}
STATUS_ORDER = {"Open": 1, "Claimed": 2, "Picked up": 3, "Delivered": 4}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": {
            "content-type": "application/json; charset=utf-8",
            "access-control-allow-origin": "*",
            "access-control-allow-headers": "content-type",
            "access-control-allow-methods": "GET,POST,OPTIONS",
        },
        "body": json.dumps(body),
    }


def request_parts(event):
    request_context = event.get("requestContext") or {}
    http_context = request_context.get("http") or {}
    method = (http_context.get("method") or event.get("httpMethod") or "GET").upper()
    path = event.get("rawPath") or event.get("path") or "/"

    # Named HTTP API stages can appear as a prefix in the incoming path.
    stage = request_context.get("stage")
    if stage and stage != "$default" and path.startswith(f"/{stage}/"):
        path = path[len(stage) + 1 :]
    elif stage and stage != "$default" and path == f"/{stage}":
        path = "/"

    if path != "/":
        path = path.rstrip("/")
    return method, path


def request_body(event):
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    parsed = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(parsed, dict):
        raise ValueError("Request body must be a JSON object.")
    return parsed


def scan_kind(kind):
    items = []
    kwargs = {"FilterExpression": Attr("kind").eq(kind)}
    while True:
        result = table.scan(**kwargs)
        items.extend(result.get("Items", []))
        last_key = result.get("LastEvaluatedKey")
        if not last_key:
            break
        kwargs["ExclusiveStartKey"] = last_key
    return items


def get_record(pk):
    result = table.get_item(Key={"pk": pk, "sk": "META"}, ConsistentRead=True)
    return result.get("Item")


def create_donation(data):
    donor = str(data.get("donor", "")).strip()
    item_name = str(data.get("item", "")).strip()
    location = str(data.get("location", "")).strip()
    quantity = int(data.get("quantity", 0))
    if not donor or not item_name or not location or quantity < 1 or quantity > 100000:
        return response(400, {"error": "Enter donor, item, location and a quantity above zero."})

    donation_id = "d-" + uuid.uuid4().hex[:8]
    record = {
        "pk": "donation#" + donation_id,
        "sk": "META",
        "kind": "donation",
        "donor": donor,
        "item": item_name,
        "quantity": quantity,
        "available": quantity,
        "reserved": 0,
        "location": location,
        "created_at": now(),
    }
    table.put_item(Item=record, ConditionExpression="attribute_not_exists(pk)")
    return response(201, {"id": donation_id, "message": "Donation added."})


def create_shelter(data):
    name = str(data.get("name", "")).strip()
    item_name = str(data.get("item", "")).strip()
    location = str(data.get("location", "")).strip()
    needed = int(data.get("needed", 0))
    urgency = str(data.get("urgency", "Medium"))
    if (
        not name
        or not item_name
        or not location
        or needed < 1
        or needed > 100000
        or urgency not in URGENCY_SCORE
    ):
        return response(400, {"error": "Enter valid shelter details and need."})

    shelter_id = "s-" + uuid.uuid4().hex[:8]
    record = {
        "pk": "shelter#" + shelter_id,
        "sk": "META",
        "kind": "shelter",
        "name": name,
        "item": item_name,
        "needed": needed,
        "available_need": needed,
        "reserved_need": 0,
        "location": location,
        "urgency": urgency,
        "created_at": now(),
    }
    table.put_item(Item=record, ConditionExpression="attribute_not_exists(pk)")
    return response(201, {"id": shelter_id, "message": "Shelter need added."})


def generate_matches():
    donations = scan_kind("donation")
    shelters = scan_kind("shelter")

    shelters.sort(key=lambda row: (URGENCY_ORDER.get(row.get("urgency"), 4), row.get("created_at", "")))
    created = []

    for shelter in shelters:
        shelter_pk = shelter["pk"]
        remaining_need = max(0, int(shelter.get("available_need", shelter.get("needed", 0))))
        if remaining_need <= 0:
            continue

        matching_donations = [d for d in donations if d.get("item") == shelter.get("item") and int(d.get("quantity", 0)) > 0]
        matching_donations.sort(
            key=lambda d: (
                0 if str(d.get("location", "")).strip().casefold() == str(shelter.get("location", "")).strip().casefold() else 1,
                d.get("created_at", ""),
            )
        )

        for donation in matching_donations:
            if remaining_need <= 0:
                break

            donation_pk = donation["pk"]
            free_stock = max(0, int(donation.get("available", donation.get("quantity", 0))))
            if free_stock <= 0:
                continue

            quantity = min(remaining_need, free_stock)
            same_area = str(donation.get("location", "")).strip().casefold() == str(shelter.get("location", "")).strip().casefold()
            score = min(100, URGENCY_SCORE.get(shelter.get("urgency"), 25) + (15 if same_area else 0))
            reason = f"{shelter.get('urgency', 'Low')} urgency; " + (
                "same-area collection point" if same_area else "matching item available; location needs volunteer confirmation"
            )
            task_id = "t-" + uuid.uuid4().hex[:8]
            timestamp = now()
            task_record = {
                "pk": "task#" + task_id,
                "sk": "META",
                "kind": "task",
                "donation_pk": donation_pk,
                "shelter_pk": shelter_pk,
                "item": shelter["item"],
                "quantity": quantity,
                "score": score,
                "reason": reason,
                "status": "Open",
                "created_at": timestamp,
                "updated_at": timestamp,
            }

            # Reserve stock and create its task atomically, preventing duplicate allocations.
            try:
                client.transact_write_items(
                    TransactItems=[
                        {
                            "Update": {
                                "TableName": TABLE_NAME,
                                "Key": {"pk": {"S": donation_pk}, "sk": {"S": "META"}},
                                "UpdateExpression": "SET available = available - :q, reserved = reserved + :q",
                                "ConditionExpression": "available >= :q",
                                "ExpressionAttributeValues": {":q": {"N": str(quantity)}},
                            }
                        },
                        {
                            "Update": {
                                "TableName": TABLE_NAME,
                                "Key": {"pk": {"S": shelter_pk}, "sk": {"S": "META"}},
                                "UpdateExpression": "SET available_need = available_need - :q, reserved_need = reserved_need + :q",
                                "ConditionExpression": "available_need >= :q",
                                "ExpressionAttributeValues": {":q": {"N": str(quantity)}},
                            }
                        },
                        {
                            "Put": {
                                "TableName": TABLE_NAME,
                                "Item": {
                                    "pk": {"S": task_record["pk"]},
                                    "sk": {"S": "META"},
                                    "kind": {"S": "task"},
                                    "donation_pk": {"S": donation_pk},
                                    "shelter_pk": {"S": shelter_pk},
                                    "item": {"S": task_record["item"]},
                                    "quantity": {"N": str(quantity)},
                                    "score": {"N": str(score)},
                                    "reason": {"S": reason},
                                    "status": {"S": "Open"},
                                    "created_at": {"S": timestamp},
                                    "updated_at": {"S": timestamp},
                                },
                                "ConditionExpression": "attribute_not_exists(pk)",
                            }
                        },
                    ]
                )
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") == "TransactionCanceledException":
                    continue
                raise

            created.append(
                {
                    "id": task_id,
                    "shelter": shelter.get("name"),
                    "donor": donation.get("donor"),
                    "item": shelter.get("item"),
                    "quantity": quantity,
                    "score": score,
                    "reason": reason,
                }
            )
            donation["available"] = free_stock - quantity
            shelter["available_need"] = remaining_need - quantity
            remaining_need -= quantity

    return created


def list_tasks():
    tasks = scan_kind("task")
    donations = {row["pk"]: row for row in scan_kind("donation")}
    shelters = {row["pk"]: row for row in scan_kind("shelter")}
    output = []

    for task in tasks:
        donation = donations.get(task.get("donation_pk"), {})
        shelter = shelters.get(task.get("shelter_pk"), {})
        output.append(
            {
                "id": task.get("pk", "").removeprefix("task#"),
                "donation_id": task.get("donation_pk", "").removeprefix("donation#"),
                "shelter_id": task.get("shelter_pk", "").removeprefix("shelter#"),
                "item": task.get("item"),
                "quantity": int(task.get("quantity", 0)),
                "score": int(task.get("score", 0)),
                "reason": task.get("reason", ""),
                "status": task.get("status", "Open"),
                "volunteer": task.get("volunteer"),
                "created_at": task.get("created_at"),
                "updated_at": task.get("updated_at"),
                "donor": donation.get("donor", ""),
                "pickup_location": donation.get("location", ""),
                "shelter": shelter.get("name", ""),
                "shelter_location": shelter.get("location", ""),
                "urgency": shelter.get("urgency", "Low"),
            }
        )

    output.sort(key=lambda row: (STATUS_ORDER.get(row.get("status"), 5), -int(row.get("score", 0))))
    return output


def get_stats():
    donations = scan_kind("donation")
    shelters = scan_kind("shelter")
    tasks = scan_kind("task")
    available_items = sum(int(row.get("quantity", 0)) for row in donations)
    remaining_need = sum(int(row.get("needed", 0)) for row in shelters)
    distributed = sum(int(row.get("quantity", 0)) for row in tasks if row.get("status") == "Delivered")
    open_tasks = sum(1 for row in tasks if row.get("status") == "Open")
    in_progress = sum(1 for row in tasks if row.get("status") in {"Claimed", "Picked up"})
    return {
        "available_items": available_items,
        "remaining_need": remaining_need,
        "distributed": distributed,
        "open_tasks": open_tasks,
        "in_progress": in_progress,
        "shelters": len(shelters),
        "donation_entries": len(donations),
    }


def claim_task(task_id, data):
    volunteer = str(data.get("volunteer", "")).strip()
    if not volunteer:
        return response(400, {"error": "Enter the volunteer name."})

    task_pk = "task#" + task_id
    task = get_record(task_pk)
    if not task:
        return response(404, {"error": "Pickup task not found."})

    quantity = int(task.get("quantity", 0))
    donation_pk = task.get("donation_pk")
    timestamp = now()
    try:
        client.transact_write_items(
            TransactItems=[
                {
                    "Update": {
                        "TableName": TABLE_NAME,
                        "Key": {"pk": {"S": task_pk}, "sk": {"S": "META"}},
                        "UpdateExpression": "SET #st = :claimed, volunteer = :v, updated_at = :t",
                        "ConditionExpression": "#st = :open",
                        "ExpressionAttributeNames": {"#st": "status"},
                        "ExpressionAttributeValues": {
                            ":claimed": {"S": "Claimed"},
                            ":open": {"S": "Open"},
                            ":v": {"S": volunteer},
                            ":t": {"S": timestamp},
                        },
                    }
                },
                {
                    "Update": {
                        "TableName": TABLE_NAME,
                        "Key": {"pk": {"S": donation_pk}, "sk": {"S": "META"}},
                        "UpdateExpression": "SET quantity = quantity - :q, reserved = reserved - :q",
                        "ConditionExpression": "quantity >= :q AND reserved >= :q",
                        "ExpressionAttributeValues": {":q": {"N": str(quantity)}},
                    }
                },
            ]
        )
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "TransactionCanceledException":
            return response(409, {"error": "This task was already claimed or stock is no longer available. Refresh the task list."})
        raise

    return response(200, {"message": "Pickup successfully claimed.", "task_id": task_id})


def update_task_status(task_id, data):
    new_status = str(data.get("status", ""))
    task_pk = "task#" + task_id
    task = get_record(task_pk)
    if not task:
        return response(404, {"error": "Task not found."})

    current_status = task.get("status")
    allowed = {"Claimed": "Picked up", "Picked up": "Delivered"}
    if allowed.get(current_status) != new_status:
        return response(409, {"error": "Invalid status change."})

    timestamp = now()
    update_task = {
        "Update": {
            "TableName": TABLE_NAME,
            "Key": {"pk": {"S": task_pk}, "sk": {"S": "META"}},
            "UpdateExpression": "SET #st = :new_status, updated_at = :t",
            "ConditionExpression": "#st = :old_status",
            "ExpressionAttributeNames": {"#st": "status"},
            "ExpressionAttributeValues": {
                ":new_status": {"S": new_status},
                ":old_status": {"S": current_status},
                ":t": {"S": timestamp},
            },
        }
    }
    operations = [update_task]

    if new_status == "Delivered":
        quantity = int(task.get("quantity", 0))
        operations.append(
            {
                "Update": {
                    "TableName": TABLE_NAME,
                    "Key": {"pk": {"S": task["shelter_pk"]}, "sk": {"S": "META"}},
                    "UpdateExpression": "SET needed = needed - :q, reserved_need = reserved_need - :q",
                    "ConditionExpression": "needed >= :q AND reserved_need >= :q",
                    "ExpressionAttributeValues": {":q": {"N": str(quantity)}},
                }
            }
        )

    try:
        client.transact_write_items(TransactItems=operations)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "TransactionCanceledException":
            return response(409, {"error": "The task or shelter need changed. Refresh and try again."})
        raise

    return response(200, {"message": f"Task marked {new_status.lower()}."})


def lambda_handler(event, context):
    try:
        method, path = request_parts(event)
        if method == "OPTIONS":
            return response(204, {})
        if method == "GET":
            if path in {"/", "/api/health"}:
                return response(200, {"ok": True, "app": "WarmRoute"})
            if path == "/api/stats":
                return response(200, get_stats())
            if path == "/api/donations":
                rows = scan_kind("donation")
                rows.sort(key=lambda row: row.get("created_at", ""), reverse=True)
                return response(200, [
                    {"id": row["pk"].removeprefix("donation#"), "donor": row.get("donor"), "item": row.get("item"),
                     "quantity": int(row.get("quantity", 0)), "location": row.get("location"), "created_at": row.get("created_at")}
                    for row in rows
                ])
            if path == "/api/shelters":
                rows = scan_kind("shelter")
                rows.sort(key=lambda row: (URGENCY_ORDER.get(row.get("urgency"), 4), row.get("created_at", "")))
                return response(200, [
                    {"id": row["pk"].removeprefix("shelter#"), "name": row.get("name"), "item": row.get("item"),
                     "needed": int(row.get("needed", 0)), "location": row.get("location"), "urgency": row.get("urgency"),
                     "created_at": row.get("created_at")}
                    for row in rows
                ])
            if path == "/api/tasks":
                return response(200, list_tasks())
            return response(404, {"error": "Not found"})

        if method == "POST":
            data = request_body(event)
            if path == "/api/donations":
                return create_donation(data)
            if path == "/api/shelters":
                return create_shelter(data)
            if path == "/api/matches":
                return response(200, {"created": generate_matches()})
            parts = path.strip("/").split("/")
            if len(parts) == 4 and parts[0:2] == ["api", "tasks"] and parts[3] == "claim":
                return claim_task(parts[2], data)
            if len(parts) == 4 and parts[0:2] == ["api", "tasks"] and parts[3] == "status":
                return update_task_status(parts[2], data)
            return response(404, {"error": "Not found"})

        return response(405, {"error": "Method not allowed"})

    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        return response(400, {"error": str(exc) or "Invalid request."})
    except Exception as exc:
        print("[WarmRoute] ERROR", repr(exc))
        return response(500, {"error": "Unexpected server error."})
