from pathlib import Path
from typing import Protocol
import boto3


class ObjectStorage(Protocol):
    def put_bytes(self, key: str, payload: bytes, content_type: str) -> str: ...
    def get_bytes(self, key: str) -> bytes: ...


class LocalDiskStorage:
    def __init__(self, root_dir: Path) -> None:
        self._root = root_dir
        self._root.mkdir(parents=True, exist_ok=True)

    def put_bytes(self, key: str, payload: bytes, content_type: str) -> str:
        target = (self._root / key).resolve()
        if not str(target).startswith(str(self._root.resolve())):
            raise ValueError("Path traversal detected.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        return str(target)

    def get_bytes(self, key: str) -> bytes:
        target = (self._root / key).resolve()
        return target.read_bytes()


class CloudflareR2Storage:
    def __init__(self, endpoint_url: str, access_key: str, secret_key: str, bucket: str) -> None:
        self._bucket = bucket
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name="auto",
        )

    def put_bytes(self, key: str, payload: bytes, content_type: str) -> str:
        self._client.put_object(
            Bucket=self._bucket,
            Key=key,
            Body=payload,
            ContentType=content_type,
        )
        return f"s3://{self._bucket}/{key}"

    def get_bytes(self, key: str) -> bytes:
        response = self._client.get_object(Bucket=self._bucket, Key=key)
        return response["Body"].read()