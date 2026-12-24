"""S3-compatible object storage (SeaweedFS locally, S3 / Azure-compatible gateways in production)."""

from __future__ import annotations

import asyncio
import contextlib
from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from frontierlm.core.config import get_settings
from frontierlm.core.logging import get_logger

log = get_logger(__name__)


class ObjectStore:
    def __init__(
        self,
        *,
        bucket: str,
        endpoint_url: str | None,
        access_key: str,
        secret_key: str,
        region: str,
    ) -> None:
        self.bucket = bucket
        self._client: Any = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region,
            config=Config(signature_version="s3v4", retries={"max_attempts": 5, "mode": "standard"}),
        )
        self._bucket_ready = False

    def uri(self, key: str) -> str:
        return f"s3://{self.bucket}/{key}"

    def key_from_uri(self, uri: str) -> str:
        prefix = f"s3://{self.bucket}/"
        if not uri.startswith(prefix):
            raise ValueError(f"URI {uri!r} is not in bucket {self.bucket!r}")
        return uri[len(prefix) :]

    def _ensure_bucket_sync(self) -> None:
        if self._bucket_ready:
            return
        try:
            self._client.head_bucket(Bucket=self.bucket)
        except ClientError:
            log.info("storage.create_bucket", bucket=self.bucket)
            self._client.create_bucket(Bucket=self.bucket)
        self._bucket_ready = True

    async def ensure_bucket(self) -> None:
        await asyncio.to_thread(self._ensure_bucket_sync)

    async def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        def _put() -> None:
            self._ensure_bucket_sync()
            self._client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)

        await asyncio.to_thread(_put)
        return self.uri(key)

    async def get_bytes(self, key: str) -> bytes:
        def _get() -> bytes:
            obj = self._client.get_object(Bucket=self.bucket, Key=key)
            return obj["Body"].read()

        return await asyncio.to_thread(_get)

    async def get_range(self, key: str, start: int, length: int) -> bytes:
        """Bytes [start, start + length) of an object (HTTP Range request)."""

        def _get() -> bytes:
            obj = self._client.get_object(
                Bucket=self.bucket, Key=key, Range=f"bytes={start}-{start + max(length, 1) - 1}"
            )
            return obj["Body"].read()

        return await asyncio.to_thread(_get)

    # ---- streaming / multipart (large files never sit in memory) ---------------------------
    async def put_file(self, key: str, path: str, content_type: str = "application/octet-stream") -> str:
        def _upload() -> None:
            self._ensure_bucket_sync()
            self._client.upload_file(path, self.bucket, key, ExtraArgs={"ContentType": content_type})

        await asyncio.to_thread(_upload)
        return self.uri(key)

    async def download_file(self, key: str, path: str) -> None:
        await asyncio.to_thread(self._client.download_file, self.bucket, key, path)

    async def head(self, key: str) -> dict[str, Any] | None:
        def _head() -> dict[str, Any] | None:
            try:
                return self._client.head_object(Bucket=self.bucket, Key=key)
            except ClientError:
                return None

        return await asyncio.to_thread(_head)

    async def open_stream(self, key: str) -> Any:
        """Streaming body (``iter_chunks``) for proxying an object to a client."""
        obj = await asyncio.to_thread(self._client.get_object, Bucket=self.bucket, Key=key)
        return obj["Body"]

    async def create_multipart(self, key: str, content_type: str = "application/octet-stream") -> str:
        def _create() -> str:
            self._ensure_bucket_sync()
            res = self._client.create_multipart_upload(Bucket=self.bucket, Key=key, ContentType=content_type)
            return res["UploadId"]

        return await asyncio.to_thread(_create)

    async def upload_part(self, key: str, upload_id: str, part_number: int, data: bytes) -> str:
        res = await asyncio.to_thread(
            self._client.upload_part,
            Bucket=self.bucket,
            Key=key,
            UploadId=upload_id,
            PartNumber=part_number,
            Body=data,
        )
        return res["ETag"]

    async def complete_multipart(self, key: str, upload_id: str) -> None:
        def _complete() -> None:
            parts: list[dict[str, Any]] = []
            kwargs: dict[str, Any] = {"Bucket": self.bucket, "Key": key, "UploadId": upload_id}
            while True:
                res = self._client.list_parts(**kwargs)
                parts += [{"PartNumber": p["PartNumber"], "ETag": p["ETag"]} for p in res.get("Parts", [])]
                if not res.get("IsTruncated"):
                    break
                kwargs["PartNumberMarker"] = res["NextPartNumberMarker"]
            if not parts:
                raise ValueError("no parts uploaded")
            self._client.complete_multipart_upload(
                Bucket=self.bucket,
                Key=key,
                UploadId=upload_id,
                MultipartUpload={"Parts": sorted(parts, key=lambda p: p["PartNumber"])},
            )

        await asyncio.to_thread(_complete)

    async def abort_multipart(self, key: str, upload_id: str) -> None:
        def _abort() -> None:
            with contextlib.suppress(ClientError):
                self._client.abort_multipart_upload(Bucket=self.bucket, Key=key, UploadId=upload_id)

        await asyncio.to_thread(_abort)

    async def delete_prefix(self, prefix: str) -> int:
        def _delete() -> int:
            deleted = 0
            paginator = self._client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
                keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
                if keys:
                    self._client.delete_objects(Bucket=self.bucket, Delete={"Objects": keys})
                    deleted += len(keys)
            return deleted

        return await asyncio.to_thread(_delete)

    async def exists(self, key: str) -> bool:
        def _head() -> bool:
            try:
                self._client.head_object(Bucket=self.bucket, Key=key)
                return True
            except ClientError:
                return False

        return await asyncio.to_thread(_head)

    async def ping(self) -> bool:
        try:
            await self.ensure_bucket()
            return True
        except Exception:
            return False


@lru_cache
def get_object_store() -> ObjectStore:
    s = get_settings()
    return ObjectStore(
        bucket=s.s3_bucket,
        endpoint_url=s.s3_endpoint_url,
        access_key=s.s3_access_key,
        secret_key=s.s3_secret_key.get_secret_value(),
        region=s.s3_region,
    )
