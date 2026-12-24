"""Idempotent provisioning script for BloodBridge's 9 Amazon DynamoDB tables.

Usage (uses IAM role or local AWS CLI profile — never hardcode keys):
    AWS_REGION=ap-south-1 DYNAMODB_TABLE_PREFIX=bloodbridge_ python deploy/dynamodb/create_tables.py
"""

from __future__ import annotations

import os
import boto3
from botocore.exceptions import ClientError

REGION = os.getenv("AWS_REGION", "ap-south-1")
PREFIX = os.getenv("DYNAMODB_TABLE_PREFIX", "bloodbridge_")


def _gsi(name: str, pk: str, sk: str | None = None) -> dict:
    keys = [{"AttributeName": pk, "KeyType": "HASH"}]
    if sk:
        keys.append({"AttributeName": sk, "KeyType": "RANGE"})
    return {
        "IndexName": name,
        "KeySchema": keys,
        "Projection": {"ProjectionType": "ALL"},
    }


TABLE_SPECS = [
    {
        "name": "users",
        "attrs": [("user_id", "S"), ("email", "S"), ("phone_e164", "S"), ("google_sub", "S"), ("role", "S"), ("created_at", "S")],
        "key": [("user_id", "HASH")],
        "gsis": [
            _gsi("email-index", "email"),
            _gsi("phone-index", "phone_e164"),
            _gsi("google_sub-index", "google_sub"),
            _gsi("role-created-index", "role", "created_at"),
        ],
    },
    {
        "name": "donor_profiles",
        "attrs": [("user_id", "S"), ("blood_group", "S"), ("avail_geo_key", "S"), ("card_token", "S")],
        "key": [("user_id", "HASH")],
        "gsis": [
            _gsi("blood_group-avail-index", "blood_group", "avail_geo_key"),
            _gsi("card_token-index", "card_token"),
        ],
    },
    {
        "name": "otp_codes",
        "attrs": [("destination", "S"), ("purpose", "S")],
        "key": [("destination", "HASH"), ("purpose", "RANGE")],
        "ttl": "expires_at",
    },
    {
        "name": "requests",
        "attrs": [("request_id", "S"), ("status", "S"), ("created_at", "S"), ("requester_id", "S"), ("blood_group", "S")],
        "key": [("request_id", "HASH")],
        "gsis": [
            _gsi("status-created-index", "status", "created_at"),
            _gsi("requester-created-index", "requester_id", "created_at"),
            _gsi("group-status-index", "blood_group", "created_at"),
        ],
        "stream": True,
    },
    {
        "name": "request_matches",
        "attrs": [("request_id", "S"), ("donor_id", "S"), ("status_updated_key", "S")],
        "key": [("request_id", "HASH"), ("donor_id", "RANGE")],
        "gsis": [_gsi("donor-status-index", "donor_id", "status_updated_key")],
    },
    {
        "name": "inventory",
        "attrs": [("unit_id", "S"), ("group_component", "S"), ("expiry_date", "S"), ("status", "S")],
        "key": [("unit_id", "HASH")],
        "gsis": [
            _gsi("group_component-expiry-index", "group_component", "expiry_date"),
            _gsi("status-expiry-index", "status", "expiry_date"),
        ],
        "stream": True,
    },
    {
        "name": "donations",
        "attrs": [("appointment_id", "S"), ("donor_id", "S"), ("scheduled_at", "S"), ("scheduled_date", "S"), ("status", "S")],
        "key": [("appointment_id", "HASH")],
        "gsis": [
            _gsi("donor-date-index", "donor_id", "scheduled_at"),
            _gsi("date-status-index", "scheduled_date", "status"),
        ],
    },
    {
        "name": "settings",
        "attrs": [("setting_key", "S")],
        "key": [("setting_key", "HASH")],
    },
    {
        "name": "audit_logs",
        "attrs": [("log_date", "S"), ("ts_event_id", "S"), ("actor_id", "S")],
        "key": [("log_date", "HASH"), ("ts_event_id", "RANGE")],
        "gsis": [_gsi("actor-ts-index", "actor_id", "ts_event_id")],
        "ttl": "expires_at",
    },
]


def main() -> None:
    ddb = boto3.client("dynamodb", region_name=REGION)
    for spec in TABLE_SPECS:
        table_name = f"{PREFIX}{spec['name']}"
        kwargs = {
            "TableName": table_name,
            "BillingMode": "PAY_PER_REQUEST",
            "AttributeDefinitions": [
                {"AttributeName": a, "AttributeType": t} for a, t in spec["attrs"]
            ],
            "KeySchema": [{"AttributeName": k, "KeyType": kt} for k, kt in spec["key"]],
        }
        if spec.get("gsis"):
            kwargs["GlobalSecondaryIndexes"] = spec["gsis"]
        if spec.get("stream"):
            kwargs["StreamSpecification"] = {
                "StreamEnabled": True,
                "StreamViewType": "NEW_AND_OLD_IMAGES",
            }
        try:
            ddb.create_table(**kwargs)
            print(f"Creating {table_name}...")
            waiter = ddb.get_waiter("table_exists")
            waiter.wait(TableName=table_name)
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ResourceInUseException":
                print(f"Already exists: {table_name}")
            else:
                raise

        if spec.get("ttl"):
            try:
                ddb.update_time_to_live(
                    TableName=table_name,
                    TimeToLiveSpecification={"Enabled": True, "AttributeName": spec["ttl"]},
                )
                print(f"TTL enabled on {table_name}.{spec['ttl']}")
            except ClientError:
                pass


if __name__ == "__main__":
    main()
