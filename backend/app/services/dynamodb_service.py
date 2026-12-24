"""Unified Data Repository supporting Amazon DynamoDB (IAM role) and Local Demo Store."""

from __future__ import annotations

from decimal import Decimal

from app.services.local_store import LocalStore, TABLE_KEYS, seed_demo_data


def _to_dynamo(value):
    """Recursively convert floats to Decimal for boto3 DynamoDB compatibility."""
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: _to_dynamo(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_to_dynamo(v) for v in value]
    return value


def _from_dynamo(value):
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    if isinstance(value, dict):
        return {k: _from_dynamo(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_from_dynamo(v) for v in value]
    return value


class DynamoDBStore:
    """Production DynamoDB adapter using the EC2 IAM instance role (no hardcoded keys)."""

    def __init__(self, region: str = "ap-south-1", table_prefix: str = "bloodbridge_"):
        import boto3

        self.region = region
        self.table_prefix = table_prefix
        self._resource = boto3.resource("dynamodb", region_name=region)

    def _table(self, name: str):
        return self._resource.Table(f"{self.table_prefix}{name}")

    def _key(self, table: str, pk: str, sk: str | None = None) -> dict:
        pk_name, sk_name = TABLE_KEYS[table]
        key = {pk_name: pk}
        if sk_name:
            key[sk_name] = sk
        return key

    def put_item(self, table: str, item: dict) -> dict:
        self._table(table).put_item(Item=_to_dynamo(item))
        return dict(item)

    def get_item(self, table: str, pk: str, sk: str | None = None) -> dict | None:
        resp = self._table(table).get_item(Key=self._key(table, pk, sk))
        item = resp.get("Item")
        return _from_dynamo(item) if item else None

    def delete_item(self, table: str, pk: str, sk: str | None = None) -> bool:
        self._table(table).delete_item(Key=self._key(table, pk, sk))
        return True

    def update_item(self, table: str, pk: str, updates: dict, sk: str | None = None) -> dict | None:
        if not updates:
            return self.get_item(table, pk, sk)
        expr_names = {}
        expr_values = {}
        parts = []
        for idx, (k, v) in enumerate(updates.items()):
            nk = f"#f{idx}"
            vk = f":v{idx}"
            expr_names[nk] = k
            expr_values[vk] = _to_dynamo(v)
            parts.append(f"{nk} = {vk}")
        resp = self._table(table).update_item(
            Key=self._key(table, pk, sk),
            UpdateExpression="SET " + ", ".join(parts),
            ExpressionAttributeNames=expr_names,
            ExpressionAttributeValues=expr_values,
            ReturnValues="ALL_NEW",
        )
        item = resp.get("Attributes")
        return _from_dynamo(item) if item else None

    def list_items(self, table: str, **equals_filter) -> list[dict]:
        from boto3.dynamodb.conditions import Attr

        tbl = self._table(table)
        scan_kwargs = {}
        if equals_filter:
            cond = None
            for k, v in equals_filter.items():
                clause = Attr(k).eq(_to_dynamo(v))
                cond = clause if cond is None else (cond & clause)
            scan_kwargs["FilterExpression"] = cond
        items: list[dict] = []
        while True:
            resp = tbl.scan(**scan_kwargs)
            items.extend(_from_dynamo(i) for i in resp.get("Items", []))
            last_key = resp.get("LastEvaluatedKey")
            if not last_key:
                break
            scan_kwargs["ExclusiveStartKey"] = last_key
        return items

    def query_gsi(self, table: str, index_name: str, pk_name: str, pk_value) -> list[dict]:
        from boto3.dynamodb.conditions import Key

        resp = self._table(table).query(
            IndexName=index_name,
            KeyConditionExpression=Key(pk_name).eq(pk_value),
        )
        return [_from_dynamo(i) for i in resp.get("Items", [])]


def build_repository(config):
    backend = config.get("STORAGE_BACKEND", "local").lower()
    if backend == "dynamodb":
        return DynamoDBStore(
            region=config.get("AWS_REGION", "ap-south-1"),
            table_prefix=config.get("DYNAMODB_TABLE_PREFIX", "bloodbridge_"),
        )
    persist = not bool(config.get("TESTING"))
    repo = LocalStore(data_dir=config["DEMO_DATA_DIR"], persist=persist)
    if config.get("SEED_DEMO_DATA") and not config.get("IS_PRODUCTION"):
        seed_demo_data(repo, config)
    return repo


def find_user_by_email(repo, email: str | None) -> dict | None:
    if not email:
        return None
    target = email.strip().lower()
    if hasattr(repo, "query_gsi"):
        items = repo.query_gsi("users", "email-index", "email", target)
        return items[0] if items else None
    matches = repo.list_items("users", email=target)
    return matches[0] if matches else None


def find_user_by_phone(repo, phone_e164: str | None) -> dict | None:
    if not phone_e164:
        return None
    if hasattr(repo, "query_gsi"):
        items = repo.query_gsi("users", "phone-index", "phone_e164", phone_e164)
        return items[0] if items else None
    matches = repo.list_items("users", phone_e164=phone_e164)
    return matches[0] if matches else None


def find_user_by_google_sub(repo, google_sub: str | None) -> dict | None:
    if not google_sub:
        return None
    if hasattr(repo, "query_gsi"):
        items = repo.query_gsi("users", "google_sub-index", "google_sub", google_sub)
        return items[0] if items else None
    matches = repo.list_items("users", google_sub=google_sub)
    return matches[0] if matches else None


def get_setting(repo, key: str, default=None):
    item = repo.get_item("settings", key)
    return item.get("value", default) if item else default


def set_setting(repo, key: str, value, updated_by: str = "system"):
    from datetime import datetime, timezone

    return repo.put_item(
        "settings",
        {
            "setting_key": key,
            "value": value,
            "updated_by": updated_by,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
    )
